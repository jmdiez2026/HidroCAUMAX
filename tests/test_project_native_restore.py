"""Pruebas sin QGIS de despachador, accion CAUMAX y restauracion del GUI."""
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import project_native_restore as restore


class Action:
    def __init__(self, caption, menu=None, handler=None, enabled=True):
        self.caption, self.submenu = caption, menu
        self.handler, self.enabled, self.calls = handler, enabled, 0
    def text(self): return self.caption
    def menu(self): return self.submenu
    def isEnabled(self): return self.enabled
    def trigger(self):
        self.calls += 1
        if self.handler: self.handler()


class Menu:
    def __init__(self, *actions): self.children = actions
    def actions(self): return self.children


class Field:
    def __init__(self):
        self.events = []
        self.value = None
        self.blocked = False
        self.enabled = True
        self.tooltip = ''
    def blockSignals(self, v):
        prev, self.blocked = self.blocked, bool(v)
        return prev
    def setText(self, v):
        assert self.blocked, 'Debe suprimir las señales CAUMAX'
        self.value = v
        self.events.append(('text',v))
    def setCurrentText(self, v): self.setText(v)
    def setChecked(self, v):
        assert self.blocked
        self.value = v
    def setEnabled(self, v): self.enabled = v
    def setToolTip(self, v): self.tooltip = v


class Signal:
    def __init__(self): self.handlers=[]
    def connect(self, func): self.handlers.append(func)


class FakeDialog:
    def __init__(self):
        for name in ['txtX','txtY','txtResultFlow','txtResultReturnPeriod',
                     'comboReturnPeriod','txtArea','txtConcentrationTime',
                     'txtDistance','txtHighest','txtLowest','txtP0',
                     'txtI1Id','txtRainfall', 'btnReport','btnCalculate',
                     'radioReturnPeriod2','radioReturnPeriod5','radioReturnPeriod100']:
            setattr(self, name, Field())
        self.finished=Signal()
        self.props = {}
        self.bar=SimpleNamespace(pushMessage=Mock())
        self.visible = True
    def isVisible(self): return self.visible
    def setProperty(self, key, value): self.props[key]=value


MaxFlowDialog = type('MaxFlowDialog', (FakeDialog,), {'__module__':'caumax.maxflowdialog'})
RationalMethodDialog = type('RationalMethodDialog', (FakeDialog,), {'__module__':'caumax.rationalmethoddialog'})


def iface_actions(native_callback=None):
    snczi = Action('Consulta de capas de caudales máximos', handler=native_callback)
    rational = Action('Método racional', handler=native_callback)
    options = Menu(Action('Mapa de caudales máximos', Menu(snczi)),
                   Action('Método racional', Menu(rational)))
    iface = SimpleNamespace(pluginMenu=lambda: Menu(Action('&CAUMAX', options)),
                            mainWindow=lambda: object())
    return iface, snczi, rational


def saved(kind):
    native = {'area_m2':1200000., 'tc_h':1.4, 'length_m':2300.,
              'p0_mm':18., 'i1id':5.2, 'rainfall_mm':{'100':80.}}
    return SimpleNamespace(query=SimpleNamespace(
        source_kind=kind, rational_context=({'native':native} if kind=='rational' else None),
        x=347325., y=4682200., flow=25.3, period=100.))


def test_looks_up_official_action_by_nested_menu_not_window_title():
    iface, snczi, rational = iface_actions()
    assert restore._native_action(iface, 'snczi') is snczi
    assert restore._native_action(iface, 'rational') is rational
    assert restore._is_native_dialog(MaxFlowDialog(), 'snczi')
    assert not restore._is_native_dialog(MaxFlowDialog(), 'rational')
    assert restore._is_native_dialog(RationalMethodDialog(), 'rational')


def test_rejects_disabled_or_missing_native_action():
    iface, snczi, _ = iface_actions()
    snczi.enabled = False
    with pytest.raises(ValueError,match='deshabilitada'):
        restore._native_action(iface,'snczi')
    iface.pluginMenu = lambda: Menu()
    with pytest.raises(ValueError,match='No se encuentra'):
        restore._native_action(iface,'snczi')


