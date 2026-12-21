"""Virtualized Qt grid for a copy of a clipped hydrological raster."""
import math
from pathlib import Path
import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import (
    QAbstractTableModel, QEvent, QItemSelection, QItemSelectionModel, QSize, QTimer, Qt, pyqtSignal,
)
from qgis.PyQt.QtGui import QColor, QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit,
    QHBoxLayout, QPushButton, QStyledItemDelegate, QTableView, QVBoxLayout,
)


INVALID_VALUE_MESSAGE = 'Introduce un valor finito, no negativo y representable en mm.'
_COMPACT_BUTTON_STYLE = 'QPushButton { padding: 1px 6px; min-height: 0px; }'
_SAVE_LABEL = 'Guardar copia y recalcular'
_SAVE_LABEL_WRAPPED = 'Guardar copia\ny recalcular'
# Variantes seleccionadas por el usuario: A2, B2 y C2.
_EDITOR_ICONS = {'cells': 2, 'polygon': 2, 'undo': 2}

def _editor_icon(kind):
    return QIcon(str(Path(__file__).with_name('assets') /
                     f'raster_{kind}_{_EDITOR_ICONS[kind]}.svg'))
_NUMERIC_OPERATIONS = {
    'value': ('Asignar un valor (mm)', 'Introduce el nuevo valor en mm.'),
    'add': ('Sumar una cantidad (mm)', 'Introduce una cantidad negativa para restar.'),
    'multiply': ('Multiplicar por un factor', 'Ejemplo: 1,2 multiplica cada valor por 1,2.'),
    'percent': ('Aplicar un porcentaje del valor actual (%)', 'Ejemplo: 110 conserva el 110 % del valor.'),
    'change_percent': ('Aumentar o reducir en un porcentaje (%)', 'Ejemplo: −10 reduce cada valor un 10 %.'),
}
_PERCENTILES = {'p10': 10, 'p50': 50, 'p90': 90}
_REFERENCE_HINT = 'Usa las celdas válidas dentro de la divisoria que quedan fuera de la selección.'


