"""Prueba de integración Qt/PyQGIS en modo offscreen del enrutador JSON.

No necesita rasters ni altera el CAUMAX instalado: el diálogo original se
simula con clases Qt reales y una ventana modal QDialog.exec().
"""
import sys
import types
from types import SimpleNamespace
from unittest.mock import Mock

from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import (QAction, QApplication, QDialog, QLineEdit,
                                 QMenu, QPushButton, QRadioButton)

from caumax_consulta import project_native_restore as restore


class MaxFlowDialog(QDialog):
    __module__ = 'caumax.maxflowdialog'

    def __init__(self):
        super().__init__()
        for name in ('txtX', 'txtY', 'txtResultFlow', 'txtResultReturnPeriod'):
            setattr(self, name, QLineEdit(self))
        for period in (2, 5, 10, 25, 100, 500):
            setattr(self, f'radioReturnPeriod{period}', QRadioButton(self))
        self.btnReport = QPushButton('Informe', self)
        self.btnCalculate = QPushButton('Calcular', self)
        self.bar = SimpleNamespace(pushMessage=Mock())


class CapturedBasin(QDialog):
    made = []

    def __init__(self, query, iface, parent, saved_session):
        super().__init__(parent)
        self.query = query
        self.saved_session = saved_session
        self.made.append(self)

    def set_new_selection_handler(self, handler, pending):
        self.handler, self.pending = handler, pending

    def dispose(self):
        pass


def test_qt_modal_restoration_integrates_with_real_event_loop(monkeypatch):
    application = QApplication.instance() or QApplication([])
    module = types.ModuleType('caumax_consulta.basin_dialog')
    module.BasinDialog = CapturedBasin
    monkeypatch.setitem(sys.modules, 'caumax_consulta.basin_dialog', module)

    native = MaxFlowDialog()
    root = QMenu('Complementos')
    caumax = root.addMenu('CAUMAX')
    maxflows = caumax.addMenu('Mapa de caudales máximos')
    action = QAction('Consulta de capas de caudales máximos', maxflows)
    maxflows.addAction(action)

    action.triggered.connect(lambda *_: native.exec_())
    iface = SimpleNamespace(pluginMenu=lambda: root, mainWindow=lambda: native)
    bridge = SimpleNamespace(scan=Mock(), start_auto_reselection=Mock(),
                             auto_reselection_pending=Mock(return_value=False))
    plugin = SimpleNamespace(iface=iface, _enabled=True, _opening_saved_project=False,
                             _dialogs={}, _query_history=[], _bridge=bridge)
    plugin._forget = lambda host, child: plugin._dialogs.pop(host, None) if plugin._dialogs.get(host) is child else None
    session = SimpleNamespace(query=SimpleNamespace(
        source_kind='caumax_raster', rational_context=None,
        x=347325., y=4682200., flow=23.45, period=100.))

    CapturedBasin.made.clear()
    QTimer.singleShot(180, native.accept)
    restore.open_native_session(plugin, session)
    application.processEvents()

    assert len(CapturedBasin.made) == 1
    assert CapturedBasin.made[0].saved_session is session
    assert native.txtX.text() == '347325'
    assert native.txtResultFlow.text() == '23.45'
    assert native.radioReturnPeriod100.isChecked()
    assert native.btnCalculate.isEnabled()
    assert not native.btnReport.isEnabled()
    assert plugin._opening_saved_project is False
    bridge.scan.assert_called_once()
