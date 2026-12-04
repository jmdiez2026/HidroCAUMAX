"""Hypsometric plots shared by the QGIS dialog and the PDF (Qt only)."""
import math
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import (QBuffer, QIODevice, QLocale, QPointF, QRectF,
                            QSignalBlocker, Qt, QTimer, pyqtSignal)
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel, QSizePolicy,
                               QSlider, QVBoxLayout, QWidget)

from .chart_export import ChartExport
from .chart_workbook import Chart, Series


def _hypsometry_group(root):
    from .delineation_cleanup import HYPSOMETRIC_GROUP_OWNER

    group = next((node for node in root.findGroups() if node.customProperty(HYPSOMETRIC_GROUP_OWNER)), None)
    if group is None:
        group = root.insertGroup(0, 'HidroCAUMAX · Hipsometría')
        group.setCustomProperty(HYPSOMETRIC_GROUP_OWNER, 'true')
    elif root.children()[0] is not group:
        # Keep a reference in the tree to every child layer during the move.
        first = group.clone()
        root.insertChildNode(0, first)
        group.parent().removeChildNode(group)
        group = first
    return group


def _remove_map_overlay(project, layer_id):
    from .delineation_cleanup import HYPSOMETRIC_GROUP_OWNER

    project.removeMapLayer(layer_id)
    for group in project.layerTreeRoot().findGroups():
        if not sip.isdeleted(group) and group.customProperty(HYPSOMETRIC_GROUP_OWNER) and not group.children():
            group.parent().removeChildNode(group)


