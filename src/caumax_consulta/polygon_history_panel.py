"""Shared selectable polygon history for both raster editors."""
from qgis.PyQt.QtCore import QSignalBlocker
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QAbstractItemView, QHeaderView, QLabel, QPushButton,
                                QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)


class PolygonHistoryPanel(QWidget):
    """The row number is local to the list. Edits always refer to the audit sequence."""
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.rows = []
        self.setMinimumWidth(270)
        self.setMaximumWidth(360)
        self.body = layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 0, 0, 0)
        layout.addWidget(QLabel('<b>Historial de polígonos</b>'))
        table = self.table = QTableWidget(0, 3)
        table.setHorizontalHeaderLabels(['N.º', 'Anterior', 'Cambio'])
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setMinimumHeight(72)
        table.itemSelectionChanged.connect(lambda: self.select(locate=True))
        table.cellClicked.connect(lambda *_: self.select(locate=True))
        layout.addWidget(table, 1)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)

    def add_actions(self, label):
        self.modify = QPushButton(label)
        self.toggle = QPushButton('Revertir polígono')
        for button in (self.modify, self.toggle):
            button.setAutoDefault(False)
            self.body.addWidget(button)
        self.toggle.clicked.connect(lambda: self.change(enabled=not self.current()['enabled']))
        self.hide()

    def current(self):
        row = self.table.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) and self.table.selectedItems() else None

    def select(self, locate=False):
        row = self.current()
        self.toggle.setEnabled(row is not None)
        self.modify.setEnabled(bool(row and row['enabled']))
        self.toggle.setText('Recuperar polígono' if row and not row['enabled'] else 'Revertir polígono')
        if not row:
            self.detail.setText('Selecciona una fila para localizar el polígono.')
        else:
            state = '' if row['enabled'] else ' · Revertido'
            self.detail.setText(f"N.º {self.table.currentRow()+1} · {row['pixels']:,} celdas{state}".replace(',', '.'))
        return row

    def populate(self, rows, previous=None):
        self.rows = rows
        with QSignalBlocker(self.table):
            self.table.clearSelection()
            self.table.setRowCount(len(self.rows))
            for i, row in enumerate(self.rows):
                before, after, tip, colour = self.describe(row)
                if not row['enabled']:
                    tip += ' · Revertido'
                for col, value in enumerate((str(i+1), before, after)):
                    item = QTableWidgetItem(value)
                    item.setToolTip(tip)
                    if col == 2 and colour is not None:
                        item.setBackground(colour)
                        item.setForeground(QColor('#0a1116'))
                    if not row['enabled']:
                        font = item.font()
                        font.setStrikeOut(True)
                        item.setFont(font)
                    self.table.setItem(i, col, item)
                if previous and row['sequence'] == previous['sequence']:
                    self.table.selectRow(i)
        self.select()
