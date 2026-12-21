"""HidroMET is portable with an IC-5.2 study. CEDEX remains its independent reference."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from qgis.PyQt.QtWidgets import QMainWindow

from caumax_consulta import portable_project, project_native_restore
from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.hidromet_rainfall import load_package, selected_pd
from caumax_consulta.rational_basin import rational_query_with_flow
from test_rational_dialog_layout import native_fixture
import test_rational_basin_dialog as dialogs


class HidrometProjectTests(unittest.TestCase):
    def setUp(self):
        self.fx = dialogs.RationalBasinDialogTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.addCleanup(self.fx.tearDown)
        self.folder = self.fx.fixture.folder
        self.window = QMainWindow()
        self.addCleanup(self.window.close)
        self.fx.iface.mainWindow = lambda: self.window
        self.native = native_fixture()
        self.native.basinCalc = None
        self.addCleanup(self.native.close)
        self.fx.dialog._placement_origin = self.native
        self.package = load_package(Path(__file__).parent / 'fixtures' / 'hidromet.hidromet')
        self.path = self.folder / 'Ensayo.hidrocuenca'
        empty_map = dict(version=1, crs='', rotation=0., extent=None, layers=[], groups=[])
        for name, result in (
                ('portable_project.results_directory', self.folder),
                ('portable_project.capture_map', empty_map),
                ('project_calculation_settings.capture_settings', {}),
                ('map_capture.capture_basin_map', {}),
                ('report_charts.capture_available_charts', [])):
            self.enterContext(patch('caumax_consulta.' + name, return_value=result))

    def state(self, choice='mean', manual=None, period=37.5):
        return dict(package=deepcopy(self.package), choice=choice, manual=manual, period=period)

    def save(self, state):
        self.native._hidrocaumax_hidromet = deepcopy(state)
        self.fx.dialog.save_project(self.path)
        return portable_project.unpack_project(self.path)

    def test_selected_distribution_manual_and_reference_survive_resave(self):
        source = self.fx.dialog.query.rational_context['native']['rainfall_mm']
        for choice in ('gumbel', 'sqrt_et_max', 'log_pearson_iii', 'mean', 'max', 'min', 'cedex'):
            with self.subTest(choice=choice):
                state = self.state(choice, period=100.)
                saved = self.save(state).saved
                self.assertEqual(saved.smoothing_state['hidromet'], state)
                self.assertEqual(saved.query.rational_context['native']['rainfall_mm'], source)
        state = self.state('max', manual=125.987654321)
        bundle = self.save(state)
        self.native._hidrocaumax_hidromet = None
        reopened = self.fx.make_dialog(bundle.saved, query=bundle.saved.query)
        bundle.restore_view(reopened)
        copy = self.folder / 'Copia.hidrocuenca'
        reopened.save_project(copy)
        self.assertEqual(portable_project.unpack_project(copy).saved.smoothing_state['hidromet'], state)

    def test_restoring_rational_dialog_keeps_period_and_pd_without_native_recalculation(self):
        state = self.state('sqrt_et_max', manual=168.912345678)
        self.fx.dialog.query = rational_query_with_flow(self.fx.dialog.query, None, state['period'])
        saved = self.save(state).saved
        native = self.native
        native._hidrocaumax_hidromet = None
        effects = Mock()
        native.txtRainfall.textChanged.connect(effects)
        native.comboReturnPeriod.currentTextChanged.connect(effects)
        plugin = SimpleNamespace(iface=self.fx.iface, _dialogs={}, _rational_layers=Mock(),
                                 _link_rational_resolution=Mock(), _forget=Mock())
        with patch.object(BasinDialog, '_setup_resolutions'):
            restored = project_native_restore._show_restored_basin(plugin, native, saved, 'rational')
        self.fx.dialogs.append(restored)
        plugin._rational_layers.calculate_restored_flow.assert_not_called()
        effects.assert_not_called()
        self.assertEqual(native.comboReturnPeriod.currentText(), '37.5')
        self.assertEqual(float(native.txtRainfall.text()), state['manual'])
        self.assertTrue(native.txtRainfall.hasBeenEdited)
        self.assertEqual(native._hidrocaumax_hidromet, state)
        self.assertEqual(restored.get_smoothing_state()['hidromet'], state)
        native._hidrocaumax_hidromet['choice'] = 'min'
        self.assertEqual(saved.smoothing_state['hidromet']['choice'], 'sqrt_et_max')

    def test_open_from_basin_then_cedex_and_legacy_clear_previous_import(self):
        state = self.state('log_pearson_iii')
        self.save(state)
        self.native._hidrocaumax_hidromet = None
        with patch.object(BasinDialog, '_setup_resolutions'):
            self.fx.dialog.load_project(self.path)
        self.assertEqual(float(self.native.txtRainfall.text()), selected_pd(state, state['period']))
        self.assertEqual(self.native._hidrocaumax_hidromet, state)
        self.assertEqual(self.native.comboReturnPeriod.currentText(), '37.5')
        cedex = self.state('cedex', period=100.)
        saved = self.save(cedex).saved
        self.assertFalse(project_native_restore._restore_native_snapshot(self.native, saved, 'rational'))
        self.assertEqual(float(self.native.txtRainfall.text()), saved.query.rational_context['native']['rainfall_mm']['100'])
        legacy = self.save(None).saved
        self.native._hidrocaumax_hidromet = state
        project_native_restore._restore_native_snapshot(self.native, legacy, 'rational')
        self.assertIsNone(self.native._hidrocaumax_hidromet)

    def test_ordinary_flood_keeps_the_station_import_inactive(self):
        state = self.state('max', manual=125.987654321, period=100.)
        series = dict(maximum_period=500, accepted_ordinary=True,
                      flows=[6.02, 9.29, 11.86, 14.81, 19.52, 24.99],
                      ordinary_flood=dict(period=3.5, flow=8.17))
        result = dict(flow=8.17, period=3.5, frequency=series)
        self.fx.dialog.query = rational_query_with_flow(self.fx.dialog.query, result)
        saved = self.save(state).saved
        self.native._hidrocaumax_hidromet = None
        self.assertFalse(project_native_restore._restore_native_snapshot(self.native, saved, 'rational'))
        self.assertTrue(self.native.chkOrdinaryMaxFlood.isChecked())
        self.assertEqual(self.native.txtResultReturnPeriod.text(), '3.5')
        self.assertEqual(self.native.txtRainfall.text(), '')
        self.assertEqual(self.native._hidrocaumax_hidromet, state)

    def test_change_restored_terrain_keeps_imported_or_manual_pd(self):
        for manual in (None, 156.327812):
            with self.subTest(manual=manual), patch('caumax_consulta.rational_course_marker.sync_course_marker'):
                state = self.state(manual=manual)
                saved = self.save(state).saved
                project_native_restore._restore_native_snapshot(self.native, saved, 'rational')
                binding = SimpleNamespace(dialog=self.native, intermediate_edits=None, decimal_presentation=None)
                display = SimpleNamespace(
                    query=saved.query, analysis=saved.analysis, rational_p0_input=lambda: ('grid', 'internal', 8.),
                    rational_torrentiality_input=lambda: None, update_rational_query=Mock(),
                    rational_precipitation_input=Mock(side_effect=AssertionError('unexpected CEDEX request')))
                for cell_size in (min(saved.analysis.cell_width, saved.analysis.cell_height), 5.):
                    terrain = ('grid', cell_size, 1.6, 2.1)
                    project_native_restore.refresh_restored_terrain(binding, display, terrain, self.fx.iface)
                display.update_rational_query.assert_called_once()
                query = display.update_rational_query.call_args.args[0]
                self.assertEqual(query.period, state['period'])
                self.assertEqual(float(self.native.txtRainfall.text()), selected_pd(state, state['period']))
                self.assertEqual(self.native.txtRainfall.hasBeenEdited, manual is not None)

    def test_return_to_cedex_after_reopening_and_back_to_a_different_fit(self):
        from caumax_consulta.rational_basin import capture_effective_inputs
        from caumax_consulta.rational_layers_bridge import RationalLayersBridge
        initial = self.state('mean', manual=125.987654321, period=100.)
        inputs = capture_effective_inputs(self.native)
        inputs['txtRainfall'] = initial['manual']
        accepted = dict(period=100., flow=22., inputs=inputs, manual_rainfall=True)
        self.fx.dialog.query = rational_query_with_flow(self.fx.dialog.query, accepted)
        saved = self.save(initial).saved
        reference = saved.query.rational_context['native']['rainfall_mm']['100']
        self.native._hidrocaumax_hidromet = None
        bridge = RationalLayersBridge(self.fx.iface)
        self.addCleanup(bridge.stop)
        bridge._attach(self.native)
        binding = bridge._bindings[id(self.native)]
        with patch.object(BasinDialog, '_setup_resolutions'):
            self.fx.dialog.load_project(self.path)
        bridge.register_basin_display(self.native, self.fx.dialog)
        self.assertEqual(binding.intermediate_edits.result.values['pd'], initial['manual'])
        self.assertFalse(binding.basin_ready)
        clicked = Mock()
        self.native.btnCalculateParameters.clicked.connect(clicked)
        for choice in ('cedex', 'max', 'cedex', 'gumbel'):
            state = self.state(choice, period=100.)
            expected = reference if choice == 'cedex' else selected_pd(state, 100.)
            bridge._hidromet_changed(binding, state)
            self.assertEqual(float(self.native.txtRainfall.text()), expected)
            self.assertFalse(self.native.txtRainfall.hasBeenEdited)
            self.assertNotIn('pd', binding.intermediate_edits.overrides)
            self.assertEqual(self.fx.dialog._storm_inputs['precipitation_mm'], expected)
            self.assertEqual(self.fx.dialog.query.rational_context['native']['rainfall_mm']['100'], reference)
            self.assertEqual(self.fx.dialog.get_smoothing_state()['hidromet'], state)
            if choice == 'cedex':
                binding.intermediate_edits._edited('pd', '65,43')
                self.assertEqual(float(self.native.txtRainfall.text()), 65.43)
                binding.intermediate_edits._edited('pd', '')
                self.assertEqual(float(self.native.txtRainfall.text()), reference)
        with patch('caumax_consulta.rational_manual_correctors.query_correctors',
                   return_value=({'ft': 1.07}, {}, {})) as correctors:
            self.native.comboReturnPeriod.setCurrentText('25')
            self.assertEqual(float(self.native.txtP0CorrectorReturnPeriod.text()), 1.07)
            expected = selected_pd(state, 25.)
            for text, value in (('51,27', 51.27), ('', expected)):
                binding.intermediate_edits._edited('pd', text)
                self.assertEqual(float(self.native.txtRainfall.text()), value)
                self.assertEqual(self.fx.dialog._storm_inputs['precipitation_mm'], value)
                self.assertEqual(self.fx.dialog.query.period, 25.)
                self.assertEqual(self.fx.dialog.query.flow, float(self.native.txtResultFlow.text()))
            correctors.assert_called_once()
            self.assertEqual(correctors.call_args.args[1], 25.)
            correctors.return_value = ({}, {}, {'ft': 'sin datos'})
            self.native.comboReturnPeriod.setCurrentText('37.5')
            self.assertEqual(self.native.txtP0CorrectorReturnPeriod.text(), '')
            self.assertEqual(self.native.txtResultFlow.text(), '')
            self.assertIsNone(self.fx.dialog.query.flow)
            self.native.comboReturnPeriod.setCurrentText('100')
            self.assertEqual(float(self.native.txtP0CorrectorReturnPeriod.text()),
                             inputs['txtP0CorrectorReturnPeriod'])
            self.assertEqual(correctors.call_count, 2)
        clicked.assert_not_called()

    def test_snczi_project_rejects_an_ic52_import(self):
        import test_session_store
        fx = test_session_store.SessionStoreTests()
        fx.setUp()
        self.addCleanup(fx.tearDown)
        with self.assertRaisesRegex(ValueError, 'HidroMET'):
            fx.save(state=dict(fx.state, hidromet=self.state()))

    def test_invalid_import_cannot_replace_the_previous_project(self):
        self.save(self.state())
        original = self.path.read_bytes()
        for change in (dict(period=1), dict(period=501), dict(choice='unknown'), dict(manual=True),
                       dict(manual=float('nan')), dict(manual=-1), dict(package={}), dict(unexpected=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(dict(self.state(), **change))
            self.assertEqual(self.path.read_bytes(), original)

    def test_import_metadata_cannot_attach_local_rasters(self):
        extra = self.folder / 'unrelated.tif'
        extra.write_bytes(b'Not a study layer')
        state = self.state()
        state['package']['station']['path'] = str(extra)
        saved = self.save(state).saved
        self.assertEqual(saved.smoothing_state['hidromet'], state)
        with ZipFile(self.path) as archive:
            self.assertFalse(any(name.endswith('/' + extra.name) for name in archive.namelist()))
