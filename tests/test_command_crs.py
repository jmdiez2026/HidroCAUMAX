"""Verify command-time project CRS in an isolated PyQGIS project and canvas."""
from functools import partial
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import (QAction, QDialog, QMainWindow, QMenu, QPushButton,
                                 QToolBar, QVBoxLayout)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle,
                       QgsVectorLayer)
from qgis.gui import QgsMapCanvas, QgsMapToolEmitPoint
import qgis.utils

from caumax_consulta import command_crs
from caumax_consulta.command_crs_guard import CommandCrsGuard


class MaxFlowDialog(QDialog):
    __module__ = 'caumax.maxflowdialog'

    def __init__(self, parent, callback):
        super().__init__(parent)
        self.btnCalculate = QPushButton('Consultar', self)
        self.btnCalculate.setObjectName('btnCalculate')
        self.btnCalculate.clicked.connect(callback)
        QVBoxLayout(self).addWidget(self.btnCalculate)


class NativeLayersDialog(QDialog):
    __module__ = 'caumax.layers'


class PointMapTool(QgsMapToolEmitPoint):
    __module__ = 'caumax.pointmaptool'

    def __init__(self, canvas, callback):
        super().__init__(canvas)
        self.callback = callback

    def canvasReleaseEvent(self, event):
        self.callback(event.mapPoint())


class CommandCrsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject()
        self.window = QMainWindow()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.resize(800, 600)
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setProject(self.project)
        self.window.setCentralWidget(self.canvas)
        self.iface = SimpleNamespace(mainWindow=lambda: self.window,
                                     mapCanvas=lambda: self.canvas)
        isolated = patch.object(command_crs, 'QgsProject',
                                SimpleNamespace(instance=lambda: self.project))
        isolated.start()
        self.addCleanup(isolated.stop)
        self.guard = CommandCrsGuard(self.iface)
        self.window.show()
        self.app.processEvents()
        self.target = QgsCoordinateReferenceSystem('EPSG:25830')
        self.geographic = QgsCoordinateReferenceSystem('EPSG:4326')
        self.geographic_view = QgsRectangle(-5.4, 41.8, -5.2, 42.0)
        self._reset_view()

    def tearDown(self):
        self.guard.stop()
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def _reset_view(self):
        self.project.setCrs(self.geographic)
        self.canvas.setDestinationCrs(self.geographic)
        self.canvas.setExtent(self.geographic_view)

    def _active_crs(self):
        return (self.project.crs().authid(), self.canvas.mapSettings().destinationCrs().authid())

    def _target_extent(self):
        transform = QgsCoordinateTransform(self.canvas.mapSettings().destinationCrs(),
                                           self.target, self.project)
        return transform.transformBoundingBox(self.canvas.extent())

    def test_project_and_canvas_change_without_moving_layers_or_losing_view(self):
        layer = QgsVectorLayer('Point?crs=EPSG:3035', 'Capa externa', 'memory')
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(3200000, 2200000)))
        self.assertTrue(layer.dataProvider().addFeatures([feature])[0])
        initial_geometry = bytes(next(layer.getFeatures()).geometry().asWkb())
        self.project.addMapLayer(layer)
        self.canvas.setLayers([layer])
        self.canvas.setExtent(self.geographic_view)
        expected = self._target_extent()

        self.assertTrue(command_crs.ensure_project_crs(self.iface))

        self.assertEqual(self._active_crs(), ('EPSG:25830', 'EPSG:25830'))
        actual = self.canvas.extent()
        self.assertTrue(actual.buffered(0.5).contains(expected), (actual, expected))
        self.assertLess(actual.width(), 2 * expected.width())
        self.assertLess(actual.height(), 2 * expected.height())
        self.assertIs(self.project.mapLayer(layer.id()), layer)
        self.assertEqual(self.canvas.layers(), [layer])
        self.assertEqual(layer.crs().authid(), 'EPSG:3035')
        self.assertEqual(bytes(next(layer.getFeatures()).geometry().asWkb()), initial_geometry)

        project_changes = QSignalSpy(self.project.crsChanged)
        canvas_changes = QSignalSpy(self.canvas.destinationCrsChanged)
        self.assertTrue(command_crs.ensure_project_crs(self.iface))
        self.assertEqual(len(project_changes), 0)
        self.assertEqual(len(canvas_changes), 0)
        self.assertEqual(self.canvas.extent(), actual)

    def test_desynchronised_project_and_canvas_use_the_actually_visible_crs(self):
        web_mercator = QgsCoordinateReferenceSystem('EPSG:3857')
        self.canvas.setDestinationCrs(web_mercator)
        self.canvas.setExtent(QgsRectangle(-590000, 5120000, -580000, 5130000))
        expected = self._target_extent()

        self.assertTrue(command_crs.ensure_project_crs(self.iface))

        self.assertEqual(self._active_crs(), ('EPSG:25830', 'EPSG:25830'))
        self.assertTrue(self.canvas.extent().buffered(0.5).contains(expected))

    def test_native_commands_run_after_crs_change_and_unload_restores_connections(self):
        captured = []

        def capture(name):
            captured.append((name, self._active_crs()))

        official = SimpleNamespace(
            maxFlow=partial(capture, 'SNZI'),
            rational=partial(capture, 'IC-5.2'),
            toggleLayer=lambda period: capture(f'CAUMAX T={period}'),
        )
        official.actionMaxFlow = QAction('Consulta de capas de caudales máximos', self.window)
        official.actionRational = QAction('Método racional', self.window)
        toggle = QAction('100', self.window)
        toggle.setCheckable(True)
        official.actionToggleLayer = {100: toggle}
        official.toolbar = self.window.addToolBar('CAUMAX')
        official.toolbar.addAction(toggle)
        official.actionMaxFlow.triggered.connect(official.maxFlow)
        official.actionRational.triggered.connect(official.rational)
        toggle.triggered.connect(partial(official.toggleLayer, 100))
        observed = []
        official.actionMaxFlow.triggered.connect(observed.append)

        with patch.dict(qgis.utils.plugins, {'caumax': official}):
            self.guard.start()
            self.guard.start()
            for action, label in ((official.actionMaxFlow, 'SNZI'),
                                  (official.actionRational, 'IC-5.2')):
                with self.subTest(command=label):
                    self._reset_view()
                    action.trigger()
                    self.assertEqual(captured, [(label, ('EPSG:25830', 'EPSG:25830'))])
                    captured.clear()
            self._reset_view()
            self.app.processEvents()
            QTest.mouseClick(official.toolbar.widgetForAction(toggle), Qt.LeftButton)
            self.assertTrue(toggle.isChecked())
            self.assertEqual(captured, [('CAUMAX T=100', ('EPSG:25830', 'EPSG:25830'))])
            captured.clear()
            self.guard.stop()
            self._reset_view()
            official.actionMaxFlow.trigger()
        self.assertEqual(captured, [('SNZI', ('EPSG:4326', 'EPSG:4326'))])
        self.assertEqual(observed, [False, False])

    def test_native_refresh_tracks_late_toolbar_and_ignores_dialog_widgets(self):
        self.guard.start()
        toolbar = self.window.addToolBar('CAUMAX')
        action = QAction('Consulta', toolbar)
        toolbar.addAction(action)
        official = SimpleNamespace(toolbar=toolbar)

        with patch.dict(qgis.utils.plugins, {'caumax': official}):
            toolbar.show()
            self.app.processEvents()
            self.assertIs(self.guard._native_signature[0], official)

            dialog = NativeLayersDialog(self.window)
            transient_toolbar = QToolBar(dialog)
            transient_menu = QMenu(dialog)
            unrelated_main_menu = QMenu('Otro complemento', self.window)
            unrelated_main_menu.addAction(QAction('Acción', unrelated_main_menu))
            with patch.object(self.guard, '_refresh_native') as refresh:
                dialog.show()
                transient_toolbar.show()
                transient_menu.show()
                unrelated_main_menu.show()
                self.app.processEvents()
                refresh.assert_not_called()
            dialog.close()
            unrelated_main_menu.close()

    def test_native_toolbar_can_be_destroyed_before_hidrocaumax_unload(self):
        observed = []
        toolbar = self.window.addToolBar('CAUMAX')
        button = QPushButton('CAUMAX', toolbar)
        toolbar.addWidget(button)
        toggle = QAction('100', toolbar)
        toolbar.addAction(toggle)
        surviving = QAction('Método racional', self.window)
        official = SimpleNamespace(toolbar=toolbar, actionToggleLayer={100: toggle},
                                   mostrar_popup=lambda: None, actionRational=surviving,
                                   rational=lambda: observed.append(self._active_crs()))
        button.clicked.connect(official.mostrar_popup)
        surviving.triggered.connect(official.rational)
        with patch.dict(qgis.utils.plugins, {'caumax': official}):
            self.guard.start()
            self.assertIn(button, self.guard._native_buttons)
            self.assertIn(toggle, self.guard._native_actions)
            sip.delete(toolbar)
            self.assertTrue(sip.isdeleted(button))
            self.assertTrue(sip.isdeleted(toggle))
        self.guard.stop()
        surviving.trigger()
        self.assertEqual(observed, [('EPSG:4326', 'EPSG:4326')])

    def test_owned_bind_changes_crs_without_an_idle_or_unrelated_global_reset(self):
        self.guard.start()
        owned = QAction('Abrir proyecto HidroCAUMAX', self.window)
        unrelated = QAction('Otro complemento', self.window)
        observed = []
        self.guard.bind(owned.triggered, lambda: observed.append(self._active_crs()))
        unrelated.triggered.connect(lambda _checked: observed.append(self._active_crs()))
        self.app.processEvents()
        self.assertEqual(self._active_crs(), ('EPSG:4326', 'EPSG:4326'))

        unrelated.trigger()
        owned.trigger()
        self.assertEqual(observed, [('EPSG:4326', 'EPSG:4326'), ('EPSG:25830', 'EPSG:25830')])

        self.guard.stop()
        self._reset_view()
        owned.trigger()
        self.assertEqual(len(observed), 2)
        self.assertEqual(self._active_crs(), ('EPSG:4326', 'EPSG:4326'))

    def test_native_layer_load_reasserts_crs_after_qgis_adopts_first_layer_crs(self):
        observed = []
        expected = self._target_extent()

        def load():
            observed.append(self._active_crs())
            self._reset_view()

        action = QAction('Cargar capas CAUMAX', self.window)
        action.triggered.connect(load)
        official = SimpleNamespace(actionLoadProject=action, loadProject=load)
        with patch.dict(qgis.utils.plugins, {'caumax': official}):
            self.guard.start()
            action.trigger()

        self.assertEqual(observed, [('EPSG:25830', 'EPSG:25830')])
        self.assertEqual(self._active_crs(), ('EPSG:25830', 'EPSG:25830'))
        self.assertTrue(self.canvas.extent().buffered(0.5).contains(expected))

    def test_native_dialog_and_map_clicks_use_the_target_crs(self):
        observed = []
        dialog = MaxFlowDialog(self.window, lambda: observed.append(self._active_crs()))
        self.guard.start()
        dialog.show()
        self.app.processEvents()
        self._reset_view()
        QTest.mouseClick(dialog.btnCalculate, Qt.LeftButton)
        self.assertEqual(observed, [('EPSG:25830', 'EPSG:25830')])
        dialog.close()

        clicked = []
        tool = PointMapTool(self.canvas, lambda point: clicked.append((point, self._active_crs())))
        self.canvas.setMapTool(tool)
        self._reset_view()
        expected = self._target_extent()
        QTest.mouseClick(self.canvas.viewport(), Qt.LeftButton,
                         pos=self.canvas.viewport().rect().center())
        self.assertEqual(len(clicked), 1)
        point, crs = clicked[0]
        self.assertEqual(crs, ('EPSG:25830', 'EPSG:25830'))
        self.assertTrue(expected.contains(point))
        self.canvas.unsetMapTool(tool)
