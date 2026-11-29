"""Safe, no-QGIS checks for renaming legacy project folders on disk."""
from pathlib import Path
import importlib.util
import sys
import pytest


ROOT = Path(__file__).resolve().parents[1] / 'src' / 'caumax_consulta'


def _module():
    spec = importlib.util.spec_from_file_location('hc_application_storage', ROOT/'application_storage.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)
    return path


def test_rename_proyectos_with_nested_application_files_and_no_duplicates(tmp_path):
    module = _module()
    root = tmp_path / 'HidroCAUMAX'
    old = root / 'Proyectos'
    f = _write(old / 'archivados' / 'cuenca-2026.json', b'{"a": 1}')
    target = root / 'IC-5.2 Aplicaciones'
    assert module.prepare_applications_directory(root) == target
    assert (target / 'archivados' / f.name).read_bytes() == b'{"a": 1}'
    assert not old.exists()
    assert module.prepare_applications_directory(root) == target
    assert sorted(p.name for p in target.iterdir()) == ['archivados']


def test_merge_nonconflicting_and_identical_files_without_losing_data(tmp_path):
    module = _module()
    root = tmp_path / 'HidroCAUMAX'
    old = root / 'Proyectos'
    new = root / 'IC-5.2 Aplicaciones'
    old_a = _write(old/'2024'/'aplicacion.json', b'old')
    _write(old/'identico.json', b'same')
    existing = _write(new/'identico.json', b'same')
    saved = _write(new/'actual.json', b'new')
    assert module.prepare_applications_directory(root) == new
    assert (new/'2024'/old_a.name).read_bytes() == b'old'
    assert existing.read_bytes() == b'same'
    assert saved.read_bytes() == b'new'
    assert not old.exists()


def test_name_collision_does_not_move_or_overwrite_any_file(tmp_path):
    module = _module()
    root = tmp_path / 'HidroCAUMAX'
    old = root / 'Proyectos'
    new = root / 'IC-5.2 Aplicaciones'
    incoming = _write(old/'duplicado.json', b'ORIGINAL')
    untouched = _write(old/'move-only-if-safe.json', b'DO NOT MOVE YET')
    existing = _write(new/'duplicado.json', b'DIFFERENT')
    with pytest.raises(OSError, match='Conflicto'):
        module.prepare_applications_directory(root)
    assert incoming.read_bytes() == b'ORIGINAL'
    assert untouched.read_bytes() == b'DO NOT MOVE YET'
    assert existing.read_bytes() == b'DIFFERENT'
    assert not (new/'move-only-if-safe.json').exists()


def test_rejects_symlink_contents_and_keeps_source(tmp_path):
    module = _module()
    root = tmp_path / 'HidroCAUMAX'
    old = root / 'Proyectos'
    link = old/'outside.json'
    link.parent.mkdir(parents=True)
    external = _write(tmp_path/'outside.json', b'PRIVATE')
    try:
        link.symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip('Symbolic link creation is not supported on this system.')
    with pytest.raises(OSError, match='enlaces'):
        module.prepare_applications_directory(root)
    assert link.is_symlink() and external.read_bytes() == b'PRIVATE'
    assert not (root/'IC-5.2 Aplicaciones').exists()


def test_new_empty_location_is_created_without_proyectos(tmp_path):
    module = _module()
    root = tmp_path / 'HidroCAUMAX'
    result = module.prepare_applications_directory(root)
    assert result == root/'IC-5.2 Aplicaciones'
    assert result.is_dir()
    assert not (root/'Proyectos').exists()
