"""Navigation, draped intervals and the georeferenced QGIS view in both analysis dialogs."""
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import unittest

import numpy as np
from qgis.core import QgsProject, QgsPointXY
from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QMouseEvent, QTransform
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QPushButton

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

    def drag(self, widget, button, delta, during=lambda: None):
        start = widget.rect().center()
        end = start+delta
        QTest.mousePress(widget,button,pos=start)
        QApplication.sendEvent(widget,QMouseEvent(QEvent.MouseMove,QPointF(end),
                                                   Qt.NoButton,button,Qt.NoModifier))
        during()
        QTest.mouseRelease(widget,button,pos=end)

    def cell_position(self, d, row, col):
        view = d.map
        west,south,east,north = d.data.extent
        field = d.field.image
        x = west+(east-west)*(col+.5)/field.shape[1]
        y = north-(north-south)*(row+.5)/field.shape[0]
        if d.background.currentData() == '3d':
            view.grab()
            mesh,target = view.mesh,view.target
            west,south,east,north = d.display_terrain.extent
            u,v = (x-west)/(east-west),(north-y)/(north-south)
            hit = np.argmin((mesh.uv[0]-u)**2+(mesh.uv[1]-v)**2)
            left,top,width,height = mesh.clip
            r,c = mesh.dest[0][hit],mesh.dest[1][hit]
            point = target.topLeft()+QPointF(target.width()*(c+.5-left)/width,
                                             target.height()*(r+.5-top)/height)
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

    def test_map_navigation_and_live_layer_in_both_methods(self):
        f = self.fixture
        f.query = replace(f.query,source_kind='rational')
        for basin in (f.dialog,f.make_dialog()):
            with self.subTest(method=basin.query.source_kind):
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
                self.assertTrue(d.qgis.isEnabled())
                d.mode.setCurrentText('Altitud')
                area = d.data.area
                d.map.zoom_by(2)
                self.assertGreater(d.map.zoom,1.)
                fit = next(button for button in d.findChildren(QPushButton)
                           if button.accessibleName() == 'Volver a la cuenca completa')
                fit.click()
                self.assertEqual(d.map.zoom,1.)
                d.background.setCurrentIndex(d.background.findData('relief'))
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
                d.background.setCurrentIndex(d.background.findData('3d'))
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
                self.assertEqual(before_view,(canvas.extent(),canvas.rotation(),canvas.scale(),
                                              canvas.mapSettings().destinationCrs()))
                d.qgis.click()
                self.assertIsNotNone(d.link,d.status.text())
                layer = f.project.mapLayer(d.link.layer_id)
                self.assertTrue(layer.isValid())
                self.assertEqual(layer.crs(),f.crs)
                self.assertTrue(layer.extent().contains(QgsPointXY(*d.data.outlet)))
                source = layer.source()
                d.table.selectRow(6)
                for _ in range(60):
                    QTest.qWait(50)
                    if source != layer.source():
                        break
                self.assertEqual(d.selected,6)
                self.assertNotEqual(source,layer.source())
                self.assertIn(d.table.item(6,0).text(),layer.name())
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
