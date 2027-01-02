"""Verify compact raster controls and the chart's click and hover entry points."""
import math
import unittest

from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QToolButton, QWidget
from qgis.core import QgsApplication

from caumax_consulta.course_terrain_widget import CourseTerrainWidget
from caumax_consulta.terrain_raster_panel import TerrainRasterPanel


class TerrainRasterControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.panel = TerrainRasterPanel(interactive=True)
        self.widget = self.panel.distribution_widget
        self.addCleanup(self.panel.close)
        self.addCleanup(self.panel.dispose)
        self.panel.setEnabled(True)
        self.panel.show()

    def show_distribution(self):
        self.widget.set_distribution(
            'Pendiente D8', '%', ((0., 10., None, .2, 60.), (10., 20., None, .1, 40.)),
            interval=10., raster_key='slope')
        self.panel._distribution_area.show()
        self.widget.show()

    def test_action_controls_fit_and_read_left_to_right(self):
        panel, widget = self.panel, self.widget
        self.assertTrue(panel.slope_units.isVisible())
        self.assertFalse(panel.export_button.isEnabled())
        self.assertEqual(panel.export_button.text(), 'Exportar ráster')
        self.assertLess(widget.amplitude_spin.width(), 100)
        self.show_distribution()

        self.assertIs(widget.amplitude_label.buddy(), widget.amplitude_spin)
        controls = (panel.slope_units, widget.amplitude_label, widget.amplitude_spin, widget.automatic_check,
                    panel.transparency_slider, panel.export_button)
        for width in (320, 380, 420, 690):
            with self.subTest(width=width):
                panel.resize(width, 560)
                self.app.processEvents()
                rectangles = [control.rect().translated(control.mapTo(panel._row, QPoint()))
                              for control in controls]
                self.assertTrue(all(panel._row.rect().contains(rect) for rect in rectangles))
                for left, right in zip(rectangles, rectangles[1:]):
                    if left.bottom() >= right.top():
                        self.assertLess(left.right(), right.left())
                        self.assertLessEqual(abs(left.center().y() - right.center().y()), 2)
                    else:
                        self.assertGreater(right.top(), left.bottom())
                if width >= 420:
                    centers = [rect.center().y() for rect in rectangles]
                    self.assertLessEqual(max(centers) - min(centers), 2)

        panel.resize(380, 560)
        widget.set_distribution('Dirección flujo D8', '', ((1., 1., 'Este', .3, 100.),), categorical=True)
        self.app.processEvents()
        self.assertFalse(widget.amplitude_controls.isVisible())
        self.assertLessEqual(abs(panel.export_button.geometry().center().y()
                                 - panel.transparency_slider.geometry().center().y()), 2)
        self.show_distribution()
        self.app.processEvents()
        self.assertTrue(widget.amplitude_controls.isVisible())
        self.assertTrue(panel._row.rect().contains(panel.export_button.geometry()))

    def test_viewer_uses_profile_button_geometry_and_compact_table_control(self):
        self.show_distribution()
        widget = self.widget
        profile_parent = QWidget()
        self.addCleanup(profile_parent.close)
        profile = CourseTerrainWidget(profile_parent, free_basin=True)
        button = self.panel.view_3d_button
        self.assertIs(button.parentWidget(), widget.plot)
        self.assertIs(button, widget.view_3d_button)
        self.assertEqual(button.text(), profile.view_3d_button.text())

        for width in (380, 470, 680, 1090):
            with self.subTest(width=width):
                self.panel.resize(width, 560)
                self.app.processEvents()
                profile.plot.resize(widget.plot.width(), profile.plot.height())
                profile.plot.compact = widget.plot.width() < 500
                profile.plot.place_viewer_button()
                self.assertEqual(button.size(), profile.view_3d_button.size())
                self.assertEqual(button.font().pixelSize(), profile.view_3d_button.font().pixelSize())
                self.assertEqual(button.styleSheet(), profile.view_3d_button.styleSheet())
                chart = widget.plot.chart_rect()
                self.assertEqual(button.x() + button.width(), math.floor(chart.right() - 3))
                self.assertEqual(button.y(), math.ceil(chart.top()) + 3)

        table_button = widget.table_button
        self.assertEqual(table_button.text(), 'Tabla de resultados')
        previous_height = round(.9 * QToolButton.sizeHint(table_button).height())
        self.assertEqual(table_button.height(), round(.9 * previous_height))
        table_button.click()
        self.assertTrue(widget.table.isVisible())

    def test_graph_and_table_clicks_emit_pins_separately_from_previews(self):
        panel, widget = self.panel, self.widget
        panel.resize(420, 560)
        self.show_distribution()
        self.app.processEvents()
        clicked, hovered = [], []
        widget.interval_clicked.connect(clicked.append)
        widget.interval_hovered.connect(hovered.append)

        chart = widget.plot.chart_rect()
        point = chart.center().toPoint()
        point.setX(round(chart.left() + .75 * chart.width()))
        QTest.mouseClick(widget.plot, Qt.LeftButton, pos=point)
        self.assertEqual(clicked, [1])
        self.assertEqual(hovered, [])

        widget.table_button.click()
        item = widget.table.item(0, 0)
        point = widget.table.visualItemRect(item).center()
        QTest.mouseClick(widget.table.viewport(), Qt.LeftButton, pos=point)
        self.assertEqual(clicked, [1, 0])
        self.assertEqual(hovered, [])
