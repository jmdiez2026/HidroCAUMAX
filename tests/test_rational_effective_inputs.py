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

    def test_effective_inputs_roundtrip_without_changing_original_reference(self):
        with rational_fixture() as fixture:
            reference = deepcopy(fixture.query.rational_context)
            result = self.snapshot()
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
                field.textChanged.connect(