"""Interactive elevation and local slope along the main D8 course."""
import base64
from itertools import zip_longest
import math

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QFontInfo, QFontMetrics, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QLabel, QSizePolicy,
                                 QStyle, QToolTip, QVBoxLayout, QWidget)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsGeometry, QgsPointXY, QgsProject, QgsTask, QgsWkbTypes)
from qgis.gui import QgsRubberBand, QgsVertexMarker

from .chart_export import ChartExport
from .hypsometry_map import ChartMapClicks
from .chart_workbook import Chart, Series
from .course_flow_profile import _integer_tick_step, course_centres
from .course_terrain import (CENTRAL_SLOPE, MEAN_SLOPE, PROFILE_HEIGHTS, cell_slopes,
                             mean_slopes, read_course_heights)
from .course_terrain_table import ProfileTables
from .delineation_cleanup import register_overlay, remove_overlay
from .morphology_viewer import chart_control_font, chart_viewer_button, place_chart_button
from .native_decimal import format_decimal


FULL_COLOR = '#1482b4'
CENTRAL_COLOR = '#227345'
HIGHLIGHT_COLOR = '#7536a6'
ENDPOINT_COLOR = '#ffdb4d'
PROFILE_LINE_WIDTH = 2
MAX_VERTICAL_DIVISIONS = 11


def _integer_ticks(lower, upper, step):
    return range(math.ceil(lower / step) * step, math.floor(upper) + 1, step)


def _vertical_bounds(values):
    finite = values[np.isfinite(values)]
    if not len(finite):
        return None
    return float(finite.min()), float(finite.max())


def _interpolated_sample(samples, index, fraction):
    start = samples[index]
    return start + fraction * (samples[index + 1] - start) if fraction else start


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


class _ProfileHover(QObject):
    """Preview a D8 station while retaining the last fixed selection."""

    def __init__(self, profile):
        super().__init__(profile)
        self.profile = profile
        self.index = self._source = self._cursor = None
        self.fraction = 0.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(32)
        self._timer.timeout.connect(self._apply)

    @property
    def active(self):
        canvas = self.profile._canvas
        return canvas is not None and not sip.isdeleted(canvas)

    def schedule(self, source, cursor):
        if source != 'map' or self.active:
            self._source, self._cursor = source, cursor
            if not self._timer.isActive():
                self._timer.start()

    def clear(self, source=None, *, restore=True):
        if source is None or self._source == source:
            scroll = self._source != 'table'
            self._timer.stop()
            self._source = self._cursor = None
            if self.index is not None:
                self.index, self.fraction = None, 0.
                if restore:
                    self.profile._refresh_selection(scroll=scroll)

    def _apply(self):
        profile = self.profile
        if ((self._source == 'map' and not self.active) or not profile.isEnabled()
                or (self._source != 'linked_qgis' and not profile.isVisible())):
            self.clear()
            return
        if self._source == 'map':
            self._show(profile._map_index(self._cursor))
        else:
            self._show(*self._cursor)

    def _show(self, index, fraction=0.):
        if (index, fraction) != (self.index, self.fraction):
            self.index, self.fraction = index, fraction
            self.profile._refresh_selection(scroll=self._source != 'table')


