"""Compact tables for the morphology viewer and parameter interpretation."""
from qgis.PyQt.QtCore import QEvent, QPointF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QFontMetrics, QKeySequence, QPalette, QTextCharFormat, QTextLayout, QTextOption
from qgis.PyQt.QtWidgets import (
    QAction, QApplication, QHeaderView, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QTableWidget, QToolTip,
)


def copy_table(table, *, include_headers=False):
    """Copy a cell selection or the full table as tab-separated text."""
    selection = {(index.row(), index.column()) for index in table.selectedIndexes()}
    if selection and not include_headers:
        rows, columns = zip(*selection)
        selected_columns = range(min(columns), max(columns) + 1)
        lines = ['\t'.join(table.item(row, column).text() if (row, column) in selection else ''
                           for column in selected_columns)
                 for row in range(min(rows), max(rows) + 1)]
    else:
        columns = range(table.columnCount())
        lines = ['\t'.join(table.horizontalHeaderItem(column).text() for column in columns)]
        lines.extend('\t'.join(table.item(row, column).text() for column in columns)
                     for row in range(table.rowCount()))
    QApplication.clipboard().setText('\n'.join(lines))


class MorphologyTable(QTableWidget):
    """Report deliberate row selections, excluding Qt's initial focus selection."""
    row_chosen = pyqtSignal(int)

    def __init__(self, rows, columns, parent=None, *, copyable=False, compact_rows=False):
        super().__init__(rows, columns, parent)
        self._copyable = copyable
        self._compact_rows = compact_rows
        if compact_rows:
            header = self.verticalHeader()
            header.setSectionResizeMode(QHeaderView.Fixed)
            header.setMinimumSectionSize(0)
            self._fit_compact_rows()
        self.cellClicked.connect(self._choose_row)
        if copyable:
            copy = QAction('Copiar', self)
            copy.triggered.connect(lambda: copy_table(self))
            whole_table = QAction('Copiar tabla', self)
            whole_table.triggered.connect(lambda: copy_table(self, include_headers=True))
            self.addActions([copy, whole_table])
            self.setContextMenuPolicy(Qt.ActionsContextMenu)

    def _fit_compact_rows(self):
        metrics = self.fontMetrics()
        self.verticalHeader().setDefaultSectionSize(max(metrics.height(), metrics.lineSpacing()) + 3)

    def sizeHintForColumn(self, column):
        width = super().sizeHintForColumn(column)
        if column == 0 and width > 0 and getattr(self, '_compact_rows', False):
            # Use only the space left after reserving the value column.
            value_width = max(super().sizeHintForColumn(1),
                              self.horizontalHeader().sectionSizeHint(1))
            available = self.viewport().width() - value_width
            return max(width, min(round(width * 1.10), available))
        return width

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.FontChange and getattr(self, '_compact_rows', False):
            self._fit_compact_rows()

    def _choose_row(self, row, _column=0):
        item = self.item(row, 0)
        if item is not None and item.isSelected():
            self.row_chosen.emit(row)

    def keyPressEvent(self, event):
        if self._copyable and event.matches(QKeySequence.Copy):
            copy_table(self)
            event.accept()
            return
        previous = self.currentRow()
        super().keyPressEvent(event)
        row = self.currentRow()
        if row >= 0 and (row != previous or event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)):
            self._choose_row(row)


class SubscriptDelegate(QStyledItemDelegate):
    """Typeset one character of a parameter label below the baseline."""

    def __init__(self, offset, parent):
        super().__init__(parent)
        self._offset = offset

    def paint(self, painter, option, index):
        if index.column() != 0:
            return super().paint(painter, option, index)

        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        style = styled.widget.style() if styled.widget is not None else QApplication.style()
        rect = style.subElementRect(QStyle.SE_ItemViewItemText, styled, styled.widget)
        margin = 1 + style.pixelMetric(QStyle.PM_FocusFrameHMargin, styled, styled.widget)
        rect.adjust(margin, 0, -margin, 0)
        text = QFontMetrics(styled.font).elidedText(styled.text, styled.textElideMode, rect.width())
        if not text.startswith(styled.text[:self._offset + 1]):
            return super().paint(painter, option, index)

        subscript = QTextLayout.FormatRange()
        subscript.start, subscript.length = self._offset, 1
        subscript.format = QTextCharFormat()
        subscript.format.setVerticalAlignment(QTextCharFormat.AlignSubScript)
        layout = QTextLayout(text, styled.font)
        layout.setFormats([subscript])
        layout.beginLayout()
        line = layout.createLine()
        layout.endLayout()

        styled.text = ''
        painter.save()
        style.drawControl(QStyle.CE_ItemViewItem, styled, painter, styled.widget)
        painter.setClipRect(rect, Qt.IntersectClip)
        painter.setPen(styled.palette.color(QPalette.Text))
        layout.draw(painter, QPointF(rect.x(), rect.y() + (rect.height() - line.height()) / 2))
        painter.restore()