class _CropValueDialog(QDialog):
    def __init__(self, parent, count, initial, apply_operation, *, unit='mm', categories=None, kind=''):
        super().__init__(parent)
        self.setWindowTitle('Editar valores del ráster')
        self.apply_operation = apply_operation
        self.snczi = None
        self._prior_value = initial
        self._operation = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('1 celda seleccionada' if count == 1 else f'{count} celdas seleccionadas'))
        self.operation = QComboBox(self)
        self.operation.setAccessibleName('Operación sobre las celdas seleccionadas')
        self._numeric_operations = dict(_NUMERIC_OPERATIONS)
        if unit != 'mm':
            suffix = f' ({unit})' if unit else ''
            self._numeric_operations['value'] = (f'Asignar un valor{suffix}', 'Introduce el nuevo valor.')
            self._numeric_operations['add'] = (f'Sumar una cantidad{suffix}', _NUMERIC_OPERATIONS['add'][1])
        if categories:
            self._numeric_operations = {'value': ('Asignar una clase', 'Selecciona la nueva clase.')}
        for key, (label, _) in self._numeric_operations.items():
            self.operation.addItem(label, key)
            if key == 'value' and not categories and kind in ('po', 'po500', 'po_internal'):
                self.operation.addItem('Tablas CLC-SNCZI', 'snczi')
        if not categories:
            for key, percentile in _PERCENTILES.items():
                self.operation.addItem(f'Percentil {percentile} de la cuenca', key)
            self.operation.addItem('Media de la cuenca', 'mean')
        layout.addWidget(self.operation)
        self.value = QLineEdit(initial, self)
        self.value.setAccessibleName('Valor de la operación')
        self._value_row = QHBoxLayout()
        self._table_label = QLabel(self)
        self._table_label.setBuddy(self.value)
        self._table_label.hide()
        self._value_row.addWidget(self._table_label)
        self._value_row.addWidget(self.value, 1)
        layout.addLayout(self._value_row)
        self.category = None
        if categories:
            self.category = QComboBox(self)
            self.category.setAccessibleName('Clase de la celda')
            self.category.addItem('Selecciona una clase', '')
            for code, label in categories.items():
                code_text = format(code, 'g')
                self.category.addItem(f'{code_text} · {label}', code_text)
            selected = self.category.findData(initial)
            self.category.setCurrentIndex(max(0, selected))
            layout.addWidget(self.category)
        self.hint = QLabel(self)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.error = QLabel(self)
        self.error.setStyleSheet('color: #992b2b;')
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        self.apply_button = buttons.button(QDialogButtonBox.Ok)
        self.apply_button.setText('Aplicar')
        buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
        for button in buttons.buttons():
            button.setStyleSheet(_COMPACT_BUTTON_STYLE)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.operation.currentIndexChanged.connect(self._update_operation)
        self.value.textEdited.connect(self.error.hide)
        self._update_operation()
        self.value.setText(initial)
        if self.category is None:
            self.value.setFocus()
            self.value.selectAll()
        else:
            self.category.setFocus()

    def _update_operation(self):
        operation = self.operation.currentData()
        if self._operation == 'value':
            self._prior_value = self.value.text()
        leaving_table = self._operation == 'snczi'
        self._operation = operation
        self.error.hide()
        if operation == 'snczi':
            if self.snczi is None:
                from .snczi_selector import SncziSelector
                self.snczi = SncziSelector(self)
                self.layout().insertWidget(self.layout().indexOf(self._value_row), self.snczi, 1)
                self.snczi.changed.connect(self._selection_changed)
            self.snczi.show()
            self._table_label.show()
            self.value.setReadOnly(True)
            self.value.show()
            self._selection_changed()
            self.hint.setText('Elige el P₀ (mm) del grupo A, B, C o D. Vuelve a pulsar la celda para deshacer. '
                              'R indica laboreo a favor de la pendiente y N, según las curvas de nivel.')
            self._resize_for_table(True)
            self.snczi.search.setFocus()
            return
        if leaving_table:
            self.snczi.clear_selection()
            self.snczi.hide()
            self._table_label.hide()
        self.apply_button.setEnabled(True)
        numeric = self._numeric_operations.get(operation)
        self.value.setReadOnly(False)
        self.value.setVisible(numeric is not None and self.category is None)
        self.value.setText(self._prior_value if leaving_table and operation == 'value' else '')
        self.hint.setText(numeric[1] if numeric else _REFERENCE_HINT)
        if leaving_table:
            self._resize_for_table(False)

    def _selection_changed(self):
        value = self.snczi.value
        self._table_label.setText('P₀ anterior (mm)' if value is None else 'P₀ seleccionado (mm)')
        self.value.setText(self._prior_value if value is None else str(value))
        self.apply_button.setEnabled(value is not None)
        self.error.hide()

    def _resize_for_table(self, showing):
        # The operation may open beside the map cursor near a screen edge.
        centre = self.frameGeometry().center()
        screen = self.screen().availableGeometry()
        self.adjustSize()
        if showing:
            self.resize(min(810, screen.width() - 32), min(565, screen.height() - 64))
        frame = self.frameGeometry()
        frame.moveCenter(centre)
        self.move(max(screen.left(), min(frame.left(), screen.right() - frame.width())),
                  max(screen.top(), min(frame.top(), screen.bottom() - frame.height())))

    def accept(self):
        try:
            value = self.value.text() if self.category is None else self.category.currentData()
            if self.category is not None and not value:
                raise ValueError('Selecciona una clase del ráster.')
            operation = self.operation.currentData()
            if operation == 'snczi':
                if self.snczi.value is None:
                    raise ValueError('Selecciona una celda de P₀ en la tabla.')
                operation, value = 'value', str(self.snczi.value)
            self.apply_operation(operation, value)
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            return
        super().accept()


