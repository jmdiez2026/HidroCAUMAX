"""Verify raster axis ticks, geometry and interval picking in real Qt charts."""
import unittest

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QPointF, Qt
from qgis.PyQt.QtGui import QColor, QFontMetrics, QImage, QPainter

from caumax_consulta.basin_distribution_widget import BasinDistributionWidget
from caumax_consulta.terrain_distribution_widget import TerrainDistributionWidget


def _rows(edges, percentages):
    return tuple((low, high, str(index), percent / 100, percent)
                 for index, (low, high, percent) in enumerate(zip(edges, edges[1:], percentages)))


class RasterDistributionAxisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.widget = BasinDistributionWidget(chart_title='Distribución', axis_label='Pendiente', unit='%')
        self.addCleanup(self.widget.deleteLater)
        self.widget.raster_key = 'slope'
        self.plot = self.widget.plot
        self.plot.resize(520, 230)

    def test_strong_tail_can_focus_complete_bins_and_reveal_any_interval_on_linear_axes(self):
        edges = [.125 + i * 10.5 for i in range(75)]
        percentages = [42., 30., 18., 8., 1.98] + [0.] * 68 + [.02]
        rows = _rows(edges, percentages)
        self.widget._replace_distribution(rows)
        chart = self.plot.chart_rect()
        positions = self.plot._positions(chart)
        axis = self.widget._raster_axis
        self.assertEqual(axis.softness, 0.)
        self.assertTrue(self.widget.has_focused_range)
        self.assertFalse(self.widget.full_range)
        self.assertEqual((axis.minimum, axis.maximum), (edges[0], edges[5]))
        self.assertEqual(self.widget.range_note(), 'Hasta 52,625 % · 99,98 % del área')
        self.assertAlmostEqual(positions[3] - chart.left(), .6 * chart.width())
        self.assertIsNone(self.plot._index_at(QPointF(chart.right(), chart.center().y())))
        self.assertEqual(self.widget.rows, rows)
        self.assertEqual(self.widget.export_dataset()[1], tuple(row[2:] for row in rows))

        last_index = len(rows) - 1
        self.widget.set_active_index(last_index)
        self.assertFalse(self.widget.full_range)
        self.assertIn('fuera del gráfico', self.widget.range_note())
        self.assertFalse(self.plot.bar_contains(last_index, chart.center()))
        self.widget.reveal_index(last_index)
        self.assertTrue(self.widget.full_range)
        self.assertEqual(self.widget.range_note(), '')
        self.assertEqual(self.widget.active_index, last_index)
        chart = self.plot.chart_rect()
        positions = self.plot._positions(chart)
        axis = self.widget._raster_axis
        self.assertEqual(axis.softness, 0.)
        self.assertEqual((axis.minimum, axis.maximum), (edges[0], edges[-1]))
        self.assertAlmostEqual(positions[3] - chart.left(), 3 / len(rows) * chart.width())
        self.assertAlmostEqual(positions[-1], chart.right())

        for index, (left, right) in enumerate(zip(positions, positions[1:])):
            self.assertLess(left, right)
            point = QPointF((left + right) / 2, chart.center().y())
            self.assertEqual(self.plot._index_at(point), index)
            self.assertEqual(self.plot._index_at(QPointF(left, point.y())), index)
        last = self.plot._bar_rect(chart, last_index, 50., positions)
        self.assertEqual(last.height(), 1.)
        self.assertTrue(self.plot.bar_contains(last_index, last.center()))
        self.assertEqual(self.plot._index_at(last.center()), last_index)

        for tick in axis.ticks(10):
            self.assertIsInstance(tick, int)
            self.assertLessEqual(edges[0], tick)
            self.assertLessEqual(tick, edges[-1])

        self.widget.set_full_range(False)
        self.widget.set_active_index(None)
        self.assertFalse(self.widget.full_range)
        self.assertEqual(self.widget._raster_axis.maximum, edges[5])
        self.assertEqual(self.widget.range_note(), 'Hasta 52,625 % · 99,98 % del área')

    def test_slope_preserves_a_wide_range_with_significant_area_in_steep_bins(self):
        rows = _rows([0., 25., 50., 500., 780.], [50., 45., 2., 3.])
        self.widget._replace_distribution(rows)
        self.assertFalse(self.widget.has_focused_range)
        self.assertEqual(self.widget._raster_axis.maximum, 780.)
        self.assertEqual(self.widget._raster_axis.softness, 0.)
        self.assertEqual(self.widget.range_note(), '')

    def test_graph_image_marks_a_partial_slope_range(self):
        self.widget._replace_distribution(_rows([0., 50., 150., 780.], [50., 49.52, .48]))
        labels = []

        class CapturePainter(QPainter):
            def drawText(self, rect, flags, text):
                labels.append(text)
                return super().drawText(rect, flags, text)

        for full, title in ((False, 'Pendiente (%) · rango parcial'), (True, 'Pendiente (%)')):
            self.widget.set_full_range(full)
            labels.clear()
            image = QImage(self.plot.size(), QImage.Format_ARGB32)
            with CapturePainter(image) as painter:
                painter.setFont(self.plot._chart_font())
                self.plot._paint_distribution(painter)
            self.assertIn(title, labels)

    def test_balanced_degrees_keep_linear_positions_and_whole_number_ticks(self):
        self.widget.unit = '°'
        edges = [.25, 4.75, 9.25, 13.75, 18.25]
        self.widget._replace_distribution(_rows(edges, [15., 30., 40., 15.]))
        chart = self.plot.chart_rect()
        axis = self.widget._raster_axis
        self.assertEqual(axis.softness, 0)
        self.assertEqual(axis.ticks(7), (1, 5, 10, 15, 18))
        for index, position in enumerate(self.plot._positions(chart)):
            self.assertAlmostEqual(position, chart.left() + index * chart.width() / 4)

        self.widget.raster_key = None
        self.widget._replace_distribution(self.widget.rows)
        self.assertIsNone(self.widget._raster_axis)
        self.assertEqual(self.widget.axis_tick(edges[0], extreme=True), '0,25')

    def test_subunit_slope_range_uses_enclosing_ticks_without_picking_outside_classes(self):
        self.widget._replace_distribution(_rows([.35, .50, .65], [50., 50.]))
        chart = self.plot.chart_rect()
        positions = self.plot._positions(chart)
        self.assertEqual(self.widget._raster_axis.ticks(9), (0, 1))
        self.assertGreater(positions[0], chart.left())
        self.assertLess(positions[-1], chart.right())
        self.assertIsNone(self.plot._index_at(QPointF(chart.left(), chart.center().y())))
        self.assertEqual(self.plot._index_at(QPointF(positions[1], chart.center().y())), 1)
        self.assertIsNone(self.plot._index_at(QPointF(chart.right(), chart.center().y())))

    def test_supplied_colors_and_viewer_clearance_apply_to_the_rendered_bars(self):
        colors = (QColor('#eeee12'), '#ae4921')
        self.widget._replace_distribution(_rows([0., 10., 20.], [50., 50.]), colors=colors)
        self.widget.viewer_clearance = 20.
        chart = self.plot.chart_rect()
        positions = self.plot._positions(chart)
        bar = self.plot._bar_rect(chart, 0, 50., positions)
        self.assertEqual(bar.top(), chart.top() + 20.)
        self.assertEqual(bar.bottom(), chart.bottom())
        self.assertTrue(self.plot.bar_contains(0, bar.center()))
        self.assertFalse(self.plot.bar_contains(0, bar.topLeft() - QPointF(0., 1.)))
        self.assertEqual(tuple(self.widget.color_for_index(i) for i in range(2)), ('#eeee12', '#ae4921'))
        self.widget.set_active_index(1)
        tint = self.widget.table.item(1, 0).data(Qt.BackgroundRole).color()
        self.assertEqual(tint, self.widget._row_highlight(1))
        self.assertEqual(tint.name(), '#ae4921')
        self.assertLess(tint.alpha(), 100)
        self.widget._replace_distribution(self.widget.rows)
        self.widget.set_active_index(1)
        self.assertEqual(self.widget.table.item(1, 0).data(Qt.BackgroundRole).color().name(), '#deeff9')

    def test_raster_area_ticks_use_whole_percentages_and_share_the_bar_hit_scale(self):
        rows = _rows(range(9), [13.] * 7 + [9.])
        widget = TerrainDistributionWidget()
        self.addCleanup(widget.deleteLater)
        widget.set_distribution('Pendiente', '%', rows, raster_key='slope')
        plot = widget.plot
        plot.resize(520, 360)
        chart = plot.chart_rect()
        ticks = plot._value_ticks(chart, len(rows))
        self.assertEqual(ticks, list(range(14)))
        left, right = plot._positions(chart)[:2]
        self.assertTrue(plot.bar_contains(0, QPointF((left + right) / 2, chart.top() + 1)))

        plot.resize(520, 178)
        chart = plot.chart_rect()
        ticks = plot._value_ticks(chart, len(rows))
        self.assertEqual((ticks[0], ticks[-1]), (0, 13))
        self.assertGreater(len(ticks), 4)
        self.assertLess(len(ticks), 14)
        self.assertTrue(all(isinstance(value, int) for value in ticks))
        spacing = QFontMetrics(plot._chart_font()).height()
        for lower, upper in zip(ticks, ticks[1:]):
            self.assertGreaterEqual(plot._value_height(chart)*(upper-lower)/ticks[-1], spacing)

        self.widget._replace_distribution(rows)
        native_chart = self.plot.chart_rect()
        self.assertEqual(self.plot._value_ticks(native_chart, len(rows)), [0., 5., 10., 15.])

    def test_subunit_tri_labels_keep_precision_even_with_an_extreme_tail(self):
        self.widget.raster_key = 'tri'
        rows = _rows([.01, .10, .20, 25.], [50., 45., 5.])
        self.widget._replace_distribution(rows)
        axis = self.widget._raster_axis
        chart = self.plot.chart_rect()
        ticks = axis.ticks(9)
        self.assertGreater(axis.softness, 0.)
        self.assertEqual((ticks[0], ticks[-1]), (.01, 25.))
        self.assertTrue(any(0 < float(axis.label(value).replace(',', '.')) < 1 for value in ticks[1:-1]))
        positions = self.plot._positions(chart)
        self.assertEqual(positions[0], chart.left())
        self.assertEqual(positions[-1], chart.right())
        self.assertEqual(self.widget.rows, rows)

    def test_signed_tpi_keeps_both_tails_with_a_labeled_zeropoint(self):
        self.widget.raster_key = 'tpi'
        rows = _rows([-50., -1., -.5, 0., .5, 1., 16.], [.01, 10., 39.99, 48., 1.99, .01])
        self.widget._replace_distribution(rows)
        axis = self.widget._raster_axis
        chart = self.plot.chart_rect()
        self.assertTrue(axis.centered)
        self.assertIn('centro 0', axis.note)
        self.assertEqual((axis.minimum, axis.maximum), (-50., 50.))
        self.assertEqual(axis.position(0, chart), chart.center().x())
        self.assertIn(0, axis.ticks(8))
        positions = self.plot._positions(chart)
        self.assertLess(positions[-1], chart.right())
        self.assertEqual(self.plot._index_at(QPointF(chart.center())), 3)
        self.assertIsNone(self.plot._index_at(QPointF(chart.right(), chart.center().y())))
        self.assertEqual(self.widget.rows, rows)

        self.widget._replace_distribution(_rows([.2, 1.8, 3.4], [50., 50.]))
        axis = self.widget._raster_axis
        self.assertFalse(axis.centered)
        self.assertEqual((axis.minimum, axis.maximum), (.2, 3.4))

    def test_integral_rasters_have_integer_ticks_and_keep_a_single_value_final_bin(self):
        self.widget.raster_key = 'accumulation'
        rows = _rows([1., 2., 3., 4., 4.], [50., 25., 15., 10.])
        self.widget._replace_distribution(rows)
        axis = self.widget._raster_axis
        chart = self.plot.chart_rect()
        self.assertEqual(axis.ticks(10), (1, 2, 3, 4))
        self.assertEqual(self.plot._index_at(QPointF(axis.position(4, chart), chart.center().y())), 3)
        self.assertGreater(self.plot._bar_rect(chart, 3, 50., self.plot._positions(chart)).width(), 0.)
        self.assertEqual(self.widget.rows, rows)

        self.widget.raster_key = 'hillshade'
        self.widget._replace_distribution(_rows([0., 200., 220., 240., 255.], [.01, .01, 8., 91.98]))
        axis = self.widget._raster_axis
        chart = self.plot.chart_rect()
        self.assertGreater(axis.softness, 0.)
        self.assertEqual(axis.ticks(10)[-1], 255)
        self.assertGreater(chart.right() - axis.position(240., chart), chart.width() * .4)

    def test_categorical_short_labels_keep_real_codes_and_full_names(self):
        widget = TerrainDistributionWidget()
        self.addCleanup(widget.deleteLater)
        plot = widget.plot
        names = {1: 'Este', 2: 'Sureste', 4: 'Sur', 8: 'Suroeste', 16: 'Oeste',
                 32: 'Noroeste', 64: 'Norte', 128: 'Noreste'}
        rows = tuple((code, code, f'{code} · {name}', 1., 12.5) for code, name in names.items())
        widget.set_distribution('Dirección de flujo D8', '', rows, categorical=True, raster_key='direction')
        self.assertEqual(widget.chart_title, 'Distribución · Dirección de flujo (D8)')
        self.assertEqual(widget.axis_title, 'Dirección de flujo')
        plot.resize(265, 230)
        chart = plot.chart_rect()
        labels = []

        class CapturePainter(QPainter):
            def drawText(self, rect, flags, text):
                labels.append(text)
                return super().drawText(rect, flags, text)

        image = QImage(plot.size(), QImage.Format_ARGB32)
        with CapturePainter(image) as painter:
            painter.setFont(plot._chart_font())
            plot._paint_labels(painter, chart, plot._positions(chart))
        self.assertEqual(labels, list(map(str, names)))
        self.assertEqual(widget.table.item(7, 0).text(), '128 · Noreste')
        self.assertIsNone(widget._raster_axis)
