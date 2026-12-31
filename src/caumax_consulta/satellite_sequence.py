"""Chronological collections of watershed images and independent basin statistics."""
import csv
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
from osgeo import gdal

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QColor, QDesktopServices, QImage, QPainter, QPen
from qgis.PyQt.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QLabel, QListWidget,
                                 QListWidgetItem, QPushButton, QSlider, QVBoxLayout, QWidget,
                                 QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                                 QGroupBox, QLineEdit, QSpinBox)

from qgis.core import QgsApplication

from . import satellite_output
from .chart_export import ChartContextMenu
from .chart_workbook import Chart, Series
from .satellite_compare import SatelliteCompare
from .satellite_radar_timeline import CADENCE_MINUTES, RadarTimeline, radar_label, radar_status

MAX_FRAMES = 120


def choose(parent, scenes, *, radar_timeline=False):
    dialog = QDialog(parent)
    dialog.setWindowTitle('Seleccionar horas del radar' if radar_timeline else 'Seleccionar imágenes de la secuencia')
    layout = QVBoxLayout(dialog)
    minimum = 1 if radar_timeline else 3
    count = QLabel(f'Selecciona de {minimum} a {MAX_FRAMES} fechas u horas UTC.')
    layout.addWidget(count)
    entries = QListWidget()
    entries.setSelectionMode(QAbstractItemView.ExtendedSelection)
    for scene in scenes:
        item = QListWidgetItem(scene['date'].replace('T', ' ').replace('Z', ' UTC') +
                               ' · ' + scene.get('detail', ''))
        item.setData(Qt.UserRole, scene)
        entries.addItem(item)
    layout.addWidget(entries)
    bar = QHBoxLayout()
    all_items = QPushButton('Seleccionar todas')
    all_items.setEnabled(len(scenes) <= MAX_FRAMES)
    all_items.clicked.connect(entries.selectAll)
    start = QPushButton('Ver línea temporal' if radar_timeline else 'Preparar secuencia')
    start.setEnabled(False)
    start.clicked.connect(dialog.accept)
    close = QPushButton('Cancelar')
    close.clicked.connect(dialog.reject)
    for button in (all_items, close, start):
        bar.addWidget(button)
    layout.addLayout(bar)

    def update():
        n = len(entries.selectedItems())
        start.setEnabled(minimum <= n <= MAX_FRAMES)
        count.setText(f'{n} seleccionadas · De {minimum} a {MAX_FRAMES} imágenes')

    entries.itemSelectionChanged.connect(update)
    if len(scenes) <= MAX_FRAMES:
        entries.selectAll()
    dialog.resize(640, 500)
    return ([i.data(Qt.UserRole) for i in entries.selectedItems()]
            if dialog.exec_() else [])


