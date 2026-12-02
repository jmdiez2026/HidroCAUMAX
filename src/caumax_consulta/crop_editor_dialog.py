"""Virtualized Qt grid for a copy of a clipped hydrological raster."""
import math
import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QAbstractTableModel, QItemSelection, QItemSelectionModel, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QPushButton, QTableView, QVBoxLayout,
)


INVALID_VALUE_MESSAGE = 'Introduce un valor finito, no negativo y representable en mm.'


class CropEditModel(QAbstractTableModel):
    message = pyqtSignal(str)

    def __init__(self, grid, parent=None):
        super().__init__(parent)
        self.grid = grid
        self.edits = {}
        self.invalid_edits = {}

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
            return f'X: {x:.2f} m · Y: {y:.2f} m' if valid else 'NoData o celda no válida; no editable.'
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
            self.message.emit(INVALID_VALUE_MESSAGE)
            return False
        self._assign(row, col, number)
        self.dataChanged.emit(index,index,[Qt.DisplayRole,Qt.EditRole,Qt.BackgroundRole])
        self._report_edits()
        return True

    def _validate_value(self, value):
        number = float(str(value).strip().replace(',', '.'))
        raw = (number - self.grid.offset) / self.grid.scale
        if (not math.isfinite(number) or number < 0
                or not math.isfinite(raw) or raw == self.grid.nodata):
            raise ValueError(INVALID_VALUE_MESSAGE)
        return number

    def _assign(self, row, col, number):
        self.invalid_edits.pop((row, col), None)
        if number == self.grid.physical(row, col):
            self.edits.pop((row, col), None)
        else:
            self.edits[row, col] = number

    def _report_edits(self):
        self.message.emit(INVALID_VALUE_MESSAGE if self.invalid_edits
                          else f'Celdas modificadas en esta edición: {len(self.edits)}')

    def set_cells(self, mask, value):
        """Validate one value before changing any cell in the selection."""
        rows, columns = np.nonzero(mask & self.grid.valid)
        if not len(rows):
            return False
        try:
            number = self._validate_value(value)
        except (ValueError, TypeError, OverflowError):
            self.message.emit(INVALID_VALUE_MESSAGE)
            return False
        for row, col in zip(rows, columns):
            self._assign(int(row), int(col), number)
        first = self.index(int(rows[0]), int(columns.min()))
        last = self.index(int(rows[-1]), int(columns.max()))
        self.dataChanged.emit(first, last, [Qt.DisplayRole, Qt.EditRole, Qt.BackgroundRole])
        self._report_edits()
        return True


class CropEditorDialog(QDialog):
    def __init__(self,grid,label,parent=None, *, canvas=None, native_crs=None):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Editar ráster ' + label)
        self.resize(820,500)
        self._canvas = canvas
        self._map_tool = None
        self.selection_mask = np.zeros_like(grid.valid, dtype=bool)
        self._first_show = True
        layout = QVBoxLayout(self)
        if canvas is not None and native_crs is not None and native_crs.isValid():
            from .crop_map_tool import CropMapTool
            self._map_tool = CropMapTool(canvas, grid, native_crs)
            self._map_tool.cellsPicked.connect(self._pick_cells)
            self._map_tool.contextRequested.connect(self._request_map_value)
            self._map_tool.editRequested.connect(self._request_map_value)
        help_text = ('En el mapa, haz clic en una celda, usa Ctrl+clic para añadir o quitar celdas '
                     'o arrastra para seleccionar una zona. Haz clic derecho en una celda '
                     'seleccionada para asignar el valor en mm. ' if self._map_tool else '')
        instructions = QLabel(help_text + 'También puedes editar en la tabla. '
                             'Las celdas grises quedan excluidas. Guardar crea una copia y recalcula los estadísticos.')
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        self.model = CropEditModel(grid,self)
        self.view = QTableView(self)
        self.view.setModel(self.model)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.view.horizontalHeader().setDefaultSectionSize(92)
        self.view.verticalHeader().setDefaultSectionSize(24)
        toolbar = QHBoxLayout()
        if self._map_tool is not None:
            self.map_pick = QPushButton('Seleccionar en mapa', self)
            self.map_pick.setCheckable(True)
            self.map_pick.toggled.connect(self._toggle_map_tool)
            self._canvas.mapToolSet.connect(self._map_tool_changed)
            toolbar.addWidget(self.map_pick)
        self.assign_value = QPushButton('Asignar valor…', self)
        self.assign_value.setEnabled(False)
        self.assign_value.clicked.connect(lambda: self._request_value(self))
        toolbar.addWidget(self.assign_value)
        self.selection_status = QLabel('Celdas seleccionadas: 0', self)
        toolbar.addWidget(self.selection_status)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        layout.addWidget(self.view)
        self.view.selectionModel().selectionChanged.connect(self._selection_from_table)
        self.status = QLabel('Celdas modificadas en esta edición: 0',self)
        self.model.message.connect(self.status.setText)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel,self)
        buttons.button(QDialogButtonBox.Save).setText('Guardar copia y recalcular')
        buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def showEvent(self, event):
        super().showEvent(event)
        if self._first_show and self._map_tool is not None:
            self._first_show = False
            self.map_pick.setChecked(True)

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
        active = current is self._map_tool
        blocked = self.map_pick.blockSignals(True)
        self.map_pick.setChecked(active)
        self.map_pick.blockSignals(blocked)

    def _selection_from_table(self, *args):
        mask = np.zeros_like(self.selection_mask)
        for selected in self.view.selectionModel().selection():
            mask[selected.top():selected.bottom() + 1,
                 selected.left():selected.right() + 1] = True
        self.selection_mask = mask & self.model.grid.valid
        if self._map_tool is not None:
            self._map_tool.set_selection(self.selection_mask)
        count = np.count_nonzero(self.selection_mask)
        self.assign_value.setEnabled(bool(count))
        self.selection_status.setText(f'Celdas seleccionadas: {count}')

    def _pick_cells(self, mask, toggle):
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
        if count == 0:
            return
        initial = ''
        if count == 1:
            row, col = np.argwhere(mask)[0]
            initial = self.model.data(self.model.index(int(row), int(col)), Qt.EditRole)
        caption = 'Valor (mm)' if count == 1 else f'Valor para {count} celdas seleccionadas (mm)'
        value, accepted = QInputDialog.getText(parent, 'Editar valor del ráster', caption,
                                               QLineEdit.Normal, initial)
        if accepted and not sip.isdeleted(self) and self.isVisible():
            self.model.set_cells(mask, value)

    def done(self, result):
        if self._map_tool is not None:
            self._toggle_map_tool(False)
            if self._canvas is not None and not sip.isdeleted(self._canvas):
                self._canvas.mapToolSet.disconnect(self._map_tool_changed)
            self._map_tool.dispose()
            self._map_tool.deleteLater()
            self._map_tool = None
        super().done(result)

    def accept(self):
        if self.model.invalid_edits:
            row, col = next(iter(self.model.invalid_edits))
            self.view.setCurrentIndex(self.model.index(row, col))
            self.view.setFocus()
            return
        super().accept()
