"""Manual IC-5.2 peak flows, return periods and live form changes."""

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.core import QgsApplication

from caumax_consulta.rational_manual import calculate_manual
from caumax_consulta.rational_manual_discharge import ManualDischargeWidget, manual_frequency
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

    def test_single_manual_quantile_needs_no_spatial_source(self):
        result = event()
        self.assertAlmostEqual(result.flow, 30.10, places=2)
        self.widget.update_result(result)
        self.app.processEvents()
        view = self.widget.frequency
        self.assertEqual(view.model.known, ((100, result.flow),))
        self.assertEqual(view.table.rowCount(), 6)
        self.assertIn('30,10', view.forward_result.toolTip() or view.forward_result.text())
        self.assertIn('100 años', view.inverse_result.text())
        self.assertTrue(view.extrapolation_check.isHidden())
        with self.assertRaises(ValueError):
            view.model.flow_at(101)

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
        self.assertIn('37,25 años', view.inverse_result.text())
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
