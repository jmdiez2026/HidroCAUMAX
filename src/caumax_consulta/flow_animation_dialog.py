"""Reproduce the D8 animation as a temporary overlay on the QGIS canvas."""

from dataclasses import dataclass
import math
from pathlib import Path

import numpy as np

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QElapsedTimer, QEvent, QPointF, QSignalBlocker, QTimer, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QMessageBox, QProgressDialog, QPushButton, QSlider, QSpinBox, QStyle, QToolButton,
    QVBoxLayout, QWidget,
)
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsRectangle
from qgis.gui import QgsMapCanvasItem

from .flow_animation_video import MAX_VIDEO_FRAMES, FlowVideoExport
from .native_decimal import format_decimal


_PLAYBACK_MS = 30000
_PROGRESS_STEPS = 1000
_SPEED_STEPS = 1000
_NORMAL_SPEED_STEP = 768
_MIN_SPEED = .01
_MAX_SPEED = 4.
_DEFAULT_SPEED = .13
_DEFAULT_SPEED_STEP = round(_NORMAL_SPEED_STEP * (1. - math.log(_DEFAULT_SPEED) / math.log(_MIN_SPEED)))
_DEFAULT_SYMBOL_PERCENT = 130
_DEFAULT_START_SLOW = 1.8
_ZOOM_FACTOR = 1.35
_VIDEO_FPS = 24
_ARROW_WIDTHS = (1.5, 2., 2.5, 3.)
_ARROW_LENGTHS = (8., 10., 12., 14.)
_AUTO_VIEW_DELAY_MS = 100
_AUTO_SPACING = 16.
_COMPACT_BUTTON_STYLE = 'QPushButton { padding: 1px 6px; min-height: 0px; }'
_PAUSE_BUTTON_STYLE = _COMPACT_BUTTON_STYLE + '''
QPushButton {
    background-color: #b91c1c; color: #ffffff; border: 1px solid #991b1b; border-radius: 3px;
}
QPushButton:hover { background-color: #991b1b; }
QPushButton:pressed { background-color: #7f1d1d; }
'''
_RAMPS = (
    ('Azul', ('#64DFFF', '#39AAF4', '#2376DB', '#174D91')),
    ('Violeta', ('#F4D6FF', '#DA98F4', '#A85DDA', '#7138B2')),
    ('Viridis', ('#5B2A88', '#2D7D8D', '#58BA66', '#FDE725')),
)


@dataclass(frozen=True)
class _AnimationSettings:
    density: float = 1.
    size: float = 1.
    width: float = 1.
    style: str = 'trail'
    start_slow: float = _DEFAULT_START_SLOW
    opacity: float = 1.
    outline: bool = True
    concentration: bool = True
    spacing: float = 0.
    channel_entry: float | None = None

    def routed_progress(self, progress):
        if self.channel_entry is None:
            return progress / (1. + (self.start_slow - 1.) * (1. - progress))
        if self.start_slow == 1. or progress in (0., 1.):
            return progress
        channel_entry = self.channel_entry
        fast = 1. + (self.start_slow - 1.) * channel_entry
        slow = fast / self.start_slow
        switch = channel_entry / slow
        half_width = min(.08, switch / 2., (1. - switch) / 2.)
        start = switch - half_width
        if progress <= start:
            return slow * progress
        if progress >= switch + half_width:
            return channel_entry + fast * (progress - switch)
        # A linear change of speed over a symmetric interval preserves
        # the total distance and avoids a jump when flow enters the channels.
        return slow * progress + (fast - slow) * (progress - start) ** 2 / (4. * half_width)


