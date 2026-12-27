"""Compact export control for the on-screen basin charts."""
from pathlib import Path
import subprocess

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QStandardPaths
from qgis.PyQt.QtGui import QColor, QPalette
from qgis.PyQt.QtWidgets import (QFileDialog, QHBoxLayout, QMessageBox, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)
from qgis.core import QgsApplication, QgsTask

from .chart_workbook import can_export_xls, export_workbook


_XLS = 'Excel 97-2003 (*.xls)'
_XLSX = 'Libro de Excel (*.xlsx)'


class _ExportTask(QgsTask):
    def __init__(self, path, dataset, finished):
        super().__init__('HidroCAUMAX · Exportar gráfico a Excel', QgsTask.Flags())
        self.path, self.dataset, self.callback = path, dataset, finished
        self.error = ''

    def run(self):
        try:
            export_workbook(self.path, *self.dataset)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self.error = str(error)
            return False
        return True

    def finished(self, success):
        self.callback(self, success)


class ChartExport(QWidget):
    """Add the export button to the controls or let the plot position it."""
    def __init__(self, plot, dataset, filename, controls=None, *, inside_plot=False):
        super().__init__(plot.parentWidget())
        self.dataset, self.filename = dataset, filename
        self._available = False
        self._task = None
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
        if controls is None and not inside_plot:
            controls = QHBoxLayout()
            controls.setContentsMargins(5, 3, 5, 0)
            controls.addStretch()
            layout.addLayout(controls)
        self.button = QPushButton('Exportar XLS', plot if inside_plot else self)
        self.button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.button.setStyleSheet('QPushButton { padding: 0px 5px; min-height: 0px; }')
        self.button.setToolTip('Guardar los datos y el gráfico vinculado en un libro de Excel.')
        self.button.setEnabled(False)
        self.button.clicked.connect(self._export)
        if not inside_plot:
            controls.addWidget(self.button)
        layout.addWidget(plot)

    def set_available(self, available):
        self._available = bool(available)
        self.button.setEnabled(self._available and self._task is None)

    def _export(self):
        dataset = self.dataset()
        if dataset is None or self._task is not None:
            return
        legacy = can_export_xls(dataset[1])
        filters = f'{_XLSX};;{_XLS}' if legacy else _XLSX
        folder = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home())
        path, selected = QFileDialog.getSaveFileName(
            self, 'Exportar gráfico a Excel', str(Path(folder) / (self.filename + '.xlsx')),
            filters)
        if not path:
            return
        destination = Path(path)
        if destination.suffix.lower() not in ('.xls', '.xlsx'):
            destination = Path(path + ('.xls' if selected == _XLS else '.xlsx'))
        self._task = task = _ExportTask(destination, dataset, self._finished)
        self.button.setEnabled(False)
        if not QgsApplication.taskManager().addTask(task):
            self._finished(task, False)

    def _finished(self, task, success):
        if sip.isdeleted(self) or task is not self._task:
            return
        self._task = None
        self.button.setEnabled(self._available)
        if not success:
            QMessageBox.warning(self, 'Exportar gráfico a Excel', task.error or 'No se pudo iniciar la exportación.')
