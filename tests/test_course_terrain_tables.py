"""Verify linked profile data and the shared 3D view in QGIS."""
import math
import unittest

import numpy as np
from qgis.PyQt.QtCore import QEvent, QItemSelectionModel, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QFontMetrics
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAbstractItemView, QApplication, QToolButton
from qgis.core import QgsPointXY

import test_hypsometry_map_link as fixture
from caumax_consulta.hypsometry import curve_chart_rect
from caumax_consulta.morphology_map import PROFILE_MODE
from caumax_consulta.morphology_relief import Perspective, Terrain


class CourseTerrainTablesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.HypsometryMapLinkTests.setUpClass()

    def setUp(self):
        self.basin = fixture.HypsometryMapLinkTests()
        self.addCleanup(self.basin.doCleanups)
        self.basin.setUp()
        self.hypso = self.basin.open_dialog('free_basin', 'Análisis de cuenca')
        self.dialog = self.basin.fixture.dialogs[-1]
        self.profile = self.dialog.course_terrain_widget

    def test_select_and_copy_full_and_central_profiles(self):
        panel = self.profile.profile_tables
        self.assertFalse(panel.tabs.isVisible())
        self.assertFalse(self.profile.export.button.isVisible())
        self.dialog.body_scroll.ensureWidgetVisible(panel.toggle)
        panel.toggle.click()
        self.assertTrue(panel.tabs.isVisible())
        full, central = panel.tables
        length = self.profile.rows[-1, 0]
        np.testing.assert_allclose(full.model().samples[:, 0], [0., length])
        np.testing.assert_allclose(central.model().samples[:, 0], [.1 * length, .85 * length])
        self.profile.select(1)
        self.assertEqual(full.model().highlighted, 1)
        self.assertEqual(central.model().highlighted, -1)

        panel.tabs.setCurrentWidget(central)
        first = central.model().index(0, 0)
        central.selectionModel().select(first, QItemSelectionModel.ClearAndSelect)
        QTest.keyClick(central, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(QApplication.clipboard().text(), central.model().data(first))
        central.copy(complete=True)
        self.assertTrue(QApplication.clipboard().text().startswith('Abscisado (km)\tAltitud (m)\tPendiente (m/m)\n'))
        self.dialog.body_scroll.ensureWidgetVisible(central)
        QTest.mouseClick(central.viewport(), Qt.LeftButton, pos=central.visualRect(first).center())
        self.assertEqual(self.profile.selected, 0)
        self.assertAlmostEqual(self.profile._selected_fraction, .1)
        central.entered.emit(central.model().index(1, 0))
        self.basin.wait_for(self.hypso, lambda: self.profile._hover.index == 0)
        self.assertAlmostEqual(self.profile._display_selection()[1], .85)
        QApplication.sendEvent(central.viewport(), QEvent(QEvent.Leave))
        self.assertAlmostEqual(self.profile._display_selection()[1], .1)

    def test_table_toggles_use_ninety_percent_of_the_previous_compact_height(self):
        distribution = self.hypso.distribution
        profile = self.profile.profile_tables
        self.basin.wait_for(self.hypso, lambda: bool(distribution.rows))
        paired = ((distribution.table_button, distribution.table), (profile.toggle, profile.tabs))
        for button, panel in paired:
            maximum_height = panel.maximumHeight()
            reference = QToolButton(button.parentWidget())
            self.addCleanup(reference.deleteLater)
            reference.setText(button.text())
            reference.setToolButtonStyle(button.toolButtonStyle())
            reference.setCheckable(True)
            for pixels in (12, 19):
                font = button.font()
                font.setPixelSize(pixels)
                button.setFont(font)
                reference.setFont(font)
                for opened in (False, True):
                    with self.subTest(button=button.text(), font_size=pixels, opened=opened):
                        arrow = Qt.DownArrow if opened else Qt.RightArrow
                        button.setChecked(opened)
                        reference.setChecked(opened)
                        reference.setArrowType(arrow)
                        QApplication.processEvents()
                        self.assertEqual(button.arrowType(), arrow)
                        self.assertEqual(button.width(), reference.sizeHint().width())
                        previous_height = round(.9 * reference.sizeHint().height())
                        self.assertEqual(button.height(), round(.9 * previous_height))
                        self.assertEqual(panel.isVisible(), opened)
                        self.assertEqual(panel.maximumHeight(), maximum_height)

    def test_linked_qgis_selection_shares_an_interpolated_station(self):
        profile = self.profile
        canvas = self.basin.canvas
        canvas.setRotation(14)
        view = (canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs())
        start, end = profile.rows[:, 1:]
        first = start + .27 * (end - start)
        second = start + .71 * (end - start)
        tolerance = .1
        full, central = profile.profile_tables.tables

        self.assertTrue(profile.set_linked_qgis_location(first, tolerance, pin=True))
        self.assertAlmostEqual(profile._selected_sample(profile.rows[:, 0]), .27 * profile.rows[-1, 0])
        self.assertEqual(full.model().highlighted, 0)
        self.assertEqual(central.model().highlighted, 0)
        self.assertLess(profile._marker.center().distance(
            self.basin.to_map.transform(QgsPointXY(*first))), 1e-6)

        self.assertTrue(profile.set_linked_qgis_location(second, tolerance))
        self.basin.wait_for(self.hypso, lambda: abs(profile._display_selection()[1] - .71) < 1e-6)
        np.testing.assert_allclose(profile.relief_point(), second)
        self.assertEqual(full.model().highlighted, 1)
        self.assertEqual(central.model().highlighted, 1)
        self.assertFalse(profile.set_linked_qgis_location(second + 100., tolerance))
        np.testing.assert_allclose(profile.relief_point(), first)

        profile.preview_relief_location((0, .71))
        self.basin.wait_for(self.hypso, lambda: abs(profile._display_selection()[1] - .71) < 1e-6)
        profile.set_linked_qgis_location(None)
        np.testing.assert_allclose(profile.relief_point(), second)
        profile.preview_relief_location(None)
        np.testing.assert_allclose(profile.relief_point(), first)
        self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs()), view)

    def test_row_click_keeps_the_highlight_visible_in_the_table_chart_and_map(self):
        profile = self.profile
        profile.rows = np.linspace(profile.rows[0], profile.rows[-1], 60)
        profile._set_heights(np.linspace(112., 122., 60))
        panel = profile.profile_tables
        panel.toggle.click()
        full, central = panel.tables
        self.dialog.body_scroll.ensureWidgetVisible(full)
        profile.select(0)
        target = full.model().index(45, 1)
        full.scrollTo(target, QAbstractItemView.PositionAtCenter)
        position = full.visualRect(target).center()
        scroll = full.verticalScrollBar().value()
        self.assertGreater(scroll, 0)
        self.basin.mouse_move(full.viewport(), position)
        self.basin.wait_for(self.hypso, lambda: profile._hover.index == 45)
        QTest.mouseClick(full.viewport(), Qt.LeftButton, pos=position)
        self.assertEqual(full.verticalScrollBar().value(), scroll)
        self.assertEqual(profile.selected, 45)
        self.assertEqual(full.model().highlighted, 45)
        self.assertEqual([full.model().index(45, col).data(Qt.TextAlignmentRole) for col in range(3)],
                         [int(Qt.AlignCenter)] * 3)
        canvas = self.basin.canvas
        view = (canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs())
        station, x, y = profile.rows[45]
        marker = self.basin.to_map.transform(QgsPointXY(x, y))
        self.assertLess(profile._marker.center().distance(marker), 1e-6)
        self.assertLess(profile._highlight.asGeometry().asPolyline()[-1].distance(marker), 1e-6)
        plot_point = profile.plot.xy(station, profile.heights[45]).toPoint()
        self.assertEqual(profile.plot.grab().toImage().pixelColor(plot_point).name(), '#ffa145')

        # The interpolated 85% endpoint uses the same fixed selection as a native station.
        profile.central_check.setChecked(True)
        panel.tabs.setCurrentWidget(central)
        endpoint = central.model().index(central.model().rowCount() - 1, 0)
        central.scrollTo(endpoint)
        QTest.mouseClick(central.viewport(), Qt.LeftButton, pos=central.visualRect(endpoint).center())
        chosen = .85 * profile.rows[-1, 0]
        self.assertAlmostEqual(profile._selected_sample(profile.rows[:, 0]), chosen)
        self.assertEqual(central.model().highlighted, endpoint.row())
        self.assertLess(profile._marker.center().distance(self.basin.to_map.transform(
            QgsPointXY(*profile._central_xy[-1]))), 1e-6)
        plot_point = profile.plot.xy(chosen, profile.central_values[-1]).toPoint()
        self.assertEqual(profile.plot.grab().toImage().pixelColor(plot_point).name(), '#ffa145')
        self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs()), view)

    def test_profile_viewer_button_matches_curve_across_widths_and_header_changes(self):
        profile, curve = self.profile, self.hypso
        button, reference = profile.view_3d_button, curve.view_3d_button
        self.assertIs(button.parentWidget(), profile.plot)
        self.assertEqual(button.text(), reference.text())
        self.assertEqual(button.styleSheet(), reference.styleSheet())
        self.assertFalse(button.autoDefault())
        self.assertIsNone(profile.closure_label)
        for width in (390, 770, 1260, 420):
            self.dialog.resize(width, 800)
            QTest.qWait(100)
            for central, slope in ((False, False), (True, False), (True, True), (False, True)):
                with self.subTest(width=width, central=central, slope=slope):
                    profile.central_check.setChecked(central)
                    profile.slope_check.setChecked(slope)
                    QApplication.processEvents()
                    self.assertTrue(button.isVisible())
                    self.assertEqual(button.size(), reference.size())
                    self.assertEqual(button.font().pixelSize(), reference.font().pixelSize())
                    self.assertFalse(button.geometry().intersects(profile.header.geometry()))
                    x0, x1, _, high = profile.limits
                    highest = profile.plot.xy(x1, high)
                    self.assertGreater(highest.y() - 6, button.geometry().bottom())
                    labels = profile.plot.vertical_tick_labels(
                        profile.plot.chart_rect(), profile.plot.vertical_ticks())
                    line_height = QFontMetrics(profile.plot._axis_font()).height()
                    for first, second in zip(labels, labels[1:]):
                        distance = profile.plot.xy(x0, first).y() - profile.plot.xy(x0, second).y()
                        self.assertGreaterEqual(distance, line_height)
                    for control in (profile.central_check, profile.slope_check, profile.summary):
                        self.assertTrue(control.isVisible())
                        self.assertTrue(profile.header.rect().contains(control.geometry()))
                    curve_box = curve_chart_rect(curve.canvas.plot_bounds(), compact=curve.canvas.compact,
                                                 data=curve.plot_data(), font_family=curve.canvas.font().family())
                    for action, box in ((button, profile.plot.chart_rect()), (reference, curve_box)):
                        self.assertEqual(action.x() + action.width(), math.floor(box.right()) - 3)
                        self.assertEqual(action.y(), math.ceil(box.top()) + 3)
                        self.assertLessEqual(action.y() + action.height(), box.bottom())

    def test_profile_altitude_axis_starts_at_outlet_and_keeps_native_samples(self):
        profile = self.profile
        plot = profile.plot
        profile.rows = np.linspace(profile.rows[0], profile.rows[-1], 3)
        profile._set_heights(np.array([620.89, 620.83, 930.]))
        self.dialog.body_scroll.ensureWidgetVisible(plot)
        QApplication.processEvents()
        self.assertIsNone(profile.closure_label)
        self.assertNotIn('Cota del cierre', profile.summary.toolTip())
        bounds = 620.89, 930.
        ticks = plot.vertical_ticks()
        self.assertEqual(profile.limits[2:], bounds)
        self.assertEqual((ticks[0], ticks[-1]), bounds)
        self.assertEqual(plot._vertical_label(620.89, False, bounds), '620,89')
        self.assertEqual(plot._vertical_label(620.9, False, (620.9, 930.)), '620,90')

        station = profile.rows[1, 0]
        self.assertEqual(plot.xy(station, 620.83).y(), plot.chart_rect().bottom())
        point = plot.xy(station, 620.83).toPoint()
        QTest.mouseClick(plot, Qt.LeftButton, pos=point)
        self.assertEqual(profile.selected, 1)
        self.assertEqual(plot.grab().toImage().pixelColor(point).name(), '#ffa145')
        self.assertIn('Altitud 620,83 m', profile.details(1))
        full = profile.profile_tables.tables[0].model()
        self.assertEqual(full.data(full.index(1, 1)), '620,83')
        _, rows, charts = profile._export_dataset()
        self.assertEqual(rows[1][1], 620.83)
        self.assertEqual(charts[0].y_range, bounds)
        profile.slope_check.setChecked(True)
        self.assertEqual(profile.limits[2:], (np.nanmin(profile.slopes), np.nanmax(profile.slopes)))

    def test_open_profile_3d_without_changing_qgis_view(self):
        canvas = self.basin.canvas
        canvas.setRotation(14)
        original = (canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs())
        self.dialog._refresh_flow_animation_button()
        self.assertTrue(self.profile.view_3d_button.isEnabled())
        self.profile.view_3d_button.click()
        viewer = self.dialog._morphology_dialog
        self.basin.wait_for(self.hypso, lambda: viewer.data is not None)
        self.assertEqual(viewer.mode.currentText(), PROFILE_MODE)
        self.assertEqual(viewer.view.currentData(), '3d')
        self.assertIsNone(viewer.link)
        self.assertFalse(viewer.interpretation.panel.isVisible())
        self.assertTrue(viewer.results_toggle.isVisible())
        for control in (viewer.status, viewer.qgis, viewer.interval, viewer.automatic,
                        viewer.threshold_filter, viewer.start_label, viewer.threshold, viewer.apply):
            self.assertFalse(control.isVisible(), control)
        self.assertAlmostEqual(viewer.pdf.geometry().center().y(),
                               viewer.view.geometry().center().y(), delta=2)
        full, central = viewer.course_profile.relief_routes()
        np.testing.assert_allclose(full, self.profile.rows[:, 1:])
        start, end = full
        np.testing.assert_allclose(central, [start + .1 * (end - start), start + .85 * (end - start)])
        self.profile.select(0, fraction=.5)
        np.testing.assert_allclose(viewer.course_profile.relief_point(), (start + end) / 2)
        self.assertFalse(viewer.map.grab().isNull())
        self.assertIsNotNone(viewer.map.mesh)
        viewer.mode.setCurrentText('Hipsometría')
        self.assertTrue(viewer.interpretation.panel.isVisible())
        self.assertTrue(viewer.relative.isVisible())
        self.assertFalse(viewer.threshold_filter.isVisible())
        self.assertFalse(viewer.qgis.isVisible())
        self.assertFalse(viewer.status.isVisible())
        self.dialog.morphology_button.click()
        self.assertTrue(viewer.threshold_filter.isVisible())
        self.assertTrue(viewer.qgis.isVisible())
        self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs()),
                         original)

    def test_select_profile_from_relief_in_2d_and_3d(self):
        profile = self.profile
        canvas = self.basin.canvas
        canvas.setRotation(14)
        original = (canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs())
        self.dialog._refresh_flow_animation_button()
        profile.view_3d_button.click()
        viewer = self.dialog._morphology_dialog
        self.basin.wait_for(self.hypso, lambda: viewer.data is not None)
        terrain = viewer.map
        terrain.plan_angle = 24.
        start, end = profile.relief_routes()[0]
        wanted = .65
        xy = start + wanted * (end - start)
        length = profile.rows[-1, 0]
        for mode in ('2d', '3d'):
            with self.subTest(mode=mode):
                profile.select(0)
                viewer.view.setCurrentIndex(viewer.view.findData(mode))
                QTest.qWait(80)
                self.assertFalse(terrain.grab().isNull())
                if mode == '3d':
                    point = terrain._profile_point(xy, require_visible=True)
                else:
                    scale, center = terrain.frame()
                    box = QRectF(terrain.rect())
                    point = terrain._plan_rotation(box).map(box.center() + QPointF(
                        scale * (xy[0] - center[0]), -scale * (xy[1] - center[1])))
                self.assertIsNotNone(point)
                point = point.toPoint()
                self.basin.mouse_move(terrain, point)
                self.basin.wait_for(self.hypso, lambda: profile._hover.index is not None)
                station = profile._selected_sample(profile.rows[:, 0])
                self.assertAlmostEqual(station / length, wanted, delta=.04)
                self.assertEqual(profile.selected, 0)
                self.assertEqual([table.model().highlighted for table in profile.profile_tables.tables], [1, 1])
                expected = self.basin.to_map.transform(QgsPointXY(*profile.relief_point()))
                self.assertLess(profile._marker.center().distance(expected), 1e-6)
                plot_point = profile.plot.xy(station, profile._selected_sample(profile.heights)).toPoint()
                self.assertEqual(profile.plot.grab().toImage().pixelColor(plot_point).name(), '#ffa145')

                QApplication.sendEvent(terrain, QEvent(QEvent.Leave))
                self.assertIsNone(profile._hover.index)
                np.testing.assert_array_equal(profile.relief_point(), start)
                QTest.mouseClick(terrain, Qt.LeftButton, pos=point)
                self.assertAlmostEqual(profile._selected_sample(profile.rows[:, 0]), station)
                self.assertIsNone(profile._hover.index)
                viewer.mode.setCurrentText('Hipsometría')
                self.assertAlmostEqual(profile._selected_sample(profile.rows[:, 0]), station)
                viewer.mode.setCurrentText(PROFILE_MODE)
        self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs()),
                         original)


