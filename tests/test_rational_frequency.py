"""Real Qt interactions and native CAUMAX formula equivalence for T/Q curves."""
import ast
from dataclasses import replace
import math
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock

from qgis.PyQt.QtCore import QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QFont, QPalette, QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QCheckBox, QDialog, QLabel, QLineEdit, QMainWindow, QPushButton
from qgis.core import QgsApplication

from caumax_consulta.rational_frequency import (
    ORDINARY_FLOOD, PERIODS, FrequencyPoint, RationalFrequency, capture_frequency,
    interpolated_return_period_factor, estimated_runoff_coefficient,
)
from caumax_consulta.rational_frequency_dialog import (
    BasinRationalFrequencyWidget, RationalFrequencyBridge, RationalFrequencyDialog, RationalFrequencyWidget,
    integer_ticks, period_flow_label,
)
from caumax_consulta.rational_inputs import RationalInputsBridge

NATIVE_SOURCE = Path(os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE',
    str(Path(__file__).resolve().parents[2] / 'inputs/caumax/caumax')))


def model(flows=(1.5, 3.1, 4.7, 7.2, 12.5, 20.4), custom=None):
    points = [FrequencyPoint(float(p), q, 'Método racional') for p, q in zip(PERIODS, flows)]
    if custom:
        points.append(FrequencyPoint(*custom, 'Cálculo CAUMAX'))
    points.sort(key=lambda p: p.period)
    return RationalFrequency(tuple(points), *(custom or (100., 12.5)))


def model_with_ordinary(*, active=False, period=3.5, flow=11.85, accepted=(35., 21.23)):
    base = model((9.22, 13.22, 16.28, 20.25, 25.44, 32.2),
                 custom=None if active else accepted)
    return replace(base, accepted_period=period if active else accepted[0],
                   accepted_flow=flow if active else accepted[1],
                   ordinary_flood=FrequencyPoint(period, flow, ORDINARY_FLOOD),
                   accepted_ordinary=active)


