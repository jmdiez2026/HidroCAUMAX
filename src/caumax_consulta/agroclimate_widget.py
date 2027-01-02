"""Table and controls for the active basin's agroclimate crops."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from qgis.PyQt.QtCore import QRect, QSize, Qt, QSignalBlocker, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QHeaderView, QHBoxLayout,
    QLabel, QMenu, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem,
    QToolButton, QVBoxLayout, QWidget,
)

from .agroclimate_info import format_value
from .agroclimate_interpretation import AgroclimateInterpretation


RAMPS = (
    ('auto', 'Según el parámetro'),
    ('blue', 'Azules'),
    ('warm', 'Cálida'),
    ('green', 'Verdes'),
    ('purple', 'Violetas'),
    ('contrast', 'Alto contraste'),
)
_CHECK, _INFO, _NAME, _VALUE, _UNIT, _CELLS, _STATUS = range(7)


@dataclass(frozen=True)
class AgroclimateRow:
    value: str | float | None = None
    cells: int | None = None
    status: str = ''
    ready: bool = False
    editable: bool = False
    unit: str | None = None
    detail: str = ''
    dominant_percent: float | None = None
    estimated: bool = False


class AgroclimateWidget(QWidget):
    clip_requested = pyqtSignal(object)
    export_requested = pyqtSignal(object)
    ramp_requested = pyqtSignal(str, str)
    buffer_changed = pyqtSignal(bool)
    edit_requested = pyqtSignal(str)
    info_requested = pyqtSignal(str)

    def __init__(self, parameters, parent=None, *, ramps=RAMPS, descriptions=None, free_basin=False):
        super().__init__(parent)
        self.setObjectName('HidroCAUMAXClima')
        self._parameters = tuple(parameters)
        self._indices = {key: i for i, (key, _, _) in enumerate(self._parameters)}
        self._rows = {}
        self._palettes = {}
        self._descriptions = dict(descriptions or {})
        self._busy = False
        self._compact_table = False
        self._free_basin = free_basin
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(3)

        self.table = QTableWidget(len(self._parameters), 7, self)
        self.table.setObjectName('HidroCAUMAXAgroclimaTabla')
        self.table.setHorizontalHeaderLabels(
            ('✓', '', 'Parámetro', 'Valor en\ncuenca', 'Unidad', 'N.º de\nceldas', 'Estado'))
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self._info_size = max(17, self.table.fontMetrics().height() + 2)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.horizontalHeaderItem(_CHECK).setToolTip('Pulsa para marcar o desmarcar todos los recortes disponibles.')
        self.table.horizontalHeaderItem(_VALUE).setToolTip(
            'Media para variables numéricas o clase dominante para clasificaciones.')
        self.table.horizontalHeaderItem(_CELLS).setToolTip('Celdas válidas dentro de la divisoria usadas en el cálculo.')
        header = self.table.horizontalHeader()
        header.setSectionsClickable(True)
        header.setMinimumSectionSize(0)
        header.setSectionResizeMode(_CHECK, QHeaderView.Fixed)
        header.resizeSection(_CHECK, max(23, header.fontMetrics().horizontalAdvance('✓') + 10))
        header.setSectionResizeMode(_INFO, QHeaderView.Fixed)
        header.resizeSection(_INFO, self._info_size + 7)
        header.setSectionResizeMode(_NAME, QHeaderView.Stretch)
        header.setSectionResizeMode(_VALUE, QHeaderView.Fixed)
        header.setSectionResizeMode(_UNIT, QHeaderView.Fixed)
        header.setSectionResizeMode(_CELLS, QHeaderView.ResizeToContents)
        self.table.setColumnHidden(_CELLS, free_basin)
        header.setSectionResizeMode(_STATUS, QHeaderView.Fixed)
        header.sectionClicked.connect(self._header_clicked)
        for index, (key, label, _) in enumerate(self._parameters):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            check.setCheckState(Qt.Unchecked)
            check.setToolTip(f'Marcar {label} para recortar y exportar.')
            self.table.setItem(index, _CHECK, check)
            self.table.setCellWidget(index, _INFO, self._info_control(key, label))
            for column in range(_NAME, _STATUS + 1):
                cell = QTableWidgetItem()
                cell.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter if column == _NAME else Qt.AlignCenter)
                self.table.setItem(index, column, cell)
        self.table.itemChanged.connect(self._checked_changed)
        self.table.currentCellChanged.connect(self._refresh_actions)
        layout.addWidget(self.table, 1)

        self.interpretation = AgroclimateInterpretation(self) if free_basin else None
        if self.interpretation is not None:
            layout.addWidget(self.interpretation)

        toolbar = QWidget(self)
        toolbar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._toolbar = QGridLayout(toolbar)
        self._toolbar.setContentsMargins(0, 0, 0, 0)
        self._toolbar.setSpacing(3 if free_basin else 4)
        layout.addWidget(toolbar)
        self.clip_button = self._button('Recortar' if free_basin else 'Recortar capas', 'recorte_pd_modelo1.svg',
                                       'Mostrar o retirar el recorte de cada variable marcada. '
                                       'Se conservan los valores de la tabla y las ediciones.')
        self.export_button = self._button('Exportar' if free_basin else 'Exportar capas', 'exportar_pd_modelo1.svg',
                                         'Guardar como GeoTIFF las capas marcadas.')
        self.ramp_button = self._button('Rampa', 'rampa_gradiente_modelo2.svg',
                                       'Cambiar la rampa de la fila seleccionada.')
        self.edit_button = self._button('Editar' if free_basin else 'Editar ráster', 'editar_raster.svg',
                                       'Editar los valores de la capa de la fila seleccionada.')
        self.buffer_check = QCheckBox('Buffer', self)
        if free_basin:
            self.buffer_check.setStyleSheet('QCheckBox { spacing: 3px; }')
        self.buffer_check.setToolTip('Mostrar el buffer exterior sin incluir sus celdas en la tabla de la cuenca.')
        self.status_label = QLabel(self)
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.status_label)
        layout.addStretch(0)

        self._ramp_menu = QMenu(self.ramp_button)
        self._ramp_actions = {}
        for key, label in ramps:
            action = self._ramp_menu.addAction(label)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked=False, value=key: self._request_ramp(value))
            self._ramp_actions[key] = action
        self.ramp_button.setMenu(self._ramp_menu)
        self._ramp_menu.aboutToShow.connect(self._sync_ramp_menu)
        self.clip_button.clicked.connect(lambda: self.clip_requested.emit(self.checked_keys()))
        self.export_button.clicked.connect(lambda: self.export_requested.emit(self.checked_keys()))
        self.edit_button.clicked.connect(self._request_edit)
        self.buffer_check.toggled.connect(self.buffer_changed.emit)

        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self._fit_rows)
        self._toolbar_columns = None
        self._toolbar_fit_key = None
        header.sectionResized.connect(lambda *_: self._fit_timer.start(0))
        self.set_rows({})
        self.set_status('La tabla se actualiza al cambiar la divisoria o la resolución del MDT.')
        if self._parameters:
            self.table.setCurrentCell(0, _NAME)

    def _button(self, label, asset, tooltip):
        icon = QIcon(str(Path(__file__).parent / 'assets' / asset))
        button = QPushButton(icon, label, self)
        icon_size = 12 if self._free_basin else 16
        padding = 2 if self._free_basin else 5
        button.setIconSize(QSize(icon_size, icon_size))
        button.setToolTip(tooltip)
        button.setStyleSheet(f'QPushButton {{ padding: 1px {padding}px; min-height: 0px; }}')
        return button

    def _info_control(self, key, label):
        container = QWidget(self.table)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        button = QToolButton(container)
        button.setText('i')
        button.setFixedSize(self._info_size, self._info_size)
        button.setFocusPolicy(Qt.StrongFocus)
        button.setStyleSheet('QToolButton { border: 1px solid #5C8BA7; '
                             f'border-radius: {self._info_size // 2}px; '
                             'background: #E8F4FB; color: #184E73; font-weight: bold; } '
                             'QToolButton:hover, QToolButton:focus { background: #CBE8F9; }')
        button.setAccessibleName(f'Información sobre {label}')
        button.setToolTip(button.accessibleName())
        button.clicked.connect(lambda: self._show_info(key, label))
        layout.addWidget(button, 0, Qt.AlignCenter)
        return container

    def _show_info(self, key, label):
        self.info_requested.emit(key)
        description = self._descriptions.get(key)
        if not description:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(label)
        layout = QVBoxLayout(dialog)
        body = QLabel(description, dialog)
        body.setTextFormat(Qt.PlainText)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.setMaximumWidth(440)
        layout.addWidget(body)
        box = QDialogButtonBox(QDialogButtonBox.Close, dialog)
        box.button(QDialogButtonBox.Close).setText('Cerrar')
        box.rejected.connect(dialog.reject)
        layout.addWidget(box)
        dialog.resize(390, dialog.sizeHint().height())
        try:
            dialog.exec_()
        finally:
            dialog.deleteLater()

    def set_descriptions(self, descriptions):
        self._descriptions = dict(descriptions)

    def set_rows(self, rows):
        self._rows = dict(rows)
        self._paint_rows()
        self._refresh_actions()
        self._refresh_interpretation()
        self._fit_layout()

    def _paint_rows(self):
        with QSignalBlocker(self.table):
            for index, (key, label, unit) in enumerate(self._parameters):
                row = self._rows.get(key, AgroclimateRow())
                value = format_value(row.value)
                if self._compact_table and row.status:
                    value += f'\n{row.status}'
                unit = row.unit if row.unit is not None else unit
                values = (label, value, unit or '—',
                          '—' if row.cells is None else f'{row.cells:,}'.replace(',', '\N{NARROW NO-BREAK SPACE}'),
                          row.status or 'Pendiente')
                for column, value in enumerate(values, _NAME):
                    cell = self.table.item(index, column)
                    display = value.replace('·', '·\u200b').replace('/', '/\u200b') if column == _UNIT else value
                    cell.setText(display)
                    if column == _NAME:
                        cell.setToolTip(label)
                    else:
                        cell.setToolTip('\n'.join(part for part in (value, row.detail) if part))
    def set_busy(self, busy, text=''):
        self._busy = bool(busy)
        self.set_status(text)
        self._refresh_actions()

    def set_status(self, text):
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def set_palette(self, key, ramp):
        self._palettes[key] = ramp
        if key == self.current_key():
            self._sync_ramp_menu()

    def set_buffer(self, checked):
        with QSignalBlocker(self.buffer_check):
            self.buffer_check.setChecked(checked)

    def checked_keys(self):
        return tuple(key for index, (key, _, _) in enumerate(self._parameters)
                     if self.table.item(index, _CHECK).checkState() == Qt.Checked)

    def current_key(self):
        row = self.table.currentRow()
        return self._parameters[row][0] if 0 <= row < len(self._parameters) else None

    def focus_key(self, key):
        if key in self._indices:
            self.table.setCurrentCell(self._indices[key], _NAME)

    def _checked_changed(self, item):
        if item.column() == _CHECK:
            self._refresh_actions()
            self._refresh_interpretation()

    def _header_clicked(self, column):
        if column != _CHECK:
            return
        candidates = [self.table.item(i, _CHECK) for i, (key, _, _) in enumerate(self._parameters)
                      if self._rows.get(key, AgroclimateRow()).cells]
        state = (Qt.Checked if any(item.checkState() != Qt.Checked for item in candidates)
                 else Qt.Unchecked)
        with QSignalBlocker(self.table):
            for item in candidates:
                item.setCheckState(state)
        self._refresh_actions()
        self._refresh_interpretation()

    def _refresh_interpretation(self):
        if self.interpretation is None:
            return
        checked = set(self.checked_keys())
        self.interpretation.update_reading(tuple(
            (key, label, unit, self._rows.get(key, AgroclimateRow()))
            for key, label, unit in self._parameters if key in checked))

    def _refresh_actions(self, *_):
        selection = self.checked_keys()
        ready = any(self._rows.get(key, AgroclimateRow()).ready for key in selection)
        current = self._rows.get(self.current_key(), AgroclimateRow())
        self.clip_button.setEnabled(bool(selection) and not self._busy)
        self.export_button.setEnabled(ready and not self._busy)
        self.ramp_button.setEnabled(current.ready and not self._busy)
        self.edit_button.setEnabled(current.ready and current.editable and not self._busy)
        self.buffer_check.setEnabled(any(row.ready for row in self._rows.values()) and not self._busy)
        self._sync_ramp_menu()

    def _sync_ramp_menu(self):
        selected = self._palettes.get(self.current_key(), 'auto')
        for key, action in self._ramp_actions.items():
            action.setChecked(key == selected)

    def _request_ramp(self, ramp):
        key = self.current_key()
        if key is not None:
            self.ramp_requested.emit(key, ramp)

    def _request_edit(self):
        key = self.current_key()
        if key is not None:
            self.edit_requested.emit(key)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_layout()

    def _fit_layout(self):
        margins = self.layout().contentsMargins()
        width = self.contentsRect().width() - margins.left() - margins.right()
        self._fit_toolbar(width)
        header = self.table.horizontalHeader()
        compact = width < 480
        if compact != self._compact_table:
            self._compact_table = compact
            self.table.setColumnHidden(_STATUS, compact)
            self._paint_rows()
        header.resizeSection(_VALUE, max(68, min(160, round(width * .24))))
        header.resizeSection(_UNIT, max(44, min(108, round(width * .16))))
        header.resizeSection(_STATUS, max(72, min(124, round(width * .18))))
        self._fit_timer.start(0)

    def _fit_toolbar(self, width):
        controls = (self.clip_button, self.export_button, self.ramp_button,
                    self.buffer_check, self.edit_button)
        font = self.font()
        fit_key = (width, font.toString())
        if fit_key == self._toolbar_fit_key:
            return
        self._toolbar_fit_key = fit_key
        spacing = self._toolbar.horizontalSpacing()
        sizes = [control.sizeHint().width() for control in controls]
        if self._free_basin:
            points = font.pointSizeF()
            if points <= 0:
                points = font.pixelSize() * 72 / self.logicalDpiY()
            minimum = min(points, 8.25)
            while True:
                font.setPointSizeF(points)
                for control in controls:
                    control.setFont(font)
                sizes = [control.sizeHint().width() for control in controls]
                if sum(sizes) + spacing * (len(controls) - 1) <= width or points <= minimum:
                    break
                points = max(minimum, points - .25)
        for columns in (5, 3, 2, 1):
            needed = sum(max(sizes[i::columns]) for i in range(columns)) + (columns - 1) * spacing
            if width >= needed:
                break
        if columns != self._toolbar_columns:
            self._toolbar_columns = columns
            for control in controls:
                self._toolbar.removeWidget(control)
            for index, control in enumerate(controls):
                row, column = divmod(index, columns)
                self._toolbar.addWidget(control, row, column, Qt.AlignLeft)
            for column in range(6):
                self._toolbar.setColumnStretch(column, int(column == columns))

    def _fit_rows(self):
        metrics = self.table.fontMetrics()
        minimum_rows_height = 0
        for row in range(self.table.rowCount()):
            height = max(metrics.height(), self._info_size)
            for column in (_NAME, _VALUE, _UNIT, _STATUS):
                if self.table.isColumnHidden(column):
                    continue
                width = max(1, self.table.columnWidth(column) - 16)
                text = self.table.item(row, column).text()
                rect = metrics.boundingRect(QRect(0, 0, width, 2048), Qt.TextWordWrap, text)
                height = max(height, rect.height())
            self.table.setRowHeight(row, height + 6)
            if row < 6:
                minimum_rows_height += self.table.rowHeight(row)
        header_height = self.table.horizontalHeader().sizeHint().height()
        table_frame_height = header_height + 2 * self.table.frameWidth()
        # Show more rows when space allows and keep the controls close to the table.
        self.table.setMinimumHeight(table_frame_height + minimum_rows_height)
        self.table.setMaximumHeight(table_frame_height + self.table.verticalHeader().length())