class GroundProjectionTest(unittest.TestCase):
    def test_project_ground_is_the_inverse_of_3d_picking(self):
        heights = np.full((30, 30), 130., dtype=np.float32)
        pixels = np.full((30, 30, 4), 255, dtype=np.uint8)
        extent = (650000., 4600000., 650300., 4600300.)
        terrain = Terrain(extent, heights, pixels)
        for angle, tilt in ((-32, 40.5), (112, 78)):
            with self.subTest(angle=angle, tilt=tilt):
                mesh = Perspective(terrain, extent, angle, resolution=300, tilt=tilt)
                point = mesh.project_ground(650120., 4600120.)
                self.assertIsNotNone(point)
                np.testing.assert_allclose(mesh.locate(*point), (.4, .6), atol=.02)
                self.assertIsNone(mesh.project_ground(649500., 4600120.))

    def test_occluded_station_can_be_projected_for_a_profile_symbol(self):
        heights = np.full((60, 60), 100., dtype=np.float32)
        heights[42:49, :] = 200.
        pixels = np.full((60, 60, 4), 255, dtype=np.uint8)
        extent = (650000., 4600000., 650300., 4600300.)
        mesh = Perspective(Terrain(extent, heights, pixels), extent, 0, resolution=360, tilt=32)
        self.assertIsNone(mesh.project_ground(650150., 4600200.))
        projected = mesh.project_ground(650150., 4600200., require_visible=False)
        self.assertIsNotNone(projected)
        foreground = mesh.locate(*projected)
        self.assertIsNotNone(foreground)
        self.assertGreater(abs(foreground[1] - 1 / 3), .1)