class _FlowOverlay(QgsMapCanvasItem):
    """Keep projected particle positions off the layer tree and out of the project."""

    def __init__(self, canvas, source_crs, outlet):
        super().__init__(canvas)
        self._canvas = canvas
        self._source_crs = source_crs
        self._native_outlet = outlet
        self._outlet = None
        self._frame = ((), (), (), (), ())
        self._native_highlight = self._highlight = None
        self._groups = [() for _ in _ARROW_WIDTHS]
        self._heading_groups = [() for _ in _ARROW_WIDTHS]
        self._palette = _RAMPS[0][1]
        self._size_scale = self._width_scale = self._opacity = 1.
        self._symbol_style = 'arrow'
        self._outline = True
        self.spacing = 0.
        self.setZValue(100)
        self.setAcceptedMouseButtons(Qt.NoButton)
        self.updatePosition()
        canvas.destinationCrsChanged.connect(self._reproject)

    def updatePosition(self):
        if self._canvas is not None and not sip.isdeleted(self._canvas):
            self.setRect(self._canvas.extent())

    def set_palette(self, colors):
        self._palette = colors
        self.update()

    def set_arrow_style(self, size_scale=1., width_scale=1., style='arrow'):
        self._size_scale, self._width_scale, self._symbol_style = size_scale, width_scale, style
        self.update()

    def set_symbol_visibility(self, opacity=1., outline=True):
        self._opacity, self._outline = opacity, outline
        self.update()

    def set_frame(self, x, y, weights, dx, dy, unit_weight, *, highlighted=None):
        buckets = np.searchsorted((2, 4, 8), weights / unit_weight, side='right')
        self._frame = (x, y, buckets, dx, dy)
        self._native_highlight = highlighted
        self._reproject()

    def _reproject(self):
        canvas = self._canvas
        if canvas is None or sip.isdeleted(canvas) or sip.isdeleted(self):
            return
        settings = canvas.mapSettings()
        destination = settings.destinationCrs()
        transform = (
            QgsCoordinateTransform(self._source_crs, destination, settings.transformContext())
            if destination.isValid() and destination != self._source_crs else None
        )

        def project(x, y):
            if transform is None:
                return float(x), float(y)
            try:
                point = transform.transform(float(x), float(y))
            except QgsCsException:
                return None
            return point.x(), point.y()

        if transform is None:
            x, y, buckets, dx, dy = self._frame
            buckets = np.asarray(buckets)
            coordinates = np.column_stack((x, y))
            ahead = coordinates + np.column_stack((dx, dy))
            masks = [buckets == bucket for bucket in range(len(_ARROW_WIDTHS))]
            self._groups = [coordinates[mask] for mask in masks]
            self._heading_groups = [ahead[mask] for mask in masks]
        else:
            groups = [[] for _ in _ARROW_WIDTHS]
            headings = [[] for _ in _ARROW_WIDTHS]
            for x, y, bucket, dx, dy in zip(*self._frame):
                coordinate = project(x, y)
                if coordinate is not None:
                    groups[bucket].append(coordinate)
                    headings[bucket].append(project(x + dx, y + dy))
            self._groups = groups
            self._heading_groups = headings
        self._outlet = project(*self._native_outlet)
        self._highlight = None
        if self._native_highlight is not None:
            x, y, dx, dy = self._native_highlight
            tip, ahead = project(x, y), project(x + dx, y + dy)
            if tip is not None and ahead is not None:
                self._highlight = tip, ahead
        self.update()

    @staticmethod
    def _append_arrow(path, tip, direction, length):
        neck = tip - direction * (length * .42)
        side = QPointF(-direction.y(), direction.x()) * (length * .3)
        path.moveTo(tip - direction * length)
        path.lineTo(tip)
        path.moveTo(neck + side)
        path.lineTo(tip)
        path.lineTo(neck - side)

    def paint(self, painter, option=None, widget=None):
        canvas = self._canvas
        if painter is None or canvas is None or sip.isdeleted(canvas):
            return
        settings = canvas.mapSettings()
        map_to_pixel = settings.mapToPixel()
        position = self.pos()
        margin = max(_ARROW_LENGTHS) * self._size_scale
        visible_bounds = self.boundingRect().adjusted(-margin, -margin, margin, margin)
        spacing = self.spacing
        occupied = {}
        centre = canvas.extent().center()
        step = map_to_pixel.mapUnitsPerPixel()
        if not math.isfinite(step) or step <= 0.:
            return
        anchor = map_to_pixel.transform(centre.x(), centre.y())
        east = map_to_pixel.transform(centre.x() + step, centre.y())
        north = map_to_pixel.transform(centre.x(), centre.y() + step)
        basis = np.array(((east.x() - anchor.x(), east.y() - anchor.y()),
                          (north.x() - anchor.x(), north.y() - anchor.y()))) / step
        origin = centre.x(), centre.y()
        offset = anchor.x() - position.x(), anchor.y() - position.y()
        left, top, right, bottom = visible_bounds.getCoords()
        output = settings.outputSize()
        left, top = max(left, -position.x() - margin), max(top, -position.y() - margin)
        right = min(right, output.width() - position.x() + margin)
        bottom = min(bottom, output.height() - position.y() + margin)

        def canvas_point(coordinate):
            point = map_to_pixel.transform(*coordinate)
            return QPointF(point.x() - position.x(), point.y() - position.y())

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        # Draw weaker contributions first and preserve stronger symbols in crowded map areas.
        buckets = tuple(zip(_ARROW_WIDTHS, _ARROW_LENGTHS, self._palette,
                            self._groups, self._heading_groups))
        visible_symbols = []
        for width, length, color, coordinates, headings in reversed(buckets):
            if not len(coordinates):
                continue
            width *= self._width_scale
            length *= self._size_scale
            arrows = QPainterPath()
            trails = QPainterPath()
            dots = QPainterPath()
            pixels = (np.asarray(coordinates) - origin) @ basis + offset
            x, y = pixels.T
            visible = np.flatnonzero((left <= x) & (x <= right) & (top <= y) & (y <= bottom))
            for index in visible:
                px, py = pixels[index]
                if spacing:
                    key = math.floor(px / spacing), math.floor(py / spacing)
                    col, row = key
                    if key in occupied or any(
                        (px - other[0]) ** 2 + (py - other[1]) ** 2 < spacing ** 2
                        for c in range(col - 1, col + 2)
                        for r in range(row - 1, row + 2)
                        if (other := occupied.get((c, r))) is not None
                    ):
                        continue
                    occupied[key] = px, py
                tip = QPointF(px, py)
                heading = headings[index]
                ahead = canvas_point(heading) if heading is not None else tip
                vector = ahead - tip
                distance = math.hypot(vector.x(), vector.y())
                if self._symbol_style == 'dot' or distance < 1e-5:
                    radius = max(.6, length * .17)
                    dots.addEllipse(tip, radius, radius)
                    continue
                direction = vector / distance
                if self._symbol_style == 'trail':
                    neck = tip - direction * (length * .42)
                    trails.moveTo(tip - direction * length)
                    trails.lineTo(neck)
                    arrows.moveTo(neck)
                    arrows.lineTo(tip)
                    continue
                self._append_arrow(arrows, tip, direction, length)
            if arrows.isEmpty() and dots.isEmpty():
                continue
            visible_symbols.append((width, color, arrows, trails, dots))
        for width, color, arrows, trails, dots in reversed(visible_symbols):
            painter.setBrush(Qt.NoBrush)
            painter.setOpacity(self._opacity * .36)
            painter.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(trails)
            painter.setOpacity(self._opacity)
            if self._outline:
                painter.setPen(QPen(QColor('#182630'), width + 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawPath(arrows)
            painter.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(arrows)
            painter.setPen(QPen(QColor('#182630'), max(.5, width * .45)) if self._outline else Qt.NoPen)
            painter.setBrush(QColor(color))
            painter.drawPath(dots)
        painter.setOpacity(1.)
        if self._outlet is not None:
            outlet = canvas_point(self._outlet)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor('#FFFFFF'), 4))
            painter.drawEllipse(outlet, 8, 8)
            painter.setPen(QPen(QColor('#603291'), 2))
            painter.drawEllipse(outlet, 8, 8)
        if self._highlight is not None:
            tip, ahead = map(canvas_point, self._highlight)
            vector = ahead - tip
            distance = math.hypot(vector.x(), vector.y())
            if distance >= 1e-5:
                arrow = QPainterPath()
                length = 2. * _ARROW_LENGTHS[0] * self._size_scale
                width = 2. * _ARROW_WIDTHS[0] * self._width_scale
                self._append_arrow(arrow, tip, vector / distance, length)
                painter.setOpacity(self._opacity)
                if self._outline:
                    painter.setPen(QPen(QColor('#17130B'), width + 1.4, Qt.SolidLine,
                                        Qt.RoundCap, Qt.RoundJoin))
                    painter.drawPath(arrow)
                painter.setPen(QPen(QColor('#FFEA24'), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawPath(arrow)
        painter.restore()

    def dispose(self, *_):
        canvas, self._canvas = self._canvas, None
        if canvas is None or sip.isdeleted(canvas) or sip.isdeleted(self):
            return
        canvas.destinationCrsChanged.disconnect(self._reproject)
        scene = self.scene()
        if scene is not None:
            scene.removeItem(self)
        sip.delete(self)


class FlowAnimationDialog(QDialog):
    """Let the user control the visual progress of one basin's D8 flow."""

    def __init__(self, canvas, data, parent=None, *, max_elevation_m=None):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Flujo D8')
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._canvas = canvas
        self._data = data
        self._source_crs = QgsCoordinateReferenceSystem.fromWkt(data.crs_wkt)
        if not self._source_crs.isValid():
            raise ValueError('El ráster de direcciones tiene un sistema de coordenadas no válido.')
        self._overlay = None
        self._relief = None
        self._video_export = None
        self._video_progress = None
        self._video_restore = None
        self._closing = False
        self._progress = 0.0
        self._unit_weight = 1.0
        self._channel_entry = getattr(data, 'channel_entry_progress', None)
        self._settings = _AnimationSettings()
        self._resume_after_seek = False
        self._elapsed = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance)
        self._auto_view_timer = QTimer(self)
        self._auto_view_timer.setSingleShot(True)
        self._auto_view_timer.setInterval(_AUTO_VIEW_DELAY_MS)
        self._auto_view_timer.timeout.connect(self._settings_changed)
        canvas.destroyed.connect(self.dispose)

        self.play_button = QPushButton('Reproducir', self)
        self.play_button.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
        self.play_button.clicked.connect(self._toggle_playback)
        self.start_button = self._icon_button('Ir al inicio', QStyle.SP_MediaSkipBackward,
                                              lambda: self._go_to(0.))
        self.back_frame_button = self._icon_button('Retroceder un fotograma', QStyle.SP_MediaSeekBackward,
                                                   lambda: self._step_frame(-1), repeat=True)
        self.forward_frame_button = self._icon_button('Avanzar un fotograma', QStyle.SP_MediaSeekForward,
                                                      lambda: self._step_frame(1), repeat=True)
        self.end_button = self._icon_button('Ir al final', QStyle.SP_MediaSkipForward,
                                            lambda: self._go_to(1.))
        self.speed_slider = QSlider(Qt.Horizontal, self)
        self.speed_slider.setRange(0, _SPEED_STEPS)
        self.speed_slider.setValue(_DEFAULT_SPEED_STEP)
        self.speed_slider.setSingleStep(5)
        self.speed_slider.setPageStep(50)
        self.speed_slider.setAccessibleName('Velocidad de reproducción')
        self.speed_value_label = QLabel(self)
        self.speed_value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.speed_value_label.setMinimumWidth(self.speed_value_label.fontMetrics().horizontalAdvance('0,000×') + 4)
        self.speed_slider.valueChanged.connect(self._set_duration)
        self.palette_combo = QComboBox(self)
        self.palette_combo.setAccessibleName('Rampa de aportes relativos')
        for label, colors in _RAMPS:
            self.palette_combo.addItem(label, colors)
        self.palette_combo.currentIndexChanged.connect(self._set_palette)
        self.palette_legend = QLabel(self)
        self.palette_legend.setToolTip('El color indica el aporte relativo que representa cada flecha.')
        self.relief_check = QCheckBox('Relieve 3D', self)
        self.relief_check.toggled.connect(self._set_relief)
        self.settings_button = QToolButton(self)
        self.settings_button.setText('Ajustes de animación')
        self.settings_button.setCheckable(True)
        self.settings_button.setChecked(True)
        self.settings_button.setArrowType(Qt.DownArrow)
        self.settings_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.settings_button.toggled.connect(self._set_settings_visible)
        self.settings_panel = self._make_settings_panel()
        self.zoom_out_button = self._zoom_button('−', 'Alejar vista', lambda: self._zoom_view(False))
        self.zoom_in_button = self._zoom_button('+', 'Acercar vista', lambda: self._zoom_view(True))
        self.reset_view_button = QPushButton('Encuadrar', self)
        self.reset_view_button.setToolTip('Encuadrar la cuenca en el mapa o restaurar la perspectiva en relieve.')
        self.reset_view_button.clicked.connect(self._reset_view)
        self.video_button = QPushButton('Descargar vídeo', self)
        self.video_button.setIcon(self.style().standardIcon(QStyle.SP_DialogSaveButton))
        self.video_button.clicked.connect(self._save_video)
        self.close_button = QPushButton('Cerrar', self)
        self.close_button.clicked.connect(self.reject)
        navigation = (self.start_button, self.back_frame_button, self.forward_frame_button, self.end_button)
        compact_buttons = (self.play_button, self.reset_settings_button, self.video_button, self.close_button)
        for button in compact_buttons:
            button.setStyleSheet(_COMPACT_BUTTON_STYLE)
        control_height = max(
            max(button.sizeHint().height() for button in navigation),
            max(button.fontMetrics().height() + 4 for button in compact_buttons),
        )
        for button in (*navigation, *compact_buttons):
            button.setFixedHeight(control_height)
        zoom_buttons = (self.zoom_out_button, self.zoom_in_button)
        zoom_height = max(button.sizeHint().height() for button in zoom_buttons)
        self.reset_view_button.setStyleSheet(_COMPACT_BUTTON_STYLE)
        for button in (*zoom_buttons, self.reset_view_button):
            button.setFixedHeight(zoom_height)
        self.video_status = QLabel(self)
        self.video_status.hide()

        self.progress_slider = QSlider(Qt.Horizontal, self)
        self.progress_slider.setRange(0, _PROGRESS_STEPS)
        self.progress_slider.setPageStep(_PROGRESS_STEPS // 20)
        self.progress_slider.setSingleStep(_PROGRESS_STEPS // 100)
        self.progress_slider.setAccessibleName('Avance de la animación')
        self.progress_slider.valueChanged.connect(self._seek)
        self.progress_slider.sliderPressed.connect(self._begin_seek)
        self.progress_slider.sliderReleased.connect(self._end_seek)
        self.progress_label = QLabel(self)
        size = f'100 % · {self._frame_intervals()}/{self._frame_intervals()}'
        self.progress_label.setMinimumWidth(self.progress_label.fontMetrics().horizontalAdvance(size) + 4)
        self.progress_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.progress_label.setToolTip('Posición en la animación y número de fotograma en la secuencia base.')
        self.phase_label = QLabel(self)
        self.phase_label.setVisible(self._channel_entry is not None)
        self.phase_label.setToolTip(
            'El cambio se basa en el tiempo que tarda el 75 % del área de ladera '
            'que alcanza un cauce en entrar en el primero. Puede haber flujo en ambas zonas.'
        )

        layout = QVBoxLayout(self)
        if max_elevation_m is not None:
            elevation = format_decimal(max_elevation_m, '.2f')
            layout.addWidget(QLabel(f'Aportes a cota ≤ {elevation} m', self))
        mode = QHBoxLayout()
        mode.addWidget(self.settings_button)
        mode.addWidget(self.relief_check)
        mode.addStretch()
        mode.addWidget(self.palette_legend)
        mode.addWidget(self.palette_combo)
        layout.addLayout(mode)
        layout.addWidget(self.settings_panel)
        view = QHBoxLayout()
        view.addWidget(self.zoom_out_button)
        view.addWidget(self.zoom_in_button)
        view.addWidget(self.reset_view_button)
        view.addStretch()
        layout.addLayout(view)
        speed = QHBoxLayout()
        speed.addWidget(QLabel('Velocidad', self))
        speed.addWidget(QLabel('0,01×', self))
        speed.addWidget(self.speed_slider, 1)
        speed.addWidget(QLabel('4×', self))
        speed.addWidget(self.speed_value_label)
        layout.addLayout(speed)
        layout.addWidget(self.phase_label)
        self._set_palette()
        self._settings_changed()
        self._set_duration()
        self._render_progress(0.)
        progress = QHBoxLayout()
        progress.addWidget(self.progress_slider, 1)
        progress.addWidget(self.progress_label)
        layout.addLayout(progress)
        controls = QHBoxLayout()
        for control in (self.start_button, self.back_frame_button, self.play_button,
                        self.forward_frame_button, self.end_button):
            controls.addWidget(control)
        controls.addStretch()
        controls.addWidget(self.video_button)
        controls.addWidget(self.close_button)
        layout.addLayout(controls)
        layout.addWidget(self.video_status)
        canvas.extentsChanged.connect(self._queue_auto_settings)
        canvas.destinationCrsChanged.connect(self._queue_auto_settings)
        canvas.viewport().installEventFilter(self)

    def _icon_button(self, label, icon, slot, *, repeat=False):
        button = QToolButton(self)
        button.setIcon(self.style().standardIcon(icon))
        button.setAccessibleName(label)
        button.setToolTip(label)
        if repeat:
            button.setAutoRepeat(True)
            button.setAutoRepeatDelay(350)
            button.setAutoRepeatInterval(80)
        button.clicked.connect(slot)
        return button

    def _zoom_button(self, text, label, slot):
        button = QToolButton(self)
        button.setText(text)
        button.setAccessibleName(label)
        button.setToolTip(label)
        button.clicked.connect(slot)
        return button

    def _make_settings_panel(self):
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        mode = QHBoxLayout()
        self.auto_settings_check = QCheckBox('Ajustes automáticos', panel)
        self.auto_settings_check.setChecked(True)
        self.auto_settings_check.setToolTip(
            'Adapta la cantidad, el tamaño y la separación de los rastros a la escala de la vista.'
        )
        self.auto_settings_check.toggled.connect(self._settings_changed)
        self.reset_settings_button = QPushButton('Restablecer', panel)
        self.reset_settings_button.clicked.connect(self._reset_settings)
        mode.addWidget(self.auto_settings_check)
        mode.addStretch()
        mode.addWidget(self.reset_settings_button)
        layout.addLayout(mode)
        self.color_by_concentration_check = QCheckBox('Intensificar el color por concentración', panel)
        self.color_by_concentration_check.setToolTip(
            'Colorea el aporte acumulado que ha llegado desde aguas arriba. '
            'Usa las celdas que aportan, aunque se dibuje una selección de partículas.'
        )
        self.color_by_concentration_check.toggled.connect(self._settings_changed)
        layout.addWidget(self.color_by_concentration_check)

        pace = QFormLayout()
        pace.setContentsMargins(0, 0, 0, 0)
        self.start_slow_spin = QDoubleSpinBox(panel)
        self.start_slow_spin.setRange(1., 3.5)
        self.start_slow_spin.setDecimals(1)
        self.start_slow_spin.setSingleStep(.1)
        self.start_slow_spin.setValue(_DEFAULT_START_SLOW)
        self.start_slow_spin.setSuffix('×')
        self.start_slow_spin.setKeyboardTracking(False)
        pace_tip = (
            'Da más tiempo en pantalla al flujo de ladera y acelera la fase de cauces.'
            if self._channel_entry is not None else
            'Aumenta el tiempo dedicado a los primeros movimientos de las trayectorias.'
        )
        self.start_slow_spin.setToolTip(
            f'{pace_tip} Conserva la duración total. Con 1× no se redistribuye el tiempo.'
        )
        self.start_slow_spin.valueChanged.connect(self._settings_changed)
        pace.addRow('Ralentización inicial', self.start_slow_spin)
        layout.addLayout(pace)

        self.manual_controls = QWidget(panel)
        form = QFormLayout(self.manual_controls)
        form.setContentsMargins(0, 0, 0, 0)
        self.arrow_style_combo = QComboBox(self.manual_controls)
        for title, key in (('Rastros', 'trail'), ('Flechas', 'arrow'), ('Puntos', 'dot')):
            self.arrow_style_combo.addItem(title, key)
        self.arrow_style_combo.setCurrentIndex(self.arrow_style_combo.findData('arrow'))
        self.arrow_style_combo.currentIndexChanged.connect(self._settings_changed)
        form.addRow('Formato', self.arrow_style_combo)

        specs = (
            ('density_spin', 'Densidad', 10, 100, 'Porcentaje de trayectorias representativas visibles.'),
            ('arrow_size_spin', 'Longitud o tamaño', 35, 300, 'Longitud del rastro o la flecha. En puntos, diámetro.'),
            ('arrow_width_spin', 'Grosor', 35, 300, 'Grosor del trazo o del contorno del punto.'),
            ('opacity_spin', 'Opacidad', 25, 100, 'Visibilidad de los símbolos sobre el mapa o el relieve.'),
        )
        for name, label, low, high, tip in specs:
            field = QSpinBox(self.manual_controls)
            field.setRange(low, high)
            field.setSingleStep(5)
            field.setValue(_DEFAULT_SYMBOL_PERCENT if name == 'arrow_size_spin' else 100)
            field.setSuffix(' %')
            field.setKeyboardTracking(False)
            field.setToolTip(tip)
            field.valueChanged.connect(self._settings_changed)
            setattr(self, name, field)
            form.addRow(label, field)

        self.outline_check = QCheckBox('Contorno de contraste', self.manual_controls)
        self.outline_check.setChecked(True)
        self.outline_check.toggled.connect(self._settings_changed)
        form.addRow(self.outline_check)
        layout.addWidget(self.manual_controls)
        return panel

    def _set_settings_visible(self, visible):
        self.settings_panel.setVisible(visible)
        self.settings_button.setArrowType(Qt.DownArrow if visible else Qt.RightArrow)
        if not self.relief_check.isChecked():
            self.adjustSize()

    def _reset_settings(self):
        values = (
            (self.density_spin, 100), (self.arrow_size_spin, _DEFAULT_SYMBOL_PERCENT),
            (self.arrow_width_spin, 100), (self.opacity_spin, 100),
            (self.start_slow_spin, _DEFAULT_START_SLOW),
        )
        for field, value in values:
            with QSignalBlocker(field):
                field.setValue(value)
        with QSignalBlocker(self.arrow_style_combo), QSignalBlocker(self.outline_check):
            self.arrow_style_combo.setCurrentIndex(self.arrow_style_combo.findData('arrow'))
            self.outline_check.setChecked(True)
        with QSignalBlocker(self.auto_settings_check), QSignalBlocker(self.color_by_concentration_check):
            self.auto_settings_check.setChecked(True)
            self.color_by_concentration_check.setChecked(False)
        self.palette_combo.setCurrentIndex(0)
        self.set_playback_rate(_DEFAULT_SPEED)
        self.relief_check.setChecked(False)
        self.settings_button.setChecked(True)
        self._settings_changed()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize:
            self._queue_auto_settings()
        return super().eventFilter(watched, event)

    def _queue_auto_settings(self):
        if not self._closing and self.auto_settings_check.isChecked():
            self._auto_view_timer.start()

    def _screen_metrics(self, bounds):
        """Return the basin's projected dimensions in pixels."""
        if self.relief_check.isChecked() and self._relief is not None:
            return self._relief.symbol_view()
        settings = self._canvas.mapSettings()
        width, height = settings.outputSize().width(), settings.outputSize().height()
        destination = settings.destinationCrs()
        extent = QgsRectangle(*bounds)
        if destination.isValid() and destination != self._source_crs:
            try:
                transform = QgsCoordinateTransform(self._source_crs, destination, settings.transformContext())
                extent = transform.transformBoundingBox(extent)
            except QgsCsException:
                return width, height
        units_per_pixel = settings.mapUnitsPerPixel()
        if not math.isfinite(units_per_pixel) or units_per_pixel <= 0.:
            return width, height
        return extent.width() / units_per_pixel, extent.height() / units_per_pixel

    def _automatic_settings(self, concentration):
        bounds = getattr(self._data, 'map_extent', None)
        if bounds is None:
            east, north, _ = self._data.terrain
            bounds = float(east.min()), float(north.min()), float(east.max()), float(north.max())
        basin_width, basin_height = self._screen_metrics(bounds)
        native_area = max(1., (bounds[2] - bounds[0]) * (bounds[3] - bounds[1]))
        cells = self._data.cell_count
        count = getattr(self._data, 'particle_count', min(cells, 6000))
        cell_area = getattr(self._data, 'cell_area', native_area / max(1, cells))
        pixels_per_unit = math.sqrt(basin_width * basin_height / native_area)
        cell_pixels = math.sqrt(cell_area) * pixels_per_unit
        size = min(1.05, max(.70, .70 + .035 * cell_pixels))
        spacing = max(_AUTO_SPACING, 16. * size)
        painted_area = min(basin_width * basin_height, cell_pixels ** 2 * cells)
        # Budget over the whole basin so close-ups keep a useful local sample.
        # The renderer also separates marks where trajectories converge.
        budget = max(12, math.ceil(painted_area / spacing ** 2))
        density = min(1., budget / max(1, count))
        return _AnimationSettings(density=density, size=size, width=.85,
                                  start_slow=self.start_slow_spin.value(), opacity=.90,
                                  concentration=concentration, spacing=spacing,
                                  channel_entry=self._channel_entry)

    def _settings_changed(self, *_):
        automatic = self.auto_settings_check.isChecked()
        concentration = self.color_by_concentration_check.isChecked()
        layout_changed = self.manual_controls.isHidden() != automatic
        self.manual_controls.setEnabled(not automatic)
        self.manual_controls.setVisible(not automatic)
        if layout_changed and self.isVisible() and not self.relief_check.isChecked():
            self.adjustSize()
        if automatic:
            settings = self._automatic_settings(concentration)
        else:
            settings = _AnimationSettings(
                self.density_spin.value() / 100., self.arrow_size_spin.value() / 100.,
                self.arrow_width_spin.value() / 100., self.arrow_style_combo.currentData(),
                self.start_slow_spin.value(), self.opacity_spin.value() / 100., self.outline_check.isChecked(),
                concentration, channel_entry=self._channel_entry,
            )
        previous = self._settings
        if previous == settings:
            return
        self._settings = settings
        self._apply_appearance()
        if concentration != previous.concentration:
            self._set_palette()
        if self._overlay is not None:
            if (not concentration and self._progress > 0
                    and (settings.density != previous.density or previous.concentration)):
                self._set_unit_weight(self._data.frame_with_direction(0., density=settings.density)[2])
            self._render_progress(self._progress)

    def _apply_appearance(self):
        settings = self._settings
        if self._overlay is not None:
            self._overlay.spacing = settings.spacing
        if self._relief is not None:
            self._relief.symbol_spacing = settings.spacing
        for view in (self._overlay, self._relief):
            if view is not None:
                view.set_arrow_style(settings.size, settings.width, settings.style)
                view.set_symbol_visibility(settings.opacity, settings.outline)

    def playback_rate(self):
        position = self.speed_slider.value()
        if position <= _NORMAL_SPEED_STEP:
            return _MIN_SPEED ** (1. - position / _NORMAL_SPEED_STEP)
        return _MAX_SPEED ** ((position - _NORMAL_SPEED_STEP) / (_SPEED_STEPS - _NORMAL_SPEED_STEP))

    def set_playback_rate(self, rate):
        rate = max(_MIN_SPEED, min(_MAX_SPEED, float(rate)))
        if rate <= 1.:
            position = _NORMAL_SPEED_STEP * (1. - math.log(rate) / math.log(_MIN_SPEED))
        else:
            position = _NORMAL_SPEED_STEP + (_SPEED_STEPS - _NORMAL_SPEED_STEP) * math.log(rate, _MAX_SPEED)
        self.speed_slider.setValue(round(position))

    def _set_duration(self, *_):
        rate = self.playback_rate()
        multiplier = format_decimal(rate, '.3f' if rate < .1 else '.2f').rstrip('0').rstrip(',')
        self.speed_value_label.setText(f'{multiplier}×')
        minutes, seconds = divmod(round(_PLAYBACK_MS / (1000 * rate)), 60)
        duration = f'{minutes} min {seconds} s' if minutes else f'{seconds} s'
        self.speed_slider.setToolTip(f'Duración aproximada a esta velocidad · {duration}')
        if self._timer.isActive():
            self._elapsed.restart()

    def showEvent(self, event):
        super().showEvent(event)
        if self._overlay is None:
            self._fit_map(warn=False)
            self._auto_view_timer.stop()
            self._settings_changed()
            self._overlay = _FlowOverlay(
                self._canvas, self._source_crs, (self._data.outlet_x, self._data.outlet_y),
            )
            self.destroyed.connect(self._overlay.dispose)
            self._overlay.setVisible(not self.relief_check.isChecked())
            self._set_palette()
            self._apply_appearance()
            self._render_progress(self._progress)

    def _set_unit_weight(self, weights):
        self._unit_weight = max(1., float(np.mean(weights))) if len(weights) else 1.

    def _render_progress(self, progress, settings=None):
        self._progress = progress
        with QSignalBlocker(self.progress_slider):
            self.progress_slider.setValue(round(progress * _PROGRESS_STEPS))
        intervals = self._frame_intervals()
        self.progress_label.setText(f'{round(progress * 100)} % · {round(progress * intervals)}/{intervals}')
        settings = self._settings if settings is None else settings
        routed = settings.routed_progress(progress)
        if settings.channel_entry is not None:
            self.phase_label.setText('Fase de ladera' if routed < settings.channel_entry else 'Fase de cauces')
        if self._overlay is not None:
            x, y, weights, dx, dy = self._data.frame_with_direction(
                routed, density=settings.density, concentration=settings.concentration,
            )
            highlighted = self._data.farthest_particle(routed)
            if settings.concentration:
                # The shared map and relief ramps use thresholds 2, 4 and 8.
                weights = np.exp2(4. * weights)
                unit_weight = 1.
            else:
                if progress == 0:
                    self._set_unit_weight(weights)
                unit_weight = self._unit_weight
            if self.relief_check.isChecked() and self._relief is not None:
                self._relief.set_highlighted_particle(highlighted)
                self._relief.set_frame(x, y, weights, dx=dx, dy=dy, unit_weight=unit_weight)
            else:
                self._overlay.set_frame(x, y, weights, dx, dy, unit_weight, highlighted=highlighted)

    def _set_palette(self):
        colors = self.palette_combo.currentData()
        swatches = ''.join(f'<span style="color: {color}">■</span>' for color in colors)
        if self._settings.concentration:
            label, tip = 'Concentración', 'De menor a mayor aporte acumulado al llegar el flujo.'
        else:
            label, tip = 'Aporte relativo', 'De menor a mayor aporte representado por la partícula.'
        self.palette_legend.setText(f'{label}  {swatches}')
        self.palette_legend.setToolTip(tip)
        if self._overlay is not None:
            self._overlay.set_palette(colors)
        if self._relief is not None:
            self._relief.set_palette(colors)

    def _set_relief(self, enabled):
        if enabled and self._relief is None:
            from .flow_animation_relief import FlowAnimationRelief

            try:
                self._relief = FlowAnimationRelief(
                    self._data.terrain, (self._data.outlet_x, self._data.outlet_y), self,
                )
            except ValueError as error:
                with QSignalBlocker(self.relief_check):
                    self.relief_check.setChecked(False)
                QMessageBox.warning(self, 'Relieve 3D del Flujo D8', str(error))
                return
            self.layout().insertWidget(self.layout().indexOf(self.video_status), self._relief, 1)
            self._relief.set_palette(self.palette_combo.currentData())
            self._relief.view_changed.connect(self._queue_auto_settings)
            self._apply_appearance()
        if self._relief is not None:
            self._relief.setVisible(enabled)
        if self._overlay is not None:
            self._overlay.setVisible(not enabled)
        self._render_progress(self._progress)
        if enabled:
            self.resize(max(600, self.width()), max(420, self.height()))
        else:
            self.adjustSize()
        self._queue_auto_settings()

    def _zoom_view(self, closer):
        if self.relief_check.isChecked() and self._relief is not None:
            (self._relief.zoom_in if closer else self._relief.zoom_out)()
            return
        self._canvas.zoomByFactor(1. / _ZOOM_FACTOR if closer else _ZOOM_FACTOR)

    def _reset_view(self):
        if self.relief_check.isChecked() and self._relief is not None:
            self._relief.reset_view()
            return
        self._fit_map()

    def _fit_map(self, *, warn=True):
        bounds = getattr(self._data, 'map_extent', None)
        if bounds is None:
            east, north, _ = self._data.terrain
            bounds = float(east.min()), float(north.min()), float(east.max()), float(north.max())
        extent = QgsRectangle(*bounds)
        if extent.isEmpty():
            extent.grow(1.)
        extent.scale(1.15)
        settings = self._canvas.mapSettings()
        destination = settings.destinationCrs()
        if destination.isValid() and destination != self._source_crs:
            try:
                transform = QgsCoordinateTransform(self._source_crs, destination, settings.transformContext())
                extent = transform.transformBoundingBox(extent)
            except QgsCsException:
                if warn:
                    QMessageBox.warning(self, 'Flujo D8',
                                        'No se pudo encuadrar la cuenca en el sistema de coordenadas del mapa.')
                return
        self._canvas.setExtent(extent)
        self._canvas.refresh()

    def _set_playing(self, playing):
        if playing:
            self._elapsed.start()
            self._timer.start()
        else:
            self._timer.stop()
        self.play_button.setText('Pausar' if playing else 'Reproducir')
        self.play_button.setStyleSheet(_PAUSE_BUTTON_STYLE if playing else _COMPACT_BUTTON_STYLE)
        if playing:
            pixmap = self.style().standardIcon(QStyle.SP_MediaPause).pixmap(self.play_button.iconSize())
            painter = QPainter(pixmap)
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            painter.fillRect(pixmap.rect(), Qt.white)
            painter.end()
            self.play_button.setIcon(QIcon(pixmap))
        else:
            self.play_button.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))

    @staticmethod
    def _frame_intervals():
        return max(1, round(_PLAYBACK_MS * _VIDEO_FPS / 1000))

    def _go_to(self, progress):
        self._resume_after_seek = False
        self._set_playing(False)
        self._render_progress(progress)

    def _step_frame(self, direction):
        intervals = self._frame_intervals()
        position = self._progress * intervals
        next_frame = math.ceil(position - 1e-8) - 1 if direction < 0 else math.floor(position + 1e-8) + 1
        self._go_to(max(0, min(intervals, next_frame)) / intervals)

    def _restart(self):
        self._render_progress(0.)
        self._set_playing(True)

    def _toggle_playback(self):
        if self._timer.isActive():
            self._set_playing(False)
        elif self._progress >= 1.:
            self._restart()
        else:
            self._set_playing(True)

    def _advance(self):
        elapsed = self._elapsed.restart()
        progress = min(1., self._progress + elapsed * self.playback_rate() / _PLAYBACK_MS)
        self._render_progress(progress)
        if progress >= 1.:
            self._set_playing(False)

    def _seek(self, value):
        self._render_progress(value / _PROGRESS_STEPS)
        if self._progress >= 1.:
            self._set_playing(False)
        elif self._timer.isActive():
            self._elapsed.restart()

    def _begin_seek(self):
        self._resume_after_seek = self._timer.isActive()
        self._set_playing(False)

    def _end_seek(self):
        if self._resume_after_seek and self._progress < 1.:
            self._set_playing(True)
        self._resume_after_seek = False

    def _save_video(self):
        if self._video_export is not None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, 'Guardar vídeo del Flujo D8', 'Flujo D8.avi', 'Vídeo AVI (*.avi)',
        )
        if not filename:
            return
        destination = Path(filename)
        if destination.suffix.lower() != '.avi':
            destination = destination.with_name(destination.name + '.avi')
            if destination.exists() and QMessageBox.question(
                    self, 'Guardar vídeo del Flujo D8',
                    f'¿Reemplazar el vídeo «{destination.name}»?',
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return

        view = self._relief if self.relief_check.isChecked() else self._canvas.viewport()
        settings = self._settings
        duration_seconds = _PLAYBACK_MS / (1000 * self.playback_rate())
        fps = max(1, min(_VIDEO_FPS, math.floor(MAX_VIDEO_FRAMES / duration_seconds)))
        frames = max(2, round(fps * duration_seconds))
        original_size = view.grab().size()
        if original_size.isEmpty():
            QMessageBox.warning(self, 'Guardar vídeo del Flujo D8', 'No se pudo capturar la vista activa.')
            return
        frame_size = original_size
        width, height = (960, 540) if frames > 3600 else (1280, 720)
        if original_size.width() > width or original_size.height() > height:
            frame_size = original_size.scaled(width, height, Qt.KeepAspectRatio)

        def capture(progress):
            self._render_progress(progress, settings)
            image = view.grab().toImage()
            if image.size() == frame_size:
                return image
            scaled = image.scaled(frame_size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(1.)
            frame = QImage(frame_size, QImage.Format_RGB32)
            frame.fill(QColor('#182630'))
            painter = QPainter(frame)
            painter.drawImage((frame.width() - scaled.width()) // 2,
                              (frame.height() - scaled.height()) // 2, scaled)
            painter.end()
            return frame

        self._video_restore = self._progress, self._timer.isActive()
        self._set_playing(False)
        self.video_status.hide()
        progress = QProgressDialog('Guardando vídeo AVI…', 'Cancelar', 0, frames, self)
        progress.setWindowTitle('Flujo D8')
        progress.setWindowModality(Qt.ApplicationModal)
        progress.setMinimumDuration(0)
        progress.setAutoReset(False)
        progress.setAutoClose(False)
        self._video_progress = progress
        exporter = FlowVideoExport(destination, capture, fps=fps, frame_count=frames, parent=self)
        self._video_export = exporter
        exporter.progress.connect(lambda value, total: progress.setValue(value))
        exporter.finished.connect(self._video_finished)
        self.destroyed.connect(exporter.cancel)
        progress.canceled.connect(exporter.cancel)
        progress.show()
        exporter.start()

    def _video_finished(self, error):
        if sip.isdeleted(self):
            return
        exporter, self._video_export = self._video_export, None
        progress, self._video_progress = self._video_progress, None
        if progress is not None:
            progress.hide()
            progress.deleteLater()
        if exporter is not None:
            exporter.deleteLater()
        if self._closing:
            return
        position, was_playing = self._video_restore
        self._video_restore = None
        self._render_progress(position)
        self._set_playing(was_playing)
        if not error:
            self.video_status.setText('Vídeo AVI guardado.')
            self.video_status.setToolTip(str(exporter.destination))
            self.video_status.show()
        elif error != 'Exportación cancelada.':
            QMessageBox.warning(self, 'Guardar vídeo del Flujo D8', error)

    def done(self, result):
        self._closing = True
        self._timer.stop()
        self._auto_view_timer.stop()
        if self._video_export is not None:
            self._video_export.cancel()
        if self._overlay is not None:
            self._overlay.dispose()
            self._overlay = None
        super().done(result)

    def dispose(self, *_):
        if not sip.isdeleted(self):
            self.reject()
