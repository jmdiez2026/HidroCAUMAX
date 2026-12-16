"""Headless QGIS Qt, GeoTIFF export, polygon review and reopening."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import numpy as np
from osgeo import osr, gdal
from qgis.core import QgsApplication
from caumax_consulta.satellite_burn_dialog import BurnReviewDialog, polygon_mask
from caumax_consulta.satellite_burn_io import export_review, load_review
from caumax_consulta.satellite_burn_review import EXCLUDED, NO_DATA


class ReviewDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def test_polygon_export_reopen_and_automatic_immutable(self):
        crs = osr.SpatialReference(); crs.ImportFromEPSG(25830)
        grid = dict(width=3, height=2, gt=(400000,20,0,4500000,0,-20), wkt=crs.ExportToWkt())
        original = np.array([[0,1,2],[3,4,NO_DATA]], np.int8)
        dates = ['2025-07-01', '2025-08-01']
        with tempfile.TemporaryDirectory() as temp:
            dialog = BurnReviewDialog(original, grid['gt'], grid['wkt'], temp, dates,
                                      score=np.array([[0,.2,.4],[.6,.8,np.nan]]))
            dialog.show(); self.app.processEvents()
            self.assertFalse(dialog.editor._image_item.pixmap().isNull())
            self.assertEqual(dialog.editor.class_code, dialog.class_choice.currentData())
            dialog.editor._points = [(0,0),(2,0),(2,1),(0,1)]
            dialog.editor.class_code = EXCLUDED
            dialog.editor.apply_polygon()
            np.testing.assert_array_equal(dialog.review.automatic, original)
            np.testing.assert_array_equal(dialog.review.reviewed, [[EXCLUDED,EXCLUDED,2],[3,4,NO_DATA]])
            first = export_review(temp, dialog.review, dialog.score, grid, dates)
            second = export_review(temp, dialog.review, dialog.score, grid, dates)
            self.assertNotEqual(first, second)
            reopened = load_review(first, original, grid, dates, temp)
            np.testing.assert_array_equal(reopened.reviewed, dialog.review.reviewed)
            np.testing.assert_array_equal(reopened.status, dialog.review.status)
            self.assertTrue((first / 'puntuacion_evidencia_heuristica.tif').exists())
            ds = gdal.Open(str(first / 'clasificacion_supervisada.tif'))
            np.testing.assert_array_equal(ds.ReadAsArray(), [[254,254,2],[3,4,255]])
            self.assertIsNotNone(ds.GetRasterBand(1).GetRasterColorTable())
            ds = None
            standalone = BurnReviewDialog.from_saved(first)
            np.testing.assert_array_equal(standalone.review.reviewed, dialog.review.reviewed)
            standalone.close()
            self.assertEqual(polygon_mask((2,3), [(0,0),(2,0),(2,1),(0,1)]).sum(), 2)
            with self.assertRaises(ValueError):
                load_review(first, np.zeros_like(original), grid, dates, temp)
            dialog._saved_history = len(dialog.review.history)
            dialog.close()

    def test_catalogue_result_is_context_and_keeps_classes(self):
        from caumax_consulta.satellite_firms_dialog import FireCataloguesTask
        crs=osr.SpatialReference(); crs.ImportFromEPSG(25830)
        original=np.array([[0,4],[2,1]],np.int8)
        with tempfile.TemporaryDirectory() as temp:
            bounds=[-5,36.8,-4.8,37]
            dialog=BurnReviewDialog(original,(400000,20,0,4500000,0,-20),crs.ExportToWkt(),
                       temp,['2025-07-01','2025-08-01'],provenance={'bounds':bounds,'ready':True})
            with patch.object(dialog,'_query_catalogues') as query:
                dialog.show(); self.app.processEvents()
                query.assert_called_once()
            task=FireCataloguesTask(dialog.dates,bounds,dialog._catalogues_finished)
            dialog._catalogue_task=task
            task.rows=[dict(source='effis',name='EFFIS',status='queried',rows=[],scope='catalogue',limited=False,note='context',links=[])]
            task.finished(True)
            self.assertTrue(dialog.catalogue_results.isEnabled())
            self.assertEqual(dialog.provenance['catalogue_queries'][0]['sources'][0]['source'],'effis')
            np.testing.assert_array_equal(original,dialog.review.automatic)
            np.testing.assert_array_equal(original,dialog.review.reviewed)
            self.assertFalse(dialog._official_link('file:///etc/passwd'))
            self.assertFalse(dialog._official_link('https://datos.gob.es.evil.example/'))
            self.assertTrue(dialog._official_link('https://datos.gob.es/es/catalogo'))
            dialog._context_dirty=False; dialog.close()

    def test_firms_context_does_not_change_automatic_or_reviewed(self):
        from caumax_consulta.satellite_firms_dialog import FirmsTask
        crs = osr.SpatialReference(); crs.ImportFromEPSG(4326)
        original = np.array([[0, 4], [2, 1]], np.int8)
        with tempfile.TemporaryDirectory() as temp:
            dialog = BurnReviewDialog(original, (-5, .1, 0, 37, 0, -.1), crs.ExportToWkt(),
                                      temp, ['2025-07-01', '2025-08-01'],
                                      provenance={'bounds': [-5, 36.8, -4.8, 37]})
            task = FirmsTask(dialog.provenance['bounds'], '2025-07-15', 'VIIRS_NOAA20_SP',
                             'secret', dialog._firms_finished)
            dialog._firms_task = task
            with patch('caumax_consulta.satellite_firms_dialog.fetch_firms_day',
                       return_value=[dict(latitude=36.95, longitude=-4.95)]):
                self.assertTrue(task.run())
            self.assertIsNone(task._key)
            task.finished(True)
            self.assertEqual(len(dialog._markers), 1)
            np.testing.assert_array_equal(dialog.review.automatic, original)
            np.testing.assert_array_equal(dialog.review.reviewed, original)
            self.assertNotIn('secret', str(dialog.provenance))
            dialog._context_dirty = False
            dialog.close()
