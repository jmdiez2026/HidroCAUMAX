"""Reopen a supervised NBR study from the main satellite dialog without its sources."""
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
from qgis.PyQt.QtCore import Qt

from caumax_consulta import satellite_dialog as ui
from caumax_consulta.satellite_burn_review import CORRECTED, EXCLUDED, NO_DATA
from caumax_consulta.satellite_review_state import snapshot_review
import test_satellite_dialog as fixtures


class SupervisionRoundTripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.DialogTests.setUpClass()

    def setUp(self):
        self.fx = fixtures.DialogTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.addCleanup(self.fx.tearDown)

    def open_from_main(self, path):
        fx = self.fx
        fx.d.dispose()
        fx.d.close()
        fx.d = dialog = ui.SatelliteDialog(fx.iface)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        dialog.folder.setText(fx.temp.name)
        with patch.object(ui.QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            dialog.open_satellite.click()
            job = fx.complete()
        self.assertEqual(job.mode, 'archive_open')
        self.assertFalse(job.error, job.error)
        self.assertFalse(dialog._search_timer.isActive())
        self.assertEqual(dialog.product.currentData(), 's2_nbr')
        self.assertEqual((dialog.first.date(), dialog.last.date()), self.date_range)
        self.assertTrue(dialog.mask.isChecked())
        self.assertEqual([dialog.date_a.currentData(), dialog.date_b.currentData()], self.days)
        self.assertEqual(dialog._area.basin_polygon, self.basin)
        self.assertEqual(dialog._area.buffer_m, 100)
        self.assertEqual(dialog._query_result['previews'], self.previews)
        for name, image in self.images.items():
            self.assertEqual((dialog._output / name).read_bytes(), image)
        self.assertTrue(dialog.burn_review.isEnabled())
        # A saved classification opens automatically, with no second download.
        restored = dialog._burn_review
        self.assert_review(restored)
        dialog.burn_review.click()
        self.assertIs(dialog._burn_review, restored)
        return dialog

    def assert_review(self, view):
        self.assertIsNotNone(view)
        view.po_panel.timer.stop()
        self.assertEqual(view.dates, self.days)
        self.assertEqual(view.view.currentData(), 'reviewed')
        self.assertFalse(view.has_unsaved_changes())
        for key in ('automatic', 'reviewed', 'status'):
            np.testing.assert_array_equal(getattr(view.review, key), self.expected[key])
        self.assertEqual(view.review.history, self.expected['history'])
        self.assertEqual(view._background_loaded, 'B')
        self.assertEqual(view.editor._background_item.pixmap().toImage(), self.background)
        self.assertIsNotNone(view.po_panel.archived)
        perimeter = view.po_panel.archived.perimeter
        self.assertEqual(perimeter['dates'], self.days)
        self.assertGreater(perimeter['burned_km2'], 0)
        self.assertLess(perimeter['observed_pct'], 100)
        self.assertTrue(view.po_panel.show_button.isEnabled())
        if hasattr(self, 'perimeter'):
            self.assertEqual(perimeter, self.perimeter)
        self.perimeter = perimeter

    def test_save_review_open_main_reclassify_resave_main(self):
        fx = self.fx
        view = fx._open_fire_review()
        view.po_panel.timer.stop()
        # Start with a saved query that only has the unedited proposal.
        path = fx._save_from_review('Incendio')
        self.assertFalse(view.review.history)
        view.view.setCurrentIndex(view.view.findData('reviewed'))
        # Simulate the Sentinel background task completing with a local RGB image.
        rgba = np.full((4, *view.review.automatic.shape), 140, np.uint8)
        rgba[0], rgba[3] = 45, 255
        task = view._background_task
        task.result = (rgba, (0., 0.), 1.)
        task.finished(True)
        self.background = view.editor._background_item.pixmap().toImage().copy()
        # Exclude a patch in the basin, leaving both burned and unobserved pixels.
        mask = np.zeros_like(view.review.automatic, dtype=bool)
        y, x = np.array(mask.shape) // 2
        mask[y:y+3, x:x+3] = True
        view.class_choice.setCurrentIndex(view.class_choice.findData(EXCLUDED))
        self.assertTrue(view.editor._apply(mask))
        self.expected = view.review.snapshot()
        self.assertTrue(np.all(view.review.status[mask] == CORRECTED))
        self.assertTrue(np.all(view.review.reviewed[mask] == EXCLUDED))
        self.assertTrue(np.any(view.review.automatic == NO_DATA))
        self.date_range = fx.d.first.date(), fx.d.last.date()
        self.days = list(view.dates)
        self.basin = fx.d._area.basin_polygon
        result = fx.d._query_result
        self.images = {p.relative_to(fx.d._output): p.read_bytes() for p in fx.d._output.rglob('*.tif')}
        self.previews = [image.copy() for image in result['previews']]
        with patch.object(ui.QMessageBox, 'question', return_value=ui.QMessageBox.Yes) as confirm:
            self.assertEqual(fx._save_from_review('Incendio'), path)
            confirm.assert_called_once()
        fx.d._output.rename(Path(fx.temp.name) / 'sin_originales')
        fx.project.removeMapLayer(fx.layer.id())

        dialog = self.open_from_main(path)
        dialog._burn_review.close()
        self.assertIsNone(dialog._burn_review)
        dialog.burn_review.click()
        self.assert_review(dialog._burn_review)
        dialog._burn_review.close()
        copy = path.with_name('Copia.hidrosatelite')
        with patch.object(ui.QFileDialog, 'getSaveFileName', return_value=(str(copy), '')):
            dialog.save_satellite.click()
            job = fx.complete()
        self.assertEqual(job.mode, 'archive_save')
        self.assertFalse(job.error, job.error)
        reopened = self.open_from_main(copy)
        # A previous perimeter cannot describe a different pixel classification.
        panel = reopened._burn_review.po_panel
        with patch.object(panel, 'last_classes', self.expected['automatic']):
            self.assertNotIn('perimeter', snapshot_review(reopened))
