"""Verify slope axis ticks, geometry and interval picking in a real Qt chart."""
import unittest

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QPointF, Qt
from qgis.PyQt.QtGui import QColor

from caumax_consulta.basin_distribution_widget import BasinDistributionWidget


def _rows(edges, percentages):
    return tuple((low, high, str(index), percent / 100, percent)
                 for index, (low, high, percent) in enumerate(zip(edges, edges[1:], percentages)))


class SlopeDistributionAxisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.widget = BasinDistributionWidget(chart_title='Distribución', axis_label='Pendiente', unit='%')
        self.addCleanup(self.widget.deleteLater)
        self.widget.adaptive_integer_axis = True
        self.plot = self.widget.plot
        self.plot.resize(520, 230)

    def test_strong_tail_preserves_the_full_range_and_the_selected_interval(self):
        edges = [.125 + i * 10.5 for i in range(75)]
        percentages = [42., 30., 18., 8., 1.98] + [0.] * 68 + [.02]
        rows = _rows(edges, percentages)
        self.widget._replace_distribution(rows)
        chart = self.plot.chart_rect()
        positions = self.plot._positions(chart)
        axis = self.widget._slope_axis
        self.assertGreater(axis.softness, 0)
        self.assertEqual((axis.minimum, axis.maximum), (edges[0], edges[-1]))
        self.assertGreater(positions[3] - chart.left(), .4 * chart.width())
        self.assertAlmostEqual(positions[-1], chart.right())
        self.assertEqual(self.widget.rows, rows)

        for index, (left, right) in enumerate(zip(positions, positions[1:])):
            self.assertLess(left, right)
            point = QPointF((left + right) / 2, chart.center().y())
            self.assertEqual(self.plot._index_at(point), index)
            self.assertEqual(self.plot._index_at(QPointF(left, point.y())), index)
        last = self.plot._bar_rect(chart, len(rows) - 1, 50., positions)
        self.assertEqual(last.height(), 1.)
        self.assertTrue(self.plot.bar_contains(len(rows) - 1, last.center()))
        self.assertEqual(self.plot._index_at(last.center()), len(rows) - 1)

        for tick in axis.ticks(10):
            self.assertIsInstance(tick, int)
            self.assertLessEqual(edges[0], tick)
            self.assertLessEqual(tick, edges[-1])

    def test_balanced_degrees_keep_linear_positions_and_whole_number_ticks(self):
        self.widget.unit = '°'
        edges = [.25, 4.75, 9.25, 13.75, 18.25]
        self.widget._replace_distribution(_rows(edges, [15., 30., 40., 15.]))
        chart = self.plot.chart_rect()
        axis = self.widget._slope_axis
        self.assertEqual(axis.softness, 0)
        self.assertEqual(axis.ticks(7), (1, 5, 10, 15, 18))
        for index, position in enumerate(self.plot._positions(chart)):
            self.assertAlmostEqual(position, chart.left() + index * chart.width() / 4)

        self.widget.adaptive_integer_axis = False
        self.widget._replace_distribution(self.widget.rows)
        self.assertIsNone(self.widget._slope_axis)
        self.assertEqual(self.widget.axis_tick(edges[0], extreme=True), '0,25')

    def test_subunit_slope_range_uses_enclosing_ticks_without_picking_outside_classes(self):
        self.widget._replace_distribution(_rows([.35, .50, .65], [50., 50.]))
        chart = self.plot.chart_rect()
        positions = self.plot._positions(chart)
        self.assertEqual(self.widget._slope_axis.ticks(9), (0, 1))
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
