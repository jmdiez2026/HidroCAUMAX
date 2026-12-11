"""The rational form keeps native values while all eight drag zones resize it."""
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip, uic
from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt, QUrl
from qgis.PyQt.QtGui import QFont, QMouseEvent, QTextDocument
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QWidget
from qgis.core import QgsApplication

from caumax_consulta.native_decimal import RationalDecimalPresentation
from caumax_consulta.native_dialog_resize import keep_rational_dialog_native, make_native_dialog_resizable
from caumax_consulta.rational_dialog_layout import make_rational_dialog_responsive
from caumax_consulta.rational_precipitation_link import HIDROMET_ESP_URL
from caumax_consulta.rational_value_styles import apply_rational_value_styles
from test_rational_dialog_layout import RationalMethodDialog, native_fixture


NATIVE_SOURCE = Path(os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE',
    str(Path(__file__).resolve().parents[2] / 'inputs/caumax/caumax')))
RESULT_CONTROLS = {'label_5', 'txtResultFlow', 'label_6', 'txtResultReturnPeriod',
                   'btnFrequencyLaw', 'btnFitInfo'}


def native_form():
    path = NATIVE_SOURCE / 'rationalmethoddialog.ui'
    if path.is_file():
        dialog = RationalMethodDialog()
        uic.loadUi(str(path), dialog)
    else:
        dialog = native_fixture()
    dialog.setFont(QFont('DejaVu Sans', 9))
    return dialog


def positions(dialog):
    result = {}
    for grid in dialog.findChildren(QGridLayout):
        for index in range(grid.count()):
            widget = grid.itemAt(index).widget()
            if widget is not None:
                result[widget.objectName()] = (grid.objectName(), grid.getItemPosition(index))
    return result


class RationalOriginalLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.original_font = self.app.font()
        self.app.setFont(QFont('DejaVu Sans', 9))
        self.screen = patch('caumax_consulta.native_dialog_resize._available_geometry',
                            return_value=QRect(0, 0, 1920, 1080))
        self.available = self.screen.start()
        self.addCleanup(self.screen.stop)
        self.dialog = native_form()
        self.dialog.show()
        self.flush()
        self.original_size = self.dialog.size()
        self.original_positions = positions(self.dialog)
        self.original_root = [self.dialog.layout().itemAt(index).widget()
                              or self.dialog.layout().itemAt(index).layout()
                              for index in range(self.dialog.layout().count())]
        self.styles = self.decimal = self.controller = None

    def tearDown(self):
        for controller in (self.styles, self.decimal, self.controller):
            if controller is not None:
                controller.dispose()
        self.dialog.close()
        sip.delete(self.dialog)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        self.app.setFont(self.original_font)

    def flush(self):
        for _ in range(5):
            self.app.processEvents()

    def prepare(self):
        make_native_dialog_resizable(self.dialog)
        self.controller = keep_rational_dialog_native(self.dialog)
        self.flush()

    def test_original_rows_and_recommended_values_are_preserved_inside_viewport(self):
        self.prepare()
        expected = dict(self.original_positions)
        grid, (row, column, rows, _columns) = expected['labelRainfall']
        intensity_row = expected['txtIntensity'][1][0] + int(expected['txtIntensity'][1][0] > row)
        expected = {name: (g, (r + int(g == grid and r > row)
                              + int(g == grid and r + int(r > row) > intensity_row), col, rs, cs))
                    for name, (g, (r, col, rs, cs)) in expected.items()}
        expected['labelRainfall'] = (grid, (row, column, rows, 2))
        for name, (g, (r, col, rs, cs)) in list(expected.items()):
            if g == grid and name.startswith('label') and col == 0 and name != 'label_20':
                expected[name] = (g, (r, col, rs, 2))
        expected['txtClimateChangeCcc'] = (grid, (row + 1, 2, 1, 1))
        self.assertEqual(self.dialog.txtClimateChangeCcc.text(), '0,00')
        self.assertEqual(positions(self.dialog)['txtComputedRainfall'][1][0], intensity_row + 1)
        packed = {widget.objectName() for _, _, items in self.controller.sections._packed_rows
                  for widget, _, _ in items}
        for name, old_position in expected.items():
            if name not in RESULT_CONTROLS | packed:
                self.assertEqual(positi