def download(provider, product, scenes, area, grid, folder, mask_clouds, cancel, progress, *,
             radar_timeline=False, **access):
    """Reuse the single-scene output and retain ordered frames with explicit gaps."""
    n = len(scenes)
    minimum = 1 if radar_timeline and product['id'] in CADENCE_MINUTES else 3
    if not minimum <= n <= MAX_FRAMES or len({scene['date'] for scene in scenes}) != n:
        raise ValueError(f'Elige de {minimum} a {MAX_FRAMES} fechas distintas.')
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    mask, _ = satellite_output._mask(area.basin_polygon, grid)
    entries = []
    target = folder / f"secuencia_{product['id']}_{uuid4().hex[:8]}"
    with TemporaryDirectory(dir=folder, prefix='.hc-secuencia-') as tmp:
        stage = Path(tmp) / 'secuencia'
        stage.mkdir()
        for i, scene in enumerate(scenes):
            if cancel():
                raise InterruptedError()
            report = lambda value: progress((i + value / 100) * 100 / n)
            row = dict(day=scene['date'], mean=None, low=None, high=None, unit='', coverage=None, error='')
            local = access.get('local_files')
            options = {'local_files': [local[i]]} if local else access
            try:
                result = satellite_output.download(provider, product, [scene], area, grid, stage,
                                                   mask_clouds, cancel, report, **options)
            except (OSError, ValueError, RuntimeError) as error:
                if cancel():
                    raise InterruptedError() from error
                row['error'] = str(error)[:350]
            else:
                observation = result['rows'][0]
                raster = result['folder'] / observation['file']
                if 'basin' in observation:
                    values = observation['basin']
                    row.update(mean=values['mean'], coverage=values['valid_pct'], unit=values['unit'])
                    row['low'], row['high'] = values.get('intervals', {}).get('mean', (None, None))
                    if 'radar' in values:
                        row['radar'] = values['radar']
                elif product['kind'] in ('index', 'soil', 'rate'):
                    ds = gdal.Open(str(raster))
                    vals = ds.ReadAsArray()
                    valid = mask & np.isfinite(vals) & (vals != ds.GetRasterBand(1).GetNoDataValue())
                    row['coverage'] = 100 * int(valid.sum()) / int(mask.sum())
                    if valid.any():
                        row['mean'] = float(vals[valid].mean(dtype=np.float64))
                    row['unit'] = product.get('unit') or ('%' if product['kind'] == 'soil' else 'índice')
                dest = stage / f'{i + 1:03d}.png'
                preview = result['previews'][0]
                if not preview.scaled(1200, 900, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(dest)):
                    raise OSError('No se pudo guardar una imagen de la secuencia.')
                row.update(image=dest.name, raster=raster.relative_to(stage).as_posix())
            entries.append(row)
            report(100)
        if minimum == 3 and not any(row.get('image') for row in entries):
            raise ValueError(entries[0]['error'] or 'Ninguna fecha contiene datos.')
        manifest = dict(version=1, product=product['label'], product_id=product['id'], credit=product.get('credit', ''),
                        cadence=product.get('cadence', ''), area_km2=area.basin_km2,
                        basin=area.basin_polygon.hex(), grid=grid, frames=entries)
        write_manifest(stage, manifest)
        if cancel():
            raise InterruptedError()
        stage.rename(target)
    return target / 'secuencia.json'


def write_manifest(stage, manifest):
    entries = manifest['frames']
    (stage / 'secuencia.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False),
                                         encoding='utf-8')
    with (stage / 'Medias_cuenca.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        fields = ('day', 'mean', 'low', 'high', 'unit', 'coverage', 'raster', 'error')
        headers = ('Fecha UTC', 'Media', 'Límite inferior', 'Límite superior',
                   'Unidad', 'Cobertura (%)', 'Ráster', 'Incidencia')
        product = manifest.get('product_id')
        radar = product in CADENCE_MINUTES
        if radar:
            fields += ('radar_label', 'radar_coverage')
            headers += ('Señal radar', 'Cuenca interpretable (%)')
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter=';', extrasaction='ignore')
        writer.writerow(dict(zip(fields, headers)))
        for row in entries:
            if radar:
                state, observed = radar_status(row, product)
                row = dict(row, radar_label=radar_label(state, product), radar_coverage=observed)
            writer.writerow({k: str(v).replace('.', ',') if isinstance(v, float) else v for k, v in row.items()})


def observation_time(day):
    text = day.replace('Z', '+00:00') if 'T' in day else day + 'T00:00:00+00:00'
    return datetime.fromisoformat(text).timestamp()


