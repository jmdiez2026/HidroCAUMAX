"""Responsive Qci/T graphics with integer ticks and measured label margins."""
import math
from qgis.PyQt.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QApplication


_RAIN_LEGEND = (('cedex', 'Pd-CEDEX', '#147EB5'), ('external', 'Pd-Externo', '#B22263'))


def _rainfall_legend(state, width, metrics, line, *, show_cedex_legend, right=False):
    """Share the exact measured click targets between the plot and its painter."""
    entries = [(key, name, color, metrics.horizontalAdvance(name) + 32)
               for key, name, color in _RAIN_LEGEND
               if state.get(key) and (key != 'cedex' or show_cedex_legend)]
    if not entries:
        return ()
    if right:
        length = max(entry[3] for entry in entries)
        left = width - length - 8
        return tuple((QRectF(left, line + 12 + row * (line + 11), length, line + 8),
                      key, name, color, key not in state.get('hidden_series', ()))
                     for row, (key, name, color, _) in enumerate(entries))
    gap = 10
    left = (width - sum(entry[3] for entry in entries) - gap * (len(entries) - 1)) / 2
    result = []
    for key, name, color, length in entries:
        result.append((QRectF(left, 1, length, line + 8), key, name, color,
                       key not in state.get('hidden_series', ())))
        left += length + gap
    return tuple(result)


def _diamond(painter, center, size):
    painter.drawPolygon(QPolygonF([center + QPointF(dx, dy)
                                   for dx, dy in ((0, -size), (size, 0), (0, size), (-size, 0))]))


