"""Exercise clipped raster editing through a real QGIS map canvas and Qt table."""

from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAction, QDialog, QDialogButtonBox, QLineEdit
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle)
from qgis.gui import QgsMapCanvas, QgsMapToolPan

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.crop_edit import EditGrid
from caumax_consulta.crop_editor_dialog import CropEditorDialog


@contextmanager
def submit_value(operation, value='', *, error=None):
    """Use the production operation selector and validation from a map event."""
    def interact(dialog):
        dialog.operation.setCurrentIndex(dialog.operation.findData(operation))
        dialog.value.setText(value)
        dialog.accept()
        if error is not None:
            assert error in dialog.error.text()
            assert not dialog.error.isHidden()
            dialog.reject()
        return dialog.result()

    submitted = Mock(wraps=interact)

    def run(dialog):
        return submitted(dialog)

    with patch('caumax_consulta.crop_editor_dialog._CropValueDialog.exec', new=run):
        yield submitted


class CropMapEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)
        cls.app.initQgis()

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='hidrocaumax_crop_map_')))
        self.native_crs = QgsCoordinateReferenceSystem('EPSG:25830')
        self.canvas_crs = QgsCoordinateReferenceSystem('EPSG:3857')
        project = QgsProject.instance()
        self.project_layers = set(project.mapLayers())
        self.native_to_canvas = QgsCoordinateTransform(self.native_crs, self.canvas_crs, project)
        transform = (420000, 25, 0, 4650000, 0, -25)
        raw = np.array([[10, 11, 12, 13], [14, -9999, 16, 17], [18, 19, 20, 21]], dtype=float)
        crop = folder / 'crop.tif'
        raster = gdal.GetDriverByName('GTiff').Create(str(crop), 4, 3, 1, gdal.GDT_Float64)
        raster.SetProjection(self.native_crs.toWkt())
        raster.SetGeoTransform(transform)
        raster.GetRasterBand(1).SetNoDataValue(-9999)
        raster.GetRasterBand(1).WriteArray(raw)
        raster = None
        self.crop_bytes = crop.read_bytes()
        source = folder / 'source.tif'
        self.grid = EditGrid(path=crop, source=source, source_text=str(source), kind='po',
                             fingerprint='fixture', transform=transform, origin=(0, 0),
                             scale=1, offset=0, nodata=-9999, raw=raw, original=raw.copy(),
                             valid=raw != -9999, source_stamp='', crop_stamp='')

        # Render the same bytes from memory because GDAL caches open raster handles on Windows.
        self.render_path = f'/vsimem/{folder.name}.tif'
        gdal.FileFromMemBuffer(self.render_path, self.crop_bytes)
        self.addCleanup(gdal.Unlink, self.render_path)
        self.raster_layer = QgsRasterLayer(self.render_path, 'Recorte de prueba', 'gdal')
        self.assertTrue(self.raster_layer.isValid())
        self.canvas = QgsMapCanvas()
        self.canvas.resize(460, 420)
        self.canvas.setDestinationCrs(self.canvas_crs)
        self.canvas.setLayers([self.raster_layer])
        extent = QgsRectangle(419970, 4649895, 420130, 4650030)
        self.canvas.setExtent(self.native_to_canvas.transformBoundingBox(extent))
        self.canvas.show()
        self.pan = QgsMapToolPan(self.canvas)
        self.pan_action = QAction("Desplazar mapa", self.canvas)
        self.pan_action.setCheckable(True)
        self.pan.setAction(self.pan_action)
        self.canvas.setMapTool(self.pan)
        self.app.processEvents()
        self.viewport = self.canvas.viewport()
        self.dialog = None

    def tearDown(self):
        if self.dialog is not None:
            self.dialog.reject()
            self.dialog.deleteLater()
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self.canvas.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        sip.delete(self.canvas)
        sip.delete(self.raster_layer)
        self.assertEqual(set(QgsProject.instance().mapLayers()), self.project_layers)

    def open_editor(self):
        self.dialog = CropEditorDialog(self.grid, 'P₀', canvas=self.canvas, native_crs=self.native_crs)
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.dialog.show()
        self.app.processEvents()
        return self.dialog

    def canvas_cell(self, row, column):
        x, y = gdal.ApplyGeoTransform(self.grid.transform, column + .5, row + .5)
        return self.native_to_canvas.transform(QgsPointXY(x, y))

    def pixel(self, row, column):
        pixel = self.canvas.mapSettings().mapToPixel().transform(self.canvas_cell(row, column))
        result = QPoint(round(pixel.x()), round(pixel.y()))
        self.assertTrue(self.viewport.rect().contains(result))
        return result

    def click_cell(self, row, column, modifiers=Qt.NoModifier):
        QTest.mouseClick(self.viewport, Qt.LeftButton, modifiers, pos=self.pixel(row, column))

    def drag(self, start, end, modifiers=Qt.NoModifier, *, release_modifiers=None):
        # Extend beyond the centres to include edges of the rotated projected grid.
        padding = QPoint(10, 10)
        first, last = self.pixel(*start) - padding, self.pixel(*end) + padding
        QTest.mousePress(self.viewport, Qt.LeftButton, modifiers, pos=first)
        # Send the real move event with the left button held even on offscreen Qt.
        QCoreApplication.sendEvent(self.viewport, QMouseEvent(
            QEvent.MouseMove, QPointF(last), Qt.NoButton, Qt.LeftButton, modifiers))
        QTest.mouseRelease(self.viewport, Qt.LeftButton,
                           modifiers if release_modifiers is None else release_modifiers, pos=last)

    def assert_selection(self, expected):
        mask = np.zeros_like(self.grid.valid)
        for row, column in expected:
            mask[row, column] = True
        np.testing.assert_array_equal(self.dialog.selection_mask, mask)
        selected = self.dialog.view.selectionModel().selectedIndexes()
        self.assertEqual({(index.row(), index.column()) for index in selected}, set(expected))

    def stroke(self, coords, modifiers=Qt.NoModifier):
        points = []
        for x,y in coords:
            map_point = self.native_to_canvas.transform(QgsPointXY(x,y))
            screen = self.canvas.mapSettings().mapToPixel().transform(map_point)
            points.append(QPoint(round(screen.x()),round(screen.y())))
        QTest.mousePress(self.viewport,Qt.LeftButton,modifiers,pos=points[0])
        for pos in points[1:]:
            QCoreApplication.sendEvent(self.viewport,QMouseEvent(QEvent.MouseMove,
                QPointF(pos),Qt.NoButton,Qt.LeftButton,modifiers))
        QTest.mouseRelease(self.viewport,Qt.LeftButton,modifiers,pos=points[-1])

    def test_freehand_includes_intersected_edge_cells_excludes_nodata_and_can_add(self):
        # Pd retains the selection of touched cells. P₀ now shares the polygon
        # editor and cell-centre rule with the satellite review.
        self.grid.kind = 'pd'
        dialog = self.open_editor()
        dialog.freehand_pick.click()
        self.assertTrue(dialog.freehand_pick.isChecked())
        self.assertFalse(dialog.map_pick.isChecked())
        self.stroke([(420024,4649997),(420027,4649997),(420027,4649948),(420024,4649948)])
        self.assert_selection({(0,0),(0,1),(1,0),(2,0),(2,1)})
        self.stroke([(420078,4649948),(420089,4649948),(420089,4649930),(420078,4649930)],
                    Qt.ControlModifier)
        self.assert_selection({(0,0),(0,1),(1,0),(2,0),(2,1),(2,3)})
        self.assertEqual(self.grid.path.read_bytes(), self.crop_bytes)

    def test_drawing_line_polygon_erase_and_clear_are_separate_from_raster(self):
        dialog = self.open_editor()
        self.click_cell(0,0)
        sketch = dialog._map_tool.sketch
        project = QgsProject.instance()
        try:
            dialog.drawing.click()
            self.assertTrue(dialog.drawing.isChecked())
            self.stroke([(420005,4649995),(420045,4649992),(420070,4649985)])
            dialog.drawing_shape.setCurrentIndex(1)
            self.stroke([(420050,4649960),(420090,4649960),(420090,4649930),(420050,4649930)])
            self.assertEqual(sketch.count(),2)
            self.assertEqual(sorted(l.geometryType() for l in sketch.layers()),[1,2])
            self.assert_selection({(0,0)})
            dialog.drawing.click()
            self.assertFalse(dialog.drawing.isChecked())
            self.assertEqual(sketch.count(),2)
            dialog.erase_drawing.click()
            self.click_cell(2,2)
            self.assertEqual(sketch.count(),1)
            dialog.clear_drawings.click()
            self.assertEqual(sketch.count(),0)
            self.assert_selection({(0,0)})
            self.assertEqual(dialog.model.edits,{})
            self.assertEqual(self.grid.path.read_bytes(),self.crop_bytes)
        finally:
            ids = [layer.id() for layer in sketch.layers()]
            group = sketch._group()
            project.removeMapLayers(ids)
            if group:
                project.layerTreeRoot().removeChildNode(group)

    def test_siose_modeless_editor_selects_cells_on_canvas_and_restores_pan(self):
        from caumax_consulta.siose_controls import SioseControls
        owner = QDialog(self.canvas)
        owner.analysis = object()
        owner.iface = SimpleNamespace(mapCanvas=lambda: self.canvas)
        owner._disposed = False
        controller = SioseControls.__new__(SioseControls)
        controller.raster_editor = None
        controller.controller = SimpleNamespace(_disposed=False)
        controller.parent = owner
        controller.actions = Mock()
        controller.w = SimpleNamespace(
            _state={'basin_fingerprint': 'fixture',
                    'po_siose_info': {'clip': str(self.grid.path), 'buffer_metres': 0, 'log': ''},
                    'po_siose_result': {'source_path': str(self.grid.source)}},
            selected_po_source=lambda: 'siose')
        with patch('caumax_consulta.crop_edit.read_edit_grid',
                   return_value=replace(self.grid, crs_wkt=self.native_crs.toWkt())):
            controller.raster_edit()
        editor = controller.raster_editor
        self.assertIsNotNone(editor)
        self.dialog = editor
        self.assertFalse(editor.isModal())
        self.assertTrue(editor.map_pick.isChecked())
        self.assertFalse(self.pan_action.isChecked())
        self.click_cell(0, 0)
        self.assert_selection({(0, 0)})
        self.dialog = None
        editor.reject()
        self.assertIsNone(controller.raster_editor)
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertTrue(self.pan_action.isChecked())
        owner.deleteLater()

    def test_exact_grid_aligned_polygon_selects_cells_on_both_sides(self):
        from caumax_consulta.crop_sketch import polygon_cell_mask
        from qgis.core import QgsGeometry, QgsRectangle
        geom = QgsGeometry.fromRect(QgsRectangle(420025,4649950,420050,4649975))
        mask = polygon_cell_mask(geom,self.grid.transform,self.grid.valid)
        expected = np.zeros_like(self.grid.valid)
        expected[:3,:3] = True
        expected &= self.grid.valid
        np.testing.assert_array_equal(mask,expected)

    def test_map_click_ctrl_drag_and_table_share_the_selection_in_another_crs(self):
        previous_cursor = self.canvas.cursor().shape()
        dialog = self.open_editor()
        self.assertEqual(dialog.windowModality(), Qt.NonModal)
        tool = self.canvas.mapTool()
        self.assertIsNot(tool, self.pan)
        self.assertTrue(dialog.map_pick.isChecked())
        self.assertEqual(self.canvas.cursor().shape(), Qt.CrossCursor)
        self.assertFalse(self.pan_action.isChecked())
        self.assertEqual(dialog.map_pick.text(), "Selección por celdas")
        self.assertEqual(dialog.freehand_pick.text(), "Selección por polígono")
        self.assertFalse(dialog.map_pick.icon().isNull())
        self.assertFalse(dialog.freehand_pick.icon().isNull())
        self.click_cell(0, 0)
        self.assert_selection({(0, 0)})
        self.click_cell(2, 3, Qt.ControlModifier)
        self.assert_selection({(0, 0), (2, 3)})
        self.click_cell(0, 0, Qt.ControlModifier)
        self.assert_selection({(2, 3)})
        self.click_cell(1, 1)
        self.click_cell(-1, 1)
        self.assert_selection({(2, 3)})

        self.drag((0, 0), (2, 2))
        self.assert_selection({(row, column) for row in range(3) for column in range(3)
                               if (row, column) != (1, 1)})
        index = dialog.model.index(0, 3)
        QTest.mouseClick(dialog.view.viewport(), Qt.LeftButton, pos=dialog.view.visualRect(index).center())
        self.assert_selection({(0, 3)})
        highlight = tool._selection_band.asGeometry()
        self.assertTrue(highlight.contains(QgsGeometry.fromPointXY(self.canvas_cell(0, 3))))
        self.assertFalse(highlight.contains(QgsGeometry.fromPointXY(self.canvas_cell(0, 0))))
        dialog.map_pick.click()
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertEqual(self.canvas.cursor().shape(), previous_cursor)
        dialog.map_pick.click()
        self.assertIsNot(self.canvas.mapTool(), self.pan)
        self.assert_selection({(0, 3)})

    def test_ctrl_rectangles_keep_overlaps_and_edit_each_valid_cell_once(self):
        dialog = self.open_editor()
        self.drag((0, 0), (1, 2), Qt.ControlModifier)
        first = {(0, 0), (0, 1), (0, 2), (1, 0), (1, 2)}
        self.assert_selection(first)
        self.drag((1, 1), (2, 3), Qt.ControlModifier)
        union = first | {(1, 2), (1, 3), (2, 1), (2, 2), (2, 3)}
        self.assert_selection(union)
        self.drag((1, 1), (2, 3), Qt.ControlModifier, release_modifiers=Qt.NoModifier)
        self.assert_selection(union)
        # QgsRubberBand.asGeometry() can group adjacent painted rectangles
        # into rings of one polygon on older QGIS. Test each drawn rectangle
        # at every cell centre, including the shared cell and the NoData hole.
        band = self.canvas.mapTool()._selection_band.asGeometry()
        parts = band.asMultiPolygon() if band.isMultipart() else [band.asPolygon()]
        rectangles = [QgsGeometry.fromPolygonXY([ring]) for part in parts for ring in part]
        for cell in np.ndindex(self.grid.valid.shape):
            point = QgsGeometry.fromPointXY(self.canvas_cell(*cell))
            self.assertEqual(sum(r.contains(point) for r in rectangles), int(cell in union), cell)
        with submit_value('add', '2'):
            QTest.mouseClick(self.viewport, Qt.RightButton, pos=self.pixel(1, 2))
        self.assertEqual(dialog.model.edits, {cell: self.grid.original[cell] + 2 for cell in union})
        self.drag((0, 2), (0, 3))
        self.assert_selection({(0, 2), (0, 3)})

    def test_bulk_values_update_selected_table_cells_without_writing_the_raster(self):
        dialog = self.open_editor()
        self.click_cell(0, 0)
        self.click_cell(2, 3, Qt.ControlModifier)
        with submit_value('value', '32,5') as input_value:
            QTest.mouseClick(self.viewport, Qt.RightButton, pos=self.pixel(2, 3))
        input_value.assert_called_once()
        self.assertEqual(dialog.model.edits, {(0, 0): 32.5, (2, 3): 32.5})
        self.assertEqual(dialog.model.index(0, 0).data(), '32,5')
        self.assertEqual(dialog.model.index(1, 1).data(), '—')
        self.assertIn('2', dialog.status.text())

        with submit_value('value', '-7', error='no negativo'):
            QTest.mouseClick(self.viewport, Qt.RightButton, pos=self.pixel(2, 3))
        self.assertEqual(dialog.model.edits, {(0, 0): 32.5, (2, 3): 32.5})
        self.assertEqual(dialog.model.invalid_edits, {})
        with submit_value('value', '41') as input_value:
            QTest.mouseDClick(self.viewport, Qt.LeftButton, pos=self.pixel(0, 2))
        input_value.assert_called_once()
        self.assert_selection({(0, 2)})
        self.assertEqual(dialog.model.edits, {(0, 0): 32.5, (0, 2): 41., (2, 3): 32.5})
        self.assertEqual(self.grid.path.read_bytes(), self.crop_bytes)
        dialog.reject()
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertTrue(self.pan_action.isChecked())
        self.assertEqual(self.grid.path.read_bytes(), self.crop_bytes)

    def test_undo_restores_every_pending_value_from_map_and_table(self):
        dialog = self.open_editor()
        model = dialog.model
        tool = self.canvas.mapTool()
        save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
        self.assertEqual(dialog.undo_edits.text(), 'Deshacer')
        self.assertFalse(dialog.undo_edits.icon().isNull())
        toolbar = dialog._selection_toolbar
        row, col, _, _ = toolbar.getItemPosition(toolbar.indexOf(dialog.assign_value))
        self.assertIs(toolbar.itemAtPosition(row, col + 1).widget(), dialog.undo_edits)
        self.assertEqual(dialog.assign_value.y(), dialog.undo_edits.y())

        selected = {(0, 0), (2, 3)}
        self.click_cell(0, 0)
        self.click_cell(2, 3, Qt.ControlModifier)
        with submit_value('add', '2,5'):
            QTest.mouseClick(self.viewport, Qt.RightButton, pos=self.pixel(2, 3))
        with submit_value('multiply', '2'):
            dialog.assign_value.click()
        self.assertTrue(model.setData(model.index(1, 0), '25,75'))
        self.assertEqual(model.edits, {(0, 0): 25., (2, 3): 47., (1, 0): 25.75})

        invalid = model.index(0, 1)
        dialog.view.edit(invalid)
        entry = dialog.view.findChild(QLineEdit)
        self.assertIsNotNone(entry)
        entry.setText('-9')
        QTest.mouseClick(dialog.undo_edits, Qt.LeftButton)
        self.app.processEvents()
        self.assertEqual(model.edits, {})
        self.assertEqual(model.invalid_edits, {})
        for row, column, original in ((0, 0, '10'), (2, 3, '21'), (1, 0, '14'), (0, 1, '11')):
            self.assertEqual(model.index(row, column).data(), original)
        self.assertEqual(dialog.status.text(), 'Celdas modificadas en esta edición: 0')
        self.assert_selection(selected)
        self.assertIs(self.canvas.mapTool(), tool)
        self.assertEqual(self.grid.path.read_bytes(), self.crop_bytes)

        with submit_value('value', '6,25'):
            QTest.mouseClick(self.viewport, Qt.RightButton, pos=self.pixel(2, 3))
        QTest.mouseClick(save, Qt.LeftButton)
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(model.edits, {cell: 6.25 for cell in selected})
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertEqual(self.grid.path.read_bytes(), self.crop_bytes)

    def test_map_selection_applies_arithmetic_to_each_current_value_atomically(self):
        dialog = self.open_editor()
        self.click_cell(0, 0)
        self.click_cell(2, 3, Qt.ControlModifier)
        for operation, value, expected in (
                ('add', '2,5', (12.5, 23.5)),
                ('multiply', '2', (25., 47.)),
                ('percent', '110', (27.5, 51.7)),
                ('change_percent', '−20', (22., 41.36)),
                ('add', '-5', (17., 36.36))):
            with self.subTest(operation=operation, value=value):
                with submit_value(operation, value):
                    dialog.assign_value.click()
                np.testing.assert_allclose([dialog.model.edits[(0, 0)], dialog.model.edits[(2, 3)]], expected)
        before = dialog.model.edits.copy()
        with submit_value('add', '-30', error='no negativo'):
            QTest.mouseClick(self.viewport, Qt.RightButton, pos=self.pixel(2, 3))
        self.assertEqual(dialog.model.edits, before)
        with submit_value('multiply', '1e308', error='no negativo'):
            dialog.assign_value.click()
        self.assertEqual(dialog.model.edits, before)
        self.assert_selection({(0, 0), (2, 3)})
        self.assertEqual(self.grid.path.read_bytes(), self.crop_bytes)

    def test_distribution_uses_only_unselected_valid_cells_inside_the_divide(self):
        basin = self.grid.valid.copy()
        basin[2, :] = False
        dialog = CropEditorDialog(self.grid, 'Pd-T', basin_mask=basin)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        # A previous edit inside the basin is included as its current value.
        self.assertTrue(dialog.model.setData(dialog.model.index(0, 1), '20'))
        selected = np.zeros_like(basin)
        selected[0, 0] = selected[2, 3] = True
        dialog._pick_cells(selected, False)
        for operation, expected in (('p10', 12.5), ('p50', 15.), ('p90', 18.5), ('mean', 92. / 6)):
            with self.subTest(operation=operation):
                with submit_value(operation):
                    dialog.assign_value.click()
                self.assertAlmostEqual(dialog.model.edits[(0, 0)], expected)
                self.assertAlmostEqual(dialog.model.edits[(2, 3)], expected)
        before = dialog.model.edits.copy()
        dialog._pick_cells(self.grid.valid, False)
        with submit_value('p50', error='No quedan celdas válidas'):
            dialog.assign_value.click()
        self.assertEqual(dialog.model.edits, before)
        self.assertEqual(self.grid.path.read_bytes(), self.crop_bytes)

    def test_closing_does_not_replace_a_tool_selected_after_the_editor_opened(self):
        dialog = self.open_editor()
        self.click_cell(2, 3)
        replacement = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(replacement)
        self.assertFalse(dialog.map_pick.isChecked())
        dialog.reject()
        self.assertIs(self.canvas.mapTool(), replacement)

    def test_two_editors_restore_the_real_qgis_tool_if_the_first_closes(self):
        first = self.open_editor()
        second = CropEditorDialog(self.grid, 'Pd-T', canvas=self.canvas, native_crs=self.native_crs)
        second.setAttribute(Qt.WA_DontShowOnScreen, True)
        second.show()
        first.reject()
        self.assertIs(self.canvas.mapTool(), second._map_tool)
        second.reject()
        second.deleteLater()
        self.assertIs(self.canvas.mapTool(), self.pan)


if __name__ == '__main__':
    unittest.main()
