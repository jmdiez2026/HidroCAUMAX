"""Exercise thresholds on one linked morphology dialog with real Qt and QGIS."""
from dataclasses import replace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsRectangle

import test_morphology_link as fixture
from caumax_consulta.morphology_export_data import workbook_dataset
from caumax_consulta.morphology_geomorphons import GEOMORPHONS


class MorphologyThresholdDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.MorphologyLinkTests.setUpClass()

    def setUp(self):
        self.viewer = fixture.MorphologyLinkTests()
        self.addCleanup(self.viewer.doCleanups)
        self.viewer.setUp()

    def free_viewer(self):
        f = self.viewer.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        dialog = self.viewer.open_viewer(f.make_dialog())
        self.addCleanup(dialog.close)
        return dialog

    def wait_for(self, condition, message):
        for _ in range(250):
            if condition():
                return
            QTest.qWait(20)
        self.fail(message())

    def threshold_at(self, dialog, value):
        controls = dialog.threshold_filter
        self.assertTrue(controls.check.isVisible())
        if not controls.check.isChecked():
            controls.check.click()
        controls.spin.setValue(value)
        self.wait_for(lambda: controls.overlay is not None and controls.overlay.value == value,
                      controls.summary.text)
        return controls.overlay

    def test_histogram_link_keeps_options_and_errors_in_the_general_viewer(self):
        from caumax_consulta.pfafstetter import MODE

        f = self.viewer.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        basin = f.make_dialog()
        basin.show()
        basin._auto_hydrology_timer.stop()
        basin._refresh_flow_animation_button()
        basin.hypsometry_widget.distribution.view_3d_button.click()
        d = basin._morphology_dialog
        self.addCleanup(d.close)
        self.assertTrue(d.status.isVisible())
        self.assertFalse(d.results_pane.isVisible())
        self.assertFalse(d.chart.isVisible())
        self.viewer.wait(d)
        self.assertTrue(d.map.isVisible())
        self.assertFalse(d.status.isVisible())
        self.assertFalse(d.threshold_filter.isVisible())
        self.assertFalse(d.interval.isVisible())
        self.assertGreater(d.map.height(), .8*d.split.height())
        self.viewer.show_map(d, '2d', 'basin')
        distribution = basin.hypsometry_widget.distribution
        distribution.amplitude_spin.setValue(2.)
        self.wait_for(lambda: bool(distribution.rows) and d.interval.value() == 2.,
                      distribution.toolTip)
        self.viewer.wait(d)
        self.assertFalse(d.status.isVisible())
        self.assertEqual(workbook_dataset(d), distribution.export_dataset())
        pos = self.viewer.position(d, 1, 1)
        before = d.map.grab().toImage()
        QTest.mouseClick(d.map, Qt.LeftButton, pos=pos)
        band, color = d.chart_highlight()
        index = distribution.active_index
        self.assertEqual(color, QColor(distribution.color_for_index(index)))
        self.assertEqual(band[1], distribution.rows[index][1])
        self.assertNotEqual(d.map.grab().toImage(), before)
        self.viewer.sample_classification(d)
        d.mode.setCurrentText(MODE)
        self.assertFalse(d.status.isVisible())
        self.assertNotIn('barra', d.legend.text())
        self.viewer.ai_request.assert_not_called()
        d.select_mode('Altitud')
        d.close()
        distribution.amplitude_spin.setValue(3.)
        distribution.view_3d_button.click()
        self.assertEqual(d.interval.value(), 3.)
        self.assertFalse(d.results_pane.isVisible())
        basin.morphology_button.click()
        self.assertTrue(d.results_pane.isVisible())
        self.assertTrue(d.chart.isVisible())
        d.interval.setValue(.001)
        self.assertTrue(d.status.isVisible())
        self.assertIn('4096', d.status.text())
        d.interval.setValue(2.)
        self.viewer.wait(d)
        self.assertTrue(self.threshold_at(d, 113.).mask.any())
        self.assertIsNone(d.chart_highlight())
        self.assertTrue(d.threshold_filter.summary.isVisible())
        distribution.view_3d_button.click()
        self.assertFalse(d.threshold_filter.isVisible())
        self.assertFalse(d.threshold_filter.active)
        basin.morphology_button.click()
        self.wait_for(lambda: d.threshold_filter.active, d.threshold_filter.summary.text)
        self.assertEqual(d.threshold_filter.spin.value(), 113.)

    def map_color(self, dialog, row, col):
        point = self.viewer.position(dialog, row, col)
        rendered = dialog.map.grab().toImage()
        return rendered.pixelColor(point * rendered.devicePixelRatio())

    def test_hypsometry_uses_closure_in_linked_view_and_workbook(self):
        dialog = self.free_viewer()
        basin = self.viewer.fixture.analysis
        self.assertEqual(dialog.data.elevations.min(), 106.)
        self.assertEqual({label: value for label, value, _ in dialog.statistics}['Mínimo'], 112.)
        self.assertTrue(self.threshold_at(dialog, 112.).mask.all())
        dialog.interval.setValue(5.)
        self.wait_for(lambda: dialog.field.width == 5., dialog.status.text)
        self.assertEqual(dialog.field.edges[0], 112.)
        self.assertTrue(self.threshold_at(dialog, 112.).mask.all())
        dialog.threshold_filter.check.click()

        dialog.mode.setCurrentText('Hipsometría')
        stats = {label: value for label, value, _ in dialog.statistics}
        self.assertEqual(stats['Mínimo'], 112.)
        self.assertEqual(stats['Mediana'], 112.)
        self.assertAlmostEqual(stats['Media'], 1024 / 9)
        last = dialog.table.rowCount() - 1
        self.assertEqual(dialog.table.item(last, 1).text(), '112')
        self.assertEqual(dialog.map.row_at_xy(basin.outlet_x - 25, basin.outlet_y + 25, 0), last)
        dialog.select_row(last)
        dialog.highlight_transparency.setValue(0)
        self.assertEqual(self.map_color(dialog, 0, 0), QColor(dialog.highlight_color))
        overlay = self.threshold_at(dialog, 112.)
        self.assertTrue(overlay.mask.all())
        self.assertIn('100 %', dialog.threshold_filter.summary.text())

        dialog.relative.setChecked(True)
        _, rows, (chart,) = workbook_dataset(dialog)
        self.assertEqual(rows[-1], (100., 112., 0.))
        self.assertEqual(chart.y_title, 'Cota relativa (%)')
        dialog.relative.setChecked(False)
        _, rows, _ = workbook_dataset(dialog)
        self.assertEqual(rows[-1], (100., 112., basin.area_m2))

    def test_altitude_threshold_for_both_maps_and_qgis_survives_new_intervals(self):
        dialog = self.free_viewer()
        # This test samples the fill, not the isoline through cell (2, 1).
        dialog.show_contours.setChecked(False)
        controls = dialog.threshold_filter
        f = self.viewer.fixture
        original_extent = QgsRectangle(f.canvas.extent())
        self.assertFalse(controls.spin.isEnabled())
        dialog.table.selectRow(0)
        self.assertEqual(dialog.selected, 0)
        expected = np.array([[False, False, False], [False, False, True], [True, True, True]])
        overlay = self.threshold_at(dialog, 113.)
        self.assertEqual(dialog.selected, -1)
        self.assertEqual(dialog.table.currentRow(), -1)
        self.assertFalse(dialog.table.selectedItems())
        dialog.preview_row(0)
        self.assertIsNone(dialog.hovered)
        np.testing.assert_array_equal(overlay.mask, expected)
        self.assertIn('0,25 ha', controls.summary.text())
        self.assertIn('44,44 %', controls.summary.text())

        dialog.interval.setValue(2.)
        self.wait_for(lambda: dialog.field.width == 2. and controls.overlay is not None,
                      lambda: dialog.status.text() + '\n' + controls.summary.text())
        self.assertEqual(controls.spin.value(), 113.)
        np.testing.assert_array_equal(controls.overlay.mask, expected)

        dialog.highlight_transparency.setValue(0)
        highlight = QColor(dialog.highlight_color)
        for view, background in (('2d', 'plain'), ('3d', 'basin')):
            with self.subTest(view=view):
                self.viewer.show_map(dialog, view, background)
                self.assertEqual(self.map_color(dialog, 2, 1), highlight)
                self.assertNotEqual(self.map_color(dialog, 0, 1), highlight)

        if dialog.link is None or not dialog.link.visible:
            dialog.qgis.click()
        self.viewer.wait(dialog)
        self.assertTrue(dialog.link.visible)
        layer = f.project.mapLayer(dialog.link.layer_id)
        self.assertIn('≥ 113 m', layer.name())
        raster = gdal.Open(layer.source())
        west, _, _, north = dialog.data.extent
        x, dx, _, y, _, dy = raster.GetGeoTransform()
        col = int((west + 37.5 - x) / dx)
        row = int((north - 62.5 - y) / dy)
        self.assertEqual(tuple(raster.ReadAsArray(col, row, 1, 1)[:, 0, 0]), highlight.getRgb())
        raster = None
        self.assertEqual(f.canvas.extent(), original_extent)

        dialog.clear_highlight()
        self.assertFalse(controls.check.isChecked())
        self.assertIsNone(controls.overlay)
        self.assertFalse(controls.summary.isVisible())
        self.viewer.wait(dialog)
        self.assertNotIn('≥', layer.name())
        self.assertEqual(f.canvas.extent(), original_extent)

    def test_switching_to_shared_geomorphons_clears_the_altitude_threshold(self):
        dialog = self.free_viewer()
        controls = dialog.threshold_filter
        self.assertTrue(self.threshold_at(dialog, 113.).mask.any())
        with patch.object(dialog.terrain_raster_panel, 'activate_raster', return_value=True) as activate:
            dialog.select_mode(GEOMORPHONS)
        activate.assert_called_once_with('geomorphons')
        self.assertTrue(dialog.raster_mode)
        self.assertFalse(controls.active)
        self.assertFalse(controls.check.isEnabled())
        self.assertFalse(controls.summary.isVisible())
        self.assertIsNone(controls.overlay)
        self.assertIsNone(controls._task)
        self.assertFalse(controls._timer.isActive())
        self.assertIsNone(workbook_dataset(dialog))
        self.assertFalse(dialog.export_excel.isEnabled())
        self.assertTrue(dialog.save_image.isEnabled())
        self.assertTrue(dialog.pdf.isEnabled())

    def test_threshold_controls_are_hidden_in_other_basin_dialogs(self):
        for basin in self.viewer.dialogs:
            with self.subTest(source=basin.query.source_kind):
                dialog = self.viewer.open_viewer(basin)
                self.assertFalse(dialog.threshold_filter.check.isVisible())
                self.assertFalse(dialog.threshold_filter.summary.isVisible())
                dialog.close()
