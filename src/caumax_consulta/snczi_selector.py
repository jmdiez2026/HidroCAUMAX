"""Select a basic P₀ from the four group columns of SNCZI, Anejo II, Tabla 2."""
import unicodedata

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QEvent, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QHeaderView, QHBoxLayout, QLabel, QLineEdit,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .internal_po_rules import snczi_rows


def _search_text(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.casefold())
                   if not unicodedata.combining(c))


class SncziSelector(QWidget):
    """Select by cell identity, including distinct cells with equal or zero P₀."""

    changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._selected = None
        self._keys = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        search_row = QHBoxLayout()
        self.search = QLineEdit(self)
        self.search.setAccessibleName('Buscar uso del suelo o código SNCZI')
        self.search.setPlaceholderText('Buscar por uso del suelo o código, por ejemplo «zonas quemadas»')
        self.search.addAction(QgsApplication.getThemeIcon('/search.svg'),
                              QLineEdit.LeadingPosition).triggered.connect(lambda: self.search.setFocus())
        self.search.setClearButtonEnabled(True)
        search_row.addWidget(self.search, 1)
        self.count = QLabel(self)
        search_row.addWidget(self.count)
        layout.addLayout(search_row)

        rows = list(snczi_rows())
        table = self.table = QTableWidget(len(rows), 8, self)
        table.setAccessibleName('P₀ en mm por uso CLC, pendiente, laboreo y grupo hidrológico')
        table.setHorizontalHeaderLabels(('Código', 'Uso del suelo CLC2000', 'Pendiente', 'Laboreo',
                                         'A\n(mm)', 'B\n(mm)', 'C\n(mm)', 'D\n(mm)'))
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)
        table.setAlternatingRowColors(True)
        table.setMinimumHeight(155)
        table.setMinimumWidth(530)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setHighlightSections(False)
        header.setMinimumSectionSize(38)
        for row, (code, description, band) in enumerate(rows):
            self._keys.append(_search_text(code + ' ' + description))
            values = (code, description, band.slope, band.tillage, *band.values)
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(Qt.ItemIsEnabled if column < 4 else Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                if column != 1:
                    item.setTextAlignment(Qt.AlignCenter)
                if column >= 4:
                    group = 'ABCD'[column - 4]
                    item.setToolTip(f'{code} · {description} · Grupo {group} · P₀ = {value} mm')
                table.setItem(row, column, item)
        table.cellClicked.connect(self._select)
        table.installEventFilter(self)
        self.search.textChanged.connect(self._filter)
        self._filter('')
        layout.addWidget(table)
        self.setFocusProxy(self.search)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.table.resizeRowsToContents()

    def eventFilter(self, obj, event):
        if obj is self.table and event.type() == QEvent.KeyPress and event.key() == Qt.Key_Space:
            self._select(self.table.currentRow(), self.table.currentColumn())
            return True
        return super().eventFilter(obj, event)

    @property
    def value(self):
        return None if self._selected is None else int(self._selected.text())

    def clear_selection(self):
        if self._selected is not None:
            self._select(self._selected.row(), self._selected.column())

    def _select(self, row, column):
        if row < 0 or column < 4:
            return
        selected = self.table.item(row, column)
        if self._selected is not None:
            self._selected.setSelected(False)
        self._selected = None if self._selected is selected else selected
        if self._selected is not None:
            selected.setSelected(True)
        self.changed.emit()

    def _filter(self, text):
        terms = _search_text(text).split()
        count = 0
        for row, key in enumerate(self._keys):
            match = all(word in key for word in terms)
            self.table.setRowHidden(row, not match)
            count += int(match)
        self.count.setText('Sin resultados' if not count else f'{count} / {len(self._keys)}')
        if self._selected is not None and self.table.isRowHidden(self._selected.row()):
            self.clear_selection()
        self.table.scrollToTop()
