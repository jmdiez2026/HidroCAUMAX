"""Verify that the Qp comparison remains independent of the effective curve."""
import unittest

from qgis.PyQt.QtCore import QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsApplication

from caumax_consulta.rational_frequency import ORDINARY_FLOOD, PERIODS, FrequencyPoint, RationalFrequency
from caumax_consulta.rational_frequency_dialog import FrequencyPlot


class PeakFlowComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.cedex = tuple(FrequencyPoint(t, q, 'Método racional')
                           for t, q in zip(PERIODS, (6.04, 9.31, 11.86, 14.81, 19.55, 25.02)))
        self.cedex += (FrequencyPoint(3.5, 8.18, ORDINARY_FLOOD),)
        self.external = (FrequencyPoint(25., 21.3, 'Externa'), FrequencyPoint(100., 47.8, 'Externa'))
        effective = self.cedex[:3] + self.external + self.cedex[5:6]
        self.model = RationalFrequency(effective, 100., 47.8, self.cedex[-1])
        self.plot = FrequencyPlot(self.model, visual_scale=.95)
        self.addCleanup(self.plot.deleteLater)
        self.addCleanup(self.plot.close)
        self.plot.setAttribute(Qt.WA_DontShowOnScreen)
        self.plot.setMinimumSize(110, 203)
        self.plot.resize(355, 203)
        self.plot.show()
        self.app.processEvents()

    def toggle(self, key):
        box = next(rect for rect, k in self.plot.legend_items() if k == key)
        QTest.mouseClick(self.plot, Qt.LeftButton, pos=box.center().toPoint())
        self.app.processEvents()

    def test_two_series_same_period_and_ordinary_communicate_the_right_selection(self):
        original = self.plot.points
        self.plot.set_comparison(self.cedex, self.external)
        self.assertIs(self.plot.points, original)
        self.assertEqual(self.plot.selected_source, 'external')
        image = self.plot.grab().toImage()
        self.assertEqual(image.pixelColor(self.plot.coordinate(3., 40.).toPoint()).name(), '#ffffff')
        self.assertEqual(image.pixelColor(self.plot.coordinate(25., 21.3).toPoint()).name(), '#b22263')
        self.assertEqual(image.pixelColor(self.plot.coordinate(100., 19.55).toPoint()).name(), '#ffffff')
        self.assertEqual(image.pixelColor(self.plot.coordinate(100., 47.8).toPoint()).name(), '#ffdb4d')
        events = []
        self.plot.selected.connect(lambda t, ordinary: events.append((t, ordinary, self.plot.selected_source)))
        for pair in ((100., 19.55), (100., 47.8), (3.5, 8.18), (25., 21.3)):
            QTest.mouseClick(self.plot, Qt.LeftButton, pos=self.plot.coordinate(*pair).toPoint())
        self.assertEqual(events, [(100., False, 'cedex'), (100., False, 'external'),
                                  (3.5, True, 'cedex'), (25., False, 'external')])
        self.assertEqual(self.model.flow_at(100.), 47.8)
        self.assertIs(self.plot.points, original)

    def test_toggling_rescales_both_axes_and_hides_points_from_hit_testing(self):
        self.plot.set_comparison(self.cedex, self.external)
        initial = list(self.plot.view)
        self.toggle('external')
        self.assertLess(self.plot.view[3], initial[3])
        self.assertIsNone(self.plot.nearest(self.plot.coordinate(25., 21.3)))
        self.toggle('cedex')
        self.assertEqual(self.plot.hidden_series, {'cedex', 'external'})
        self.assertIsNone(self.plot.nearest(self.plot.plot_rect().center()))
        self.assertEqual(len(self.plot.legend_items()), 2)
        self.plot.set_comparison(self.cedex, (FrequencyPoint(25., 11.6, 'Externa'),))
        self.assertEqual(self.plot.hidden_series, {'cedex', 'external'})
        self.toggle('external')
        self.assertGreater(self.plot.view[0], initial[0])
        self.assertLess(self.plot.view[1], initial[1])
        self.assertEqual(self.plot.nearest(self.plot.coordinate(25., 11.6)).flow, 11.6)
        self.toggle('cedex')
        self.plot.set_comparison(self.cedex, self.external)
        self.assertEqual(self.plot.view, initial)

    def test_compact_legend_zoom_labels_missing_and_zero_quantiles(self):
        self.assertEqual(self.plot.legend_items(), ())
        empty = tuple(FrequencyPoint(t, None, 'Sin datos') for t in PERIODS)
        self.plot.set_comparison(empty, (FrequencyPoint(100., 0., 'Externa'),))
        self.assertEqual([key for _, key in self.plot.legend_items()], ['external'])
        self.assertEqual(self.plot.nearest(self.plot.coordinate(100., 0.)).flow, 0.)
        self.plot.set_comparison(self.cedex, self.external)
        self.plot.labels = True
        for width in (110, 180, 395):
            self.plot.resize(width, 203)
            boxes = [box for box, _ in self.plot.legend_items()]
            self.assertFalse(boxes[0].intersects(boxes[1]))
            for box in boxes:
                self.assertGreaterEqual(box.left(), 0.)
                self.assertLessEqual(box.right(), width)
                self.assertLess(box.bottom(), self.plot.plot_rect().top())
            self.assertFalse(self.plot.grab().isNull())
        old = list(self.plot.view)
        pos = self.plot.plot_rect().center()
        wheel = QWheelEvent(pos, QPointF(self.plot.mapToGlobal(pos.toPoint())), QPoint(),
                            QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        self.app.sendEvent(self.plot, wheel)
        self.assertLess(self.plot.view[1] - self.plot.view[0], old[1] - old[0])
        zoomed = list(self.plot.view)
        self.plot.set_comparison(self.cedex, self.external)
        self.assertEqual(self.plot.view, zoomed)
        self.plot.reset_view()
        self.assertEqual(self.plot.view, old)
        self.plot.set_comparison(self.cedex, ())
        self.assertEqual(self.plot.legend_items(), ())