def test_restores_snczi_radio_without_firing_signals_or_recalculating():
    dialog = MaxFlowDialog()
    restore._restore_native_snapshot(dialog,saved('caumax_raster'),'snczi')
    assert dialog.txtX.value == '347325'
    assert dialog.txtResultFlow.value == '25.3'
    assert dialog.radioReturnPeriod100.value is True
    assert dialog.btnReport.enabled is False
    # En SNCZI el botón nativo Calcular debe seguir disponible.
    assert dialog.btnCalculate.enabled is True
    assert dialog.props['HidroCAUMAX/restored_project_kind'] == 'snczi'
    assert not dialog.txtX.blocked


def test_restores_rational_native_values_as_snapshot_without_false_calculation():
    dialog = RationalMethodDialog()
    restore._restore_native_snapshot(dialog, saved('rational'),'rational')
    assert dialog.comboReturnPeriod.value == '100'
    assert dialog.txtArea.value == '1.2'
    assert dialog.txtRainfall.value == '80'
    assert dialog.txtP0.value == '18'
    assert dialog.btnReport.enabled is False
    assert dialog.btnCalculate.enabled is False
    assert dialog.props['HidroCAUMAX/restored_project_kind'] == 'rational'


def test_integration_invokes_official_modal_action_and_restores_once(monkeypatch):
    queue = []
    windows = []
    status = Mock()
    qtcore = types.ModuleType('qgis.PyQt.QtCore')
    qtcore.QTimer=SimpleNamespace(singleShot=lambda ms,func:queue.append(func))
    qtwidgets = types.ModuleType('qgis.PyQt.QtWidgets')
    qtwidgets.QApplication=SimpleNamespace(topLevelWidgets=lambda:windows)
    qtwidgets.QMessageBox=SimpleNamespace(critical=status)
    qgis = types.ModuleType('qgis')
    pyqt = types.ModuleType('qgis.PyQt')
    core = types.ModuleType('qgis.core')
    core.Qgis=SimpleNamespace(Info=7)
    for key,module in [('qgis',qgis),('qgis.PyQt',pyqt),('qgis.PyQt.QtCore',qtcore),
                       ('qgis.PyQt.QtWidgets',qtwidgets),('qgis.core',core)]:
        monkeypatch.setitem(sys.modules,key,module)
    all_results = []
    class MockBasinDialog:
        def __init__(self,query,iface,parent,saved_session):
            assert saved_session.query is query
            assert parent in windows
            self.finished=Signal();self.destroyed=Signal()
            self.show=Mock();self.raise_=Mock();self.activateWindow=Mock()
            self.close=Mock(); self.dispose=Mock()
            self.set_new_selection_handler=Mock()
            all_results.append(self)
    mod=types.ModuleType('caumax_consulta.basin_dialog');mod.BasinDialog=MockBasinDialog
    monkeypatch.setitem(sys.modules,'caumax_consulta.basin_dialog',mod)

    def show_native():
        windows.append(RationalMethodDialog())
        assert len(queue)==1
        queue.pop()()  # nested CAUMAX QDialog.exec event loop

    iface,snczi,rational=iface_actions(native_callback=show_native)
    iface.messageBar=lambda:Mock()
    plugin=SimpleNamespace(iface=iface,_opening_saved_project=False,_saved_dialogs=[],
                           _dialogs={}, _query_history=[],
                           _bridge=SimpleNamespace(scan=Mock()),
                           _rational_layers=SimpleNamespace(scan=Mock()),
                           _rational_inputs=SimpleNamespace(scan=Mock()),
                           _rational=SimpleNamespace(scan=Mock()),
                           _link_rational_resolution=Mock(),
                           _forget=Mock())
    restore.open_native_session(plugin,saved('rational'))
    assert rational.calls==1 and snczi.calls==0
    assert len(all_results)==1
    assert len(plugin._saved_dialogs)==0
    assert len(plugin._dialogs)==1
    assert len(plugin._query_history)==1
    assert all_results[0].show.call_count==1
    assert plugin._rational_layers.scan.call_count==1
    plugin._link_rational_resolution.assert_called_once_with(windows[0], all_results[0])
    assert not plugin._opening_saved_project
    status.assert_not_called()


