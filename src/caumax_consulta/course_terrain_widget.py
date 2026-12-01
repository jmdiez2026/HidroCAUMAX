"""Interactive elevation and local slope along the main D8 course."""
import base64

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QGraphicsRectItem, QGraphicsSimpleTextItem,
                               QHBoxLayout, QLabel, QToolTip, QVBoxLayout, QWidget)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject, QgsTask)
from qgis.gui import QgsVertexMarker

from .course_flow_profile import course_centres
from .course_terrain import PROFILE_HEIGHTS, cell_slopes, mean_slopes, read_course_heights, station_range
from .delineation_cleanup import register_overlay, remove_overlay
from .hypsometry import curve_chart_rect


class _ReadTask(QgsTask):
    def __init__(self, path, crs, centres, callback):
        super().__init__('HidroCAUMAX: perfil longitudinal guardado', QgsTask.CanCancel)
        self.path, self.crs, self.centres, self.callback = path, crs, centres, callback
        self.heights = None

    def run(self):
        try:
            self.heights = read_course_heights(self.path, self.crs, self.centres, self.isCanceled)
        except (ValueError, RuntimeError, OSError, InterruptedError):
            return False
        return not self.isCanceled()

    def finished(self, success):
        self.callback(self, success)


class _Plot(QWidget):
    def __init__(self, profile):
        super().__init__(profile)
        self.profile = profile
        self.setMouseTracking(True)
        self.setMinimumSize(320, 260)

    def xy(self, station, value):
        x0, x1, y0, y1 = self.profile.limits
        box = curve_chart_rect(self.rect())
        return QPointF(box.left() + box.width() * (station - x0) / (x1 - x0),
                       box.bottom() - box.height() * (value - y0) / (y1 - y0))

    def paintEvent(self, event):
        profile = self.profile
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), Qt.white)
        painter.setPen(QColor('#203449'))
        if profile.limits is None:
            painter.drawText(self.rect(), Qt.AlignCenter, profile.note)
            return
        box = curve_chart_rect(self.rect())
        x0, x1, y0, y1 = profile.limits
        for fraction in np.linspace(0, 1, 6):
            station, value = x0 + fraction * (x1 - x0), y0 + fraction * (y1 - y0)
            point = self.xy(station, value)
            painter.setPen(QPen(QColor('#d2dfec'), 1, Qt.DashLine))
            painter.drawLine(QPointF(point.x(), box.top()), QPointF(point.x(), box.bottom()))
            painter.drawLine(QPointF(box.left(), point.y()), QPointF(box.right(), point.y()))
            painter.setPen(QColor('#203449'))
            painter.drawText(QRectF(point.x() - 28, box.bottom() + 4, 56, 20),
                             Qt.AlignHCenter, f'{station:.3g}'.replace('.', ','))
            painter.drawText(QRectF(box.left() - 57, point.y() - 10, 52, 20),
                             Qt.AlignRight | Qt.AlignVCenter, f'{value:.4g}'.replace('.', ','))
        painter.drawRect(box)
        painter.drawText(QRectF(box.left(), box.bottom() + 33, box.width(), 18),
                         Qt.AlignCenter, 'Abscisado (km)')
        painter.save()
        painter.translate(16, box.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-box.height() / 2, -10, box.height(), 20),
                         Qt.AlignCenter, profile.axis_title)
        painter.restore()
        painter.save()
        painter.setClipRect(box.adjusted(-1, -1, 1, 1))
        painter.setPen(QPen(QColor('#1482b4'), 2))
        path = QPainterPath()
        connected = False
        for station, value in zip(profile.rows[:, 0], profile.values):
            if np.isfinite(value):
                point = self.xy(station, value)
                if connected:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
                connected = True
            else:
                connected = False
        painter.drawPath(path)
        if profile.selected is not None:
            index = profile.selected
            point = self.xy(profile.rows[index, 0], profile.values[index])
            painter.setPen(QPen(QColor('#b75617'), 2))
            painter.setBrush(QColor('#ffa145'))
            painter.drawEllipse(point, 5, 5)
        painter.restore()

    def _index_at(self, pos):
        box = curve_chart_rect(self.rect())
        if self.profile.limits is None or not box.contains(QPointF(pos)):
            return None
        x0, x1, _, _ = self.profile.limits
        station = x0 + (pos.x() - box.left()) / box.width() * (x1 - x0)
        return self.profile.nearest_station(station)

    def mouseMoveEvent(self, event):
        index = self._index_at(event.pos())
        if index is None:
            QToolTip.hideText()
        else:
            QToolTip.showText(event.globalPos(), self.profile.details(index), self)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            index = self._index_at(event.pos())
            if index is not None:
                self.profile.select(index)
                QToolTip.showText(event.globalPos(), self.profile.details(index), self)

    def leaveEvent(self, event):
        QToolTip.hideText()
        super().leaveEvent(event)


