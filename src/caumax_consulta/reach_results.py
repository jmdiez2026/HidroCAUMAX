"""Time-synchronised views of a solved, downstream 1D reach."""
import csv
from datetime import timedelta
import math
import os
from pathlib import Path
import tempfile

import numpy as np
from qgis.PyQt.QtCore import Qt, QPointF, QRectF, QTimer, QAbstractTableModel, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout,
    QLabel, QMessageBox, QProgressDialog, QPushButton, QSlider, QSpinBox, QStyle, QTableView, QTabWidget,
    QVBoxLayout, QWidget)

from .chart_export import ChartContextMenu
from .chart_workbook import Chart, Series

def _number(value, digits=2):
    return f'{value:.{digits}f}'.replace('.', ',')


def _regime(depth, froude):
    if depth <= 1.e-6:
        return 'Seco'
    if abs(froude - 1.) <= .05:
        return 'Próximo a crítico'
    return 'Subcrítico' if froude < 1. else 'Supercrítico'


def _ticks(low, high, count):
    step = (high - low) / max(1, count)
    base = 10. ** math.floor(math.log10(step))
    stride = next(v * base for v in (1, 2, 5, 10) if v * base >= step)
    digits = max(0, -math.floor(math.log10(stride)))
    return [(i * stride, _number(i * stride, digits))
            for i in range(math.ceil(low / stride), math.floor(high / stride) + 1)]


class _Profile(QWidget):
    """Keep both axes fixed during playback. Clip water to the surveyed terrain."""
    picked = pyqtSignal(int)

    def __init__(self, longitudinal):
        super().__init__()
        self.longitudinal = longitudinal
        self.setMinimumHeight(155)
        self.setMinimumWidth(390)
        self.graph = QRectF()
        if longitudinal:
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip('Pulse sobre el perfil para seleccionar una sección transversal.')
        title = 'Perfil longitudinal' if longitudinal else 'Sección transversal'
        self.chart_menu = ChartContextMenu(self, title, dataset=self._export_dataset,
                                           available=lambda: hasattr(self, 'x'))

    def _export_dataset(self):
        if not hasattr(self, 'x'):
            return None
        x_title = 'Distancia aguas abajo (m)' if self.longitudinal else 'Distancia transversal (m)'
        title = 'Perfil longitudinal' if self.longitudinal else f'Sección transversal ST{self.index}'
        headers = (x_title, 'Cota del lecho (m)', 'Cota de la lámina (m)')
        series = (Series('Lecho', 0, 1, '886238'), Series('Lámina', 0, 2, '006DAD'))
        return headers, list(zip(self.x, self.bed, self.water)), (Chart(title, x_title, 'Cota (m)', series),)

    def plot(self, x, bed, water, peak, index):
        self.x, self.bed, self.water = x, bed, water
        self.peak, self.index = peak, index
        self.update()

    def mousePressEvent(self, event):
        if self.longitudinal and event.button() == Qt.LeftButton and self.graph.contains(QPointF(event.pos())):
            fraction = (event.pos().x() - self.graph.left()) / self.graph.width()
            x = self.x[0] + fraction * (self.x[-1] - self.x[0])
            self.picked.emit(int(np.argmin(np.abs(self.x - x))))
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor('#ffffff'))
        if not hasattr(self, 'x'):
            return
        p.setRenderHint(QPainter.Antialiasing)
        ink, soil, water = QColor('#25455a'), QColor('#886238'), QColor('#006dad')
        title = ('Perfil longitudinal' if self.longitudinal else f'Sección transversal ST{self.index}')
        axis = 'Distancia aguas abajo (m)' if self.longitudinal else 'Distancia transversal (m)'
        fm = p.fontMetrics()
        line = fm.height()
        minimum = self.bed.min()
        span = max(.1, self.peak - minimum)
        low, high = minimum - .08 * span, self.peak + .1 * span
        left = fm.horizontalAdvance(_number(max(abs(low), abs(high)), 3)) + 22
        self.graph = rect = QRectF(left, 2*line, self.width()-left-44, self.height()-4*line-10)
        x0, x1 = self.x[0], self.x[-1]

        def sx(value):
            return rect.left() + rect.width() * (value-x0)/(x1-x0)

        def sy(value):
            return rect.bottom() - rect.height() * (value-low)/(high-low)

        p.setPen(ink)
        font = p.font()
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(8, 2, self.width()-16, line+4), Qt.AlignLeft | Qt.AlignVCenter,
                   title + '   ·   Cota (m)')
        font.setBold(False)
        p.setFont(font)
        p.drawText(QRectF(left, self.height()-line-3, rect.width(), line+2), Qt.AlignCenter, axis)
        grid = QPen(QColor('#dce6ec'), 1)
        for value, label in _ticks(low, high, int(rect.height()/(line+4))):
            y = sy(value)
            p.setPen(grid)
            p.drawLine(QPointF(left, y), QPointF(rect.right(), y))
            p.setPen(ink)
            p.drawText(QRectF(0, y-line/2, left-6, line), Qt.AlignRight | Qt.AlignVCenter, label)
        for value, label in _ticks(x0, x1, int(rect.width()/80)):
            x = sx(value)
            p.setPen(grid)
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            p.setPen(ink)
            p.drawText(QRectF(x-42, rect.bottom()+2, 84, line), Qt.AlignCenter, label)

        # A polygon for each wet segment avoids painting dry islands as submerged.
        terrain = QPainterPath(QPointF(left, sy(self.bed[0])))
        flood, surface = QPainterPath(), QPainterPath()
        for i in range(1, len(self.x)):
            xa, xb = sx(self.x[i-1]), sx(self.x[i])
            za, zb = sy(self.bed[i-1]), sy(self.bed[i])
            wa, wb = sy(self.water[i-1]), sy(self.water[i])
            terrain.lineTo(xb, zb)
            ha, hb = za-wa, zb-wb
            if max(ha, hb) <= 0:
                continue
            if min(ha, hb) < 0:
                f = ha / (ha-hb)
                cross, level = xa+f*(xb-xa), wa+f*(wb-wa)
                if ha < 0:
                    xa, za, wa = cross, level, level
                else:
                    xb, zb, wb = cross, level, level
            flood.moveTo(xa, za)
            flood.lineTo(xa, wa)
            flood.lineTo(xb, wb)
            flood.lineTo(xb, zb)
            flood.closeSubpath()
            surface.moveTo(xa, wa)
            surface.lineTo(xb, wb)
        fill = QPainterPath(terrain)
        fill.lineTo(rect.bottomRight())
        fill.lineTo(rect.bottomLeft())
        fill.closeSubpath()
        p.fillPath(fill, QColor('#e9decc'))
        p.fillPath(flood, QColor('#a6ddf7'))
        p.strokePath(terrain, QPen(soil, 2))
        p.strokePath(surface, QPen(water, 2.2))
        if self.longitudinal:
            x = sx(self.x[self.index])
            p.setPen(QPen(ink, 1.4, Qt.DashLine))
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            p.setPen(QPen(Qt.white, 1.5))
            p.setBrush(ink)
            p.drawEllipse(QPointF(x, sy(self.water[self.index])), 5, 5)


