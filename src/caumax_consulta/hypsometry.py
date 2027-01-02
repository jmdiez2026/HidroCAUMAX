"""Hypsometric plots shared by the QGIS dialog and the PDF (Qt only)."""
from bisect import bisect_left, bisect_right
import math
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import (QBuffer, QEvent, QIODevice, QLocale, QMimeData, QPointF, QRectF, QSize,
                            QSignalBlocker, Qt, QTimer, pyqtSignal)
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel,
                               QSizePolicy, QSlider, QStyle, QStyleOptionSpinBox, QVBoxLayout, QWidget)

from .chart_export import ChartContextMenu, ChartExport, WorkbookExport
from .chart_workbook import Chart, Series, Worksheet
from .map_canvas import preserve_view, register_layer
from .morphology_viewer import (MORPHOLOGY_VIEWER_NAME, chart_control_font, chart_pixels as _curve_pixels,
                                chart_viewer_button, place_chart_button)
from .native_decimal import format_decimal
from .outlet_hypsometry import outlet_hypsometry


HYPSOMETRY_HIGHLIGHT_COLOR = '#FAFE02'


def _set_contour_labeling(layer, interval, features, enabled):
    from qgis.core import (QgsPalLayerSettings, QgsTextBufferSettings, QgsTextFormat,
                           QgsVectorLayerSimpleLabeling)

    levels = sorted({round(elevation / interval) for elevation, _ in features})
    level = f'round("cota_m" / {interval:g})'
    condition = f'{level} % 5 = 0'
    if not any(index % 5 == 0 for index in levels):
        # A low-relief basin can contain curves without reaching a major level.
        condition = f'{level} = {levels[len(levels) // 2]}'
    settings = QgsPalLayerSettings()
    settings.placement = QgsPalLayerSettings.Curved
    settings.isExpression = True
    settings.fieldName = (f"CASE WHEN {condition} THEN "
                          "format_number(\"cota_m\", 1, 'es_ES', true, true) || ' m' END")
    label_format = QgsTextFormat()
    label_format.setSize(8)
    label_format.setColor(QColor('#503420'))
    halo = QgsTextBufferSettings()
    halo.setEnabled(True)
    halo.setSize(.65)
    halo.setColor(QColor('white'))
    label_format.setBuffer(halo)
    settings.setFormat(label_format)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(enabled)


def _hypsometry_group(root):
    from .delineation_cleanup import HYPSOMETRIC_GROUP_OWNER

    group = next((node for node in root.findGroups() if node.customProperty(HYPSOMETRIC_GROUP_OWNER)), None)
    if group is None:
        group = root.insertGroup(0, 'HidroCAUMAX · Hipsometría')
        group.setCustomProperty(HYPSOMETRIC_GROUP_OWNER, 'true')
        group.setExpanded(False)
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


def _detailed_tick_step(span, minimum_step):
    target = max(minimum_step, span / 10)
    magnitude = 10 ** math.floor(math.log10(target))
    return min((factor * magnitude for factor in (1, 2, 4, 5, 8, 10)),
               key=lambda step: abs(math.log(step / target)))


def _area_axis(area_km2, *, detailed=False):
    """Use m² for basins under 1 km² and leave the curve samples at full precision."""
    scale, unit = (1e6, 'm²') if area_km2 < 1 else (1.0, 'km²')
    extent = area_km2 * scale
    if detailed:
        step = _detailed_tick_step(extent, .01)
        last = max(1, math.ceil(extent / step - 1e-9))
        ticks = tuple(round(index * step, 2) for index in range(last + 1))
        # The final division is a visual bound. Preserve the full basin area
        # even when it is infinitesimally beyond that division.
        return scale, max(extent, ticks[-1]), ticks, unit
    target = max(1.0, extent / 10)
    magnitude = 10 ** math.floor(math.log10(target))
    step = min((int(factor * magnitude) for factor in (1, 2, 5, 10)),
               key=lambda candidate: abs(math.log(candidate / target)))
    maximum = max(step, math.ceil(extent / step) * step)
    return scale, maximum, tuple(range(0, maximum + 1, step)), unit


def _altitude_axis(minimum, maximum, *, detailed=False):
    """Keep the real extrema at the ends, with regular marks in between."""
    if minimum == maximum:
        padding = max(1.0, abs(minimum) * .005)
        return (minimum - padding, maximum + padding), (minimum,)
    if detailed:
        step = _detailed_tick_step(maximum - minimum, .01)
        first = math.floor(minimum / step) + 1
        stop = math.ceil(maximum / step)
        interior = (round(index * step, 2) for index in range(first, stop))
        return (minimum, maximum), (minimum, *(value for value in interior if minimum < value < maximum), maximum)
    target = max(1.0, (maximum - minimum) / 8)
    magnitude = 10 ** math.floor(math.log10(target))
    step = min((int(factor * magnitude) for factor in (1, 2, 5, 10)),
               key=lambda candidate: abs(math.log(candidate / target)))
    first = (math.floor(minimum / step) + 1) * step
    last = math.ceil(maximum / step) * step
    return (minimum, maximum), (minimum, *range(first, last, step), maximum)


def curve_plot_data(analysis, dimensionless=False, *, free_basin=False, outlet_data=None,
                    use_outlet_minimum=True):
    """Map the active altitude distribution to the curve's axes."""
    values = getattr(analysis, 'values', {}) or {}
    adjusted = outlet_data if use_outlet_minimum else None
    if adjusted is None and use_outlet_minimum and free_basin and analysis is not None:
        adjusted = outlet_hypsometry(analysis)
    curve = (getattr(analysis, 'diagnostics', {}) or {}).get('hypsometric_curve') or {}
    if adjusted is not None:
        curve = adjusted['curve']
    hi = _finite(curve.get('hi_exact') if adjusted is not None else values.get('hypsometric'))
    result = {
        'available': False, 'hi': hi, 'x': [], 'y': [],
        'dimensionless': bool(dimensionless), 'free_basin': free_basin,
        'outlet_reference': adjusted is not None,
        'approximate': adjusted is not None and adjusted['approximate'],
        'mean_m': _finite(adjusted['zmean_m'] if adjusted is not None else values.get('zmean_m')),
        'median_m': _finite(adjusted['zmedian_m'] if adjusted is not None else values.get('zmedian_m')),
        'x_label': 'Área relativa (a/A)' if dimensionless else 'Área acumulada por encima de la cota (km²)',
        'y_label': 'Altitud relativa (h−Hmín)/ΔH' if dimensionless else 'Altitud (m)',
        'reason': 'Curva no disponible: esta consulta no contiene la distribución de cotas. Recalcula la cuenca para obtenerla.',
    }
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
                  zmin_m=minimum, zmax_m=maximum, fractions=fraction, elevations=heights)
    if dimensionless and relief == 0:
        result.update(hi=None, reason='Curva adimensional no definida: la cuenca no tiene desnivel (Hmáx = Hmín).')
        return result
    if dimensionless:
        scale, axis_maximum, ticks = 1.0, 1.0, tuple(i / 10 for i in range(11))
        y_display_limits, y_ticks = (0.0, 1.0), ticks
    else:
        scale, axis_maximum, ticks, unit = _area_axis(area, detailed=free_basin)
        result['x_label'] = f'Área acumulada por encima de la cota ({unit})'
        y_display_limits, y_ticks = _altitude_axis(minimum, maximum, detailed=free_basin)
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


