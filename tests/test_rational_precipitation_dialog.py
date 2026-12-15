"""Committed IC-5.2 Pd accessors on the real BasinDialog, with workers held."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import math
import unittest
from unittest.mock import patch

from osgeo import gdal
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QApplication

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

    def test_reference_controls_do_not_replace_external_input_or_reset_the_model(self):
        self.seed((32.76, 42.76, 50.52, 61., 77.79, 99.55))
        w = self.widget
        w._edit_rainfall({10: 25.})
        original = self.dialog.rational_precipitation_input(10.)
        series = self.dialog.rational_precipitation_series()
        self.assertEqual(original[2], 25.)
        self.assertEqual(series[2][10], 25.)
        w.period_spin.setValue(20.)
        w.precipitation_spin.setValue(31.57)
        for enabled in (False, True):
            w.extrapolate_check.setChecked(enabled)
            self.assertIn('58,45', w.forward_label.text())
            self.assertEqual(self.dialog.rational_precipitation_input(10.), original)
            self.assertEqual(self.dialog.rational_precipitation_series(), series)
        self.assertTrue(w.rainfall_table.item(2, 4).text().startswith('25,00'))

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

    def test_qp_rainfall_follows_pasted_means_and_interpolates_mco(self):
        records = self.seed((32.8, 42.8, 50.6, 61.07, 77.87, 99.67))
        basin = self.dialog.rational_frequency_widget
        pending = replace(self.dialog.query, flow=None, period=100, rational_context=None)
        basin.set_query(pending)
        self.assertIsNone(basin.frequency)
        self.assertFalse(basin.pending_table.isHidden())
        self.assertEqual(basin.pending_table.rowCount(), 6)
        self.assertEqual(basin.pending_table.columnCount(), 3)
        self.assertEqual(basin.pending_table.item(4, 2).text(), '')
        self.assertEqual(self.dialog.rational_precipitation_input(100)[2], 77.87)
        self.assertEqual(basin.pending_table.item(4, 1).text(), '—')
        flow = dict(period=100, flow=19.55, frequency=dict(
            flows=[6.04, 9.31, 11.86, 14.81, 19.55, 25.02], maximum_period=500,
            ordinary_flood=dict(period=3.5, flow=8.18)))
        query = replace(pending, flow=19.55, rational_context={'flow_result': flow})
        basin.set_query(query)
        view = basin.frequency
        table = view.table
        self.assertEqual(table.columnCount(), 3)
        self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(3)],
                         ['T\naños', 'Qp-CEDEX\n(m³/s)', 'Qp-Externo\n(m³/s)'])
        self.assertEqual([table.item(1, i).text() for i in range(3)],
                         ['3,5 (MCO)', '8,18', ''])
        self.assertAlmostEqual(self.dialog.rational_precipitation_input(3.5)[2], 38.91, places=2)
        rain = self.widget.rainfall_table
        self.assertEqual(rain.columnCount(), 5)
        self.assertEqual(rain.horizontalHeaderItem(4).text(), 'Pd-Externo (mm)')
        self.assertEqual(rain.item(0, 4).text(), '')
        rain.setCurrentCell(0, 4)
        clipboard = QApplication.clipboard()
        clipboard.setText('35,00\r\n42.50\r\n')
        changes = QSignalSpy(self.widget.changed)
        QTest.keyClick(rain, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(len(changes), 1)
        self.assertIs(view, basin.frequency)
        self.assertAlmostEqual(self.dialog.rational_precipitation_input(3.5)[2], 39.58, places=2)
        self.assertEqual(table.item(1, 2).text(), '')
        self.assertEqual(table.item(1, 2).background().color().name(), '#ffffff')
        self.assertEqual(table.item(1, 1).text(), '8,18')
        self.assertEqual(table.item(0, 1).text(), '6,04')
        self.assertEqual(table.item(0, 2).text(), '')
        with self.assertRaisesRegex(ValueError, 'Pd-Externo'):
            view.model.flow_at(2)
        for r, q, val in ((0, 0, '35,00'), (1, 2, '42,50'), (2, 3, '50,60')):
            self.assertEqual(table.item(q, 2).text(), '')
            self.assertEqual(table.needs_external_flow((2, 5, 10)[r]), r < 2)
            self.assertEqual(rain.item(r, 1).text(), ('32,80', '42,80', '50,60')[r])
            self.assertEqual(rain.item(r, 4).text(), val if r < 2 else '')
            self.assertEqual(rain.item(r, 4).background().color().name(), '#dceeff' if r < 2 else '#ffffff')
        self.assertEqual(self.dialog.rational_precipitation_series()[2][5], 42.5)
        self.assertEqual(self.dialog.rational_precipitation_input(2)[2], 35.)
        self.assertEqual(self.widget.snapshot()['rainfall_results'], records['rainfall_results'])
        # Same number, different provenance. The plot remains linked and keeps its selection.
        self.widget._edit_rainfall({100: 77.87})
        self.assertTrue(table.needs_external_flow(100))
        self.assertEqual(table.currentRow(), 5)
        self.widget._edit_rainfall({2: None, 5: None, 100: None})
        self.assertAlmostEqual(self.dialog.rational_precipitation_input(3.5)[2], 38.91, places=2)
        self.assertFalse(table.needs_external_flow(100))
        self.assertNotIn('rainfall_overrides', self.widget.snapshot())
        self.assertEqual(table.item(5, 2).background().color().name(), '#ffffff')
        self.assertEqual(rain.item(0, 4).text(), '')
        # A missing CEDEX layer must not be presented as an observed mean.
        self.seed((32.8, 42.8, None, 61.07, 77.87, 99.67))
        self.assertEqual(rain.item(2, 1).text(), '—')
        self.assertNotIn(10, self.dialog.rational_precipitation_series(partial=True)[2])
        self.widget._edit_rainfall({10: 50.6})
        self.assertEqual(rain.item(2, 4).text(), '50,60')
        self.assertEqual(self.dialog.rational_precipitation_series()[2][10], 50.6)

    def test_external_flow_is_effective_but_both_lookups_use_only_cedex_after_reopening(self):
        self.seed((32.8, 42.8, 50.6, 61.07, 77.87, 99.67))
        basin = self.dialog.rational_frequency_widget
        self.widget._edit_rainfall({25: 68.4, 100: 86.9})
        snapshot = dict(flows=[6.02, 9.29, 11.86, 17.1, 23.45, 24.99], maximum_period=500,
                        cedex_flows=[6.02, 9.29, 11.86, 14.81, 19.52, 24.99],
                        external_pd=[None, None, None, 68.4, 86.9, None],
                        ordinary_flood=dict(period=3.5, flow=8.24),
                        cedex_ordinary_flood=dict(period=3.5, flow=8.17))
        result = dict(period=100, flow=23.45, frequency=snapshot)
        query = replace(self.dialog.query, period=100, flow=23.45, rational_context={'flow_result': result})
        basin.set_query(query)
        view = basin.frequency
        table = view.table
        def row(index):
            return [table.item(index, i).text() for i in range(3)]
        self.assertEqual(row(1), ['3,5 (MCO)', '8,17', ''])
        self.assertEqual(row(5), ['100', '19,52', '23,45'])
        self.assertEqual(table.item(5, 2).background().color().name(), '#dceeff')
        self.assertEqual(table.item(6, 2).background().color().name(), '#ffffff')
        view.plot.hidden_series.add('external')
        view.estimate_forward(add=False)
        self.assertIn('19,52', view._forward_text)
        self.assertEqual(view.flow_spin.value(), 19.52)
        self.assertIn('Pd-Externa', view.reference_notice.text())
        view.estimate_inverse(add=False)
        self.assertIn('100 años', view.inverse_result.text())
        view.period_spin.setValue(50)
        view.estimate_forward()
        self.assertEqual(row(5)[0], '50')
        self.assertAlmostEqual(view.model.flow_at(50), (17.1 + 23.45) / 2)
        self.assertAlmostEqual(float(row(5)[1].replace(',', '.')), (14.81 + 19.52) / 2, delta=.0051)
        self.assertEqual(row(5)[2], '')
        self.assertEqual(row(6), ['100', '19,52', '23,45'])
        view.period_spin.setValue(100)
        self.widget._edit_rainfall({100: None})
        self.assertEqual(row(5), ['100', '19,52', ''])
        self.assertIn('19,52', view._forward_text)
        self.assertEqual(view.model.flow_at(25), 17.1)
        self.widget._edit_rainfall({100: 95.})
        self.assertEqual(row(5), ['100', '19,52', ''])
        self.assertIn('19,52', view._forward_text)
        with self.assertRaises(ValueError):
            view.model.flow_at(100)
        self.widget._edit_rainfall({100: 86.9})
        self.assertEqual(row(5), ['100', '19,52', '23,45'])
        self.assertEqual(view.model.flow_at(100), 23.45)
        self.widget._edit_rainfall({100: None, 25: None})
        self.assertEqual(view.model.ordinary_flood.flow, 8.17)
        self.assertEqual(view.model.flow_at(100), 19.52)
        self.assertEqual(view.plot._comparison['external'], ())
        self.assertTrue(view.reference_notice.isHidden())

    def test_only_external_T10_never_supplies_a_quantile_or_a_mixed_mco(self):
        basin = self.dialog.rational_frequency_widget
        self.widget._edit_rainfall({10: 60.})
        snapshot = dict(flows=[6.02, 9.29, 16.56, 14.81, 19.52, 24.99], maximum_period=500,
                        cedex_flows=[6.02, 9.29, 11.83, 14.81, 19.52, 24.99],
                        external_pd=[None, None, 60., None, None, None], accepted_ordinary=True,
                        ordinary_flood=dict(period=3.5, flow=9.15),
                        cedex_ordinary_flood=dict(period=3.5, flow=8.16738))
        result = dict(period=3.5, flow=9.15, frequency=snapshot)
        basin.set_query(replace(self.dialog.query, period=3.5, flow=9.15,
                                rational_context={'flow_result': result}))
        view = basin.frequency
        table = view.table
        self.assertEqual([table.item(1, i).text() for i in range(3)], ['3,5 (MCO)', '8,17', ''])
        self.assertIn('8,17', view._forward_text)
        self.assertEqual(view.flow_spin.value(), 8.17)
        self.assertIn('3,5 años (MCO)', view.inverse_result.text())
        self.assertIn('Qp-CEDEX', view.reference_notice.text())
        self.assertFalse(view.reference_notice.isHidden())
        for t, expected in ((4.5, 6.02 + 3.27 * math.log(4.5/2)/math.log(5/2)),
                            (6.5, 10.25), (7.5, 10.78), (10., 11.83)):
            view.period_spin.setValue(t)
            view.estimate_forward()
            row = table.currentRow()
            self.assertEqual(table.item(row, 1).text(), f'{expected:.2f}'.replace('.', ','))
            self.assertEqual(table.item(row, 2).text(), '16,56' if t == 10 else '')
            self.assertEqual(view.plot.selected_source, 'cedex')
        view.plot.hidden_series.add('cedex')
        view.flow_spin.setValue(16.56)
        view.estimate_inverse()
        expected = 25 * (100 / 25) ** ((16.56 - 14.81) / (19.52 - 14.81))
        self.assertAlmostEqual(view.plot.selected_period, expected)
        self.assertEqual(table.item(table.currentRow(), 2).text(), '')
        view.extrapolation_check.setChecked(True)
        view.period_spin.setValue(550)
        view.estimate_forward()
        self.assertEqual(table.item(table.currentRow(), 2).text(), '')
        self.assertEqual([(p.period, p.flow) for p in view.plot._comparison['external']], [(10, 16.56)])
        self.assertEqual(view.model.flow_at(10), 16.56)

    def test_no_external_mco_even_with_two_actual_external_endpoints_or_after_edits(self):
        self.widget._edit_rainfall({2: 34., 5: 55., 10: 60.})
        snapshot = dict(flows=[0., 12., 16.56, 14.81, 19.52, 24.99], maximum_period=500,
                        cedex_flows=[6.02, 9.29, 11.83, 14.81, 19.52, 24.99],
                        external_pd=[34., 55., 60., None, None, None],
                        ordinary_flood=dict(period=3.5, flow=9.15),
                        cedex_ordinary_flood=dict(period=3.5, flow=8.17))
        result = dict(period=10, flow=16.56, frequency=snapshot)
        basin = self.dialog.rational_frequency_widget
        basin.set_query(replace(self.dialog.query, period=10, flow=16.56,
                                rational_context={'flow_result': result}))
        view = basin.frequency
        for changes, periods in (({}, [2, 5, 10]), ({10: 62.}, [2, 5]), ({2: None}, [5]),
                                 ({2: 34., 5: 50.}, [2]), ({5: 55.}, [2, 5])):
            if changes:
                self.widget._edit_rainfall(changes)
            self.assertEqual(view.table.item(1, 1).text(), '8,17')
            self.assertEqual(view.table.item(1, 2).text(), '')
            series = {p.period: p.flow for p in view.plot._comparison['external']}
            self.assertEqual(sorted(series), periods)
            if 2 in series:
                self.assertEqual(series[2], 0.)
        view.select_period(3.5, True)
        view.period_spin.setValue(3.5)
        view.estimate_forward()
        self.assertIn('8,17', view._forward_text)
        self.assertEqual(view.plot.selected_source, 'cedex')

    def test_form_override_is_shared_with_rainfall_view_but_not_written_into_the_raster(self):
        basin = self.dialog.rational_frequency_widget
        flow = dict(period=100, flow=10., inputs={'txtRainfall': 88.25},
                    input_edits=['txtRainfall'], manual_rainfall=True)
        query = replace(self.dialog.query, period=100, flow=10., rational_context={'flow_result': flow})
        basin.set_query(query)
        table = self.widget.rainfall_table
        self.assertEqual(table.item(4, 1).text(), '80,76')
        self.assertEqual(table.item(4, 4).text(), '88,25')
        self.assertTrue(basin.frequency.table.needs_external_flow(100))
        self.assertEqual(self.widget.snapshot()['rainfall_results']['100']['mean_mm'], MEANS[4])
        basin.set_query(replace(query, rational_context={'flow_result': dict(flow, manual_rainfall=False)}))
        self.assertEqual(table.item(4, 4).text(), '88,25')
        self.assertEqual(table.item(4, 1).text(), '80,76')
        another = dict(flow, period=10, inputs={'txtRainfall': 47.8})
        basin.set_query(replace(query, period=10, rational_context={'flow_result': another}))
        self.assertEqual(table.item(2, 4).text(), '47,80')
        self.assertEqual(table.item(4, 4).text(), '88,25')
        self.assertEqual(self.dialog.rational_precipitation_series()[2][100], 88.25)
        self.assertEqual(self.dialog.rational_precipitation_series()[2][10], 47.8)
        self.assertTrue(basin.frequency.table.needs_external_flow(100))
        self.assertEqual(self.widget.snapshot()['rainfall_overrides'], {'10': 47.8, '100': 88.25})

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
                record.update(edited_clip_path=str(Path('edited/CEDEX-T100.tif').resolve()), edited_clip_sha256='e' * 64)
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
