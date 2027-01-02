"""Verify that the QGIS canvas drives the basin chart and its terrain view."""
import unittest

import numpy as np
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsPointXY, QgsRectangle
from qgis.gui import QgsMapToolEmitPoint

import test_hypsometry_map_link as fixture
from caumax_consulta.hypsometry import HYPSOMETRY_HIGHLIGHT_COLOR
from caumax_consulta.morphology_map import PROFILE_MODE


class QgisChartViewerLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.HypsometryMapLinkTests.setUpClass()

    def setUp(self):
        self.basin = fixture.HypsometryMapLinkTests()
        self.addCleanup(self.basin.doCleanups)
        self.basin.setUp()
        self.hypsometry = self.basin.open_dialog('free_basin', 'Análisis de cuenca')
        self.dialog = self.basin.fixture.dialogs[-1]
        self.dialog._auto_hydrology_timer.stop()
        self.canvas = self.basin.canvas
        self.canvas.setRotation(19.)
        self.original_view = self.canvas_view()

    def canvas_view(self):
        return (QgsRectangle(self.canvas.extent()), QgsPointXY(self.canvas.center()), self.canvas.scale(),
                self.canvas.rotation(), self.canvas.mapSettings().destinationCrs())

    def open_from_chart(self, button, mode):
        self.dialog._refresh_flow_animation_button()
        self.assertTrue(button.isEnabled())
        button.click()
        viewer = self.dialog._morphology_dialog
        self.assertTrue(viewer.isVisible())
        self.basin.wait_for(self.hypsometry, lambda: viewer.data is not None and viewer.task is None)
        self.assertEqual(viewer.mode_key, mode)
        self.assertEqual(viewer.mode.currentText(), 'Altimetría' if mode == 'Altitud' else mode)
        self.assertEqual(viewer.view.currentData(), '3d')
        viewer.background.setCurrentIndex(viewer.background.findData('plain'))
        self.assertTrue(viewer.pick.isEnabled())
        self.assertTrue(viewer.pick.isChecked())
        self.assertIs(self.canvas.mapTool(), self.basin.pan)
        self.assertEqual(self.canvas_view(), self.original_view)
        return viewer

    def leave_canvas(self):
        QCoreApplication.sendEvent(self.canvas.viewport(), QEvent(QEvent.Leave))

    def test_altimetry_selects_exact_colored_band_in_histogram_and_viewer(self):
        widget = self.hypsometry
        distribution = widget.distribution
        distribution.amplitude_spin.setValue(2.)
        self.basin.wait_for(widget, lambda: len(distribution.rows) == 3)
        viewer = self.open_from_chart(distribution.view_3d_button, 'Altitud')
        self.assertFalse(viewer.results_pane.isVisible())
        viewer.highlight_transparency.setValue(35)
        preview = viewer.map.grab().toImage()

        # 116 m is an interior class break and belongs to the upper interval.
        upper = 500037.5, 4699912.5
        lower = 500087.5, 4699937.5
        self.basin.map_move(*upper)
        self.basin.wait_for(widget, lambda: distribution.active_index == 2)
        self.assertIsNone(widget._interval_pinned)
        interval, color = viewer.chart_highlight()
        self.assertEqual(interval, (116., distribution.rows[-1][1], True))
        self.assertEqual(color.name(), distribution.color_for_index(2))
        self.assertNotEqual(viewer.map.grab().toImage(), preview)

        self.basin.map_click(*upper)
        self.basin.wait_for(widget, lambda: widget._interval_pinned == 2)
        self.basin.map_move(*lower)
        self.basin.wait_for(widget, lambda: distribution.active_index == 0)
        self.assertEqual(viewer.chart_highlight()[1].name(), distribution.color_for_index(0))
        self.leave_canvas()
        self.basin.wait_for(widget, lambda: distribution.active_index == 2)
        self.assertEqual(viewer.chart_highlight()[0], interval)
        self.assertIsNone(widget.selected_elevation_m())
        self.assertEqual(self.canvas_view(), self.original_view)
        viewer.close()
        self.assertIs(self.canvas.mapTool(), self.basin.pan)

    def test_hypsometric_curve_selects_the_cota_and_ignores_nodata(self):
        widget = self.hypsometry
        viewer = self.open_from_chart(widget.view_3d_button, 'Hipsometría')
        self.assertFalse(viewer.chart.isVisible())
        self.assertFalse(viewer.results_pane.isVisible())
        viewer.view.setCurrentIndex(viewer.view.findData('2d'))
        viewer.highlight_transparency.setValue(35)
        preview = viewer.map.grab().toImage()

        lower = 500087.5, 4699937.5
        upper = 500037.5, 4699912.5
        nodata = 500037.5, 4699962.5
        self.basin.map_move(*lower)
        self.basin.wait_for(widget, lambda: widget.viewer_curve_elevation() == 113.)
        self.assertIsNone(widget.selected_elevation_m())
        self.assertEqual(viewer.chart_highlight()[0], 113.)
        self.assertEqual(viewer.chart_highlight()[1].name(), HYPSOMETRY_HIGHLIGHT_COLOR.lower())
        self.assertNotEqual(viewer.map.grab().toImage(), preview)

        self.basin.map_click(*lower)
        self.basin.wait_for(widget, lambda: widget.selected_elevation_m() == 113.)
        self.basin.map_move(*upper)
        self.basin.wait_for(widget, lambda: widget.viewer_curve_elevation() == 116.)
        self.assertEqual(viewer.chart_highlight()[0], 116.)
        self.basin.map_move(*nodata)
        self.basin.wait_for(widget, lambda: widget.viewer_curve_elevation() == 113.)
        self.basin.map_click(*nodata)
        self.assertEqual(widget.selected_elevation_m(), 113.)
        self.assertEqual(viewer.chart_highlight()[0], 113.)
        self.assertIsNone(widget._interval_pinned)
        self.assertEqual(self.canvas_view(), self.original_view)

        data = widget.plot_data()
        index = min(range(len(data['elevations'])), key=lambda i: abs(data['elevations'][i] - 115.))
        self.basin.mouse_move(widget.canvas, self.basin.chart_position(widget, index))
        self.basin.wait_for(widget, lambda: widget.viewer_curve_elevation() != 113.)
        self.assertEqual(viewer.chart_highlight()[0], widget.viewer_curve_elevation())
        QCoreApplication.sendEvent(widget.canvas, QEvent(QEvent.Leave))
        self.basin.wait_for(widget, lambda: viewer.chart_highlight()[0] == 113.)

        other_tool = QgsMapToolEmitPoint(self.canvas)
        self.canvas.setMapTool(other_tool)
        self.basin.map_move(*upper)
        self.basin.map_click(*upper)
        self.assertIs(self.canvas.mapTool(), other_tool)
        self.assertEqual(widget.selected_elevation_m(), 113.)
        self.assertEqual(viewer.chart_highlight()[0], 113.)
        self.canvas.setMapTool(self.basin.pan)
        QTest.keyClick(self.canvas.viewport(), Qt.Key_Escape)
        self.assertTrue(viewer.isVisible())
        self.assertFalse(viewer.pick.isChecked())
        self.assertIs(self.canvas.mapTool(), self.basin.pan)
        self.basin.map_move(*upper)
        QTest.qWait(120)
        self.assertEqual(widget.viewer_curve_elevation(), 113.)
        viewer.pick.click()
        self.assertTrue(viewer.pick.isChecked())
        self.assertIs(self.canvas.mapTool(), self.basin.pan)
        self.basin.map_move(*upper)
        self.basin.wait_for(widget, lambda: widget.viewer_curve_elevation() == 116.)

        threshold = viewer.threshold_filter
        self.assertFalse(threshold.isVisible())
        self.assertFalse(threshold.check.isEnabled())
        self.assertFalse(viewer.chart.isVisible())
        self.assertFalse(viewer.results_pane.isVisible())
        self.dialog.morphology_button.click()
        self.assertIs(self.dialog._morphology_dialog, viewer)
        self.assertTrue(threshold.isVisible())
        self.assertTrue(threshold.check.isEnabled())
        threshold.check.click()
        threshold.spin.setValue(113.)
        self.basin.wait_for(widget, lambda: threshold.overlay is not None and threshold.overlay.value == 113.)
        self.assertTrue(threshold.summary.isVisible())
        for value in ('≥ 113 m', '0,25 ha', '50 %'):
            self.assertIn(value, threshold.summary.text())
        self.assertTrue(viewer.chart.isVisible())
        self.assertTrue(viewer.results_pane.isVisible())

    def test_longitudinal_profile_interpolates_the_qgis_position_in_both_tables(self):
        profile = self.dialog.course_terrain_widget
        viewer = self.open_from_chart(profile.view_3d_button, PROFILE_MODE)
        self.assertFalse(viewer.legend.isVisible())
        self.assertFalse(viewer.status.isVisible())
        start, end = profile.relief_routes()[0]
        target = start + .65 * (end - start)
        length = profile.rows[-1, 0]
        preview = viewer.map.grab().toImage()

        self.basin.map_move(*target)
        self.basin.wait_for(self.hypsometry, lambda: profile.relief_point() is not None)
        abscissa = profile._selected_sample(profile.rows[:, 0])
        self.assertAlmostEqual(abscissa / length, .65, delta=.04)
        self.assertIsNone(profile.selected)
        self.assertEqual([table.model().highlighted for table in profile.profile_tables.tables], [1, 1])
        np.testing.assert_allclose(viewer.course_profile.relief_point(), target, rtol=0., atol=1.)
        self.assertNotEqual(viewer.map.grab().toImage(), preview)

        self.basin.map_click(*target)
        self.basin.wait_for(self.hypsometry, lambda: profile.selected is not None)
        pinned = profile.relief_point().copy()
        self.basin.map_move(*(start + .2 * (end - start)))
        self.basin.wait_for(self.hypsometry,
                            lambda: profile._selected_sample(profile.rows[:, 0]) / length < .3)
        self.leave_canvas()
        self.basin.wait_for(self.hypsometry, lambda: np.array_equal(profile.relief_point(), pinned))
        np.testing.assert_array_equal(viewer.course_profile.relief_point(), pinned)
        plot_point = profile.plot.xy(abscissa, profile._selected_sample(profile.heights)).toPoint()
        self.assertEqual(profile.plot.grab().toImage().pixelColor(plot_point).name(), '#ffa145')
        self.assertEqual(self.canvas_view(), self.original_view)

        # A drag remains a native Pan gesture and leaves the fixed station in place.
        surface = self.canvas.viewport()
        beginning = surface.rect().center()
        ending = beginning + QPoint(45, 28)
        QTest.mousePress(surface, Qt.LeftButton, pos=beginning)
        QCoreApplication.sendEvent(surface, QMouseEvent(
            QEvent.MouseMove, QPointF(ending), QPointF(surface.mapToGlobal(ending)),
            Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(surface, Qt.LeftButton, pos=ending)
        self.assertNotEqual(self.canvas_view()[1], self.original_view[1])
        np.testing.assert_array_equal(profile.relief_point(), pinned)
        viewer.close()
        self.assertIs(self.canvas.mapTool(), self.basin.pan)