def _draw_rainfall_legend(painter, layout, hovered):
    for box, key, label, color, shown in layout['legend_items']:
        if key == hovered:
            painter.setBrush(QColor('#E6F2F9'))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(box, 3, 3)
        ink = QColor(color if shown else '#96A0A8')
        origin = QPointF(box.left() + 13, box.center().y())
        painter.setBrush(ink if shown else Qt.NoBrush)
        painter.setPen(QPen(ink, 1.6))
        if key == 'external':
            _diamond(painter, origin, 5)
        else:
            painter.drawLine(origin - QPointF(10, 0), origin + QPointF(10, 0))
            painter.drawEllipse(origin, 3.5, 3.5)
        painter.setPen(QColor('#233F52') if shown else ink)
        painter.drawText(box.adjusted(28, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, label)


def integer_log_ticks(low, high, count=12):
    first, last = math.ceil(low), math.floor(high)
    if first > last:
        return []
    values = {first, last} | {value for value in (2, 5, 10, 25, 100, 500) if first <= value <= last}
    while len(values) < count:
        ordered = sorted(values)
        gaps = sorted(((math.log(b / a), a, b) for a, b in zip(ordered, ordered[1:])
                       if b - a > 1), reverse=True)
        if not gaps:
            break
        _, a, b = gaps[0]
        values.add(min(b - 1, max(a + 1, round(math.sqrt(a * b)))))
    return sorted(values)


def geometry(state, known, forward, inverse, width, height, font_family=None, *,
             fit_height=False, period_bounds=None, responsive_pair=False, show_cedex_legend=True,
             forward_only=False):
    width = max(240 if responsive_pair else 320, int(width))
    font = QFont(font_family or QApplication.font().family())
    font.setPixelSize(max(8 if width < 340 else 9, min(18, round(width / 58))) if responsive_pair else
                      round(max(10, min(18, int(width / 65))) * 1.10))
    metrics = QFontMetricsF(font)
    line = math.ceil(metrics.height())
    rain = state.get('rainfall_series')
    legend_items = ()
    if rain:
        hidden = rain.get('hidden_series', ())
        known = [pair for key, _, _ in _RAIN_LEGEND if key not in hidden for pair in rain.get(key, ())]
        legend_items = _rainfall_legend(rain, width, metrics, line,
                                       show_cedex_legend=show_cedex_legend, right=forward_only)
    if period_bounds is None:
        # Keep Qci graph behavior unchanged, including user extrapolations.
        periods = [period for period, _ in known] or [2., 500.]
        if forward['flow'] is not None:
            periods.append(state['input_period'])
        periods += [item['period'] for item in inverse['solutions'] if item['period'] <= 1e9]
        periods += [item[key] for item in inverse['intervals'] for key in ('min_period', 'max_period')
                    if item[key] is not None and 1 < item[key] <= 1e9]
        tmin, tmax = min(periods), max(periods)
        if tmin == tmax:
            tmin, tmax = max(1.001, tmin * .8), tmax * 1.2
        flows = [value for _, value in known]
        if forward['flow'] is not None:
            flows.append(forward['flow'])
        if inverse['solutions'] or inverse['intervals']:
            flows.append(state['input_flow'])
    else:
        # Pd-T reciprocal graphs depict only the same official T=2..500 quantiles.
        # Extrapolated queries do not expand either period axis or Pd scale.
        tmin, tmax = map(float, period_bounds)
        if not (math.isfinite(tmin) and math.isfinite(tmax) and 1 < tmin < tmax):
            raise ValueError('Límites del período de retorno no válidos.')
        flows = [value for period, value in known if tmin <= period <= tmax]
    raw_max = max(flows or [1.])
    raw_max = raw_max * 1.12 if raw_max > 0 else 1.
    step = max(1, math.ceil(raw_max / 9))
    qmax = step * 9 if raw_max >= 9 else max(1, math.ceil(raw_max))
    qticks = list(range(0, qmax + 1, step))
    tticks = integer_log_ticks(tmin, tmax)
    log_range = math.log(tmax / tmin)
    fractions = [math.log(value / tmin) / log_range for value in tticks]
    smallest = min((b - a for a, b in zip(fractions, fractions[1:])), default=1.)
    axis_height = (len(qticks) - 1) * (line + 3)
    if not forward_only:
        axis_height = max(axis_height, math.ceil((line + 3) / smallest))
    stacked = width < 580 and not responsive_pair and not forward_only
    rows = 2 if stacked else 1
    top, bottom, gap = line + 12, line * 2 + 12, 14
    legend = line + 10 if legend_items and not forward_only else 0
    # Screen widgets can reduce their established height without rescaling
    # fonts or changing tick values; exported figures retain their minima.
    minimum_axis = line * 2 if fit_height else axis_height
    height = max(int(height), rows * (minimum_axis + top + bottom) + legend + (gap if stacked else 0))
    if forward_only:
        panel_width = legend_items[0][0].left() - 3 if legend_items else width
        panels = [QRectF(0, 0, panel_width, height)]
    elif stacked:
        panels = [QRectF(0, 0, width, (height - legend - gap) / 2),
                  QRectF(0, (height - legend + gap) / 2, width, (height - legend - gap) / 2)]
    else:
        panels = [QRectF(0, 0, (width - gap) / 2, height - legend),
                  QRectF((width + gap) / 2, 0, (width - gap) / 2, height - legend)]
    axes, ticks = [], []
    for index, panel in enumerate(panels):
        panel.translate(0, legend)
        ys = qticks if index == 0 else tticks
        label_width = max((metrics.horizontalAdvance(str(value)) for value in ys), default=10)
        left = line + label_width + 14
        endpoint = metrics.horizontalAdvance(str(round(tmax) if index == 0 else qmax)) / 2 + 6
        rect = QRectF(panel.left() + left, panel.top() + top,
                      panel.width() - left - endpoint, panel.height() - top - bottom)
        axes.append(rect)
        xs = [value for value in (2, 5, 10, 25, 100, 500) if tmin <= value <= tmax] if index == 0 else sorted({round(qmax * i / 4) for i in range(5)})
        if not xs:
            xs = sorted({math.ceil(tmin), math.floor(tmax)})
        positions = [(math.log(value / tmin) / log_range if index == 0 else value / qmax) * rect.width()
                     for value in xs]
        fitted, right_edge = [], -math.inf
        for value, position in zip(xs, positions):
            half = metrics.horizontalAdvance(str(value)) / 2
            if position - half >= right_edge + 5:
                fitted.append(value)
                right_edge = position + half
        if responsive_pair and len(ys) > 1:
            # Keep the end labels and only keep an inner tick if its text fits.
            ys_on_axis = [(value, (value / qmax if index == 0 else
                          math.log(value / tmin) / log_range) * rect.height()) for value in ys]
            last_position = ys_on_axis[-1][1]
            fitted_y, previous = [ys[0]], ys_on_axis[0][1]
            spacing = line + 2
            for value, position in ys_on_axis[1:-1]:
                if position - previous >= spacing and last_position - position >= spacing:
                    fitted_y.append(value)
                    previous = position
            ys = fitted_y + ys[-1:]
        ticks.append((fitted, ys))
    return dict(width=width, height=height, font=font, line=line, panels=panels, axes=axes,
                ticks=ticks, qmax=qmax, tmin=tmin, tmax=tmax, legend=legend,
                legend_items=legend_items, stacked=stacked)



def plot_curve_point(layout, period, flow, panel_index):
    """Location of a Q(T) pair in either reciprocal chart, as drawn by render."""
    rect = layout['axes'][panel_index]
    t = math.log(float(period) / layout['tmin']) / math.log(layout['tmax'] / layout['tmin'])
    q = float(flow) / layout['qmax']
    return QPointF(rect.left() + (t if panel_index == 0 else q) * rect.width(),
                   rect.bottom() - (q if panel_index == 0 else t) * rect.height())


def pick_linked_curve(layout, known, pixel_x, pixel_y, tolerance=12.):
    """Pick only a visible blue curve, never the surrounding empty chart.

    Returns the same (return period, Q/Pd) pair regardless of whether the
    user clicked Q(T) or its reciprocal T(Q) panel. Interpolate Q linearly
    with log T, which is exactly how both the plot and Q(T) calculations work.
    """
    if not known:
        return None
    cursor = QPointF(float(pixel_x), float(pixel_y))
    closest = None
    threshold = float(tolerance) ** 2
    for panel_index, axis in enumerate(layout['axes']):
        if not axis.adjusted(-tolerance, -tolerance,
                             tolerance, tolerance).contains(cursor):
            continue
        coords = [plot_curve_point(layout, p, q, panel_index)
                  for p, q in known]
        if len(known) == 1:
            candidates = [(known[0][0], known[0][1],
                           (coords[0].x() - cursor.x()) ** 2
                           + (coords[0].y() - cursor.y()) ** 2)]
        else:
            candidates = []
            for (p1, q1), (p2, q2), a, b in zip(
                    known, known[1:], coords, coords[1:]):
                dx, dy = b.x() - a.x(), b.y() - a.y()
                denominator = dx * dx + dy * dy
                fraction = max(0., min(1., (
                    ((cursor.x() - a.x()) * dx + (cursor.y() - a.y()) * dy)
                    / denominator) if denominator > 0 else 0.))
                px, py = a.x() + dx * fraction, a.y() + dy * fraction
                deviation = (cursor.x() - px) ** 2 + (cursor.y() - py) ** 2
                period = p1 * math.exp(math.log(p2 / p1) * fraction)
                flow = q1 + (q2 - q1) * fraction
                candidates.append((period, flow, deviation))
        for period, flow, distance_sq in candidates:
            if distance_sq <= threshold and (
                    closest is None or distance_sq < closest[2]):
                closest = (period, flow, distance_sq)
    return None if closest is None else closest[:2]


def _draw_linked_selection(painter, layout, selected, quantity, unit):
    """Mark and label the same selected pair on the displayed axes."""
    if selected is None:
        return
    try:
        period, flow = float(selected[0]), float(selected[1])
    except (TypeError, ValueError, IndexError):
        return
    if (not math.isfinite(period) or not math.isfinite(flow)
            or period < layout['tmin'] or period > layout['tmax']
            or flow < 0 or flow > layout['qmax']):
        return
    painter.setRenderHint(QPainter.Antialiasing, True)
    metrics = painter.fontMetrics()
    fmt = lambda value: f'{value:.2f}'.replace('.', ',')
    lines = (f'T: {fmt(period)} años', f'{quantity}: {fmt(flow)} {unit}')
    width = max(metrics.horizontalAdvance(line) for line in lines) + 16
    height = 2 * math.ceil(metrics.height()) + 10
    for index, rect in enumerate(layout['axes']):
        point = plot_curve_point(layout, period, flow, index)
        painter.setPen(QPen(QColor('#DA741D'), 1.3, Qt.DashLine))
        painter.drawLine(QPointF(point.x(), rect.top()), QPointF(point.x(), rect.bottom()))
        painter.drawLine(QPointF(rect.left(), point.y()), QPointF(rect.right(), point.y()))
        painter.setPen(QPen(QColor('#BF6014'), 2))
        painter.setBrush(QColor('#FFAE51'))
        painter.drawEllipse(point, 5, 5)
        # Keep the entire label inside the data frame even on narrow panels.
        box_width = min(float(width), max(1., rect.width() - 6))
        box_height = min(float(height), max(1., rect.height() - 6))
        left = min(rect.right() - box_width - 3,
                   max(rect.left() + 3, point.x() + 11))
        top = min(rect.bottom() - box_height - 3,
                  max(rect.top() + 3, point.y() - box_height - 9))
        box = QRectF(left, top, box_width, box_height)
        painter.setBrush(QColor('#FFFFFF'))
        painter.setPen(QPen(QColor('#C96A19'), 1))
        painter.drawRoundedRect(box, 3, 3)
        painter.setPen(QColor('#243746'))
        for row, text in enumerate(lines):
            painter.drawText(QRectF(left + 7, top + 4 + row * metrics.height(),
                                    max(1., box_width - 14), metrics.height()),
                             Qt.AlignLeft | Qt.AlignVCenter, text)


def render(state, known, forward, inverse, width, height, font_family=None,
           quantity='Qci', unit='m³/s', *, fit_height=False, selected=None, period_bounds=None,
           responsive_pair=False, scale=1, show_cedex_legend=True, forward_only=False,
           hovered_legend=None):
    layout = geometry(state, known, forward, inverse, width, height, font_family,
                      fit_height=fit_height, period_bounds=period_bounds, responsive_pair=responsive_pair,
                      show_cedex_legend=show_cedex_legend, forward_only=forward_only)
    rain = state.get('rainfall_series')
    hidden = rain.get('hidden_series', ()) if rain else ()
    external_queries = state.get('external_queries')
    external = ()
    if rain:
        known = rain['cedex'] if 'cedex' not in hidden else ()
        external = rain['external'] if 'external' not in hidden else ()
    if period_bounds is not None:
        known = [(period, value) for period, value in known
                 if layout['tmin'] <= period <= layout['tmax']]
    width, height, line = layout['width'], layout['height'], layout['line']
    image = QImage(width * scale, height * scale, QImage.Format_RGB32)
    image.fill(QColor('white'))
    painter = QPainter(image)
    painter.scale(scale, scale)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setFont(layout['font'])
    metrics = QFontMetricsF(layout['font'])
    _draw_rainfall_legend(painter, layout, hovered_legend)

    def point(period, flow, index):
        rect = layout['axes'][index]
        t = math.log(period / layout['tmin']) / math.log(layout['tmax'] / layout['tmin'])
        q = flow / layout['qmax']
        return QPointF(rect.left() + (t if index == 0 else q) * rect.width(),
                       rect.bottom() - (q if index == 0 else t) * rect.height())

    for index, (panel, rect, tick_sets) in enumerate(zip(layout['panels'], layout['axes'], layout['ticks'])):
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QColor('#233F52'))
        painter.drawText(QRectF(rect.left(), panel.top() + 2, rect.width(), line + 2),
                         Qt.AlignCenter, f'{quantity} vs. T' if index == 0 else f'T vs. {quantity}')
        for value in tick_sets[1]:
            position = point(layout['tmin'], value, 0).y() if index == 0 else point(value, 0, 1).y()
            painter.setPen(QPen(QColor('#DDE5EA'), 1))
            painter.drawLine(QPointF(rect.left(), position), QPointF(rect.right(), position))
            painter.setPen(QColor('#4B5B65'))
            painter.drawText(QRectF(panel.left() + line + 8, position - line / 2,
                                    rect.left() - panel.left() - line - 13, line),
                             Qt.AlignRight | Qt.AlignVCenter, str(value))
        for value in tick_sets[0]:
            position = point(value, 0, 0).x() if index == 0 else point(layout['tmin'], value, 1).x()
            painter.setPen(QPen(QColor('#DDE5EA'), 1))
            painter.drawLine(QPointF(position, rect.top()), QPointF(position, rect.bottom()))
            painter.setPen(QColor('#4B5B65'))
            text_width = metrics.horizontalAdvance(str(value)) + 4
            painter.drawText(QRectF(position - text_width / 2, rect.bottom() + 3, text_width, line),
                             Qt.AlignCenter, str(value))
        painter.setPen(QPen(QColor('#627B8A'), 1.2))
        painter.drawRect(rect)
        painter.setPen(QPen(QColor('#147EB5'), 2.2))
        if len(known) > 1:
            painter.drawPolyline(QPolygonF([point(period, flow, index) for period, flow in known]))
        painter.setBrush(QColor('#147EB5'))
        for period, flow in known:
            # Keep the CEDEX circle visible behind a coincident external diamond.
            dot = 6 if (period, flow) in external else 4
            painter.drawEllipse(point(period, flow, index), dot, dot)
        if external:
            if external_queries is not None and len(external) > 1:
                painter.setPen(QPen(QColor('#B22263'), 2.2, Qt.DashLine))
                painter.drawPolyline(QPolygonF([point(period, flow, index) for period, flow in external]))
            painter.setBrush(QColor('#B22263'))
            painter.setPen(QPen(QColor('white'), 1.2))
            for period, flow in external:
                _diamond(painter, point(period, flow, index), 6)
        painter.setPen(QColor('#4B5B65'))
        if not known and not external and layout['legend_items']:
            painter.drawText(rect.adjusted(4, 4, -4, -4), Qt.AlignCenter | Qt.TextWordWrap,
                             'Activa una serie en la leyenda.')
        elif len(known) < 2 and not external:
            painter.drawText(rect.adjusted(8, 8, -8, -8), Qt.AlignCenter | Qt.TextWordWrap,
                             'No disponible: se necesitan al menos dos cuantiles.' if not known else
                             'Un cuantil disponible; no hay tramo para interpolar.')
        painter.drawText(QRectF(rect.left(), rect.bottom() + line + 7, rect.width(), line + 2),
                         Qt.AlignCenter, 'T [años] · log' if index == 0 else f'{quantity} [{unit}]')
        painter.save()
        painter.translate(panel.left() + line / 2 + 3, rect.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-rect.height() / 2, -line / 2, rect.height(), line), Qt.AlignCenter,
                         f'{quantity} [{unit}]' if index == 0 else 'T [años] · log')
        painter.restore()

    def draw_queries(estimate, inverse_estimate, mark):
        period, flow = state['input_period'], estimate['flow']
        if flow is not None and layout['tmin'] <= period <= layout['tmax'] and 0 <= flow <= layout['qmax']:
            mark(point(period, flow, 0))
        flow = state['input_flow']
        if forward_only or flow is None or not 0 <= flow <= layout['qmax']:
            return
        for solution in inverse_estimate['solutions']:
            if layout['tmin'] <= solution['period'] <= layout['tmax']:
                mark(point(solution['period'], flow, 1))
        for interval in inverse_estimate['intervals']:
            low = max(layout['tmin'], interval['min_period'])
            high = min(layout['tmax'], interval['max_period'] or layout['tmax'])
            if low <= high:
                painter.drawLine(point(low, flow, 1), point(high, flow, 1))

    if 'cedex' not in hidden:
        painter.setPen(QPen(QColor('#D46E10'), 2.4))
        painter.setBrush(Qt.NoBrush if external else QColor('#F29B38'))
        radius = 8 if external else 6
        draw_queries(forward, inverse, lambda location: painter.drawEllipse(location, radius, radius))
    if external_queries is not None and 'external' not in hidden:
        painter.setPen(QPen(QColor('#B22263'), 2.4))
        painter.setBrush(Qt.NoBrush)
        draw_queries(*external_queries, lambda location: _diamond(painter, location, 8))
    _draw_linked_selection(painter, layout, selected, quantity, unit)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, 'PNG')
    return bytes(buffer.data())
