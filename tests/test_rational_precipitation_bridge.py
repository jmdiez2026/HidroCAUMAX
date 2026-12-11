"""Active-basin precipitation reaches native Q without changing its reference."""

import ast
from contextlib import contextmanager, redirect_stdout
from dataclasses import replace
from io import StringIO
import math
import os
from pathlib import Path
from types import MethodType, SimpleNamespace
import unittest

from qgis.PyQt.QtGui import QPalette, QTextDocument
from qgis.PyQt.QtWidgets import QLabel, QLineEdit

from caumax_consulta.rational_frequency import PERIODS, capture_frequency, frequency_from_query
import test_rational_morphology_auto as morphology_fixtures
import test_rational_frequency as frequency_fixtures


class RationalPrecipitationBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        morphology_fixtures.RationalMorphologyAutoTests.setUpClass()

    def setUp(self):
        self.fixture = morphology_fixtures.RationalMorphologyAutoTests()
        self.fixture.setUp()
        self.native, self.bridge = self.fixture.native, self.fixture.bridge
        self.binding, self.detail = self.fixture.binding, self.fixture.detail
        self.original = dict(zip(PERIODS, (40., 50., 60., 70., 88.05, 110.)))
        self.native.basinCalc.rain = self.original
        self.values = dict(self.original)
        self.source = 'rain-v1'
        self.fingerprint = 'basin-500'
        self.ready = True
        self.requested = []
        self.query_period = 100
        query = replace(self.detail.query, rational_context={
            'fingerprint': 'native-test', 'native': {'rainfall_mm': {
                str(p): value for p, value in self.original.items()}}})
        self.detail._native_query = self.detail.query = query
        self.detail.rational_precipitation_input = self.read_period
        self.detail.rational_precipitation_series = lambda: (
            (self.fingerprint, self.source, dict(self.values)) if self.ready else None)
        label = self.native.labelRainfall = QLabel('Precipitación (mm)', self.native.body)
        label.setObjectName('labelRainfall')
        self.native.body.layout().addWidget(label)
        self.binding.value_presentation.refresh_widgets()
        self.bridge.register_basin_display(self.native, self.detail)
        self.fixture.flush(70)
        self.assertEqual(self.fixture.stages, [])

    def tearDown(self):
        self.fixture.tearDown()

    def read_period(self, period):
        self.requested.append(period)
        return (self.fingerprint, self.source, self.values.get(period)) if self.ready else None

    def update(self):
        self.detail.basin_hydrology_widget.changed.emit()
        self.fixture.flush(70)

    def change_native_period_quietly(self, text, *, ordinary=False):
        combo = self.native.comboReturnPeriod
        old = combo.blockSignals(True)
        if combo.findText(text) < 0:
            combo.addItem(text)
        combo.setCurrentText(text)
        combo.blockSignals(old)
        checkbox = self.native.chkOrdinaryMaxFlood
        old = checkbox.blockSignals(True)
        checkbox.setChecked(ordinary)
        checkbox.blockSignals(old)
        self.binding.value_presentation._period_changed()

    def test_equal_original_is_blue_with_pale_cell_and_plain_black_cedex_annotation(self):
        field = self.native.txtRainfall
        editor = field.findChild(QLineEdit, 'hidrocaumax_decimal_txtRainfall')
        for widget in (field, editor):
            self.assertEqual(widget.palette().color(QPalette.Text).name(), '#003366')
            self.assertEqual(widget.palette().color(QPalette.Base).name(), '#eaf4ff')
            self.assertFalse(widget.font().bold())
        label = self.native.labelRainfall
        text = QTextDocument()
        text.setHtml(label.text())
        self.assertIn('Precipitación Pd-T (mm) [CEDEX]', text.toPlainText())
        annotation = text.find('[CEDEX]').charFormat()
        self.assertFalse(annotation.fontItalic())
        self.assertEqual(annotation.foreground().color().name(), '#000000')
        self.assertFalse(label.font().bold())
        self.assertFalse(field.hasBeenEdited)
        self.assertIs(self.native.basinCalc.rain, self.original)

    def test_source_edit_and_new_terrain_use_precise_native_period_mean_and_one_flow(self):
        source = Path(os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE', '')) / 'rationalmethoddialog.py'
        if not source.is_file():
            self.skipTest('Original CAUMAX source is needed for rainfallChanged')
        node = next(n for n in ast.parse(source.read_text(encoding='utf-8-sig')).body
                    if isinstance(n, ast.ClassDef) and n.name == 'RationalMethodDialog')
        slot = next(n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == 'rainfallChanged')
        namespace = {}
        exec(compile(ast.Module(body=[slot], type_ignores=[]), str(source), 'exec'), namespace)
        self.native.rainfallChanged = MethodType(namespace['rainfallChanged'], self.native)
        self.native.txtRainfall.textChanged.connect(self.native