"""Separate reference rainfall from editable external Pd values. The owning analysis applies each edit as one transaction."""

from qgis.PyQt.QtCore import QEvent, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QKeySequence
from qgis.PyQt.QtWidgets import (
    QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget,
    QToolTip,
)

from .rational_frequency import number


EXTERNAL_COLOR = '#dceeff'
FREE_BASIN_EXTERNAL_COLOR = '#fff9e4'
HEADERS = ('T (años)', 'Pd-CEDEX (mm)', 'Pd mín [mm]', 'Pd máx [mm]', 'Pd-Externo (mm)')
_CEDEX = 1
_PD = 4
_PERIOD_ROLE = Qt.UserRole + 100
_MEAN_ROLE = Qt.UserRole + 101


class RainfallColorDelegate(QStyledItemDelegate):
    """Keep the rainfall source visible when selecting a cell or a Qp row."""

    def paint(self, painter, option, index):
        if not option.state & QStyle.State_Selected:
            return super().paint(painter, option, index)
        styled = QStyleOptionViewItem(option)
        styled.state &= ~(QStyle.State_Selected | QStyle.State_HasFocus)
        super().paint(painter, styled, index)
        painter.save()
        painter.setPen(QColor('#0068ad'))
        painter.drawRect(option.rect.adjusted(0, 0, -1, -1))
        painter.restore()


class _MeanEditor(RainfallColorDelegate):
    def setEditorData(self, editor, index):
        # A partial CEDEX result can refresh the row while a value is being typed.
        period = index.data(_PERIOD_ROLE)
        if editor.isModified() and (period is None or editor.property('period') == period):
            return
        editor.setProperty('period', period)
        editor.setText('' if index.data(_MEAN_ROLE) is None else index.data(Qt.DisplayRole))
        editor.setAlignment(Qt.AlignCenter)
        editor.selectAll()

    def setModelData(self, editor, model, index):
        # A plain double click followed by focus loss must not turn a rounded
        # CEDEX display string into an external value.
        if editor.isModified():
            editor.setModified(False)
            self.parent()._submit(index.row(), [editor.text()])

    def eventFilter(self, editor, event):
        if event.type() == QEvent.KeyPress and event.matches(QKeySequence.Paste):
            text = QApplication.clipboard().text()
            if len(text.splitlines()) > 1 or '\t' in text:
                # QLineEdit would otherwise flatten an entire Excel column.
                self.closeEditor.emit(editor, self.RevertModelCache)
                self.parent()._paste(text)
                return True
        return super().eventFilter(editor, event)


