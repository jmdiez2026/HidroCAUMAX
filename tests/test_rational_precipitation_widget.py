"""IC-5.2 Pd presentation and read-only handoff share the existing estimates."""

from copy import deepcopy
import math
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent
from qgis.PyQt.QtGui import QFont, QTextDocument
from qgis.PyQt.QtTest import QSignalSpy
from qgis.core import QgsApplication

import test_basin_hydrology_widget as fixture
from caumax_consulta import basin_hydrology_widget as hydrology
from caumax_consulta.raster_profiles import encode_profile


def with_statistics(state):
    state = deepcopy(state)
    for record in state['rainfall_results'].values():
        mean = record['mean_mm']
        if mean is not None:
            record['statistics'] = dict(median_mm=mean, min_mm=max(0., mean - 2.),
                                        max_mm=mean + 2., stddev_mm=1.)
    return state


def document(label):
    result = QTextDocument()
    result.setDefaultFont(label.font())
    result.setHtml(label.text())
    return result


class RationalPrecipitationWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        identity = patch.object(hydrology, '_fingerprint', side_effect=lambda a: a.fingerprint)
        identity.start()
        self.addCleanup(identity.stop)
        self.widget = hydrology.BasinHydrologyWidget()
        self.widget.set_analysis(SimpleNamespace(fingerprint='a' * 64, area_m2=1000.))

    def tearDown(self):
        self.widget.close()
        sip.delete(self.widget)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def test_rational_prefix_and_exact_highlight_follow_the_current_period_and_mean(self):
        widget = self.widget
        widget.set_rational_precipitation_style(True)
        state = with_statistics(fixture.saved_state((15., 30., 45., 63.42, 80.76, 110.), input_period=100.))
        widget.restore(state)
        for period, mean in ((100, 80.76), (25, 63.42), (10, 45.)):
            with self.subTest(period=period):
                widget.period_spin.setValue(period)
                rendered = document(widget.forward_label)
                value = f'= {mean:.2f} mm'.replace('.', ',')
                self.assertTrue(rendered.toPlainText().startswith(f'Pd(T{period}) media {value} · mediana '))
                highlight = rendered.find(value)
                self.assertFalse(highlight.isNull())
                self.assertEqual(highlight.charFormat().foreground().color().name(), '#c00000')
                self.assertGreaterEqual(highlight.charFormat().fontWeight(), QFont.Bold)
                for plain in (f'Pd(T{period}) media', 'mediana'):
                    formatting = rendered.find(plain).charFormat()
                    self.assertLess(formatting.fontWeight(), QFont.Bold)
                    self.assertNotEqual(formatting.foreground().color().name(), '#c00000')
        state = with_statistics(fixture.saved_state((15., 30., 45., 63.42, 92.1234, 110.), input_period=100.))
        widget.restore(state)
        self.assertIn('Pd(T100) media = 92,12 mm', document(widget.forward_label).toPlainText())
        self.assertNotIn('80,76', widget.forward_label.text())

    def test_style_is_opt_in_reversible_and_does_not_change_SNCZI_or_report_defaults(self):
        widget = self.widget
        state = with_statistics(fixture.saved_state(input_period=100.))
        widget.restore(state)
        before = widget.snapshot()
        original = widget.forward_label.text()
        inverse, note = widget.inverse_label.text(), widget.method_label.text()
        report = hydrology.describe_precipitation_estimates(before)
        self.assertIn('Pd(100 años): media', original)
        changed = QSignalSpy(widget.changed)
        widget.set_rational_precipitation_style(True)
        self.assertIn('Pd(T100) media', widget.forward_label.text())
        self.assertEqual(widget.inverse_label.text(), inverse)
        self.assertEqual(widget.method_label.text(), note)
        self.assertEqual(widget.snapshot(), before)
        self.assertEqual(hydrology.describe_precipitation_estimates(before), report)
        self.assertEqual(len(changed), 0)
        widget.set_rational_precipitation_style(False)
        self.assertEqual(widget.forward_label.text(), original)
        self.assertEqual(len(changed), 0)

    def test_unavailable_partial_extrapolation_and_zero_keep_their_existing_semantics(self):
        widget = self.widget
        widget.set_rational_precipitation_style(True)
        empty = fixture.saved_state((None,) * 6, input_period=100.)
        widget.restore(empty)
        self.assertEqual(widget.forward_label.text(),
                         hydrology.describe_precipitation_estimates(empty, rich_text=True)['forward_text'])
        self.assertIsNone(hydrology.estimate_precipitation_input(empty, 100))
        state = fixture.saved_state(input_period=1000.)
        widget.restore(state)
        self.assertIn('no disponible', widget.forward_label.text())
        self.assertIsNone(hydrology.estimate_precipitation_input(state, 1000.))
        widget.restore(dict(state, extrapolate=True))
        self.assertIn('extrapolación', widget.forward_label.text())
        estimated = hydrology.estimate_precipitation_input(widget.snapshot(), 1000.)
        self.assertTrue(estimated['extrapolated'])
        self.assertEqual(estimated['status'], 'extrapolated')
        zero = fixture.saved_state(input_period=2.)
        zero['rainfall_results']['5'] = fixture.result(10., valid=.5)
        widget.restore(zero)
        self.assertIn('Pd(T2) media = 0,00 mm', document(widget.forward_label).toPlainText())
        self.assertEqual(hydrology.estimate_precipitation_input(zero, 2.)['mean_mm'], 0.)
        self.assertIn('coberturas parciales', widget.method_label.text())
        widget.set_analysis(None)
        self.assertEqual(widget.forward_label.text(), 'Pd(T): no calculada.')
        self.assertIsNone(hydrology.estimate_precipitation_input(None, 100))

    def test_reading_official_T_keeps_full_precision_without_touching_query_or_opening_a_raster(self):
        state = fixture.saved_state((15., 30., 45., 63., 80.76123456789, 110.),
                                    input_period=5., input_precipitation=123.456789)
        self.widget.restore(state)
        saved = self.widget.snapshot()
        spins = self.widget.period_spin.value(), self.widget.precipitation_spin.value()
        changed = QSignalSpy(self.widget.changed)
        with patch.object(gdal, 'Open', side_effect=AssertionError('The estimate must be portable/offline')):
            estimate = hydrology.estimate_precipitation_input(saved, 100.)
        self.assertEqual(estimate['mean_mm'], 80.76123456789)
        self.assertEqual(estimate['period'], 100.)
        self.assertEqual(estimate['status'], 'exact')
        self.assertFalse(estimate['extrapolated'])
        self.assertEqual(len(estimate['source_identity']), 64)
        self.assertEqual(saved, self.widget.snapshot())
        self.assertEqual(spins, (self.widget.period_spin.value(), self.widget.precipitation_spin.value()))
        self.assertEqual(len(changed), 0)

    def test_interpolated_T_uses_the_same_unrounded_log_estimate_as_the_plots(self):
        state = fixture.saved_state(input_period=5.)
        before = deepcopy(state)
        period = math.sqrt(10 * 25)
        estimate = hydrology.estimate_precipitation_input(state, period)
        self.assertAlmostEqual(estimate['mean_mm'], 25.)
        self.assertEqual(estimate['status'], 'interpolated')
        self.assertFalse(estimate['extrapolated'])
        selected = dict(state, input_period=period)
        _prepared, _known, forward, _inverse = hydrology._precipitation_plot_inputs(selected)
        self.assertEqual(estimate['mean_mm'], forward['flow'])
        self.assertEqual(state, before)

    def test_common_cell_profiles_override_interpolation_of_different_coverage_means(self):
        state = fixture.saved_state((55., 20., None, None, None, None), input_period=5.)
        left, right = state['rainfall_results']['2'], state['rainfall_results']['5']
        left['distribution'] = encode_profile([10., 100.], [500., 500.], [0, 1], 'b' * 64)
        right.update(fixture.result(20., valid=.5, path=right['source_path']))
        right['distribution'] = encode_profile([20.], [500.], [0], 'b' * 64)
        before = deepcopy(state)
        period = math.sqrt(2 * 5)
        estimate = hydrology.estimate_precipitation_input(state, period)
        self.assertAlmostEqual(estimate['mean_mm'], 15.)
        self.assertNotAlmostEqual(estimate['mean_mm'], (55. + 20.) / 2.)
        # An external mean has no grid or pixel statistics. Only its segment
        # of the frequency curve changes to interpolation between means.
        edited = dict(state, rainfall_overrides={'2': 40.})
        self.assertAlmostEqual(hydrology.estimate_precipitation_input(edited, period)['mean_mm'], 30.)
        self.assertEqual(hydrology.estimate_precipitation_input(edited, 2.)['mean_mm'], 40.)
        query = dict(edited, input_period=period)
        self.assertIn('= 15,00 mm', hydrology.describe_precipitation_estimates(
            query, rich_text=True, rational_style=True)['forward_text'])
        self.assertAlmostEqual(hydrology._precipitation_plot_inputs(query)[2]['flow'], 15.)
        other = dict(state, rainfall_overrides={'100': 90.})
        self.assertAlmostEqual(hydrology.estimate_precipitation_input(other, period)['mean_mm'], 15.)
        description = hydrology.describe_precipitation_estimates(dict(state, input_period=period),
                                                                rich_text=True, rational_style=True)
        self.assertIn('= 15,00 mm', description['forward_text'])
        _prepared, _known, forward, _inverse = hydrology._precipitation_plot_inputs(dict(state, input_period=period))
        self.assertEqual(estimate['mean_mm'], forward['flow'])
        self.assertEqual(state, before)

    def test_source_identity_is_stable_and_tracks_basin_period_source_and_edits(self):
        state = fixture.saved_state(input_period=5.)
        identity = hydrology.estimate_precipitation_input(state, 100.)['source_identity']
        self.assertEqual(hydrology.estimate_precipitation_input(deepcopy(state), 100.)['source_identity'], identity)
        unrelated_query = dict(state, input_period=500., input_precipitation=90.)
        self.assertEqual(hydrology.estimate_precipitation_input(unrelated_query, 100.)['source_identity'], identity)
        for change in ('basin', 'source', 'edited', 'value'):
            altered = deepcopy(state)
            record = altered['rainfall_results']['100']
            if change == 'basin':
                altered['basin_fingerprint'] = 'b' * 64
            elif change == 'source':
                record['source_path'] = '/different/P100.tif'
            elif change == 'edited':
                record.update(edited_clip_path=str(Path('/edited/P100.tif').absolute()),
                              edited_clip_sha256='e' * 64)
            else:
                record['mean_mm'] += 1.
            with self.subTest(change=change):
                self.assertNotEqual(hydrology.estimate_precipitation_input(altered, 100.)['source_identity'], identity)
        self.assertNotEqual(hydrology.estimate_precipitation_input(state, 25.)['source_identity'], identity)
        for period in (1, float('nan'), True):
            with self.subTest(period=period), self.assertRaises(ValueError):
                hydrology.estimate_precipitation_input(state, period)


if __name__ == '__main__':
    unittest.main()