def _title(hi, approximate=False):
    value = 'No disponible' if hi is None else f'{hi:.2f}'.replace('.', ',')
    sign = '≈' if approximate and hi is not None else '='
    return f'Índice hipsométrico (HI) {sign} {value}'



def _abscissa_labels(data):
    ticks = data['x_ticks']
    if not data['free_basin'] and not data['dimensionless']:
        return tuple(map(_tick, ticks))
    decimals = len(_tick(ticks[1]).partition(',')[2]) if data['free_basin'] else 2
    return tuple(f'{value:.{decimals}f}'.replace('.', ',') for value in ticks)


def _ordinate_labels(data):
    if data['dimensionless']:
        return _abscissa_labels(data)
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
    right_margin = pixels * 2
    if data and data['available'] and data['free_basin']:
        last_label = _abscissa_labels(data)[-1]
        right_margin = max(right_margin, metrics.horizontalAdvance(last_label) / 2 + 3)
    return bounds.adjusted(label_width + pixels * 2 + 5, pixels * 3,
                           -right_margin, -pixels * 4)


def curve_plot_point(data, bounds, index, *, compact=False, font_family=None):
    """Screen coordinate of one saved quantile in either curve mode."""
    chart = curve_chart_rect(bounds, compact=compact, data=data, font_family=font_family)
    return _curve_position(data, chart, index)


def _curve_position(data, chart, index):
    return _curve_xy(data, chart, data['x'][index], data['y'][index])


def _curve_xy(data, chart, x, y):
    xmin, xmax = data['x_display_limits']
    ymin, ymax = data['y_display_limits']
    return QPointF(chart.left() +
                   (x * data['x_scale'] - xmin) / (xmax - xmin) * chart.width(),
                   chart.bottom() -
                   (y - ymin) / (ymax - ymin) * chart.height())


def paint_hypsometric_curve(painter, bounds, data, font_family=None, *, compact=False, index_rect=None,
                            interval=None, interval_color=None):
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
    index_label = _title(data['hi'], data['approximate'])
    if index_rect is None:
        index_rect = QRectF(bounds.left() + 12, bounds.top() + 8,
                            bounds.width() - 24, pixels * 2)
    elif painter.fontMetrics().horizontalAdvance(index_label) > index_rect.width():
        value = _tick(data['hi'])
        sign = '≈' if data['approximate'] else '='
        index_label = f'HI {sign} {value}' if data['hi'] is not None else 'HI s/d'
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

    band = None
    color = QColor(interval_color or '#F3B538')
    if interval is not None:
        lower, upper, _ = interval
        if data['dimensionless']:
            base = data['zmin_m']
            relief = data['zmax_m'] - base
            lower, upper = (lower - base) / relief, (upper - base) / relief
        lower, upper = max(ymin, lower), min(ymax, upper)
        if lower < upper:
            top, bottom = point(xmin, upper).y(), point(xmin, lower).y()
            band = QRectF(chart.left(), top, chart.width(), bottom - top)
            fill = QColor(color)
            fill.setAlpha(55)
            painter.fillRect(band, fill)

    ticks = data['x_ticks']
    labels = _abscissa_labels(data)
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
    if band is not None:
        painter.setClipRect(band)
        painter.setPen(QPen(color, max(2.5, pixels / 4)))
        painter.drawPath(path)
    painter.restore()
    painter.setPen(QColor('#203449'))
    painter.drawText(QRectF(chart.left(), chart.bottom() + pixels * 1.9,
                           chart.width(), pixels * 1.6), Qt.AlignCenter, data['x_label'])
    painter.save()
    title_gap = 3 if data['free_basin'] else 7
    painter.translate(chart.left() - y_label_width - pixels - title_gap, chart.center().y())
    painter.rotate(-90)
    painter.drawText(QRectF(-chart.height() / 2, -pixels, chart.height(), pixels * 2),
                     Qt.AlignCenter, data['y_label'])
    painter.restore()
    painter.restore()


def _curve_detail_lines(data, elevation, fraction, station):
    if data['free_basin']:
        area = format_decimal(fraction * data['area_km2'], '.3f')
        percent = format_decimal(fraction * 100., '.2f')
        distance = '—' if station is None else format_decimal(station, '.3f') + ' km'
        return (f'Altitud {format_decimal(elevation, ".2f")} m',
                f'Área por encima {area} km² ({percent} %)',
                f'Abscisado {distance}')
    area = fraction if data['dimensionless'] else fraction * data['area_km2']
    unit = ' (a/A)' if data['dimensionless'] else ' km²'
    return (f'Altitud: {elevation:.2f} m · Área: {area:.3f}'.replace('.', ',') + unit,)


def _paint_curve_selection(painter, bounds, data, selection, *, station=None, compact=False, avoid=None):
    if not data['available'] or selection is None:
        return
    chart = curve_chart_rect(bounds, compact=compact, data=data, font_family=painter.font().family())
    elevation, fraction = selection
    altitude = max(data['zmin_m'], min(elevation, data['zmax_m']))
    if data['dimensionless']:
        area = fraction
        y = (altitude - data['zmin_m']) / (data['zmax_m'] - data['zmin_m'])
    else:
        area = fraction * data['area_km2']
        y = altitude
    point = _curve_xy(data, chart, area, y)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(QPen(QColor('#DC6F13'), 1.5, Qt.DashLine))
    painter.drawLine(QPointF(point.x(), chart.top()), QPointF(point.x(), chart.bottom()))
    painter.setPen(QPen(QColor('#C15E12'), 2))
    painter.setBrush(QColor(HYPSOMETRY_HIGHLIGHT_COLOR if data['free_basin'] else '#FDA23A'))
    painter.drawEllipse(point, 5, 5)
    lines = _curve_detail_lines(data, elevation, fraction, station)
    metrics = painter.fontMetrics()
    line_height = metrics.lineSpacing()
    width = min(chart.width() - 8, max(map(metrics.horizontalAdvance, lines)) + 18)
    height = len(lines) * line_height + 10
    x = min(chart.right() - width - 3, max(chart.left() + 3, point.x() + 10))
    y = max(chart.top() + 3, min(chart.bottom() - height - 3, point.y() - height - 10))
    if avoid is not None and QRectF(x, y, width, height).intersects(avoid.adjusted(-3, -3, 3, 3)):
        y = min(chart.bottom() - height - 3, avoid.bottom() + 4)
    painter.setPen(QPen(QColor('#C15E12'), 1))
    painter.setBrush(QColor('white'))
    painter.drawRoundedRect(QRectF(x, y, width, height), 4, 4)
    painter.setPen(QColor('#203449'))
    for line_index, line in enumerate(lines):
        painter.drawText(QRectF(x + 7, y + 5 + line_index * line_height, width - 14, line_height),
                         Qt.AlignLeft | Qt.AlignVCenter, line)
    painter.restore()


