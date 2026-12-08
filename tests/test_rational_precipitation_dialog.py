"""Committed IC-5.2 Pd accessors on the real BasinDialog, with workers held."""

from copy import deepcopy
from dataclasses import replace
import math
import unittest
from unittest.mock import patch

from osgeo import gdal
from qgis.PyQt.QtTest import QSignalSpy

import test_rational_basin_dialog as fixture
from caumax_consulta.basin_hydrology import PERIODS, basin_fingerprint
from caumax_consulta.basin_hydrology_widget import estimate_precipitation_input


MEANS = (12.3456789012345, 23.4567890123456, 34.5678901234567,
         45.6789012345678, 80.76123456789, 99.98765432109)


class RationalPrecipitationDialogTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.dialog = self.case.dialog
        self.widget = self.dialog.basin_hydrology_widget
        self.seed()

    def seed(self, means=MEANS, dialog=None):
        dialog = self.dialog if dialog is None else dialog
        area = dialog.analysis.area_m2
        records = {}
        for period, mean in zip(PERIODS, means):
            records[str(period)] = dict(
                source_path=f'/CEDEX/Pd{period}.tif', mean_mm=mean,
                basin_area_m2=area, covered_area_m2=area,
                valid_area_m2=area if mean is not None else 0.,
                coverage_fraction=1., valid_fraction=1. if mean is not None else 0.,
                pixel_count=4, status='ok' if mean is not None else 'unavailable', notes=[])
        dialog.basin_hydrology_widget.set_result('rainfall', records)
        return dialog.basin_hydrology_widget.snapshot()

    def assert_unavailable(self):
        self.assertIsNone(self.dialog._rational_precipitation_state())
        self.assertIsNone(self.dialog.rational_precipitation_input(100))
        self.assertIsNone(self.dialog.rational_precipitation_series())

    def test_committed_state_is_copied_and_all_accessors_reject_pending_or_cleared_MDT(self):
        state = self.widget.snapshot()
        committed = self.dialog._rational_precipitation_state()
        self.assertEqual(committed, state)
        committed['rainfall_results']['100']['mean_mm'] = 9999.
        self.assertEqual(self.widget.snapshot(), state)
        for name, value in (('_disposed', True), ('analysis', None),
                            ('_delineation_cleared', True), ('_task', object()),
                            ('_surface_valid', False), ('_surface_pending', True),
                            ('_resolution_pending', True)):
            with self.subTest(state=name), patch.object(self.dialog, name, value):
                self.assert_unavailable()
        self.widget.set_analysis(None)
        self.assert_unavailable()

    def test_new_MDT_rejects_old_fingerprint_until_current_basin_results_are_published(self):
        previous = self.dialog.rational_precipitation_input(100)
        variant = self.case.fine_variant(5)
        self.dialog.query = variant['query']
        self.dialog.analysis = variant['analysis']
        self.assertNotEqual(basin_fingerprint(self.dialog.analysis), previous[0])
        self.assert_unavailable()
        self.widget.set_analysis(self.dialog.analysis)
        self.assertIsNotNone(self.dialog._rational_precipitation_state())
        self.assertIsNone(self.dialog.rational_precipitation_input(100))
        self.assertIsNone(self.dialog.rational_precipitation_series())
        means = tuple(value + 3.14159265358979 for value in MEANS)
        self.seed(means)
        current = self.dialog.rational_precipitation_input(100)
        self.assertEqual(current[0], basin_fingerprint(self.dialog.analysis))
        self.assertEqual(current[2], means[4])
        self.assertNotEqual(current[:2], previous[:2])

    def test_official_and_interpolated_reads_are_independent_of_the_visible_query_spinner(self):
        self.widget.period_spin.setValue(5.)
        self.widget.precipitation_spin.setValue(123.45)
        saved = self.widget.snapshot()
        changed = QSignalSpy(self.widget.changed)
        for period in (100., math.sqrt(10 * 25)):
            with self.subTest(period=period), patch.object(gdal, 'Open',
                    side_effect=AssertionError('The dialog accessor must not read rasters')):
                fingerprint, identity, mean = self.dialog.rational_precipitation_input(period)
                expected = estimate_precipitation_input(saved, period)
            self.assertEqual(fingerprint, saved['basin_fingerprint'])
            self.assertEqual(identity, expected['source_identity'])
            self.assertEqual(mean, expected['mean_mm'])
        self.assertEqual(self.dialog.rational_precipitation_input(100.)[2], MEANS[4])
        self.assertEqual(self.widget.period_spin.value(), 5.)
        self.assertEqual(self.widget.precipitation_spin.value(), 123.45)
        self.assertEqual(self.widget.snapshot(), saved)
        self.assertEqual(len(changed), 0)
        identity = self.dialog.rational_precipitation_input(100.)[1]
        self.widget.period_spin.setValue(500.)
        self.assertEqual(self.dialog.rational_precipitation_input(100.)[1], identity)

    def test_series_contains_all_six_raw_quantiles_and_is_detached_from_widget_state(self):
        fingerprint, identity, series = self.dialog.rational_precipitation_series()
        self.assertEqual(fingerprint, basin_fingerprint(self.dialog.analysis))
        self.assertEqual(series, dict(zip(PERIODS, MEANS)))
        self.assertEqual(len(identity), 64)
        self.assertNotEqual(series[100], round(series[100], 2))
        series[100] = 9999.
        self.assertEqual(self.dialog.rational_precipitation_series()[2][100], MEANS[4])
        self.widget.period_spin.setValue(2.)
        self.widget.precipitation_spin.setValue(77.)
        self.assertEqual(self.dialog.rational_precipitation_series()[1], identity)

    def test_series_requires_every_official_quantile_and_rejects_invalid_values_or_status(self):
        original = self.widget.snapshot()
        for period in PERIODS:
            missing = deepcopy(original)
            del missing['rainfall_results'][str(period)]
            self.widget.restore(missing)
            with self.subTest(missing=period):
                self.assertIsNone(self.dialog.rational_precipitation_series())
        self.widget.restore(original)
        self.seed(tuple(None if index == 4 else value for index, value in enumerate(MEANS)))
        self.assertIsNone(self.dialog.rational_precipitation_series())
        self.widget.restore(original)
        # Corrupt snapshots cannot normally pass the widget validator. Exercise
        # the accessor's explicit guard as the final boundary before CAUMAX.
        for value in (None, float('nan'), float('inf'), -1., True, '80.76'):
            invalid = deepcopy(original)
            invalid['rainfall_results']['100']['mean_mm'] = value
            with self.subTest(invalid=value), patch.object(self.widget, 'snapshot', return_value=invalid):
                self.assertIsNone(self.dialog.rational_precipitation_series())
        invalid = deepcopy(original)
        invalid['rainfall_results']['100']['status'] = 'unavailable'
        with patch.object(self.widget, 'snapshot', return_value=invalid):
            self.assertIsNone(self.dialog.rational_precipitation_series())
        self.seed((0., *MEANS[1:]))
        self.assertEqual(self.dialog.rational_precipitation_series()[2][2], 0.)

    def test_source_and_edited_hash_change_both_identities_without_rounding_the_mean(self):
        original = self.widget.snapshot()
        lookup = self.dialog.rational_precipitation_input(100)
        series = self.dialog.rational_precipitation_series()
        for change in ('source', 'edited'):
            altered = deepcopy(original)
            record = altered['rainfall_results']['100']
            if change == 'source':
                record['source_path'] = '/selected/CEDEX-T100.tif'
            else:
                record.update(edited_clip_path='/edited/CEDEX-T100.tif', edited_clip_sha256='e' * 64)
            self.widget.restore(altered)
            with self.subTest(change=change):
                current = self.dialog.rational_precipitation_input(100)
                current_series = self.dialog.rational_precipitation_series()
                self.assertEqual(current[2], lookup[2])
                self.assertEqual(current_series[2], series[2])
                self.assertNotEqual(current[1], lookup[1])
                self.assertNotEqual(current_series[1], series[1])

    def test_SNCZI_cannot_offer_precipitation_to_the_rational_calculator(self):
        query = replace(self.case.fixture.query, source_kind='caumax_raster', rational_context=None)
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=fixture.raster_snapshot()):
            dialog = self.case.make_dialog(query=query)
        self.seed(dialog=dialog)
        self.assertIsNone(dialog._rational_precipitation_state())
        self.assertIsNone(dialog.rational_precipitation_input(100))
        self.assertIsNone(dialog.rational_precipitation_series())
        self.assertNotIn('Pd(T100) media', dialog.basin_hydrology_widget.forward_label.text())
        self.assertIn('Pd(T100) media', self.widget.forward_label.text())


if __name__ == '__main__':
    unittest.main()
