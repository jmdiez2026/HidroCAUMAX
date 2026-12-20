"""Clark must save the native basin only when all available variants are ready."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QCheckBox, QDialog, QPushButton, QWidget

from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.clark_context import capture
from caumax_consulta.clark_live_project import prepare_live_basin


class _Resolutions:
    busy = False
    _ensure_ready = None

    def __init__(self):
        self.options = [dict(key='100', available=True), dict(key='25', available=True),
                        dict(key='5', available=False)]
        self.last_errors = {}

    def ensure_all(self, callback):
        self._ensure_ready = callback
        self.busy = True
        return True

    def complete(self):
        call = self._ensure_ready
        self.cancel()
        call({'100': {}, '25': {}})

    def cancel(self):
        self.busy = False
        self._ensure_ready = None


class LiveBasinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'cuenca.hidrocuenca'
        d = self.dialog = QDialog()
        self.addCleanup(d.close)
        d._disposed = d._resolution_discovering = d._saving_project = False
        d._surface_valid = True
        d.analysis = SimpleNamespace(geometry_wkb=b'basin', crs_wkt='EPSG:25830', cell_width=100.,
            cell_height=100., cell_count=4878, area_m2=48780000., outlet_x=34., outlet_y=50.)
        d.query = SimpleNamespace(source_kind='rational')
        d._active_resolution_key = '100'
        d._resolution_controller = _Resolutions()
        d._internal_po_controller = SimpleNamespace(busy=False)
        d._drainage_controller = None
        d._drainage_timer = QTimer(d)
        d._basin_hydrology_busy = lambda: False
        d._save_surface_callback = None
        d._close_outlet_selection = Mock()
        d._cache_variant_state = Mock()
        d._set_export_enabled = Mock()
        d._refresh_drainage_controls = Mock()
        d._resolution_options = Mock()
        d.resolution_progress = QWidget(d)
        d.basin_hydrology_widget = QWidget(d)
        d.basin_hydrology_widget.snapshot = lambda: dict(
            basin_fingerprint=basin_fingerprint(d.analysis), po_source='internal')
        d.rational_p0_input = lambda: (basin_fingerprint(d.analysis), 'internal', 24.60)
        d.original_check = QCheckBox(d)
        d.smooth_check = QCheckBox(d)
        d.smoothing_degree = QWidget(d)
        d.save_project_button = QPushButton(d)
        d.report_button = QPushButton(d)
        d.resolution_refresh_button = QPushButton(d)
        d._refresh_basin_hydrology_controls = lambda: d.save_project_button.setEnabled(not d._saving_project)
        d._prepare_resolution_states = lambda cb: setattr(d, '_save_surface_callback', cb)
        d._cancel_save_surfaces = lambda: setattr(d, '_save_surface_callback', None)
        d.save_project = Mock(side_effect=lambda path: path.write_bytes(b'basin'))
        self.context = capture(d)
        self.errors = []

    def start(self):
        return prepare_live_basin(self.dialog, self.path, self.context, self.errors.append)

    def test_single_resolution_and_repeated_cancel(self):
        self.dialog._resolution_controller = None
        cancel = self.start()
        cancel()
        self.assertEqual(self.errors, [None])
        self.dialog.save_project.assert_called_once_with(self.path)

    def test_missing_variants_and_surface_preparation_both_finish_before_saving(self):
        d = self.dialog
        self.start()
        d._cache_variant_state.assert_called_once()
        self.assertTrue(d._saving_project)
        self.assertFalse(d.save_project_button.isEnabled())
        d._resolution_controller.complete()
        d.save_project.assert_not_called()
        self.assertEqual(self.errors, [])
        d._save_surface_callback(None)
        self.assertEqual(self.errors, [None])
        self.assertTrue(d.save_project_button.isEnabled())
        self.assertEqual(self.path.read_bytes(), b'basin')
        d._save_surface_callback('late')
        d.save_project.assert_called_once_with(self.path)
        self.assertEqual(self.errors, [None])

    def test_cancel_during_surfaces_ignores_late_completion(self):
        d = self.dialog
        cancel = self.start()
        d._resolution_controller.complete()
        stale = d._save_surface_callback
        cancel()
        self.assertIsNone(d._save_surface_callback)
        stale(None)
        self.assertEqual(len(self.errors), 1)
        self.assertIn('cancel', self.errors[0])
        self.assertFalse(d._saving_project)
        d.save_project.assert_not_called()

    def test_silent_controller_cancellation_unblocks_the_dialog(self):
        d = self.dialog
        self.start()
        d._resolution_controller.cancel()
        QTest.qWait(400)
        self.assertEqual(len(self.errors), 1)
        self.assertIn('cancel', self.errors[0])
        self.assertFalse(d._saving_project)
        d.save_project.assert_not_called()

    def test_refuse_mismatched_fingerprint_busy_tasks_and_incomplete_variants(self):
        d = self.dialog
        prepare_live_basin(d, self.path, replace(self.context, fingerprint='old'), self.errors.append)
        d._internal_po_controller.busy = True
        self.start()
        d._internal_po_controller.busy = False
        d._resolution_controller.busy = True
        self.start()
        self.assertTrue(d._resolution_controller.busy)
        d._resolution_controller.busy = False
        self.start()
        d._resolution_controller.last_errors['25'] = 'Sin MDT25'
        d._resolution_controller.complete()
        self.assertEqual(len(self.errors), 4)
        self.assertTrue(all(self.errors))
        self.assertIn('MDT25', self.errors[-1])
        self.assertFalse(d._saving_project)
        d.save_project.assert_not_called()

    def test_changed_po_or_resolution_does_not_get_paired_with_old_results(self):
        d = self.dialog
        self.start()
        d._resolution_controller.complete()
        d.analysis.cell_width = 25.
        d._save_surface_callback(None)
        d.analysis.cell_width = 100.
        self.start()
        d._resolution_controller.complete()
        d.rational_p0_input = lambda: (self.context.fingerprint, 'internal', 34.12)
        d._save_surface_callback(None)
        self.assertEqual(len(self.errors), 2)
        self.assertTrue(all(self.errors))
        d.save_project.assert_not_called()

    def test_native_save_error_is_returned_and_controls_unlock(self):
        d = self.dialog
        d.save_project.side_effect = OSError('Sin espacio')
        self.start()
        d._resolution_controller.complete()
        d._save_surface_callback(None)
        self.assertEqual(self.errors, ['Sin espacio'])
        self.assertFalse(d._saving_project)
        self.assertTrue(d.save_project_button.isEnabled())
