"""Reopen a consultation in the Qt event loop and exercise its native buttons."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.core import QgsApplication
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
)

from caumax_consulta import project_native_restore as restore
from caumax_consulta.caumax_bridge import CaumaxBridge, _Binding as MaxFlowBinding
from caumax_consulta.rational_layers_bridge import RationalLayersBridge, _Binding
from caumax_consulta.rational_manual_session import FORMAT


class RationalMethodDialog(QDialog):
    __module__ = 'caumax.rationalmethoddialog'


class MaxFlowDialog(QDialog):
    __module__ = 'caumax.maxflowdialog'


class RestoreParametersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def open_project(self, kind='rational', *, success=True, enabled=True,
                     corrector='', has_region=True, flow_enabled=True):
        window = QMainWindow()
        self.addCleanup(sip.delete, window)
        dialog = (MaxFlowDialog if kind == 'snczi' else RationalMethodDialog)(window)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.bar = Mock()
        dialog.basinCalc = None
        for field in ('txtX', 'txtY', 'txtResultFlow', 'txtResultReturnPeriod', 'txtP0'):
            setattr(dialog, field, QLineEdit(dialog))
        dialog.txtP0Corrector = QLineEdit(corrector, dialog)
        dialog.txtP0Corrector.hasBeenEdited = bool(corrector)
        dialog.txtP0.hasBeenEdited = bool(corrector)
        dialog.radioReturnPeriod25 = QCheckBox('25', dialog)
        dialog.buttonsAndLayers = {dialog.radioReturnPeriod25: 'Q25'}
        dialog.btnReport = QPushButton('Informe', dialog)
        dialog.comboReturnPeriod = QComboBox(dialog)
        dialog.comboReturnPeriod.addItems(['2', '25'])
        dialog.chkOrdinaryMaxFlood = QCheckBox(dialog)
        dialog.btnCalculate = QPushButton('Calcular', dialog)
        dialog.btnCalculateParameters = QPushButton('Calcular variables intermedias', dialog)
        dialog.btnCalculateParameters.setEnabled(enabled)
        iface = SimpleNamespace(mainWindow=lambda: window)
        layers = RationalLayersBridge(iface)
        layers._running = True
        layers.scan = Mock()
        binding = _Binding(dialog, None, None, QLabel(dialog), None)
        binding.recalculation_timer = QTimer(dialog)
        layers._bindings[id(dialog)] = binding
        query = SimpleNamespace(source_kind='caumax_raster' if kind == 'snczi' else 'rational',
                                x=347325.25, y=4682200.5, period=25., flow=13.7,
                                rational_context=None if kind == 'snczi' else {'native': {'p0_mm': 18.}})
        saved = {'format': FORMAT} if kind == 'manual' else SimpleNamespace(query=query)
        panel = QDialog(dialog)
        panel.setAttribute(Qt.WA_DontShowOnScreen)
        layers.restore_manual_application = Mock(return_value=panel)
        maxima = CaumaxBridge(iface, Mock())
        maxima._running = True
        maxima.scan = Mock()
        maxima._bindings[id(dialog)] = MaxFlowBinding(dialog, None, QPushButton(dialog), None, [])
        plugin = SimpleNamespace(iface=iface, _dialogs={}, _query_history=[], _bridge=maxima,
                                 _rational_layers=layers, _rational_inputs=Mock(), _rational=Mock(),
                                 _link_rational_resolution=Mock(), _forget=Mock())
        events = []

        def parameters():
            events.append((dialog.txtX.text(), dialog.txtY.text(), dialog.comboReturnPeriod.currentText(),
                           binding.automatic_running, dialog.isVisible()))
            binding.basin_ready = binding.parameters_validated = success
            dialog.btnCalculate.setEnabled(success and flow_enabled)
            if success:
                dialog.basinCalc = object()
                dialog.txtP0Corrector.clear()
                dialog.txtP0.setText('10')
                dialog.txtP0.hasBeenEdited = False

        def regional(_binding):
            events.append('regional')
            if has_region:
                dialog.txtP0Corrector.setText('1.30')
            return has_region

        def flow():
            if kind == 'snczi':
                events.append(('snczi', dialog.txtX.text(), dialog.txtY.text(),
                               dialog.radioReturnPeriod25.isChecked()))
                dialog.btnReport.setEnabled(True)
            else:
                events.append(('flow', dialog.txtP0Corrector.text()))
            dialog.txtResultFlow.setText('14.2')
            binding.flow_result = dict(flow=14.2, period=25.)

        layers._set_regional_corrector = Mock(side_effect=regional)
        dialog.btnCalculateParameters.clicked.connect(parameters)
        dialog.btnCalculate.clicked.connect(flow)

        def show_native():
            dialog.show()
            QTest.qWait(20)

        project = Mock()
        project.apply_settings.return_value = None
        with patch.object(restore, '_native_action', return_value=SimpleNamespace(trigger=show_native)), \
                patch('caumax_consulta.basin_dialog.BasinDialog', return_value=panel) as basin, \
                patch.object(QMessageBox, 'critical') as critical:
            restore.open_native_session(plugin, saved, project=project)
            QTest.qWait(20)
        critical.assert_not_called()
        project.restore_view.assert_called_once_with(panel)
        self.assertFalse(plugin._opening_saved_project)
        self.assertFalse(binding.automatic_running)
        self.assertEqual(maxima._bindings[id(dialog)].opening_pending, kind != 'snczi')
        if kind == 'manual':
            layers.restore_manual_application.assert_called_once_with(dialog, saved)
            basin.assert_not_called()
        else:
            basin.assert_called_once_with(query, iface, dialog, saved_session=saved)
            self.assertIs(plugin._dialogs[dialog], panel)
            self.assertTrue(panel.isVisible())
            self.assertIs(panel._native_query, query)
            self.assertEqual(panel._native_query.flow, 13.7)
            if kind == 'rational':
                plugin._link_rational_resolution.assert_called_once_with(dialog, panel)
        return events, dialog

    def test_parameters_regional_and_flow_once_after_restoring_coordinates_and_period(self):
        events, dialog = self.open_project()
        self.assertEqual(events, [('347325.25', '4682200.5', '25', True, True),
                                  'regional', ('flow', '1.30')])
        self.assertTrue(dialog.btnCalculate.isEnabled())
        self.assertEqual(dialog.txtResultFlow.text(), '14.2')

    def test_preserves_an_existing_corrector_when_calculating_flow(self):
        events, dialog = self.open_project(corrector='0.82')
        self.assertEqual(events, [('347325.25', '4682200.5', '25', True, True),
                                  ('flow', '0.82')])
        self.assertEqual(dialog.txtP0.text(), '18')
        self.assertTrue(dialog.txtP0.hasBeenEdited)

    def test_missing_regional_value_prevents_flow(self):
        events, _ = self.open_project(has_region=False)
        self.assertEqual(events, [('347325.25', '4682200.5', '25', True, True), 'regional'])

    def test_disabled_flow_does_not_trigger_a_second_calculation(self):
        events, _ = self.open_project(flow_enabled=False)
        self.assertEqual(events, [('347325.25', '4682200.5', '25', True, True)])

    def test_unavailable_parameters_keep_the_recovered_analysis(self):
        events, dialog = self.open_project(enabled=False)
        self.assertEqual(events, [])
        self.assertFalse(dialog.btnCalculate.isEnabled())
        self.assertEqual(dialog.txtP0.text(), '18')

    def test_failed_calculation_does_not_discard_the_analysis_or_trigger_flow(self):
        events, dialog = self.open_project(success=False)
        self.assertEqual(events, [('347325.25', '4682200.5', '25', True, True)])
        self.assertFalse(dialog.btnCalculate.isEnabled())
        self.assertEqual(dialog.txtResultFlow.text(), '13.7')

    def test_snczi_uses_its_own_flow_button_without_rational_parameters(self):
        self.assertEqual(self.open_project('snczi')[0],
                         [('snczi', '347325.25', '4682200.5', True)])

    def test_manual_application_has_no_automatic_basin(self):
        self.assertEqual(self.open_project('manual')[0], [])
