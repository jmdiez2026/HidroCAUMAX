"""Exercise the actual QGIS tasks, linked comparison controls and exported GeoTIFFs."""
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.core import QgsApplication
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QMessageBox

from caumax_consulta import burn_po_panel
from caumax_consulta.clc2000 import clipped_edition
from caumax_consulta.satellite_burn_dialog import BurnReviewDialog
import test_internal_po as fixture


class ComparisonDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        f = self.f = fixture.InternalPoTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.configure(20, width=2, height=2)
        clc = clipped_edition(f.clc(('31200', f.land)).features, f.analysis.geometry_wkb, f.wkt)
        basin = self.basin = QDialog()
        self.addCleanup(basin.deleteLater)
        basin.analysis = f.analysis
        basin.query = SimpleNamespace(dem_path=f.dem)
        basin._disposed = basin._resolution_pending = basin._surface_pending = basin._saving_project = False
        basin._surface_valid = True
        basin.basin_hydrology_widget = SimpleNamespace(
            po_soil_choice=lambda: dict(active='hysogs', checked=['hysogs']))
        basin._internal_po_controller = SimpleNamespace(
            clc=SimpleNamespace(result=clc), _overrides={}, project=object(), apply_burn=Mock())
        self.enterContext(patch.object(burn_po_panel, 'inputs', return_value={'hysogs': f.soil}))
        self.enterContext(patch.object(BurnReviewDialog, '_select_background'))
        self.dialog = BurnReviewDialog(
            np.array([[4, 3], [2, -1]], np.int8), f.transform, f.wkt, f.folder,
            ['2026-07-23', '2026-09-08'], basin_source=lambda: basin)
        self.dialog.show()
        self.app.processEvents()
        self.panel = self.dialog.po_panel
        self.panel.calculate()
        self.wait_for(lambda: self.panel.task is None)
        self.assertIsNotNone(self.panel.result, self.panel.status.text())
        self.assertFalse(self.panel.generate_button.isEnabled())
        self.dialog.review.confirm_pending()
        self.dialog.editor.refresh()
        self.assertTrue(self.panel.generate_button.isEnabled())
        self.assertGreater(self.panel.generate_button.x(), self.panel.apply_button.geometry().right())

    def tearDown(self):
        self.dialog._saved_history = len(self.dialog.review.history)
        self.dialog.close()
        self.dialog.deleteLater()
        self.app.processEvents()

    def wait_for(self, condition):
        until = time.monotonic() + 10
        while not condition() and time.monotonic() < until:
            QTest.qWait(20)
        self.assertTrue(condition())

    def open_comparison(self):
        self.panel.generate_button.click()
        view = self.panel.comparison
        self.assertIsNotNone(view)
        self.wait_for(lambda: view._task is None)
        self.assertTrue(view.zones, view.status.text())
        return view

    def test_comparison_and_independent_exports(self):
        view = self.open_comparison()
        self.assertIn('31,00 mm', view.status.text())
        self.assertIn('18,50 mm', view.status.text())
        self.assertIn('−12,50 mm', view.status.text())
        self.assertIn('50,0 %', view.balance_labels['loss'].text())
        for mode in ('swipe', 'pair', 'a', 'b', 'diff'):
            view.compare._buttons[mode].click()
            self.assertEqual(view.compare._viewer.mode, mode)
            self.assertFalse(view.compare.grab().isNull())
        view.zone.setCurrentText('Zona quemada')
        self.assertIn('100,0 %', view.balance_labels['loss'].text())
        self.assertIsNotNone(view.compare._viewer.emphasis)
        view.tolerance.setValue(25.)
        self.assertIn('100,0 %', view.balance_labels['stable'].text())
        view.expand_view.click()
        self.assertTrue(view.interpretation.isHidden())
        view.emphasize.click()
        self.assertIsNone(view.compare._viewer.emphasis)
        view.compare.zoom_in.click()
        self.assertGreater(view.compare._viewer.zoom, 1)
        view.compare.zoom_fit.click()
        self.assertEqual(view.compare._viewer.zoom, 1)
        for button, name in ((view.save_initial, 'antes'), (view.save_supervised, 'despues'),
                             (view.export, 'zonas.csv')):
            with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.f.folder / name), '')):
                button.click()
        self.assertIn('Zona quemada', (self.f.folder / 'zonas.csv').read_text(encoding='utf-8-sig'))
        for name, array in (('antes.tif', [[31, 31], [31, 31]]), ('despues.tif', [[6, 6], [31, 31]])):
            ds = gdal.Open(str(self.f.folder / name))
            np.testing.assert_array_equal(ds.ReadAsArray(), array)
            self.assertEqual(ds.GetGeoTransform(), self.f.transform)
            self.assertTrue(ds.GetSpatialRef().IsSame(self.f.crs))
            self.assertIsNotNone(ds.GetRasterBand(1).GetNoDataValue())
            ds = None
        self.basin._internal_po_controller.apply_burn.assert_not_called()
        view.reject()
        self.assertIsNone(self.panel.comparison)

    def test_reclassification_closes_the_old_comparison(self):
        view = self.open_comparison()
        self.dialog.review.assign(self.dialog.review.class_mask(3), 0)
        self.dialog.editor.refresh()
        self.assertTrue(view._closed)
        self.assertIsNone(self.panel.comparison)
        self.assertFalse(self.panel.generate_button.isEnabled())
        self.panel.timer.stop()

    def test_no_overwrite_or_stale_export(self):
        view = self.open_comparison()
        path = self.f.folder / 'conservar.tif'
        path.write_bytes(b'original')
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')), \
                patch.object(QMessageBox, 'question', return_value=QMessageBox.No):
            view.save_initial.click()
        self.assertEqual(path.read_bytes(), b'original')

        def switch_basin(*args, **kwargs):
            self.basin.analysis = object()
            return str(self.f.folder / 'invalido.tif'), ''

        with patch.object(QFileDialog, 'getSaveFileName', side_effect=switch_basin):
            view.save_supervised.click()
        self.assertFalse((self.f.folder / 'invalido.tif').exists())
        self.assertIsNone(self.panel.comparison)
        self.panel.timer.stop()
