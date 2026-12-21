"""Edit P₀ polygons in the two basin dialogs using real GeoTIFFs and QGIS map tools."""
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMessageBox

from caumax_consulta.clc2000 import CLCFeature, clipped_edition
from caumax_consulta.crop_edit import CropEditTask
import test_crop_edit_dialog as fixture
import test_crop_map_editor as canvas_fixture
from test_crop_map_editor import submit_value
from test_rational_basin import _write


class BasinPolygonTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.CropEditDialogTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.enterContext(patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes))

    def test_ic52_po_polygons(self):
        self.check_sources()

    def test_snczi_po_polygons(self):
        self.fx.open_snczi_clip_dialog()
        self.check_sources()

    def prepare_internal(self):
        # Supply local CLC and soil inputs, then calculate the actual P₀ grid.
        fx = self.fx
        soil = fx.folder / 'hysogs.tif'
        _write(soil, np.full((9, 9), 3, np.float32), fx.case.fixture.transform, fx.case.fixture.reference)
        self.enterContext(patch('caumax_consulta.internal_po_controller.inputs', return_value={'hysogs': soil}))
        self.enterContext(patch('caumax_consulta.internal_po_controller.results_directory', return_value=fx.folder))
        fx.widget.set_po_soil_choice(dict(active='hysogs', checked=['hysogs']))
        analysis = fx.dialog.analysis
        clc = fx.dialog._clc2000_controller
        clc._timer.stop()
        feature = CLCFeature('112', 'Uso simulado', bytes(analysis.geometry_wkb))
        clc.result = clipped_edition((feature,), analysis.geometry_wkb, analysis.crs_wkt)
        clc.crop_changed.emit()
        controller = fx.dialog._internal_po_controller
        controller.timer.stop()
        controller._calculate()
        task = controller._task
        self.assertIsNotNone(task, fx.widget.po_internal_status_label.text())
        self.assertTrue(task.run(), task.error)
        task.finished(True)

    def check_sources(self):
        fx = self.fx
        for kind, source in (('po', 'adr100'), ('po500', 'miteco500'), ('po_internal', 'internal')):
            with self.subTest(kind=kind):
                fx.widget.set_po_source(source)
                fx.dialog._auto_hydrology_timer.stop()
                if kind == 'po_internal':
                    self.prepare_internal()
                fx.dialog._clip_po_to_basin(kind)
                task = getattr(fx.dialog, '_' + kind + '_clip_task')
                self.assertIsNotNone(task)
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                fx.control(kind, 'edit_button').click()
                editor = fx.dialog._clip_editor
                self.assertIsNotNone(editor, fx.warnings.call_args)
                try:
                    self.check_polygon(editor, kind)
                finally:
                    editor.reject()
                # Reopen the edited GeoTIFF through the same P₀ card. The
                # polygon remains editable after all in-memory UI state is gone.
                fx.control(kind, 'edit_button').click()
                reopened = fx.dialog._clip_editor
                self.assertIsNotNone(reopened, fx.warnings.call_args)
                try:
                    reopened.freehand_pick.click()
                    self.assertEqual(reopened.polygon_table.rowCount(), 1)
                    reopened.polygon_table.selectRow(0)
                    self.assertTrue(reopened.polygon_modify.isEnabled())
                finally:
                    reopened.reject()
                fx.assert_originals()

    def check_polygon(self, editor, kind):
        fx = self.fx
        editor.freehand_pick.click()
        tool = fx.case.canvas.mapTool()
        self.assertIs(tool, editor._map_tool)
        self.assertEqual(tool.mode, 'freehand')
        grid = editor.model.grid
        self.assertEqual(grid.kind, kind)
        original = grid.raw.copy()
        row, col = (size // 2 for size in original.shape)
        # Keep the contour strictly inside the central cell of each resolution.
        vertices = [(col + dx, row + dy) for dx, dy in ((.1, .1), (.9, .1), (.9, .9), (.1, .9))]
        with submit_value('value', '23,5') as prompt:
            tool.polygonFinished.emit(vertices)
        prompt.assert_called_once()

        def saved(value):
            task = fx.dialog._clip_edit_task
            self.assertIsInstance(task, CropEditTask, editor.status.text())
            self.assertTrue(tool.suspended)
            fx.finish_edit(task)
            self.assertFalse(tool.suspended)
            self.assertIs(fx.dialog._clip_editor, editor)
            self.assertIs(fx.case.canvas.mapTool(), tool)
            self.assertEqual(editor.model.grid.path, task.path)
            expected = original.copy()
            expected[row, col] = value
            raster = gdal.Open(str(task.path), gdal.GA_ReadOnly)
            np.testing.assert_array_equal(raster.ReadAsArray(), expected)
            raster = None
            expected_mean = float(expected[editor.model.basin_mask].astype(float).mean())
            self.assertAlmostEqual(fx.dialog._crop_record(kind)['mean_mm'], expected_mean)
            self.assertEqual(editor.polygon_table.rowCount(), 1)
            editor.polygon_table.selectRow(0)
            self.assertTrue(editor.polygon_toggle.isEnabled())

        saved(23.5)
        self.assertTrue(editor.follow_edge.isEnabled())
        with submit_value('value', '36,25') as prompt:
            editor.polygon_modify.click()
        prompt.assert_called_once()
        saved(36.25)
        editor.polygon_toggle.click()
        saved(original[row, col])
        editor.polygon_toggle.click()
        saved(36.25)


class PolygonMapGesturesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        canvas_fixture.CropMapEditorTests.setUpClass()

    def setUp(self):
        self.map = canvas_fixture.CropMapEditorTests()
        self.map.setUp()
        self.addCleanup(self.map.doCleanups)
        self.addCleanup(self.map.tearDown)
        self.editor = self.map.open_editor()
        self.editor.freehand_pick.click()

    def click(self, x, y, *, double=False):
        # The source raster is in EPSG:25830 and the canvas is in EPSG:3857.
        position = self.map.pixel(y - .5, x - .5)
        event = QTest.mouseDClick if double else QTest.mouseClick
        event(self.map.viewport, Qt.LeftButton, pos=position)

    def test_double_click_and_follow_edge_preserve_neighbour_and_nodata(self):
        with submit_value('value', '20,5') as prompt:
            self.click(.1, .1)
            self.click(1.9, .1)
            self.click(1.9, 1.9)
            prompt.assert_not_called()
            self.click(.1, 1.9, double=True)
        prompt.assert_called_once()
        expected = {(0, 0): 20.5, (0, 1): 20.5, (1, 0): 20.5}
        self.assertEqual(self.editor.model.edits, expected)
        self.editor.follow_edge.click()
        self.assertTrue(self.editor.follow_edge.isChecked())
        with submit_value('value', '30') as prompt:
            self.click(1.3, .3)
            self.click(2.9, .3)
            self.click(2.9, 1.7)
            prompt.assert_not_called()
            self.click(1.3, 1.7)
        prompt.assert_called_once()
        expected.update({(0, 2): 30., (1, 2): 30.})
        self.assertEqual(self.editor.model.edits, expected)
        self.assertEqual(self.editor.polygon_table.rowCount(), 2)
        self.assertEqual(self.map.grid.path.read_bytes(), self.map.crop_bytes)

    def test_freehand_escape_and_enter(self):
        vertices = [(420055, 4649970), (420095, 4649970),
                    (420095, 4649955), (420055, 4649955)]
        with submit_value('value', '42') as prompt:
            self.map.stroke(vertices)
            self.assertTrue(self.editor._map_tool.has_polygon)
            QTest.keyClick(self.map.canvas, Qt.Key_Escape)
            self.assertFalse(self.editor._map_tool.has_polygon)
            self.assertFalse(self.editor.model.edits)
            self.map.stroke(vertices)
            prompt.assert_not_called()
            QTest.keyClick(self.map.canvas, Qt.Key_Return)
        prompt.assert_called_once()
        self.assertEqual(self.editor.model.edits, {(1, 2): 42., (1, 3): 42.})
        self.assertFalse(self.editor._map_tool.has_polygon)
