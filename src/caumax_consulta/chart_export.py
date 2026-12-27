"""Compact export control for the on-screen basin charts."""
from pathlib import Path
import subprocess

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QStandardPaths, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPalette
from qgis.PyQt.QtWidgets import (QFileDialog, QHBoxLayout, QMessageBox, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)
from qgis.core import QgsApplication, QgsTask

from .chart_workbook import Worksheet, can_export_xls, export_sheets


_XLS = 'Excel 97-2003 (*.xls)'
_XLSX = 'Libro de Excel (*.xlsx)'


class _ExportTask(QgsTask):
    def __init__(self, path, sheets, finished):
        super().__init__('HidroCAUMAX · Exportar gráfico a Excel', QgsTask.Flags())
        self.path, self.sheets, self.callback = path, sheets, finished
        self.error = ''

    def run(self):
        try:
            export_sheets(self.path, self.sheets)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self.error = str(error)
            return False
        return True

    def finished(self, success):
        self.callback(self, success)


class WorkbookExport(QObject):
    """Save a snapshot of the current workbook from a button or a menu."""
    busy_changed = pyqtSignal(bool)

    def __init__(self, parent, sheets, filename, *, prefer_xls=False):
        super().__init__(parent)
        self.sheets, self.filename = sheets, filename
        self.prefer_xls = prefer_xls
        self._task = None

    @property
    def busy(self):
        return self._task is not None

    def save(self):
        if self.busy:
            return
        sheets = self.sheets()
        if not sheets:
            return
        legacy = can_export_xls(max((sheet.rows for sheet in sheets), key=len))
        formats = [_XLSX, _XLS] if legacy else [_XLSX]
        suffix = '.xlsx'
        if legacy and self.prefer_xls:
            formats.reverse()
            suffix = '.xls'
        parent = self.parent()
        folder = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home())
        path, selected = QFileDialog.getSaveFileName(
            parent, 'Exportar gráfico a Excel', str(Path(folder) / (self.filename + suffix)),
            ';;'.join(formats))
        if not path or sip.isdeleted(self):
            return
        destination = Path(path)
        if destination.suffix.lower() not in ('.xls', '.xlsx'):
            destination = Path(path + ('.xls' if selected == _XLS else '.xlsx'))
        self._task = task = _ExportTask(destination, sheets, self._finished)
        self.busy_changed.emit(True)
        if not QgsApplication.taskManager().addTask(task):
            self._finished(task, False)

    def _finished(self, task, success):
        if sip.isdeleted(self) or task is not self._task:
            return
        self._task = None
        self.busy_changed.emit(False)
        if not success and not sip.isdeleted(self):
            QMessageBox.warning(self.parent(), 'Exportar gráfico a Excel',
                                task.error or 'No se pudo iniciar la exportación.')


class ChartExport(QWidget):
    """Add the export button to the on-screen chart controls."""
    def __init__(self, plot, dataset, filename, controls=None):
        super().__init__(plot.parentWidget())
        self.dataset = dataset
        self._available = False
        self.workbook = WorkbookExport(self, self._sheets, filename)
        self.workbook.busy_changed.connect(self._update_button)
        palette = self.palette()
        palette.setColor(QPalette.Window, QColor('white'))
        self.setPalette(palette)
        self.setAutoFillBackground(True)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        if controls is None:
            controls = QHBoxLayout()
            controls.setContentsMargins(5, 3, 5, 0)
            controls.addStretch()
            layout.addLayout(controls)
        self.button = QPushButton('Exportar XLS', self)
        self.button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.button.setStyleSheet('QPushButton { padding: 0px 5px; min-height: 0px; }')
        self.button.setToolTip('Guardar los datos y el gráfico vinculado en un libro de Excel.')
        self.button.setEnabled(False)
        self.button.clicked.connect(self.workbook.save)
        controls.addWidget(self.button)
        layout.addWidget(plot)

    def set_available(self, available):
        self._available = bool(available)
        self._update_button()

    def _sheets(self):
        dataset = self.dataset()
        return None if dataset is None else (Worksheet('Datos', *dataset),)

    def _update_button(self):
        self.button.setEnabled(self._available and not self.workbook.busy)
