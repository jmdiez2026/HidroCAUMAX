"""The native rational form keeps CAUMAX's original rows and fixed geometry."""
import os
from pathlib import Path
import unittest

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

    def test_original_rows_and_recommended_values_are_preserved_without_added_scroll(self):
        self.prepare()
        expected = dict(self.original_positions)
        grid, (row, column, rows, _columns) = expected['labelRainfall']
        expected['labelRainfall'] = (grid, (row, column, rows, 2))
        self.assertEqual(positions(self.dialog), expected)
        actual_root = [self.dialog.layout().itemAt(index).widget()
                       or self.dialog.layout().itemAt(index).layout()
                       for index in range(self.dialog.layout().count())]
        self.assertEqual(actual_root, self.original_root)
        self.assertEqual(expected['btnRecommendedValues'][1][0], expected['txtP0Corrector'][1][0])
        self.assertEqual(expected['txtRainfall'][1][1], 2)
        self.assertFalse(self.dialog.findChildren(QScrollArea))
        self.assertIsNone(getattr(self.dialog, '_hidrocaumax_rational_layout', None))
        self.assertIsNone(getattr(self.dialog, '_hidrocaumax_edge_resize', None))

    def test_four_edges_and_four_corners_cannot_resize_the_original_window(self):
        self.prepare()
        dialog = self.dialog
        size = dialog.size()
        self.assertEqual(dialog.minimumSize(), size)
        self.assertEqual(dialog.maximumSize(), size)
        self.assertFalse(dialog.isSizeGripEnabled())
        self.assertFalse([w for w in dialog.findChildren(QWidget)
                          if w.objectName().startswith('HidroCAUMAXResize')])
        for x, y in ((1, size.height() // 2), (size.width() - 2, size.height() // 2),
                     (size.width() // 2, 1), (size.width() // 2, size.height() - 2),
                     (1, 1), (size.width() - 2, 1), (1, size.height() - 2),
                     (size.width() - 2, size.height() - 2)):
            start = QPoint(x, y)
            QTest.mousePress(dialog, Qt.LeftButton, pos=start)
            move = QMouseEvent(QEvent.MouseMove, QPointF(start + QPoint(40, 35)),
                               Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
            self.app.sendEvent(dialog, move)
            QTest.mouseRelease(dialog, Qt.LeftButton, pos=start + QPoint(40, 35))
            self.flush()
            self.assertEqual(dialog.size(), size)
        for requested in (QSize(200, 200), size + QSize(300, 200)):
            dialog.resize(requested)
            self.flush()
            self.assertEqual(dialog.size(), size)

    def test_decimal_styles_dynamic_link_and_GEA_fit_without_geometry_feedback(self):
        dialog = self.dialog
        dialog.txtRainfall.setText('80.76123456')
        changes = QSignalSpy(dialog.txtRainfall.textChanged)
        self.prepare()
        frame = QFrame(dialog)
        frame.setObjectName('HidroCAUMAXRationalActionFrame')
        row = QHBoxLayout(frame)
        for text in ('GEA', 'IC-5.2 Análisis Cuenca', 'Guardar Cierre', 'Guardar Divisoria'):
            row.addWidget(QPushButton(text, frame))
        dialog.layout().addWidget(frame)
        self.decimal = RationalDecimalPresentation(dialog)
        self.styles = apply_rational_value_styles(dialog)
        self.flush()
        self.controller.fit()
        self.flush()
        settled = dialog.size()
        for _ in range(12):
            self.decimal.sync()
            self.styles.sync()
            self.flush()
            self.assertEqual(dialog.size(), settled)
        self.assertEqual(dialog.txtRainfall.text(), '80.76123456')
        self.assertEqual(len(changes), 0)
        self.assertTrue(dialog.rect().contains(QRect(frame.mapTo(dialog, QPoint()), frame.size())))
        rich = QTextDocument()
        rich.setHtml(dialog.labelRainfall.text())
        self.assertFalse(rich.find('[rásteres CEDEX]').charFormat().fontItalic())
        self.assertEqual(rich.find('[rásteres CEDEX]').charFormat().foreground().color().name(), '#000000')
        self.assertFalse(rich.find('Estimación Serie Histórica').charFormat().isAnchor())
        self.assertEqual(rich.find('HidroMet ESP').charFormat().anchorHref(), HIDROMET_ESP_URL)
        block = rich.begin()
        image_heights = []
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fmt = iterator.fragment().charFormat()
                if fmt.isImageFormat():
                    image_heights.append(fmt.toImageFormat().height())
                    self.assertEqual(fmt.anchorHref(), HIDROMET_ESP_URL)
                iterator += 1
            block = block.next()
        self.assertEqual(image_heights, [dialog.txtRainfall.height()])

    def test_previously_responsive_dialog_can_restore_its_native_rows_and_size(self):
        responsive = make_rational_dialog_responsive(self.dialog)
        self.flush()
        self.dialog.resize(800, 700)
        self.flush()
        self.controller = keep_rational_dialog_native(self.dialog)
        self.flush()
        self.assertTrue(responsive._disposed)
        self.assertEqual(self.controller.original_size, self.original_size)
        self.assertFalse(self.dialog.findChildren(QScrollArea))
        restored = positions(self.dialog)
        for name, position in self.original_positions.items():
            if name != 'labelRainfall':
                self.assertEqual(restored[name], position)
        self.controller.dispose()
        self.assertEqual(positions(self.dialog), self.original_positions)
        self.assertEqual(self.dialog.size(), self.original_size)


if __name__ == '__main__':
    unittest.main()
