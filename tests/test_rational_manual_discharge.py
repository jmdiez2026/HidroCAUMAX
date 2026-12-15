"""Manual IC-5.2 peak flows, return periods and live form changes."""

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.core import QgsApplication

from caumax_consulta.rational_manual import calculate_manual
from caumax_consulta.rational_manual_discharge import (
    ManualDischargeWidget, manual_comparison, manual_frequency,
)
from caumax_consulta.rational_manual_series import ManualContext


def event(t=100, **edits):
    values = dict(area=3, tc=.5, pd=86.81, ccc=0, torrentiality=10, p0=8.27, beta=1, ft=1)
    values.update(edits)
    return calculate_manual(values, period=t)


class ManualDischargeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.widget = ManualDischargeWidget()
        self.widget.show()

    def tearDown(self):
        self.widget.dispose()
        sip.delete(self.widget)
        self.app.processEvents()

    def test_manual_table_tracks_sources_even_without_a_flow_or_a_change_in_q(self):
        self.assertEqual(self.widget.pending_table.rowCount(), 6)
        source = ManualContext(rainfall={2: 35.5, 5: 48.})
        self.widget.update_result(event(tc='-'), source)
        pending = self.widget.pending_table
        self.assertEqual(pending.columnCount(), 3)
        self.assertEqual([pending.horizontalHeaderItem(i).text() for i in range(3)],
                         ['T\naños', 'Qp-CEDEX\n(m³/s)', 'Qp-Externo\n(m³/s)'])
        self.assertEqual(pending.item(0, 1).text(), '—')
        self.assertEqual(pending.item(4, 2).text(), '')
        self.assertTrue(pending.needs_external_flow(100))
        self.widget.update_result(event(), source)
        view = self.widget.frequency
        self.assertEqual(view.table.item(4, 2).background().color().name(), '#dceeff')
        self.assertEqual(view.table.item(0, 2).background().color().name(), '#ffffff')
        self.widget.update_result(event(), ManualContext(rainfall=source.rainfall,
                                                        manual_periods=frozenset({2})))
        self.assertIs(self.widget.frequency, view)
        self.assertEqual(view.table.item(0, 2).background().color().name(), '#dceeff')

    def test_comparison_keeps_both_rainfalls_and_the_accepted_external_flow(self):
        rainfall = {2: 35., 5: 55., 10: 62., 25: 75., 100: 91., 500: 115.}
        original = dict(rainfall)
        original.update({5: 42., 100: 86.81})
        context = ManualContext(rainfall=rainfall, cedex=original,
                                manual_periods=frozenset({5, 100}),
                                climate={5: 10., 100: 7.})
        result = event(pd=91., ccc=7., intensity=11., c=.35)
        model = manual_frequency(result, context)
        cedex, external = manual_comparison(result, context, model)
        self.assertEqual([p.period for p in cedex], [2, 5, 10, 25, 100, 500])
        self.assertEqual([p.period for p in external], [5, 100])
        self.assertAlmostEqual(cedex[1].flow, event(5, pd=42., ccc=10.).flow)
        self.assertAlmostEqual(external[0].flow, event(5, pd=55., ccc=10.).flow)
        self.assertAlmostEqual(cedex[4].flow, event(100, pd=86.81, ccc=7.).flow)
        self.assertEqual(external[1].flow, result.flow)
        self.assertEqual(model.accepted_flow, result.flow)
        self.assertEqual(model.flow_at(5.), external[0].flow)
        self.assertEqual((rainfall[5], original[5]), (55., 42.))

    def test_no_flow_substitution_for_an_external_with_missing_correction(self):
        result = calculate_manual(
            dict(area=3, tc=.5, p0=8.27, pd=91.), dict(torrentiality=10, beta=.7, ft=1.44, ccc=0.), 100)
        context = ManualContext(
            rainfall={2: 35., 5: 55., 10: 62., 100: 91.},
            cedex={2: 35., 5: 42., 10: 62., 100: 86.81},
            manual_periods=frozenset({5, 100}),
            correctors={2: {'beta': .7, 'ft': .8}, 10: {'beta': .7, 'ft': 1.}})
        model = manual_frequency(result, context)
        cedex, external = manual_comparison(result, context, model)
        self.assertEqual([p.period for p in cedex], [2, 10, 100])
        self.assertEqual([p.period for p in external], [100])
        self.assertAlmostEqual(cedex[-1].flow, event(100., pd=86.81, beta=.7, ft=1.44).flow)
        self.assertIsNone(next(p.flow for p in model.points if p.period == 5))

    def test_comparison_keeps_zero_and_never_treats_an_external_as_a_raster(self):
        original = {25: 61.07}
        context = ManualContext(rainfall={5: 48.6, 25: 61.07, 100: 0.}, cedex=original,
                                manual_periods=frozenset({5, 25, 100}))
        result = event(pd=0.)
        cedex, external = manual_comparison(result, context, manual_frequency(result, context))
        self.assertEqual([p.period for p in cedex], [25])
        self.assertEqual([p.period for p in external], [5, 25, 100])
        self.assertEqual(cedex[0].flow, external[1].flow)
        self.assertEqual(external[2].flow, 0.)
        result = event(50., pd=53.)
        result.origins['pd'] = 'calculated'
        _, external = manual_comparison(result, context, manual_frequency(result, context))
        self.assertNotIn(50., [p.period for p in external])

    def test_reference_only_when_the_effective_rain_is_invalid(self):
        context = ManualContext(cedex={100: 77.87})
        result = event(pd='-')
        self.assertIsNone(manual_frequency(result, context))
        self.widget.update_result(result, context)
        self.assertIn('referencia del CEDEX', self.widget.pending.text())
        self.assertIsNone(self.widget.frequency)
        self.assertEqual(self.widget.pending_table.item(4, 1).text(), f'{event(pd=77.87).flow:.2f}'.replace('.', ','))
        self.assertIsNone(result.flow)
        for invalid in (event(area=51.), event(area='-'), event(tc='-')):
            self.widget.update_result(invalid, context)
            self.assertIsNone(self.widget.frequency)

    def test_live_comparison_keeps_the_same_chart_when_only_the_reference_changes(self):
        result = event()
        context = ManualContext(rainfall={100: 86.81}, cedex={100: 77.87},
                                manual_periods=frozenset({100}))
        self.widget.update_result(result, context)
        view = self.widget.frequency
        table = view.table
        self.assertEqual(table.columnCount(), 3)
        self.assertEqual(table.item(4, 1).text(), f'{event(pd=77.87).flow:.2f}'.replace('.', ','))
        self.assertEqual(table.item(4, 2).text(), '30,10')
        self.assertAlmostEqual(view.model.flow_at(100.), result.flow)
        self.assertEqual(view.model.periods_at(result.flow), ((100.,), ()))
        context.cedex[100] = 81.
        self.widget.update_result(result, context)
        self.assertIs(self.widget.frequency, view)
        self.assertEqual(table.item(4, 1).text(), f'{event(pd=81.).flow:.2f}'.replace('.', ','))
        self.assertIn(table.item(4, 1).text(), view._forward_text)
        self.assertEqual(view.flow_spin.value(), round(event(pd=81.).flow, 2))
        self.assertIn('100 años', view.inverse_result.text())
        self.assertEqual(table.item(4, 2).text(), '30,10')

    def test_single_manual_quantile_needs_no_spatial_source(self):
        result = event()
        self.assertAlmostEqual(result.flow, 30.10, places=2)
        self.widget.update_result(result)
        self.app.processEvents()
        view = self.widget.frequency
        self.assertEqual(view.model.known, ((100, result.flow),))
        self.assertEqual(view.table.rowCount(), 6)
        self.assertIn('Sin caudales Qp-CEDEX', view.reference_notice.text())
        self.assertFalse(view.period_spin.isEnabled())
        self.assertFalse(view.flow_spin.isEnabled())
        self.assertEqual(view.table.item(4, 2).text(), '30,10')
        self.assertNotIn('30,10', view._forward_text)
        self.assertTrue(view.extrapolation_check.isHidden())
        with self.assertRaises(ValueError):
            view.model.flow_at(101)

    def test_manual_lookups_use_raster_anchors_even_when_hidden_or_replaced(self):
        external = event(10., pd=60.)
        context = ManualContext(rainfall={5: 42., 10: 60.}, cedex={5: 42., 10: 50.},
                                manual_periods=frozenset({10}))
        self.widget.update_result(external)
        view = self.widget.frequency
        self.assertFalse(view.period_spin.isEnabled())
        self.widget.update_result(external, context)
        view = self.widget.frequency
        self.assertTrue(view.period_spin.isEnabled())
        self.assertEqual(view.model.flow_at(10), external.flow)
        self.assertAlmostEqual(view.query_model.flow_at(10), event(10, pd=50.).flow)
        view.plot.hidden_series.add('cedex')
        view.period_spin.setValue(7.5)
        view.estimate_forward()
        row = view.table.currentRow()
        self.assertAlmostEqual(view.rows[7.5].flow, view.query_model.flow_at(7.5))
        self.assertEqual(view.table.item(row, 2).text(), '')
        view.flow_spin.setValue(round(external.flow, 2))
        view.estimate_inverse()
        self.assertIn('fuera', view.inverse_result.text())
        self.assertEqual([p.period for p in view.plot._comparison['external']], [10.])

    def test_custom_external_result_needs_an_explicit_pd_for_that_period(self):
        context = ManualContext(rainfall={5: 55., 10: 60.}, cedex={5: 42., 10: 50.},
                                manual_periods=frozenset({5, 10}))
        entered = event(7.5, pd=57.)
        self.widget.update_result(entered, context)
        view = self.widget.frequency
        self.assertEqual([p.period for p in view.plot._comparison['external']], [5, 7.5, 10])
        self.assertEqual(view.table.item(2, 2).text(), f'{entered.flow:.2f}'.replace('.', ','))
        self.assertNotEqual(view.query_model.flow_at(7.5), entered.flow)
        view.estimate_forward()
        self.assertEqual(view.table.item(2, 1).text(), f'{view.query_model.flow_at(7.5):.2f}'.replace('.', ','))
        self.assertEqual(view.table.item(2, 2).text(), f'{entered.flow:.2f}'.replace('.', ','))
        # Identical numbers with a calculated Pd are not another observation.
        calculated = event(7.5, pd=57.)
        calculated.origins['pd'] = 'calculated'
        self.widget.update_result(calculated, context)
        view = self.widget.frequency
        self.assertEqual([p.period for p in view.plot._comparison['external']], [5, 10])
        view.estimate_forward()
        self.assertEqual(view.table.item(2, 2).text(), '')

    def test_exact_active_anchor_and_common_manual_correctors(self):
        context = ManualContext(rainfall={2: 42, 25: 79, 100: 200}, climate={2: 0, 25: 10, 100: 50},
                                correctors={25: {'beta': .6, 'ft': 1.25}})
        result = event(intensity=12, c=.21)
        frequency = manual_frequency(result, context)
        self.assertEqual(frequency.known, ((2, event(2, pd=42).flow), (25, event(25, pd=79, ccc=10).flow),
                                          (100, result.flow)))
        self.assertAlmostEqual(frequency.flow_at(50), (frequency.flow_at(25) + result.flow) / 2)
        self.widget.update_result(result, context)
        self.assertIn('FT = 1', self.widget.pending.text())
        self.assertIn('βm = 1', self.widget.pending.text())

    def test_climate_and_region_follow_each_period_without_fallback(self):
        context = ManualContext(scenario='RCP4.5', rainfall={2: 35, 10: 63, 25: 70, 500: 135},
                                climate={10: 8, 25: -5, 500: 24},
                                correctors={t: {'beta': .7, 'ft': ft}
                                            for t, ft in ((2, .8), (10, 1.), (25, 1.2))})
        result = calculate_manual(dict(area=3, tc=.5, p0=8.27),
                                  dict(pd=86.81, ccc=3, torrentiality=10, beta=.7, ft=1.44), 100)
        curve = manual_frequency(result, context)
        self.assertEqual(curve.known, ((10, event(10, pd=63, ccc=8, beta=.7).flow),
                                       (25, event(25, pd=70, ccc=-5, beta=.7, ft=1.2).flow),
                                       (100, result.flow)))
        with self.assertRaises(ValueError):
            curve.flow_at(500)

    def test_fractional_period_zero_and_invalidated_form(self):
        result = event(37.25, pd=0)
        self.widget.update_result(result)
        view = self.widget.frequency
        self.assertEqual(view.model.known, ((37.25, 0),))
        self.assertEqual(view.period_spin.value(), 37.25)
        self.assertFalse(view.flow_spin.isEnabled())
        self.assertIn('Qp-CEDEX', view.inverse_result.text())
        for invalid in (event(area=51), event(tc='-'), event(t=501), None):
            self.widget.update_result(invalid)
            self.assertIsNone(self.widget.frequency)
            self.assertTrue(self.widget.pending.text())

    def test_series_refresh_keeps_queries_and_invalidates_old_results(self):
        context = ManualContext(rainfall={25: 66})
        self.widget.update_result(event(), context)
        old = self.widget.frequency
        old.labels_check.setChecked(True)
        old.period_spin.setValue(50)
        old.estimate_forward()
        self.widget.update_result(event(), context)
        self.assertIs(self.widget.frequency, old)
        self.widget.update_result(event(area=4), context)
        new = self.widget.frequency
        self.assertIsNot(old, new)
        self.assertTrue(new.labels_check.isChecked())
        self.assertEqual(new.period_spin.value(), 50)
        self.assertNotEqual(new.model.flow_at(50), old.model.flow_at(50))
        self.assertNotIn(50, new.rows)
        self.widget.update_result(event(), ManualContext())
        self.assertEqual(len(self.widget.frequency.model.known), 1)
        self.widget.dispose()
        self.widget.update_result(event(), context)
        self.assertIsNone(self.widget.frequency)