class _SectionModel(QAbstractTableModel):
    columns = ('Sección', 'Distancia (m)', 'Fondo (m)', 'Lámina (m)', 'Calado máx. (m)',
               'Q (m³/s)', 'Velocidad (m/s)', 'Froude', 'Régimen')

    def rowCount(self, parent=None):
        return len(self.parent().stations)

    def columnCount(self, parent=None):
        return len(self.columns)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.TextAlignmentRole:
            return Qt.AlignCenter
        if role == Qt.DisplayRole:
            view = self.parent()
            item = view.values(view.time.value(), index.row())[index.column()]
            return item if isinstance(item, str) else _number(item)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section]


class ReachResults(QDialog):
    def __init__(self, iface, stations, profiles, result, start, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.setWindowTitle('HidroCAUMAX · Régimen transitorio · Saint-Venant 1D')
        self.setModal(False)
        self.resize(1060, 760)
        self.iface = iface
        self.map_view = None
        self.stations = np.asarray(stations, dtype=float)
        self.profiles = [np.asarray(profile, dtype=float) for profile in profiles]
        self.bed = np.array([profile[:, 1].min() for profile in self.profiles])
        self.result, self.start = result, start
        self.peak = result['stage'].max(axis=0)
        layout = QVBoxLayout(self)
        actions = QHBoxLayout()
        self.play = QPushButton()
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._step)
        self.play.clicked.connect(self._toggle)
        self._stop()
        self.time = QSlider(Qt.Horizontal)
        self.time.setRange(0, len(result['times'])-1)
        self.time.setAccessibleName('Instante de la simulación')
        self.clock = QLabel()
        self.frame = QSpinBox()
        self.frame.setRange(0, self.time.maximum())
        self.frame.setSuffix(f' / {self.time.maximum()}')
        self.frame.setAccessibleName('Paso de cálculo')
        self.frame.setKeyboardTracking(False)
        self.frame.valueChanged.connect(self.time.setValue)
        self.time.valueChanged.connect(self.frame.setValue)
        self.station = QSpinBox()
        self.station.setPrefix('ST')
        self.station.setRange(0, len(stations)-1)
        self.station.setAccessibleName('Sección transversal')
        self.save = QPushButton('Exportar CSV')
        self.save.setIcon(self.style().standardIcon(QStyle.SP_DialogSaveButton))
        self.save.clicked.connect(self._save)
        actions.addWidget(self.play)
        actions.addWidget(self.time, 1)
        actions.addWidget(self.frame)
        actions.addWidget(self.clock)
        actions.addWidget(QLabel('Sección'))
        actions.addWidget(self.station)
        actions.addWidget(self.save)
        layout.addLayout(actions)
        from .reach_map import MAPS, NOTICE
        self.map_controls = QWidget()
        map_row = QHBoxLayout(self.map_controls)
        map_row.setContentsMargins(0, 0, 0, 0)
        self.animate = QPushButton('Animar en QGIS')
        self.animate.setCheckable(True)
        self.map_layer = QComboBox()
        self.map_layer.addItems(MAPS)
        self.map_note = QLabel(NOTICE)
        self.map_note.setWordWrap(True)
        map_row.addWidget(self.animate)
        map_row.addWidget(self.map_layer)
        map_row.addWidget(self.map_note, 1)
        layout.addWidget(self.map_controls)
        self.map_controls.hide()
        self.animate.toggled.connect(self._toggle_map)
        self.map_layer.currentIndexChanged.connect(self._map_visibility)
        self.readout = QLabel()
        self.readout.setStyleSheet('background:#e2f4ff; color:#103e5d; padding:6px; font-weight:bold;')
        self.readout.setWordWrap(True)
        layout.addWidget(self.readout)
        self.tabs = QTabWidget()
        plots = QWidget()
        plots_layout = QVBoxLayout(plots)
        plots_layout.setContentsMargins(2, 2, 2, 2)
        self.longitudinal, self.transverse = _Profile(True), _Profile(False)
        plots_layout.addWidget(self.longitudinal, 1)
        plots_layout.addWidget(self.transverse, 1)
        self.tabs.addTab(plots, 'Perfiles')
        self.table = QTableView()
        self.model = _SectionModel(self)
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.tabs.addTab(self.table, 'Resultados por sección')
        layout.addWidget(self.tabs, 1)
        footer = QHBoxLayout()
        balance = QLabel('Balance (m³)    ' + '   ·   '.join(
            name+' '+_number(result[key]) for name, key in (
                ('Entrada', 'volume_in'), ('Salida', 'volume_out'),
                ('Almacenamiento final', 'volume_stored'), ('Error', 'balance_error'))))
        balance.setWordWrap(True)
        footer.addWidget(balance, 1)
        warnings = result.get('warnings', [])
        if warnings:
            details = QPushButton(f'Avisos ({len(warnings)})')
            details.setIcon(self.style().standardIcon(QStyle.SP_MessageBoxWarning))
            details.clicked.connect(lambda: QMessageBox.warning(self, 'Avisos de la simulación', '\n\n'.join(warnings)))
            footer.addWidget(details)
        layout.addLayout(footer)
        self.time.valueChanged.connect(self._refresh)
        self.time.valueChanged.connect(self._map_step)
        self.station.valueChanged.connect(self._refresh)
        self.longitudinal.picked.connect(self.station.setValue)
        self.table.selectionModel().currentRowChanged.connect(
            lambda current, _: self.station.setValue(current.row()) if current.isValid() else None)
        self.finished.connect(self._stop)
        self.finished.connect(self._close_map)
        self._refresh()
        self.table.resizeColumnsToContents()

    def attach_map(self, dem_path, sections):
        """Delay building the interpolation grid until the user asks for GIS."""
        self._close_map()
        self._dem_path = dem_path
        self._sections = sections
        self.map_controls.show()

    def _toggle_map(self, checked):
        from .reach_map import ReachMap, NOTICE
        if not checked:
            self._close_map()
            return
        try:
            self.map_view = ReachMap(self._dem_path, self._sections, self.result, self.bed)
            view = self.map_view
            view.project.layersRemoved.connect(self._removed, Qt.QueuedConnection)
            i = self.time.value()
            view.update(i, self._instant(i))
            view.show(self.map_layer.currentIndex())
            self.map_note.setText(' '.join((NOTICE, *view.grid.warnings)))
            if self.iface is not None:
                self.iface.mapCanvas().refresh()
        except Exception as error:
            self._map_error(error)

    def _map_step(self, i):
        if self.map_view is not None:
            try:
                self.map_view.update(i, self._instant(i))
            except Exception as error:
                self._map_error(error)

    def _map_visibility(self, selected):
        if self.map_view is not None:
            self.map_view.show(selected)

    def _removed(self, ids):
        if self.map_view and any(key in ids for key in self.map_view.ids):
            self._map_error('Se retiró una capa de la animación.')

    def _map_error(self, error):
        self._stop()
        self._close_map()
        self.map_note.setText('Animación detenida. '+str(error))

    def _close_map(self):
        view, self.map_view = self.map_view, None
        if view is not None:
            view.project.layersRemoved.disconnect(self._removed)
            view.close()
        self.animate.setChecked(False)

    def values(self, i, j):
        stage, q, velocity, fr = (self.result[k][i, j] for k in ('stage', 'q', 'velocity', 'froude'))
        depth = max(0., stage-self.bed[j])
        return (f'ST{j}', self.stations[j], self.bed[j], stage, depth, q, velocity, fr, _regime(depth, fr))

    def _instant(self, i):
        return self.start + timedelta(seconds=float(self.result['times'][i]))

    def _refresh(self):
        i, j = self.time.value(), self.station.value()
        self.clock.setText(f'{self._instant(i):%d/%m/%Y %H:%M:%S}')
        _, station, _, stage, depth, q, velocity, fr, regime = self.values(i, j)
        self.readout.setText(f'ST{j} · {_number(station)} m    |    Q = {_number(q)} m³/s    ·    '
                             f'Cota = {_number(stage)} m    ·    Calado máx. = {_number(depth)} m    ·    '
                             f'V = {_number(velocity)} m/s    ·    Fr = {_number(fr)}    ·    {regime}')
        self.longitudinal.plot(self.stations, self.bed, self.result['stage'][i], self.peak.max(), j)
        x, z = self.profiles[j].T
        self.transverse.plot(x, z, np.full_like(z, stage), max(z.max(), self.peak[j]), j)
        self.model.dataChanged.emit(self.model.index(0, 0), self.model.index(len(self.stations)-1, len(self.model.columns)-1))
        if self.table.currentIndex().row() != j:
            self.table.selectRow(j)
        if i == self.time.maximum():
            self._stop()

    def _step(self):
        self.time.setValue(self.time.value()+1)

    def _toggle(self):
        if self.timer.isActive():
            self._stop()
        else:
            if self.time.value() == self.time.maximum():
                self.time.setValue(0)
            self.play.setIcon(self.style().standardIcon(QStyle.SP_MediaPause))
            self.play.setText('Pausar')
            self.timer.start()

    def _stop(self):
        self.timer.stop()
        self.play.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
        self.play.setText('Reproducir')

    def _save(self):
        self._stop()
        name, _ = QFileDialog.getSaveFileName(self, 'Exportar todos los instantes y secciones',
                                               'Hidraulica_transitoria.csv', 'CSV (*.csv)',
                                               options=QFileDialog.DontConfirmOverwrite)
        if not name:
            return
        path = Path(name if name.lower().endswith('.csv') else name+'.csv')
        if path.exists() and QMessageBox.question(self, 'Exportar CSV', f'¿Reemplazar «{path.name}»?',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        dialog = QProgressDialog('Exportando las secciones de cada instante…', 'Cancelar',
                                 0, len(self.result['times']), self)
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(350)
        dialog.setAutoReset(False)
        def cancelled(i):
            dialog.setValue(i)
            return dialog.wasCanceled()
        try:
            self.export_csv(path, cancelled)
        except OSError as error:
            QMessageBox.warning(self, 'Exportar CSV', str(error))
        finally:
            dialog.close()
            dialog.deleteLater()

    def export_csv(self, path, cancelled=lambda _:False):
        path = Path(path)
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            target = Path(temp)/'resultados.csv'
            with target.open('w', newline='', encoding='utf-8-sig') as file:
                writer = csv.writer(file, delimiter=';')
                writer.writerow(('Fecha y hora', 'Tiempo (s)', *self.model.columns))
                for i, t in enumerate(self.result['times']):
                    if i % 16 == 0 and cancelled(i):
                        return
                    instant = self._instant(i).isoformat(sep=' ')
                    for j in range(len(self.stations)):
                        row = [str(v).replace('.', ',') for v in (t, *self.values(i, j))]
                        writer.writerow([instant, *row])
            if not cancelled(len(self.result['times'])):
                os.replace(target, path)