def test_existing_modal_dialog_is_not_overwritten(monkeypatch):
    qtcore = types.ModuleType('qgis.PyQt.QtCore')
    qtcore.QTimer=SimpleNamespace(singleShot=Mock())
    qtwidgets = types.ModuleType('qgis.PyQt.QtWidgets')
    qtwidgets.QApplication=SimpleNamespace(topLevelWidgets=lambda:[MaxFlowDialog()])
    qtwidgets.QMessageBox=SimpleNamespace(critical=Mock())
    for key,module in [('qgis',types.ModuleType('qgis')),
                       ('qgis.PyQt',types.ModuleType('qgis.PyQt')),
                       ('qgis.PyQt.QtCore',qtcore),('qgis.PyQt.QtWidgets',qtwidgets)]:
        monkeypatch.setitem(sys.modules,key,module)
    iface,snczi,_=iface_actions()
    plugin=SimpleNamespace(iface=iface,_opening_saved_project=False)
    with pytest.raises(ValueError,match='Cierra primero'):
        restore.open_native_session(plugin,saved('caumax_raster'))
    assert snczi.calls==0


def test_pending_rational_flow_clears_stale_native_result():
    dialog = RationalMethodDialog()
    dialog.txtResultFlow.value = '999'
    session = saved('rational')
    session.query.flow = None
    session.query.period = None
    restore._restore_native_snapshot(dialog, session, 'rational')
    assert dialog.txtResultFlow.value == ''
    assert dialog.txtResultReturnPeriod.value == ''
    assert dialog.btnCalculate.enabled is False


@pytest.mark.parametrize('kind', ['snczi', 'rational'])
def test_restored_project_registers_its_normal_reselection_callback(monkeypatch, kind):
    core = types.ModuleType('qgis.core')
    core.Qgis = SimpleNamespace(Info=7)
    monkeypatch.setitem(sys.modules,'qgis',types.ModuleType('qgis'))
    monkeypatch.setitem(sys.modules,'qgis.core',core)
    created=[]
    class SavedBasin:
        def __init__(self, query, iface, parent, saved_session):
            self.query=query
            self.finished=Signal(); self.destroyed=Signal()
            self.close=Mock(); self.dispose=Mock()
            self.show=Mock(); self.raise_=Mock(); self.activateWindow=Mock()
            self.set_new_selection_handler=Mock()
            created.append(self)
    module=types.ModuleType('caumax_consulta.basin_dialog')
    module.BasinDialog=SavedBasin
    monkeypatch.setitem(sys.modules,'caumax_consulta.basin_dialog',module)
    bridge=SimpleNamespace(start_auto_reselection=Mock(),auto_reselection_pending=Mock(return_value=False))
    rational_selection=Mock(return_value=True)
    rational_resolution=Mock()
    plugin=SimpleNamespace(iface=object(), _bridge=bridge,_dialogs={},_query_history=[],_forget=Mock(),
                           _start_rational_map_selection=rational_selection,
                           _link_rational_resolution=rational_resolution)
    native=RationalMethodDialog() if kind=='rational' else MaxFlowDialog()
    source='rational' if kind=='rational' else 'caumax_raster'
    result=restore._show_restored_basin(plugin,native,saved(source),kind)
    assert plugin._dialogs[native] is result
    # Only the analysis window knows whether it is pinned. Reopening a saved
    # study must not install a second, unconditional close callback.
    for handler in native.finished.handlers:
        handler(0)
    result.close.assert_not_called()
    result.set_new_selection_handler.assert_called_once()
    if kind=='rational':
        start,=result.set_new_selection_handler.call_args.args
        assert start() is True
        rational_selection.assert_called_once_with(native)
        rational_resolution.assert_called_once_with(native,result)
        bridge.start_auto_reselection.assert_not_called()
    else:
        start,pending=result.set_new_selection_handler.call_args.args
        start();assert pending() is False
        bridge.start_auto_reselection.assert_called_once_with(native)
        bridge.auto_reselection_pending.assert_called_once_with(native)
        rational_selection.assert_not_called()
        rational_resolution.assert_not_called()