class MorphologyResultsTable(QTableWidget):
    """Keep the viewer's spare width for the map and chart until a manual drag."""

    def __init__(self, splitter, parent=None):
        super().__init__(parent or splitter)
        self._splitter = splitter
        self._manual_width = False
        self.horizontalHeader().setResizeContentsPrecision(-1)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.splitterMoved.connect(self._keep_width)

    def _keep_width(self, *_):
        self._manual_width = True

    def fit_columns(self, *, wrap_labels=False):
        """Measure the populated cells, including interval swatches and headers."""
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        self.resizeColumnsToContents()
        first = self.columnWidth(0)
        # Wrap long dimension labels. Official names use a two-line cell
        # (name and code) with the full name available in the tooltip.
        if wrap_labels or not self.wordWrap():
            first = min(first, max(header.sectionSizeHint(0), 8 * self.fontMetrics().height()))
        width = first + sum(self.columnWidth(i) for i in range(1, self.columnCount()))
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        rows = self.verticalHeader()
        rows.setSectionResizeMode(QHeaderView.ResizeToContents if wrap_labels else QHeaderView.Fixed)
        if not wrap_labels:
            rows.setDefaultSectionSize(max(rows.defaultSectionSize(), self.fontMetrics().height() + 4))
        if self._manual_width:
            return
        width += 2 * self.frameWidth() + self.verticalScrollBar().sizeHint().width()
        if not self.verticalHeader().isHidden():
            width += self.verticalHeader().sizeHint().width()
        splitter = self._splitter
        splitter.setSizes([max(1, splitter.width() - splitter.handleWidth() - width), width])


class InterpretationHeader(QHeaderView):
    """A normal header: interpretation is computed without an action button."""
    COLUMN = 2

    def __init__(self, table):
        super().__init__(Qt.Horizontal, table)

    def viewportEvent(self, event):
        if event.type() == QEvent.ToolTip and self.logicalIndexAt(event.pos()) == self.COLUMN:
            QToolTip.showText(event.globalPos(),
                'Interpretación automática · criterios del tema Cuenca Hidrográfica. '
                'Sitúa el puntero sobre una celda para leer el comentario completo.', self)
            return True
        return super().viewportEvent(event)


def three_line_text(text, font, width):
    return _wrapped_cell_text(text, font, width, max_lines=3)


def _wrapped_cell_text(text, font, width, *, max_lines=None):
    text = ' '.join(str(text).split())
    width = max(1, width)
    layout = QTextLayout(text, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.beginLayout()
    parts = []
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(width)
        start, end = line.textStart(), line.textStart() + line.textLength()
        if max_lines is not None and len(parts) == max_lines - 1 and end < len(text):
            parts.append(QFontMetrics(font).elidedText(text[start:], Qt.ElideRight, width))
            break
        else:
            parts.append(text[start:end].strip())
    layout.endLayout()
    return '\n'.join(parts)


class InterpretationDelegate(QStyledItemDelegate):
    wrap_full = False

    def paint(self, painter, option, index):
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        style = styled.widget.style() if styled.widget is not None else QApplication.style()
        text_rect = style.subElementRect(QStyle.SE_ItemViewItemText, styled, styled.widget)
        styled.text = _wrapped_cell_text(styled.text, styled.font, text_rect.width() - 6,
                                         max_lines=None if self.wrap_full else 3)
        style.drawControl(QStyle.CE_ItemViewItem, styled, painter, styled.widget)

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        metrics = QFontMetrics(option.font)
        line_height = max(metrics.height(), metrics.lineSpacing())
        if self.wrap_full:
            width = self.parent().columnWidth(index.column()) - 12
            text = index.data(Qt.DisplayRole) or ''
            lines = _wrapped_cell_text(text, option.font, width).count('\n') + 1
            size.setHeight(line_height * lines + 8)
        else:
            size.setHeight(min(size.height(), line_height * 3 + 6))
        return size



def wrapped_line_count(text, font, width):
    """Count complete wrapped lines, without eliding a parameter label."""
    layout = QTextLayout(str(text), font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.beginLayout()
    count = 0
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(max(1, int(width)))
        count += 1
    layout.endLayout()
    return max(1, count)


def compact_parameter_width(table, available_width, *, max_lines=3):
    """Narrowest QGIS parameter column fitting complete labels in 3 lines.

    The interpretation has priority over empty space. On smaller viewports
    labels may use additional lines; row heights expand so none are cut.
    """
    metrics = table.fontMetrics()
    labels = [table.item(row, 0).text() for row in range(table.rowCount())
              if table.item(row, 0) is not None]
    left = max(135, metrics.horizontalAdvance('Parámetro') + 16)
    right = max(left, *(metrics.horizontalAdvance(text) + 18 for text in labels))
    while left < right:
        middle = (left + right) // 2
        if all(wrapped_line_count(text, table.font(), middle - 12) <= max_lines
               for text in labels):
            right = middle
        else:
            left = middle + 1
    # Guard at least a third of the actual viewport for Interpretation;
    # value column is sized separately in the caller.
    return min(left, max(135, int(available_width * .40)))


def fit_morphology_rows(table):
    """Fit body rows without the hidden vertical header's padded section size.

    Keep six pixels of breathing room for a single line. Wrapped parameter
    names and interpretations retain the height required by their delegates;
    the interpretation delegate determines its own line limit.
    """
    metrics = table.fontMetrics()
    minimum = max(metrics.height(), metrics.lineSpacing()) + 6
    table.verticalHeader().setMinimumSectionSize(minimum)
    for row in range(table.rowCount()):
        name = table.item(row, 0)
        name_lines = wrapped_line_count(name.text(), table.font(),
                                        table.columnWidth(0) - 12) if name else 1
        label_height = name_lines * max(metrics.height(), metrics.lineSpacing()) + 8
        table.setRowHeight(row, max(minimum, label_height,
                                    table.sizeHintForRow(row)))
