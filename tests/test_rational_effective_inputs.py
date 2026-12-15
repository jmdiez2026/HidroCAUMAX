"""Persist actual rational inputs separately from the native basin reference."""

from copy import deepcopy
import os
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent
from qgis.PyQt.QtGui import QPalette, QTextDocument
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import QgsApplication

from caumax_consulta import project_native_restore, rational_basin, session_store
from caumax_consulta.rational_layers_bridge import RationalLayersBridge
from caumax_consulta.terrain import analyze_basin
from test_rational_basin import rational_fixture
import test_rational_basin_dialog as basin_dialog_fixture
from test_rational_dialog_layout import native_fixture


class RationalEffectiveInputsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.native = native_fixture()
        self.native.basinCalc = None
        self.native.rubberBand = None
        self.addCleanup(self.dispose_native)

    def dispose_native(self):
        if not sip.isdeleted(self.native):
            self.native.close()
            sip.delete(self.native)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def snapshot(self):
        # These are accepted native field values, not rounded table captions.
        self.native.txtArea.setText('18.50123456789123')
        self.native.txtConcentrationTime.setText('4.11123456789123')
        self.native.txtI1Id.setText('7.81234567891234')
        self.native.txtP0.setText('20.81123456789123')
        edited = ('txtArea', 'txtConcentrationTime', 'txtI1Id', 'txtP0')
        for name in edited:
            getattr(self.native, name).hasBeenEdited = True
        return dict(flow=17.25, period=100.,
                    inputs=rational_basin.capture_effective_inputs(self.native),
                    input_edits=rational_basin.capture_effective_input_edits(self.native),
                    corrected_p0_reference=17.12345678901234)

    def test_capture_keeps_precision_and_represents_non_applicable_fields(self):
        self.native.txtIntensity.clear()
        self.native.txtCFactor.clear()
        result = self.snapshot()
        inputs = result['inputs']
        self.assertEqual(set(inputs), set(rational_basin.EFFECTIVE_INPUT_FIELDS))
        self.assertEqual(inputs['txtArea'], 18.50123456789123)
        self.assertEqual(inputs['txtConcentrationTime'], 4.11123456789123)
        self.assertEqual(inputs['txtI1Id'], 7.81234567891234)
        self.assertEqual(inputs['txtP0'], 20.81123456789123)
        self.assertIsNone(inputs['txtIntensity'])
        self.assertIsNone(inputs['txtCFactor'])
        self.assertEqual(result['input_edits'], ['txtArea', 'txtConcentrationTime', 'txtI1Id', 'txtP0'])
        self.native.txtUniformity.setText('nan')
        self.assertIsNone(rational_basin.capture_effective_inputs(self.native))
        self.assertIsNone(rational_basin.capture_effective_inputs(SimpleNamespace()))

    def test_manual_rainfall_is_optional_boolean_and_requires_effective_inputs(self):
        result = self.snapshot()
        self.assertNotIn('manual_rainfall', rational_basin._validate_flow_result(result))
        for flag in (True, False):
            saved = dict(result, manual_rainfall=flag)
            self.assertEqual(rational_basin._validate_flow_result(saved), saved)
        for flag in (None, 0, 1, 'false'):
            with self.assertRaises(ValueError):
                rational_basin._validate_flow_result(dict(result, manual_rainfall=flag))
        with self.assertRaises(ValueError):
            rational_basin._validate_flow_result(dict(flow=1., period=100., manual_rainfall=True))

    def test_effective_inputs_roundtrip_without_changing_original_reference(self):
        with rational_fixture() as fixture:
            reference = deepcopy(fixture.query.rational_context)
            result = self.snapshot()
            result['frequency'] = dict(
                maximum_period=500, flows=[1., 3., 5., 8., 17.25, 30.],
                cedex_flows=[1., 3., 5., 7., 15., 30.],
                external_pd=[None, None, None, 68.4, 86.9, None],
                ordinary_flood=dict(period=3.5, flow=2.1),
                cedex_ordinary_flood=dict(period=3.5, flow=1.99))
            for field, invalid in [('cedex_flows', [1., 2.]), ('external_pd', [None] * 5 + [-1.]),
                                   ('cedex_ordinary_flood', dict(period=3.5, flow=float('inf')))]:
                broken = deepcopy(result)
                broken['frequency'][field] = invalid
                with self.assertRaises(ValueError):
                    rational_basin._validate_flow_result(broken)
            query = rational_basin.rational_query_with_flow(fixture.query, result)
            target = fixture.folder / 'effective-inputs.caumax.json'
            session_store.save_session(target, fixture.analysis, query,
                                       dict(original_checked=True, smooth_checked=False, degree=3))
            with patch('osgeo.gdal.Open', side_effect=AssertionError('Offline input restore read a raster')):
                saved = session_store.load_session(target)
            self.assertEqual(saved.query.rational_context['flow_result'], result)
            for name in reference.keys() - {'flow_result', 'flow_status'}:
                self.assertEqual(saved.query.rational_context[name], reference[name], name)
            self.assertEqual(saved.query.rational_context['native']['area_m2'], 12250000.)
            self.assertEqual(saved.query.rational_context['native']['tc_h'], 2.5)
            self.assertEqual(saved.analysis.values, fixture.analysis.values)
            self.assertEqual(saved.query.directions_path, fixture.query.directions_path)
            self.assertEqual(saved.query.dem_path, fixture.query.dem_path)

            # A fresh native form must display the historical inputs, without
            # pretending that its original BasinCalculator has been rebuilt.
            writes, calculations = [], []
            for name in rational_basin.EFFECTIVE_INPUT_FIELDS:
                field = getattr(self.native, name)
                field.textChanged.connect(lambda value, name=name: writes.append((name, value)))
            highlighted = ('label_2', 'label_7', 'label_14', 'label_19',
                           'txtArea', 'txtConcentrationTime', 'txtI1Id', 'txtP0',
                           'label_21', 'txtCorrectedP0')
            styled = set(highlighted) | set(rational_basin.EFFECTIVE_INPUT_FIELDS) | {'label_17', 'label_20'}
            for name in styled:
                widget = getattr(self.native, name)
                font = widget.font()
                font.setBold(True)
                widget.setFont(font)
                widget.setStyleSheet('font-weight: bold; border: 0;')
            self.native.btnCalculate.clicked.connect(lambda: calculations.append(True))
            project_native_restore._restore_native_snapshot(self.native, saved, 'rational')
            for name, value in result['inputs'].items():
                field = getattr(self.native, name)
                self.assertEqual(float(field.text()) if field.text() else None, value, name)
                self.assertEqual(field.hasBeenEdited, name in result['input_edits'])
            self.assertEqual(writes, [])
            self.assertEqual(calculations, [])
            self.assertIsNone(self.native.basinCalc)
            self.assertFalse(self.native.btnCalculate.isEnabled())
            self.assertFalse(self.native.btnReport.isEnabled())
            for name in highlighted:
                widget = getattr(self.native, name)
                widget.ensurePolished()
                role = QPalette.WindowText if name.startswith('label_') else QPalette.Text
                self.assertEqual(widget.palette().color(role).name(), '#000000', name)
                self.assertEqual(widget.font().bold(), name == 'txtArea', name)
            bold_values = {'txtArea', 'txtIntensity', 'txtCFactor', 'txtUniformity'}
            for name in styled:
                widget = getattr(self.native, name)
                widget.ensurePolished()
                self.assertEqual(widget.font().bold(), name in bold_values, name)
            self.assertIn('por Región: βm (adim.)', self.native.label_20.text())
            self.assertIn('Kt (adim.)', self.native.label_17.text())
            self.assertEqual(self.native.txtP0Corrector.palette().color(QPalette.Text).name(), '#000000')
            self.assertEqual(self.native.txtArea.property('HidroCAUMAX/morphology_display_decimals'), 2)
            self.assertEqual(self.native.txtI1Id.property('HidroCAUMAX/torrentiality_display_decimals'), 2)

    def test_corrected_p0_restores_reference_with_black_values(self):
        result = self.snapshot()
        value = result['inputs']['txtCorrectedP0']
        for reference in (value, None, value + 1.):
            with self.subTest(reference=reference):
                result['corrected_p0_reference'] = reference
                project_native_restore._restore_effective_inputs(self.native, result)
                self.native.txtCorrectedP0.ensurePolished()
                self.native.label_21.ensurePolished()
                color = self.native.txtCorrectedP0.palette().color(QPalette.Text)
                self.assertEqual(color.name(), '#000000')
                presentation = self.native._hidrocaumax_rational_value_styles
                self.assertEqual(presentation.corrected_p0_reference, reference)
                self.assertEqual(self.native.label_21.palette().color(QPalette.WindowText).name(), '#000000')
        # Older JSON has no original corrected-P0 value; do not infer one from
        # the edited P0/correctors or invent a recalculation while restoring.
        del result['corrected_p0_reference']
        project_native_restore._restore_effective_inputs(self.native, result)
        self.native.txtCorrectedP0.ensurePolished()
        self.assertIsNone(self.native._hidrocaumax_rational_value_styles.corrected_p0_reference)

    def test_snapshot_without_optional_edit_flags_keeps_changed_values_black(self):
        result = self.snapshot()
        del result['input_edits']
        reference = dict(txtArea=12.25, txtConcentrationTime=2.5, txtI1Id=9., txtP0=18.)
        project_native_restore._restore_effective_inputs(self.native, result, reference)
        for field, label in (('txtArea', 'label_2'), ('txtConcentrationTime', 'label_7'),
                             ('txtI1Id', 'label_14'), ('txtP0', 'label_19')):
            caption = getattr(self.native, label)
            caption.ensurePolished()
            self.assertEqual(caption.palette().color(QPalette.WindowText).name(), '#000000')
            value = getattr(self.native, field)
            value.ensurePolished()
            self.assertEqual(value.palette().color(QPalette.Text).name(), '#000000')
            self.assertFalse(value.hasBeenEdited)

    def test_saved_rainfall_stays_black_with_its_official_reference_and_background(self):
        with rational_fixture() as fixture:
            original_reference = deepcopy(fixture.query.rational_context['native'])
            writes, calculations = [], []
            self.native.txtRainfall.textChanged.connect(writes.append)
            self.native.btnCalculate.clicked.connect(lambda: calculations.append(True))
            cases = ((100., 80.), (100., 81.123456789), (25., 70.), (12.5, None))
            for period, rainfall in cases:
                with self.subTest(period=period, rainfall=rainfall):
                    result = self.snapshot()
                    result['period'] = period
                    result['inputs']['txtRainfall'] = rainfall
                    # Preserve the edit flag while standardizing the displayed color.
                    if 'txtRainfall' not in result['input_edits']:
                        result['input_edits'].append('txtRainfall')
                    if rainfall is None:
                        for name in ('txtCorrectedRainfall', 'txtIntensity', 'txtCFactor',
                                     'txtP0CorrectorReturnPeriod', 'txtCorrectedP0'):
                            result['inputs'][name] = None
                    query = rational_basin.rational_query_with_flow(fixture.query, result)
                    project_native_restore._restore_native_snapshot(
                        self.native, SimpleNamespace(query=query), 'rational')
                    self.native.txtRainfall.ensurePolished()
                    self.assertEqual(self.native.txtRainfall.palette().color(QPalette.Text).name(), '#000000')
                    self.assertEqual(self.native.txtRainfall.palette().color(QPalette.Base).name(), '#eaf4ff')
                    self.assertEqual(float(self.native.txtRainfall.text()) if self.native.txtRainfall.text()
                                     else None, rainfall)
                    self.assertEqual(query.rational_context['native'], original_reference)
                    self.assertFalse(self.native.btnCalculate.isEnabled())
            self.assertEqual(writes, [])
            self.assertEqual(calculations, [])
            rich = QTextDocument()
            rich.setHtml(self.native.labelRainfall.text())
            self.assertEqual(rich.toPlainText().count('[CEDEX]'), 1)
            suffixes = []
            block = rich.begin()
            while block.isValid():
                item = block.begin()
                while not item.atEnd():
                    fragment = item.fragment()
                    if '[CEDEX] Serie histórica' in fragment.text():
                        suffixes.append(fragment.charFormat())
                    item += 1
                block = block.next()
            self.assertEqual(len(suffixes), 1)
            self.assertFalse(suffixes[0].fontItalic())
            self.assertEqual(suffixes[0].foreground().color().name(), '#000000')

            # Legacy, pre-input snapshots at a nonstandard T cannot inherit
            # the previous period's precipitation already shown in the form.
            legacy = rational_basin.rational_query_with_flow(fixture.query, dict(flow=17.25, period=12.5))
            self.native.txtRainfall.blockSignals(True)
            self.native.txtRainfall.setText('999')
            self.native.txtRainfall.blockSignals(False)
            project_native_restore._restore_native_snapshot(self.native, SimpleNamespace(query=legacy), 'rational')
            self.assertEqual(self.native.txtRainfall.text(), '')

    def test_optional_schema_rejects_malformed_numbers_names_and_edit_flags(self):
        with rational_fixture() as fixture:
            original = self.snapshot()
            invalid = []
            for name, value in (('txtArea', 0), ('txtArea', 51),
                                ('txtConcentrationTime', -1), ('txtI1Id', float('nan')),
                                ('txtP0', True), ('txtUniformity', None)):
                item = deepcopy(original)
                item['inputs'][name] = value
                invalid.append(item)
            missing = deepcopy(original)
            missing['inputs'].pop('txtI1Id')
            invalid.append(missing)
            unknown = deepcopy(original)
            unknown['inputs']['arbitraryWidget'] = 1.
            invalid.append(unknown)
            for edits in (['txtArea', 'txtArea'], ['arbitraryWidget'], 'txtArea', [True]):
                item = deepcopy(original)
                item['input_edits'] = edits
                invalid.append(item)
            invalid.append(dict(flow=17.25, period=100., input_edits=['txtArea']))
            invalid.append(dict(flow=17.25, period=100., corrected_p0_reference=1.))
            for value in (True, '17.25', -1., float('nan'), float('inf')):
                item = deepcopy(original)
                item['corrected_p0_reference'] = value
                invalid.append(item)
            for value in (0, 1, None, 'true', [], {}):
                item = deepcopy(original)
                item['frequency'] = dict(flows=[None] * 6, maximum_period=500,
                                         accepted_ordinary=value)
                invalid.append(item)
            for result in invalid:
                with self.subTest(result=result), self.assertRaises(ValueError):
                    rational_basin.rational_query_with_flow(fixture.query, result)
            legacy = rational_basin.rational_query_with_flow(fixture.query, dict(flow=17.25, period=100.))
            self.assertNotIn('inputs', rational_basin.validate_rational_context(
                legacy.rational_context)['flow_result'])

    def test_ordinary_mode_roundtrip_restores_checkbox_silently_and_legacy_defaults_false(self):
        with rational_fixture() as fixture:
            reference = deepcopy(fixture.query.rational_context['native'])
            signals, calculations = [], []
            self.native.chkOrdinaryMaxFlood.toggled.connect(signals.append)
            self.native.btnCalculate.clicked.connect(lambda: calculations.append(True))
            for mode in (True, False, None):
                with self.subTest(mode=mode):
                    result = self.snapshot()
                    result['period'] = 3.5
                    result['frequency'] = dict(
                        flows=[10., 20., 30., 40., 50., 60.], maximum_period=500,
                        ordinary_flood=dict(period=3.5, flow=17.25))
                    if mode is not None:
                        result['frequency']['accepted_ordinary'] = mode
                    for name in ('txtRainfall', 'txtCorrectedRainfall', 'txtIntensity', 'txtCFactor',
                                 'txtP0CorrectorReturnPeriod', 'txtCorrectedP0'):
                        result['inputs'][name] = None
                    query = rational_basin.rational_query_with_flow(fixture.query, result)
                    target = fixture.folder / 'ordinary-mode.caumax.json'
                    session_store.save_session(target, fixture.analysis, query,
                                               dict(original_checked=True, smooth_checked=False, degree=3))
                    saved = session_store.load_session(target)
                    self.assertEqual(saved.query.rational_context['flow_result'], result)
                    project_native_restore._restore_native_snapshot(self.native, saved, 'rational')
                    self.assertEqual(self.native.chkOrdinaryMaxFlood.isChecked(), mode is True)
                    self.assertEqual(saved.query.rational_context['native'], reference)
                    for name, value in result['inputs'].items():
                        field = getattr(self.native, name)
                        self.assertEqual(float(field.text()) if field.text() else None, value, name)
                        self.assertEqual(field.hasBeenEdited, name in result['input_edits'])
                    self.assertFalse(self.native.btnCalculate.isEnabled())
            self.assertEqual(signals, [])
            self.assertEqual(calculations, [])

    def test_fine_saved_form_retains_effective_inputs_after_registration_callbacks(self):
        # Real GDAL terrain + session serialization + BasinDialog restoration +
        # native bridge registration. No fabricated native basin calculation.
        case = basin_dialog_fixture.RationalBasinDialogTests()
        case.setUp()
        window, bridge = QMainWindow(), None
        try:
            fine = case.fine_variant(5)
            # A shallow, positive slope keeps Tc above the model's 0.25 h
            # availability floor in this small synthetic 9x9 grid.
            dem = gdal.Open(fine['query'].dem_path, gdal.GA_Update)
            dem.GetRasterBand(1).WriteArray((case.fixture.calc.mdt - 100) * 1e-7)
            dem = None
            analysis = analyze_basin(fine['query'].directions_path, fine['query'].dem_path,
                                     fine['query'].x, fine['query'].y)
            self.assertIsNotNone(analysis.values['tc_h'])
            result = self.snapshot()
            result['inputs']['txtArea'] = analysis.values['area_km2']
            result['inputs']['txtConcentrationTime'] = analysis.values['tc_h']
            query = rational_basin.rational_query_with_flow(fine['query'], result)
            path = case.fixture.folder / 'fine-effective-inputs.caumax.json'
            session_store.save_session(path, analysis, query,
                                       dict(original_checked=True, smooth_checked=False, degree=3))
            saved = session_store.load_session(path)
            native_module = ModuleType('caumax.rationalmethoddialog')
            layers = ModuleType('caumax.layers')
            layers.MDT, layers.FLOWDIRS = 'MDT', 'FLOWDIRS'
            layers.getLayerPath = lambda key: str(case.fixture.paths[key])
            iface = SimpleNamespace(mainWindow=lambda: window, mapCanvas=lambda: case.canvas)
            with patch.dict(sys.modules, {'caumax.rationalmethoddialog': native_module,
                                           'caumax.layers': layers}):
                self.native.show()
                bridge = RationalLayersBridge(iface)
                bridge._running = True
                bridge._attach(self.native)
                project_native_restore._restore_native_snapshot(self.native, saved, 'rational')
                display = case.make_dialog(saved=saved, query=saved.query)
                display._native_query = saved.query
                bridge.register_basin_display(self.native, display)
                bridge.set_active_basin_resolution(self.native, '5')
                clicked = Mock()
                self.native.btnCalculate.clicked.connect(clicked)
                QTest.qWait(450)
                for _ in range(5):
                    self.app.processEvents()
                binding = bridge._bindings[id(self.native)]
                self.assertFalse(binding.basin_ready)
                self.assertFalse(self.native.btnCalculate.isEnabled())
                clicked.assert_not_called()
                self.assertIsNotNone(display.rational_morphology_input())
                for name, value in result['inputs'].items():
                    text = getattr(self.native, name).text()
                    self.assertEqual(float(text) if text else None, value, name)
                self.assertEqual(float(self.native.txtResultFlow.text()), 17.25)
                presentation = self.native._hidrocaumax_rational_value_styles
                self.assertEqual(presentation.corrected_p0_reference,
                                 result['corrected_p0_reference'])
                for name in ('txtArea', 'txtIntensity', 'txtCFactor', 'txtUniformity'):
                    getattr(self.native, name).ensurePolished()
                    self.assertTrue(getattr(self.native, name).font().bold(), name)
                self.assertNotEqual(float(self.native.txtArea.text()),
                                    saved.query.rational_context['native']['area_m2'] / 1e6)
                self.assertNotEqual(float(self.native.txtConcentrationTime.text()),
                                    saved.query.rational_context['native']['tc_h'])
                # Switching the restored display must not call any native
                # calculation or reuse the 5 m result. A repeated notification
                # for the same grid must leave a later edit untouched.
                fingerprint = display.rational_morphology_input()[0]
                with (patch.object(display, 'rational_morphology_input',
                                   return_value=(fingerprint, 25., 12.575625, 3.73)),
                      patch.object(display, 'rational_precipitation_input',
                                   return_value=(fingerprint, 'cedex', 77.89)),
                      patch.object(display, 'rational_p0_input',
                                   return_value=(fingerprint, 'miteco500', 20.25)),
                      patch.object(display, 'rational_torrentiality_input',
                                   return_value=(fingerprint, 'k', 10.))):
                    bridge.set_active_basin_resolution(self.native, '25')
                    QTest.qWait(120)
                    self.assertEqual(float(self.native.txtArea.text()), 12.575625)
                    self.assertEqual(float(self.native.txtConcentrationTime.text()), 3.73)
                    self.assertEqual(float(self.native.txtRainfall.text()), 77.89)
                    self.assertEqual(float(self.native.txtP0.text()), 20.25)
                    self.assertAlmostEqual(float(self.native.txtCorrectedRainfall.text()),
                                           77.89 * float(self.native.txtRainfallCorrection.text()))
                    self.assertNotEqual(display.query.flow, 17.25)
                    self.assertEqual(display.query.flow, float(self.native.txtResultFlow.text()))
                    self.assertFalse(binding.basin_ready)
                    self.assertFalse(self.native.btnCalculate.isEnabled())
                    clicked.assert_not_called()
                    self.native.txtArea.setText('13.10')
                    bridge.set_active_basin_resolution(self.native, '25')
                    QTest.qWait(80)
                    self.assertEqual(float(self.native.txtArea.text()), 13.10)
                bridge.set_active_basin_resolution(self.native, '5')
                QTest.qWait(120)
                self.assertEqual(float(self.native.txtResultFlow.text()), 17.25)
                self.assertEqual(display.query.rational_context['flow_result'], result)
                self.assertFalse(self.native.btnCalculate.isEnabled())
                clicked.assert_not_called()
        finally:
            if bridge is not None:
                bridge.stop()
            case.tearDown()
            case.doCleanups()
            window.close()
            sip.delete(window)


if __name__ == '__main__':
    unittest.main()