class RainfallTable(QTableWidget):
    edits_requested = pyqtSignal(dict)
    resized = pyqtSignal()

    def __init__(self, *args, external_background=None):
        super().__init__(*args)
        self._fitting = False
        self._external_background = external_background
        self.setItemDelegateForColumn(_PD, _MeanEditor(self))
        self.setItemDelegateForColumn(_CEDEX, RainfallColorDelegate(self))
        self.setSelectionMode(self.ContiguousSelection)
        self.setEditTriggers(self.DoubleClicked | self.EditKeyPressed | self.AnyKeyPressed)

    def setHorizontalHeaderLabels(self, labels):
        super().setHorizontalHeaderLabels(labels)
        if self._external_background is not None:
            self.horizontalHeaderItem(_PD).setBackground(QColor(self._external_background))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()

    def fit_columns(self):
        # Resizing the last column can immediately change the viewport again.
        if self._fitting:
            return
        self._fitting = True
        try:
            self._fit_columns()
        finally:
            self._fitting = False

    def _fit_columns(self):
        # Size by the actual font and contents. In a narrow panel the header
        # can wrap, while numeric cells still have room for their decimals.
        header = self.horizontalHeader()
        metrics, labels = self.fontMetrics(), header.fontMetrics()
        columns = [c for c in range(self.columnCount()) if not self.isColumnHidden(c)]
        wanted, minimum = {}, {}
        for c in columns:
            caption = self.horizontalHeaderItem(c).text()
            data = [self.item(r, c).text() for r in range(self.rowCount()) if self.item(r, c)]
            text = max((metrics.horizontalAdvance(v) for v in data), default=0)
            if c == _PD:
                text = max(text, metrics.horizontalAdvance('100,00'))
            minimum[c] = max(text, max(map(labels.horizontalAdvance, caption.split()))) + 9
            wanted[c] = max(text, labels.horizontalAdvance(caption)) + 15
        natural = sum(wanted.values())
        self.setMaximumWidth(natural + 2 * self.frameWidth())
        available = self.width() - 2 * self.frameWidth()
        spare = max(0, available - sum(minimum.values()))
        flex = {c: wanted[c] - minimum[c] for c in columns}
        total = sum(flex.values())
        left = available
        for c in columns:
            width = (minimum[c] + round(spare * flex[c] / total) if spare
                     else round(available * minimum[c] / sum(minimum.values())))
            width = width if c != columns[-1] else left
            if self.columnWidth(c) != width:
                self.setColumnWidth(c, width)
            left -= width

    def set_row_source(self, row, period, cedex, external):
        """Call after populating the row. Only user actions emit edits_requested."""
        for column in range(self.columnCount()):
            item = self.item(row, column)
            if item is not None:
                flags = item.flags() & ~Qt.ItemIsEditable
                item.setFlags(flags | Qt.ItemIsEditable if column == _PD else flags)
        for column, value in ((_CEDEX, cedex), (_PD, external)):
            cell = self.item(row, column)
            cell.setData(_PERIOD_ROLE, float(period))
            cell.setData(_MEAN_ROLE, value)
            cell.setText((f'{value:.2f}'.replace('.', ',') if value is not None
                          else '—' if column == _CEDEX else ''))
            cell.setTextAlignment(Qt.AlignCenter)
            background = 'white'
            if column == _PD:
                background = self._external_background or (EXTERNAL_COLOR if value is not None else 'white')
            cell.setBackground(QColor(background))
            cell.setForeground(QColor('black'))
        self.item(row, _PD).setToolTip(
            'Escribe o pega la Pd externa en mm. Supr recupera el valor del CEDEX para los cálculos.')

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            for area in self.selectedRanges():
                columns = [c for c in range(area.leftColumn(), area.rightColumn() + 1)
                           if not self.isColumnHidden(c)]
                text = '\n'.join('\t'.join(self.model().index(r, c).data() or '' for c in columns)
                                 for r in range(area.topRow(), area.bottomRow() + 1))
                QApplication.clipboard().setText(text)
                break
            return
        if self.currentColumn() == _PD:
            if event.matches(QKeySequence.Paste):
                self._paste(QApplication.clipboard().text())
                return
            if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
                rows = self._selected_rows()
                self._submit(rows[0], [''] * len(rows))
                return
        super().keyPressEvent(event)

    def _selected_rows(self):
        return sorted(i.row() for i in self.selectedIndexes()
                      if i.column() == _PD) or [self.currentRow()]

    def _paste(self, text):
        if not text.strip():
            return
        rows = text.splitlines()
        if len(rows) == 1:
            rows = rows[0].split('\t')
        elif any('\t' in row for row in rows):
            self._warn('Pega una sola columna de precipitaciones.')
            return
        self._submit(self._selected_rows()[0], rows)

    def _submit(self, first, values):
        if first < 0 or first + len(values) > self.rowCount():
            self._warn('La selección supera el número de periodos disponibles.')
            return
        changes = {}
        for row, text in enumerate(values, first):
            cell = self.item(row, _PD)
            if cell is None or not cell.flags() & Qt.ItemIsEditable:
                return
            period = cell.data(_PERIOD_ROLE)
            if period is None:
                return
            try:
                changes[period] = number(text) if text.strip() else None
            except ValueError:
                self._warn('Introduce precipitaciones válidas en mm, mayores o iguales a cero.')
                return
        self.edits_requested.emit(changes)

    def _warn(self, message):
        pos = self.visualRect(self.currentIndex()).bottomLeft()
        QToolTip.showText(self.viewport().mapToGlobal(pos), message, self)
