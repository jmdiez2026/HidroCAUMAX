"""Content-sized right pane for the advanced morphology map and chart."""
import unittest

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QSplitter, QTableWidgetItem, QWidget

from caumax_consulta.morphology_table import MorphologyResultsTable


class MorphologyResultsTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.split = QSplitter()
        self.addCleanup(self.split.deleteLater)
        self.addCleanup(self.split.close)
        self.left = QWidget(self.split)
        self.left.setMinimumWidth(310)
        self.table = MorphologyResultsTable(self.split)
        self.split.resize(1060, 420)
        self.split.show()
        self.app.processEvents()

    def populate(self, headers, values, *, wrap=False, official=False, swatch=False):
        table = self.table
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(100)
        table.setWordWrap(not official)
        table.verticalHeader().setVisible(official)
        table.verticalHeader().setDefaultSectionSize(2 * table.fontMetrics().height() + 6 if official else 26)
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 0 and swatch:
                item.setData(Qt.DecorationRole, QColor('blue'))
            table.setItem(0, column, item)
        table.fit_columns(wrap_labels=wrap)
        self.app.processEvents()
        self.assertFalse(table.horizontalScrollBar().isVisible())
        for column in range(table.columnCount()):
            self.assertGreaterEqual(table.columnWidth(column), table.horizontalHeader().sectionSizeHint(column))
            if column or not (official or wrap):
                self.assertGreaterEqual(table.columnWidth(column), table.sizeHintForColumn(column))

    def test_intervals_give_extra_space_to_map_and_respect_manual_drag(self):
        self.populate(['Intervalo (m)', 'Área (ha)', '% válido'], ['740,31 – 744,13', '0,0936', '7,79'],
                      swatch=True)
        initial = self.table.width()
        self.assertLess(initial, self.split.width() * .4)
        self.split.resize(1300, 420)
        self.app.processEvents()
        self.assertEqual(self.table.width(), initial)
        self.split.moveSplitter(730, 1)
        manual = self.table.width()
        self.assertGreater(manual, initial)
        self.populate(['Superficie superior (%)', 'Cota (m)'], ['40', '750,23'])
        self.assertEqual(self.table.width(), manual)

    def test_dimensions_wrap_but_river_codes_and_numbers_keep_their_width(self):
        self.populate(['Indicador', 'Valor', 'Unidad'], ['Longitud desde la cota mínima', '32,34567', 'km'],
                      wrap=True)
        self.assertLess(self.table.columnWidth(0), self.table.sizeHintForColumn(0))
        self.assertGreaterEqual(self.table.rowHeight(0), self.table.sizeHintForRow(0))
        self.populate(['Río y código', 'Subcuenca', 'Área (ha)', 'Cauce (m)'],
                      ['ARROYO DE NOMBRE MUY LARGO\nA1004', 'A1004831141', '123,45678', '4567,89'],
                      official=True)
        self.assertLess(self.table.columnWidth(0), self.table.sizeHintForColumn(0))
        self.assertGreaterEqual(self.table.rowHeight(0), 2 * self.table.fontMetrics().height())
        self.populate(['Superficie superior (%)', 'Cota (m)'], ['50', '750,01'])
        self.assertEqual(self.table.rowHeight(0), self.table.rowHeight(1))
