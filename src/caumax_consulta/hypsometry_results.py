"""Read and copy the two coordinates of each hypsometric sample."""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QDialog, QDialogButtonBox,
                               QHeaderView, QShortcut, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout)

from .native_decimal import format_decimal


class HypsometryResultsDialog(QDialog):
    def __init__(self, parent, sheets, *, dimensionless):
        super().__init__(parent)
        self.setWindowTitle('Tabla de resultados · Curva Hipsométrica')
        self.resize(620, 480)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        layout.addWidget(self.tabs)
        for sheet in sheets:
            table = QTableWidget(len(sheet.rows), len(sheet.headers), self.tabs)
            table.setHorizontalHeaderLabels(sheet.headers)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            table.verticalHeader().hide()
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.setSelectionMode(QAbstractItemView.ExtendedSelection)
            table.setAlternatingRowColors(True)
            for row, values in enumerate(sheet.rows):
                for column, value in enumerate(values):
                    item = QTableWidgetItem('' if value is None else format_decimal(value, '.15g'))
                    item.setTextAlignment(Qt.AlignCenter)
                    table.setItem(row, column, item)
            self.tabs.addTab(table, sheet.name)
        self.tabs.setCurrentIndex(int(dimensionless))
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.button(QDialogButtonBox.Close).setText('Cerrar')
        buttons.rejected.connect(self.reject)
        copy = buttons.addButton('Copiar tabla', QDialogButtonBox.ActionRole)
        copy.clicked.connect(lambda: self._copy(include_headers=True))
        QShortcut(QKeySequence.Copy, self).activated.connect(self._copy)
        layout.addWidget(buttons)

    def _copy(self, *, include_headers=False):
        table = self.tabs.currentWidget()
        selection = {(index.row(), index.column()) for index in table.selectedIndexes()}
        if selection and not include_headers:
            rows, columns = zip(*selection)
            first_row, last_row = min(rows), max(rows)
            first_column, last_column = min(columns), max(columns)
            lines = ['\t'.join(table.item(row, column).text() if (row, column) in selection else ''
                               for column in range(first_column, last_column + 1))
                     for row in range(first_row, last_row + 1)]
        else:
            columns = range(table.columnCount())
            lines = ['\t'.join(table.horizontalHeaderItem(column).text() for column in columns)]
            lines.extend('\t'.join(table.item(row, column).text() for column in columns)
                         for row in range(table.rowCount()))
        QApplication.clipboard().setText('\n'.join(lines))