def test_restored_project_refuses_duplicate_native_basin(monkeypatch):
    core=types.ModuleType('qgis.core')
    core.Qgis=SimpleNamespace(Info=7)
    monkeypatch.setitem(sys.modules,'qgis',types.ModuleType('qgis'))
    monkeypatch.setitem(sys.modules,'qgis.core',core)
    created=[]
    class SavedBasin:
        def __init__(self,*args,**kwargs):
            self.finished=Signal();self.destroyed=Signal()
            self.close=Mock();self.dispose=Mock()
            created.append(self)
    module=types.ModuleType('caumax_consulta.basin_dialog')
    module.BasinDialog=SavedBasin
    monkeypatch.setitem(sys.modules,'caumax_consulta.basin_dialog',module)
    native=MaxFlowDialog()
    old=object()
    plugin=SimpleNamespace(iface=object(),_dialogs={native:old},_query_history=[])
    with pytest.raises(ValueError,match='Ya existe'):
        restore._show_restored_basin(plugin,native,saved('caumax_raster'),'snczi')
    assert plugin._dialogs[native] is old
    assert created == [], "Un duplicado no debe construir otra ventana ni modificar QGIS"


def _qt_test_modules(monkeypatch, windows, queue, errors):
    modules={
        'qgis':types.ModuleType('qgis'),
        'qgis.PyQt':types.ModuleType('qgis.PyQt'),
        'qgis.PyQt.QtCore':types.ModuleType('qgis.PyQt.QtCore'),
        'qgis.PyQt.QtWidgets':types.ModuleType('qgis.PyQt.QtWidgets'),
    }
    modules['qgis.PyQt.QtCore'].QTimer=SimpleNamespace(
        singleShot=lambda delay,callback:queue.append(callback))
    modules['qgis.PyQt.QtWidgets'].QApplication=SimpleNamespace(topLevelWidgets=lambda:windows)
    modules['qgis.PyQt.QtWidgets'].QMessageBox=SimpleNamespace(critical=errors)
    for key,module in modules.items():
        monkeypatch.setitem(sys.modules,key,module)


def test_failed_native_action_does_not_leave_deferred_loader(monkeypatch):
    callbacks=[]; errors=Mock()
    _qt_test_modules(monkeypatch, [], callbacks, errors)
    def fail():
        raise RuntimeError('No se pudo ejecutar CAUMAX')
    iface,snczi,_=iface_actions(native_callback=fail)
    plugin=SimpleNamespace(iface=iface,_opening_saved_project=False)
    with pytest.raises(RuntimeError,match='ejecutar'):
        restore.open_native_session(plugin,saved('caumax_raster'))
    assert plugin._opening_saved_project is False
    assert len(callbacks)==1
    callbacks[0]()  # evento Qt pendiente tras error: ya no debe tocar nada
    errors.assert_not_called()


def test_native_action_without_window_reports_error_and_releases_guard(monkeypatch):
    callbacks=[]; errors=Mock()
    _qt_test_modules(monkeypatch, [], callbacks, errors)
    def modal_without_dialog():
        assert len(callbacks)==1
        callbacks.pop()()
    iface,snczi,_=iface_actions(native_callback=modal_without_dialog)
    plugin=SimpleNamespace(iface=iface,_opening_saved_project=False)
    restore.open_native_session(plugin,saved('caumax_raster'))
    assert snczi.calls==1
    assert plugin._opening_saved_project is False
    errors.assert_called_once()
    assert 'no ha abierto un único diálogo' in errors.call_args.args[2]


def test_duplicate_pending_project_is_rejected(monkeypatch):
    callbacks=[];errors=Mock()
    _qt_test_modules(monkeypatch,[],callbacks,errors)
    iface,snczi,_=iface_actions()
    plugin=SimpleNamespace(iface=iface,_opening_saved_project=True)
    with pytest.raises(ValueError,match='Ya se está abriendo'):
        restore.open_native_session(plugin,saved('caumax_raster'))
    assert snczi.calls==0
    assert not callbacks


def test_snczi_default_calculate_keeps_existing_enabled_state_after_restore():
    dialog=MaxFlowDialog()
    dialog.btnCalculate.enabled=True
    restore._restore_native_snapshot(dialog,saved('caumax_raster'),'snczi')
    assert dialog.btnCalculate.enabled is True
    assert dialog.btnReport.enabled is False
    assert dialog.txtResultFlow.events == [('text','25.3')]
