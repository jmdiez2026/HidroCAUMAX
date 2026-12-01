"""Virtualized Qt grid for a copy of a clipped hydrological raster."""
import math
from qgis.PyQt.QtCore import QAbstractTableModel, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QLabel, QTableView, QVBoxLayout


class CropEditModel(QAbstractTableModel):
    message = pyqtSignal(str)

    def __init__(self, grid, parent=None):
        super().__init__(parent)
        self.grid = grid
        self.edits = {}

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
            if (row,col) in self.edits:
                return QColor('#d8efd1')
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role in (Qt.DisplayRole,Qt.EditRole):
            if not valid:
                return '—'
            value = self.edits.get((row,col),self.grid.physical(row,col))
            return format(value,'.15g').replace('.',',')
        return None

    def setData(self,index,value,role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid():
            return False
        row,col = index.row(),index.column()
        if not self.grid.valid[row,col]:
            return False
        try:
            number = float(str(value).strip().replace(',','.'))
            raw = (number-self.grid.offset)/self.grid.scale
            if (not math.isfinite(number) or number < 0
                    or not math.isfinite(raw) or raw == self.grid.nodata):
                raise ValueError()
        except (ValueError,TypeError,OverflowError):
            self.message.emit('Introduce un valor finito, no negativo y representable en mm.')
            return False
        if number == self.grid.physical(row,col):
            self.edits.pop((row,col),None)
        else:
            self.edits[row,col] = number
        self.dataChanged.emit(index,index,[Qt.DisplayRole,Qt.EditRole,Qt.BackgroundRole])
        self.message.emit(f'Celdas modificadas en esta edición: {len(self.edits)}')
        return True


class CropEditorDialog(QDialog):
    def __init__(self,grid,label,parent=None):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Editar ráster ' + label)
        self.resize(820,500)
        layout = QVBoxLayout(self)
        instructions = QLabel('Doble clic sobre una celda válida para editar su valor en mm. Las celdas grises no se pueden editar. Guardar crea una copia independiente y recalcula los estadísticos; Cancelar no modifica nada.')
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        self.model = CropEditModel(grid,self)
        view = QTableView(self)
        view.setModel(self.model)
        view.horizontalHeader().setDefaultSectionSize(92)
        view.verticalHeader().setDefaultSectionSize(24)
        layout.addWidget(view)
        self.status = QLabel('Celdas modificadas en esta edición: 0',self)
        self.model.message.connect(self.status.setText)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel,self)
        buttons.button(QDialogButtonBox.Save).setText('Guardar copia y recalcular')
        buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
