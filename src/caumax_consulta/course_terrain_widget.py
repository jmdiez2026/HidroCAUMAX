"""Interactive elevation and local slope along the main D8 course."""
import base64
import math

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QGraphicsRectItem, QGraphicsSimpleTextItem,
                               QHBoxLayout, QLabel, QSizePolicy, QToolTip, QVBoxLayout, QWidget)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject, QgsTask)
from qgis.gui import QgsVertexMarker

from .course_flow_profile import _integer_tick_step, course_centres
from .course_terrain import PROFILE_HEIGHTS, cell_slopes, mean_slopes, read_course_heights, station_range
from .delineation_cleanup import register_overlay, remove_overlay


def _integer_ticks(lower, upper, step):
    return range(math.ceil(lower / step) * step, math.floor(upper) + 1, step)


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

    def horizontal_ticks(self, box=None):
        x0, x1 = self.profile.limits[:2]
        box = self.chart_rect() if box is None else box
        label_space = max(25, self.fontMetrics().horizontalAdvance(str(math.ceil(x1))) + 12)
        divisions = max(1, min(20, int(box.width() / label_space)))
        return _integer_ticks(x0, x1, _integer_tick_step(x1 - x0, divisions))

    def vertical_ticks(self):
        y0, y1 = self.profile.limits[2:]
        if self.profile.slope_check.isChecked():
            return np.linspace(y0, y1, 6)
        return _integer_ticks(y0, y1, _integer_tick_step(y1 - y0, 7))

    def _vertical_label(self, value):
        if self.profile.slope_check.isChecked():
            return f'{value:.4g}'.replace('.', ',')
        return str(value)

    def chart_rect(self):
        metrics = self.fontMetrics()
        line_height = metrics.height()
        top = self.profile.slope_check.sizeHint().height() + 10
        left, right = line_height + 14, 12
        if self.profile.limits is not None:
            left += max((metrics.horizontalAdvance(self._vertical_label(value))
                         for value in self.vertical_ticks()), default=0)
            right = max(right, metrics.horizontalAdvance(str(math.ceil(self.profile.limits[1]))) // 2 + 5)
        return QRectF(self.rect()).adjusted(left, top, -right, -(2 * line_height + 10))

    def xy(self, station, value, box=None):
        x0, x1, y0, y1 = self.profile.limits
        box = self.chart_rect() if box is None else box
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
        box = self.chart_rect()
        x0, x1, y0, _ = profile.limits
        horizontal = self.horizontal_ticks(box)
        vertical = self.vertical_ticks()
        metrics = self.fontMetrics()
        line_height = metrics.height()
        painter.setPen(QPen(QColor('#d2dfec'), 1, Qt.DashLine))
        # A short reach can contain fewer than five labelled whole kilometres.
        # Retain guides at that scale while keeping every label in whole km.
        guides = horizontal if len(horizontal) >= 5 else (*np.linspace(x0, x1, 9)[1:-1], *horizontal)
        for station in guides:
            x = self.xy(station, y0, box).x()
            painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
        for value in vertical:
            y = self.xy(x0, value, box).y()
            painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
        painter.setPen(QColor('#203449'))
        for station in horizontal:
            x = self.xy(station, y0, box).x()
            label = str(station)
            width = metrics.horizontalAdvance(label) + 6
            painter.drawLine(QPointF(x, box.bottom()), QPointF(x, box.bottom() + 3))
            painter.drawText(QRectF(x - width / 2, box.bottom() + 3, width, line_height),
                             Qt.AlignCenter, label)
        label_left = line_height + 8
        for value in vertical:
            y = self.xy(x0, value, box).y()
            painter.drawLine(QPointF(box.left() - 3, y), QPointF(box.left(), y))
            painter.drawText(QRectF(label_left, y - line_height / 2, box.left() - label_left - 5, line_height),
                             Qt.AlignRight | Qt.AlignVCenter, self._vertical_label(value))
        painter.drawRect(box)
        painter.drawText(QRectF(box.left(), box.bottom() + line_height + 5, box.width(), line_height),
                         Qt.AlignCenter, 'Abscisado (km)')
        painter.save()
        painter.translate(line_height / 2 + 3, box.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-box.height() / 2, -line_height / 2, box.height(), line_height),
                         Qt.AlignCenter, profile.axis_title)
        painter.restore()
        painter.save()
        painter.setClipRect(box.adjusted(-1, -1, 1, 1))
        painter.setPen(QPen(QColor('#1482b4'), 2))
        path = QPainterPath()
        connected = False
        for station, value in zip(profile.rows[:, 0], profile.values):
            if np.isfinite(value):
                point = self.xy(station, value, box)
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
            point = self.xy(profile.rows[index, 0], profile.values[index], box)
            painter.setPen(QPen(QColor('#b75617'), 2))
            painter.setBrush(QColor('#ffa145'))
            painter.drawEllipse(point, 5, 5)
        painter.restore()

    def _index_at(self, pos):
        box = self.chart_rect()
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
        layout.setSpacing(3)
        title = QLabel('Perfil Longitudinal Curso Principal', self)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        title.setAlignment(Qt.AlignCenter)
        title.setWordWrap(True)
        title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(title)
        self.plot = _Plot(self)
        self.plot.setStyleSheet('QCheckBox { background-color: white; }')
        plot_layout = QVBoxLayout(self.plot)
        plot_layout.setContentsMargins(6, 4, 8, 0)
        plot_layout.setSpacing(0)
        controls = QHBoxLayout()
        controls.setSpacing(9)
        controls.addStretch()
        self.full_check = QCheckBox('L', self.plot)
        self.central_check = QCheckBox('L10-85', self.plot)
        self.slope_check = QCheckBox('Pendiente', self.plot)
        self.full_check.setToolTip('Longitud total del curso principal')
        self.central_check.setToolTip('Del 10 % al 85 % de L desde el cierre')
        self.extent = QButtonGroup(self)
        for check in (self.full_check, self.central_check):
            self.extent.addButton(check)
        self.full_check.setChecked(True)
        for check in (self.full_check, self.central_check, self.slope_check):
            controls.addWidget(check)
        self.extent.buttonClicked.connect(self.refresh)
        self.slope_check.toggled.connect(self._use_slope)
        plot_layout.addLayout(controls)
        plot_layout.addStretch()
        layout.addWidget(self.plot)

    def fit_width(self, width):
        height = max(190, min(260, round(width * .62)))
        compact = width < 500
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum if compact else QSizePolicy.Preferred)
        self.plot.setMinimumSize(260, height)
        self.plot.setMaximumHeight(height if compact else 16777215)

    @property
    def axis_title(self):
        return 'Pendiente (m/m)' if self.slope_check.isChecked() else 'Altitud (m)'

    def _use_slope(self, checked):
        if checked:
            self.full_check.setChecked(True)
        self.refresh()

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
        slope = self.slope_check.isChecked()
        self.values = self.slopes if slope else self.heights
        if len(self.values) and self.rows[-1, 0] > 0:
            stations = self.rows[:, 0]
            x0, x1 = 0., stations[-1]
            if self.central_check.isChecked():
                x0, x1 = .10 * x1, .85 * x1
            finite = np.isfinite(self.values)
            self.visible = np.flatnonzero(station_range(stations, x0, x1) & finite)
            if len(self.visible):
                active = self.values[finite]
                y0, y1 = active.min(), active.max()
                if not slope:
                    y0, y1 = math.floor(y0), math.ceil(y1)
                if y0 == y1:
                    pad = 0.001 if slope else 1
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
