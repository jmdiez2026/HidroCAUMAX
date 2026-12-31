"""Clickable UTC timeline for precipitation observations over a watershed."""
from bisect import bisect_left
from datetime import datetime, timezone

from qgis.PyQt.QtCore import QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QToolTip, QWidget

from .chart_export import ChartContextMenu
from .chart_workbook import Chart, Series

CADENCE_MINUTES = {
    'aemet_ppi': 10, 'aemet_rn1': 60, 'aemet_rnn': 360,
    'opera_rate': 15, 'opera_acrr': 15,
    'euradclim_1h': 60, 'euradclim_24h': 60,
    'radar_fusion_10m': 10, 'radar_fusion_15m': 15,
}
_COLORS = {'wet': '#1b68ad', 'dry': '#87afa0', 'unknown': '#d8dfe6'}


def radar_status(row, product):
    observed = row.get('radar')
    if isinstance(observed, dict) and observed.get('state') in _COLORS:
        return observed['state'], observed.get('observed_pct')
    if row.get('error'):
        return 'unknown', None
    # Older sequences retained the numeric means or the AEMET colour bounds.
    # They did not retain the extent of AEMET's quiet radar pixels.
    value = row.get('low') if product.startswith('aemet_') else row.get('mean')
    if value is not None and value > 0:
        return 'wet', row.get('coverage') if not product.startswith('aemet_') else None
    if not product.startswith('aemet_') and value == 0 and row.get('coverage') == 100:
        return 'dry', 100.
    return 'unknown', None


def radar_label(state, product):
    if state == 'unknown':
        return 'Sin datos concluyentes'
    if product == 'aemet_ppi':
        return 'Eco detectado' if state == 'wet' else 'Sin eco detectado'
    return 'Lluvia detectada' if state == 'wet' else 'Sin lluvia detectada'


class RadarTimeline(QWidget):
    selected = pyqtSignal(int)

    def __init__(self, frames, times, product, parent):
        super().__init__(parent)
        self.frames, self.times, self.product = frames, times, product
        self.states = [radar_status(row, product) for row in frames]
        self.half_step = CADENCE_MINUTES[product] * 30
        self.first, self.last = times[0] - self.half_step, times[-1] + self.half_step
        self.position = 0
        self.setMouseTracking(True)
        self.setMinimumHeight(72)
        self.setAccessibleName('Línea temporal del radar sobre la cuenca, en UTC')
        self.chart_menu = ChartContextMenu(self, 'Línea temporal del radar', dataset=self._export_dataset)

    def _export_dataset(self):
        labels = tuple(radar_label(state, self.product) for state in _COLORS)
        rows = [(row['day'], radar_label(observed, self.product), percent,
                 *(1 if observed == state else None for state in _COLORS))
                for row, (observed, percent) in zip(self.frames, self.states)]
        series = tuple(Series(label, 0, index, color[1:])
                       for index, (label, color) in enumerate(zip(labels, _COLORS.values()), 3))
        return ('Adquisición (UTC)', 'Estado', 'Cuenca interpretable (%)', *labels), rows, (
            Chart('Observaciones del radar', 'Adquisición (UTC)', 'Estado observado', series, kind='bar'),)

    def _band(self):
        return QRectF(8, 28, max(1, self.width() - 16), 19)

    def _x(self, stamp):
        band = self._band()
        return band.left() + band.width() * (stamp - self.first) / (self.last - self.first)

    def _time_at(self, x):
        band = self._band()
        return self.first + (self.last - self.first) * (x - band.left()) / band.width()

    def _frame_at(self, stamp):
        end = bisect_left(self.times, stamp)
        nearest = min(range(max(0, end - 1), min(len(self.times), end + 1)),
                      key=lambda i: abs(self.times[i] - stamp))
        return nearest if abs(self.times[nearest] - stamp) <= self.half_step else None

    def select_frame(self, index):
        self.position = index
        self.update()

    def frame_label(self, index):
        state, observed = self.states[index]
        text = radar_label(state, self.product)
        if observed is not None:
            percent = f'{observed:.1f}'.replace('.', ',')
            text += f' · Cuenca interpretable {percent} %'
        return text

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        font_height = self.fontMetrics().height()
        legend_x = 8
        for state in _COLORS:
            text = radar_label(state, self.product)
            painter.fillRect(QRectF(legend_x, (21 - 10) / 2, 10, 10), QColor(_COLORS[state]))
            painter.drawText(QRectF(legend_x + 14, 0, self.fontMetrics().horizontalAdvance(text), 21),
                             Qt.AlignVCenter | Qt.AlignLeft, text)
            legend_x += 24 + self.fontMetrics().horizontalAdvance(text)
        band = self._band()
        painter.fillRect(band, QColor(_COLORS['unknown']))
        for i, stamp in enumerate(self.times):
            left = max(stamp - self.half_step, (stamp + self.times[i - 1]) / 2) if i else self.first
            right = min(stamp + self.half_step, (stamp + self.times[i + 1]) / 2) if i + 1 < len(self.times) else self.last
            painter.fillRect(QRectF(self._x(left), band.top(), self._x(right) - self._x(left), band.height()),
                             QColor(_COLORS[self.states[i][0]]))
        marker = self._x(self.times[self.position])
        painter.fillRect(QRectF(marker - 2, band.top() - 3, 4, band.height() + 6), QColor('#ffffff'))
        painter.fillRect(QRectF(marker - 1, band.top() - 3, 2, band.height() + 6), QColor('#152b45'))
        label_width = self.fontMetrics().horizontalAdvance('00/00 00:00 UTC') + 8
        count = max(2, min(6, int(band.width() / label_width)))
        for i in range(count):
            fraction = i / (count - 1)
            stamp = self.first + fraction * (self.last - self.first)
            label = datetime.fromtimestamp(stamp, timezone.utc).strftime('%d/%m %H:%M')
            if i + 1 == count:
                label += ' UTC'
            width = self.fontMetrics().horizontalAdvance(label)
            x = max(band.left(), min(band.right() - width, self._x(stamp) - width / 2))
            painter.drawText(QRectF(x, band.bottom() + 4, width + 1, font_height), Qt.AlignLeft, label)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._band().contains(event.localPos()):
            index = self._frame_at(self._time_at(event.x()))
            if index is not None:
                self.selected.emit(index)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self._band().contains(event.localPos()):
            self.unsetCursor()
            QToolTip.hideText()
            return
        stamp = self._time_at(event.x())
        index = self._frame_at(stamp)
        if index is None:
            self.unsetCursor()
            date = datetime.fromtimestamp(stamp, timezone.utc).strftime('%d/%m/%Y %H:%M UTC')
            text = f'{date} · Sin observación en la secuencia'
        else:
            self.setCursor(Qt.PointingHandCursor)
            date = self.frames[index]['day'].replace('T', ' ').replace('Z', ' UTC')
            text = f'{date} · {self.frame_label(index)}'
        QToolTip.showText(event.globalPos(), text, self)
