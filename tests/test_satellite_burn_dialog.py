"""Headless QGIS Qt, GeoTIFF export, polygon review and reopening."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import numpy as np
from osgeo import osr, gdal
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QPushButton, QMessageBox
from qgis.PyQt.QtCore import Qt, QPointF
from qgis.PyQt.QtTest import QTest
from caumax_consulta.satellite_burn_dialog import BurnReviewDialog, polygon_mask, EDITOR_GREY
from caumax_consulta.satellite_burn_io import export_review, load_review
from caumax_consulta.satellite_burn_review import EXCLUDED, NO_DATA


class ReviewDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def test_sentinel_b_background_uses_exact_date_and_preserves_review(self):
        import json,time
        from caumax_consulta.satellite_burn_background import expanded_grid,load_background,background_selection
        crs=osr.SpatialReference();crs.ImportFromEPSG(25830)
        grid=dict(width=10,height=8,gt=(400000,20,0,4500000,0,-20),wkt=crs.ExportToWkt())
        original=np.full((8,10),3,np.int8);original[:,0]=NO_DATA
        dates=['2025-07-01','2025-08-01']
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            (folder/'consulta.json').write_text(json.dumps({'observations':[
                {'label':'A','day':dates[1]},
                {'label':'B','day':dates[0],'acquisitions':[{'id':'exact-scene'}]}]}))
            self.assertEqual(background_selection(folder,dates),(dates[0],('exact-scene',),True))
            expanded,offset,factor=expanded_grid(grid)
            scene={'date':dates[0],'items':[{'id':'exact-scene'},{'id':'another'}]}
            rgba=np.full((4,expanded['height'],expanded['width']),150,np.uint8);rgba[3]=255
            with patch('caumax_consulta.satellite_sentinel.search',return_value=[scene]) as search, \
                    patch('caumax_consulta.satellite_sentinel.fetch',return_value=rgba) as fetch:
                restored,off,scale=load_background(folder,grid,dates[0],('exact-scene',),lambda:False,lambda _:None)
                np.testing.assert_array_equal(restored,rgba);self.assertEqual(off,offset);self.assertEqual(scale,factor)
                args=search.call_args.args;self.assertEqual(args[2:4],(dates[0],dates[0]))
                self.assertEqual(fetch.call_args.args[1]['items'],[{'id':'exact-scene'}])
                self.assertFalse(fetch.call_args.args[3])
                dialog=BurnReviewDialog(original,grid['gt'],grid['wkt'],folder,dates)
                self.assertIn('Color natural B',dialog.background_check.text())
                dialog.show();self.app.processEvents()
                dialog.background_check.setChecked(True)
                deadline=time.monotonic()+5
                while dialog._background_task is not None and time.monotonic()<deadline:QTest.qWait(20)
                self.assertIsNone(dialog._background_task)
                self.assertTrue(dialog.editor._background_item.isVisible())
                self.assertEqual(dialog.editor._image_item.pixmap().toImage().pixelColor(0,0).alpha(),0)
                self.assertEqual(dialog.editor._image_item.pixmap().toImage().pixelColor(1,1).alpha(),180)
                np.testing.assert_array_equal(dialog.review.automatic,original)
                np.testing.assert_array_equal(dialog.review.reviewed,original)
                dialog.background_check.setChecked(False)
                self.assertFalse(dialog.editor._background_item.isVisible())
                self.assertEqual(dialog.editor._image_item.pixmap().toImage().pixelColor(0,0).getRgb()[:3],EDITOR_GREY)
                self.assertFalse(dialog.has_unsaved_changes())
                dialog.close()
                # The second request used the georeferenced cache.
                self.assertEqual(fetch.call_count,1)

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
            dialog.tool.setCurrentIndex(dialog.tool.findData('polygon'))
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

    def test_polygon_vertices_in_visual_margin_preserve_original_grid(self):
        crs=osr.SpatialReference(); crs.ImportFromEPSG(25830)
        original=np.zeros((80,100),np.int8)
        original[0:10,0:15]=NO_DATA
        transform=(400000,20,0,4500000,0,-20)
        with tempfile.TemporaryDirectory() as temp:
            dialog=BurnReviewDialog(original,transform,crs.ExportToWkt(),
                       temp,['2025-07-01','2025-08-01'])
            dialog.show(); self.app.processEvents()
            editor=dialog.editor
            editor.fit()
            canvas=editor.sceneRect()
            self.assertAlmostEqual(canvas.left(),-20)
            self.assertAlmostEqual(canvas.right(),120)
            self.assertAlmostEqual(canvas.top(),-16)
            self.assertAlmostEqual(canvas.bottom(),96)
            self.assertEqual(editor._margin_item.brush().color().getRgb()[:3],EDITOR_GREY)
            self.assertEqual(editor._image_item.pixmap().toImage().pixelColor(0,0).getRgb()[:3],EDITOR_GREY)
            self.assertEqual(editor._image_item.pixmap().width(),100)
            self.assertEqual(editor._image_item.pixmap().height(),80)
            dialog.tool.setCurrentIndex(dialog.tool.findData('polygon'))
            dialog.class_choice.setCurrentIndex(dialog.class_choice.findData(4))
            # Real mouse events in the grey area, with all vertices outside the raster.
            vertices=[(-10,-8),(110,-8),(110,88),(-10,88)]
            for x,y in vertices:
                pos=editor.mapFromScene(QPointF(x,y))
                self.assertTrue(editor.viewport().rect().contains(pos))
                QTest.mouseClick(editor.viewport(),Qt.LeftButton,pos=pos)
            self.assertEqual(len(editor._points),4)
            self.assertLess(editor._points[0][0],0)
            dialog.apply_selection.click()
            expected=np.where(original==NO_DATA,NO_DATA,4)
            np.testing.assert_array_equal(dialog.review.reviewed,expected)
            np.testing.assert_array_equal(dialog.review.automatic,original)
            self.assertEqual(dialog.review.history[-1]['pixels'],int((original!=NO_DATA).sum()))
            self.assertEqual(dialog.grid['gt'],transform)
            self.assertEqual((dialog.grid['width'],dialog.grid['height']),(100,80))
            # A polygon completely outside the raster must not make any edit.
            for x,y in [(-18,-10),(-5,-10),(-5,88),(-18,88)]:
                QTest.mouseClick(editor.viewport(),Qt.LeftButton,pos=editor.mapFromScene(QPointF(x,y)))
            self.assertEqual(len(editor._points),4)
            dialog.apply_selection.click()
            self.assertEqual(len(dialog.review.history),1)
            np.testing.assert_array_equal(dialog.review.reviewed,expected)
            # Check refresh leaves scene and data coordinates stable.
            self.assertEqual(editor.sceneRect(),canvas)
            folder=export_review(temp,dialog.review,dialog.score,dialog.grid,dialog.dates)
            ds=gdal.Open(str(folder/'clasificacion_supervisada.tif'))
            self.assertEqual((ds.RasterXSize,ds.RasterYSize),(100,80))
            self.assertEqual(ds.GetGeoTransform(),transform)
            np.testing.assert_array_equal(ds.ReadAsArray(),np.where(original==NO_DATA,255,4))
            ds=None
            dialog._saved_history=len(dialog.review.history)
            dialog.close()

    def test_class_review_legend_and_removed_catalogue_controls(self):
        crs=osr.SpatialReference(); crs.ImportFromEPSG(25830)
        original=np.array([[0,1,2,3,4,NO_DATA], [0,1,2,3,4,0]],np.int8)
        with tempfile.TemporaryDirectory() as temp:
            bounds=[-5,36.8,-4.8,37]
            dialog=BurnReviewDialog(original,(400000,20,0,4500000,0,-20),crs.ExportToWkt(),
                       temp,['2025-07-01','2025-08-01'],provenance={'bounds':bounds,'ready':True,
                       'catalogue_queries':[{'old':True}]})
            dialog.show(); self.app.processEvents()
            self.assertEqual([dialog.tool.itemText(i) for i in range(dialog.tool.count())],
                             ['Por Clase', 'Por Polígono'])
            self.assertFalse(hasattr(dialog,'brush'))
            self.assertTrue(dialog.source_class.isVisible())
            self.assertFalse(dialog.clear_selection.isVisible())
            self.assertEqual(dialog.provenance['catalogue_queries'],[{'old':True}])
            buttons=[b.text() for b in dialog.findChildren(QPushButton)]
            for label in ('Actualizar fuentes externas','Ver resultados de fuentes','Calibración histórica'):
                self.assertNotIn(label,buttons)
            from qgis.PyQt.QtWidgets import QLabel
            labels=[b.text() for b in dialog.findChildren(QLabel)]
            self.assertIn('Probable · Cambia P₀',labels)
            self.assertIn('Altamente probable · Cambia P₀',labels)
            self.assertIn('Poco probable · Mantiene P₀',labels)
            dialog.source_class.setCurrentIndex(dialog.source_class.findData(2))
            dialog.class_choice.setCurrentIndex(dialog.class_choice.findData(3))
            with patch.object(QMessageBox,'question',return_value=QMessageBox.No):
                dialog.apply_selection.click()
            np.testing.assert_array_equal(original, dialog.review.reviewed)
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes) as confirm:
                dialog.apply_selection.click()
            self.assertIn('4 píxeles',confirm.call_args.args[2])
            np.testing.assert_array_equal(dialog.review.reviewed,
                [[0,3,3,3,4,NO_DATA],[0,3,3,3,4,0]])
            np.testing.assert_array_equal(original,dialog.review.automatic)
            self.assertEqual(dialog.review.history[-1]['pixels'],4)
            self.assertIn('4 revisados',dialog.status.text())
            # The next operation uses current classes, not the original snapshot.
            dialog.source_class.setCurrentIndex(dialog.source_class.findData(3))
            dialog.class_choice.setCurrentIndex(dialog.class_choice.findData(2))
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
                dialog.apply_selection.click()
            self.assertEqual(int(np.count_nonzero(dialog.review.reviewed==2)),6)
            dialog.view.setCurrentIndex(dialog.view.findData('automatic'))
            self.assertFalse(dialog.apply_selection.isEnabled())
            dialog.view.setCurrentIndex(dialog.view.findData('reviewed'))
            dialog.tool.setCurrentIndex(dialog.tool.findData('polygon'))
            self.assertFalse(dialog.source_class.isVisible())
            self.assertTrue(dialog.clear_selection.isVisible())
            self.assertEqual(dialog.apply_selection.text(),'Aplicar polígono')
            dialog._saved_history=len(dialog.review.history); dialog.close()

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
