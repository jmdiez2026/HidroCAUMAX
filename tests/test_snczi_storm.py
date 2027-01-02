"""SNCZI storms on the real basin dialog, with only worker scheduling held."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from osgeo import gdal
from qgis.PyQt.QtGui import QColor

import test_torrentiality_dialog as fixtures
from caumax_consulta.basin_hydrology import PERIODS, basin_fingerprint
from caumax_consulta.basin_hydrology_widget import estimate_precipitation_input
from caumax_consulta.session_store import load_session, save_session
from caumax_consulta.snczi_storm_controller import SNCZIStormController


MEANS = (12.3456789012345, 23.4567890123456, 34.5678901234567,
         45.6789012345678, 80.76123456789, 99.98765432109)


class SNCZIStormTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.TorrentialityDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.dialog = self.case.open_kind('snczi')
        self.case.complete_mean()
        self.widget = self.dialog.storm_blocks_widget
        self.hydrology = self.dialog.basin_hydrology_widget
        self.controller = self.dialog._snczi_storm_controller
        self.seed()

    def seed(self, means=MEANS, dialog=None):
        dialog = dialog or self.dialog
        # The raster/clip fixture has a flat DEM, hence no usable Tc. Supply a
        # known terrain-result specimen; this test targets data handoff, while
        # terrain formulae are covered by the morphology tests.
        if dialog.analysis.values.get('tc_h') is None:
            dialog.analysis = replace(dialog.analysis, values=dict(dialog.analysis.values,
                tc_h=.731234567890123, tc_10_85_h=.431234567890123))
        area = dialog.analysis.area_m2
        records = {str(period): dict(
            source_path=f'/CEDEX/Pd{period}.tif', mean_mm=mean,
            basin_area_m2=area, covered_area_m2=area,
            valid_area_m2=area if mean is not None else 0.,
            coverage_fraction=1., valid_fraction=1. if mean is not None else 0.,
            pixel_count=4, status='ok' if mean is not None else 'unavailable', notes=[])
            for period, mean in zip(PERIODS, means)}
        dialog.basin_hydrology_widget.set_result('rainfall', records)
        dialog.storm_blocks_widget.recalculate()
        return dialog.basin_hydrology_widget.snapshot()

    def refresh(self):
        self.dialog._refresh_snczi_storm_inputs()
        self.widget.recalculate()

    def test_real_dialog_uses_active_A_Tc_L_K_and_Pd_without_native_rational_fields(self):
        result = self.widget.result
        self.assertIsNotNone(result, self.widget.status_label.text())
        self.assertEqual(self.dialog.analysis_tabs.count(), 6)
        self.assertEqual(self.dialog.analysis_tabs.tabText(self.dialog.analysis_tab_ids.index(4)), 'Aguacero Bloques')
        self.assertEqual(result.inputs.area_km2, self.dialog.analysis.values['area_km2'])
        self.assertEqual(result.inputs.concentration_time_h, self.dialog.analysis.values['tc_h'])
        self.assertNotEqual(result.inputs.concentration_time_h,
                            self.dialog.analysis.values.get('tc_10_85_h'))
        self.assertEqual(result.inputs.torrentiality, self.case.controller.rational_input()[2])
        self.assertEqual(result.inputs.return_period, self.dialog.quantiles_widget.snapshot()['input_period'])
        self.assertEqual(result.inputs.precipitation_mm, MEANS[4])
        self.assertEqual(result.duration_minutes, result.inputs.concentration_time_h * 60)
        self.assertTrue(self.widget.export_button.isEnabled())
        self.assertNotIn('racional', self.widget.inputs_label.text().casefold())
        old_inputs = deepcopy(self.widget.inputs)
        self.dialog.set_rational_storm_inputs(dict(area_km2=900., precipitation_mm=999.,
            concentration_time_h=20., torrentiality=30., return_period=500.))
        self.assertEqual(self.widget.inputs, old_inputs)
        self.assertFalse(self.dialog._storm_native_bound)
        with (patch.object(self.dialog, 'rational_precipitation_input', side_effect=AssertionError('Native Pd')),
              patch.object(gdal, 'Open', side_effect=AssertionError('Read existing basin results only'))):
            self.refresh()
        self.assertEqual(self.widget.result.inputs.precipitation_mm, MEANS[4])

    def test_central_storm_places_larger_neighbour_before_peak(self):
        self.widget.block_count.setValue(6)
        self.widget.recalculate()
        result = self.widget.result
        self.assertEqual(result.peak_block_index, 4)
        self.assertEqual([block.increment_index for block in result.blocks], [6, 4, 2, 1, 3, 5])
        self.assertEqual(self.widget.block_table.item(3, 2).background().color(), QColor('#fff0cc'))

    def test_QT_period_drives_Pd_but_the_independent_rainfall_query_does_not_change_T(self):
        self.dialog.quantiles_widget.period_spin.setValue(35.)
        self.widget.recalculate()
        result = self.widget.result
        self.assertEqual(result.inputs.return_period, 35.)
        expected = estimate_precipitation_input(self.hydrology.snapshot(), 35.)['mean_mm']
        self.assertEqual(result.inputs.precipitation_mm, expected)
        self.assertNotEqual(expected, round(expected, 2))
        self.hydrology.period_spin.setValue(500.)
        self.hydrology.precipitation_spin.setValue(123.45)
        self.assertIs(self.widget.result, result)
        self.assertEqual(self.widget.inputs['return_period'], 35.)
        self.assertEqual(self.widget.inputs['precipitation_mm'], expected)
        with patch.object(self.dialog.quantiles_widget, 'snapshot', return_value=None):
            self.refresh()
            self.assertEqual(self.widget.inputs['return_period'], self.dialog.query.period)
        with patch.object(self.dialog.quantiles_widget, 'snapshot', return_value={'input_period': None}):
            self.refresh()
            self.assertIsNone(self.widget.result)
            self.assertIsNone(self.widget.inputs['return_period'])

    def test_Pd_edits_source_changes_and_K_commits_recalculate_and_update_portable_state(self):
        state = self.hydrology.snapshot()
        state['rainfall_results']['100'].update(mean_mm=81.1234567890123,
            edited_clip_path=str(self.case.folder / 'Pd100.tif'), edited_clip_sha256='e' * 64)
        self.hydrology.restore(state)
        self.widget.recalculate()
        self.assertEqual(self.widget.result.inputs.precipitation_mm, 81.1234567890123)
        state['rainfall_results']['100'].update(source_path='/new/Pd100.tif', mean_mm=82.98765432109)
        self.hydrology.restore(state)
        self.widget.recalculate()
        self.assertEqual(self.widget.result.inputs.precipitation_mm, 82.98765432109)
        changed = dict(self.case.controller._record, mean=11.123456789012)
        self.case.controller._commit(changed)
        self.widget.recalculate()
        self.assertEqual(self.widget.result.inputs.torrentiality, 11.123456789012)
        saved = self.dialog.get_smoothing_state()['storm_blocks']['inputs']
        self.assertEqual(saved, self.widget.inputs)
        self.assertEqual(saved['torrentiality'], changed['mean'])

    def test_pending_basin_Pd_and_K_clear_charts_then_release_only_committed_inputs(self):
        original = deepcopy(self.widget.inputs)
        changes = (('_surface_pending', True), ('_resolution_pending', True),
                   ('_surface_valid', False), ('_interpretations_valid', False),
                   ('_task', object()), ('_delineation_cleared', True))
        for name, value in changes:
            with self.subTest(pending=name), patch.object(self.dialog, name, value):
                self.refresh()
                self.assertIsNone(self.widget.result)
                self.assertFalse(self.widget.export_button.isEnabled())
            self.refresh()
            self.assertEqual(self.widget.inputs, original)
            self.assertIsNotNone(self.widget.result)
        for name, pending in (
                ('_basin_hydrology_controller', SimpleNamespace(busy=True, _task=SimpleNamespace(kind='rainfall'))),
                ('_pd_clip_task', object()),
                ('_clip_edit_task', SimpleNamespace(grid=SimpleNamespace(kind='pd'))),
                ('_clip_editor', SimpleNamespace(model=SimpleNamespace(grid=SimpleNamespace(kind='pd'))))):
            with self.subTest(pending=name), patch.object(self.dialog, name, pending):
                self.refresh()
                self.assertIsNone(self.widget.result)
                self.assertIsNone(self.widget.inputs['precipitation_mm'])
            self.refresh()
        with patch.object(self.case.controller, '_edit_task', object()):
            self.refresh()
            self.assertIsNone(self.widget.result)
            self.assertIsNone(self.widget.inputs['torrentiality'])
        self.refresh()
        self.assertIsNotNone(self.widget.result)
        with patch.object(self.dialog, '_basin_hydrology_controller',
                          SimpleNamespace(busy=True, _task=SimpleNamespace(kind='p0'))):
            self.refresh()
            self.assertIsNotNone(self.widget.result)
        self.dialog._block_storm_inputs('Actualización externa pendiente.')
        self.assertIsNone(self.widget.result)
        self.refresh()  # Identical data must still release an external guard.
        self.assertIsNotNone(self.widget.result)

    def test_MDT_change_rejects_old_Pd_and_K_fingerprints_until_both_are_ready(self):
        old_state = self.hydrology.snapshot()
        old_k = self.case.controller.rational_input()
        self.case.change_resolution(5)
        self.assertIsNone(self.widget.result)
        self.assertNotEqual(basin_fingerprint(self.dialog.analysis), old_state['basin_fingerprint'])
        self.case.complete_mean()
        self.assertIsNone(self.widget.result)
        self.seed(tuple(value + 3.14159265358979 for value in MEANS))
        self.assertIsNotNone(self.widget.result)
        self.assertEqual(self.widget.result.inputs.area_km2, self.dialog.analysis.values['area_km2'])
        with patch.object(self.hydrology, 'snapshot', return_value=old_state):
            self.refresh()
            self.assertIsNone(self.widget.result)
            self.assertIsNone(self.widget.inputs['precipitation_mm'])
        with patch.object(self.case.controller, 'rational_input', return_value=old_k):
            self.refresh()
            self.assertIsNone(self.widget.result)
            self.assertIsNone(self.widget.inputs['torrentiality'])
        self.refresh()
        self.assertIsNotNone(self.widget.result)

    def test_saved_stale_storm_inputs_are_rebuilt_from_the_restored_SNCZI_analyses(self):
        self.dialog.quantiles_widget.period_spin.setValue(35.)
        self.widget.recalculate()
        expected = deepcopy(self.widget.inputs)
        self.widget.duration_mode_combo.setCurrentIndex(1)
        self.widget.duration_hours.setValue(1.25)
        state = self.dialog.get_smoothing_state()
        state['storm_blocks']['inputs'] = dict(area_km2=900., precipitation_mm=999.,
            concentration_time_h=20., torrentiality=30., return_period=500.)
        path = self.case.folder / 'snczi-storm.caumax.json'
        save_session(path, self.dialog.analysis, self.dialog.query, state)
        saved = load_session(path)
        restored = self.case.case.make_dialog(saved, query=saved.query)
        restored._auto_hydrology_timer.stop()
        restored._refresh_snczi_storm_inputs()
        restored.storm_blocks_widget.recalculate()
        self.assertEqual(restored.storm_blocks_widget.inputs, expected)
        self.assertEqual(restored.storm_blocks_widget.result.duration_minutes, 75.)
        self.assertEqual(restored.storm_blocks_widget.result.inputs.precipitation_mm, expected['precipitation_mm'])
        self.assertEqual(restored.get_smoothing_state()['storm_blocks']['inputs'], expected)
        # Rebuilding a storm is not a map edit: retain the historical PNG when
        # its terrain rasters are unavailable in an offline saved consultation.
        restored._restored = True
        changed = restored.basin_hydrology_widget.snapshot()
        changed['rainfall_results']['100']['mean_mm'] += 1.
        restored.basin_hydrology_widget.restore(changed)
        restored.storm_blocks_widget.recalculate()
        self.assertNotEqual(restored.storm_blocks_widget.inputs['precipitation_mm'],
                            expected['precipitation_mm'])
        self.assertTrue(restored._restored)

    def test_missing_Pd_no_data_or_failed_K_never_reuses_previous_curves(self):
        self.seed((None,) * 6)
        self.assertIsNone(self.widget.result)
        self.assertIn('Lluvias Máximas', self.widget.status_label.text())
        self.seed()
        with patch.object(self.case.controller, 'rational_input', return_value=None):
            self.refresh()
            self.assertIsNone(self.widget.result)
            self.assertFalse(self.widget.export_button.isEnabled())
        self.refresh()
        self.assertIsNotNone(self.widget.result)

    def test_construction_has_no_side_effect_and_dispose_disconnects_K_publications(self):
        publish = Mock()
        extra = SNCZIStormController(self.dialog, publish)
        publish.assert_not_called()
        extra.refresh()
        self.assertEqual(publish.call_count, 1)
        extra.dispose()
        extra.dispose()
        self.dialog.torrentiality_changed.emit()
        extra.refresh()
        self.assertEqual(publish.call_count, 1)


if __name__ == '__main__':
    unittest.main()
