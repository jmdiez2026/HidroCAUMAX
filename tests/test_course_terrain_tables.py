"""Verify linked profile data and the shared 3D view in QGIS."""
import unittest

import numpy as np
from qgis.PyQt.QtCore import QEvent, QItemSelectionModel, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication

import test_hypsometry_map_link as fixture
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
        central.clicked.emit(first)
        self.assertEqual(self.profile.selected, 0)
        self.assertAlmostEqual(self.profile._selected_fraction, .1)
        central.entered.emit(central.model().index(1, 0))
        self.basin.wait_for(self.hypso, lambda: self.profile._hover.index == 0)
        self.assertAlmostEqual(self.profile._display_selection()[1], .85)
        QApplication.sendEvent(central.viewport(), QEvent(QEvent.Leave))
        self.assertAlmostEqual(self.profile._display_selection()[1], .1)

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
