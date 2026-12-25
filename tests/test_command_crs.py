"""Passive commands and linked picks preserve the current QGIS map view."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAction, QDialog, QMainWindow, QPushButton, QVBoxLayout
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapCanvas, QgsMapToolEmitPoint, QgsVertexMarker
import qgis.utils

from caumax_consulta.map_canvas import register_layer
from caumax_consulta.native_map_bindings import NativeMapBindings


class MaxFlowDialog(QDialog):
    __module__ = 'caumax.maxflowdialog'

    def __init__(self, parent, canvas):
        super().__init__(parent)
        self.marker = QgsVertexMarker(canvas)
        self.selected = None
        self.tool = QgsMapToolEmitPoint(canvas)
        self.tool.canvasClicked.connect(self.updatePoint)
        self.btnCalculate = QPushButton('Consultar', self)
        QVBoxLayout(self).addWidget(self.btnCalculate)

    def updatePoint(self, point, button):
        self.selected = point
        self.marker.setCenter(point)


class CommandMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject()
        self.geographic = QgsCoordinateReferenceSystem('EPSG:4326')
        self.target = QgsCoordinateReferenceSystem('EPSG:25830')
        self.project.setCrs(self.geographic)
        self.window = QMainWindow()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.resize(800, 600)
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setProject(self.project)
        self.canvas.setDestinationCrs(self.geographic)
        self.window.setCentralWidget(self.canvas)
        self.bridge = QgsLayerTreeMapCanvasBridge(self.project.layerTreeRoot(), self.canvas)
        self.iface = SimpleNamespace(mapCanvas=lambda: self.canvas, layerTreeCanvasBridge=lambda: self.bridge)
        self.bindings = NativeMapBindings(self.iface)
        isolated = patch('caumax_consulta.map_canvas.QgsProject', SimpleNamespace(instance=lambda: self.project))
        isolated.start()
        self.addCleanup(isolated.stop)
        self.window.show()
        self.canvas.setExtent(QgsRectangle(-5.4, 41.8, -5.2, 42.0))
        self.app.processEvents()

    def tearDown(self):
        self.bindings.stop()
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def view(self):
        return (QgsRectangle(self.canvas.extent()), self.canvas.rotation(),
                self.canvas.mapSettings().destinationCrs(), self.project.crs())

    def layer(self):
        layer = QgsVectorLayer('Point?crs=EPSG:25830', 'Resultado', 'memory')
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(420000, 4650000)))
        self.assertTrue(layer.dataProvider().addFeatures([feature])[0])
        layer.updateExtents()
        return layer

    def test_first_plugin_layer_keeps_the_view_and_restores_qgis_setting(self):
        self.canvas.setRotation(23)
        original = self.view()
        layer = self.layer()
        self.assertTrue(self.bridge.autoSetupOnFirstLayer())
        with patch.object(qgis.utils, 'iface', self.iface):
            register_layer(self.project, layer, False)
            self.project.layerTreeRoot().addGroup('Resultados').addLayer(layer)
            self.app.processEvents()
        self.assertEqual(self.view(), original)
        self.assertIn(layer, self.canvas.layers())
        self.assertTrue(self.bridge.autoSetupOnFirstLayer())

    def test_native_loader_adds_layers_without_framing_the_project(self):
        layer = self.layer()
        original = self.view()
        action = QAction('Cargar capas CAUMAX', self.window)

        def load():
            self.project.addMapLayer(layer)
            self.canvas.setExtent(QgsRectangle(-9, 36, 4, 45))

        action.triggered.connect(load)
        official = SimpleNamespace(actionLoadProject=action, loadProject=load)
        with patch.dict(qgis.utils.plugins, {'caumax': official}):
            self.bindings.start()
            action.trigger()
            self.app.processEvents()
        self.assertEqual(self.view(), original)
        self.assertIn(layer, self.canvas.layers())
        self.bindings.stop()
        self.assertEqual(action.receivers(action.triggered), 1)

    def test_dialog_controls_and_native_pick_transform_only_the_point(self):
        original = self.view()
        selected = QgsPointXY(-5.3, 41.9)
        expected = QgsCoordinateTransform(self.geographic, self.target, self.project).transform(selected)
        observed = []
        action = QAction('Abrir proyecto HidroCAUMAX', self.window)
        dialog = MaxFlowDialog(self.window, self.canvas)
        dialog.btnCalculate.clicked.connect(lambda: observed.append(self.view()))
        self.bindings.start()
        self.bindings.bind(action.triggered, lambda: observed.append(self.view()))
        action.trigger()
        dialog.show()
        QTest.mouseClick(dialog.btnCalculate, Qt.LeftButton)
        dialog.tool.canvasClicked.emit(selected, Qt.LeftButton)
        self.assertEqual(observed, [original, original])
        self.assertEqual(self.view(), original)
        self.assertLess(dialog.selected.distance(expected), .001)
        self.assertEqual(dialog.marker.center(), selected)

        self.bindings.stop()
        dialog.tool.canvasClicked.emit(selected, Qt.LeftButton)
        self.assertEqual(dialog.selected, selected)
