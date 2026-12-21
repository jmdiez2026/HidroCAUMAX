"""Auto-query the official MaxFlowDialog once when a complete point is available."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QDialog, QHBoxLayout, QLineEdit, QMainWindow, QPushButton, QRadioButton,
)

from caumax_consulta.caumax_bridge import CaumaxBridge


class MaxFlowOpenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        window = self.window = QMainWindow()
        self.addCleanup(window.close)
        dialog = self.dialog = QDialog(window)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        row = QHBoxLayout(dialog)
        for field in ('txtX', 'txtY', 'txtResultFlow', 'txtResultReturnPeriod'):
            setattr(dialog, field, QLineEdit(dialog))
        dialog.btnCalculate = QPushButton('Consultar', dialog)
        dialog.btnReport = QPushButton('Informe', dialog)
        dialog.btnReport.setEnabled(False)
        row.addWidget(dialog.btnCalculate)
        row.addWidget(dialog.btnReport)
        period = QRadioButton('25', dialog)
        period.setChecked(True)
        dialog.buttonsAndLayers = {period: 'Q25'}
        self.calls = []

        def consult():
            self.calls.append((dialog.txtX.text(), dialog.txtY.text(), period.text()))
            QTest.qWait(1)  # Simulate nested events from the native slot.
            dialog.btnReport.setEnabled(True)

        dialog.btnCalculate.clicked.connect(consult)
        dialog.show()
        bridge = self.bridge = CaumaxBridge(SimpleNamespace(mainWindow=lambda: window), Mock())
        bridge._running = True
        bridge._notify = Mock()
        self.addCleanup(bridge.stop)

    def attach(self):
        with patch('caumax_consulta.caumax_bridge.native_module',
                   side_effect=lambda d: object() if d is self.dialog else None):
            self.bridge.scan()

    def set_point(self, x='384917.2', y='4368608.8'):
        self.dialog.txtX.setText(x)
        self.dialog.txtY.setText(y)

    def test_prefilled_toolbar_form_runs_once(self):
        self.set_point()
        self.attach()
        QTest.qWait(20)
        self.bridge.scan()
        self.assertEqual(self.calls, [('384917.2', '4368608.8', '25')])

    def test_restored_point_wins_over_pending_open(self):
        self.attach()
        self.set_point()
        self.assertTrue(self.bridge.calculate_restored_flow(self.dialog))
        QTest.qWait(20)
        self.assertEqual(self.calls, [('384917.2', '4368608.8', '25')])

    def test_no_lookup_for_empty_invalid_or_incomplete_form(self):
        self.attach()
        QTest.qWait(20)
        self.assertEqual(self.calls, [])
        self.set_point(x='nan')
        self.assertFalse(self.bridge.calculate_restored_flow(self.dialog))
        self.set_point()
        self.dialog.buttonsAndLayers = {}
        self.assertFalse(self.bridge.calculate_restored_flow(self.dialog))
        self.assertEqual(self.calls, [])

    def test_native_map_lookup_is_not_repeated(self):
        self.set_point()
        self.dialog.btnReport.setEnabled(True)
        self.attach()
        QTest.qWait(20)
        self.assertEqual(self.calls, [])

    def test_manual_click_preempts_queued_lookup(self):
        self.set_point()
        self.attach()
        self.dialog.btnCalculate.click()
        QTest.qWait(20)
        self.assertEqual(len(self.calls), 1)

    def test_closed_form_has_no_queued_lookup(self):
        self.set_point()
        self.attach()
        self.dialog.close()
        QTest.qWait(20)
        self.assertEqual(self.calls, [])
