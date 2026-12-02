"""Reproduce the D8 animation as a temporary overlay on the QGIS canvas."""

import math
from pathlib import Path

import numpy as np

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QElapsedTimer, QPointF, QSignalBlocker, QTimer, Qt
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QProgressDialog,
    QPushButton, QSlider, QVBoxLayout,
)
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException
from qgis.gui import QgsMapCanvasItem

from .flow_animation_video import FlowVideoExport
from .native_decimal import format_decimal


_PLAYBACK_MS = 16000
_PROGRESS_STEPS = 1000
_VIDEO_FPS = 24
_ARROW_WIDTHS = (1.5, 2., 2.5, 3.)
_ARROW_LENGTHS = (8., 10., 12., 14.)
_RAMPS = (
    ('Azul', ('#64DFFF', '#39AAF4', '#2376DB', '#174D91')),
    ('Violeta', ('#F4D6FF', '#DA98F4', '#A85DDA', '#7138B2')),
    ('Viridis', ('#5B2A88', '#2D7D8D', '#58BA66', '#FDE725')),
)


class _FlowOverlay(QgsMapCanvasItem):
    """Keep projected particle positions off the layer tree and out of the project."""

    def __init__(self, canvas, source_crs, outlet):
        super().__init__(canvas)
        self._canvas = canvas
        self._source_crs = source_crs
        self._native_outlet = outlet
        self._outlet = None
        self._frame = ((), (), (), (), ())
        self._groups = [() for _ in _ARROW_WIDTHS]
        self._heading_groups = [() for _ in _ARROW_WIDTHS]
        self._palette = _RAMPS[0][1]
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

    def set_frame(self, x, y, weights, dx, dy, unit_weight):
        buckets = np.searchsorted((2, 4, 8), weights / unit_weight, side='right')
        self._frame = (x, y, buckets, dx, dy)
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
        self.update()

    def paint(self, painter, option=None, widget=None):
        canvas = self._canvas
        if painter is None or canvas is None or sip.isdeleted(canvas):
            return
        map_to_pixel = canvas.mapSettings().mapToPixel()
        position = self.pos()
        visible_bounds = self.boundingRect().adjusted(-10, -10, 10, 10)

        def canvas_point(coordinate):
            point = map_to_pixel.transform(*coordinate)
            return QPointF(point.x() - position.x(), point.y() - position.y())

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        for width, length, color, coordinates, headings in zip(
                _ARROW_WIDTHS, _ARROW_LENGTHS, self._palette, self._groups, self._heading_groups):
            arrows = QPainterPath()
            dots = QPainterPath()
            for coordinate, heading in zip(coordinates, headings):
                tip = canvas_point(coordinate)
                if not visible_bounds.contains(tip):
                    continue
                ahead = canvas_point(heading) if heading is not None else tip
                vector = ahead - tip
                distance = math.hypot(vector.x(), vector.y())
                if distance < 1e-5:
                    dots.addEllipse(tip, .9, .9)
                    continue
                direction = vector / distance
                tail = tip - direction * length
                neck = tip - direction * (length * .42)
                side = QPointF(-direction.y(), direction.x()) * (length * .3)
                arrows.moveTo(tail)
                arrows.lineTo(tip)
                arrows.moveTo(neck + side)
                arrows.lineTo(tip)
                arrows.lineTo(neck - side)
            if arrows.isEmpty() and dots.isEmpty():
                continue
            painter.setPen(QPen(QColor('#182630'), width + 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(arrows)
            painter.drawPath(dots)
            painter.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(arrows)
            painter.drawPath(dots)
        if self._outlet is not None:
            outlet = canvas_point(self._outlet)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor('#FFFFFF'), 4))
            painter.drawEllipse(outlet, 8, 8)
            painter.setPen(QPen(QColor('#603291'), 2))
            painter.drawEllipse(outlet, 8, 8)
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
        self._resume_after_seek = False
        self._elapsed = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance)
        canvas.destroyed.connect(self.dispose)

        self.play_button = QPushButton('Reproducir', self)
        self.play_button.clicked.connect(self._toggle_playback)
        restart = QPushButton('Reiniciar', self)
        restart.clicked.connect(self._restart)
        self.speed_combo = QComboBox(self)
        self.speed_combo.setAccessibleName('Velocidad de reproducción')
        for label, rate in (('0,5×', .5), ('1×', 1.), ('2×', 2.), ('4×', 4.)):
            self.speed_combo.addItem(label, rate)
        self.speed_combo.setCurrentIndex(1)
        self.palette_combo = QComboBox(self)
        self.palette_combo.setAccessibleName('Rampa de aportes relativos')
        for label, colors in _RAMPS:
            self.palette_combo.addItem(label, colors)
        self.palette_combo.currentIndexChanged.connect(self._set_palette)
        self.palette_legend = QLabel(self)
        self.palette_legend.setToolTip('El color indica el aporte relativo que representa cada flecha.')
        self.relief_check = QCheckBox('Relieve 3D', self)
        self.relief_check.toggled.connect(self._set_relief)
        self.video_button = QPushButton('Guardar vídeo', self)
        self.video_button.clicked.connect(self._save_video)
        close = QPushButton('Cerrar', self)
        close.clicked.connect(self.reject)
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
        self.progress_label = QLabel('0 %', self)
        self.progress_label.setMinimumWidth(self.progress_label.fontMetrics().horizontalAdvance('100 %') + 4)
        self.progress_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        layout = QVBoxLayout(self)
        if max_elevation_m is not None:
            elevation = format_decimal(max_elevation_m, '.2f')
            layout.addWidget(QLabel(f'Aportes a cota ≤ {elevation} m', self))
        mode = QHBoxLayout()
        mode.addWidget(self.relief_check)
        mode.addStretch()
        mode.addWidget(self.palette_legend)
        mode.addWidget(self.palette_combo)
        layout.addLayout(mode)
        self._set_palette()
        progress = QHBoxLayout()
        progress.addWidget(self.progress_slider, 1)
        progress.addWidget(self.progress_label)
        layout.addLayout(progress)
        controls = QHBoxLayout()
        controls.addWidget(self.play_button)
        controls.addWidget(restart)
        controls.addWidget(self.speed_combo)
        controls.addStretch()
        controls.addWidget(self.video_button)
        controls.addWidget(close)
        layout.addLayout(controls)
        layout.addWidget(self.video_status)

    def showEvent(self, event):
        super().showEvent(event)
        if self._overlay is None:
            self._overlay = _FlowOverlay(
                self._canvas, self._source_crs, (self._data.outlet_x, self._data.outlet_y),
            )
            self.destroyed.connect(self._overlay.dispose)
            self._overlay.setVisible(not self.relief_check.isChecked())
            self._set_palette()
            self._restart()

    def _render_progress(self, progress):
        self._progress = progress
        with QSignalBlocker(self.progress_slider):
            self.progress_slider.setValue(round(progress * _PROGRESS_STEPS))
        self.progress_label.setText(f'{round(progress * 100)} %')
        if self._overlay is not None:
            x, y, weights, dx, dy = self._data.frame_with_direction(progress)
            if progress == 0:
                self._unit_weight = max(1., self._data.cell_count / max(1, len(weights)))
            if self.relief_check.isChecked() and self._relief is not None:
                self._relief.set_frame(x, y, weights, dx=dx, dy=dy, unit_weight=self._unit_weight)
            else:
                self._overlay.set_frame(x, y, weights, dx, dy, self._unit_weight)

    def _set_palette(self):
        colors = self.palette_combo.currentData()
        swatches = ''.join(f'<span style="color: {color}">■</span>' for color in colors)
        self.palette_legend.setText(f'Aporte relativo  {swatches}')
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
        if self._relief is not None:
            self._relief.setVisible(enabled)
        if self._overlay is not None:
            self._overlay.setVisible(not enabled)
        self._render_progress(self._progress)
        if enabled:
            self.resize(max(600, self.width()), max(420, self.height()))
        else:
            self.adjustSize()

    def _set_playing(self, playing):
        if playing:
            self._elapsed.start()
            self._timer.start()
        else:
            self._timer.stop()
        self.play_button.setText('Pausar' if playing else 'Reproducir')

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
        progress = min(1., self._progress + elapsed * self.speed_combo.currentData() / _PLAYBACK_MS)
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
        original_size = view.grab().size()
        if original_size.isEmpty():
            QMessageBox.warning(self, 'Guardar vídeo del Flujo D8', 'No se pudo capturar la vista activa.')
            return
        frame_size = original_size
        if original_size.width() > 1280 or original_size.height() > 720:
            frame_size = original_size.scaled(1280, 720, Qt.KeepAspectRatio)

        def capture(progress):
            self._render_progress(progress)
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

        duration_seconds = _PLAYBACK_MS / (1000 * self.speed_combo.currentData())
        frames = max(2, round(_VIDEO_FPS * duration_seconds))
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
        exporter = FlowVideoExport(destination, capture, fps=_VIDEO_FPS, frame_count=frames, parent=self)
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
        if self._video_export is not None:
            self._video_export.cancel()
        if self._overlay is not None:
            self._overlay.dispose()
            self._overlay = None
        super().done(result)

    def dispose(self, *_):
        if not sip.isdeleted(self):
            self.reject()
