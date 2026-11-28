"""Dependency-free regression checks for the 1.0.33 GUI and D8 integration.

These tests inspect and execute isolated pure UI callbacks, without claiming
that QGIS, GDAL or native CAUMAX can run in this environment.
"""
import ast
import math
from pathlib import Path
from types import SimpleNamespace
import zipfile

_BASE = Path(__file__).resolve().parents[1]
ROOT = (_BASE / 'src' / 'caumax_consulta' if (_BASE / 'src').is_dir() else _BASE / 'caumax_consulta')


def _method(name, module='basin_dialog.py'):
    source = (ROOT / module).read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            func = ast.FunctionDef(name=node.name, args=node.args, body=node.body,
                                   decorator_list=[], returns=None, type_comment=None)
            mod = ast.fix_missing_locations(ast.Module(body=[func], type_ignores=[]))
            env = {'_compact_resolution': lambda res: f'{res}mx{res}m', 'Qt': SimpleNamespace(ToolTipRole=3)}
            exec(compile(mod, str(ROOT / module), 'exec'), env)
            return env[name]
    raise AssertionError(f'method missing: {name}')


def test_all_python_and_svg_files_valid():
    import xml.etree.ElementTree as ET
    for path in ROOT.rglob('*.py'):
        ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    for path in ROOT.rglob('*.svg'):
        ET.parse(path)


def test_new_button_only_for_maximum_flow_dialog():
    source = (ROOT / 'basin_dialog.py').read_text(encoding='utf-8')
    assert "if not is_rational_query(query):" in source
    assert "HidroCAUMAXMejorarResolucionCaudales" in source
    assert "layout.insertWidget(1, access)" in source
    assert "layout.insertWidget(2, smoothing)" in source
    assert "HidroCAUMAXCaudalesD8Dialog" in source


def test_d8_query_keeps_its_own_context():
    source = (ROOT / 'basin_dialog.py').read_text(encoding='utf-8')
    meth = _method('_prepare_drainage')
    node = ast.parse((ROOT / 'basin_dialog.py').read_text(encoding='utf-8'))
    body = next(x for x in ast.walk(node) if isinstance(x, ast.FunctionDef) and x.name == '_prepare_drainage')
    calls = [x for x in ast.walk(body) if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute)]
    assert any(x.func.attr == 'prepare' for x in calls)
    assert 'source_query=self.query' in source
    assert "encoding='caumax'" in source
    assert 'reference = controller.base_analysis' in source


def test_select_d8_resolution_calls_native_selector_once():
    meth = _method('_select_d8_resolution')
    class Choice:
        def __init__(self): self.checked = False; self.enabled = True
        def isEnabled(self): return self.enabled
        def setChecked(self, v): self.checked = v
    class Combo:
        def itemData(self, i): return 'fine' if i == 1 else 'base'
    choice = Choice()
    selected = []
    fake = SimpleNamespace(d8_resolution_combo=Combo(), _disposed=False,
                           _saving_project=False, _resolution_pending=False,
                           resolution_checkboxes={'fine': choice},
                           _select_resolution=lambda key: selected.append(key))
    meth(fake, 1)
    assert selected == ['fine']
    assert choice.checked
    choice.enabled = False
    selected.clear()
    meth(fake, 1)
    assert not selected


def test_disallowed_resolution_not_applied_while_pending():
    meth = _method('_select_d8_resolution')
    called = []
    fake = SimpleNamespace(d8_resolution_combo=SimpleNamespace(itemData=lambda i: '25m'),
                           _disposed=False, _saving_project=False, _resolution_pending=True,
                           resolution_checkboxes={'25m': SimpleNamespace(isEnabled=lambda: True, setChecked=lambda v: None)},
                           _select_resolution=lambda v: called.append(v))
    meth(fake, 0)
    assert not called


def test_hypsometry_selects_all_cells_at_or_below_cota():
    code = (ROOT / 'hypsometry.py').read_text(encoding='utf-8')
    assert 'lower = -math.inf' in code
    assert "upper = float(curve['elevation_m'][index])" in code
    assert 'lower, upper, self._selection_finished' in code
    mask = (ROOT / 'hypsometric_selection.py').read_text(encoding='utf-8')
    assert 'selected &= values >= lower' in mask
    assert 'selected &= values <= upper' in mask


def test_hypsometry_slider_controls_raster_opacity():
    code = (ROOT / 'hypsometry.py').read_text(encoding='utf-8')
    for element in ('self.opacity_slider.setRange(0, 100)',
                    'self.opacity_slider.setValue(70)',
                    'self.opacity_slider.valueChanged.connect(self._set_selection_opacity)',
                    'layer.renderer().setOpacity(value / 100.0)',
                    'layer.triggerRepaint()'):
        assert element in code


def test_longitudinal_maximum_flow_profile():
    code = (ROOT / 'course_flow_profile.py').read_text(encoding='utf-8')
    assert 'Qci' in code
    assert 'abscis' in code.lower()
    assert 'm³/s' in code or 'm3/s' in code


def test_native_toolbar_labels_and_action():
    code = (ROOT / 'native_plugin.py').read_text(encoding='utf-8')
    assert "'Abrir proyecto'" in code
    assert "'cargar capas caumax'" in code.lower()
    assert 'self._open_saved_project' in code


def test_all_selected_icons_present():
    required = ('calcular_q_vs_t_modelo2.svg', 'ic52_analisis_cuenca_modelo3.svg',
                'mejorar_resolucion_mdt_modelo1.svg','guardar_cierre_modelo3.svg',
                'guardar_divisoria_modelo2.svg','guardar_ic52_modelo2.svg')
    for name in required:
        assert (ROOT / 'assets' / name).is_file()


def test_metadata_and_names():
    meta = (ROOT / 'metadata.txt').read_text(encoding='utf-8')
    assert 'version=1.0.33' in meta
    assert "b'HidroCAUMAX/1.0.33'" in (ROOT / 'ai_analysis.py').read_text(encoding='utf-8')
    storage = (ROOT / 'improved_storage.py').read_text(encoding='utf-8')
    assert 'ResolucionMejorada' in storage
    assert 'Capas_Generadas' in storage


def test_drainage_heuristic_is_finite_and_cell_aligned():
    code = (ROOT / 'drainage_threshold.py').read_text(encoding='utf-8')
    env = {'math': math}
    exec(compile(code, str(ROOT / 'drainage_threshold.py'), 'exec'), env)
    thresh = env['recommended_threshold'](60_000_000, 25.0**2)
    assert math.isfinite(thresh) and thresh >= 8 * 25**2
    assert thresh % 25**2 == 0
    assert all(v >= 1 for v in env['automatic_threshold_cells'](60_000_000, 25.0**2))


def test_file_integrity_archive():
    zpath=Path('/mnt/data/HidroCAUMAX_v1_0_33_D8_caudales_maximos.zip')
    if not zpath.is_file():
        return  # El CI verifica el código fuente, no empaqueta un ZIP local.
    with zipfile.ZipFile(zpath) as z:
        assert z.testzip() is None
        assert len(z.namelist()) == 135


if __name__ == '__main__':
    ran = 0
    for test_name, test in sorted(globals().copy().items()):
        if test_name.startswith('test_') and callable(test):
            test()
            ran += 1
    print(f'Contratos HidroCAUMAX 1.0.33: {ran}/{ran} correctos')