def _curve_image(data, width, height, font_family=None, *, scale=1, selection=None, station=None,
                 interval=None, interval_color=None):
    image = QImage(int(width * scale), int(height * scale), QImage.Format_RGB32)
    image.fill(QColor('white'))
    painter = QPainter(image)
    try:
        painter.scale(scale, scale)
        if font_family:
            painter.setFont(QFont(font_family))
        bounds = QRectF(0, 0, width, height)
        paint_hypsometric_curve(painter, bounds, data, font_family, interval=interval,
                                interval_color=interval_color)
        _paint_curve_selection(painter, bounds, data, selection, station=station)
    finally:
        painter.end()
    return image


def _png_bytes(image):
    stream = QBuffer()
    stream.open(QIODevice.WriteOnly)
    if not image.save(stream, 'PNG'):
        raise OSError('No se ha podido dibujar la curva hipsométrica.')
    return bytes(stream.data())


def render_hypsometric_png(analysis, dimensionless=False, width=1280, height=600, font_family=None,
                           *, free_basin=False, use_outlet_minimum=True):
    """Render a self-contained PNG without an interactive widget or new library."""
    data = curve_plot_data(analysis, dimensionless, free_basin=free_basin,
                           use_outlet_minimum=use_outlet_minimum)
    return _png_bytes(_curve_image(data, width, height, font_family))


class _ContourInterval(QDoubleSpinBox):
    def textFromValue(self, value):
        return self.locale().toString(value, 'f', 0 if float(value).is_integer() else 1)

    def sizeHint(self):
        metrics = self.fontMetrics()
        text_width = metrics.horizontalAdvance(self.text() + ' ')
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        width = self.style().sizeFromContents(QStyle.CT_SpinBox, option,
                                             QSize(text_width, metrics.height()), self).width()
        return QSize(width, super().sizeHint().height())

    def minimumSizeHint(self):
        return self.sizeHint()


