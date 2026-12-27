"""Passive QGIS map identification across overlapping study layers."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from osgeo import gdal, osr
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPointF, Qt
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog
from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsMapCanvas, QgsMapToolPan
from caumax_consulta.delineation_cleanup import TERRAIN_RASTER_OWNER
from caumax_consulta.hypsometry_map import ChartMapClicks
from caumax_consulta.layer_hover import LayerHover, SUPPRESS_LAYER_HOVER


class LayerHoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'mdt.tif'
        grid = gdal.GetDriverByName('GTiff').Create(str(path), 8, 8, 1, gdal.GDT_Float32)
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        grid.SetProjection(ref.ExportToWkt())
        grid.SetGeoTransform((350000., 25., 0., 4662000., 0., -25.))
        grid.GetRasterBand(1).Fill(817.25)
        grid = None
        self.raster = QgsRasterLayer(str(path), 'MDT de prueba', 'gdal')
        self.raster.setCustomProperty('HidroCAUMAX/terrain_owner', 'test')
        self.vector = QgsVectorLayer('Point?crs=EPSG:25830&field=nombre:string', 'Estudio <punto>', 'memory')
        self.vector.setCustomProperty('HidroCAUMAX/manual_point', True)
        feature = QgsFeature(self.vector.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(350100, 4661900)))
        feature.setAttributes(['Cierre norte'])
        self.assertTrue(self.vector.dataProvider().addFeatures([feature])[0])
        self.vector.updateExtents()
        self.project = QgsProject.instance()
        self.project.addMapLayers([self.raster, self.vector])
        self.canvas = QgsMapCanvas()
        # Identify uses the provider directly. Keep background render jobs from
        # holding a second GDAL handle during temporary directory cleanup.
        self.canvas.setRenderFlag(False)
        self.canvas.resize(400, 400)
        self.canvas.setDestinationCrs(self.raster.crs())
        self.canvas.setLayers([self.vector, self.raster])
        self.canvas.setExtent(QgsRectangle(350000, 4661800, 350200, 4662000))
        self.pan = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.pan)
        self.canvas.show()
        self.app.processEvents()
        self.free_basin = None
        self.hover = LayerHover(SimpleNamespace(mapCanvas=lambda: self.canvas), lambda: [],
                                free_basin=lambda: self.free_basin)
        self.hover.start()
        self.hover.start()
        self.show = self.enterContext(patch('caumax_consulta.layer_hover.QToolTip.showText'))

    def tearDown(self):
        self.hover.stop()
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self.canvas.close()
        sip.delete(self.canvas)
        self.project.removeMapLayers([self.vector.id(), self.raster.id()])
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def move(self, offset):
        pt = self.canvas.viewport().rect().center()
        event = QMouseEvent(QEvent.MouseMove, QPointF(pt.x()+offset, pt.y()),
                            Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        QCoreApplication.sendEvent(self.canvas.viewport(), event)

    def select_chart(self, position):
        self.chart_clicks.append(position)

    def test_checked_terrain_reads_hover_and_click_without_selecting_charts(self):
        self.raster.setCustomProperty(TERRAIN_RASTER_OWNER, 'slope')
        hypsometry = Mock()
        hypsometry.selection_state.return_value = {'selected_index': 2}
        profile = Mock(selected=3)
        self.free_basin = SimpleNamespace(
            terrain_raster_panel=SimpleNamespace(checked_layer_ids=lambda: {self.raster.id()}),
            hypsometry_widget=hypsometry, course_terrain_widget=profile)
        self.chart_clicks = []
        ChartMapClicks.bind(self.canvas, self.canvas, self.select_chart)
        self.canvas.setCurrentLayer(self.vector)
        self.hover.timer.setInterval(30)
        self.move(0)
        QTest.qWait(80)
        self.assertIn('Pendiente = 817,25 %', self.show.call_args.args[1])
        self.assertNotIn('Cierre norte', self.show.call_args.args[1])
        hypsometry.clear_selection.assert_not_called()

        self.show.reset_mock()
        viewport = self.canvas.viewport()
        point = viewport.rect().center()
        extent = self.canvas.extent()
        QTest.mouseClick(viewport, Qt.LeftButton, pos=point)
        self.show.assert_called_once()
        self.assertIn('Pendiente = 817,25 %', self.show.call_args.args[1])
        self.assertEqual(self.chart_clicks, [])
        self.assertEqual(self.canvas.extent(), extent)
        self.assertIs(self.canvas.mapTool(), self.pan)
        hypsometry.clear_selection.assert_called_once()
        profile.clear_selection.assert_called_once()

        self.project.layerTreeRoot().findLayer(self.raster.id()).setItemVisibilityChecked(False)
        QTest.mouseClick(viewport, Qt.LeftButton, pos=point)
        self.assertEqual(self.chart_clicks, [point])

    def test_one_second_then_layer_priority_fallback_and_hidden_layers(self):
        self.assertEqual(self.hover.timer.interval(), 1000)
        self.canvas.setCurrentLayer(self.vector)
        self.move(0)
        QTest.qWait(550)
        self.show.assert_not_called()
        self.move(1)
        QTest.qWait(560)
        self.show.assert_not_called()
        QTest.qWait(540)
        self.show.assert_called_once()
        tip = self.show.call_args.args[1]
        self.assertIn('Cierre norte', tip)
        self.assertIn('&lt;punto&gt;', tip)
        self.assertNotIn('817', tip)
        self.hover.timer.setInterval(30)
        self.show.reset_mock()
        self.canvas.setCurrentLayer(self.raster)
        self.move(0)
        QTest.qWait(90)
        self.show.assert_called_once()
        self.assertIn('817,25', self.show.call_args.args[1])
        self.project.layerTreeRoot().findLayer(self.raster.id()).setItemVisibilityChecked(False)
        self.move(1)
        QTest.qWait(90)
        self.assertIn('Cierre norte', self.show.call_args.args[1])
        self.show.reset_mock()
        self.move(45)
        QTest.qWait(90)
        self.show.assert_not_called()
        self.assertIs(self.canvas.mapTool(), self.pan)

    def test_empty_space_passes_through_and_zoom_cancels_pending_tip(self):
        self.hover.timer.setInterval(30)
        self.canvas.setCurrentLayer(self.vector)
        self.move(50)
        QTest.qWait(85)
        self.assertIn('817,25', self.show.call_args.args[1])
        self.show.reset_mock()
        self.move(0)
        self.canvas.zoomByFactor(1.15)
        QTest.qWait(85)
        self.show.assert_not_called()
        self.hover.stop()
        self.move(0)
        self.assertFalse(self.hover.timer.isActive())

    def test_escape_from_canvas_or_dialog_dismisses_the_owned_tip(self):
        self.hover.timer.setInterval(20)
        dialog = QDialog()
        self.addCleanup(dialog.deleteLater)
        for receiver in (self.canvas, dialog):
            with self.subTest(receiver=type(receiver).__name__):
                self.move(0)
                QTest.qWait(60)
                tip = self.show.call_args.args[1]
                with (patch('caumax_consulta.layer_hover.QToolTip.text', return_value=tip),
                      patch('caumax_consulta.layer_hover.QToolTip.hideText') as hide):
                    QTest.keyClick(receiver, Qt.Key_Escape)
                hide.assert_called_once()
                self.assertFalse(self.hover.timer.isActive())
                self.assertIsNone(self.hover._position)
                self.assertEqual(self.hover._text, '')

    def test_linked_selection_tool_suppresses_tips_until_pan_returns(self):
        self.hover.timer.setInterval(20)
        linked = QgsMapToolPan(self.canvas)
        linked.setProperty(SUPPRESS_LAYER_HOVER, True)
        self.canvas.setMapTool(linked)
        self.move(0)
        QTest.qWait(60)
        self.show.assert_not_called()
        self.assertFalse(self.hover.timer.isActive())
        self.canvas.setMapTool(self.pan)
        self.move(0)
        QTest.qWait(60)
        self.show.assert_called_once()