class CropEditModel(QAbstractTableModel):
    message = pyqtSignal(str)

    def __init__(self, grid, parent=None, *, basin_mask=None, unit='mm', minimum=0, categories=None):
        super().__init__(parent)
        self.grid = grid
        self.basin_mask = grid.valid if basin_mask is None else basin_mask & grid.valid
        self.unit = unit
        self.minimum = minimum
        self.categories = dict(categories or ())
        self.invalid_value_message = ('Elige un código de clase del ráster.' if self.categories else
            INVALID_VALUE_MESSAGE if unit == 'mm' and minimum == 0 else
            'Introduce un valor finito y representable en este ráster.')
        self.edits = {}
        self.invalid_edits = {}
        self.patches = None
        if getattr(grid, 'kind', '') in ('po', 'po500', 'po_internal'):
            from .po_polygon_history import PoPatches
            self.patches = PoPatches(self)

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else self.grid.raw.shape[0]

    def columnCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else self.grid.raw.shape[1]

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return str(section + 1)
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
        if self.grid.valid[index.row(),index.column()]:
            flags |= Qt.ItemIsEditable
        return flags

    def data(self,index,role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row,col = index.row(),index.column()
        valid = self.grid.valid[row,col]
        if role == Qt.ToolTipRole:
            gt = self.grid.transform
            x,y = gt[0]+(col+.5)*gt[1],gt[3]+(row+.5)*gt[5]
            if not valid:
                return 'NoData o celda no válida; no editable.'
            value = self.data(index, Qt.DisplayRole)
            class_label = self.categories.get(self.edits.get((row, col), self.grid.physical(row, col)))
            detail = f'{value} · {class_label}' if class_label else f'{value} {self.unit}'.rstrip()
            return f'X: {x:.2f} m · Y: {y:.2f} m\nValor: {detail}'
        if role == Qt.BackgroundRole:
            if not valid:
                return QColor('#e5e5e5')
            if (row, col) in self.invalid_edits:
                return QColor('#ffdede')
            if (row,col) in self.edits:
                return QColor('#d8efd1')
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role in (Qt.DisplayRole,Qt.EditRole):
            if not valid:
                return '—'
            if (row, col) in self.invalid_edits:
                return self.invalid_edits[row, col]
            value = self.edits.get((row,col),self.grid.physical(row,col))
            return format(value,'.15g').replace('.',',')
        return None

    def setData(self,index,value,role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid():
            return False
        row,col = index.row(),index.column()
        if not self.grid.valid[row,col]:
            return False
        entered = str(value).strip()
        try:
            number = self._validate_value(entered)
        except (ValueError,TypeError,OverflowError):
            self.invalid_edits[row, col] = entered
            self.dataChanged.emit(index, index, [Qt.DisplayRole, Qt.EditRole, Qt.BackgroundRole])
            self.message.emit(self.invalid_value_message)
            return False
        if self.patches is not None:
            self.patches.record([row * self.columnCount() + col], number)
        self._assign(row, col, number)
        self.dataChanged.emit(index,index,[Qt.DisplayRole,Qt.EditRole,Qt.BackgroundRole])
        self._report_edits()
        return True

    def _validate_value(self, value):
        number = float(str(value).strip().replace(',', '.'))
        self._validate_values(number)
        return number

    def _validate_values(self, values):
        with np.errstate(over='ignore', invalid='ignore'):
            raw = (values - self.grid.offset) / self.grid.scale
        invalid = ~np.isfinite(values) | ~np.isfinite(raw) | (raw == self.grid.nodata)
        if self.minimum is not None:
            invalid |= values < self.minimum
        if self.categories:
            invalid |= ~np.isin(values, tuple(self.categories))
        if np.any(invalid):
            raise ValueError(self.invalid_value_message)

    def _assign(self, row, col, number):
        self.invalid_edits.pop((row, col), None)
        if number == self.grid.physical(row, col):
            self.edits.pop((row, col), None)
        else:
            self.edits[row, col] = number

    def _report_edits(self):
        self.message.emit(self.invalid_value_message if self.invalid_edits
                          else f'Celdas modificadas en esta edición: {len(self.edits)}')

    def clear_edits(self):
        """Clear pending edits without resetting selection."""
        cells = self.edits.keys() | self.invalid_edits.keys()
        if not cells:
            return
        self.edits.clear()
        self.invalid_edits.clear()
        self._refresh_cells(cells)

    def restore_values(self, values):
        for (row, col), value in values.items():
            self._assign(row, col, value)
        self._refresh_cells(values)

    def _refresh_cells(self, cells):
        rows, columns = zip(*cells)
        first = self.index(min(rows), min(columns))
        last = self.index(max(rows), max(columns))
        self.dataChanged.emit(first, last, [Qt.DisplayRole, Qt.EditRole, Qt.BackgroundRole])
        self._report_edits()

    def _current_values(self, mask):
        grid = self.grid
        if not self.edits:
            return grid.raw[mask] * grid.scale + grid.offset
        values = grid.raw * grid.scale + grid.offset
        for cell, value in self.edits.items():
            values[cell] = value
        return values[mask]

    def _operation_values(self, mask, operation, value):
        if operation in _PERCENTILES or operation == 'mean':
            reference = self.basin_mask & ~mask
            for cell in self.invalid_edits:
                reference[cell] = False
            values = self._current_values(reference)
            if not values.size:
                raise ValueError('No quedan celdas válidas sin seleccionar dentro de la divisoria.')
            if operation in _PERCENTILES:
                return np.percentile(values, _PERCENTILES[operation])
            maximum = np.max(np.abs(values))
            return np.mean(values / maximum) * maximum if maximum else 0.
        try:
            number = float(value.strip().replace(',', '.').replace('−', '-'))
        except ValueError:
            raise ValueError('Introduce un número válido.') from None
        if not math.isfinite(number):
            raise ValueError('Introduce un número finito.')
        if operation == 'value':
            return number
        current = self._current_values(mask)
        with np.errstate(over='ignore', invalid='ignore'):
            if operation == 'add':
                return current + number
            if operation == 'percent':
                number /= 100
            elif operation == 'change_percent':
                number = 1 + number / 100
            if number < 0:
                raise ValueError('El factor resultante debe ser mayor o igual que cero.')
            return current * number

    def apply_operation(self, mask, operation, value, *, vertices=None):
        """Validate every result before staging any change."""
        mask = mask & self.grid.valid
        if not mask.any():
            return
        values = self._operation_values(mask, operation, value)
        self._validate_values(values)
        if self.patches is not None:
            previous = self._current_values(mask) if vertices is not None else None
            self.patches.record(np.flatnonzero(mask), values, vertices, previous)
        self.stage_values(mask, values)

    def stage_values(self, mask, values):
        rows, columns = np.nonzero(mask)
        for row, col, number in zip(rows, columns, np.broadcast_to(values, rows.shape)):
            self._assign(int(row), int(col), float(number))
        first = self.index(int(rows[0]), int(columns.min()))
        last = self.index(int(rows[-1]), int(columns.max()))
        self.dataChanged.emit(first, last, [Qt.DisplayRole, Qt.EditRole, Qt.BackgroundRole])
        self._report_edits()


class _CropCellDelegate(QStyledItemDelegate):
    confirmed = pyqtSignal()

    def eventFilter(self, editor, event):
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, QStyledItemDelegate.NoHint)
            self.confirmed.emit()
            return True
        return super().eventFilter(editor, event)


class CropEditorDialog(QDialog):
    def __init__(self, grid, label, parent=None, *, canvas=None, native_crs=None,
                 basin_mask=None, on_save=None, unit='mm', minimum=0, categories=None):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Editar ráster ' + label)
        self._canvas = canvas
        self._map_tool = None
        self._on_save = on_save
        self.selection_mask = np.zeros_like(grid.valid, dtype=bool)
        self._first_show = True
        self._saving = False
        self._close_after_save = False
        self._initial_values = {}
        self._cell_save_timer = QTimer(self)
        self._cell_save_timer.setSingleShot(True)
        self._cell_save_timer.timeout.connect(self._request_save)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        if canvas is not None and native_crs is not None and native_crs.isValid():
            from .crop_map_tool import CropMapTool
            self._map_tool = CropMapTool(canvas, grid, native_crs)
            self._map_tool.cellsPicked.connect(self._pick_cells)
            self._map_tool.contextRequested.connect(self._request_map_value)
            self._map_tool.editRequested.connect(self._request_map_value)
        help_text = ('Celdas: clic o arrastre rectangular. Ctrl+clic añade o quita una celda; '
                     'Ctrl+arrastrar añade recuadros conservando los solapes. '
                     'Polígono: mantén pulsado el ratón y traza el contorno; selecciona el interior y '
                     'las celdas que corta. Ctrl añade zonas. Clic derecho para editar la selección. ' if self._map_tool else '')
        if self._on_save is None:
            help_text += 'También puedes editar en la tabla. Guardar crea una copia y recalcula los estadísticos. '
        else:
            help_text += ('En la tabla, pulsa Intro para confirmar una celda. '
                          'Aplicar o confirmar crea una copia y actualiza los estadísticos y el mapa. ')
        polygon_editor = self._map_tool is not None and getattr(grid, 'kind', '') in ('po', 'po500', 'po_internal')
        self.polygon_history = None
        if polygon_editor:
            help_text = ('Celdas · Clic o recuadro. Ctrl añade zonas. Polígono · Haz clic o arrastra, '
                         'doble clic o Intro para asignar P₀. Clic derecho quita un punto. Esc borra el trazo. '
                         'Se incluyen las celdas cuyo centro está dentro. ')
        instructions = QLabel(help_text + 'Las celdas grises quedan excluidas.')
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        self.model = CropEditModel(grid, self, basin_mask=basin_mask, unit=unit,
                                   minimum=minimum, categories=categories)
        self.view = QTableView(self)
        self.view.setModel(self.model)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setSelectionBehavior(QAbstractItemView.SelectItems)
        delegate = _CropCellDelegate(self.view)
        delegate.confirmed.connect(self._queue_cell_save)
        self.view.setItemDelegate(delegate)
        horizontal = self.view.horizontalHeader()
        index_width = horizontal.fontMetrics().horizontalAdvance(str(self.model.columnCount()))
        value_width = self.view.fontMetrics().horizontalAdvance('8888,888')
        horizontal.setDefaultSectionSize(max(index_width, value_width) + 10)
        vertical = self.view.verticalHeader()
        row_height = max(vertical.fontMetrics().height(), self.view.fontMetrics().height()) + 4
        vertical.setMinimumSectionSize(row_height)
        vertical.setDefaultSectionSize(row_height)
        self._selection_toolbar = toolbar = QGridLayout()
        selection_buttons = []
        if self._map_tool is not None:
            self.map_pick = QPushButton(_editor_icon('cells'), 'Selección por celdas', self)
            self.map_pick.setIconSize(QSize(16, 16))
            self.map_pick.setAutoDefault(False)
            self.map_pick.setToolTip('Clic: seleccionar una celda. Arrastrar: recuadro. Ctrl+clic añade o quita; Ctrl+arrastrar suma recuadros sin duplicar celdas.')
            self.map_pick.setStyleSheet(_COMPACT_BUTTON_STYLE)
            self.map_pick.setCheckable(True)
            self.map_pick.toggled.connect(lambda active:self._choose_map_mode("rectangle",active))
            self._canvas.mapToolSet.connect(self._map_tool_changed)
            selection_buttons.append(self.map_pick)
            self.freehand_pick = QPushButton(_editor_icon('polygon'), 'Selección por polígono', self)
            self.freehand_pick.setIconSize(QSize(16, 16))
            self.freehand_pick.setAutoDefault(False)
            self.freehand_pick.setStyleSheet(_COMPACT_BUTTON_STYLE)
            self.freehand_pick.setCheckable(True)
            self.freehand_pick.setToolTip('Dibuja el contorno de una zona; selecciona todas las celdas que toca, incluido el interior. Ctrl añade a la selección.')
            self.freehand_pick.toggled.connect(lambda active:self._choose_map_mode("freehand",active))
            selection_buttons.append(self.freehand_pick)
        if polygon_editor:
            self.freehand_pick.setToolTip('Dibuja por puntos o a mano alzada. Doble clic para asignar el P₀ en mm.')
            self.follow_edge = QPushButton('Seguir borde', self)
            self.follow_edge.setCheckable(True)
            self.follow_edge.setAutoDefault(False)
            self.follow_edge.setToolTip('Haz clic dentro de un polígono, sal y vuelve a entrar, o marca dos puntos del borde.')
            self.follow_edge.toggled.connect(self._map_tool.set_follow_edge)
            self.follow_edge.hide()
        self.assign_value = QPushButton('Asignar valor…', self)
        self.assign_value.setStyleSheet(_COMPACT_BUTTON_STYLE)
        self.assign_value.setEnabled(False)
        self.assign_value.clicked.connect(lambda: self._request_value(self))
        self.assign_value.setAutoDefault(False)
        selection_buttons.append(self.assign_value)
        self.undo_edits = QPushButton(_editor_icon('undo'), 'Deshacer', self)
        self.undo_edits.setIconSize(QSize(16, 16))
        self.undo_edits.setToolTip('Restaura los valores que tenía el ráster al abrir esta ventana.')
        self.undo_edits.setStyleSheet(_COMPACT_BUTTON_STYLE)
        self.undo_edits.setAutoDefault(False)
        self.undo_edits.clicked.connect(self._undo_edits)
        selection_buttons.append(self.undo_edits)
        self._selection_columns = len(selection_buttons)
        for column, button in enumerate(selection_buttons):
            toolbar.addWidget(button, 0, column, Qt.AlignLeft)
        self.selection_status = QLabel('Celdas seleccionadas: 0', self)
        self.selection_status.setWordWrap(True)
        toolbar.setColumnStretch(self._selection_columns, 1)
        toolbar.addWidget(self.selection_status, 0, self._selection_columns)
        self._selection_status_on_row = True
        layout.addLayout(toolbar)
        if self._map_tool is not None:
            drawings = QHBoxLayout()
            drawings.setSpacing(4)
            self.drawing = QPushButton('Dibujo', self)
            self.drawing.setCheckable(True)
            self.drawing.setToolTip('Activa/desactiva el dibujo a mano alzada. Los dibujos no modifican el ráster.')
            self.drawing_shape = QComboBox(self)
            self.drawing_shape.addItem('Línea', 'line')
            self.drawing_shape.addItem('Polígono', 'polygon')
            self.drawing_shape.setToolTip('Mantén pulsado el botón izquierdo y dibuja; al soltar se finaliza.')
            self.erase_drawing = QPushButton('Borrar uno',self)
            self.erase_drawing.setCheckable(True)
            self.erase_drawing.setToolTip('Pulsa sobre una línea o dentro de un polígono para borrarlo.')
            self.clear_drawings = QPushButton('Borrar todos',self)
            self.clear_drawings.setToolTip('Borra exclusivamente los dibujos de orientación de HidroCAUMAX.')
            self.drawing_count = QLabel(self)
            for button in (self.drawing,self.erase_drawing,self.clear_drawings):
                button.setStyleSheet(_COMPACT_BUTTON_STYLE)
                button.setAutoDefault(False)
            for widget in (self.drawing,self.drawing_shape,self.erase_drawing,self.clear_drawings,self.drawing_count):
                drawings.addWidget(widget)
            drawings.addStretch()
            layout.addLayout(drawings)
            self.drawing.toggled.connect(lambda active:self._choose_map_mode(self.drawing_shape.currentData(),active))
            self.drawing_shape.currentIndexChanged.connect(lambda _:self._choose_map_mode(self.drawing_shape.currentData(),True) if self.drawing.isChecked() else None)
            self.erase_drawing.toggled.connect(lambda active:self._choose_map_mode("erase",active))
            self.clear_drawings.clicked.connect(self._map_tool.clear_drawings)
            self._map_tool.sketchChanged.connect(self._update_drawings)
            self._map_tool.message.connect(lambda message:self.status.setText(message))
            self._update_drawings(self._map_tool.sketch.count())
        if polygon_editor:
            from .po_polygon_history import PoPolygonHistory
            self.polygon_history = PoPolygonHistory(self)
            self.polygon_table = self.polygon_history.table
            self.polygon_modify = self.polygon_history.modify
            self.polygon_toggle = self.polygon_history.toggle
            drawings.insertWidget(0, self.follow_edge)
            tables = QHBoxLayout()
            tables.addWidget(self.view, 1)
            tables.addWidget(self.polygon_history)
            layout.addLayout(tables, 1)
        else:
            layout.addWidget(self.view)
        self.view.selectionModel().selectionChanged.connect(self._selection_from_table)
        self.status = QLabel('Celdas modificadas en esta edición: 0',self)
        self.status.setWordWrap(True)
        self.model.message.connect(self.status.setText)
        layout.addWidget(self.status)
        self._footer = footer = QGridLayout()
        footer.setColumnStretch(0, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save, self)
        self._save_button = save = buttons.button(QDialogButtonBox.Save)
        save.setAccessibleName(_SAVE_LABEL)
        buttons.accepted.connect(self._save_and_close)
        footer.addWidget(buttons, 0, 1, Qt.AlignRight)
        self._cancel_button = cancel = QPushButton('Cancelar', self)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel, 0, 2)
        for button in (save, cancel):
            button.setStyleSheet(_COMPACT_BUTTON_STYLE)
        layout.addLayout(footer)
        save.setText(_SAVE_LABEL_WRAPPED)
        wrapped_footer_width = save.sizeHint().width()
        save.setText(_SAVE_LABEL)
        self._unwrapped_footer_width = save.sizeHint().width()
        self._cancel_on_row = True
        self._selection_buttons_width = sum(button.sizeHint().width() for button in selection_buttons)
        self._selection_buttons_width += toolbar.horizontalSpacing() * (self._selection_columns - 1)
        margins = layout.contentsMargins()
        self.setMinimumWidth(max(self._selection_buttons_width, wrapped_footer_width) + margins.left() + margins.right())
        self.resize(round(parent.width() * .6) if parent is not None else 820, 500)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        margins = self.layout().contentsMargins()
        available = event.size().width() - margins.left() - margins.right()
        toolbar = self._selection_toolbar
        status_width = self.selection_status.fontMetrics().horizontalAdvance('seleccionadas: 000')
        status_on_row = self._selection_buttons_width + toolbar.horizontalSpacing() + status_width <= available
        if status_on_row != self._selection_status_on_row:
            self._selection_status_on_row = status_on_row
            toolbar.removeWidget(self.selection_status)
            columns = self._selection_columns
            if status_on_row:
                toolbar.addWidget(self.selection_status, 0, columns)
            else:
                toolbar.addWidget(self.selection_status, 1, 0, 1, columns + 1)

        label = _SAVE_LABEL if self._unwrapped_footer_width <= available else _SAVE_LABEL_WRAPPED
        if self._save_button.text() != label:
            self._save_button.setText(label)
        footer = self._footer
        cancel_width = self._cancel_button.sizeHint().width() + footer.horizontalSpacing()
        cancel_on_row = self._unwrapped_footer_width + cancel_width <= available
        if cancel_on_row != self._cancel_on_row:
            self._cancel_on_row = cancel_on_row
            footer.removeWidget(self._cancel_button)
            if cancel_on_row:
                footer.addWidget(self._cancel_button, 0, 2)
            else:
                footer.addWidget(self._cancel_button, 1, 1, 1, 2, Qt.AlignRight)

    def _undo_edits(self):
        # A cell editor commits on losing focus. Include that value in the reset.
        self._cell_save_timer.stop()
        self.undo_edits.setFocus(Qt.OtherFocusReason)
        self.model.clear_edits()
        patches = self.model.patches
        if patches is not None and patches.state != patches.initial:
            previous = patches.rows()
            patches.load(patches.initial)
            self.model.grid.polygon_history = patches.state
            if self.polygon_history:
                self._map_tool.clear_polygon()
                self.polygon_history.refresh()
            if not self._initial_values and self._on_save and previous:
                cell = tuple(map(int, np.unravel_index(patches.indices(previous[0])[0], self.model.grid.raw.shape)))
                self.model.edits[cell] = self.model.grid.physical(*cell)
                self._request_save()
        if self._initial_values:
            self.model.restore_values(self._initial_values)
            self._request_save()

    def _queue_cell_save(self):
        # Let the table finish closing the cell before disabling it during writing.
        self._cell_save_timer.start(0)

    def _request_save(self):
        if (self._on_save is not None and self.isVisible() and not self._saving
                and not self.model.invalid_edits and self.model.edits):
            self._on_save(self)

    def _save_and_close(self):
        if self._on_save is None or self.model.invalid_edits or not self.model.edits:
            self.accept()
            return
        self._close_after_save = True
        self._request_save()

    def set_saving(self, saving):
        self._saving = saving
        if self.polygon_history:
            self.polygon_history.setEnabled(not saving)
            self.follow_edge.setEnabled(not saving and any(row['enabled'] for row in self.polygon_history.rows))
        self.view.setEnabled(not saving)
        self.assign_value.setEnabled(not saving and bool(self.selection_mask.any()))
        self.undo_edits.setEnabled(not saving)
        self._save_button.setEnabled(not saving)
        if self._map_tool is not None:
            for control in (self.map_pick,self.freehand_pick,self.drawing,
                            self.drawing_shape,self.erase_drawing,self.clear_drawings):
                control.setEnabled(not saving)
            self._map_tool.suspended = saving
            if saving:
                self._map_tool._clear_drag()
            self._update_drawings(self._map_tool.sketch.count())
        if saving:
            self.status.setText('Guardando copia y recalculando los estadísticos…')
        else:
            self.model._report_edits()

    def use_saved_grid(self, grid):
        for cell, value in self.model.edits.items():
            initial = self._initial_values.get(cell, self.model.grid.physical(*cell))
            if value == initial:
                self._initial_values.pop(cell, None)
            else:
                self._initial_values[cell] = initial
        self.model.grid = grid
        self.model.clear_edits()
        self.set_saving(False)
        self.status.setText('Copia guardada. Estadísticos y mapa actualizados.')
        if self._close_after_save:
            self._close_after_save = False
            self.accept()

    def save_failed(self):
        self._close_after_save = False
        self.set_saving(False)

    def showEvent(self, event):
        super().showEvent(event)
        if self._first_show and self._map_tool is not None:
            self._first_show = False
            # Do not rely on a button signal: activate the map tool directly.
            self._choose_map_mode('rectangle', True)

    def _update_drawings(self, count):
        self.drawing_count.setText(f'Dibujos: {count}')
        self.erase_drawing.setEnabled(not self._saving and bool(count))
        self.clear_drawings.setEnabled(not self._saving and bool(count))
        if not count and self.erase_drawing.isChecked():
            self._choose_map_mode('erase',False)

    def _choose_map_mode(self, mode, active):
        tool = self._map_tool
        if tool is None:
            return
        if active:
            tool.set_mode(mode)
            self._toggle_map_tool(True)
        elif tool.mode == mode:
            self._toggle_map_tool(False)
        self._map_tool_changed(self._canvas.mapTool(), None)

    def _toggle_map_tool(self, active):
        canvas, tool = self._canvas, self._map_tool
        if canvas is None or sip.isdeleted(canvas) or tool is None:
            return
        if active and canvas.mapTool() is not tool:
            previous = canvas.mapTool()
            # A second basin can have its own editor. Restore the regular
            # QGIS tool even if the first editor closes in the meantime.
            tool.previous_tool = previous.previous_tool if isinstance(previous, type(tool)) else previous
            canvas.setMapTool(tool)
        elif not active and canvas.mapTool() is tool:
            previous, tool.previous_tool = tool.previous_tool, None
            if previous is not None and not sip.isdeleted(previous):
                canvas.setMapTool(previous)
            else:
                canvas.unsetMapTool(tool)

    def _map_tool_changed(self, current, _previous):
        active = current is self._map_tool and self._map_tool is not None
        mode = self._map_tool.mode if active else None
        for button,checked in ((self.map_pick,mode=="rectangle"),
                (self.freehand_pick,mode=="freehand"),(self.drawing,mode in ("line","polygon")),
                (self.erase_drawing,mode=="erase")):
            blocked = button.blockSignals(True)
            button.setChecked(checked)
            button.blockSignals(blocked)
        if self.polygon_history:
            self.follow_edge.setVisible(mode == 'freehand')
            self.polygon_history.setVisible(mode == 'freehand' and bool(self.polygon_history.rows))

    def keyPressEvent(self, event):
        if self.polygon_history and self._map_tool and self._map_tool.has_polygon:
            if event.key() == Qt.Key_Escape:
                self._map_tool.clear_polygon()
                return
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self._map_tool.complete_polygon()
                return
        super().keyPressEvent(event)

    def ask_polygon_value(self, mask, apply, initial=None):
        # Keep all existing P₀ operations, including the CLC-SNCZI reference tables.
        text = str(initial).replace('.', ',') if isinstance(initial, (int, float)) else ''
        dialog = _CropValueDialog(self, int(mask.sum()), text, apply, kind=self.model.grid.kind)
        dialog.setWindowTitle('Asignar P₀ al polígono · mm')
        result = dialog.exec()
        if not sip.isdeleted(dialog):
            dialog.deleteLater()
        return result == QDialog.Accepted and not sip.isdeleted(self)

    def _selection_from_table(self, *args):
        mask = np.zeros_like(self.selection_mask)
        for selected in self.view.selectionModel().selection():
            mask[selected.top():selected.bottom() + 1,
                 selected.left():selected.right() + 1] = True
        self.selection_mask = mask & self.model.grid.valid
        if self._map_tool is not None:
            self._map_tool.set_selection(self.selection_mask)
        count = np.count_nonzero(self.selection_mask)
        self.assign_value.setEnabled(not self._saving and bool(count))
        self.selection_status.setText(f'Celdas seleccionadas: {count}')

    def _pick_cells(self, mask, toggle):
        if self._saving:
            return
        mask = self.selection_mask ^ mask if toggle else mask
        selection = QItemSelection()
        anchor = None
        for row in np.flatnonzero(mask.any(axis=1)):
            edges = np.flatnonzero(np.diff(mask[row], prepend=False, append=False))
            for start, stop in edges.reshape(-1, 2):
                first, last = self.model.index(int(row), int(start)), self.model.index(int(row), int(stop - 1))
                selection.select(first, last)
                if anchor is None:
                    anchor = first
        selected = self.view.selectionModel()
        selected.select(selection, QItemSelectionModel.ClearAndSelect)
        if anchor is not None:
            selected.setCurrentIndex(anchor, QItemSelectionModel.NoUpdate)
            self.view.scrollTo(anchor)

    def _request_map_value(self, _position):
        self._request_value(self._canvas)

    def _request_value(self, parent):
        mask = self.selection_mask
        count = np.count_nonzero(mask)
        if self._saving or count == 0:
            return
        initial = ''
        if count == 1:
            row, col = np.argwhere(mask)[0]
            initial = self.model.data(self.model.index(int(row), int(col)), Qt.EditRole)

        def apply(operation, value):
            if not sip.isdeleted(self) and self.isVisible():
                self.model.apply_operation(mask, operation, value)

        dialog = _CropValueDialog(parent, count, initial, apply,
                                  unit=self.model.unit, categories=self.model.categories,
                                  kind=getattr(self.model.grid, 'kind', ''))
        result = dialog.exec()
        if not sip.isdeleted(dialog):
            dialog.deleteLater()
        if result == QDialog.Accepted and not sip.isdeleted(self):
            self._request_save()

    def done(self, result):
        self._cell_save_timer.stop()
        if self._map_tool is not None:
            self._toggle_map_tool(False)
            if self._canvas is not None and not sip.isdeleted(self._canvas):
                self._canvas.mapToolSet.disconnect(self._map_tool_changed)
            self._map_tool.dispose()
            self._map_tool.deleteLater()
            self._map_tool = None
        super().done(result)

    def accept(self):
        if self._saving:
            return
        if self.model.invalid_edits:
            row, col = next(iter(self.model.invalid_edits))
            self.view.setCurrentIndex(self.model.index(row, col))
            self.view.setFocus()
            return
        super().accept()