class _CurveCanvas(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setMinimumSize(320, 260)
        self.setMouseTracking(owner._free_basin)
        self.compact = False

    def plot_bounds(self):
        extra_height = 0
        pixels = _curve_pixels(self.width(), self.compact)
        if self.owner._free_basin:
            row_bottom = self.layout().contentsMargins().top() + self.owner.controls.minimumSize().height()
            extra_height = max(0, row_bottom + 3 - pixels)
        elif self.owner.controls_wrapped:
            extra_height = max(0, self.owner.controls.geometry().bottom() + 10 - pixels * 3)
        return QRectF(self.rect()).adjusted(0, extra_height, 0, 0)

    def paintEvent(self, event):
        painter = QPainter(self)
        data = self.owner.plot_data()
        bounds = self.plot_bounds()
        if self.owner._free_basin:
            pixels = _curve_pixels(self.width(), self.compact)
            index_rect = QRectF(5, bounds.top() + pixels, self.width() - 10, pixels * 2)
        else:
            first_control = (self.owner.opacity_slider if self.owner.controls_wrapped
                             else self.owner.contours_check)
            position = first_control.mapTo(self, first_control.rect().topLeft())
            index_rect = QRectF(5, position.y(), max(0, position.x() - 10), first_control.height())
        painter.fillRect(self.rect(), QColor('white'))
        interval = self.owner._display_interval()
        paint_hypsometric_curve(painter, bounds, data, compact=self.compact, index_rect=index_rect,
                                interval=interval, interval_color=self.owner._interval_color())
        hover = self.owner._hover
        selection, station = ((hover.selection, hover.station) if hover is not None and hover.selection is not None
                              else (self.owner._selected_elevation_fraction(), self.owner._course_station))
        avoid = QRectF(self.owner._chart_button.geometry()) if self.owner._free_basin else None
        _paint_curve_selection(painter, bounds, data, selection, station=station, compact=self.compact, avoid=avoid)
        painter.end()

    def mouseMoveEvent(self, event):
        hover = self.owner._hover
        if hover is not None and not event.buttons():
            data = self.owner.plot_data()
            chart = curve_chart_rect(self.plot_bounds(), compact=self.compact, data=data,
                                     font_family=self.font().family())
            if data['available'] and chart.contains(QPointF(event.pos())) and chart.width() > 0:
                x = (event.x() - chart.left()) * data['x_display_limits'][1] / chart.width()
                maximum = 1. if data['dimensionless'] else data['area_km2'] * data['x_scale']
                if x <= maximum:
                    hover.schedule('curve', x / maximum)
                    return
            hover.clear('curve')
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self.owner._hover is not None:
            self.owner._hover.clear('curve')
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self.owner._hover is not None:
            self.owner._hover.clear()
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

        def distance_squared(index):
            point = points[index]
            return (point.x() - event.x())**2 + (point.y() - event.y())**2

        index = min(range(len(points)), key=distance_squared)
        if distance_squared(index) <= 23**2:
            self.owner._select_from_curve(index)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        # The first click can resize the plot when the status label appears.
        # Accept the whole canvas, including both endpoints and the hit margin.
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.owner.clear_point_selection()
            self.owner.selection_reset_requested.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_controls()

    def fit_controls(self):
        if not hasattr(self.owner, '_chart_button'):
            return
        check = self.owner.dimensionless_check
        button = self.owner._chart_button
        owner = self.owner
        font = chart_control_font(self, self.compact, condense=owner._free_basin)
        for control in (check, button, owner.contours_check, owner.contour_labels_check,
                        owner.interval_label, owner.contour_interval):
            control.setFont(font)
        slider = owner.opacity_slider
        previous_width = min(94, max(36, self.width() // 6)) if self.compact else 94
        slider_width = round(.8 * previous_width)
        if owner._free_basin:
            owner.contour_interval.setFixedHeight(round(.9 * owner.contour_interval.sizeHint().height()))
            fixed_controls = (owner.contours_check, owner.interval_group, owner.contour_labels_check, check)
            margins = self.layout().contentsMargins()
            remaining = (self.width() - margins.left() - margins.right()
                         - len(fixed_controls) * owner.controls.spacing()
                         - sum(control.sizeHint().width() for control in fixed_controls))
            slider_width = max(24, min(slider_width, remaining))
        slider.setFixedWidth(slider_width)
        slider.setFixedHeight(max(16, min(22, check.sizeHint().height())))
        if owner._free_basin:
            self.place_chart_button()
            return
        index_width = QFontMetrics(font).horizontalAdvance('HI = 0,00')
        required_width = (sum(widget.sizeHint().width() for widget in (
            owner.contours_check, owner.interval_group, owner.contour_labels_check, check, button))
                          + slider.width() + index_width + 40)
        owner.wrap_controls(self.width() < required_width)

    def place_chart_button(self):
        button = self.owner._chart_button
        chart = curve_chart_rect(self.plot_bounds(), compact=self.compact,
                                 data=self.owner.plot_data(), font_family=self.font().family())
        place_chart_button(button, chart)


class HypsometricWidget(QWidget):
    """Clickable hypsometric curve with native elevation-cell overlay in QGIS."""

    elevation_selection_changed = pyqtSignal()
    preview_elevation_changed = pyqtSignal(object)
    altitude_interval_changed = pyqtSignal(object)
    curve_elevation_changed = pyqtSignal(object)
    selection_reset_requested = pyqtSignal()
    outlet_minimum_changed = pyqtSignal(bool)

    def __init__(self, parent=None, *, free_basin=False, course_profile=None):
        super().__init__(parent)
        self._free_basin = free_basin
        self._hover = None
        self._band_hover = None
        self._course_profile = course_profile
        self._selection_from_curve = False
        self._course_station = None
        if course_profile is not None:
            course_profile.recovered.connect(self.sync_course_selection)
        self.analysis = None
        self._selected_index = None
        self._iface = None
        self._dem_path = ''
        self._d8_path = ''
        self._automatic_interval = True
        self._distribution_task = None
        self._distribution_key = None
        self._distribution_rows = ()
        self._interval_hovered = self._interval_pinned = None
        self._interval_pinned_in_dialog = False
        self._interval_hover_source = None
        self.distribution = None
        self._selection_generation = 0
        self._selection_task = None
        self._selection_layer = None
        self._selection_path = None
        self._selected_elevation_and_fraction = None
        from .hypsometry_map import HypsometryMapSelection
        self._map_selection = HypsometryMapSelection(self, self._select_from_map)
        self._contour_task = None
        self._contour_layer_id = None
        self._contour_timer = QTimer(self)
        self._contour_timer.setSingleShot(True)
        self._contour_timer.setInterval(240)
        self._contour_timer.timeout.connect(self._start_contours)
        self._distribution_timer = QTimer(self)
        self._distribution_timer.setSingleShot(True)
        self._distribution_timer.setInterval(180)
        self._distribution_timer.timeout.connect(self._read_distribution)
        self.canvas = _CurveCanvas(self)
        self.contours_check = QCheckBox('Curvas de Nivel', self.canvas)
        self.contours_check.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.contours_check.setToolTip('Dibujar las curvas del MDT dentro de la divisoria activa.')
        self.contours_check.setEnabled(False)
        self.contours_check.toggled.connect(self._toggle_contours)
        self.interval_group = QWidget(self.canvas)
        self.interval_group.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        interval_layout = QHBoxLayout(self.interval_group)
        interval_layout.setContentsMargins(0, 0, 0, 0)
        interval_layout.setSpacing(3)
        self.interval_label = QLabel('Intervalo', self.interval_group)
        self.contour_interval = _ContourInterval(self.interval_group)
        self.contour_interval.setAccessibleName('Intervalo de curvas de nivel')
        self.contour_interval.setToolTip('Equidistancia vertical entre las curvas, en metros.')
        locale = QLocale(QLocale.Spanish, QLocale.Spain)
        locale.setNumberOptions(QLocale.OmitGroupSeparator)
        self.contour_interval.setLocale(locale)
        self.contour_interval.setDecimals(1)
        self.contour_interval.setRange(.1, 2000)
        self.contour_interval.setValue(10)
        self.contour_interval.setSuffix(' m')
        self.contour_interval.setKeyboardTracking(False)
        self.contour_interval.valueChanged.connect(self._change_contour_interval)
        self.interval_label.setBuddy(self.contour_interval)
        self.interval_group.setEnabled(False)
        alignment = Qt.AlignVCenter if free_basin else Qt.Alignment()
        interval_layout.addWidget(self.interval_label, alignment=alignment)
        interval_layout.addWidget(self.contour_interval, alignment=alignment)
        self.contour_labels_check = QCheckBox('Etiquetas', self.canvas)
        self.contour_labels_check.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.contour_labels_check.setToolTip('Rotular las curvas principales del MDT con su altitud en el mapa.')
        self.contour_labels_check.setEnabled(False)
        self.contour_labels_check.toggled.connect(self._toggle_contour_labels)
        self.dimensionless_check = QCheckBox('Adimensional', self.canvas)
        self.dimensionless_check.setChecked(False)
        self.dimensionless_check.setStyleSheet('QCheckBox { background-color: white; }')
        self.opacity_slider = QSlider(Qt.Horizontal, self.canvas)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(30)
        self.opacity_slider.setFixedWidth(75)
        self.opacity_slider.setToolTip('Transparencia de las celdas: 30 % · a la derecha, 100 % transparente')
        self.opacity_slider.setObjectName('HidroCAUMAXTransparenciaHipsometrica')
        self.opacity_slider.setAccessibleName('Transparencia de celdas hipsométricas')
        self.opacity_slider.valueChanged.connect(self._set_selection_opacity)
        canvas_layout = QVBoxLayout(self.canvas)
        canvas_layout.setContentsMargins(5, 3, 5, 0)
        canvas_layout.setSpacing(2)
        self.controls_wrapped = False
        if not free_basin:
            self.upper_controls = QHBoxLayout()
            self.upper_controls.setSpacing(5)
            self.upper_controls.addStretch()
            canvas_layout.addLayout(self.upper_controls)
        self.controls = controls = QHBoxLayout()
        controls.setSpacing(3 if free_basin else 5)
        if not free_basin:
            controls.addStretch()
        for control in (self.contours_check, self.interval_group, self.contour_labels_check,
                        self.opacity_slider, self.dimensionless_check):
            controls.addWidget(control, alignment=alignment)
        if free_basin:
            controls.addStretch()
        canvas_layout.addLayout(controls)
        canvas_layout.addStretch()
        self.hi_label = QLabel(self)
        self.status_label = QLabel(self)
        self.hi_label.hide()
        self.status_label.hide()
        self.selection_label = None
        if not free_basin:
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
        self.curve_title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter if free_basin else Qt.AlignCenter)
        self.curve_title.setWordWrap(True)
        self.curve_title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(self.curve_title)
        self.view_3d_button = None
        if free_basin:
            self.view_3d_button = self._chart_button = chart_viewer_button(
                self.canvas, f'Abrir {MORPHOLOGY_VIEWER_NAME} en el modo Hipsometría.')
            self._workbook_export = WorkbookExport(self, self._workbook_sheets, 'Curva hipsométrica', prefer_xls=True)
            layout.addWidget(self.canvas)
        else:
            self.export = ChartExport(self.canvas, self._export_dataset, 'Curva hipsométrica', controls)
            self._chart_button = self.export.button
            layout.addWidget(self.export)
        if self.selection_label is not None:
            layout.addWidget(self.selection_label)
        layout.addWidget(self.contour_status)
        if free_basin:
            from .hypsometry_distribution_widget import HypsometryDistributionWidget
            from .hypsometry_hover import HypsometryHover
            self._hover = HypsometryHover(self)
            self._band_hover = HypsometryHover(self)
            self.distribution = HypsometryDistributionWidget(self)
            self.distribution.interval_hovered.connect(self._hover_interval)
            self.distribution.interval_clicked.connect(self._pin_interval)
            self.distribution.interval_left.connect(self._leave_distribution)
            self.distribution.amplitude_changed.connect(self.contour_interval.setValue)
            self.distribution.outlet_minimum_check.toggled.connect(self._change_outlet_minimum)
            self.distribution.set_amplitude(self.contour_interval.value())
            self.distribution.set_amplitude_enabled(False)
            layout.insertWidget(0, self.distribution)
            self._chart_actions = ChartContextMenu(
                self.canvas, 'Curva hipsométrica', workbook=self._workbook_export,
                available=lambda: self._workbook_sheets() is not None,
                render=self._chart_image, extra_actions=self._chart_extra_actions)
            self.view_3d_button.installEventFilter(self)
        self.dimensionless_check.toggled.connect(self._refresh)
        self._refresh()

    def eventFilter(self, watched, event):
        if watched is self.view_3d_button and event.type() == QEvent.Enter:
            self._hover.clear('curve')
        return super().eventFilter(watched, event)

    def wrap_controls(self, wrapped):
        if wrapped == self.controls_wrapped:
            return
        self.controls_wrapped = wrapped
        target = self.upper_controls if wrapped else self.controls
        first_index = 0 if wrapped else 1
        for index, control in enumerate((self.contours_check, self.interval_group,
                                         self.contour_labels_check), first_index):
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
            self.clear_viewer_altitude_selection()
            if self._band_hover is not None:
                self._band_hover.reset()
            if self._hover is not None:
                self._hover.reset()
            self._cancel_selection()
            self.analysis = analysis
            self._update_contour_context()
            self._set_elevation_selection(None)
            if self.selection_label is not None:
                self.selection_label.clear()
                self.selection_label.hide()
        self._refresh()

    def bind_qgis_map(self, iface, dem_path, d8_path=''):
        new_path = str(dem_path or '')
        new_d8 = str(d8_path or '')
        if self._iface is not iface or self._dem_path != new_path or self._d8_path != new_d8:
            self.clear_selection()
            self._iface, self._dem_path = iface, new_path
            self._d8_path = new_d8
            self._update_contour_context()
        try:
            canvas = iface.mapCanvas() if new_path else None
        except (AttributeError, RuntimeError):
            canvas = None
        self._map_selection.bind(canvas)

    def _contour_range(self):
        data = self.plot_data(dimensionless=False)
        if data['available']:
            return data['zmin_m'], data['zmax_m']
        values = getattr(self.analysis, 'values', {}) or {}
        return _finite(values.get('zmin_m')), _finite(values.get('zmax_m'))

    def _update_contour_context(self):
        available = bool(self._iface is not None and self._dem_path
                         and Path(self._dem_path).is_file()
                         and getattr(self.analysis, 'geometry_wkb', None))
        self.contours_check.setEnabled(available)
        self.interval_group.setEnabled(available)
        self.contour_labels_check.setEnabled(available)
        self._set_initial_interval()
        self._schedule_contours()
        self._queue_distribution()

    def _set_initial_interval(self):
        if self._free_basin and self._automatic_interval and self.analysis is not None:
            from .hypsometry_distribution import initial_interval
            value = initial_interval(*self._contour_range())
            with QSignalBlocker(self.contour_interval):
                self.contour_interval.setValue(value)
            self.distribution.set_amplitude(value)
            self.contour_interval.setSingleStep(.1 if value < 1 else 1.)

    def _change_contour_interval(self, value):
        self._automatic_interval = False
        if self.distribution is not None:
            self.distribution.set_amplitude(value)
        self.contour_interval.setSingleStep(.1 if value < 1 else 1.)
        self.contour_interval.updateGeometry()
        self.canvas.fit_controls()
        self._schedule_contours()
        self._queue_distribution()

    @property
    def use_outlet_minimum(self):
        return self.distribution is not None and self.distribution.outlet_minimum_check.isChecked()

    def set_outlet_minimum(self, enabled):
        if self.distribution is not None:
            self.distribution.outlet_minimum_check.setChecked(enabled)

    def _change_outlet_minimum(self, enabled):
        self.clear_selection()
        self._update_contour_context()
        self._refresh()
        self.outlet_minimum_changed.emit(enabled)

    def _cancel_distribution(self):
        self._distribution_timer.stop()
        task, self._distribution_task = self._distribution_task, None
        if task is not None:
            task.cancel()

    def _queue_distribution(self):
        if self.distribution is None:
            return
        analysis = self.analysis
        data = self.plot_data(dimensionless=False)
        floor = data.get('zmin_m') if data['outlet_reference'] else None
        ready = bool(self._iface is not None and analysis is not None and data['available']
                     and self._dem_path and self._d8_path and getattr(analysis, 'geometry_wkb', None))
        self.distribution.set_amplitude_enabled(ready)
        key = (id(analysis), self._dem_path, self._d8_path, self.contour_interval.value(), floor) if ready else None
        if key == self._distribution_key:
            return
        self._cancel_distribution()
        self.clear_viewer_altitude_selection()
        if self._distribution_key is not None and self._distribution_key[-1] != floor:
            self._band_hover.reset()
        self._distribution_key = key
        self._distribution_rows = ()
        self.distribution.set_distribution(())
        self._sync_distribution_highlight()
        if ready:
            self._distribution_timer.start()

    def _read_distribution(self):
        if self._distribution_key is None:
            return
        from qgis.core import QgsApplication, QgsTask
        from .hypsometry_distribution import read_interval_areas

        key = self._distribution_key
        _, dem_path, directions_path, interval, floor = key

        def finish(error, rows=None):
            if sip.isdeleted(self) or task is not self._distribution_task:
                return
            self._distribution_task = None
            if key != self._distribution_key:
                return
            self._distribution_rows = tuple(rows or ()) if error is None else ()
            self.distribution.set_distribution(self._distribution_rows)
            self.distribution.setToolTip(str(error) if error is not None else '')
            self._sync_distribution_highlight()

        task = QgsTask.fromFunction('HidroCAUMAX · Áreas por intervalo de altitud', read_interval_areas,
                                    on_finished=finish, analysis=self.analysis, dem_path=dem_path,
                                    d8_path=directions_path, interval=interval, altitude_floor=floor)
        self._distribution_task = task
        if not QgsApplication.taskManager().addTask(task):
            finish(RuntimeError('No se pudo calcular la distribución hipsométrica.'))

    def _hover_interval(self, index):
        self._set_interval_hover(index, 'chart')

    def _leave_distribution(self):
        chart_hover = self._interval_hover_source == 'chart'
        if chart_hover:
            self._interval_hovered = self._interval_hover_source = None
        chart_pin = self._interval_pinned_in_dialog
        if chart_pin:
            self._interval_pinned = None
            self._interval_pinned_in_dialog = False
        if chart_hover or chart_pin:
            self._update_interval()

    def _set_interval_hover(self, index, source):
        if index is None and self._interval_hover_source != source:
            # The distribution itself clears its marker on leaving the chart or table.
            if source == 'chart':
                self._sync_distribution_highlight()
            return
        if index != self._interval_hovered or source != self._interval_hover_source:
            self._interval_hovered = index
            self._interval_hover_source = source if index is not None else None
            self._update_interval()

    def _interval_at_elevation(self, elevation):
        rows = self._distribution_rows
        if rows and elevation is not None and rows[0][0] <= elevation <= rows[-1][1]:
            return bisect_right([row[0] for row in rows], elevation) - 1
        return None

    def set_viewer_altitude(self, elevation, *, pin=False):
        return self._set_altitude_from(elevation, 'viewer', pin=pin)

    def set_qgis_altitude(self, elevation, *, pin=False):
        return self._set_altitude_from(elevation, 'qgis', pin=pin)

    def _set_altitude_from(self, elevation, source, *, pin):
        if self.distribution is None:
            return False
        elevation = _finite(elevation)
        floor = self._distribution_key[-1] if self._distribution_key is not None else None
        if floor is not None and elevation is not None:
            elevation = max(elevation, floor)
        index = self._interval_at_elevation(elevation)
        if pin and index is not None:
            self._interval_hovered = self._interval_hover_source = None
            self._interval_pinned = index
            self._interval_pinned_in_dialog = False
            self._update_interval()
        else:
            self._set_interval_hover(index, source)
        return index is not None

    def _pin_interval(self, index):
        if not 0 <= index < len(self._distribution_rows):
            return
        if self._interval_hover_source in ('viewer', 'qgis'):
            self._interval_hovered = self._interval_hover_source = None
        self._interval_pinned = None if index == self._interval_pinned else index
        self._interval_pinned_in_dialog = self._interval_pinned is not None
        self._update_interval()

    def _interval_index(self):
        return self._interval_hovered if self._interval_hovered is not None else self._interval_pinned

    def _interval_color(self):
        return self.distribution.color_for_index(self._interval_index()) if self.distribution is not None else None

    def _display_interval(self):
        index = self._interval_index()
        if index is not None and 0 <= index < len(self._distribution_rows):
            lower, upper, _, _ = self._distribution_rows[index]
            return lower, upper, index == len(self._distribution_rows) - 1
        return None

    def _update_interval(self):
        interval = self._display_interval()
        if interval is None:
            self._band_hover.clear('histogram')
        else:
            self._band_hover.schedule_interval(*interval, color=self._interval_color())
        self._refresh_hover_display()

    def clear_viewer_altitude_selection(self):
        had_interval = self._interval_index() is not None
        self._interval_hovered = self._interval_pinned = self._interval_hover_source = None
        self._interval_pinned_in_dialog = False
        if had_interval:
            self._update_interval()

    def viewer_altitude_interval(self):
        interval = self._display_interval()
        if interval is None:
            return None
        lower, upper, include_upper = interval
        floor = self._distribution_key[-1] if self._distribution_key is not None else None
        # The viewer can render the native relief, where depressions retain their original height.
        if floor is not None and lower <= floor and (floor < upper or (include_upper and floor == upper)):
            lower = -math.inf
        return (lower, upper, include_upper), QColor(self._interval_color())

    def viewer_curve_elevation(self):
        selection = self._hover.selection if self._hover and self._hover.selection is not None else (
            self._selected_elevation_fraction())
        return selection[0] if selection is not None else None

    def _sync_distribution_highlight(self):
        if self.distribution is None:
            return
        band = self.viewer_altitude_interval()
        elevation = self.viewer_curve_elevation()
        index = self._interval_index() if band is not None else self._interval_at_elevation(elevation)
        self.distribution.set_active_index(index)
        self.altitude_interval_changed.emit(band)
        self.curve_elevation_changed.emit(elevation)
        self.preview_elevation_changed.emit(band[0] if band is not None else elevation)

    def _toggle_contour_labels(self, enabled):
        from qgis.core import QgsProject

        layer = QgsProject.instance().mapLayer(self._contour_layer_id) if self._contour_layer_id else None
        if layer is not None:
            layer.setLabelsEnabled(enabled)
            layer.triggerRepaint()

    def _toggle_contours(self, checked):
        if checked and self._free_basin:
            self.contour_labels_check.setChecked(True)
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
        with preserve_view(self._iface):
            return self._publish_map_overlay(layer, below_layer_id)

    def _point_overlay_anchor(self):
        if self._band_hover is not None and self._band_hover._layer_id:
            return self._band_hover._layer_id
        return self._contour_layer_id

    def _publish_map_overlay(self, layer, below_layer_id):
        from qgis.core import QgsProject
        from .delineation_cleanup import HYPSOMETRIC_CONTOURS_OWNER, HYPSOMETRIC_SELECTION_OWNER

        project = QgsProject.instance()
        root = project.layerTreeRoot()
        layer_id = layer.id()
        if register_layer(project, layer, False) is None:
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
        _set_contour_labeling(layer, result.interval_m, result.features, self.contour_labels_check.isChecked())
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
            canvas = self._map_selection.canvas
            if canvas is not None and not sip.isdeleted(canvas):
                # The layer tree can be current while the canvas still shows the last rendering.
                canvas.refresh()
        self._contour_notice('')

    def clear_contours(self):
        with QSignalBlocker(self.contours_check):
            self.contours_check.setChecked(False)
        self.cancel_contours()

    def set_dimensionless(self, value):
        self.dimensionless_check.setChecked(bool(value))

    def is_dimensionless(self):
        return self.dimensionless_check.isChecked()

    def plot_data(self, *, dimensionless=None):
        if dimensionless is None:
            dimensionless = self.is_dimensionless()
        return curve_plot_data(self.analysis, dimensionless, free_basin=self._free_basin,
                               use_outlet_minimum=self.use_outlet_minimum)

    def refresh_distribution(self):
        if self._selected_index is not None:
            self.select_quantile(self._selected_index)
        self._set_initial_interval()
        self._schedule_contours()
        self._queue_distribution()
        self._refresh()

    @staticmethod
    def _curve_dataset(data):
        headers = data['x_label'], data['y_label']
        rows = list(zip((value * data['x_scale'] for value in data['x']), data['y']))
        return headers, rows, (Chart('Curva Hipsométrica', *headers, (Series('Curva', 0, 1),),
                                    x_range=data['x_display_limits'], y_range=data['y_display_limits']),)

    def _export_dataset(self):
        data = self.plot_data()
        return self._curve_dataset(data) if data['available'] else None

    def _workbook_sheets(self):
        absolute = self.plot_data(dimensionless=False)
        if not absolute['available']:
            return None
        relative = self.plot_data(dimensionless=True)
        if not relative['available']:
            # Zero relief leaves normalized elevations undefined, while the
            # cumulative fractions of area are still valid for this sheet.
            relative.update(x=[area / absolute['area_km2'] for area in absolute['x']],
                            y=[None] * len(absolute['x']), y_label='Altitud relativa (desnivel nulo)',
                            x_scale=1., x_display_limits=(0., 1.), y_display_limits=(0., 1.))
        return (Worksheet('Absoluta', *self._curve_dataset(absolute)),
                Worksheet('Adimensional', *self._curve_dataset(relative)))

    def _chart_extra_actions(self, menu):
        self._hover.clear('curve')
        menu.addAction('Tabla de resultados', self._show_chart_results).setEnabled(
            self.plot_data(dimensionless=False)['available'])

    def _show_chart_results(self):
        from .hypsometry_results import HypsometryResultsDialog

        sheets = self._workbook_sheets()
        if sheets:
            dialog = HypsometryResultsDialog(self, sheets, dimensionless=self.is_dimensionless())
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            dialog.setWindowModality(Qt.WindowModal)
            dialog.show()

    def _copy_graph(self):
        if not self.plot_data()['available']:
            return
        image = self._chart_image()
        mime = QMimeData()
        mime.setImageData(image)
        mime.setData('image/png', _png_bytes(image))
        QApplication.clipboard().setMimeData(mime)

    def _chart_image(self):
        data = self.plot_data()
        bounds = self.canvas.plot_bounds()
        height = max(360, min(720, round(800 * bounds.height() / max(1, bounds.width()))))
        image = _curve_image(data, 800, height, self.canvas.font().family(), scale=3,
                             selection=self._selected_elevation_fraction(),
                             station=self._course_station, interval=self._display_interval(),
                             interval_color=self._interval_color())
        image.setDotsPerMeterX(11811)
        image.setDotsPerMeterY(11811)
        return image

    def selection_state(self):
        """Return the current selection and its legacy opacity value."""
        return {
            'selected_index': self._selected_index,
            'opacity': int(100 - self.opacity_slider.value()),
        }

    def selected_elevation_m(self):
        selection = self._selected_elevation_fraction()
        return selection[0] if selection is not None else None

    def _selected_elevation_fraction(self):
        if self.analysis is None or self._selected_index is None:
            return None
        if self._selected_elevation_and_fraction is not None:
            return self._selected_elevation_and_fraction
        data = self.plot_data()
        elevations = data.get('elevations', ())
        fractions = data.get('fractions', ())
        if 0 <= self._selected_index < min(len(elevations), len(fractions)):
            elevation, fraction = (_finite(values[self._selected_index]) for values in (elevations, fractions))
            if elevation is not None and fraction is not None:
                return elevation, fraction
        return None

    def _set_elevation_selection(self, index, elevation_and_fraction=None):
        if index != self._selected_index or elevation_and_fraction != self._selected_elevation_and_fraction:
            self._selected_index = index
            self._selected_elevation_and_fraction = elevation_and_fraction
            self.elevation_selection_changed.emit()
            self._sync_distribution_highlight()

    def restore_selection_state(self, selected_index=None, opacity=70):
        """Restore legacy opacity and any saved selection for native consultations."""
        if type(opacity) is not int or not 0 <= opacity <= 100:
            raise ValueError('La opacidad hipsométrica debe estar entre 0 y 100 %.')
        self.opacity_slider.setValue(100 - opacity)
        if self._free_basin or selected_index is None:
            self.clear_selection()
            return
        data = self.plot_data()
        if (type(selected_index) is not int or not data['available']
                or not 0 <= selected_index < len(data['x'])):
            raise ValueError('La cota hipsométrica guardada no existe en la curva activa.')
        self.select_quantile(selected_index)

    def clear_selection(self):
        self.clear_viewer_altitude_selection()
        if self._band_hover is not None:
            self._band_hover.reset()
        self.clear_point_selection()

    def clear_point_selection(self):
        if self._hover is not None:
            self._hover.reset()
        self._cancel_selection()
        canvas = self._map_selection.canvas
        if canvas is not None and not sip.isdeleted(canvas):
            canvas.refresh()
        self._set_elevation_selection(None)
        if self.selection_label is not None:
            self.selection_label.clear()
            self.selection_label.setToolTip('')
            self.selection_label.hide()
        self.canvas.setToolTip('')
        self._sync_distribution_highlight()
        self.canvas.update()

    def sync_course_selection(self):
        if self._hover is not None and self._hover.selection is not None:
            self._hover.refresh_course()
            self._refresh_hover_display()
            return
        profile = self._course_profile
        elevation = self.selected_elevation_m()
        if profile is None or profile.analysis is not self.analysis or elevation is None:
            return
        self._course_station = profile.station_at_elevation(elevation, select=self._selection_from_curve)
        if self._selection_from_curve and self._course_station is not None:
            self._map_selection.clear()
        self.canvas.update()

    def _selection_summary(self):
        selection = self._selected_elevation_fraction()
        data = self.plot_data()
        if selection is None or not data['available']:
            return ''
        elevation, fraction = selection
        area = fraction * data['area_km2']
        total = _finite((getattr(self.analysis, 'values', {}) or {}).get('area_km2'))
        if total is None or total <= 0:
            total = data['area_km2']
        relative = f' · {fraction:.3f} (a/A)' if data['dimensionless'] else ''
        return (f'Altitud: {elevation:.2f} m · Área sobre la cota: {area:.3f} km²'
                f' · {100 * area / total:.2f} % de la cuenca{relative}').replace('.', ',') + '.'

    def _refresh_hover_display(self):
        self.canvas.update()
        self._sync_distribution_highlight()

    def _selection_feedback(self, detail):
        if self._free_basin:
            self._refresh_hover_display()
            self.canvas.setToolTip(detail)
        else:
            self.selection_label.setText(f'{self._selection_summary()} {detail}')

    def _select_from_curve(self, index):
        if self._hover is not None:
            if self._hover.active:
                self.clear_point_selection()
                self.selection_reset_requested.emit()
                return
            self._hover.active = True
        self.select_quantile(index)

    def _select_from_map(self, pos):
        sample = self._map_sample(pos)
        if sample is not None:
            index, selection, point = sample
            self.select_quantile(index, map_point=point, elevation_and_fraction=selection)

    def _map_sample(self, pos, *, dataset=None):
        data = self.plot_data()
        if not self._dem_path or self._map_selection.canvas is None or not data['available']:
            return None
        from qgis.core import QgsCsException

        try:
            point = self._map_selection.point_at(pos, self.analysis.crs_wkt)
        except (RuntimeError, ValueError, QgsCsException):
            return None
        xy = point.x(), point.y()
        elevation = self.qgis_elevation_at(xy, dataset=dataset)
        if elevation is None:
            return None
        index, selection = self._selection_at_elevation(elevation, data)
        return index, selection, xy

    def qgis_elevation_at(self, point, *, dataset=None):
        """Return the physical MDT elevation at a point in the basin's CRS."""
        if point is None or self.analysis is None or not self._dem_path:
            return None
        from qgis.core import QgsCsException, QgsGeometry, QgsPointXY
        from .hypsometric_selection import sample_dem_elevation

        try:
            x, y = point
            basin = QgsGeometry()
            basin.fromWkb(bytes(self.analysis.geometry_wkb))
            if not basin.intersects(QgsGeometry.fromPointXY(QgsPointXY(x, y))):
                return None
            return sample_dem_elevation(self._dem_path, x, y, self.analysis.crs_wkt, dataset=dataset)
        except (OSError, RuntimeError, TypeError, ValueError, QgsCsException):
            return None

    def set_viewer_hypsometry(self, elevation, *, pin=False, point=None):
        return self._set_hypsometry_from(elevation, 'viewer', pin=pin, point=point)

    def set_qgis_hypsometry(self, elevation, *, pin=False, point=None):
        return self._set_hypsometry_from(elevation, 'qgis', pin=pin, point=point)

    def _set_hypsometry_from(self, elevation, source, *, pin, point):
        if self._hover is None:
            return False
        elevation = _finite(elevation)
        data = self.plot_data()
        if elevation is None or not data['available']:
            self._hover.clear(source)
            return False
        index, selection = self._selection_at_elevation(elevation, data)
        if pin:
            self._hover.clear()
            self._hover.active = True
            if point is not None or self._selected_elevation_fraction() != selection:
                self.select_quantile(index, map_point=point, elevation_and_fraction=selection)
        else:
            self._hover.schedule(source, selection)
        return True

    @staticmethod
    def _selection_at_elevation(elevation, data):
        if data['outlet_reference']:
            elevation = max(elevation, data['zmin_m'])
        heights = [-value for value in data['elevations']]
        fractions = data['fractions']
        left = bisect_left(heights, -elevation)
        if left < len(heights) and heights[left] == -elevation:
            # At the start of a plateau the area excludes cells at the same elevation.
            index, fraction = left, fractions[left]
        elif left == 0 or left == len(heights):
            index = min(left, len(heights) - 1)
            fraction = fractions[index]
        else:
            weight = (-elevation - heights[left - 1]) / (heights[left] - heights[left - 1])
            fraction = fractions[left - 1] + weight * (fractions[left] - fractions[left - 1])
            index = left - 1 if weight <= .5 else left
        return index, (elevation, fraction)

    def select_quantile(self, index, *, map_point=None, elevation_and_fraction=None):
        if self._hover is not None and not self._hover.active:
            return
        data = self.plot_data()
        if not data['available'] or not 0 <= index < len(data['x']):
            return
        self._cancel_selection()
        self._selection_from_curve = self._course_profile is not None and map_point is None
        self._set_elevation_selection(int(index), elevation_and_fraction)
        self.sync_course_selection()
        if map_point is not None:
            self._map_selection.set_point(map_point, self.analysis.crs_wkt)
        self.canvas.update()
        if self.selection_label is not None:
            self.selection_label.show()
        if self._iface is None or not self._dem_path or not Path(self._dem_path).is_file():
            self._selection_feedback('MDT no disponible para señalar celdas.')
            return
        from .hypsometric_selection import AltitudeSelectionTask
        upper = self.selected_elevation_m()
        lower = -math.inf
        task = AltitudeSelectionTask(
            self._selection_generation, self._dem_path,
            self.analysis.geometry_wkb, self.analysis.crs_wkt,
            lower, upper, self._selection_finished,
            find_anchor=(map_point is None and self._map_selection.canvas is not None
                         and self._course_station is None))
        self._selection_task = task
        self._selection_feedback('Localizando todas las celdas bajo esta cota…')
        from qgis.core import QgsApplication
        QgsApplication.taskManager().addTask(task)

    def _selection_finished(self, task, success):
        path = (task.result or {}).get('path')
        if task is not self._selection_task or task.generation != self._selection_generation:
            if path and not getattr(task, 'preserve_generated_files', False):
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass
            return
        self._selection_task = None
        if not success:
            self._selection_feedback('No se han podido señalar las celdas: ' +
                                     (task.error or 'Cálculo cancelado.'))
            return
        anchor = task.result.get('anchor')
        if anchor is not None and not (self._selection_from_curve and self._course_station is not None):
            self._map_selection.set_point(anchor, task.result['anchor_crs_wkt'])
        count = task.result.get('count', 0)
        if count <= 0:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
            self._selection_feedback('No hay celdas bajo esta cota.')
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
                        1, QColor(HYPSOMETRY_HIGHLIGHT_COLOR), 'Celdas bajo la altitud seleccionada')]))
            qlayer.renderer().setOpacity(1.0 - self.opacity_slider.value() / 100.0)
            qlayer.setCustomProperty(HYPSOMETRIC_SELECTION_OWNER, 'true')
            if not self._add_map_overlay(qlayer, below_layer_id=self._point_overlay_anchor()):
                raise ValueError('QGIS no ha podido mostrar las celdas resaltadas en el mapa.')
            # Project insertion emits synchronous signals. A reset or a new
            # selection during those signals must win over the old callback.
            if task.generation != self._selection_generation:
                from qgis.core import QgsProject
                _remove_map_overlay(QgsProject.instance(), qlayer.id())
                return
            self._selection_layer = qlayer
            self._selection_path = path
            if self._hover is not None:
                self._hover.hide_fixed_layer()
            self._selection_feedback(f'{count} celdas resaltadas en QGIS.')
        except (RuntimeError, ValueError) as error:
            self._selection_feedback('Error de visualización: ' + str(error))
        finally:
            if self._selection_path != path and path:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass

    def _set_selection_opacity(self, value):
        self.opacity_slider.setToolTip(
            f'Transparencia de las celdas: {value} % (derecha = 100 %)')
        if self._hover is not None:
            self._hover.set_opacity(value)
        layer = self._selection_layer
        if layer is not None:
            try:
                layer.renderer().setOpacity(1.0 - value / 100.0)
                layer.triggerRepaint()
            except RuntimeError:
                pass

    def _remove_layer(self, *, preserve_generated_files=False):
        layer, self._selection_layer = self._selection_layer, None
        if layer is not None:
            from qgis.core import QgsProject
            try:
                _remove_map_overlay(QgsProject.instance(), layer.id())
            except RuntimeError:
                pass
        path, self._selection_path = self._selection_path, None
        if path and not preserve_generated_files:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass

    def _cancel_selection(self, *, preserve_generated_files=False):
        if self._hover is not None:
            self._hover.clear()
        self._selection_generation += 1
        task, self._selection_task = self._selection_task, None
        if task is not None:
            if preserve_generated_files:
                task.preserve_generated_files = True
            try:
                task.cancel()
            except RuntimeError:
                pass  # QGIS may already have released the underlying task.
        self._remove_layer(preserve_generated_files=preserve_generated_files)
        self._map_selection.clear()
        if self._selection_from_curve:
            self._course_profile.clear_selection()
        self._selection_from_curve = False
        self._course_station = None

    def _refresh(self, *unused):
        data = self.plot_data()
        if self._free_basin:
            self._hover.clear('curve')
            self._hover.clear('map')
            self.canvas.place_chart_button()
        else:
            self.export.set_available(data['available'])
        self.hi_label.setText(_title(data['hi'], data['approximate']))
        self.status_label.setText('' if data['available'] else data['reason'])
        if self.selection_label is not None and self._selected_index is not None:
            self.selection_label.setText(self._selection_summary())
        self.canvas.update()

    def hideEvent(self, event):
        if self._hover is not None:
            self._interval_hovered = self._interval_hover_source = None
            self._hover.clear()
            self._band_hover.clear()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._interval_pinned is not None:
            self._update_interval()

    def changeEvent(self, event):
        if event.type() == QEvent.EnabledChange and self._hover is not None:
            if not self.isEnabled():
                self._interval_hovered = self._interval_hover_source = None
                self._hover.clear()
                self._band_hover.clear()
            elif self._interval_pinned is not None:
                self._update_interval()
        super().changeEvent(event)

    def closeEvent(self, event):
        self.dispose()
        super().closeEvent(event)

    def dispose(self, *, preserve_generated_files=False):
        self._cancel_distribution()
        self.clear_viewer_altitude_selection()
        if self._band_hover is not None:
            self._band_hover.reset()
        if self._hover is not None:
            self._hover.reset()
        self._cancel_selection(preserve_generated_files=preserve_generated_files)
        self.clear_contours()
        self._map_selection.unbind()
