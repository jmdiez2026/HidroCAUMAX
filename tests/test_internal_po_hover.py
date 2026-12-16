"""Identify the current Po clip on the QGIS canvas, including edits and the fringe."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject)
from qgis.gui import QgsMapCanvas, QgsMapToolPan

import test_internal_po as raster_fixtures
from caumax_consulta.crop_edit import CropEditTask
from caumax_consulta.internal_po_hover import _cell_tip
from caumax_consulta.layer_hover import LayerHover
from caumax_consulta.po_clip import export_po_clip, publish_clipped_raster, set_buffer_visible


class InternalPoHoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)
        cls.app.initQgis()

    def setUp(self):
        case = self.case = raster_fixtures.InternalPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.configure(5, boundary=(1,1,5,5))
        case.uses = case.clc(('211', case.land), outer=(('312',(0,0,6,6)),))
        case.compute(buffer_metres=5)
        grid = case.edit_grid(case.target, 5)
        task = CropEditTask(case.analysis, grid, {(1,1):10.25, (2,1):0.},
                            case.folder/'edited.tif', None, lambda *_:None)
        self.assertTrue(task.run(), task.error)
        self.state = dict(basin_fingerprint=grid.fingerprint, po_internal_result=task.result,
                          po_internal_info=dict(rows=task.internal_po_rows))
        project = QgsProject.instance()
        self.layer = publish_clipped_raster(task.path, 'po_internal', project=project,
            register_generated=False, replace_previous=False, show_buffer=False,
            view_geometry=(case.analysis.geometry_wkb, case.wkt))
        self.addCleanup(project.removeMapLayer, self.layer.id())
        self.canvas = QgsMapCanvas()
        self.canvas.resize(460, 420)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        self.to_map = QgsCoordinateTransform(self.layer.crs(), self.canvas.mapSettings().destinationCrs(),
                                            project)
        self.canvas.setLayers([self.layer])
        self.canvas.setExtent(self.to_map.transformBoundingBox(self.layer.extent()))
        self.canvas.show()
        self.pan = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.pan)
        self.dialog = QDialog()
        self.dialog.iface = SimpleNamespace(mapCanvas=lambda: self.canvas)
        self.dialog._disposed = self.dialog._delineation_cleared = False
        self.dialog._surface_pending = self.dialog._resolution_pending = False
        self.dialog._po_internal_visible_path = task.path
        self.dialog._active_clip_layer = lambda kind: self.layer if kind == 'po_internal' else None
        self.dialog.basin_hydrology_widget = SimpleNamespace(snapshot=lambda: self.state)
        self.hover = LayerHover(self.dialog.iface, lambda: [self.dialog])
        self.hover.start()
        self.assertEqual(self.hover.timer.interval(), 1000)
        self.hover.timer.setInterval(35)
        self.app.processEvents()
        self.viewport = self.canvas.viewport()

    def tearDown(self):
        self.hover.stop()
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self.canvas.close()
        self.dialog.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        sip.delete(self.canvas)
        sip.delete(self.dialog)

    def point(self, x, y):
        return QgsPointXY(self.case.origin[0]+5*(x+.5), self.case.origin[1]-5*(y+.5))

    def move(self, x, y, buttons=Qt.NoButton):
        screen = self.canvas.mapSettings().mapToPixel().transform(self.to_map.transform(self.point(x,y)))
        pixel = QPoint(round(screen.x()), round(screen.y()))
        self.assertTrue(self.viewport.rect().contains(pixel))
        event = QMouseEvent(QEvent.MouseMove, QPointF(pixel), Qt.NoButton, buttons, Qt.NoModifier)
        QCoreApplication.sendEvent(self.viewport, event)

    def test_mixed_cell_identifies_actual_use_under_cursor_and_weighted_cell_value(self):
        case = self.case
        case.configure(500, boundary=(1, 1, 2, 2))
        case.uses = case.clc(('32311', (1, 1, 1.25, 2)), ('32312', (1.25, 1, 2, 2)))
        path = case.folder / 'mixed.tif'
        result = case.compute(path)
        grid = case.edit_grid(path, 0)
        layer = publish_clipped_raster(path.with_suffix('.clip.tif'), 'po_internal',
            project=QgsProject.instance(), register_generated=False, replace_previous=False,
            show_buffer=False, view_geometry=(case.analysis.geometry_wkb, case.wkt))
        self.addCleanup(QgsProject.instance().removeMapLayer, layer.id())
        state = dict(basin_fingerprint=grid.fingerprint, po_internal_result=result['stats'],
                     po_internal_info=dict(rows=result['rows']))
        for x, code, threshold in ((105, '32311', 22), (155, '32312', 14)):
            tip = _cell_tip(layer, self.point(x, 150), state)
            self.assertIn('Po de la celda = 16 mm', tip)
            self.assertIn(code, tip)
            self.assertIn(f'Po SNCZI del uso · {threshold} mm', tip)

    def test_map_tip_after_resting_not_dragging_and_no_tool_interference(self):
        with patch('caumax_consulta.layer_hover.QToolTip.showText') as show:
            self.move(1,1,Qt.LeftButton)
            self.assertFalse(self.hover.timer.isActive())
            self.move(2,2)
            self.move(1,1)
            show.assert_not_called()
            QTest.qWait(90)
            show.assert_called_once()
            tip = show.call_args.args[1]
            for part in ('Grupo hidrológico C', 'Po = 10,25 mm', '21100', 'cereales',
                         'Pendiente &lt; 3 %', 'Laboreo R/N', '25 m²', '6,25 %'):
                self.assertIn(part, tip)
            self.assertIs(self.canvas.mapTool(), self.pan)
            self.move(2,2)
            QCoreApplication.sendEvent(self.viewport, QEvent(QEvent.Leave))
            self.assertFalse(self.hover.timer.isActive())
            self.hover.stop()
            self.move(2,2)
            self.assertFalse(self.hover.timer.isActive())

    def test_hidden_layer_no_data_and_buffer_visibility_are_respected(self):
        self.assertFalse(_cell_tip(self.layer, self.point(0,0), self.state))
        self.assertFalse(_cell_tip(self.layer, self.point(-1,0), self.state))
        self.assertIn('Po = 0 mm', _cell_tip(self.layer, self.point(1,2), self.state))
        set_buffer_visible(self.layer, True)
        tip = _cell_tip(self.layer, self.point(0,0), self.state)
        for part in ('Franja exterior', '31200', 'Po = 31 mm'):
            self.assertIn(part, tip)
        self.assertNotIn('de esta clase en la cuenca', tip)
        node = QgsProject.instance().layerTreeRoot().findLayer(self.layer.id())
        node.setItemVisibilityChecked(False)
        with patch('caumax_consulta.layer_hover.QToolTip.showText') as show:
            self.move(1,1)
            QTest.qWait(90)
            show.assert_not_called()
        node.setItemVisibilityChecked(True)
        self.state['basin_fingerprint'] = 'another basin'
        self.assertFalse(_cell_tip(self.layer, self.point(1,1), self.state))

    def test_exported_edit_keeps_tip_on_visible_working_copy(self):
        stats = self.state['po_internal_result']
        saved = export_po_clip(stats['edited_clip_path'], self.case.folder/'export.tif',
                               expected_sha256=stats['edited_clip_sha256'])
        stats['edited_clip_path'] = str(saved)
        with patch('caumax_consulta.layer_hover.QToolTip.showText') as show:
            self.move(1,1)
            QTest.qWait(90)
            self.assertIn('Po = 10,25 mm', show.call_args.args[1])
        stats['source_path'] = str(saved)
        self.assertFalse(_cell_tip(self.layer, self.point(1,1), self.state))

    def test_no_map_canvas_does_not_require_a_fake_viewport(self):
        empty = QDialog()
        hover = LayerHover(empty, lambda: [])
        hover.start()
        try:
            self.assertIsNone(hover.viewport)
            hover.stop()
        finally:
            sip.delete(empty)
