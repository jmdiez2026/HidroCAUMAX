"""Resume a fire review without a network request or an automatic change to basin P₀."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import osr
from qgis.core import QgsApplication

from caumax_consulta.satellite_burn_dialog import BurnReviewDialog
from caumax_consulta.satellite_review_state import snapshot_review, restore_review, remember_review, reopen_review


class TestSatelliteReviewState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        grid = dict(gt=(300000., 20., 0., 4500000., 0., -20.), wkt=ref.ExportToWkt())
        days = ['2025-07-07','2025-08-07']
        classes = np.array([[0,2,3],[4,2,-1]],np.int8)
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        result = dict(grid=grid, folder=folder, boundary='study',
                      fire_classification=dict(days=days, classes=classes, score=None))
        self.view = BurnReviewDialog(classes,grid['gt'],grid['wkt'],folder,days)
        self.dialog = SimpleNamespace(_burn_review=self.view, _burn_result=result,
                                      iface=SimpleNamespace(mainWindow=lambda:None), _burn_basin_provider=lambda _:None)
        self.dialog._show_burn_review = self.show
        self.background = self.enterContext(patch.object(BurnReviewDialog,'_select_background'))
        self.show(self.view)
        self.view.view.setCurrentIndex(self.view.view.findData('reviewed'))
        self.view.review.assign(classes==2,4)
        self.view.review.confirm_pending()
        self.view.tool.setCurrentIndex(self.view.tool.findData('polygon'))
        self.view.action.setCurrentIndex(self.view.action.findData('revert'))
        self.view.class_transparency_slider.setValue(73)
        self.view.editor._points = [(0.,0.), (1.,0.), (1.,1.)]
        self.view._background_slot = self.view._background_loaded = 'A'
        self.view.editor.set_background(np.full((4,4,5),255,np.uint8),(-1.,-1.),1)
        self.background.reset_mock()

    def show(self, view):
        view.show()
        self.dialog._burn_review = view
        self.addCleanup(view.deleteLater)
        self.addCleanup(view.hide)

    def test_roundtrip(self):
        state = snapshot_review(self.dialog)
        self.dialog._burn_review = None
        restore_review(self.dialog, state)
        other = self.dialog._burn_review
        self.background.assert_not_called()
        self.assertEqual(other.review.history,self.view.review.history)
        self.assertFalse(other.has_unsaved_changes())
        np.testing.assert_array_equal(other.review.reviewed,self.view.review.reviewed)
        np.testing.assert_array_equal(other.review.status,self.view.review.status)
        self.assertEqual(other.editor._points,self.view.editor._points)
        self.assertEqual(other.editor.class_transparency,73)
        self.assertEqual(other.action.currentData(),'revert')
        self.assertEqual(other._background_loaded,'A')
        self.assertTrue(other.editor._background_visible)
        self.assertEqual(other.editor.transform().m11(),self.view.editor.transform().m11())

    def test_closed_and_discarded(self):
        remember_review(self.dialog, self.view)
        self.dialog._burn_review = None
        self.assertIsNone(snapshot_review(self.dialog))
        self.view._saved_history=len(self.view.review.history)
        remember_review(self.dialog, self.view)
        state=snapshot_review(self.dialog)
        self.assertFalse(state['opened'])
        restore_review(self.dialog,state)
        self.assertIsNone(self.dialog._burn_review)
        self.assertTrue(reopen_review(self.dialog))
        self.background.assert_not_called()
        self.assertEqual(self.dialog._burn_review.review.history, self.view.review.history)

    def test_invalid_nodata(self):
        state = snapshot_review(self.dialog)
        state['reviewed'][1,2]=3
        with self.assertRaises(ValueError):
            restore_review(self.dialog,state)
