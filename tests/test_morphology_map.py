"""Navigation, draped intervals and the georeferenced QGIS view in both analysis dialogs."""
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import unittest

import numpy as np
from qgis.core import QgsProject, QgsPointXY
from qgis.PyQt.QtCore import QDate, QEvent, QPoint, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QImage, QMouseEvent, QTransform
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QPushButton

from caumax_consulta.morphology_background import BackgroundImage

import test_drainage_dialog as fixture


class MorphologyMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        f = self.fixture = fixture.DrainageDialogTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)

    def drag(self, widget, button, delta, during=lambda: None, *, modifiers=Qt.NoModifier):
        start = widget.rect().center()
        end = start+delta
        QTest.mousePress(widget,button,modifiers,pos=start)
        QApplication.sendEvent(widget,QMouseEvent(QEvent.MouseMove,QPointF(end),
                                                   Qt.NoButton,button,modifiers))
        during()
        QTest.mouseRelease(widget,button,modifiers,pos=end)

    def cell_position(self, d, row, col):
        view = d.map
        west,south,east,north = d.data.extent
        field = d.field.image
        x = west+(east-west)*(col+.5)/field.shape[1]
        y = north-(north-south)*(row+.5)/field.shape[0]
        if d.view.currentData() == '3d':
            view.grab()
            mesh,target = view.mesh,view.target
            west,south,east,north = d.map_terrain.extent
            u,v = (x-west)/(east-west),(north-y)/(north-south)
            hit = np.argmin((mesh.uv[0]-u)**2+(mesh.uv[1]-v)**2)
            left,top,width,height = mesh.clip
            r,c = mesh.dest[0][hit],mesh.dest[1][hit]
            point = target.topLeft()+QPointF(target.width()*(c+.5-left)/width,
                                             target.height()*(r+.5-top)/height)
            point = view.target_rotation.map(point)
        else:
            scale,(cx,cy) = view.frame()
            center = QRectF(view.rect()).center()
            pivot = center+view.offset-QPointF(0,12)
            point = center+QPointF(scale*(x-cx),scale*(cy-y))
            point = pivot+QTransform().rotate(view.plan_angle).map(point-pivot)
        return point

    def choose_cell(self, d, row, col):
        QTest.mouseClick(d.map,Qt.LeftButton,pos=self.cell_position(d,row,col).toPoint())
        self.assertEqual(d.selected,int(d.field.image[row,col])-1)

    def open_morphology(self, basin):
        basin.show()
        basin._auto_hydrology_timer.stop()
        basin._refresh_flow_animation_button()
        self.assertTrue(basin.morphology_button.isEnabled())
        with patch('caumax_consulta.morphology_dialog.QgsApplication.taskManager') as manager:
            basin.morphology_button.click()
            d = basin._morphology_dialog
            task = d.task
            manager.return_value.addTask.assert_called_once_with(task)
            self.assertTrue(task.run(),task.error)
            task.finished(True)
        d.mode.setCurrentText('Altitud')
        return d

    def test_exact_date_background_draws_in_both_views_and_preserves_buffer_selection(self):
        d = self.open_morphology(self.fixture.dialog)
        d.buffer_width.setValue(.01)
        d.show_buffer.setChecked(True)
        self.assertEqual(d.buffer_distance,10.)
        self.assertLess(d.map._scope()[0][0],d.data.extent[0])
        original_area = d.data.area
        d.background.setCurrentIndex(d.background.findData('sentinel'))
        d.sentinel_date.setDate(QDate(2025,7,1))
        with patch.object(d.map.loader,'request') as loader:
            for mode in ('2d','3d'):
                with self.subTest(view=mode):
                    d.view.setCurrentIndex(d.view.findData(mode))
                    d.map.request()
                    (key,bounds,_,_), kwargs = loader.call_args
                    self.assertEqual((key,kwargs['date']),('sentinel','2025-07-01'))
                    rendered = []
                    for color in ('#ce1c4d','#154cde'):
                        image = QImage(32,32,QImage.Format_ARGB32_Premultiplied)
                        image.fill(QColor(color))
                        d.map.loader.ready.emit(BackgroundImage(image,bounds,key,kwargs['date'],'Copernicus'))
                        rendered.append(d.map.grab().toImage())
                    self.assertNotEqual(*rendered)
                    self.assertEqual(d.background.currentData(),'sentinel')
                    d.clear_highlight()
                    self.choose_cell(d,0,1)
            previous = d.map.photo
            d.sentinel_date.setDate(QDate(2025,7,2))
            d.map.request()
            self.assertEqual(loader.call_args.kwargs['date'],'2025-07-02')
            d.map.loader.ready.emit(previous)
            self.assertIsNone(d.map.photo)
        self.assertEqual(d.data.area,original_area)
        d.close()

    def test_map_navigation_and_live_layer_in_both_methods(self):
        f = self.fixture
        f.query = replace(f.query,source_kind='rational')
        for basin in (f.dialog,f.make_dialog()):
            with self.subTest(method=basin.query.source_kind):
                d = self.open_morphology(basin)
                self.assertTrue(d.qgis.isEnabled())
                area = d.data.area
                d.map.zoom_by(2)
                self.assertGreater(d.map.zoom,1.)
                fit = next(button for button in d.findChildren(QPushButton)
                           if button.accessibleName() == 'Volver a la cuenca completa')
                fit.click()
                self.assertEqual(d.map.zoom,1.)
                d.view.setCurrentIndex(d.view.findData('2d'))
                d.background.setCurrentIndex(d.background.findData('basin'))
                self.assertFalse(d.map.grab().isNull())
                canvas = basin.iface.mapCanvas()
                before_view = (canvas.extent(),canvas.rotation(),canvas.scale(),
                               canvas.mapSettings().destinationCrs())
                for _ in range(4):
                    self.drag(d.map,Qt.RightButton,QPoint(100,0))
                self.assertEqual(d.map.plan_angle,0.)
                self.drag(d.map,Qt.RightButton,QPoint(61,0))
                self.assertAlmostEqual(d.map.plan_angle,54.9)
                self.drag(d.map,Qt.LeftButton,QPoint(10,6))
                self.assertEqual(d.map.offset,QPointF(10,6))
                self.choose_cell(d,0,1)
                box = QRectF(d.map.rect())
                clear_area = QPointF(box.width()*.53,box.bottom()-10)
                d.map.offset += clear_area-self.cell_position(d,1,1)
                self.choose_cell(d,1,1)
                d.map.fit()
                d.view.setCurrentIndex(d.view.findData('3d'))
                self.assertEqual(d.background.currentData(),'basin')
                d.map.grab()
                before = d.map.mesh
                self.assertIsNotNone(before)
                old_azimuth,old_tilt = d.map.angle,d.map.tilt
                d.rotate.click()
                self.assertTrue(d.map.rotation_mode)

                def preview():
                    d.map.grab()
                    self.assertLess(d.map.mesh.resolution,before.resolution)

                self.drag(d.map,Qt.LeftButton,QPoint(38,23),preview)
                d.map.grab()
                self.assertIsNot(before,d.map.mesh)
                self.assertEqual(d.map.mesh.resolution,before.resolution)
                self.assertAlmostEqual(d.map.angle,(old_azimuth+34.2)%360)
                self.assertAlmostEqual(d.map.tilt,old_tilt+10.35)
                self.choose_cell(d,0,2)
                before_roll = d.map.mesh
                self.drag(d.map,Qt.RightButton,QPoint(77,20),modifiers=Qt.ShiftModifier)
                d.map.grab()
                self.assertIs(d.map.mesh,before_roll)
                self.assertAlmostEqual(d.map.roll,69.3)
                self.assertAlmostEqual(d.map.tilt,old_tilt+10.35)
                self.assertAlmostEqual(d.map.angle,(old_azimuth+34.2)%360)
                self.drag(d.map,Qt.RightButton,QPoint(0,125))
                d.map.grab()
                self.assertGreater(d.map.tilt,90.)
                self.choose_cell(d,1,1)
                self.assertEqual(before_view,(canvas.extent(),canvas.rotation(),canvas.scale(),
                                              canvas.mapSettings().destinationCrs()))
                d.qgis.click()
                self.assertIsNotNone(d.link,d.status.text())
                layer = f.project.mapLayer(d.link.layer_id)
                self.assertTrue(layer.isValid())
                self.assertEqual(layer.crs(),f.crs)
                self.assertTrue(layer.extent().contains(QgsPointXY(*d.data.outlet)))
                source = layer.source()
                d.table.selectRow(2)
                for _ in range(60):
                    QTest.qWait(50)
                    if source != layer.source():
                        break
                self.assertEqual(d.selected,2)
                self.assertNotEqual(source,layer.source())
                self.assertIn(d.table.item(2,0).text(),layer.name())
                self.assertEqual(d.data.area,area)
                d.qgis.click()
                self.assertEqual(d.link.layer_id,layer.id())
                d.close()
                self.assertTrue(Path(layer.source()).is_file())
                saved = QgsProject()
                saved.addMapLayer(layer.clone())
                path = str(f.folder/'morfologia.qgz')
                self.assertTrue(saved.write(path))
                saved.clear()
                self.assertTrue(saved.read(path))
                self.assertTrue(next(iter(saved.mapLayers().values())).isValid())
                saved.clear()
                basin.close()
