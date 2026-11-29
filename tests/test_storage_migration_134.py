"""No-QGIS regressions for relocating results without touching installation."""
import importlib.util
import json
from pathlib import Path
import sys

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ROOT = (PROJECT_ROOT / 'src' / 'caumax_consulta'
        if (PROJECT_ROOT / 'src' / 'caumax_consulta').is_dir()
        else PROJECT_ROOT / 'caumax_consulta')


def load(name):
    spec = importlib.util.spec_from_file_location('standalone_' + name, ROOT / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def mod():
    return load('results_migration')


def create(p, contents):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(contents)
    return p


def test_copy_preserves_original_and_includes_two_legacy_roots(mod, tmp_path):
    plugin = tmp_path / 'qgis_plugins' / 'caumax_consulta'
    profile = tmp_path / 'qgis_profile' / 'HidroCAUMAX'
    target = tmp_path / 'Cdrive' / 'HidroCAUMAX'
    original_d8 = create(plugin/'ResolucionMejorada'/'d8'/'MDT_25.tif', b'\x11'*5000)
    profile_d8 = create(profile/'ResolucionMejorada'/'Direccion_D8.tif', b'\x22'*4444)
    old_shp = create(profile/'Capas_Generadas'/'cuenca.shp', b'shpdata')
    old_report = create(profile/'Informes'/'reporte.pdf', b'PDFDATA')
    old_p0 = create(plugin/'ResolucionMejorada'/'Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif', b'P0')
    result=mod.run_migration(old_profile=profile,plugin_root=plugin,destination_root=target)
    assert result['ok']
    assert result['copied']==4
    assert (target/'ResolucionMejorada'/'d8'/'MDT_25.tif').read_bytes()==original_d8.read_bytes()
    assert (target/'ResolucionMejorada'/'Direccion_D8.tif').read_bytes()==profile_d8.read_bytes()
    assert (target/'Capas_Generadas'/'cuenca.shp').read_bytes()==old_shp.read_bytes()
    assert (target/'Informes'/'reporte.pdf').read_bytes()==old_report.read_bytes()
    assert not (target/'ResolucionMejorada'/old_p0.name).exists()
    assert old_p0.exists() and old_report.exists()
    assert json.loads(Path(result['report']).read_text())['originals_preserved'] is True
    second=mod.run_migration(old_profile=profile,plugin_root=plugin,destination_root=target)
    assert second['ok'] and second['copied']==0 and second['identical']==4


def test_profile_legacy_proyectos_migrates_to_ic52_applications(mod, tmp_path):
    plugin = tmp_path / 'plugin'
    profile = tmp_path / 'oldprofile'
    root = tmp_path / 'newroot'
    old = create(profile / 'Proyectos' / 'aplicacion.json', b'{"IC-5.2":true}')
    report = mod.run_migration(old_profile=profile, plugin_root=plugin, destination_root=root)
    assert report['ok'] and report['copied'] == 1
    assert (root / 'IC-5.2 Aplicaciones' / old.name).read_bytes() == old.read_bytes()
    assert not (root / 'Proyectos').exists()
    assert old.exists()


def test_collision_keeps_both_and_records_conflict(mod, tmp_path):
    plugin=tmp_path/'plugin'
    profile=tmp_path/'profile'
    target=tmp_path/'target'
    source_a=create(plugin/'ResolucionMejorada'/'D8.tif',b'CURRENT')
    source_b=create(profile/'ResolucionMejorada'/'D8.tif',b'OLD')
    report=mod.run_migration(old_profile=profile,plugin_root=plugin,destination_root=target)
    assert not report['ok']
    assert len(report['conflicts'])==1
    assert (target/'ResolucionMejorada'/'D8.tif').read_bytes()==b'CURRENT'
    assert source_a.read_bytes()==b'CURRENT' and source_b.read_bytes()==b'OLD'


def test_no_overwrite_preexisting_target(mod, tmp_path):
    plugin=tmp_path/'plugin'
    profile=tmp_path/'profile'
    target=tmp_path/'target'
    create(plugin/'ResolucionMejorada'/'network.gpkg',b'PLUGIN')
    destination=create(target/'ResolucionMejorada'/'network.gpkg',b'USER')
    report=mod.run_migration(old_profile=profile,plugin_root=plugin,destination_root=target)
    assert not report['ok'] and len(report['conflicts'])==1
    assert destination.read_bytes()==b'USER'


def test_cancel_keeps_originals(mod, tmp_path):
    plugin=tmp_path/'plugin'; profile=tmp_path/'profile'; target=tmp_path/'target'
    old=create(plugin/'ResolucionMejorada'/'big.tif',b'a'*10000)
    report=mod.run_migration(old_profile=profile,plugin_root=plugin,destination_root=target,
                             cancelled=lambda: True)
    assert not report['ok'] and report['cancelled']
    assert old.exists()
    assert not (target/'ResolucionMejorada'/'big.tif').exists()


def test_migration_ignores_external_symlink(mod, tmp_path):
    plugin=tmp_path/'plugin'; profile=tmp_path/'profile'; target=tmp_path/'target'
    create(plugin/'ResolucionMejorada'/'good.tif',b'GOOD')
    external=create(tmp_path/'outside'/'private.tif',b'PRIVATE')
    link=plugin/'ResolucionMejorada'/'linked.tif'
    try:
        link.symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip('Symlink creation unavailable')
    report=mod.run_migration(old_profile=profile,plugin_root=plugin,destination_root=target)
    assert report['ok'] and report['copied']==1
    assert not (target/'ResolucionMejorada'/'linked.tif').exists()


def test_no_recursion_when_new_and_old_roots_match(mod, tmp_path):
    plugin=tmp_path/'plugin'; target=tmp_path/'target'
    create(target/'ResolucionMejorada'/'already.tif',b'EXISTING')
    report=mod.run_migration(old_profile=target,plugin_root=plugin,destination_root=target)
    assert report['ok'] and report['scanned']==0


def test_windows_path_and_no_traversal(monkeypatch, tmp_path):
    from unittest.mock import patch
    m=load('storage_layout')
    with patch.object(m.os,'name','nt'):
        assert str(m.results_root()).replace('\\','/')=='C:/HidroCAUMAX'
    monkeypatch.setattr(m,'results_root',lambda:tmp_path)
    assert m.results_directory('Informes')==tmp_path/'Informes'
    for bad in ('..','../Documents','C:/Windows','folder\\other',''):
        with pytest.raises(ValueError):
            m.results_directory(bad)
