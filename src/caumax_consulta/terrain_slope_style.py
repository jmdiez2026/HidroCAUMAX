"""Use the same slope classes and colors for the chart and the QGIS raster."""

import math

from qgis.PyQt.QtGui import QColor
from qgis.core import QgsColorRampShader, QgsRasterShader, QgsSingleBandPseudoColorRenderer


SLOPE_STYLE_REVISION = 'HidroCAUMAX/slopeStyleRevision'
_STOPS = ('#218f4e', '#79b449', '#e7cc45', '#ef8b3d', '#c83336')


def slope_gradient(maximum, *, unit='%'):
    """Provide provisional gradient stops until native classes are available."""
    maximum = float(maximum)
    if not math.isfinite(maximum) or maximum <= 0.:
        maximum = 1.
    last = len(_STOPS) - 1
    fractions = [index / last for index in range(1, last)]
    if unit == '%':
        angle = math.atan(maximum / 100.)
        interior = [100. * math.tan(angle * fraction) for fraction in fractions]
    else:
        interior = [maximum * fraction for fraction in fractions]
    values = (0., *interior, maximum)
    if any(low >= high for low, high in zip(values, values[1:])):
        return (0., _STOPS[0]), (maximum, _STOPS[-1])
    return tuple(zip(values, _STOPS))


def slope_interval_colors(rows, *, unit='%'):
    """Interpolate green through red over the ordered slope class centers."""
    if not rows:
        return ()
    centers = [(float(row.low) + float(row.high)) / 2. for row in rows]
    if unit == '%':
        # A steep outlier is less dominant on the angular scale. Class bounds
        # stay in the native unit even though color interpolation uses angles.
        centers = [math.atan(center / 100.) for center in centers]
    span = centers[-1] - centers[0]
    palette = [QColor(stop) for stop in _STOPS]
    if span <= 0.:
        return (palette[0],) * len(rows)
    colors = []
    last = len(palette) - 1
    for center in centers:
        position = (center - centers[0]) / span * last
        lower = min(int(position), last - 1)
        fraction = position - lower
        start, end = palette[lower].getRgb()[:3], palette[lower + 1].getRgb()[:3]
        colors.append(QColor(*(round(a + fraction * (b - a)) for a, b in zip(start, end))))
    return tuple(colors)


def apply_slope_style(layer, rows, colors):
    """Classify exactly like the distribution, including its final upper bound."""
    if not rows:
        return
    minimum, maximum = float(rows[0].low), float(rows[-1].high)
    ramp = QgsColorRampShader(minimum, maximum)
    ramp.setColorRampType(QgsColorRampShader.Discrete)
    item = QgsColorRampShader.ColorRampItem
    # QGIS discrete entries own the value at their upper bound. Move each
    # interior bound down one representable value to match the histogram.
    entries = [item(math.nextafter(minimum, -math.inf), QColor(0, 0, 0, 0), '')]
    entries.extend(item(maximum if index == len(rows) - 1 else math.nextafter(row.high, -math.inf),
                        color, row.label)
                   for index, (row, color) in enumerate(zip(rows, colors, strict=True)))
    ramp.setColorRampItemList(entries)
    shader = QgsRasterShader(minimum, maximum)
    shader.setRasterShaderFunction(ramp)
    renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    previous = layer.renderer()
    if previous is not None:
        renderer.copyCommonProperties(previous)
    renderer.setClassificationMin(minimum)
    renderer.setClassificationMax(maximum)
    layer.setRenderer(renderer)
    revision = int(layer.customProperty(SLOPE_STYLE_REVISION, 0))
    layer.setCustomProperty(SLOPE_STYLE_REVISION, revision + 1)
    layer.triggerRepaint()
