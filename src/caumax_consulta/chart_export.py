"""Image and workbook export and common navigation for on-screen charts."""
from pathlib import Path
import subprocess

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QBuffer, QEvent, QIODevice, QMimeData, QObject, QPoint, QStandardPaths, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPalette, QPixmap, QRegion
from qgis.PyQt.QtWidgets import (
    QApplication, QDialog, QFileDialog, QGraphicsScene, QGraphicsView,
    QHBoxLayout, QMenu, QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget)
from qgis.core import QgsApplication, QgsTask

from .chart_workbook import Worksheet, can_export_xls, export_sheets


_XLS = 'Excel 97-2003 (*.xls)'
_XLSX = 'Libro de Excel (*.xlsx)'


def _documents():
    return Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home())


def _dataset_sheets(dataset):
    return None if dataset is None else (Worksheet('Datos', *dataset),)


def chart_image(plot, *, draw_children=True):
    """Render the chart widget with three pixels per logical pixel."""
    image = QImage(max(1, plot.width()) * 3, max(1, plot.height()) * 3,
                   QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.white)
    painter = QPainter(image)
    painter.scale(3, 3)
    flags = QWidget.DrawWindowBackground | QWidget.DrawChildren if draw_children else QWidget.DrawWindowBackground
    plot.render(painter, QPoint(), QRegion(), flags)
    painter.end()
    return image


class _ChartViewer(QGraphicsView):
    def __init__(self, image, parent):
        super().__init__(parent)
        scene = QGraphicsScene(self)
        scene.addPixmap(QPixmap.fromImage(image))
        self.setScene(scene)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.ScrollHandDrag)

    def fit(self):
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def zoom(self, step):
        factor = 1.25 ** step
        if 0.02 <= self.transform().m11() * factor <= 5:
            self.scale(factor, factor)

    def wheelEvent(self, event):
        self.zoom(event.angleDelta().y() / 120 or event.pixelDelta().y() / 30)
        event.accept()


class ChartContextMenu(QObject):
    """Expose the same chart actions for wrapped and standalone widgets."""
    def __init__(self, plot, filename, *, dataset=None, workbook=None, available=None,
                 render=None, extra_actions=None):
        super().__init__(plot)
        self.plot = plot
        self.filename = filename
        self.available = available or (lambda: True)
        self.render = render or (lambda: chart_image(plot))
        self.extra_actions = extra_actions
        self.workbook = workbook
        if self.workbook is None and dataset is not None:
            self.workbook = WorkbookExport(plot, lambda: _dataset_sheets(dataset()), filename,
                                           prefer_xls=True)
        plot.installEventFilter(self)

    def build_menu(self):
        menu = QMenu(self.plot)
        if self.extra_actions:
            self.extra_actions(menu)
            menu.addSeparator()
        menu.addAction('Guardar imagen', self.save_image)
        menu.addAction('Copiar', self.copy)
        export = menu.addAction('Exportar XLS')
        export.setEnabled(bool(self.workbook and self.available() and not self.workbook.busy))
        if self.workbook:
            export.triggered.connect(self.workbook.save)
        menu.addAction('Zoom/Desplazar', self.navigate)
        return menu

    def eventFilter(self, watched, event):
        if watched is self.plot and event.type() == QEvent.ContextMenu:
            menu = self.build_menu()
            menu.aboutToHide.connect(menu.deleteLater)
            menu.popup(event.globalPos())
            return True
        return super().eventFilter(watched, event)

    def save_image(self):
        path, _ = QFileDialog.getSaveFileName(
            self.plot, 'Guardar imagen', str(_documents() / (self.filename + '.png')),
            'Imagen PNG (*.png)')
        if not path or sip.isdeleted(self):
            return
        if Path(path).suffix.lower() != '.png':
            path += '.png'
        if not self.render().save(path, 'PNG'):
            QMessageBox.warning(self.plot, 'Guardar imagen', 'No se pudo guardar la imagen.')

    def copy(self):
        image = self.render()
        mime = QMimeData()
        mime.setImageData(image)
        with_png = QBuffer()
        if with_png.open(QIODevice.WriteOnly) and image.save(with_png, 'PNG'):
            mime.setData('image/png', with_png.data())
        QApplication.clipboard().setMimeData(mime)

    def navigate(self):
        dialog = QDialog(self.plot)
        dialog.setWindowTitle(f'{self.filename} · Zoom/Desplazar')
        layout = QVBoxLayout(dialog)
        view = _ChartViewer(self.render(), dialog)
        layout.addWidget(view)
        controls = QHBoxLayout()
        for label, callback in (
                ('−', lambda: view.zoom(-1)), ('+', lambda: view.zoom(1)),
                ('Encajar', view.fit), ('Cerrar', dialog.reject)):
            button = QPushButton(label, dialog)
            button.clicked.connect(callback)
            controls.addWidget(button)
        layout.addLayout(controls)
        dialog.resize(900, 600)
        dialog.exec_()
        if not sip.isdeleted(dialog):
            dialog.deleteLater()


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
        path, selected = QFileDialog.getSaveFileName(
            parent, 'Exportar gráfico a Excel', str(_documents() / (self.filename + suffix)),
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
    def __init__(self, plot, dataset, filename, controls=None, *, render=None, show_button=True):
        super().__init__(plot.parentWidget())
        self.dataset = dataset
        self._available = False
        self.workbook = WorkbookExport(self, self._sheets, filename)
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
        self.button = None
        if show_button:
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
            self.workbook.busy_changed.connect(self._update_button)
            controls.addWidget(self.button)
        layout.addWidget(plot)
        self.menu = ChartContextMenu(plot, filename, workbook=self.workbook,
                                     available=lambda: self._available, render=render)

    def set_available(self, available):
        self._available = bool(available)
        self._update_button()

    def _sheets(self):
        return _dataset_sheets(self.dataset())

    def _update_button(self):
        if self.button is not None:
            self.button.setEnabled(self._available and not self.workbook.busy)
