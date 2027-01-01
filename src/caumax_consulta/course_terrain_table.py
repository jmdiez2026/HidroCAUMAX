"""Selectable stations for both longitudinal profile lengths."""

import numpy as np
from qgis.PyQt.QtCore import QAbstractTableModel, QEvent, QModelIndex, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QKeySequence
from qgis.PyQt.QtWidgets import (QAbstractItemView, QAction, QApplication, QHeaderView, QTabWidget,
                                QTableView, QVBoxLayout, QWidget)

from .morphology_viewer import CompactTableToggle
from .native_decimal import format_decimal


_COLUMNS = ('Abscisado (km)', 'Altitud (m)', 'Pendiente (m/m)')
_PRECISION = ('.3f', '.2f', '.4f')
_STATION_COLOR = QColor('#e9dcf4')


class _Stations(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.samples = np.empty((0, len(_COLUMNS)))
        self.highlighted = -1

    def replace(self, samples):
        self.beginResetModel()
        self.samples = samples
        self.highlighted = -1
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.samples)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(_COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole and 0 <= section < len(_COLUMNS):
            return _COLUMNS[section]

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.DisplayRole:
            value = self.samples[index.row(), index.column()]
            return format_decimal(value, _PRECISION[index.column()]) if np.isfinite(value) else 'n.d.'
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignCenter)
        if role == Qt.BackgroundRole and index.row() == self.highlighted:
            return _STATION_COLOR

    def highlight(self, station):
        stations = self.samples[:, 0]
        previous = self.highlighted
        row = -1
        # A station reconstructed from a fractional segment can round one ULP past an endpoint.
        if (len(stations) and station is not None
                and np.nextafter(stations[0], -np.inf) <= station <= np.nextafter(stations[-1], np.inf)):
            right = min(np.searchsorted(stations, station), len(stations) - 1)
            left = max(0, right - 1)
            row = left if station - stations[left] < stations[right] - station else right
        self.highlighted = row
        if previous != row:
            for changed in (previous, row):
                if changed >= 0:
                    self.dataChanged.emit(self.index(changed, 0), self.index(changed, len(_COLUMNS) - 1),
                                          [Qt.BackgroundRole])
        return self.index(row, 0)


class _ProfileTable(QTableView):
    station_chosen = pyqtSignal(float)
    station_previewed = pyqtSignal(float)
    preview_ended = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setModel(_Stations(self))
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.verticalHeader().hide()
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 6)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().installEventFilter(self)
        self.entered.connect(lambda index: self._emit_station(index, self.station_previewed))
        self.clicked.connect(lambda index: self._emit_station(index, self.station_chosen))
        self.viewportEntered.connect(self.preview_ended)
        for caption, complete in (('Copiar', False), ('Copiar tabla', True)):
            action = QAction(caption, self)
            action.triggered.connect(lambda _, full=complete: self.copy(full))
            self.addAction(action)
        self.setContextMenuPolicy(Qt.ActionsContextMenu)

    def _emit_station(self, index, signal):
        if index.isValid():
            signal.emit(float(self.model().samples[index.row(), 0]))

    def eventFilter(self, watched, event):
        if watched is self.viewport() and event.type() == QEvent.Leave:
            self.preview_ended.emit()
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            self.copy()
            event.accept()
            return
        previous = self.currentIndex().row()
        super().keyPressEvent(event)
        index = self.currentIndex()
        if index.row() != previous or event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._emit_station(index, self.station_chosen)

    def copy(self, complete=False):
        model = self.model()
        cells = {(index.row(), index.column()) for index in self.selectedIndexes()}
        if cells and not complete:
            rows, columns = zip(*cells)
            lines = ['\t'.join(model.data(model.index(row, column)) if (row, column) in cells else ''
                               for column in range(min(columns), max(columns) + 1))
                     for row in range(min(rows), max(rows) + 1)]
        else:
            lines = ['\t'.join(_COLUMNS)]
            lines.extend('\t'.join(model.data(model.index(row, column)) for column in range(len(_COLUMNS)))
                         for row in range(model.rowCount()))
        QApplication.clipboard().setText('\n'.join(lines))


class ProfileTables(QWidget):
    """Keep the graphs and tables on the same station without replacing a copied selection."""

    station_chosen = pyqtSignal(float)
    station_previewed = pyqtSignal(float)
    preview_ended = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.station = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = CompactTableToggle(self)
        self.toggle.setText('Tabla perfil longitudinal')
        self.toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.toggle.setCheckable(True)
        self.toggle.setArrowType(Qt.RightArrow)
        self.toggle.toggled.connect(self._expand)
        layout.addWidget(self.toggle, 0, Qt.AlignLeft)
        self.tabs = QTabWidget(self)
        self.tabs.setMaximumHeight(270)
        self.tables = (_ProfileTable(self.tabs), _ProfileTable(self.tabs))
        self.tabs.addTab(self.tables[0], 'Longitud total (L)')
        self.tabs.addTab(self.tables[1], 'L10–85')
        self.tabs.currentChanged.connect(self._switch_tab)
        for table in self.tables:
            table.station_chosen.connect(self.station_chosen)
            table.station_previewed.connect(self.station_previewed)
            table.preview_ended.connect(self.preview_ended)
        layout.addWidget(self.tabs)
        self.tabs.hide()

    def load(self, full, central):
        for table, samples in zip(self.tables, (full, central)):
            table.model().replace(samples)
        available = bool(len(full))
        self.toggle.setEnabled(available)
        if not available:
            self.toggle.setChecked(False)

    def _expand(self, opened):
        self.toggle.setArrowType(Qt.DownArrow if opened else Qt.RightArrow)
        self.tabs.setVisible(opened)
        if opened:
            self._show_station()
        else:
            self.preview_ended.emit()

    def _switch_tab(self, _):
        self.preview_ended.emit()
        self._show_station()

    def _show_station(self):
        self.highlight(self.station, scroll=True)

    def highlight(self, station, *, scroll):
        self.station = station
        active = self.tabs.currentWidget()
        for table in self.tables:
            index = table.model().highlight(station)
            if scroll and table is active and self.tabs.isVisible() and index.isValid():
                table.scrollTo(index, QAbstractItemView.EnsureVisible)