def draw_basin_plot(painter, bounds, frames, position):
    times = [observation_time(r['day']) for r in frames]
    painter.setRenderHint(QPainter.Antialiasing)
    painter.fillRect(bounds, QColor('#f3f8fa'))
    rect = bounds.adjusted(59, 21, -19, -25)
    if rect.width() < 5:
        return
    edges = [r[k] for r in frames for k in ('mean', 'low', 'high') if r[k] is not None]
    painter.setPen(QColor('#244158'))
    if not edges:
        painter.drawText(bounds, Qt.AlignCenter, 'Las imágenes seleccionadas no ofrecen una media numérica.')
        return
    low, high = min(edges), max(edges)
    pad = (high - low) * .10 or max(abs(high) * .05, .01)
    unit = next((r['unit'] for r in frames if r['unit']), '')
    low, high = (max(0., low - pad) if unit in ('mm', 'mm/h') else low - pad), high + pad
    span = times[-1] - times[0]
    x = lambda i: rect.left() + rect.width() * (times[i] - times[0]) / (span or 1)
    y = lambda v: rect.bottom() - rect.height() * (v - low) / (high - low)
    painter.drawText(8, 15, f'Media en la cuenca · {unit}')
    for fraction in (0., .5, 1.):
        value = low + fraction * (high - low)
        ordinate = y(value)
        painter.setPen(QColor('#cedde5'))
        painter.drawLine(QPointF(rect.left(), ordinate), QPointF(rect.right(), ordinate))
        painter.setPen(QColor('#244158'))
        painter.drawText(QRectF(0, ordinate - 8, 54, 16), Qt.AlignRight | Qt.AlignVCenter, f'{value:.3g}')
    painter.setPen(QPen(QColor('#c97329'), 1.5))
    painter.drawLine(QPointF(x(position), rect.top()), QPointF(x(position), rect.bottom()))
    painter.setPen(QPen(QColor('#196489'), 2))
    painter.setBrush(QColor('#196489'))
    for i, row in enumerate(frames):
        if row['mean'] is not None:
            painter.drawEllipse(QPointF(x(i), y(row['mean'])), 3, 3)
        elif row['low'] is not None:
            middle = x(i)
            lower = y(row['low'])
            upper = y(row['high']) if row['high'] is not None else rect.top()
            painter.drawLine(QPointF(middle, lower), QPointF(middle, upper))
            painter.drawLine(QPointF(middle - 3, lower), QPointF(middle + 3, lower))
            if row['high'] is not None:
                painter.drawLine(QPointF(middle - 3, upper), QPointF(middle + 3, upper))
    painter.setPen(QColor('#244158'))
    painter.drawText(QRectF(rect.left(), rect.bottom() + 4, rect.width(), 18),
                     Qt.AlignCenter, frames[position]['day'])


class BasinPlot(QWidget):
    """Draw observed values and interval bounds at acquisition time."""
    def __init__(self, frames, parent):
        super().__init__(parent)
        self.frames = frames
        self.position = 0
        self.setMinimumHeight(155)
        self.chart_menu = ChartContextMenu(self, 'Serie de observaciones de cuenca',
                                           dataset=self._export_dataset, available=self._has_export)

    def _has_export(self):
        return any(row[key] is not None for row in self.frames for key in ('mean', 'low', 'high'))

    def _export_dataset(self):
        if not self._has_export():
            return None
        unit = next((row['unit'] for row in self.frames if row['unit']), '')
        x_title, y_title = 'Tiempo desde la primera observación (h)', f'Valor observado ({unit})' if unit else 'Valor observado'
        keys = ('mean', 'low', 'high')
        names = ('Media de cuenca', 'Límite inferior', 'Límite superior')
        first = observation_time(self.frames[0]['day'])
        rows = [(row['day'], (observation_time(row['day']) - first) / 3600,
                 *(row[key] for key in keys)) for row in self.frames]
        series = tuple(Series(name, 1, index, '196489', width=0, marker='196489')
                       for index, (key, name) in enumerate(zip(keys, names), 2)
                       if any(row[key] is not None for row in self.frames))
        return ('Adquisición (UTC)', x_title, *names), rows, (
            Chart('Observaciones sobre la cuenca', x_title, y_title, series),)

    def paintEvent(self, event):
        painter = QPainter(self)
        draw_basin_plot(painter, QRectF(self.rect()), self.frames, self.position)
        painter.end()


