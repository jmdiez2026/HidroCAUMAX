"""A class click draws the right basin pixels without modifying project layers."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, pyqtSignal
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject, QgsRasterLayer)
from qgis.gui import QgsMapCanvas

import test_internal_po as raster_fixtures
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.internal_po_highlight import InternalPoHighlight
from caumax_consulta.internal_po_widget import InternalPoTable


class _Dialog(QDialog):
    changed = pyqtSignal()


class InternalPoHighlightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)
        cls.app.initQgis()

    def setUp(self):
        case = self.case = raster_fixtures.InternalPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.configure(5, boundary=(1, 1, 5, 5))
        case.soil = case.raster('soil.tif', np.tile([2, 2, 2, 3, 3, 3], (6, 1)))
        case.uses = case.clc(('211', (1, 1, 5, 3)), ('312', (1, 3, 5, 5)),
                             outer=(('312', (0, 0, 6, 6)),))
        result = case.compute(buffer_metres=5)
        self.state = dict(basin_fingerprint=basin_fingerprint(case.analysis),
                          po_internal_result=result['stats'])
        self.project = QgsProject.instance()
        self.layer = QgsRasterLayer(str(case.target), 'Po interno', 'gdal')
        self.project.addMapLayer(self.layer)
        self.layer_id = self.layer.id()
        self.canvas = QgsMapCanvas()
        self.canvas.resize(460, 420)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        self.to_map = QgsCoordinateTransform(self.layer.crs(), self.canvas.mapSettings().destinationCrs(),
                                            self.project)
        self.canvas.setLayers([self.layer])
        self.canvas.setExtent(self.to_map.transformBoundingBox(self.layer.extent()))
        self.canvas.show()
        dialog = self.dialog = _Dialog()
        self.table = InternalPoTable(dialog)
        self.table.set_rows(result['rows'])
        dialog.iface = Mock()
        dialog.iface.mapCanvas.return_value = self.canvas
        dialog.analysis = case.analysis
        dialog._disposed = False
        dialog._po_internal_clip_task = None
        dialog._active_clip_layer = Mock(return_value=self.layer)
        dialog._clip_po_to_basin = Mock()
        dialog.basin_hydrology_widget = SimpleNamespace(
            snapshot=lambda: self.state, po_internal_table=self.table, changed=dialog.changed)
        self.highlight = InternalPoHighlight(dialog)
        self.app.processEvents()

    def tearDown(self):
        self.highlight.dispose()
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self.project.removeMapLayer(self.layer_id)
        self.canvas.close()
        self.dialog.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        sip.delete(self.canvas)
        sip.delete(self.dialog)

    def image(self):
        for _ in range(100):
            if self.highlight._item is not None:
                break
            QTest.qWait(20)
        self.assertIsNotNone(self.highlight._item, self.dialog.iface.messageBar.mock_calls)
        return self.highlight._item.pixmap().toImage()

    def marked(self, image, x, y):
        point = QgsPointXY(self.case.origin[0] + 5*(x+.5), self.case.origin[1] - 5*(y+.5))
        screen = self.canvas.mapSettings().mapToPixel().transform(self.to_map.transform(point))
        return image.pixelColor(round(screen.x()), round(screen.y())).alpha() > 0

    def test_group_then_land_use_are_reprojected_without_highlighting_the_buffer(self):
        ids = set(self.project.mapLayers())
        original = self.case.target.read_bytes()
        self.assertEqual(self.table.item(2, 0).text(), 'B')
        self.table.cellClicked.emit(2, 0)
        image = self.image()
        self.assertTrue(self.marked(image, 1, 1))
        self.assertTrue(self.marked(image, 1, 4))
        self.assertFalse(self.marked(image, 4, 1))
        self.assertFalse(self.marked(image, 0, 0))
        self.table.cellClicked.emit(2, 2)
        image = self.image()
        self.assertTrue(self.marked(image, 1, 1))
        self.assertFalse(self.marked(image, 1, 4))
        self.assertFalse(self.marked(image, 4, 1))
        self.canvas.zoomByFactor(0.75)
        QTest.qWait(130)
        self.assertTrue(self.marked(self.image(), 1, 1))
        self.table.cellClicked.emit(2, 1)
        self.assertIsNone(self.highlight._item)
        self.assertEqual(set(self.project.mapLayers()), ids)
        self.assertEqual(self.case.target.read_bytes(), original)

    def test_automatic_crop_and_cleanup_on_hide_or_removal(self):
        self.dialog._active_clip_layer.return_value = None
        self.dialog._clip_po_to_basin.side_effect = lambda _: setattr(self.dialog, '_po_internal_clip_task', True)
        self.table.cellClicked.emit(2, 0)
        self.dialog._clip_po_to_basin.assert_called_once_with('po_internal')
        self.dialog._active_clip_layer.return_value = self.layer
        self.dialog._po_internal_clip_task = None
        self.image()
        node = self.project.layerTreeRoot().findLayer(self.layer_id)
        node.setItemVisibilityChecked(False)
        self.assertIsNone(self.highlight._item)
        self.table.cellClicked.emit(4, 0)
        self.image()
        self.assertTrue(node.isVisible())
        self.project.removeMapLayer(self.layer_id)
        self.assertIsNone(self.highlight._item)
        self.assertIsNone(self.highlight._mask)

    def test_internal_selection_keeps_the_small_polygon_inside_a_mixed_cell(self):
        case = self.case
        case.configure(500, boundary=(1, 1, 2, 2))
        case.uses = case.clc(('32311', (1, 1, 1.18, 2)), ('32312', (1.18, 1, 2, 2)))
        result = case.compute(case.folder / 'mixed.tif')
        self.state.update(basin_fingerprint=basin_fingerprint(case.analysis),
                          po_internal_result=result['stats'])
        self.dialog.analysis = case.analysis
        self.table.set_rows(result['rows'])
        layer = QgsRasterLayer(result['stats']['source_path'], 'Po de celda mixta', 'gdal')
        self.project.addMapLayer(layer)
        self.addCleanup(self.project.removeMapLayer, layer.id())
        self.dialog._active_clip_layer.return_value = layer
        self.canvas.setExtent(self.to_map.transformBoundingBox(layer.extent()))
        self.table.cellClicked.emit(2, 2)
        image = self.image()
        # marked() uses 5 m units, hence x=100..200 spans the new 500 m cell.
        self.assertTrue(self.marked(image, 105, 150))
        self.assertFalse(self.marked(image, 155, 150))
        self.table.cellClicked.emit(3, 2)
        image = self.image()
        self.assertFalse(self.marked(image, 105, 150))
        self.assertTrue(self.marked(image, 155, 150))