class ModelTests(unittest.TestCase):
    def test_chart_labels_prepend_T_and_keep_two_flow_decimals(self):
        self.assertEqual(period_flow_label(2, 2.84), 'T2; 2,84')
        self.assertEqual(period_flow_label(100, 9.63), 'T100; 9,63')
        self.assertEqual(period_flow_label(12.5, 2.84), 'T12,5; 2,84')

    def test_intermediate_ft_uses_the_two_native_regional_fields_only(self):
        corrections = {2: .72, 5: .90, 10: 1., 25: 1.17, 100: 1.44, 500: 1.75}
        zone = [21]
        samples = []
        def sample(layer, point, field):
            self.assertEqual((layer, point), ('zones', (1., 2.)))
            samples.append(field)
            return zone[0] if field == 'zone' else corrections.get(field)
        namespace = dict(getValueAtPoint=sample, ZONES='zones', ZONE_NAME_FIELD='zone')
        exec('def factorsFromRainfall(self, *args): pass', namespace)
        dialog = types.SimpleNamespace(outletPoint=lambda: (1., 2.),
                                       p0CorrectorsReturnPeriod=list(PERIODS))
        dialog.factorsFromRainfall = types.MethodType(namespace['factorsFromRainfall'], dialog)
        self.assertAlmostEqual(interpolated_return_period_factor(dialog, 30),
                               1.17 + .27 * math.log(30/25) / math.log(100/25))
        self.assertEqual(samples, ['zone', 25, 100])
        self.assertEqual(interpolated_return_period_factor(dialog, 100), 1.44)
        self.assertAlmostEqual(interpolated_return_period_factor(dialog, 50), (1.17 + 1.44)/2)
        for period in (None, 1, 501, float('nan')):
            self.assertIsNone(interpolated_return_period_factor(dialog, period))
        zone[0] = 72
        self.assertIsNone(interpolated_return_period_factor(dialog, 30))
        self.assertEqual(interpolated_return_period_factor(dialog, 25), 1.17)
        zone[0] = 21
        corrections[100] = None
        self.assertIsNone(interpolated_return_period_factor(dialog, 30))
        corrections[100] = 0
        self.assertIsNone(interpolated_return_period_factor(dialog, 30))
        self.assertIsNone(interpolated_return_period_factor(object(), 30))

    def test_estimated_runoff_coefficient_uses_corrected_inputs_and_valid_zero(self):
        p0, rainfall = 18.22 * .70 * 1.205, 58.86 * .89
        ratio = rainfall/p0
        self.assertAlmostEqual(estimated_runoff_coefficient(rainfall, p0),
                               (ratio - 1) * (ratio + 23) / (ratio + 11)**2)
        for rain, threshold, expected in ((10., 20., 0.), (20., 20., 0.),
                                           (0., 0., 0.), (20., 0., 1.)):
            self.assertEqual(estimated_runoff_coefficient(rain, threshold), expected)
        for rain, threshold in ((None, 2), (-1, 2), (1, -2), (float('nan'), 2)):
            self.assertIsNone(estimated_runoff_coefficient(rain, threshold))

    def test_exact_anchors_and_log_interpolation_round_trip(self):
        curve = model(custom=(60., 10.25))
        for p, q in curve.known:
            self.assertEqual(curve.flow_at(p), q)
        self.assertAlmostEqual(curve.flow_at(math.sqrt(10 * 25)), (4.7 + 7.2) / 2)
        for period in (2, 5, 8.35, 10, 25, 37.1, 60, 72.34, 100, 375, 500):
            solutions, intervals = curve.periods_at(curve.flow_at(period))
            self.assertEqual(intervals, ())
            self.assertEqual(len(solutions), 1)
            self.assertAlmostEqual(solutions[0], period)

    def test_invalid_or_outside_values_are_not_extrapolated(self):
        curve = model()
        for period in (1, 501, float('nan'), float('inf')):
            with self.assertRaises(ValueError): curve.flow_at(period)
        for flow in (-1, .5, 21, float('nan')):
            with self.assertRaises(ValueError): curve.periods_at(flow)

    def test_flat_and_non_monotonic_curves_return_all_solutions(self):
        curve = model((1., 3., 3., 3., 5., 2.))
        points, intervals = curve.periods_at(3.)
        self.assertEqual(intervals, ((5., 25.),))
        self.assertEqual(len(points), 1)
        self.assertGreater(points[0], 100)
        points, intervals = curve.periods_at(2.5)
        self.assertEqual(len(points), 2)
        self.assertFalse(intervals)

    def test_extrapolation_requires_opt_in_and_keeps_original_anchors(self):
        curve = model()
        original = curve.points
        expected = 20.4 + (20.4 - 12.5) * math.log(1000 / 500) / math.log(500 / 100)
        self.assertAlmostEqual(curve.flow_at(1000, allow_extrapolation=True), expected)
        with self.assertRaises(ValueError): curve.flow_at(1000)
        with self.assertRaises(ValueError): curve.periods_at(expected)
        self.assertEqual(curve.points, original)
        for period, flow in curve.known:
            self.assertEqual(curve.flow_at(period, allow_extrapolation=True), flow)

    def test_extrapolation_rejects_single_anchor_negative_and_nonfinite_results(self):
        single = RationalFrequency((FrequencyPoint(100., 2., 'Cálculo CAUMAX'),), 100., 2.)
        with self.assertRaisesRegex(ValueError, 'dos caudales'): single.flow_at(1000, True)
        descending = model((1., 2., 3., 4., 100., 1.))
        with self.assertRaisesRegex(ValueError, 'negativo'): descending.flow_at(1000, True)
        for value in (1, float('nan'), float('inf')):
            with self.assertRaises(ValueError): descending.flow_at(value, True)
        partial = RationalFrequency((FrequencyPoint(5., 10., 'Método racional'),
                                     FrequencyPoint(10., 12., 'Método racional')), 5., 10.)
        self.assertAlmostEqual(partial.flow_at(2, True), 10 + 2 * math.log(2 / 5) / math.log(2))

    def test_integer_ticks_remain_integer_and_sufficient_at_normal_extent(self):
        values = integer_ticks(0, 28)
        self.assertGreaterEqual(len(values), 6)
        self.assertTrue(all(isinstance(value, int) for value in values))


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.window = RationalFrequencyDialog(model(custom=(60., 10.25)))
        self.dialog = self.window.content
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()

    def row(self, period):
        return next(row for row in range(self.dialog.table.rowCount())
                    if math.isclose(self.dialog.table.item(row, 0).data(Qt.UserRole), period))

    def show_model(self, curve):
        self.window.close()
        self.window = RationalFrequencyDialog(curve)
        self.dialog = self.window.content
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.show()
        self.app.processEvents()
        return self.dialog

    def test_native_T35_is_selected_and_only_its_point_is_yellow_with_MCO_unselected(self):
        d = self.show_model(model_with_ordinary())
        self.assertEqual(d.table.item(d.table.currentRow(), 0).text(), '35')
        self.assertEqual(d.table.item(d.table.currentRow(), 1).text(), '21,23')
        self.assertEqual(d.period_spin.value(), 35.)
        self.assertEqual(d.flow_spin.value(), 21.23)
        self.assertEqual(d.plot.selected_period, 35.)
        self.assertFalse(d.plot.selected_ordinary)
        self.assertNotIn('(MCO)', d.forward_result.text())
        image = d.plot.grab().toImage()
        for point in d.plot.points:
            if point.flow is not None:
                position = d.plot.coordinate(point.period, point.flow).toPoint()
                expected = '#ffdb4d' if point.period == 35. else '#ffffff'
                self.assertEqual(image.pixelColor(position).name(), expected, point)
        for state in (QPalette.Active, QPalette.Inactive):
            self.assertEqual(d.table.palette().color(state, QPalette.Highlight).name(), '#003366')
            self.assertEqual(d.table.palette().color(state, QPalette.HighlightedText).name(), '#ffffff')
        selected = d.table.visualRect(d.table.model().index(d.table.currentRow(), 0))
        rendered = d.table.viewport().grab().toImage()
        self.assertEqual(rendered.pixelColor(selected.left() + 3, selected.center().y()).name(), '#003366')
        ordinary = d.model.ordinary_flood
        QTest.mouseClick(d.plot, Qt.LeftButton,
                         pos=d.plot.coordinate(ordinary.period, ordinary.flow).toPoint())
        self.assertTrue(d.plot.selected_ordinary)
        self.assertIn('(MCO)', d.table.item(d.table.currentRow(), 0).text())
        image = d.plot.grab().toImage()
        self.assertEqual(image.pixelColor(d.plot.coordinate(35., 21.23).toPoint()).name(), '#ffffff')
        self.assertEqual(image.pixelColor(d.plot.coordinate(3.5, 11.85).toPoint()).name(), '#ffdb4d')

    def test_active_MCO_selects_its_distinct_row_without_replacing_the_standard_T5(self):
        d = self.show_model(model_with_ordinary(active=True, period=5., flow=9.5))
        row = d.table.currentRow()
        self.assertEqual(d.table.item(row, 0).text(), '5 (MCO)')
        self.assertEqual(d.table.item(row, 1).text(), '9,50')
        self.assertEqual(d.rows[5.].flow, 13.22)
        self.assertTrue(d.plot.selected_ordinary)
        self.assertIn('(MCO)', d.forward_result.text())
        self.assertIn('(MCO)', d.inverse_result.text())
        image = d.plot.grab().toImage()
        self.assertEqual(image.pixelColor(d.plot.coordinate(5., 9.5).toPoint()).name(), '#ffdb4d')
        self.assertEqual(image.pixelColor(d.plot.coordinate(5., 13.22).toPoint()).name(), '#ffffff')
        d.select_period(5., False)
        self.assertFalse(d.plot.selected_ordinary)
        self.assertEqual(d.table.item(d.table.currentRow(), 0).text(), '5')

    def test_manual_T_equal_to_MCO_never_implies_MCO_mode_even_with_identical_Q(self):
        d = self.show_model(model_with_ordinary(accepted=(3.5, 11.85)))
        self.assertEqual(d.table.item(d.table.currentRow(), 0).text(), '3,5')
        self.assertFalse(d.plot.selected_ordinary)
        self.assertNotIn('(MCO)', d.forward_result.text())
        self.assertNotIn('(MCO)', d.inverse_result.text())
        position = d.plot.coordinate(3.5, 11.85).toPoint()
        self.assertEqual(d.plot.grab().toImage().pixelColor(position).name(), '#ffdb4d')
        QTest.mouseClick(d.plot, Qt.LeftButton, pos=position)
        self.assertFalse(d.plot.selected_ordinary)
        d.select_period(3.5, True)
        self.assertTrue(d.plot.selected_ordinary)

    def test_same_calculation_preserves_manual_selection_and_new_calculation_selects_active_Q(self):
        host = BasinRationalFrequencyWidget()
        host.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.close)
        result = dict(flow=21.23, period=35., inputs={'txtArea': 18.5}, frequency=dict(
            flows=[9.22, 13.22, 16.28, 20.25, 25.44, 32.2], maximum_period=500,
            ordinary_flood={'period': 3.5, 'flow': 11.85}, accepted_ordinary=False))
        query = types.SimpleNamespace(flow=21.23, period=35.,
                                      rational_context={'fingerprint': 'a' * 64, 'flow_result': result})
        host.set_query(query)
        host.show(); self.app.processEvents()
        frequency = host.frequency
        frequency.select_period(10.)
        host.set_query(query)
        self.assertIs(host.frequency, frequency)
        self.assertEqual(frequency.plot.selected_period, 10.)
        # A newly accepted calculation can retain T/Q but change an input.
        changed = dict(result, inputs={'txtArea': 19.})
        host.set_query(types.SimpleNamespace(flow=21.23, period=35.,
            rational_context={'fingerprint': 'a' * 64, 'flow_result': changed}))
        self.assertIsNot(host.frequency, frequency)
        self.assertEqual(host.frequency.plot.selected_period, 35.)
        self.assertFalse(host.frequency.plot.selected_ordinary)
        changed = dict(result, flow=32.2, period=500.)
        host.set_query(types.SimpleNamespace(flow=32.2, period=500.,
            rational_context={'fingerprint': 'a' * 64, 'flow_result': changed}))
        self.app.processEvents()
        frequency = host.frequency
        self.assertEqual(frequency.table.item(frequency.table.currentRow(), 0).text(), '500')
        self.assertEqual(frequency.plot.selected_period, 500.)
        rect = frequency.table.visualRect(frequency.table.model().index(frequency.table.currentRow(), 0))
        self.assertTrue(frequency.table.viewport().rect().intersects(rect))
        position = frequency.plot.coordinate(500., 32.2).toPoint()
        self.assertEqual(frequency.plot.grab().toImage().pixelColor(position).name(), '#ffdb4d')

    def test_required_rows_comma_decimals_and_aligned_table_plot(self):
        d = self.dialog
        self.assertEqual(d.table.rowCount(), 7)
        self.assertEqual(d.table.columnCount(), 2)
        self.assertFalse(any('Estimar' in button.text() for button in d.findChildren(QPushButton)))
        self.assertEqual(d.period_spin.decimals(), 0)
        self.assertEqual([d.table.horizontalHeaderItem(i).text() for i in range(2)],
                         ['Periodo de\nretorno T (años)', 'Caudal punta\n(m³/s)'])
        self.assertEqual(d.table.item(self.row(60), 1).text(), '10,25')
        self.assertEqual(d.table.item(self.row(2), 1).text(), '1,50')
        self.assertEqual(d.table.item(self.row(100), 1).text(), '12,50')
        for row in range(d.table.rowCount()):
            for column in range(2):
                self.assertEqual(d.table.item(row, column).textAlignment(), int(Qt.AlignCenter))
        self.assertIn(',', d.flow_spin.text())
        self.assertEqual(d.table.mapTo(d, QPoint()).y(),
                         d.plot.mapTo(d, QPoint()).y() + d.plot.plot_rect().top())
        self.assertEqual(d.table.height(), d.plot.plot_rect().height())
        self.assertEqual((d.plot.width(), d.plot.height()), (422, 268))
        xticks, yticks = d.plot.ticks()
        self.assertGreaterEqual(len(xticks), 6)
        self.assertEqual((xticks[0], xticks[-1]), (2, 500))
        self.assertGreaterEqual(len(yticks), 6)
        self.assertTrue(all(isinstance(value, int) for value in xticks + yticks))
        self.assertFalse(d.grab().isNull())

    def test_period_spinner_displays_integer_years_with_unit_steps(self):
        spin = self.dialog.period_spin
        self.assertEqual(spin.decimals(), 0)
        self.assertEqual(spin.singleStep(), 1)
        spin.setValue(97)
        self.assertEqual(spin.text(), '97')
        spin.stepUp()
        self.assertEqual(spin.text(), '98')
        spin.stepDown()
        self.assertEqual(spin.text(), '97')
        self.assertEqual(self.dialog.flow_spin.decimals(), 2)
        # Native model values are not rounded or rewritten by this UI control.
        self.assertEqual(self.dialog.model.accepted_period, 60.)

    def test_embedded_period_query_fits_one_line_at_normal_and_narrow_widths(self):
        # A normal desktop font at 100%: 9 pt / 96 DPI is 12 physical pixels.
        # Do not let the execution host's 12 pt application font redefine this
        # fixed-width, one-line check; larger text has its own responsive test.
        original_font = self.app.font()
        font = QFont('DejaVu Sans'); font.setPixelSize(12)
        self.app.setFont(font)
        try:
            widget = RationalFrequencyWidget(model(custom=(60., 10.25)), embedded=True)
            widget.setFont(font)
        finally:
            self.app.setFont(original_font)
        widget.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.close)
        widget.show()
        caption = widget._forward_caption
        result = widget.forward_result
        checkbox = widget.extrapolation_check
        controls = (caption, widget.period_spin, result, checkbox)
        full = ('Periodo de retorno (T) · años', 'Permitir extrapolación')
        compact = ('T (años)', 'Extrapolar')
        for width in (630, 365, 630):
            with self.subTest(width=width):
                widget.resize(width, widget.sizeHint().height())
                self.app.processEvents()
                self.assertEqual(widget.width(), width)
                self.assertIn((caption.text(), checkbox.text()), (full,) if width == 630 else (full, compact))
                self.assertFalse(caption.wordWrap())
                self.assertGreaterEqual(caption.width(), caption.fontMetrics().horizontalAdvance(caption.text()))
                centers = [control.mapTo(widget, control.rect().center()).y() for control in controls]
                self.assertLessEqual(max(centers) - min(centers), 2)
                for left, right in zip(controls, controls[1:]):
                    self.assertLess(left.mapTo(widget, left.rect().topRight()).x(),
                                    right.mapTo(widget, QPoint()).x())
                self.assertLessEqual(checkbox.mapTo(widget, checkbox.rect().topRight()).x(),
                                     widget.rect().right())
                self.assertIn('Caudal punta (m³/s): 10,25', result.toolTip() or result.text())

    def test_large_font_embedded_controls_wrap_without_forcing_a_wider_window(self):
        original_font = self.app.font()
        font = QFont('DejaVu Sans', 12)
        self.app.setFont(font)
        try:
            widget = RationalFrequencyWidget(model(custom=(35., 21.23)), embedded=True)
            widget.setFont(font)
        finally:
            self.app.setFont(original_font)
        widget.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.close)
        widget.show()
        for width in (630, 365, 630):
            with self.subTest(width=width):
                widget.resize(width, widget.sizeHint().height())
                for _ in range(3):
                    self.app.processEvents()
                self.assertEqual(widget.width(), width)
                self.assertTrue(widget.grid_check.isHidden())
                self.assertTrue(widget.log_check.isHidden())
                self.assertEqual(widget.plot.height(), round(round(widget.PLOT_HEIGHT * .8) * .95))
                self.assertGreater(widget.labels_check.mapTo(widget, QPoint()).y(),
                                   widget.table.mapTo(widget, widget.table.rect().bottomLeft()).y())
                for control in (widget.labels_check, widget._forward_caption, widget.period_spin,
                                widget.forward_result, widget.extrapolation_check):
                    point = control.mapTo(widget, QPoint())
                    self.assertGreaterEqual(point.x(), 0)
                    self.assertLessEqual(point.x() + control.width(), width)
                for check in (widget.labels_check, widget.extrapolation_check):
                    self.assertGreaterEqual(check.width(), check.minimumSizeHint().width())

    def test_embedded_all_rows_fit_with_mco_custom_period_and_large_font(self):
        curve = model_with_ordinary(active=False, accepted=(35., 21.23))
        widget = RationalFrequencyWidget(curve, embedded=True)
        widget.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(widget.deleteLater)
        self.addCleanup(widget.close)
        widget.show()

        def flush():
            for _ in range(8):
                self.app.processEvents()

        def assert_rows_fit():
            table = widget.table
            self.assertEqual(table.verticalScrollBar().maximum(), 0)
            self.assertGreaterEqual(table.rowViewportPosition(0), 0)
            last = table.rowCount() - 1
            self.assertLessEqual(table.rowViewportPosition(last) + table.rowHeight(last),
                                 table.viewport().height())
            for row in range(table.rowCount()):
                self.assertFalse(table.isRowHidden(row))
                rect = table.visualRect(table.model().index(row, 0))
                self.assertGreaterEqual(rect.top(), 0)
                self.assertLessEqual(rect.bottom(), table.viewport().rect().bottom())
            self.assertEqual(widget.plot.height(), round(round(widget.PLOT_HEIGHT * .8) * .95))
            self.assertGreater(widget.labels_check.mapTo(widget, QPoint()).y(),
                               table.mapTo(widget, table.rect().bottomLeft()).y())

        self.assertEqual(widget.table.rowCount(), 8)
        for width, pixels in ((550, 12), (365, 20), (550, 12)):
            with self.subTest(width=width, font_pixels=pixels):
                font = QFont('DejaVu Sans')
                font.setPixelSize(pixels)
                widget.setFont(font)
                widget.resize(width, widget.sizeHint().height())
                flush()
                # Platform fonts can set a wider minimum through query controls;
                # every table row must fit at the actual permitted width too.
                self.assertEqual(widget.width(), max(width, widget.minimumWidth()))
                assert_rows_fit()

        # A further query must keep every original row visible too.
        widget.period_spin.setValue(37)
        widget.estimate_forward()
        flush()
        self.assertEqual(widget.table.rowCount(), 9)
        assert_rows_fit()
        self.assertEqual(widget.model, curve)

    def test_actual_mouse_clicks_link_table_and_plot_selection(self):
        d = self.dialog
        index = d.table.model().index(self.row(10), 1)
        QTest.mouseClick(d.table.viewport(), Qt.LeftButton, pos=d.table.visualRect(index).center())
        self.assertEqual(d.plot.selected_period, 10)
        position = d.plot.coordinate(100, 12.5).toPoint()
        QTest.mouseClick(d.plot, Qt.LeftButton, pos=position)
        self.assertEqual(d.table.currentRow(), self.row(100))
        self.assertEqual(d.plot.selected_period, 100)
        QTest.mouseClick(d.plot, Qt.LeftButton, pos=d.plot.coordinate(500, 20.4).toPoint())
        self.assertEqual(d.table.currentRow(), self.row(500))

    def test_forward_inverse_add_points_without_changing_anchors_or_duplicates(self):
        d = self.dialog
        initial = d.model.known
        d.period_spin.setValue(37)
        QTest.qWait(300)
        self.assertEqual(d.table.rowCount(), 8)
        expected = d.model.flow_at(37)
        self.assertAlmostEqual(d.rows[37.].flow, expected)
        self.assertEqual(d.table.item(self.row(37), 1).text(), f'{expected:.2f}'.replace('.', ','))
        self.assertEqual(d.flow_spin.decimals(), 2)
        self.assertEqual(d.plot.selected_period, 37)
        d.period_spin.editingFinished.emit()
        self.assertEqual(d.table.rowCount(), 8)
        d.flow_spin.setValue(6.2)
        QTest.qWait(300)
        self.assertEqual(d.table.rowCount(), 9)
        self.assertIn('Periodo de retorno (T)', d.inverse_result.text())
        self.assertAlmostEqual(d.rows[d.plot.selected_period].flow, 6.2)
        self.assertEqual(d.model.known, initial)
        d.flow_spin.setValue(999)
        QTest.qWait(300)
        self.assertIn('fuera', d.inverse_result.text())
        self.assertEqual(d.table.rowCount(), 9)

    def test_graph_customization_wheel_zoom_and_reset(self):
        d = self.dialog
        d.labels_check.setChecked(True)
        d.grid_check.setChecked(False)
        self.assertTrue(d.plot.labels)
        self.assertFalse(d.plot.grid)
        self.assertEqual(d.plot.line_width, 2)
        self.assertEqual(d.plot.line_style, Qt.SolidLine)
        self.assertFalse(d.grab().isNull())
        before = list(d.plot.view)
        pos = d.plot.plot_rect().center()
        event = QWheelEvent(pos, QPointF(d.plot.mapToGlobal(pos.toPoint())), QPoint(),
                            QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication = type(self.app)
        QApplication.sendEvent(d.plot, event)
        self.assertLess(d.plot.view[1] - d.plot.view[0], before[1] - before[0])
        d.plot.reset_view()
        self.assertEqual(d.plot.view, before)
        d.log_check.setChecked(False)
        self.assertFalse(d.plot.logarithmic)
        self.assertEqual(d.plot.view[:2], [2., 500.])

    def test_only_requested_compact_controls_are_shown(self):
        d = self.dialog
        self.assertEqual([c.text() for c in (d.labels_check, d.grid_check, d.log_check)],
                         ['Etiqueta', 'Cuadrícula', 'Escala logarítmica T'])
        for left, right in ((d.labels_check, d.grid_check), (d.grid_check, d.log_check)):
            self.assertLessEqual(right.x() - (left.x() + left.width()), 14)
        self.assertEqual([b.text() for b in self.window.findChildren(QPushButton)], ['Cerrar'])
        labels = ' '.join(label.text() for label in d.findChildren(QLabel))
        self.assertNotIn('Rueda:', labels)
        self.assertNotIn('Estimaciones:', labels)
        self.assertNotIn('Grosor:', labels)
        self.assertFalse(d.extrapolation_check.isChecked())

    def test_extrapolation_toggle_recomputes_and_removes_estimates_when_disabled(self):
        d = self.dialog
        initial = d.model.points
        d.period_spin.setValue(1000)
        QTest.qWait(300)
        self.assertNotIn(1000, d.rows)
        self.assertIn('intervalo', d.forward_result.text())
        QTest.mouseClick(d.extrapolation_check, Qt.LeftButton)
        self.assertIn(1000, d.rows)
        self.assertIn('extrapolado', d.forward_result.text())
        self.assertIn('extrapolada', d.table.item(self.row(1000), 1).toolTip())
        self.assertTrue(d.plot.plot_rect().adjusted(-1, -1, 1, 1).contains(
            d.plot.coordinate(1000, d.rows[1000].flow)))
        self.assertEqual(d.plot.selected_period, 1000)
        self.assertFalse(d.grab().isNull())
        d.log_check.setChecked(False)
        self.assertEqual(d.plot.view[1], 1000)
        QTest.mouseClick(d.extrapolation_check, Qt.LeftButton)
        self.assertNotIn(1000, d.rows)
        self.assertEqual(d.plot.view[1], 500)
        self.assertEqual(d.model.points, initial)

    def test_disabling_extrapolation_restores_unavailable_original_period(self):
        self.window.close()
        restricted = model((1., 2., 3., 4., None, None), custom=(20., 3.5))
        self.window = RationalFrequencyDialog(restricted)
        d = self.dialog = self.window.content
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.show()
        d.period_spin.setValue(100)
        d.extrapolation_check.setChecked(True)
        self.assertIsNotNone(d.rows[100].flow)
        self.assertIsNone(next(p for p in d.model.points if p.period == 100).flow)
        d.extrapolation_check.setChecked(False)
        self.assertIsNone(d.rows[100].flow)
        self.assertEqual(d.table.item(self.row(100), 1).text(), '—')


@unittest.skipUnless((NATIVE_SOURCE / 'rationalmethoddialog.py').is_file(), 'Fuente nativa CAUMAX no disponible')
class NativeFormulaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()
        source = NATIVE_SOURCE / 'rationalmethoddialog.py'
        node = next(n for n in ast.parse(source.read_text(encoding='utf-8-sig')).body
                    if isinstance(n, ast.ClassDef) and n.name == 'RationalMethodDialog')
        methods = [n for n in node.body if isinstance(n, ast.FunctionDef)
                   and n.name in ('calculate', 'getFlow', 'factorsFromRainfall', 'setFittedValues',
                                  'getSquaredDiff', '_getInterpolatedFlow')]
        cls.namespace = dict(math=math, sys=sys, ZONES='zones', ZONE_NAME_FIELD='zone', ZONE_BETA='beta', MDT='dem',
                             ORDINARY_PEAK_DISCHARGE_FIELD='tmco',
                             usesOnlyDefaultLayers=lambda: True, QMessageBox=Mock(),
                             waitcursor=lambda method: method)
        exec(compile(ast.Module(body=methods, type_ignores=[]), str(source), 'exec'), cls.namespace)

    def setUp(self):
        self.window = QMainWindow()
        self.bar = Mock()
        self.iface = types.SimpleNamespace(mainWindow=lambda: self.window, messageBar=lambda: self.bar)
        class RationalMethodDialog(QDialog):
            def calculateParameters(self): pass
            def returnPeriod(self): return self.period
            def outletPoint(self): return (346031.3, 4717696.9)
        RationalMethodDialog.__module__ = '_frequency_test.rationalmethoddialog'
        parameters = dict(BasinCalculator=lambda: None)
        exec('def calculateParameters(self):\n    self.basinCalc = BasinCalculator()\n', parameters)
        RationalMethodDialog.calculateParameters = parameters['calculateParameters']
        for name in ('calculate', 'getFlow', 'factorsFromRainfall', 'setFittedValues',
                     'getSquaredDiff', '_getInterpolatedFlow'):
            setattr(RationalMethodDialog, name, self.namespace[name])
        self.owner = RationalMethodDialog(self.window)
        d = self.owner
        for name, text in dict(txtArea='14.750', txtUniformity='1.37', txtIntensityFactor='3.28',
                txtP0='42.15', txtP0Corrector='0.70', txtRainfallCorrection='0.92',
                txtCorrectedRainfall='84.93', txtP0CorrectorReturnPeriod='1.44',
                txtResultFlow='', txtResultReturnPeriod='', txtCFactor='', txtIntensity='',
                txtCorrectedP0='', txtI1Id='9.00').items():
            setattr(d, name, QLineEdit(text, d))
        for name in ('btnFitInfo', 'btnFrequencyLaw', 'btnReport', 'btnCalculate'):
            setattr(d, name, QPushButton(d))
        d.btnCalculate.clicked.connect(lambda: d.calculate())
        d.chkOrdinaryMaxFlood = QCheckBox(d)
        d.period = 100
        d.basinCalc = types.SimpleNamespace(rain=dict(zip(PERIODS, (46., 54., 63., 75., 92.10, 115.))))
        d.p0CorrectorsReturnPeriod = list(PERIODS)
        d.outletMarker = types.SimpleNamespace(setCenter=lambda p: None)
        self.zone = 21
        self.corrections = dict(zip(PERIODS, (.72, .90, 1., 1.17, 1.44, 1.75)))
        self.corrections['beta'] = .70
        self.corrections['tmco'] = 3.5
        self.namespace['getValueAtPoint'] = lambda layer, pt, field=None: (
            self.zone if field == 'zone' else self.corrections[field] if layer == 'zones' else 100)
        self.inputs = RationalInputsBridge(self.iface)
        self.presentation = RationalFrequencyBridge(self.iface)
        self.events = []
        self.inputs.calculation_started.connect(self.presentation.calculation_started)
        self.inputs.calculation_finished.connect(lambda owner, stage, event: self.events.append(event))
        self.inputs.calculation_finished.connect(self.presentation.calculation_finished)
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.show()
        self.inputs.start()

    def tearDown(self):
        self.inputs.stop()
        self.presentation.stop()
        self.owner.close()
        self.window.close()
        self.app.processEvents()

    def test_only_explicit_gea_request_opens_curve_with_exact_q_and_no_input_mutation(self):
        d = self.owner
        before = {name: getattr(d, name).text() for name in ('txtArea', 'txtUniformity', 'txtP0',
                    'txtP0Corrector', 'txtIntensityFactor', 'txtRainfallCorrection')}
        d.calculate()
        self.assertNotIn(id(d), self.presentation.dialogs)
        self.presentation.request_calculation(d)
        self.assertIn(id(d), self.presentation.dialogs)
        dialog = self.presentation.dialogs[id(d)].content
        curve = dialog.model
        self.assertEqual(curve.accepted_period, 100)
        expected_intensity, expected_runoff = d.factorsFromRainfall(84.93, 42.15 * .70 * 1.44, 3.28)
        self.assertAlmostEqual(curve.accepted_flow, d.getFlow(expected_runoff, expected_intensity))
        self.assertEqual(d.txtResultFlow.text(), f'{curve.accepted_flow:.2f}')
        for period in (2, 5, 10, 25, 500):
            intensity, runoff = d.factorsFromRainfall(d.basinCalc.rain[period] * .92,
                                                     42.15 * .70 * self.corrections[period], 3.28)
            self.assertAlmostEqual(curve.flow_at(period), d.getFlow(runoff, intensity))
        dialog.period_spin.setValue(62)
        dialog.estimate_forward()
        dialog.flow_spin.setValue(5.)
        dialog.estimate_inverse()
        self.assertEqual(before, {name: getattr(d, name).text() for name in before})
        self.assertEqual(d.txtResultFlow.text(), f'{curve.accepted_flow:.2f}')
        self.assertFalse(self.bar.pushWarning.called)

    def test_adapted_native_curve_uses_two_decimal_operands_outside_calculation(self):
        d = self.owner
        d.txtArea.setText('14.75489')
        d.txtUniformity.setText('1.37489')
        d.calculate()
        # Capture after the native calculation has returned: the temporary
        # event observer is gone, but all reconstructed anchors must still use
        # the same two-decimal operands as the accepted peak discharge.
        curve = capture_frequency(d, self.events[-1])
        self.assertIsNotNone(curve)
        expected = {}
        for period in PERIODS:
            rainfall = 84.93 if period == 100 else d.basinCalc.rain[period] * .92
            intensity, runoff = d.factorsFromRainfall(
                rainfall, 42.15 * .70 * self.corrections[period], 3.28)
            expected[period] = (round(runoff, 2) * round(intensity, 2)
                                * 14.75 * 1.37 / 3.6)
            self.assertAlmostEqual(curve.flow_at(period), expected[period], places=12)
        self.assertAlmostEqual(curve.accepted_flow, expected[100], places=12)
        self.assertAlmostEqual(curve.flow_at(math.sqrt(10 * 25)),
                               (expected[10] + expected[25]) / 2, places=12)
        self.assertEqual(d.txtResultFlow.text(), f'{expected[100]:.2f}')
        self.assertEqual(d.txtArea.text(), '14.75489')
        self.assertEqual(d.txtUniformity.text(), '1.37489')

    def test_restricted_region_and_missing_rain_do_not_invent_high_periods(self):
        d = self.owner
        self.zone, d.period = 72, 25
        del d.basinCalc.rain[5]
        self.presentation.request_calculation(d)
        curve = self.presentation.dialogs[id(d)].content.model
        missing = {p.period: p for p in curve.points if p.flow is None}
        self.assertEqual(set(missing), {5., 100., 500.})
        self.assertIn('25', missing[100.].note)
        with self.assertRaises(ValueError):
            curve.flow_at(50)

    def test_ordinary_quantile_matches_native_mco_and_leaves_the_selected_result_intact(self):
        dialog = self.owner
        dialog.calculate()
        result = dialog.txtResultFlow.text(), dialog.txtResultReturnPeriod.text()
        self.assertFalse(hasattr(dialog, 'alpha'))
        series = capture_frequency(dialog, self.events[-1], include_ordinary=True)
        self.assertEqual(series.ordinary_flood.period, 3.5)
        self.assertEqual(series.accepted_period, 100)
        self.assertEqual((dialog.txtResultFlow.text(), dialog.txtResultReturnPeriod.text()), result)
        self.assertFalse(hasattr(dialog, 'alpha'))

        dialog.chkOrdinaryMaxFlood.setChecked(True)
        dialog.period = self.corrections['tmco']
        dialog.calculate()
        self.assertAlmostEqual(series.ordinary_flood.flow, self.events[-1]['accepted_flow'])

    def test_early_native_validation_does_not_reopen_old_result(self):
        d = self.owner
        self.presentation.request_calculation(d)
        self.assertIn(id(d), self.presentation.dialogs)
        d.txtArea.setText('51')
        self.presentation.request_calculation(d)
        self.assertNotIn(id(d), self.presentation.dialogs)
        self.assertFalse(self.events[-1].get('accepted_flow'))

    def test_custom_native_period_retains_supporting_flows_and_exact_fractional_T(self):
        d = self.owner
        d.calculate()
        event = dict(self.events[-1], accepted_period=12.5, accepted_flow=4.123,
                     supporting_flows=(1., 2., 3., 5., 9., 18.))
        curve = capture_frequency(d, event)
        self.assertEqual(curve.accepted_period, 12.5)
        self.assertEqual(curve.flow_at(12.5), 4.123)
        self.assertEqual(curve.flow_at(500), 18.)
        self.assertEqual(len(curve.points), 7)

    def test_cancelled_and_mismatched_writes_are_ignored_and_owner_close_cleans_up(self):
        d = self.owner
        self.presentation.request_calculation(d)
        event = dict(self.events[-1], completed=False)
        self.assertIsNone(capture_frequency(d, event))
        event = dict(self.events[-1], flow_writes=['999'])
        self.assertIsNone(capture_frequency(d, event))
        d.close()
        self.assertFalse(self.presentation.dialogs)

    def test_native_button_never_opens_table_and_disabled_request_is_ignored(self):
        d = self.owner
        d.btnCalculate.click()
        self.assertFalse(self.presentation.dialogs)
        self.assertTrue(d.txtResultFlow.text())
        self.presentation.request_calculation(d)
        self.assertIn(id(d), self.presentation.dialogs)
        d.btnCalculate.click()
        self.assertFalse(self.presentation.dialogs)
        d.btnCalculate.setEnabled(False)
        self.presentation.request_calculation(d)
        self.assertFalse(self.presentation.dialogs)
        self.assertFalse(self.presentation._requested)

    def test_our_calculate_applies_current_regional_mean_before_native_quantiles(self):
        d = self.owner
        d.txtP0Corrector.setText('0.35')
        d.btnCalculate.click()
        self.assertEqual(d.txtP0Corrector.text(), '0.35')
        self.presentation.request_calculation(d)
        self.assertEqual(d.txtP0Corrector.text(), '0.70')
        first = self.presentation.dialogs[id(d)].content.model.accepted_flow
        self.corrections['beta'] = 1.20
        self.presentation.request_calculation(d)
        self.assertEqual(d.txtP0Corrector.text(), '1.20')
        self.assertNotEqual(self.presentation.dialogs[id(d)].content.model.accepted_flow, first)

    def test_missing_recommendation_keeps_input_and_does_not_calculate(self):
        self.corrections['beta'] = None
        previous = self.owner.txtP0Corrector.text()
        self.presentation.request_calculation(self.owner)
        self.assertEqual(self.owner.txtP0Corrector.text(), previous)
        self.assertFalse(self.presentation.dialogs)
        self.assertFalse(self.events)
        self.assertTrue(self.bar.pushWarning.called)