class SequenceDialog(QDialog):
    def __init__(self, file, parent, outline=()):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.folder = Path(file).parent
        file = Path(file)
        if file.stat().st_size > 32 * 1024**2:
            raise ValueError('El manifiesto de la secuencia supera el tamaño admitido.')
        with file.open(encoding='utf-8') as stream:
            manifest = json.load(stream)
        frames = manifest['frames']
        self.manifest = manifest
        self.credit = manifest.get('credit', '')
        self.cadence = manifest.get('cadence', '')
        if not outline and 'basin' in manifest:
            from .satellite_area import image_outline
            outline = image_outline(bytes.fromhex(manifest['basin']), manifest['grid'])
        product = manifest.get('product_id')
        minimum = 2 if manifest.get('fusion') else 1 if product in CADENCE_MINUTES else 3
        if (manifest.get('version') != 1 or not minimum <= len(frames) <= MAX_FRAMES or
                any(r.get('image') and r['image'] != f'{i + 1:03d}.png' for i, r in enumerate(frames))):
            raise ValueError('Colección de Satélite no válida.')
        times = [observation_time(r['day']) for r in frames]
        if any(b <= a for a, b in zip(times, times[1:])):
            raise ValueError('Las fechas de la secuencia deben estar ordenadas y ser distintas.')
        self.frames, self.outline = frames, outline
        self.setWindowTitle('Secuencia de Satélite · ' + manifest['product'])
        layout = QVBoxLayout(self)
        self.viewer = SatelliteCompare(self)
        layout.addWidget(self.viewer, 1)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.PlainText)
        layout.addWidget(self.detail)
        self.plot = BasinPlot(frames, self)
        layout.addWidget(self.plot)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, len(frames) - 1)
        self.slider.valueChanged.connect(self._display)
        self.timeline = RadarTimeline(frames, times, product, self) if product in CADENCE_MINUTES else None
        if self.timeline is not None:
            self.timeline.selected.connect(self.slider.setValue)
            layout.addWidget(self.timeline)
        layout.addWidget(self.slider)
        settings = QHBoxLayout()
        self.start = QSpinBox()
        self.end = QSpinBox()
        for item in (self.start, self.end):
            item.setRange(1, len(frames))
        self.end.setValue(len(frames))
        for item in (self.start, self.end):
            item.valueChanged.connect(self._range_changed)
        self.speed = QDoubleSpinBox()
        self.speed.setRange(.1, 8)
        self.speed.setValue(.65)
        self.speed.setDecimals(2)
        self.speed.setSingleStep(.1)
        self.speed.setSuffix(' s/imagen')
        self.speed.valueChanged.connect(self._speed_changed)
        for label, item in (('Desde', self.start), ('Hasta', self.end), ('Pausa por imagen', self.speed)):
            settings.addWidget(QLabel(label))
            settings.addWidget(item)
        self.direction = QComboBox()
        self.direction.addItems(['Cronológico', 'Inverso', 'Ida y vuelta'])
        self.direction.currentIndexChanged.connect(self._range_changed)
        settings.addWidget(self.direction)
        self.loop = QCheckBox('Bucle')
        self.loop.setChecked(True)
        settings.addWidget(self.loop)
        self.graph = QCheckBox('Gráfica')
        self.graph.setChecked(True)
        self.graph.toggled.connect(self.plot.setVisible)
        settings.addWidget(self.graph)
        layout.addLayout(settings)

        bar = QHBoxLayout()
        self.play = QPushButton('Reproducir')
        self.play.setCheckable(True)
        self.play.toggled.connect(self._toggle)
        self.timer = QTimer(self)
        self.timer.setInterval(650)
        self.timer.timeout.connect(self._advance)
        browse = QPushButton('Abrir carpeta')
        browse.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))))
        self.export = QPushButton('Guardar MP4…')
        self.export.clicked.connect(self._save_video)
        self.video = None
        self.dss = None
        self.fusion_task = None
        self.combine_radar = QPushButton('Combinar AEMET + OPERA…')
        self.combine_radar.clicked.connect(self._combine_radar)
        self.combine_radar.setVisible(manifest.get('product_id') == 'aemet_ppi')
        self.export_dss = QPushButton('Exportar HEC-DSS…')
        self.export_dss.setToolTip('Preparar rejillas de lluvia para Gridded Precipitation y ModClark.')
        self.export_dss.clicked.connect(self._save_dss)
        self.ai = QPushButton('Interpretar con IA')
        self.ai.setToolTip('Envía únicamente los valores numéricos de la secuencia al servicio de IA.')
        self.ai.clicked.connect(self._ask_ai)
        self.request = None
        self.interpretations = {}
        close = QPushButton('Cerrar')
        close.clicked.connect(self.close)
        for button in (self.play, self.export, self.export_dss, self.combine_radar, self.ai, browse, close):
            bar.addWidget(button)
        layout.addLayout(bar)

        self.ai_status = QLabel()
        self.ai_status.setTextFormat(Qt.PlainText)
        self.ai_status.setWordWrap(True)
        layout.addWidget(self.ai_status)
        for attribute, title in (('stage', 'Interpretación IA hasta la imagen actual'),
                                 ('overview', 'Interpretación IA de toda la secuencia')):
            card = QGroupBox(title)
            card_layout = QVBoxLayout(card)
            label = QLabel('Pulsa «Interpretar con IA» para generar el texto.')
            label.setWordWrap(True)
            label.setTextFormat(Qt.PlainText)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            card_layout.addWidget(label)
            setattr(self, attribute, label)
            layout.addWidget(card)
        self._position = None
        self.resize(850, 710)
        self._display(0)

    def _order(self):
        order = list(range(self.start.value() - 1, self.end.value()))
        if self.direction.currentIndex() == 1:
            return order[::-1]
        if self.direction.currentIndex() == 2:
            return order + order[-2:0:-1] + ([] if self.loop.isChecked() else order[:1])
        return order

    def _range_changed(self, *_):
        self.end.setMinimum(self.start.value())
        self.start.setMaximum(self.end.value())
        self._position = None

    def _speed_changed(self, seconds):
        self.timer.setInterval(round(seconds * 1000))

    def _toggle(self, active):
        self.play.setText('Pausa' if active else 'Reproducir')
        if active:
            order = self._order()
            if self._position is None or self._position >= len(order) or order[self._position] != self.slider.value():
                self._position = order.index(self.slider.value()) if self.slider.value() in order else 0
            if self._position == len(order) - 1:
                self._position = 0
            self.slider.setValue(order[self._position])
            self.timer.start()
        else:
            self.timer.stop()

    def _advance(self):
        order = self._order()
        if self._position is None or self._position >= len(order) or order[self._position] != self.slider.value():
            self._position = order.index(self.slider.value()) if self.slider.value() in order else -1
        self._position += 1
        if self._position == len(order):
            self._position = None
            if not self.loop.isChecked():
                self.play.setChecked(False)
                return
            self._position = 0
        self.slider.setValue(order[self._position])

    def _ask_ai(self):
        from .satellite_sequence_ai import SequenceInterpretation, summary
        self.ai.setEnabled(False)
        self.request = SequenceInterpretation(self, summary(self.frames, self.cadence))
        self.request.interpretations_ready.connect(self._interpretation_ready)
        self.request.status_changed.connect(self.ai_status.setText)
        self.request.finished.connect(self._ai_finished)

    def _interpretation_ready(self, result):
        self.interpretations = result['stages']
        self.overview.setText(result['global_summary'])
        self._update_stage(self.slider.value())

    def _update_stage(self, i):
        if self.interpretations:
            self.stage.setText(self.interpretations[str(i + 1)])

    def _ai_finished(self):
        self.ai.setEnabled(True)
        self.request.deleteLater()
        self.request = None

    def _save_video(self):
        from .satellite_sequence_video import VideoTask, ffmpeg_executable, frame_image
        if self.video is not None:
            self.video.cancel()
            return
        encoder = ffmpeg_executable()
        if not encoder:
            self.ai_status.setText('Para exportar MP4 instala FFmpeg y añade su carpeta al PATH.')
            return
        box = QDialog(self)
        box.setWindowTitle('Ajustes de exportación MP4')
        form = QFormLayout(box)
        title = QLineEdit(self.windowTitle().split(' · ')[-1])
        title.setMaxLength(90)
        resolution = QComboBox()
        for width, height in ((1280, 720), (1920, 1080), (2560, 1440)):
            resolution.addItem(f'{width} × {height}', (width, height))
        fps = QSpinBox()
        fps.setRange(5, 60)
        fps.setValue(25)
        caption = QCheckBox('Fecha UTC, media y cobertura')
        caption.setChecked(True)
        graph = QCheckBox('Incluir la gráfica sincronizada')
        graph.setChecked(self.graph.isChecked())
        form.addRow('Título', title)
        form.addRow('Resolución', resolution)
        form.addRow('Fotogramas/s', fps)
        form.addRow(caption)
        form.addRow(graph)
        form.addRow(QLabel(f'{len(self._order())} imágenes · {self.speed.value():g} s/imagen'))
        save = QPushButton('Elegir archivo MP4…')
        save.clicked.connect(box.accept)
        form.addRow(save)
        if not box.exec_():
            return
        destination, _ = QFileDialog.getSaveFileName(self, 'Guardar MP4', str(self.folder / 'Secuencia.mp4'),
                                                      'Vídeo MP4 (*.mp4)')
        if not destination:
            return
        if not destination.lower().endswith('.mp4'):
            destination += '.mp4'
        size = resolution.currentData()
        options = dict(size=size, fps=fps.value(), seconds=self.speed.value(), paint=dict(
            size=size, title=title.text(), caption=caption.isChecked(), chart=graph.isChecked(),
            plot=draw_basin_plot, outline=self.outline, credit=self.credit))
        task = self.video = VideoTask(encoder, destination, self.folder, self.frames, self._order(),
                                      options, frame_image, self._video_done)
        task.progressChanged.connect(self._video_progress)

        def detach_video():
            if not sip.isdeleted(task):
                task.callback = None
                task.cancel()

        self.destroyed.connect(detach_video)
        task.destroyed.connect(lambda: self._disconnect_video(detach_video) if not sip.isdeleted(self) else None)
        self.export.setText('Cancelar MP4')
        if not QgsApplication.taskManager().addTask(task):
            self._video_done(task, False)

    def _disconnect_video(self, detach):
        try:
            self.destroyed.disconnect(detach)
        except (RuntimeError, TypeError):
            pass

    def _video_progress(self, progress):
        self.export.setText(f'Cancelar MP4 · {progress:.0f} %')

    def _video_done(self, task, ok):
        self.video = None
        self.export.setText('Guardar MP4…')
        if ok:
            self.ai_status.setText(f'Vídeo guardado en {task.destination}')
        elif task.isCanceled():
            self.ai_status.setText('Exportación de MP4 cancelada.')
        else:
            self.ai_status.setText(task.error or 'No se pudo iniciar la exportación del MP4.')

    def _save_dss(self):
        from .satellite_dss_dialog import DssOptionsDialog
        from .satellite_dss_job import DssTask
        if self.dss is not None:
            self.dss.cancel()
            return
        try:
            dialog = DssOptionsDialog(self.folder, self.manifest, self.frames,
                                      self.start.value(), self.end.value(), self)
        except (ValueError, RuntimeError, OSError) as error:
            self.ai_status.setText(str(error))
            return
        if not dialog.exec_():
            return
        task = self.dss = DssTask(dialog.arguments, self._dss_done)
        task.progressChanged.connect(self._dss_progress)
        self.export_dss.setText('Cancelar DSS')
        self.ai_status.setText('Preparando la lluvia. El primer uso puede instalar el motor DSS aislado.')

        def detach():
            if not sip.isdeleted(task):
                task.callback = None
                task.cancel()

        self.destroyed.connect(detach)
        task.destroyed.connect(lambda: self._disconnect_video(detach) if not sip.isdeleted(self) else None)
        if not QgsApplication.taskManager().addTask(task):
            self._dss_done(task, False)

    def _dss_progress(self, progress):
        self.export_dss.setText(f'Cancelar DSS · {progress:.0f} %')

    def _dss_done(self, task, ok):
        self.dss = None
        self.export_dss.setText('Exportar HEC-DSS…')
        if ok:
            from .satellite_dss_dialog import show_result
            self.ai_status.setText('Precipitación HEC-DSS guardada en ' + str(task.result))
            show_result(self, task.result)
        elif task.isCanceled():
            self.ai_status.setText('Exportación a HEC-DSS cancelada.')
        else:
            self.ai_status.setText(task.error or 'No se pudo iniciar la exportación a HEC-DSS.')

    def _combine_radar(self):
        from .satellite_radar_fusion_dialog import FusionDialog, FusionTask
        if self.fusion_task is not None:
            self.fusion_task.cancel()
            return
        frames = self.frames[self.start.value()-1:self.end.value()]
        dialog = FusionDialog(frames, self)
        if not dialog.exec_():
            return
        task = self.fusion_task = FusionTask((self.folder, self.manifest, frames, dialog.options(),
                                             self.folder.parent), self._fusion_done)
        task.progressChanged.connect(self._fusion_progress)
        self.combine_radar.setText('Cancelar combinación')
        self.ai_status.setText('Buscando las tomas nativas de OPERA para el tramo AEMET…')

        def detach():
            if not sip.isdeleted(task):
                task.callback = None
                task.cancel()

        self.destroyed.connect(detach)
        task.destroyed.connect(lambda: self._disconnect_video(detach) if not sip.isdeleted(self) else None)
        if not QgsApplication.taskManager().addTask(task):
            self._fusion_done(task, False)

    def _fusion_progress(self, progress):
        self.combine_radar.setText(f'Cancelar combinación · {progress:.0f} %')

    def _fusion_done(self, task, ok):
        self.fusion_task = None
        self.combine_radar.setText('Combinar AEMET + OPERA…')
        if ok:
            self.ai_status.setText('Secuencia combinada guardada en ' + str(task.result.parent))
            SequenceDialog(task.result, self.parent()).show()
        elif task.isCanceled():
            self.ai_status.setText('Combinación cancelada.')
        else:
            self.ai_status.setText(task.error or 'No se pudo iniciar la combinación.')

    def closeEvent(self, event):
        self.timer.stop()
        if self.request is not None:
            self.request.cancel()
        if self.video is not None:
            self.video.callback = None
            self.video.cancel()
        if self.dss is not None:
            self.dss.callback = None
            self.dss.cancel()
        if self.fusion_task is not None:
            self.fusion_task.callback = None
            self.fusion_task.cancel()
        super().closeEvent(event)

    def _display(self, i):
        row = self.frames[i]
        image = QImage(str(self.folder / row['image'])) if row.get('image') else QImage()
        self.viewer.set_images(image if not image.isNull() else None, None, row['day'], '',
                               outline=self.outline)
        text = f'{i + 1}/{len(self.frames)} · {row["day"]}'
        if row['mean'] is not None:
            text += f' · Media {row["mean"]:.4g} {row["unit"]}'
        elif row['low'] is not None:
            high = row['high']
            text += f' · Media ≥ {row["low"]:.4g}' if high is None else f' · Media {row["low"]:.4g}–{high:.4g}'
            text += ' ' + row['unit']
        else:
            text += ' · Media sin datos'
        if row['coverage'] is not None:
            text += f' · Cobertura cuantificable {row["coverage"]:.1f} %'
        if self.timeline is not None:
            self.timeline.select_frame(i)
            text += ' · ' + self.timeline.frame_label(i)
        if row['error']:
            text += '\n' + row['error']
        self.detail.setText(text)
        self.plot.position = i
        self.plot.update()
        self._update_stage(i)
