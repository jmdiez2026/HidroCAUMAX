"""Shared terrain colors for the distribution and the native QGIS renderer."""

import math

from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsColorRampShader, QgsPalettedRasterRenderer, QgsRasterShader,
                       QgsSingleBandPseudoColorRenderer)

from .terrain_raster_products import FLOW_DIRECTIONS, LANDFORMS, LANDFORM_COLORS


RASTER_STYLE_REVISION = 'HidroCAUMAX/terrainRasterStyleRevision'
_SLOPE = ('#218f4e', '#79b449', '#e7cc45', '#ef8b3d', '#c83336')
_TRI = ('#eff8e4', '#b1dfbe', '#60b9b1', '#258895', '#115268')
_TPI = ('#255d9a', '#8db4d1', '#f8f6ee', '#dcac80', '#b34b2b')
_ACCUMULATION = ('#edf7ff', '#afd9f1', '#5aace0', '#207db9', '#123a78')
_DIRECTION = ('#aaaaaa', '#d43529', '#e78c2e', '#e9c83a', '#5e9f4d', '#178d91',
              '#3f6ea7', '#6957a2', '#b45088')
_SIGNED = {'tpi', 'profile_curvature', 'plan_curvature'}


def category_palette(key):
    """Return original category codes, descriptions and palette colors by product."""
    if key == 'direction':
        return tuple((code, label, color)
                     for (code, label), color in zip(FLOW_DIRECTIONS.items(), _DIRECTION, strict=True))
    if key == 'geomorphons':
        return tuple((code, label, color)
                     for (code, label), color in zip(enumerate(LANDFORMS, 1), LANDFORM_COLORS, strict=True))
    return ()


def provisional_raster_gradient(key, low, high, maximum, *, unit=''):
    """Cover native values before the selected raster's classes are available."""
    if key == 'slope':
        return slope_gradient(maximum, unit=unit or '%')
    if key in _SIGNED:
        limit = max(1e-10, abs(low), abs(high), abs(maximum))
        return tuple(zip((-limit, -limit * .25, 0., limit * .25, limit), _TPI))
    if key == 'tri':
        limit = max(1e-10, maximum)
        return tuple((limit * (index / 4.) ** 2, color) for index, color in enumerate(_TRI))
    if key == 'accumulation':
        limit = max(2., maximum)
        return tuple((limit ** (index / 4.), color) for index, color in enumerate(_ACCUMULATION))
    return ()


def slope_gradient(maximum, *, unit='%'):
    """Spread slope colors over equally spaced angles in either native unit."""
    maximum = float(maximum)
    if not math.isfinite(maximum) or maximum <= 0.:
        maximum = 1.
    last = len(_SLOPE) - 1
    fractions = [index / last for index in range(1, last)]
    if unit == '%':
        angle = math.atan(maximum / 100.)
        interior = [100. * math.tan(angle * fraction) for fraction in fractions]
    else:
        interior = [maximum * fraction for fraction in fractions]
    values = (0., *interior, maximum)
    if any(low >= high for low, high in zip(values, values[1:])):
        return (0., _SLOPE[0]), (maximum, _SLOPE[-1])
    return tuple(zip(values, _SLOPE))


def _interpolate(stops, positions):
    palette = [QColor(stop).getRgb()[:3] for stop in stops]
    last = len(palette) - 1
    colors = []
    for position in positions:
        position *= last
        lower = min(int(position), last - 1)
        fraction = position - lower
        start, end = palette[lower], palette[lower + 1]
        colors.append(QColor(*(round(a + fraction * (b - a)) for a, b in zip(start, end))))
    return tuple(colors)


def _sequential_positions(values):
    lower, upper = values[0], values[-1]
    span = upper - lower
    return [(value - lower) / span if span > 0. else 0. for value in values]


def raster_class_colors(key, rows, *, unit=''):
    """Supply one exact QColor per observed code or interval."""
    if not rows:
        return ()
    categories = category_palette(key)
    if categories:
        colors = {code: QColor(color) for code, _, color in categories}
        return tuple(colors[row.code] for row in rows)

    centers = [(float(row.low) + float(row.high)) / 2. for row in rows]
    if key == 'slope':
        # A steep percent outlier is less dominant on the angular scale.
        values = [math.atan(center / 100.) for center in centers] if unit in ('', '%') else centers
        return _interpolate(_SLOPE, _sequential_positions(values))
    if key in _SIGNED:
        limit = max(abs(centers[0]), abs(centers[-1]))
        positions = [(.5 + .5 * math.copysign(math.sqrt(abs(center) / limit), center)
                      if limit else .5) for center in centers]
        return _interpolate(_TPI, positions)
    if key == 'accumulation':
        values = [math.log(max(1., center)) for center in centers]
        return _interpolate(_ACCUMULATION, _sequential_positions(values))
    if key == 'hillshade':
        # Leave luminance headroom so the highlight stays visible at both extremes.
        levels = [round(18. + 219. * max(0., min(255., center)) / 255.) for center in centers]
        return tuple(QColor(level, level, level) for level in levels)
    values = [math.sqrt(max(0., center)) for center in centers]
    return _interpolate(_TRI, _sequential_positions(values))


def apply_raster_style(layer, rows, colors, *, categorical=False):
    """Render the observed codes or the identical intervals in the distribution."""
    if not rows:
        return
    provider = layer.dataProvider()
    if categorical:
        classes = [QgsPalettedRasterRenderer.Class(row.code, color, row.label)
                   for row, color in zip(rows, colors, strict=True)]
        renderer = QgsPalettedRasterRenderer(provider, 1, classes)
    else:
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
        renderer = QgsSingleBandPseudoColorRenderer(provider, 1, shader)
        renderer.setClassificationMin(minimum)
        renderer.setClassificationMax(maximum)
    previous = layer.renderer()
    if previous is not None:
        renderer.copyCommonProperties(previous)
    layer.setRenderer(renderer)
    revision = int(layer.customProperty(RASTER_STYLE_REVISION, 0))
    layer.setCustomProperty(RASTER_STYLE_REVISION, revision + 1)
    layer.triggerRepaint()
