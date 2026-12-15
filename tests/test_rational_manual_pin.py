"""Handover of a live manual IC-5.2 analysis when CAUMAX closes."""
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt
from qgis.PyQt.QtWidgets import QFileDialog, QMainWindow, QMessageBox
from qgis.core import QgsApplication
from qgis.gui import QgsMapCanvas

from test_rational_layers_bridge import RationalMethodDialog
from caumax_consulta.rational_layers_bridge import RationalLayersBridge
from caumax_consulta.session_store import load_session


class ManualPinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = QSettings(str(self.folder / 'pin.ini'), QSettings.IniFormat)
        self.enterContext(patch('caumax_consulta.analysis_pin.QSettings', return_value=settings))
        module = ModuleType(RationalMethodDialog.__module__)
        self.enterContext(patch.dict(sys.modules, {module.__name__: module}))
        self.host = QMainWindow()
        canvas = QgsMapCanvas(self.host)
        self.source = RationalMethodDialog(self.host)
        self.source.setAttribute(Qt.WA_DontShowOnScreen)
        self.source.setAttribute(Qt.WA_DeleteOnClose)
        self.source.show()
        self.bridge = RationalLayersBridge(SimpleNamespace(mainWindow=lambda: self.host,
                                                           mapCanvas=lambda: canvas))
        self.bridge.start()
        self.binding = self.bridge._bindings[id(self.source)]
        self.binding.manual_button.click()
        self.panel = self.binding.manual_mode.panel
        self.binding.basin_button.click()
        self.storm = self.panel._storm
        self.flush()

    def flush(self):
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def tearDown(self):
        self.bridge.stop()
        self.flush()
        sip.delete(self.host)

    def test_default_follows_native_close_but_not_temporary_hide(self):
        self.assertFalse(self.storm.pin_button.isChecked())
        self.source.hide()
        self.flush()
        self.assertFalse(self.storm._disposed)
        self.source.show()
        self.panel.close_button.click()
        self.flush()
        self.assertTrue(sip.isdeleted(self.storm))
        self.assertFalse(self.bridge._pinned_manual)

    def test_pinned_study_remains_editable_and_savable_after_source_deletion(self):
        for key, text in dict(area='3', tc='0,5', pd='86,81', torrentiality='10',
                              p0='8,27', beta='1', ft='1').items():
            self.panel.fields[key].setText(text)
        self.storm.pin_button.click()
        self.storm.analysis_tabs.setCurrentIndex(self.storm.RAIN)
        self.storm.resize(640, 490)
        self.storm.move(50, 60)
        self.flush()
        bounds = self.storm.geometry()
        self.source.reject()
        self.flush()
        self.assertTrue(sip.isdeleted(self.source))
        self.assertTrue(self.storm.isVisible())
        self.assertTrue(self.storm.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertEqual(self.storm.geometry(), bounds)
        self.assertTrue(self.panel.isHidden())
        self.assertEqual(self.storm.analysis_tabs.currentIndex(), self.storm.RAIN)
        table = self.storm.hydrology.basin_hydrology_widget.rainfall_table
        table.edits_requested.emit({100: 78.})
        self.assertEqual(self.storm.result.values['pd'], 78.)
        path = self.folder / 'manual.hidrocuenca'
        with patch('caumax_consulta.portable_project.results_directory', return_value=self.folder), \
                patch('caumax_consulta.consultation_paths.application_directory', return_value=self.folder), \
                patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')), \
                patch.object(QMessageBox, 'warning') as warning:
            self.storm.save_project_button.click()
            warning.assert_not_called()
        saved = load_session(path, allow_manual=True)
        self.assertIn(['pd', 100, 78.], saved['series_edits'])
        self.storm.close()
        self.flush()
        self.assertTrue(sip.isdeleted(self.panel))
        self.assertTrue(sip.isdeleted(self.storm))
        self.assertFalse(self.bridge._pinned_manual)

    def test_switch_to_automatic_still_discards_the_pinned_manual_form(self):
        self.storm.pin_button.click()
        self.binding.manual_button.click()
        self.flush()
        self.assertTrue(self.source.isVisible())
        self.assertTrue(sip.isdeleted(self.storm))
        self.assertFalse(self.bridge._pinned_manual)

    def test_unpin_and_reopen_while_caumax_is_active_keeps_the_same_form(self):
        self.storm.pin_button.click()
        self.storm.close()
        self.binding.basin_button.click()
        self.assertIs(self.storm, self.panel._storm)
        self.assertTrue(self.storm.pin_button.isChecked())
        self.storm.pin_button.click()
        self.source.close()
        self.flush()
        self.assertTrue(sip.isdeleted(self.storm))
        self.assertFalse(self.bridge._pinned_manual)

    def test_already_closed_analysis_does_not_reopen(self):
        self.storm.pin_button.click()
        self.storm.close()
        self.source.close()
        self.flush()
        self.assertTrue(sip.isdeleted(self.storm))
        self.assertFalse(self.bridge._pinned_manual)

    def test_stop_releases_a_pinned_study_even_without_native_finished(self):
        self.storm.pin_button.click()
        sip.delete(self.source)
        self.flush()
        self.assertTrue(self.storm.isVisible())
        self.storm.hide()
        self.bridge.stop()
        self.flush()
        self.assertTrue(sip.isdeleted(self.storm))
        self.assertTrue(sip.isdeleted(self.panel))