class CourseTerrainWidget(QWidget):
    recovered = pyqtSignal(object, dict, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = np.empty((0, 3))
        self.heights = self.slopes = self.values = np.empty(0)
        self.visible = np.empty(0, dtype=int)
        self.limits = self.selected = None
        self._task = self._canvas = self._viewport = self._marker = self._press = None
        self.analysis = None
        self.note = 'Perfil longitudinal pendiente de cálculo.'
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel('Perfil Longitudinal Curso Principal', self)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title, alignment=Qt.AlignHCenter)
        controls = QHBoxLayout()
        controls.addStretch()
        self.full_check = QCheckBox('L', self)
        self.central_check = QCheckBox('L10-85', self)
        self.slope_check = QCheckBox('Pendiente', self)
        self.full_check.setToolTip('Longitud total del curso principal')
        self.central_check.setToolTip('Del 10 % al 85 % de L desde el cierre')
        self.extent = QButtonGroup(self)
        for check in (self.full_check, self.central_check):
            self.extent.addButton(check)
        self.full_check.setChecked(True)
        for check in (self.full_check, self.central_check, self.slope_check):
            controls.addWidget(check)
        self.extent.buttonClicked.connect(self.refresh)
        self.slope_check.toggled.connect(self.refresh)
        layout.addLayout(controls)
        self.plot = _Plot(self)
        layout.addWidget(self.plot)

    @property
    def axis_title(self):
        return 'Pendiente (m/m)' if self.slope_check.isChecked() else 'Altitud (m)'

    def set_analysis(self, analysis, dem_path, canvas):
        self.clear()
        if analysis is None:
            return
        self.analysis = analysis
        try:
            self.rows = np.asarray(course_centres(analysis.main_course_wkb, analysis.crs_wkt))
        except (ValueError, TypeError, RuntimeError):
            return
        if not len(self.rows):
            return
        packed = analysis.diagnostics.get(PROFILE_HEIGHTS)
        if packed:
            try:
                heights = np.frombuffer(base64.b64decode(packed, validate=True), dtype='<f8')
                if len(heights) == len(self.rows):
                    self._set_heights(heights)
            except ValueError:
                pass
        if len(self.heights) == 0 and dem_path:
            self.note = 'Leyendo el perfil del MDT guardado…'
            self._task = _ReadTask(dem_path, analysis.crs_wkt, self.rows[:, 1:], self._read_finished)
            QgsApplication.taskManager().addTask(self._task)
        self._canvas = canvas
        if canvas is not None:
            self._viewport = canvas.viewport()
            self._viewport.installEventFilter(self)
            canvas.destinationCrsChanged.connect(self._update_marker)
        self.plot.update()

    def _set_heights(self, heights):
        self.heights = heights
        self.slopes = cell_slopes(self.rows[:, 1:], heights)
        self.refresh()

    def _read_finished(self, task, success):
        if task is not self._task:
            return
        self._task = None
        self.note = 'Perfil longitudinal sin cotas disponibles.'
        if success:
            self._set_heights(task.heights)
            metrics = mean_slopes(self.rows[:, 0], self.slopes)
            packed = base64.b64encode(task.heights.astype('<f8', copy=False).tobytes()).decode('ascii')
            self.recovered.emit(self.analysis, metrics, packed)
        self.plot.update()

    def refresh(self, *args):
        self.limits = None
        self.visible = np.empty(0, dtype=int)
        self.values = self.slopes if self.slope_check.isChecked() else self.heights
        if len(self.values) and self.rows[-1, 0] > 0:
            stations = self.rows[:, 0]
            x0, x1 = 0., stations[-1]
            if self.central_check.isChecked():
                x0, x1 = .10 * x1, .85 * x1
            self.visible = np.flatnonzero(station_range(stations, x0, x1) & np.isfinite(self.values))
            if len(self.visible):
                active = self.values[self.visible]
                y0, y1 = active.min(), active.max()
                if y0 == y1:
                    pad = 0.001 if self.slope_check.isChecked() else 1.
                    y0, y1 = y0 - pad, y1 + pad
                self.limits = x0, x1, y0, y1
        self.note = ('Perfil longitudinal sin datos en el tramo seleccionado.'
                     if len(self.values) else 'Perfil longitudinal sin cotas disponibles.')
        if self.selected not in self.visible:
            self.selected = None
        self._update_marker()
        self.plot.update()

    def nearest_station(self, station):
        distances = np.abs(self.rows[self.visible, 0] - station)
        return int(self.visible[distances.argmin()])

    def details(self, index):
        station, altitude, slope = self.rows[index, 0], self.heights[index], self.slopes[index]

        def number(value, figures):
            return f'{value:.{figures}f}'.replace('.', ',') if np.isfinite(value) else 'n.d.'

        return (f'Abscisado {number(station, 3)} km\nAltitud {number(altitude, 2)} m\n'
                f'Pendiente {number(slope, 4)} m/m')

    def select(self, index):
        self.selected = index
        self.plot.update()
        self._update_marker()

    def eventFilter(self, watched, event):
        if watched is self._viewport and self.isVisible() and self.isEnabled() and len(self.visible):
            if event.type() == QEvent.MouseButtonPress:
                self._press = event.pos() if event.button() == Qt.LeftButton else None
            elif event.type() == QEvent.MouseButtonRelease:
                press, self._press = self._press, None
                if press is not None and event.button() == Qt.LeftButton and (event.pos() - press).manhattanLength() <= 4:
                    self._select_map(event.pos())
        return super().eventFilter(watched, event)

    def _transform(self, source, target):
        return QgsCoordinateTransform(source, target, QgsProject.instance())

    def _select_map(self, pos):
        try:
            canvas_crs = self._canvas.mapSettings().destinationCrs()
            native_crs = QgsCoordinateReferenceSystem.fromWkt(self.analysis.crs_wkt)
            operation = self._transform(canvas_crs, native_crs)
            map_transform = self._canvas.getCoordinateTransform()
            point = operation.transform(map_transform.toMapCoordinates(pos.x(), pos.y()))
            near = operation.transform(map_transform.toMapCoordinates(pos.x() + 10, pos.y()))
            distance = np.hypot(self.rows[self.visible, 1] - point.x(),
                                self.rows[self.visible, 2] - point.y())
            best = distance.argmin()
            if distance[best] <= max(point.distance(near), self.analysis.cell_width / 2):
                self.select(int(self.visible[best]))
        except (RuntimeError, ValueError):
            pass

    def _update_marker(self):
        remove_overlay(self._marker)
        self._marker = None
        if self._canvas is None or sip.isdeleted(self._canvas) or self.selected is None:
            return
        try:
            _, x, y = self.rows[self.selected]
            native = QgsCoordinateReferenceSystem.fromWkt(self.analysis.crs_wkt)
            operation = self._transform(native, self._canvas.mapSettings().destinationCrs())
            point = operation.transform(QgsPointXY(x, y))
            self._marker = marker = register_overlay(self._canvas, QgsVertexMarker(self._canvas))
            marker.setCenter(point)
            marker.setColor(QColor('#d06a18'))
            marker.setIconType(QgsVertexMarker.ICON_CROSS)
            marker.setIconSize(15)
            marker.setPenWidth(3)
            background = QGraphicsRectItem(marker)
            background.setPos(10, -52)
            background.setBrush(QColor('white'))
            background.setPen(QPen(QColor('#b75617'), 1))
            background.setAcceptedMouseButtons(Qt.NoButton)
            label = QGraphicsSimpleTextItem(self.details(self.selected), background)
            label.setAcceptedMouseButtons(Qt.NoButton)
            label.setPos(6, 4)
            background.setRect(label.boundingRect().adjusted(0, 0, 12, 8))
        except (RuntimeError, ValueError, TypeError):
            remove_overlay(self._marker)
            self._marker = None

    def unbind_map(self):
        remove_overlay(self._marker)
        self._marker = self._press = None
        if self._canvas is not None and not sip.isdeleted(self._canvas):
            self._canvas.destinationCrsChanged.disconnect(self._update_marker)
        if self._viewport is not None and not sip.isdeleted(self._viewport):
            self._viewport.removeEventFilter(self)
        self._canvas = self._viewport = None

    def clear(self):
        self.unbind_map()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        self.analysis = self.selected = None
        self.rows = np.empty((0, 3))
        self.heights = self.slopes = np.empty(0)
        self.refresh()