class _Plot(QWidget):
    def __init__(self, profile):
        super().__init__(profile)
        self.profile = profile
        self.compact = False
        self._viewer_margin = 0
        self.setMouseTracking(True)
        self.setMinimumSize(320, 260)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self.profile, 'export'):
            self.profile._refresh_summary(self.profile.slope_check.isChecked())
            self.place_viewer_button()

    def place_viewer_button(self):
        button = self.profile.view_3d_button
        if button is not None:
            button.setFont(chart_control_font(self, self.compact))
            box = self.chart_rect()
            place_chart_button(button, box)
            # The profile rises towards the viewer. Keep the highest marker
            # (5 px radius plus its outline) below the button, even at 85 %.
            self._viewer_margin = button.y() + button.height() + 7 - box.top()

    def _value_height(self, box):
        return max(1., box.height() - self._viewer_margin)

    def _axis_font(self):
        font = QFont(self.font())
        cap = 13 if self.width() <= 360 else 14
        font.setPixelSize(min(QFontInfo(font).pixelSize(), cap))
        return font

    def horizontal_ticks(self, box=None):
        x0, x1 = self.profile.limits[:2]
        box = self.chart_rect() if box is None else box
        metrics = QFontMetrics(self._axis_font())
        label_space = max(25, metrics.horizontalAdvance(str(math.ceil(x1))) + 12)
        divisions = max(1, min(20, int(box.width() / label_space)))
        return _integer_ticks(x0, x1, _integer_tick_step(x1 - x0, divisions))

    def vertical_ticks(self, box=None):
        box = self.chart_rect() if box is None else box
        divisions = max(1, min(MAX_VERTICAL_DIVISIONS, int(self._value_height(box) / 9)))
        return self._vertical_ticks(self.profile.limits[2:], self.profile.slope_check.isChecked(), divisions)

    def vertical_tick_labels(self, box, ticks):
        if len(ticks) < 2 or box.height() <= 0:
            return ticks[:1]
        y0, y1 = self.profile.limits[2:]
        label_spacing = QFontMetrics(self._axis_font()).height() + 1
        value_spacing = (y1 - y0) * (label_spacing - 1e-9) / self._value_height(box)
        # Both endpoints describe the axis domain. Skip interior labels near
        # either endpoint or the preceding label, including nonuniform ticks.
        labels = [ticks[0]]
        for value in ticks[1:-1]:
            if value - labels[-1] >= value_spacing and ticks[-1] - value >= value_spacing:
                labels.append(value)
        labels.append(ticks[-1])
        return labels

    @staticmethod
    def _vertical_ticks(bounds, slope, divisions):
        y0, y1 = bounds
        if y0 == y1:
            return (y0,)
        interval = (y1 - y0) / divisions
        if slope or interval < 1:
            ticks = np.linspace(y0, y1, divisions + 1)
            interior = ticks[1:-1]
            interior[np.abs(interior) < (y1 - y0) * 1e-12] = 0.
            return np.unique(ticks)
        magnitude = 10 ** math.floor(math.log10(interval))
        step = next(math.ceil(multiplier * magnitude)
                    for multiplier in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 9, 10)
                    if multiplier * magnitude >= interval)
        margin = interval / 3
        return (y0, *_integer_ticks(y0 + margin, y1 - margin, step), y1)

    def _vertical_label(self, value, slope, bounds):
        if self.profile._free_basin and not slope and value == bounds[0]:
            return format_decimal(value, '.2f')
        if value in bounds:
            def compact(number, decimals):
                text = f'{number:.{decimals}f}'.rstrip('0').rstrip('.')
                return '0' if text == '-0' else text

            low, high = bounds
            for decimals in range(4 if slope else 2, 13):
                left, right = compact(low, decimals), compact(high, decimals)
                if low == high or left != right:
                    return (left if value == low else right).replace('.', ',')
            return repr(float(value)).removesuffix('.0').replace('.', ',')
        if slope:
            return f'{value:.4g}'.replace('.', ',')
        return f'{value:g}'.replace('.', ',')

    def chart_rect(self):
        metrics = QFontMetrics(self._axis_font())
        line_height = metrics.height()
        header = self.profile.header.layout()
        top = max(header.minimumSize().height(), header.heightForWidth(max(1, self.width() - 14))) + 10
        left, right = line_height + 6, 12
        if self.profile.limits is not None:
            # Reserve the same abscissa geometry and integer ticks in both modes.
            left += max((metrics.horizontalAdvance(self._vertical_label(value, slope, bounds))
                         for slope, bounds in self.profile.y_bounds.items() if bounds is not None
                         for divisions in range(1, MAX_VERTICAL_DIVISIONS + 1)
                         for value in self._vertical_ticks(bounds, slope, divisions)), default=0)
            right = max(right, metrics.horizontalAdvance(str(math.ceil(self.profile.limits[1]))) // 2 + 5)
        return QRectF(self.rect()).adjusted(left, top, -right, -(2 * line_height + 10))

    def xy(self, station, value, box=None):
        x0, x1, y0, y1 = self.profile.limits
        box = self.chart_rect() if box is None else box
        fraction = .5 if y0 == y1 else (value - y0) / (y1 - y0)
        if self.profile._free_basin and self.profile.values is self.profile.heights and value <= y0:
            fraction = 0.
        y = box.bottom() - self._value_height(box) * fraction
        return QPointF(box.left() + box.width() * (station - x0) / (x1 - x0), y)

    def _line_path(self, stations, values, box):
        path = QPainterPath()
        connected = False
        for station, value in zip(stations, values):
            if np.isfinite(value):
                point = self.xy(station, value, box)
                if connected:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
                connected = True
            else:
                connected = False
        return path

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
        vertical = self.vertical_ticks(box)
        painter.setFont(self._axis_font())
        metrics = painter.fontMetrics()
        line_height = metrics.height()
        painter.setPen(QPen(QColor('#d2dfec'), 1, Qt.DashLine))
        # A short reach can contain fewer than five labelled whole kilometres.
        # Retain guides at that scale while keeping every label in whole km.
        guides = horizontal if len(horizontal) >= 5 else (*np.linspace(x0, x1, 9)[1:-1], *horizontal)
        for station in guides:
            x = self.xy(station, y0, box).x()
            painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
        slope = profile.slope_check.isChecked()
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
        label_left = line_height + 2
        for value in vertical:
            y = self.xy(x0, value, box).y()
            painter.drawLine(QPointF(box.left() - 3, y), QPointF(box.left(), y))
        for value in self.vertical_tick_labels(box, vertical):
            y = self.xy(x0, value, box).y()
            painter.drawText(QRectF(label_left, y - line_height / 2, box.left() - label_left - 4, line_height),
                             Qt.AlignRight | Qt.AlignVCenter, self._vertical_label(value, slope, profile.limits[2:]))
        painter.drawRect(box)
        painter.drawText(QRectF(box.left(), box.bottom() + line_height + 5, box.width(), line_height),
                         Qt.AlignCenter, 'Abscisado (km)')
        painter.save()
        painter.translate(line_height / 2 + 1, box.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-box.height() / 2, -line_height / 2, box.height(), line_height),
                         Qt.AlignCenter, profile.axis_title)
        painter.restore()
        painter.save()
        painter.setClipRect(box.adjusted(-1, -1, 1, 1))
        painter.setPen(QPen(QColor(FULL_COLOR), PROFILE_LINE_WIDTH))
        painter.drawPath(self._line_path(profile.rows[:, 0], profile.values, box))
        if profile.central_values.size:
            painter.setPen(QPen(QColor(CENTRAL_COLOR), PROFILE_LINE_WIDTH,
                                Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(self._line_path(profile.central_stations, profile.central_values, box))
        selected, fraction = profile._display_selection()
        selection_point = None
        if selected is not None:
            end = selected + 1
            stations, values = profile.rows[:end, 0], profile.values[:end]
            station = profile._selected_sample(profile.rows[:, 0])
            value = profile._selected_sample(profile.values)
            if fraction:
                stations, values = np.append(stations, station), np.append(values, value)
            if len(stations) > 1:
                painter.setPen(QPen(QColor(HIGHLIGHT_COLOR), PROFILE_LINE_WIDTH + 1,
                                    Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawPath(self._line_path(stations, values, box))
            if np.isfinite(value):
                selection_point = self.xy(station, value, box)
            else:
                x = self.xy(station, y0, box).x()
                painter.setPen(QPen(QColor(HIGHLIGHT_COLOR), 1, Qt.DashLine))
                painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
        painter.restore()
        if profile.central_values.size:
            painter.setPen(QPen(QColor(CENTRAL_COLOR), 2))
            painter.setBrush(QColor(ENDPOINT_COLOR))
            for index in (0, -1):
                value = profile.central_values[index]
                if np.isfinite(value):
                    painter.drawEllipse(self.xy(profile.central_stations[index], value, box), 5, 5)
        if selection_point is not None:
            painter.setPen(QPen(QColor('#b75617'), 2))
            painter.setBrush(QColor('#ffa145'))
            painter.drawEllipse(selection_point, 5, 5)

    def _index_at(self, pos):
        box = self.chart_rect()
        if self.profile.limits is None or not box.contains(QPointF(pos)):
            return None
        x0, x1, _, _ = self.profile.limits
        station = x0 + (pos.x() - box.left()) / box.width() * (x1 - x0)
        return self.profile.nearest_station(station)

    def _selection_at(self, pos):
        profile = self.profile
        if profile._free_basin and profile.central_values.size:
            box = self.chart_rect()
            for i in (0, -1):
                station, value = profile.central_stations[i], profile.central_values[i]
                if np.isfinite(value):
                    point = self.xy(station, value, box)
                    if (point.x() - pos.x()) ** 2 + (point.y() - pos.y()) ** 2 <= 36:
                        return profile._location(station)
        index = self._index_at(pos)
        return (index, 0.) if index is not None else None

    def mouseMoveEvent(self, event):
        selection = self._selection_at(event.pos())
        hover = self.profile._hover
        if hover is not None:
            if selection is None or event.buttons():
                hover.clear('profile')
            else:
                hover.schedule('profile', selection)
        if selection is None:
            QToolTip.hideText()
        else:
            QToolTip.showText(event.globalPos(), self.profile.details(*selection), self)

    def mousePressEvent(self, event):
        if self.profile._hover is not None:
            self.profile._hover.clear()
        if event.button() == Qt.LeftButton:
            selection = self._selection_at(event.pos())
            if selection is not None:
                index, fraction = selection
                self.profile.select(index, fraction=fraction)
                QToolTip.showText(event.globalPos(), self.profile.details(*selection), self)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.chart_rect().contains(QPointF(event.pos())):
            QToolTip.hideText()
            self.profile.clear_selection()
            self.profile.selection_reset_requested.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event):
        if self.profile._hover is not None:
            self.profile._hover.clear('profile')
        QToolTip.hideText()
        super().leaveEvent(event)


class CourseTerrainWidget(QWidget):
    recovered = pyqtSignal(object, dict, str)
    selection_reset_requested = pyqtSignal()
    view_3d_changed = pyqtSignal()

    def __init__(self, parent, *, free_basin=False):
        super().__init__(parent)
        self._free_basin = free_basin
        self.rows = np.empty((0, 3))
        self.heights = self.slopes = self.values = np.empty(0)
        self.y_bounds = {}
        self.slope_means = {}
        self.central_stations = self.central_values = np.empty(0)
        self._central_xy = np.empty((0, 2))
        self.visible = np.empty(0, dtype=int)
        self.limits = self.selected = None
        self._selected_fraction = 0.
        self._task = self._canvas = self._clicks = self._marker = None
        self._highlight = None
        self._hover = _ProfileHover(self) if free_basin else None
        self._allow_3d = False
        self.view_3d_button = self.profile_tables = None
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
        self.header = QWidget(self.plot)
        header_layout = QGridLayout(self.header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(4)
        header_layout.setColumnStretch(0, 1)
        self.summary = QLabel(self.header)
        self.summary.setTextFormat(Qt.RichText)
        self.summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        header_layout.addWidget(self.summary, 0, 0)
        self.closure_label = None
        if not free_basin:
            self.closure_label = QLabel(self.header)
            self.closure_label.setTextFormat(Qt.RichText)
            self.closure_label.hide()
            header_layout.addWidget(self.closure_label, 2, 0, 1, 2)
        self._controls = QHBoxLayout()
        self._controls.setSpacing(5)
        header_layout.addLayout(self._controls, 0, 1)
        self.central_check = QCheckBox('L10-85', self.header)
        self.slope_check = QCheckBox('Pendiente', self.header)
        self.central_check.setToolTip('Del 10 % al 85 % de L desde el cierre')
        for check in (self.central_check, self.slope_check):
            self._controls.addWidget(check)
            check.toggled.connect(self.refresh)
        plot_layout.addWidget(self.header)
        plot_layout.addStretch()
        self.export = ChartExport(self.plot, self._export_dataset,
                                  'Perfil longitudinal curso principal', self._controls)
        if free_basin:
            self.export.button.hide()
            self.view_3d_button = chart_viewer_button(
                self.plot, 'Mostrar el curso principal y el tramo L10–85 sobre el relieve.')
            self.view_3d_button.installEventFilter(self)
        layout.addWidget(self.export)
        if free_basin:
            self.profile_tables = ProfileTables(self)
            self.profile_tables.toggle.setEnabled(False)
            self.profile_tables.station_chosen.connect(self._select_table)
            self.profile_tables.station_previewed.connect(self._preview_table)
            self.profile_tables.preview_ended.connect(lambda: self._hover.clear('table'))
            layout.addWidget(self.profile_tables)

    def eventFilter(self, watched, event):
        if watched is self.view_3d_button and event.type() == QEvent.Enter:
            self._hover.clear('profile')
            QToolTip.hideText()
        return super().eventFilter(watched, event)

    def fit_width(self, width):
        height = max(190, min(260, round(width * .62)))
        compact = width < 500
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum if compact else QSizePolicy.Preferred)
        self.plot.setMinimumSize(260, height)
        self.plot.setMaximumHeight(height if compact else 16777215)
        if self.plot.compact != compact:
            self.plot.compact = compact
            self.plot.place_viewer_button()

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
            self._clicks = ChartMapClicks.bind(canvas, self, self._select_map, hover=self._hover)
            canvas.destinationCrsChanged.connect(self._update_marker)
        self.plot.update()

    def _set_heights(self, heights):
        self.heights = heights
        stations = self.rows[:, 0]
        self.slopes = cell_slopes(self.rows[:, 1:], heights,
                                  stations_m=1000 * stations if self._free_basin else None)
        altitudes = _vertical_bounds(heights)
        if self._free_basin and altitudes is not None and np.isfinite(heights[0]):
            altitudes = float(heights[0]), altitudes[1]
        self.y_bounds = {False: altitudes, True: _vertical_bounds(self.slopes)}
        self.slope_means = mean_slopes(stations, self.slopes)
        if self.profile_tables is not None:
            full = np.column_stack((stations, heights, self.slopes))
            central_stations = self._central_abscissae(stations)
            fields = (heights, self.slopes, *self.rows[:, 1:].T)
            values = [np.interp(central_stations, stations, field) for field in fields]
            self._central_xy = np.column_stack(values[2:])
            self.profile_tables.load(full, np.column_stack((central_stations, *values[:2])))
        self.refresh()

    @staticmethod
    def _central_abscissae(stations):
        start, end = .10 * stations[-1], .85 * stations[-1]
        if start == end:
            return np.empty(0)
        return np.r_[start, stations[(stations > start) & (stations < end)], end]

    def _read_finished(self, task, success):
        if task is not self._task:
            return
        self._task = None
        self.note = 'Perfil longitudinal sin cotas disponibles.'
        if success:
            self._set_heights(task.heights)
            packed = base64.b64encode(task.heights.astype('<f8', copy=False).tobytes()).decode('ascii')
            self.recovered.emit(self.analysis, self.slope_means, packed)
        self.plot.update()

    def refresh(self, *args):
        if self._hover is not None:
            self._hover.clear()
        self.limits = None
        self.visible = np.empty(0, dtype=int)
        self.central_stations = self.central_values = np.empty(0)
        slope = self.slope_check.isChecked()
        self.values = self.slopes if slope else self.heights
        bounds = self.y_bounds.get(slope)
        if bounds is not None and self.rows[-1, 0] > 0:
            stations = self.rows[:, 0]
            length = stations[-1]
            self.limits = (0., length, *bounds)
            self.visible = np.flatnonzero(np.isfinite(self.values))
            if self.central_check.isChecked():
                self.central_stations = self._central_abscissae(stations)
                self.central_values = np.interp(self.central_stations, stations, self.values)
        self._refresh_summary(slope)
        self.plot.place_viewer_button()
        self.note = ('Perfil longitudinal sin pendientes disponibles.' if slope
                     else 'Perfil longitudinal sin cotas disponibles.')
        self.export.set_available(self.limits is not None)
        self.set_3d_available(self._allow_3d)
        self._refresh_selection(scroll=False)

    def _refresh_summary(self, slope):
        font = QFont(self.header.font())
        compact = self.plot.width() <= 360
        if compact:
            font.setPixelSize(max(9, QFontInfo(font).pixelSize() - 2))
        if not self._free_basin:
            self.export.button.setFont(font)
        for check in (self.central_check, self.slope_check):
            check.setFont(font)
            style = check.style()
            check.setFixedWidth(check.fontMetrics().horizontalAdvance(check.text()) +
                               style.pixelMetric(QStyle.PM_IndicatorWidth, None, check) +
                               style.pixelMetric(QStyle.PM_CheckBoxLabelSpacing, None, check) + 6)
        header_layout = self.header.layout()
        summary_row = int(compact)
        if header_layout.getItemPosition(header_layout.indexOf(self.summary))[0] != summary_row:
            header_layout.removeWidget(self.summary)
            header_layout.addWidget(self.summary, summary_row, 0, 1, 2 if compact else 1)
        header_layout.invalidate()
        self.plot.layout().activate()
        header_layout.activate()
        if not len(self.heights):
            self.summary.clear()
            self.summary.setToolTip('')
            if self.closure_label is not None:
                self.closure_label.hide()
            return
        if slope:
            total = self.slope_means[MEAN_SLOPE]
            central = self.slope_means[CENTRAL_SLOPE]
            labels = ('Pendiente media (L)', 'Pendiente media (L10-85)')
            short_labels = ('J', 'J10-85')
            if self._free_basin:
                labels = ('Pendiente promedio D8 (L)', 'Pendiente promedio D8 (L10-85)')
                short_labels = ('JL', 'J10-85')
            unit, precision = 'm/m', '.4f'
        else:
            total = self.rows[-1, 0]
            central = .75 * total
            labels = ('Longitud total (L)', 'Longitud L10-85')
            short_labels = ('L', 'L10-85')
            unit, precision = 'km', '.2f'
        count = 2 if self.central_check.isChecked() else 1
        values = [format_decimal(value, precision) if value is not None else 'n.d.'
                  for value in (total, central)[:count]]
        full = [f'{label} · {value} {unit}' for label, value in zip(labels, values)]
        summary_lines = full
        if self.closure_label is not None:
            height = self.heights[0]
            closure = f'{format_decimal(height, ".2f")} m' if np.isfinite(height) else 'n.d.'
            summary_lines = (*full, f'Cota del cierre (0 km) · {closure}')
            self.closure_label.setFont(font)
            self.closure_label.setText(f'<span style="color:#203449">Cota del cierre (0 km) · <b>{closure}</b></span>')
            self.closure_label.show()
        self.summary.setToolTip('\n'.join(summary_lines))
        margins = self.plot.layout().contentsMargins()
        width = self.plot.width() - margins.left() - margins.right()
        if not compact:
            width -= self._controls.sizeHint().width() + header_layout.horizontalSpacing()
        self.summary.setFont(font)
        for captions, units in ((labels, unit), (short_labels, unit), (short_labels, '')):
            self.summary.setText('<br>'.join(
                f'<span style="color:{color}">{label} · <b>{value} {units}</b></span>'
                for label, value, color in zip(captions, values, (FULL_COLOR, CENTRAL_COLOR))))
            if self.summary.sizeHint().width() <= width:
                return
        # QLabel's rich-text layout accounts for bold figures and font fallback.
        for pixels in range(QFontInfo(font).pixelSize() - 1, 7, -1):
            font.setPixelSize(pixels)
            self.summary.setFont(font)
            if self.summary.sizeHint().width() <= width:
                break

    def _export_dataset(self):
        if self.limits is None:
            return None
        x_title, y_title = 'Abscisado (km)', self.axis_title
        headers = [x_title, y_title]
        columns = [self.rows[:, 0], self.values]
        series = [Series('L', 0, 1, FULL_COLOR[1:], PROFILE_LINE_WIDTH)]
        if self.central_values.size:
            headers.extend(('Abscisado L10-85 (km)', f'{y_title} L10-85',
                            'Extremos L10-85 (km)', f'{y_title} en los extremos'))
            columns.extend((self.central_stations, self.central_values,
                            self.central_stations[[0, -1]], self.central_values[[0, -1]]))
            series.extend((Series('L10-85', 2, 3, CENTRAL_COLOR[1:], PROFILE_LINE_WIDTH),
                           Series('Extremos L10-85', 4, 5, CENTRAL_COLOR[1:], 0, ENDPOINT_COLOR[1:])))
        y_range = self.limits[2:] if self.limits[2] != self.limits[3] else None
        return (headers, list(zip_longest(*columns)),
                (Chart('Perfil Longitudinal Curso Principal', x_title, y_title, tuple(series),
                       x_range=self.limits[:2], y_range=y_range),))

    def nearest_station(self, station):
        distances = np.abs(self.rows[self.visible, 0] - station)
        return int(self.visible[distances.argmin()])

    def _location(self, station):
        stations = self.rows[:, 0]
        index = int(np.searchsorted(stations, station, side='right')) - 1
        fraction = ((station - stations[index]) / (stations[index + 1] - stations[index])
                    if index + 1 < len(stations) else 0.)
        return index, fraction

    def _select_table(self, station):
        self._hover.clear(restore=False)
        index, fraction = self._location(station)
        self.select(index, fraction=fraction, scroll_table=False)

    def _preview_table(self, station):
        self._hover.schedule('table', self._location(station))

    def details(self, index, fraction=0.):
        station, altitude, slope = [_interpolated_sample(values, index, fraction)
                                    for values in (self.rows[:, 0], self.heights, self.slopes)]

        def number(value, figures):
            return f'{value:.{figures}f}'.replace('.', ',') if np.isfinite(value) else 'n.d.'

        return (f'Abscisado {number(station, 3)} km\nAltitud {number(altitude, 2)} m\n'
                f'Pendiente {number(slope, 4)} m/m')

    def station_at_elevation(self, elevation, *, select=False):
        """Locate the first crossing of an elevation along the profile from the outlet."""
        heights = self.heights
        match = heights == elevation
        below, above = heights < elevation, heights > elevation
        valid = np.isfinite(heights)
        crossing = (below[:-1] & above[1:]) | (above[:-1] & below[1:])
        match[:-1] |= valid[:-1] & valid[1:] & crossing
        indices = np.flatnonzero(match & valid)
        if not indices.size:
            if select:
                self.clear_selection()
            return None
        index = int(indices[0])
        fraction = (0. if heights[index] == elevation else
                    (elevation - heights[index]) / (heights[index + 1] - heights[index]))
        if select:
            self.select(index, fraction=fraction)
        return float(_interpolated_sample(self.rows[:, 0], index, fraction))

    def _display_selection(self):
        if self._hover is not None and self._hover.index is not None:
            return self._hover.index, self._hover.fraction
        return self.selected, self._selected_fraction

    def _selected_sample(self, samples):
        index, fraction = self._display_selection()
        return _interpolated_sample(samples, index, fraction)

    def set_3d_available(self, available):
        self._allow_3d = available
        if self.view_3d_button is not None:
            self.view_3d_button.setEnabled(available and self.limits is not None)

    def relief_routes(self):
        return self.rows[:, 1:], self._central_xy

    def relief_point(self):
        if self._display_selection()[0] is not None:
            return self._selected_sample(self.rows[:, 1:])
        return None

    def relief_location(self, xy):
        """Find the closest station on the D8 line in the basin's native CRS."""
        if self.limits is None or len(self.rows) < 2 or not self.isEnabled():
            return None
        points = self.rows[:, 1:]
        vectors = np.diff(points, axis=0)
        offsets = xy - points[:-1]
        fractions = np.clip(np.sum(offsets * vectors, axis=1) / np.sum(vectors ** 2, axis=1), 0., 1.)
        residuals = offsets - fractions[:, None] * vectors
        index = int(np.argmin(np.sum(residuals ** 2, axis=1)))
        fraction = float(fractions[index])
        if fraction == 1.:
            index, fraction = index + 1, 0.
        return index, fraction, _interpolated_sample(points, index, fraction)

    def preview_relief_location(self, selection):
        if selection is None:
            self._hover.clear('viewer')
        else:
            self._hover.schedule('viewer', selection)

    def select_relief_location(self, selection):
        self._hover.clear(restore=False)
        index, fraction = selection
        self.select(index, fraction=fraction)

    def set_linked_qgis_location(self, xy, tolerance=0., *, pin=False):
        """Select an interpolated station within the QGIS pointer tolerance."""
        if self._hover is None:
            return False
        location = self.relief_location(xy) if xy is not None else None
        if location is None or math.dist(xy, location[2]) > tolerance:
            self._hover.clear('linked_qgis')
            return False
        selection = location[:2]
        if pin:
            self.select_relief_location(selection)
        else:
            self._hover.schedule('linked_qgis', selection)
        return True

    def _refresh_selection(self, *, scroll):
        self._update_marker()
        if self.profile_tables is not None:
            station = self._selected_sample(self.rows[:, 0]) if self._display_selection()[0] is not None else None
            self.profile_tables.highlight(station, scroll=scroll)
            self.view_3d_changed.emit()
        self.plot.update()

    def select(self, index, *, fraction=0., scroll_table=True):
        self.selected = index
        self._selected_fraction = fraction
        self._refresh_selection(scroll=scroll_table)

    def clear_selection(self):
        self.selected = None
        self._selected_fraction = 0.
        if self._hover is not None:
            self._hover.clear()
        self._refresh_selection(scroll=False)

    def _transform(self, source, target):
        return QgsCoordinateTransform(source, target, QgsProject.instance())

    def _select_map(self, pos):
        index = self._map_index(pos)
        if index is not None:
            self.select(index)

    def _map_index(self, pos):
        if not len(self.visible):
            return None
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
            tolerance = max(point.distance(near), self.analysis.cell_width / 2)
            if distance[best] <= tolerance:
                return int(self.visible[best])
            elif len(self.rows) > 1:
                # At a diagonal midpoint the course can be within a click,
                # even though neither D8 centre is within the pixel tolerance.
                offsets = (point.x(), point.y()) - self.rows[:-1, 1:]
                vectors = np.diff(self.rows[:, 1:], axis=0)
                squared_lengths = np.sum(vectors * vectors, axis=1)
                fraction = np.clip(np.sum(offsets * vectors, axis=1) / squared_lengths, 0., 1.)
                residual = offsets - fraction[:, None] * vectors
                squared_distance = np.sum(residual * residual, axis=1)
                segment = squared_distance.argmin()
                if squared_distance[segment] <= tolerance * tolerance:
                    start, end = self.rows[segment:segment + 2, 0]
                    return self.nearest_station(start + fraction[segment] * (end - start))
        except (RuntimeError, ValueError, QgsCsException):
            pass
        return None

    def _update_marker(self):
        remove_overlay(self._marker)
        remove_overlay(self._highlight)
        self._marker = None
        self._highlight = None
        selected, fraction = self._display_selection()
        if self._canvas is None or sip.isdeleted(self._canvas) or selected is None:
            return
        try:
            station, x, y = self._selected_sample(self.rows)
            native = QgsCoordinateReferenceSystem.fromWkt(self.analysis.crs_wkt)
            operation = self._transform(native, self._canvas.mapSettings().destinationCrs())
            point = operation.transform(QgsPointXY(x, y))
            if station > 0:
                self._highlight = highlight = register_overlay(
                    self._canvas, QgsRubberBand(self._canvas, QgsWkbTypes.LineGeometry))
                highlight.setColor(QColor(HIGHLIGHT_COLOR))
                highlight.setWidth(4)
                coords = [QgsPointXY(*xy) for xy in self.rows[:selected + 1, 1:]]
                if fraction:
                    coords.append(QgsPointXY(x, y))
                highlight.setToGeometry(QgsGeometry.fromPolylineXY(coords), native)
            self._marker = marker = register_overlay(self._canvas, QgsVertexMarker(self._canvas))
            marker.setCenter(point)
            marker.setColor(QColor('#d06a18'))
            marker.setIconType(QgsVertexMarker.ICON_CROSS)
            marker.setIconSize(15)
            marker.setPenWidth(3)
        except (RuntimeError, ValueError, TypeError, QgsCsException):
            remove_overlay(self._marker)
            remove_overlay(self._highlight)
            self._marker = None
            self._highlight = None

    def hideEvent(self, event):
        if self._hover is not None:
            self._hover.clear()
        super().hideEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.EnabledChange and self._hover is not None and not self.isEnabled():
            self._hover.clear()
        super().changeEvent(event)

    def unbind_map(self):
        self.clear_selection()
        if self._canvas is not None and not sip.isdeleted(self._canvas):
            self._canvas.destinationCrsChanged.disconnect(self._update_marker)
        if self._clicks is not None and not sip.isdeleted(self._clicks):
            self._clicks.unbind(self)
        self._canvas = self._clicks = None

    def clear(self):
        self.unbind_map()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        self.analysis = self.selected = None
        self.rows = np.empty((0, 3))
        self.heights = self.slopes = np.empty(0)
        self._central_xy = np.empty((0, 2))
        self.y_bounds.clear()
        self.slope_means.clear()
        if self.profile_tables is not None:
            self.profile_tables.load(self.rows, self.rows)
        self.refresh()