def _finite(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _area_axis(area_km2):
    """Readable integer ticks without rounding or replacing the curve samples."""
    scale, unit = (1e6, 'm²') if area_km2 < 1 else (1.0, 'km²')
    extent = area_km2 * scale
    target = max(1.0, extent / 10)
    magnitude = 10 ** math.floor(math.log10(target))
    step = min((int(factor * magnitude) for factor in (1, 2, 5, 10)),
               key=lambda candidate: abs(math.log(candidate / target)))
    maximum = max(step, math.ceil(extent / step) * step)
    return scale, maximum, tuple(range(0, maximum + 1, step)), unit


def _altitude_axis(minimum, maximum):
    """Keep the real extrema at the ends, with regular metre marks in between."""
    if minimum == maximum:
        padding = max(1.0, abs(minimum) * .005)
        return (minimum - padding, maximum + padding), (minimum,)
    target = max(1.0, (maximum - minimum) / 8)
    magnitude = 10 ** math.floor(math.log10(target))
    step = min((int(factor * magnitude) for factor in (1, 2, 5, 10)),
               key=lambda candidate: abs(math.log(candidate / target)))
    first = (math.floor(minimum / step) + 1) * step
    last = math.ceil(maximum / step) * step
    return (minimum, maximum), (minimum, *range(first, last, step), maximum)


def curve_plot_data(analysis, dimensionless=False):
    """Map the saved quantiles to axes; HI always comes from the full analysis."""
    values = getattr(analysis, 'values', {}) or {}
    hi = _finite(values.get('hypsometric'))
    result = {
        'available': False, 'hi': hi, 'x': [], 'y': [],
        'dimensionless': bool(dimensionless),
        'x_label': 'Área relativa (a/A)' if dimensionless else 'Área acumulada por encima de la cota (km²)',
        'y_label': 'Altitud relativa (h−Hmín)/ΔH' if dimensionless else 'Altitud (m)',
        'reason': 'Curva no disponible: esta consulta no contiene la distribución de cotas. Recalcula la cuenca para obtenerla.',
    }
    curve = (getattr(analysis, 'diagnostics', {}) or {}).get('hypsometric_curve') or {}
    try:
        fraction = [_finite(v) for v in curve['fraction']]
        heights = [_finite(v) for v in curve['elevation_m']]
        area = _finite(curve['area_km2'])
        valid_count = int(curve['valid_count'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return result
    if (len(fraction) < 2 or len(heights) != len(fraction) or valid_count < 1
            or area is None or area <= 0
            or any(v is None for v in fraction + heights)):
        return result
    if (not math.isclose(fraction[0], 0, abs_tol=1e-9)
            or not math.isclose(fraction[-1], 1, abs_tol=1e-9)
            or any(a > b for a, b in zip(fraction, fraction[1:]))
            or any(a < b for a, b in zip(heights, heights[1:]))):
        result['reason'] = 'Curva no disponible: la distribución de cotas guardada no es válida.'
        return result
    minimum, maximum = heights[-1], heights[0]
    relief = maximum - minimum
    result.update(valid_count=valid_count, sample_count=len(fraction), area_km2=area,
                  zmin_m=minimum, zmax_m=maximum)
    if dimensionless and relief == 0:
        result.update(hi=None, reason='Curva adimensional no definida: la cuenca no tiene desnivel (Hmáx = Hmín).')
        return result
    if dimensionless:
        scale, axis_maximum, ticks = 1.0, 1.0, tuple(i / 10 for i in range(11))
        y_display_limits, y_ticks = (0.0, 1.0), ticks
    else:
        scale, axis_maximum, ticks, unit = _area_axis(area)
        result['x_label'] = f'Área acumulada por encima de la cota ({unit})'
        y_display_limits, y_ticks = _altitude_axis(minimum, maximum)
    result.update(
        available=True, reason='',
        x=fraction if dimensionless else [f * area for f in fraction],
        y=[(h - minimum) / relief for h in heights] if dimensionless else heights,
        x_limits=(0.0, 1.0 if dimensionless else area),
        x_display_limits=(0.0, axis_maximum), x_scale=scale, x_ticks=ticks,
        y_limits=(0.0, 1.0) if dimensionless else (minimum, maximum),
        y_display_limits=y_display_limits, y_ticks=y_ticks,
    )
    return result


def _tick(value):
    number = _finite(value)
    if number is None:
        return 'No disponible'
    # Display rounding only: the full-precision data and exact HI are retained.
    text = f'{number:.2f}'.rstrip('0').rstrip('.')
    return ('0' if text == '-0' else text).replace('.', ',')


def _title(hi):
    value = 'No disponible' if hi is None else f'{hi:.2f}'.replace('.', ',')
    return 'Índice hipsométrico (HI) = ' + value



def _curve_pixels(width, compact=False):
    return max(9 if compact else 11, min(18, round(width / 70)))


def _ordinate_labels(data):
    if data['dimensionless']:
        return tuple(f'{value:.2f}'.replace('.', ',') for value in data['y_ticks'])
    relief = data['zmax_m'] - data['zmin_m']
    decimals = max(2, min(8, math.ceil(-math.log10(relief)) + 1)) if relief > 0 else 2
    labels = (f'{value:.{decimals}f}'.rstrip('0').rstrip('.') for value in data['y_ticks'])
    return tuple('0' if label == '-0' else label.replace('.', ',') for label in labels)


def curve_chart_rect(bounds, *, compact=False, data=None, font_family=None):
    """Use exactly the same geometry for rendering and mouse hit testing."""
    bounds = QRectF(bounds)
    pixels = _curve_pixels(bounds.width(), compact)
    font = QFont(font_family) if font_family else QFont()
    font.setPixelSize(pixels)
    metrics = QFontMetrics(font)
    label_width = max(map(metrics.horizontalAdvance, _ordinate_labels(data)), default=0) if (
        data and data['available']) else pixels * 4
    return bounds.adjusted(label_width + pixels * 2 + 5, pixels * 3,
                           -pixels * 2, -pixels * 4)


def curve_plot_point(data, bounds, index, *, compact=False, font_family=None):
    """Screen coordinate of one saved quantile in either curve mode."""
    chart = curve_chart_rect(bounds, compact=compact, data=data, font_family=font_family)
    return _curve_position(data, chart, index)


def _curve_position(data, chart, index):
    xmin, xmax = data['x_display_limits']
    ymin, ymax = data['y_display_limits']
    return QPointF(chart.left() +
                   (data['x'][index] * data['x_scale'] - xmin) / (xmax - xmin) * chart.width(),
                   chart.bottom() -
                   (data['y'][index] - ymin) / (ymax - ymin) * chart.height())


def paint_hypsometric_curve(painter, bounds, data, font_family=None, *, compact=False, index_rect=None):
    """Paint the same scientific axes for the on-screen widget and PNG export."""
    bounds = QRectF(bounds)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)
    painter.fillRect(bounds, QColor('white'))
    pixels = _curve_pixels(bounds.width(), compact)
    font = QFont(font_family or painter.font().family())
    font.setPixelSize(pixels)
    painter.setFont(font)
    painter.setPen(QColor('#203449'))
    index_label = _title(data['hi'])
    if index_rect is None:
        index_rect = QRectF(bounds.left() + 12, bounds.top() + 8,
                            bounds.width() - 24, pixels * 2)
    elif painter.fontMetrics().horizontalAdvance(index_label) > index_rect.width():
        value = _tick(data['hi'])
        index_label = f'HI = {value}' if data['hi'] is not None else 'HI s/d'
    painter.drawText(index_rect, Qt.AlignCenter, index_label)
    if not data['available']:
        painter.drawText(bounds.adjusted(30, pixels * 3, -30, -20),
                         Qt.AlignCenter | Qt.TextWordWrap, data['reason'])
        painter.restore()
        return
    chart = curve_chart_rect(bounds, compact=compact, data=data, font_family=font.family())
    if chart.width() <= 0 or chart.height() <= 0:
        painter.restore()
        return
    xmin, xmax = data['x_display_limits']
    ymin, ymax = data['y_display_limits']

    def point(x, y):
        return QPointF(chart.left() + (x - xmin) / (xmax - xmin) * chart.width(),
                       chart.bottom() - (y - ymin) / (ymax - ymin) * chart.height())

    ticks = data['x_ticks']
    tick_label = (lambda value: f'{value:.2f}'.replace('.', ',')) if data['dimensionless'] else _tick
    labels = [tick_label(value) for value in ticks]
    spacing = chart.width() / max(1, len(ticks)-1)
    text_width = max(painter.fontMetrics().horizontalAdvance(text) for text in labels)
    label_stride = max(1, math.ceil((text_width + 8) / spacing))
    for index, value in enumerate(ticks):
        position = point(value, ymin).x()
        painter.setPen(QPen(QColor('#dce4ec'), 1, Qt.DashLine))
        painter.drawLine(QPointF(position, chart.top()), QPointF(position, chart.bottom()))
        painter.setPen(QColor('#203449'))
        if index % label_stride == 0 or index == len(ticks)-1:
            # Keep the last label clear of a preceding one on narrow canvases.
            if (index != len(ticks)-1 and index > 0
                    and len(ticks)-1-index < label_stride):
                continue
            label_width = max(pixels * 3, text_width + 4)
            painter.drawText(QRectF(position-label_width/2, chart.bottom()+4,
                                   label_width, pixels*1.5),
                             Qt.AlignHCenter | Qt.AlignTop, labels[index])
    y_labels = _ordinate_labels(data)
    metrics = painter.fontMetrics()
    y_label_width = max(map(metrics.horizontalAdvance, y_labels))
    minimum_separation = metrics.height() + 2
    last_label = chart.bottom() + minimum_separation
    for index, (value, label) in enumerate(zip(data['y_ticks'], y_labels)):
        position = point(xmin, value).y()
        painter.setPen(QPen(QColor('#dce4ec'), 1, Qt.DashLine))
        painter.drawLine(QPointF(chart.left(), position), QPointF(chart.right(), position))
        if (0 < index < len(y_labels) - 1
                and (last_label - position < minimum_separation or position - chart.top() < minimum_separation)):
            continue
        painter.setPen(QColor('#203449'))
        painter.drawText(QRectF(chart.left() - y_label_width - 6, position - pixels,
                               y_label_width + 1, pixels * 2), Qt.AlignRight | Qt.AlignVCenter, label)
        last_label = position
    painter.setPen(QPen(QColor('#334155'), 1.2))
    painter.drawRect(chart)
    painter.save()
    painter.setClipRect(chart.adjusted(-1, -1, 1, 1))
    path = QPainterPath(point(data['x'][0]*data['x_scale'], data['y'][0]))
    for x, y in zip(data['x'][1:], data['y'][1:]):
        path.lineTo(point(x*data['x_scale'], y))
    painter.setPen(QPen(QColor('#1383b5'), max(2.0, pixels / 6)))
    painter.drawPath(path)
    painter.restore()
    painter.setPen(QColor('#203449'))
    painter.drawText(QRectF(chart.left(), chart.bottom() + pixels * 1.9,
                           chart.width(), pixels * 1.6), Qt.AlignCenter, data['x_label'])
    painter.save()
    painter.translate(chart.left() - y_label_width - pixels - 7, chart.center().y())
    painter.rotate(-90)
    painter.drawText(QRectF(-chart.height() / 2, -pixels, chart.height(), pixels * 2),
                     Qt.AlignCenter, data['y_label'])
    painter.restore()
    painter.restore()


def render_hypsometric_png(analysis, dimensionless=False, width=1280, height=600, font_family=None):
    """Render a self-contained PNG without an interactive widget or new library."""
    image = QImage(int(width), int(height), QImage.Format_RGB32)
    image.fill(QColor('white'))
    painter = QPainter(image)
    try:
        paint_hypsometric_curve(painter, QRectF(0, 0, width, height),
                                curve_plot_data(analysis, dimensionless), font_family)
    finally:
        painter.end()
    stream = QBuffer()
    stream.open(QIODevice.WriteOnly)
    if not image.save(stream, 'PNG'):
        raise OSError('No se ha podido dibujar la curva hipsométrica.')
    return bytes(stream.data())


class _CurveCanvas(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setMinimumSize(320, 260)
        self.compact = False

    def plot_bounds(self):
        extra_height = 0
        if self.owner.controls_wrapped:
            chart_margin = 3 * _curve_pixels(self.width(), self.compact)
            extra_height = max(0, self.owner.controls.geometry().bottom() + 10 - chart_margin)
        return QRectF(self.rect()).adjusted(0, extra_height, 0, 0)

    def paintEvent(self, event):
        painter = QPainter(self)
        data = self.owner.plot_data()
        bounds = self.plot_bounds()
        first_control = (self.owner.opacity_slider if self.owner.controls_wrapped
                         else self.owner.contours_check)
        position = first_control.mapTo(self, first_control.rect().topLeft())
        index_rect = QRectF(5, position.y(), max(0, position.x() - 10), first_control.height())
        painter.fillRect(self.rect(), QColor('white'))
        paint_hypsometric_curve(painter, bounds, data, compact=self.compact, index_rect=index_rect)
        i = self.owner._selected_index
        if data['available'] and i is not None and 0 <= i < len(data['x']):
            family = painter.font().family()
            chart = curve_chart_rect(bounds, compact=self.compact, data=data, font_family=family)
            point = _curve_position(data, chart, i)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(QPen(QColor('#DC6F13'), 1.5, Qt.DashLine))
            painter.drawLine(QPointF(point.x(), chart.top()),
                             QPointF(point.x(), chart.bottom()))
            painter.setPen(QPen(QColor('#C15E12'), 2))
            painter.setBrush(QColor('#FDA23A'))
            painter.drawEllipse(point, 5, 5)
            z = self.owner.analysis.diagnostics['hypsometric_curve']['elevation_m'][i]
            area = data['x'][i]
            label = (f'Altitud: {z:.2f} m · Área: {area:.3f}'.replace('.', ',')
                     + (' (a/A)' if data['dimensionless'] else ' km²'))
            metrics = painter.fontMetrics()
            width = min(chart.width() - 8, metrics.horizontalAdvance(label) + 18)
            height = metrics.lineSpacing() + 10
            px = min(chart.right() - width - 3, max(chart.left() + 3, point.x() + 10))
            py = max(chart.top() + 3, min(chart.bottom() - height - 3,
                                          point.y() - height - 10))
            painter.setPen(QPen(QColor('#C15E12'), 1))
            painter.setBrush(QColor('white'))
            painter.drawRoundedRect(QRectF(px, py, width, height), 4, 4)
            painter.setPen(QColor('#203449'))
            painter.drawText(QRectF(px + 7, py + 4, width - 14, height - 8),
                             Qt.AlignLeft | Qt.AlignVCenter, label)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        data = self.owner.plot_data()
        if not data['available']:
            return super().mousePressEvent(event)
        bounds = self.plot_bounds()
        family = self.font().family()
        chart = curve_chart_rect(bounds, compact=self.compact, data=data, font_family=family)
        if not chart.adjusted(-8, -8, 8, 8).contains(event.pos()):
            return super().mousePressEvent(event)
        points = [_curve_position(data, chart, index) for index in range(len(data['x']))]
        i = min(range(len(points)), key=lambda index:
                (points[index].x() - event.x())**2 + (points[index].y() - event.y())**2)
        point = points[i]
        if (point.x() - event.x())**2 + (point.y() - event.y())**2 <= 23**2:
            self.owner.select_quantile(i)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        chart = curve_chart_rect(self.plot_bounds(), compact=self.compact, data=self.owner.plot_data(),
                                 font_family=self.font().family())
        if event.button() == Qt.LeftButton and chart.contains(event.pos()):
            self.owner.clear_selection()
            self.owner.selection_reset_requested.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_controls()

    def fit_controls(self):
        if not hasattr(self.owner, 'export'):
            return
        check = self.owner.dimensionless_check
        button = self.owner.export.button
        pixels = _curve_pixels(self.width(), self.compact)
        font = QFont(self.font())
        font.setPixelSize(pixels)
        owner = self.owner
        for control in (check, button, owner.contours_check, owner.interval_label, owner.contour_interval):
            control.setFont(font)
        slider = self.owner.opacity_slider
        compact_slider = min(94, max(36, self.width() // 6))
        slider.setFixedWidth(compact_slider if self.compact else 94)
        slider.setFixedHeight(max(16, min(22, check.sizeHint().height())))
        required_width = (sum(widget.sizeHint().width() for widget in (
            owner.contours_check, owner.interval_group, slider, check, button)) + 100)
        owner.wrap_controls(self.width() < required_width)


class HypsometricWidget(QWidget):
    """Clickable hypsometric curve with native elevation-cell overlay in QGIS."""

    elevation_selection_changed = pyqtSignal()
    selection_reset_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.analysis = None
        self._selected_index = None
        self._iface = None
        self._dem_path = ''
        self._selection_generation = 0
        self._selection_task = None
        self._selection_layer = None
        self._selection_path = None
        self._contour_task = None
        self._contour_layer_id = None
        self._contour_timer = QTimer(self)
        self._contour_timer.setSingleShot(True)
        self._contour_timer.setInterval(240)
        self._contour_timer.timeout.connect(self._start_contours)
        self.canvas = _CurveCanvas(self)
        self.contours_check = QCheckBox('Curvas de Nivel', self.canvas)
        self.contours_check.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.contours_check.setToolTip('Dibujar las curvas del MDT dentro de la divisoria activa.')
        self.contours_check.setEnabled(False)
        self.contours_check.toggled.connect(self._schedule_contours)
        self.interval_group = QWidget(self.canvas)
        self.interval_group.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        interval_layout = QHBoxLayout(self.interval_group)
        interval_layout.setContentsMargins(0, 0, 0, 0)
        interval_layout.setSpacing(3)
        self.interval_label = QLabel('Intervalo', self.interval_group)
        self.contour_interval = QDoubleSpinBox(self.interval_group)
        self.contour_interval.setAccessibleName('Intervalo de curvas de nivel')
        self.contour_interval.setToolTip('Equidistancia vertical entre las curvas, en metros.')
        self.contour_interval.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        self.contour_interval.setDecimals(1)
        self.contour_interval.setRange(.1, 2000)
        self.contour_interval.setValue(10)
        self.contour_interval.setSuffix(' m')
        self.contour_interval.setKeyboardTracking(False)
        self.contour_interval.setMinimumWidth(60)
        self.contour_interval.valueChanged.connect(self._change_contour_interval)
        self.interval_label.setBuddy(self.contour_interval)
        self.interval_group.setEnabled(False)
        interval_layout.addWidget(self.interval_label)
        interval_layout.addWidget(self.contour_interval)
        self.dimensionless_check = QCheckBox('Adimensional', self.canvas)
        self.dimensionless_check.setChecked(False)
        self.dimensionless_check.setStyleSheet('QCheckBox { background-color: white; }')
        self.opacity_slider = QSlider(Qt.Horizontal, self.canvas)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(30)
        self.opacity_slider.setFixedWidth(94)
        self.opacity_slider.setToolTip('Transparencia de las celdas: 30 % · a la derecha, 100 % transparente')
        self.opacity_slider.setObjectName('HidroCAUMAXTransparenciaHipsometrica')
        self.opacity_slider.setAccessibleName('Transparencia de celdas hipsométricas')
        self.opacity_slider.valueChanged.connect(self._set_selection_opacity)
        canvas_layout = QVBoxLayout(self.canvas)
        canvas_layout.setContentsMargins(5, 3, 5, 0)
        canvas_layout.setSpacing(2)
        self.controls_wrapped = False
        self.upper_controls = QHBoxLayout()
        self.upper_controls.setSpacing(5)
        self.upper_controls.addStretch()
        canvas_layout.addLayout(self.upper_controls)
        self.controls = controls = QHBoxLayout()
        controls.setSpacing(5)
        controls.addStretch()
        controls.addWidget(self.contours_check)
        controls.addWidget(self.interval_group)
        controls.addWidget(self.opacity_slider)
        controls.addWidget(self.dimensionless_check)
        canvas_layout.addLayout(controls)
        canvas_layout.addStretch()
        self.hi_label = QLabel(self)
        self.status_label = QLabel(self)
        self.hi_label.hide()
        self.status_label.hide()
        self.selection_label = QLabel('', self)
        self.selection_label.setWordWrap(True)
        self.selection_label.hide()
        self.contour_status = QLabel('', self)
        self.contour_status.setWordWrap(True)
        self.contour_status.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.curve_title = QLabel('Curva Hipsométrica', self)
        title_font = QFont(self.curve_title.font())
        title_font.setBold(True)
        self.curve_title.setFont(title_font)
        self.curve_title.setAlignment(Qt.AlignCenter)
        self.curve_title.setWordWrap(True)
        self.curve_title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(self.curve_title)
        self.export = ChartExport(self.canvas, self._export_dataset, 'Curva hipsométrica', controls)
        layout.addWidget(self.export)
        layout.addWidget(self.selection_label)
        layout.addWidget(self.contour_status)
        self.dimensionless_check.toggled.connect(self._refresh)
        self._refresh()

    def wrap_controls(self, wrapped):
        if wrapped == self.controls_wrapped:
            return
        self.controls_wrapped = wrapped
        target = self.upper_controls if wrapped else self.controls
        first_index = 0 if wrapped else 1
        for index, control in enumerate((self.contours_check, self.interval_group), first_index):
            target.insertWidget(index, control)

    def fit_width(self, width):
        self.canvas.compact = width < 500
        self.setSizePolicy(QSizePolicy.Preferred,
                           QSizePolicy.Maximum if self.canvas.compact else QSizePolicy.Preferred)
        height = max(190, min(260, round(width * .62)))
        self.canvas.setMinimumSize(260, height)
        self.canvas.setMaximumHeight(height if self.canvas.compact else 16777215)
        self.canvas.fit_controls()
        self.canvas.update()

    def set_analysis(self, analysis):
        if analysis is not self.analysis:
            self._cancel_selection()
            self.analysis = analysis
            self._update_contour_context()
            self._set_elevation_selection(None)
            self.selection_label.clear()
            self.selection_label.hide()
        self._refresh()

    def bind_qgis_map(self, iface, dem_path):
        new_path = str(dem_path or '')
        if self._iface is not iface or self._dem_path != new_path:
            self._cancel_selection()
            self._set_elevation_selection(None)
            self._iface, self._dem_path = iface, new_path
            self._update_contour_context()
            self.canvas.update()

    def _contour_range(self):
        values = getattr(self.analysis, 'values', {}) or {}
        minimum, maximum = _finite(values.get('zmin_m')), _finite(values.get('zmax_m'))
        if minimum is None or maximum is None:
            data = curve_plot_data(self.analysis)
            minimum, maximum = data.get('zmin_m'), data.get('zmax_m')
        return minimum, maximum

    def _update_contour_context(self):
        available = bool(self._iface is not None and self._dem_path
                         and Path(self._dem_path).is_file()
                         and getattr(self.analysis, 'geometry_wkb', None))
        self.contours_check.setEnabled(available)
        self.interval_group.setEnabled(available)
        self._schedule_contours()

    def _change_contour_interval(self, value):
        self.contour_interval.setSingleStep(.1 if value < 1 else 1.)
        self._schedule_contours()

    def _schedule_contours(self):
        self.cancel_contours()
        if self.contours_check.isChecked() and self.contours_check.isEnabled():
            self._contour_timer.start()

    def _start_contours(self):
        if not self.contours_check.isEnabled() or not self.contours_check.isChecked():
            return
        from qgis.core import QgsApplication
        from .contour_levels import ContourTask

        minimum, maximum = self._contour_range()
        task = ContourTask(self._dem_path, self.analysis.geometry_wkb, self.analysis.crs_wkt,
                           self.contour_interval.value(), self._contours_finished,
                           min_elevation_m=minimum, max_elevation_m=maximum)
        self._contour_task = task
        self._contour_notice('Calculando curvas de nivel…')
        QgsApplication.taskManager().addTask(task)

    def _add_map_overlay(self, layer, *, below_layer_id=None):
        from qgis.core import QgsProject
        from .delineation_cleanup import HYPSOMETRIC_CONTOURS_OWNER, HYPSOMETRIC_SELECTION_OWNER

        project = QgsProject.instance()
        root = project.layerTreeRoot()
        layer_id = layer.id()
        if project.addMapLayer(layer, False) is None:
            return False
        try:
            group = _hypsometry_group(root)
            index = next((i + 1 for i, child in enumerate(group.children())
                          if hasattr(child, 'layerId') and child.layerId() == below_layer_id), 0)
            node = group.insertLayer(index, layer)
            if node is None:
                _remove_map_overlay(project, layer_id)
                return False
            node.setExpanded(False)
            node.setItemVisibilityChecked(True)
            group.setItemVisibilityChecked(True)
            group.setExpanded(True)
            if root.hasCustomLayerOrder():
                children = (child.layer() for child in group.findLayers())
                overlays = [item for item in children if item is not None
                            and (item.customProperty(HYPSOMETRIC_CONTOURS_OWNER)
                                 or item.customProperty(HYPSOMETRIC_SELECTION_OWNER))]
                ids = {item.id() for item in overlays}
                other = [item for item in root.customLayerOrder() if item.id() not in ids]
                root.setCustomLayerOrder(overlays + other)
        except RuntimeError:
            _remove_map_overlay(project, layer_id)
            return False
        return True

    def _contours_finished(self, task, success):
        if task is not self._contour_task:
            return
        self._contour_task = None
        if not success:
            self._contour_notice(task.error or 'Cálculo de curvas de nivel cancelado.')
            return
        result = task.result
        if not result.features:
            self._contour_notice('El intervalo elegido no cruza ninguna cota dentro de la cuenca.')
            return
        from qgis.PyQt.QtCore import QVariant
        from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsGeometry,
                               QgsLineSymbol, QgsVectorLayer)
        from .delineation_cleanup import HYPSOMETRIC_CONTOURS_OWNER

        interval = f'{result.interval_m:g}'.replace('.', ',')
        layer = QgsVectorLayer('MultiLineString', f'HidroCAUMAX · Curvas de nivel · {interval} m', 'memory')
        crs = QgsCoordinateReferenceSystem.fromWkt(result.crs_wkt)
        if not layer.isValid() or not crs.isValid():
            self._contour_notice('QGIS no puede mostrar las curvas con el CRS del MDT activo.')
            return
        layer.setCrs(crs)
        provider = layer.dataProvider()
        provider.addAttributes([QgsField('cota_m', QVariant.Double)])
        layer.updateFields()
        features = []
        for elevation, wkb in result.features:
            geometry = QgsGeometry()
            geometry.fromWkb(wkb)
            if geometry.isEmpty() or not geometry.convertToMultiType():
                continue
            feature = QgsFeature(layer.fields())
            feature.setGeometry(geometry)
            feature.setAttributes([elevation])
            features.append(feature)
        added, _ = provider.addFeatures(features)
        if not added or not features:
            self._contour_notice('QGIS no ha podido cargar las curvas de nivel.')
            return
        layer.updateExtents()
        layer.renderer().setSymbol(QgsLineSymbol.createSimple({'line_color': '#825A3C', 'line_width': '0.22'}))
        layer.setCustomProperty(HYPSOMETRIC_CONTOURS_OWNER, 'true')
        if not self._add_map_overlay(layer):
            self._contour_notice('QGIS no ha podido mostrar las curvas de nivel en el mapa.')
            return
        self._contour_layer_id = layer.id()
        self._contour_notice('')

    def _contour_notice(self, message):
        self.contour_status.setText(message)
        self.contour_status.setVisible(bool(message))

    def cancel_contours(self):
        self._contour_timer.stop()
        task, self._contour_task = self._contour_task, None
        if task is not None:
            task.cancel()
        layer_id, self._contour_layer_id = self._contour_layer_id, None
        if layer_id is not None:
            from qgis.core import QgsProject
            _remove_map_overlay(QgsProject.instance(), layer_id)
        self._contour_notice('')

    def clear_contours(self):
        with QSignalBlocker(self.contours_check):
            self.contours_check.setChecked(False)
        self.cancel_contours()

    def set_dimensionless(self, value):
        self.dimensionless_check.setChecked(bool(value))

    def is_dimensionless(self):
        return self.dimensionless_check.isChecked()

    def plot_data(self):
        return curve_plot_data(self.analysis, self.is_dimensionless())

    def _export_dataset(self):
        data = self.plot_data()
        if not data['available']:
            return None
        headers = data['x_label'], data['y_label']
        rows = list(zip((value * data['x_scale'] for value in data['x']), data['y']))
        return headers, rows, (Chart('Curva Hipsométrica', *headers, (Series('Curva', 0, 1),),
                                    x_range=data['x_display_limits'], y_range=data['y_display_limits']),)

    def selection_state(self):
        """Portable display state; the DEM selection raster is regenerated on restore."""
        return {
            'selected_index': self._selected_index,
            'opacity': int(100 - self.opacity_slider.value()),
        }

    def selected_elevation_m(self):
        if self.analysis is None or self._selected_index is None:
            return None
        curve = self.analysis.diagnostics.get('hypsometric_curve') or {}
        elevations = curve.get('elevation_m', ())
        if 0 <= self._selected_index < len(elevations):
            return _finite(elevations[self._selected_index])
        return None

    def _set_elevation_selection(self, index):
        if index != self._selected_index:
            self._selected_index = index
            self.elevation_selection_changed.emit()

    def restore_selection_state(self, selected_index=None, opacity=70):
        """Restore the physical selection and its legacy stored opacity, not slider percent."""
        if type(opacity) is not int or not 0 <= opacity <= 100:
            raise ValueError('La opacidad hipsométrica debe estar entre 0 y 100 %.')
        self.opacity_slider.setValue(100 - opacity)
        if selected_index is None:
            self.clear_selection()
            return
        data = self.plot_data()
        if (type(selected_index) is not int or not data['available']
                or not 0 <= selected_index < len(data['x'])):
            raise ValueError('La cota hipsométrica guardada no existe en la curva activa.')
        self.select_quantile(selected_index)

    def clear_selection(self):
        self._cancel_selection()
        self._set_elevation_selection(None)
        self.selection_label.clear()
        self.selection_label.hide()
        self.canvas.update()

    def _selection_summary(self):
        i = self._selected_index
        data = self.plot_data()
        if (self.analysis is None or i is None or not data['available']
                or not 0 <= i < len(data['x'])):
            return ''
        elevation = float(self.analysis.diagnostics['hypsometric_curve']['elevation_m'][i])
        area = (f'{data["x"][i]:.3f} (a/A)' if data['dimensionless']
                else f'{data["x"][i]:.3f} km²')
        return (f'Altitud: {elevation:.2f} m · Área acumulada: {area}'.replace('.', ',') + '.')

    def select_quantile(self, index):
        data = self.plot_data()
        if not data['available'] or not 0 <= index < len(data['x']):
            return
        self._cancel_selection()
        self._set_elevation_selection(int(index))
        summary = self._selection_summary()
        self.canvas.update()
        self.selection_label.show()
        if self._iface is None or not self._dem_path or not Path(self._dem_path).is_file():
            self.selection_label.setText(summary + ' MDT no disponible para señalar celdas.')
            return
        from .hypsometric_selection import AltitudeSelectionTask
        upper = self.selected_elevation_m()
        lower = -math.inf
        task = AltitudeSelectionTask(
            self._selection_generation, self._dem_path,
            self.analysis.geometry_wkb, self.analysis.crs_wkt,
            lower, upper, self._selection_finished)
        self._selection_task = task
        self.selection_label.setText(summary + ' Localizando todas las celdas bajo esta cota…')
        from qgis.core import QgsApplication
        QgsApplication.taskManager().addTask(task)

    def _selection_finished(self, task, success):
        path = (task.result or {}).get('path')
        if task is not self._selection_task or task.generation != self._selection_generation:
            if path:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass
            return
        self._selection_task = None
        summary = self._selection_summary()
        if not success:
            self.selection_label.setText(
                summary + ' No se han podido señalar las celdas: ' +
                (task.error or 'Cálculo cancelado.'))
            return
        if task.result.get('count', 0) <= 0:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
            self.selection_label.setText(summary + ' No hay celdas bajo esta cota.')
            return
        try:
            from qgis.core import QgsPalettedRasterRenderer, QgsRasterLayer
            from .delineation_cleanup import HYPSOMETRIC_SELECTION_OWNER
            qlayer = QgsRasterLayer(path, 'HidroCAUMAX · Celdas de la cota elegida', 'gdal')
            if not qlayer.isValid():
                raise ValueError('No se puede cargar la selección georreferenciada.')
            qlayer.setRenderer(QgsPalettedRasterRenderer(
                qlayer.dataProvider(), 1, [
                    QgsPalettedRasterRenderer.Class(
                        1, QColor('#FAFE02'), 'Celdas bajo la altitud seleccionada')]))
            qlayer.renderer().setOpacity(1.0 - self.opacity_slider.value() / 100.0)
            qlayer.setCustomProperty(HYPSOMETRIC_SELECTION_OWNER, 'true')
            if not self._add_map_overlay(qlayer, below_layer_id=self._contour_layer_id):
                raise ValueError('QGIS no ha podido mostrar las celdas resaltadas en el mapa.')
            self._selection_layer = qlayer
            self._selection_path = path
            self.selection_label.setText(
                summary + f' {task.result["count"]} celdas resaltadas en QGIS.')
        except (RuntimeError, ValueError) as error:
            self.selection_label.setText(summary + ' Error de visualización: ' + str(error))
        finally:
            if self._selection_path != path and path:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass

    def _set_selection_opacity(self, value):
        self.opacity_slider.setToolTip(
            f'Transparencia de las celdas: {value} % (derecha = 100 %)')
        layer = self._selection_layer
        if layer is not None:
            try:
                layer.renderer().setOpacity(1.0 - value / 100.0)
                layer.triggerRepaint()
            except RuntimeError:
                pass

    def _remove_layer(self):
        layer, self._selection_layer = self._selection_layer, None
        if layer is not None:
            from qgis.core import QgsProject
            try:
                _remove_map_overlay(QgsProject.instance(), layer.id())
            except RuntimeError:
                pass
        path, self._selection_path = self._selection_path, None
        if path:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass

    def _cancel_selection(self):
        self._selection_generation += 1
        task, self._selection_task = self._selection_task, None
        if task is not None:
            task.cancel()
        self._remove_layer()

    def _refresh(self, *unused):
        data = self.plot_data()
        self.export.set_available(data['available'])
        self.hi_label.setText(_title(data['hi']))
        self.status_label.setText('' if data['available'] else data['reason'])
        if self._selected_index is not None:
            self.selection_label.setText(self._selection_summary())
        self.canvas.update()

    def closeEvent(self, event):
        self.dispose()
        super().closeEvent(event)

    def dispose(self):
        self._cancel_selection()
        self.clear_contours()
