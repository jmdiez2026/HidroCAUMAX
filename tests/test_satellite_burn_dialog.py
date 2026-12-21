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

    def setUp(self):
        if self._testMethodName != 'test_sentinel_background_scenarios_and_transparency':
            self.enterContext(patch.object(BurnReviewDialog, '_select_background'))

    def test_model_a_icons_and_removed_external_controls(self):
        from qgis.PyQt.QtWidgets import QLabel
        from caumax_consulta.satellite_burn_icons import review_icon
        crs=osr.SpatialReference();crs.ImportFromEPSG(25830)
        original=np.array([[0,2,3,4]],np.int8)
        with tempfile.TemporaryDirectory() as temp:
            dialog=BurnReviewDialog(original,(400000,20,0,4500000,0,-20),crs.ExportToWkt(),
                       temp,['2025-07-01','2025-08-01'],basin_source=lambda:None)
            dialog.show();self.app.processEvents()
            def check(icon,name):
                self.assertFalse(icon.isNull(),name)
                self.assertEqual(icon.pixmap(32,32).toImage(),review_icon(name).pixmap(32,32).toImage())
            self.assertEqual(dialog.view.currentData(), 'automatic')
            self.assertEqual(dialog.editor.view_kind, 'automatic')
            for control in (dialog.tool,dialog.action,dialog.source_class,dialog.class_choice,dialog.apply_selection):
                self.assertFalse(control.isEnabled())
            self.assertEqual(dialog.view.currentText(), 'Automática')
            self.assertEqual([dialog.view.itemData(i) for i in range(dialog.view.count())],
                             ['reviewed','automatic','status'])
            for index,icon in enumerate(('review','automatic','status')):
                check(dialog.view.itemIcon(index),icon)
            dialog.view.setCurrentIndex(dialog.view.findData('reviewed'))
            for control in (dialog.tool,dialog.action,dialog.source_class,dialog.class_choice):
                self.assertTrue(control.isEnabled())
            for combo,names in ((dialog.tool,['classes','polygon']),
                                (dialog.action,['assign','revert']),
                                (dialog.source_class,['old_0','old_2','old_3','old_4','old_excluded']),
                                (dialog.class_choice,['new_0','new_2','new_3','new_4','new_excluded'])):
                self.assertEqual(combo.count(),len(names))
                for i,name in enumerate(names):check(combo.itemIcon(i),name)
            for button,name in ((dialog.po_panel.show_button,'boundary'),
                                (dialog.po_panel.apply_button,'applypo'),
                                (dialog.apply_selection,'apply')):
                check(button.icon(),name)
            fit=next(b for b in dialog.findChildren(QPushButton) if b.text()=='Ajustar imagen')
            check(fit.icon(),'fit')
            dialog.tool.setCurrentIndex(dialog.tool.findData('polygon'))
            self.assertEqual([dialog.action.itemData(i) for i in range(dialog.action.count())],
                             ['confirm','revert','assign'])
            check(dialog.action.itemIcon(0),'confirm')
            check(dialog.action.itemIcon(1),'revert')
            check(dialog.action.itemIcon(2),'assign')
            check(dialog.apply_selection.icon(),'applypolygon')
            check(dialog.clear_selection.icon(),'clear')
            self.assertTrue(dialog.clear_selection.isVisible())
            buttons=[b.text() for b in dialog.findChildren(QPushButton)]
            for label in ('Confirmar pendientes','Recalcular alternativa','Aplicar a clase','Consultar NASA FIRMS','Evaluar referencia GeoTIFF','Referencia vectorial','Consultar Copernicus EMS'):
                self.assertNotIn(label,buttons)
            self.assertFalse(any('FIRMS:' in l.text() for l in dialog.findChildren(QLabel)))
            dialog.close()

    def test_sentinel_background_scenarios_and_transparency(self):
        import json,time
        from caumax_consulta.satellite_burn_background import expanded_grid,load_background,background_selection
        crs=osr.SpatialReference();crs.ImportFromEPSG(25830)
        grid=dict(width=10,height=8,gt=(400000,20,0,4500000,0,-20),wkt=crs.ExportToWkt())
        original=np.full((8,10),3,np.int8);original[:,0]=NO_DATA
        dates=['2025-07-01','2025-08-01']
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            (folder/'consulta.json').write_text(json.dumps({'observations':[
                {'label':'A','day':dates[1],'acquisitions':[{'id':'a-scene'}]},
                {'label':'B','day':dates[0],'acquisitions':[{'id':'exact-scene'}]}]}))
            self.assertEqual(background_selection(folder,dates),(dates[0],('exact-scene',),True))
            self.assertEqual(background_selection(folder,dates,'A'),(dates[1],('a-scene',),True))
            expanded,offset,factor=expanded_grid(grid)
            def scenes(key,bounds,start,end,*args):
                self.assertEqual(start,end)
                return [{'date':start,'items':[{'id':'exact-scene' if start==dates[0] else 'a-scene'},{'id':'another'}]}]
            rgba=np.full((4,expanded['height'],expanded['width']),150,np.uint8);rgba[3]=255
            rgba_a=rgba.copy();rgba_a[0]=80
            with patch('caumax_consulta.satellite_sentinel.search',side_effect=scenes) as search, \
                    patch('caumax_consulta.satellite_sentinel.fetch',side_effect=lambda key,scene,*args: rgba if scene['date']==dates[0] else rgba_a) as fetch:
                restored,off,scale=load_background(folder,grid,dates[0],('exact-scene',),lambda:False,lambda _:None)
                np.testing.assert_array_equal(restored,rgba);self.assertEqual(off,offset);self.assertEqual(scale,factor)
                args=search.call_args.args;self.assertEqual(args[2:4],(dates[0],dates[0]))
                self.assertEqual(fetch.call_args.args[1]['items'],[{'id':'exact-scene'}])
                self.assertFalse(fetch.call_args.args[3])
                dialog=BurnReviewDialog(original,grid['gt'],grid['wkt'],folder,dates)
                def wait_background():
                    deadline=time.monotonic()+5
                    while dialog._background_task is not None and time.monotonic()<deadline:QTest.qWait(20)
                    self.assertIsNone(dialog._background_task)
                    self.assertTrue(dialog.editor._background_item.isVisible())
                self.assertTrue(dialog.background_checks['B'].isChecked())
                self.assertFalse(dialog.background_checks['A'].isChecked())
                dialog.show();self.app.processEvents()
                wait_background()
                img=lambda:dialog.editor._image_item.pixmap().toImage()
                self.assertEqual(img().pixelColor(0,0).alpha(),0)
                self.assertEqual(img().pixelColor(1,1).alpha(),181)
                dialog.class_transparency_slider.setValue(100)
                self.assertEqual(img().pixelColor(1,1).alpha(),0)
                dialog.class_transparency_slider.setValue(0)
                self.assertEqual(img().pixelColor(1,1).alpha(),255)
                dialog.background_checks['A'].click();wait_background()
                self.assertTrue(dialog.background_checks['A'].isChecked())
                self.assertFalse(dialog.background_checks['B'].isChecked())
                self.assertEqual(fetch.call_args.args[1]['items'],[{'id':'a-scene'}])
                self.assertEqual(dialog.editor._background_item.pixmap().toImage().pixelColor(0,0).red(),80)
                dialog.background_checks['A'].click()
                self.assertTrue(dialog.background_checks['A'].isChecked())
                dialog.background_checks['B'].click();wait_background()
                self.assertEqual(dialog.editor._background_item.pixmap().toImage().pixelColor(0,0).red(),150)
                np.testing.assert_array_equal(dialog.review.automatic,original)
                np.testing.assert_array_equal(dialog.review.reviewed,original)
                self.assertFalse(dialog.has_unsaved_changes())
                dialog.close()
                self.assertEqual(fetch.call_count,2)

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
            dialog.view.setCurrentIndex(dialog.view.findData('reviewed'))
            # Exclusion is assigned by class. Revert one of the two yellow
            # pixels by polygon to check selective edits and export encoding.
            dialog.class_choice.setCurrentIndex(dialog.class_choice.findData(EXCLUDED))
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
                for code in (0, 2):
                    dialog.source_class.setCurrentIndex(dialog.source_class.findData(code))
                    dialog.apply_selection.click()
            np.testing.assert_array_equal(dialog.review.reviewed, [[EXCLUDED,EXCLUDED,EXCLUDED],[3,4,NO_DATA]])
            dialog.tool.setCurrentIndex(dialog.tool.findData('polygon'))
            dialog.action.setCurrentIndex(dialog.action.findData('revert'))
            for x,y in [(2,0),(3,0),(3,1),(2,1)]:
                pos=dialog.editor.mapFromScene(QPointF(x,y))
                QTest.mouseClick(dialog.editor.viewport(),Qt.LeftButton,pos=pos)
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
                dialog.apply_selection.click()
            np.testing.assert_array_equal(dialog.review.automatic, original)
            np.testing.assert_array_equal(dialog.review.reviewed, [[EXCLUDED,EXCLUDED,2],[3,4,NO_DATA]])
            from qgis.PyQt.QtWidgets import QFileDialog
            with patch.object(QFileDialog, 'getSaveFileName', return_value=('', '')):
                dialog.review_buttons[2].click()
            self.assertTrue(dialog.has_unsaved_changes())
            with tempfile.TemporaryDirectory() as dest:
                archive = Path(dest) / 'Mi revisión.zip'
                with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(archive)[:-4], '')), \
                        patch.object(QMessageBox, 'information'), patch.object(QMessageBox, 'critical') as error:
                    dialog.review_buttons[2].click()
                    error.assert_not_called()
                self.assertEqual(list(Path(dest).iterdir()), [archive])
                self.assertFalse(dialog.has_unsaved_changes())
                with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(archive), '')), \
                        patch.object(QMessageBox, 'warning') as warning:
                    dialog.review_buttons[1].click()
                    warning.assert_not_called()
                restored = BurnReviewDialog.from_saved(archive)
                np.testing.assert_array_equal(restored.review.reviewed, dialog.review.reviewed)
                np.testing.assert_array_equal(restored.review.status, dialog.review.status)
                np.testing.assert_array_equal(restored.score, dialog.score)
                self.assertEqual(restored.review.history, dialog.review.history)
                restored.close()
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
            self.assertEqual(standalone.view.currentData(), 'reviewed')
            self.assertEqual(standalone.editor.view_kind, 'reviewed')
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
            self.assertEqual(editor._image_item.pixmap().toImage().pixelColor(0,0).alpha(),0)
            self.assertEqual(editor._image_item.pixmap().width(),100)
            self.assertEqual(editor._image_item.pixmap().height(),80)
            dialog.view.setCurrentIndex(dialog.view.findData('reviewed'))
            dialog.tool.setCurrentIndex(dialog.tool.findData('polygon'))
            self.assertEqual(dialog.action.currentData(),'confirm')
            # Real mouse events in the grey area, with all vertices outside the raster.
            vertices=[(-10,-8),(110,-8),(110,88),(-10,88)]
            for x,y in vertices:
                pos=editor.mapFromScene(QPointF(x,y))
                self.assertTrue(editor.viewport().rect().contains(pos))
                QTest.mouseClick(editor.viewport(),Qt.LeftButton,pos=pos)
            self.assertEqual(len(editor._points),4)
            self.assertLess(editor._points[0][0],0)
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
                dialog.apply_selection.click()
            expected=original.copy()
            np.testing.assert_array_equal(dialog.review.status,np.where(original==NO_DATA,0,1))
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
            np.testing.assert_array_equal(ds.ReadAsArray(),np.where(original==NO_DATA,255,0))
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
            for width in (1250, 1440):
                dialog.resize(width, 790)
                self.app.processEvents()
                self.assertEqual(dialog.apply_selection.height(), dialog.view.height())
                self.assertFalse(dialog.status.isVisible())
                actions = dialog.review_buttons
                self.assertEqual([b.text() for b in actions],
                                 ['Revertir todo', 'Abrir revisión guardada', 'Guardar nueva revisión'])
                self.assertTrue(all(not b.icon().isNull() for b in actions))
                rects = [b.geometry() for b in actions]
                viewer = dialog.editor.geometry()
                self.assertTrue(all(viewer.contains(r) for r in rects))
                self.assertEqual(len({r.right() for r in rects}), 1)
                self.assertTrue(all(a.bottom() < b.top() for a, b in zip(rects, rects[1:])))
                self.assertLess(viewer.right() - rects[-1].right(), 40)
                self.assertLess(viewer.bottom() - rects[-1].bottom(), 40)
            self.assertEqual([dialog.tool.itemText(i) for i in range(dialog.tool.count())],
                             ['Por clase', 'Por polígono'])
            dialog.view.setCurrentIndex(dialog.view.findData('reviewed'))
            self.assertFalse(hasattr(dialog,'brush'))
            self.assertTrue(dialog.source_class.isVisible())
            self.assertFalse(dialog.clear_selection.isVisible())
            self.assertEqual(dialog.provenance['catalogue_queries'],[{'old':True}])
            buttons=[b.text() for b in dialog.findChildren(QPushButton)]
            for label in ('Actualizar fuentes externas','Ver resultados de fuentes','Calibración histórica'):
                self.assertNotIn(label,buttons)
            from qgis.PyQt.QtWidgets import QLabel
            labels=[b.text() for b in dialog.findChildren(QLabel)]
            self.assertIn('Probable · Cambia P₀',buttons)
            self.assertIn('Altamente probable · Cambia P₀',buttons)
            self.assertIn('Poco probable · Mantiene P₀',buttons)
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
            self.assertEqual([(item['action'],item['pixels']) for item in dialog.review.history],
                             [('assign',4),('confirm',7)])
            self.assertIn('0 pendientes',dialog.status.text())
            self.assertIn('11 revisados',dialog.status.text())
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
            self.assertEqual(dialog.apply_selection.text(),'Aplicar Re-clasificación')
            # Matching source and destination confirm pending pixels without reclassifying.
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
                dialog._revert_all()
                dialog.tool.setCurrentIndex(dialog.tool.findData('class'))
                dialog.action.setCurrentIndex(dialog.action.findData('assign'))
                dialog.source_class.setCurrentIndex(dialog.source_class.findData(2))
                dialog.class_choice.setCurrentIndex(dialog.class_choice.findData(2))
                dialog.apply_selection.click()
            np.testing.assert_array_equal(dialog.review.status,np.where(original==NO_DATA,0,1))
            np.testing.assert_array_equal(dialog.review.reviewed,original)
            np.testing.assert_array_equal(dialog.review.automatic,original)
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
