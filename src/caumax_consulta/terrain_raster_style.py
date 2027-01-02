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
_HILLSHADE = ('#121212', '#494949', '#808080', '#b6b6b6', '#ededed')

# Stops follow increasing values. For categories they follow the original
# D8 / geomorphon codes, including classes absent from the current basin.
_AMBER = ('amber', 'Ámbar y granate', ('#fff5ce', '#fed477', '#fc914b', '#d63d32', '#791333'))
_PURPLE = ('purple', 'Violetas', ('#f5f0f8', '#d1cde7', '#9d9ac8', '#7163a7', '#412678'))
_GREYS = ('greys', 'Grises', ('#f4f4f4', '#c7c7c7', '#929292', '#595959', '#242424'))
_PALETTES = {
    'slope': (
        ('default', 'Verde a rojo', _SLOPE),
        ('cool_warm', 'Azul a naranja', ('#204e86', '#4b99bb', '#e7dc92', '#ef9b43', '#ad401e')),
        ('viridis', 'Violeta a amarillo', ('#440154', '#3b528b', '#21918c', '#5ec962', '#fde725')),
        _AMBER, _GREYS,
    ),
    'tri': (
        ('default', 'Verde a petróleo', _TRI),
        ('forest', 'Verdes', ('#eef6d9', '#bedf9b', '#75bc73', '#2e8a61', '#114e3d')),
        _AMBER, _PURPLE, _GREYS,
    ),
    'accumulation': (
        ('default', 'Azules', _ACCUMULATION),
        ('lagoon', 'Turquesas', ('#e9f8ee', '#a8e3d7', '#57bfbf', '#168790', '#044b59')),
        ('delta', 'Verde a azul', ('#f7fcd8', '#bcdfba', '#66c4be', '#328cbd', '#243e87')),
        _PURPLE, _GREYS,
    ),
    'tpi': (
        ('default', 'Azul y teja', _TPI),
        ('green_purple', 'Verde y violeta', ('#14633e', '#93cd92', '#f7f7f7', '#c3a7d7', '#762a83')),
        ('teal_brown', 'Turquesa y ocre', ('#01665e', '#80cdc1', '#f5f5f5', '#dfc27d', '#8c510a')),
        ('purple_orange', 'Violeta y naranja', ('#542788', '#b2abd2', '#f7f7f7', '#fdb863', '#b35806')),
        ('blue_red', 'Azul y rojo', ('#17467d', '#8abeda', '#fafafa', '#eb9780', '#9c1b33')),
    ),
    'hillshade': (
        ('default', 'Grises', _HILLSHADE),
        ('sepia', 'Sepia', ('#281e17', '#675344', '#a68d70', '#d6c5a5', '#faf4e0')),
        ('slate', 'Pizarra', ('#101f2f', '#405467', '#73879a', '#b4c6cf', '#eff6fa')),
        ('sage', 'Salvia', ('#182520', '#465951', '#7c9284', '#b4c8b3', '#f3f5e9')),
        ('graphite', 'Grafito', ('#161522', '#414059', '#7b788e', '#bbb7c4', '#f4f1ef')),
    ),
    'direction': (
        ('default', 'Rosa de los vientos', _DIRECTION),
        ('compass', 'Brújula', ('#969696', '#f2901d', '#c93c32', '#ae3379', '#6840a5',
                               '#2755ab', '#188da9', '#279851', '#a5b421')),
        ('pastel', 'Tonos pastel', ('#bababa', '#f48e8d', '#ffc377', '#e3d873', '#a2d579',
                                   '#6cd1b9', '#82b5e3', '#ab99dc', '#e4a0ce')),
        ('deep', 'Tonos oscuros', ('#858585', '#912e27', '#bd5b12', '#b4940b', '#498526',
                                  '#007363', '#194b85', '#623694', '#932860')),
        ('contrast', 'Alto contraste', ('#999999', '#0072b2', '#e69f00', '#009e73', '#cc79a7',
                                       '#332288', '#e6d333', '#a63b16', '#56b4e9')),
    ),
    'geomorphons': (
        ('default', 'Formas del relieve', LANDFORM_COLORS),
        ('clay_water', 'Arcilla y agua', ('#e9dfc1', '#852b30', '#bd4431', '#eb793e', '#f7b762',
                                         '#aaba77', '#63bcb3', '#448ea6', '#285c94', '#282159')),
        ('forest', 'Tierra y bosque', ('#e3dda9', '#683c2b', '#ab6033', '#dd9558', '#f4c968',
                                      '#a9c45d', '#639948', '#297b59', '#137376', '#164763')),
        ('violet', 'Violeta y turquesa', ('#d4d7dd', '#63216e', '#975199', '#cf78ad', '#e6aac8',
                                         '#ddcb7c', '#85d0bd', '#3db4ac', '#117e84', '#12455c')),
        ('contrast', 'Alto contraste', ('#bbbbbb', '#a50026', '#e76c00', '#efd132', '#ad62a3',
                                       '#67aa38', '#1d9587', '#59b8de', '#135b9f', '#40226c')),
    ),
}


def _contrast_stops(stops):
    """Increase endpoint contrast before interpolation so adjacent bins stay distinct."""
    first, last = (QColor(color).getRgb()[:3] for color in (stops[0], stops[-1]))
    limited = any(1.5 * abs(a - b) > 255 for a, b in zip(first, last))

    def channel(a, b):
        if a == b:
            return a, b
        if limited:
            # Use half the remaining gamut in all channels together. Clipping
            # them independently would bleach light classes and shift dark hues.
            low, high = round(min(a, b) / 2), round((255 + max(a, b)) / 2)
        else:
            # Preserve the midpoint where possible. Shift the pair together
            # if one end reaches the edge of sRGB before the other.
            span = round(1.5 * abs(a - b))
            low = max(0, min(255 - span, round((a + b - span) / 2)))
            high = low + span
        return (low, high) if a < b else (high, low)

    left, right = zip(*(channel(a, b) for a, b in zip(first, last)))
    return (QColor(*left).name(), *stops[1:-1], QColor(*right).name())


_INTERACTIVE_RAMPS = {
    key: tuple((code, title, _contrast_stops(stops)) for code, title, stops in _PALETTES[key])
    for key in ('slope', 'tri', 'tpi', 'accumulation')
}


def raster_palettes(key):
    """Return the same swatches for the menu, provisional layer and final distribution."""
    if key in _INTERACTIVE_RAMPS:
        return _INTERACTIVE_RAMPS[key]
    return _PALETTES.get('tpi' if key in _SIGNED else key, ())


def _stops(key, palette):
    options = raster_palettes(key)
    if not options:
        return _TRI
    return next((colors for name, _, colors in options if name == palette), options[0][2])


def category_palette(key, *, palette=None):
    """Return original category codes, descriptions and palette colors by product."""
    if key == 'direction':
        return tuple((code, label, color)
                     for (code, label), color in zip(FLOW_DIRECTIONS.items(), _stops(key, palette), strict=True))
    if key == 'geomorphons':
        return tuple((code, label, color)
                     for (code, label), color in zip(enumerate(LANDFORMS, 1), _stops(key, palette), strict=True))
    return ()


def provisional_raster_gradient(key, low, high, maximum, *, unit='', palette=None):
    """Cover native values before the selected raster's classes are available."""
    if key == 'slope':
        return slope_gradient(maximum, unit=unit or '%', palette=palette)
    stops = _stops(key, palette)
    if key in _SIGNED:
        limit = max(1e-10, abs(low), abs(high), abs(maximum))
        return tuple(zip((-limit, -limit * .25, 0., limit * .25, limit), stops))
    if key == 'tri':
        limit = max(1e-10, maximum)
        return tuple((limit * (index / 4.) ** 2, color) for index, color in enumerate(stops))
    if key == 'accumulation':
        limit = max(2., maximum)
        return tuple((limit ** (index / 4.), color) for index, color in enumerate(stops))
    if key == 'hillshade' and stops != _HILLSHADE:
        return tuple((255. * index / (len(stops) - 1), color) for index, color in enumerate(stops))
    return ()


def slope_gradient(maximum, *, unit='%', palette=None):
    """Spread slope colors over equally spaced angles in either native unit."""
    maximum = float(maximum)
    if not math.isfinite(maximum) or maximum <= 0.:
        maximum = 1.
    stops = _stops('slope', palette)
    last = len(stops) - 1
    fractions = [index / last for index in range(1, last)]
    if unit == '%':
        angle = math.atan(maximum / 100.)
        interior = [100. * math.tan(angle * fraction) for fraction in fractions]
    else:
        interior = [maximum * fraction for fraction in fractions]
    values = (0., *interior, maximum)
    if any(low >= high for low, high in zip(values, values[1:])):
        return (0., stops[0]), (maximum, stops[-1])
    return tuple(zip(values, stops))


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


def raster_class_colors(key, rows, *, unit='', palette=None):
    """Supply one exact QColor per observed code or interval."""
    if not rows:
        return ()
    categories = category_palette(key, palette=palette)
    if categories:
        colors = {code: QColor(color) for code, _, color in categories}
        return tuple(colors[row.code] for row in rows)

    stops = _stops(key, palette)
    centers = [(float(row.low) + float(row.high)) / 2. for row in rows]
    if key == 'slope':
        # A steep percent outlier is less dominant on the angular scale.
        values = [math.atan(center / 100.) for center in centers] if unit in ('', '%') else centers
        return _interpolate(stops, _sequential_positions(values))
    if key in _SIGNED:
        limit = max(abs(centers[0]), abs(centers[-1]))
        positions = [(.5 + .5 * math.copysign(math.sqrt(abs(center) / limit), center)
                      if limit else .5) for center in centers]
        return _interpolate(stops, positions)
    if key == 'accumulation':
        values = [math.log(max(1., center)) for center in centers]
        return _interpolate(stops, _sequential_positions(values))
    if key == 'hillshade':
        if stops != _HILLSHADE:
            return _interpolate(stops, [max(0., min(255., center)) / 255. for center in centers])
        # Leave luminance headroom so the highlight stays visible at both extremes.
        levels = [round(18. + 219. * max(0., min(255., center)) / 255.) for center in centers]
        return tuple(QColor(level, level, level) for level in levels)
    values = [math.sqrt(max(0., center)) for center in centers]
    return _interpolate(stops, _sequential_positions(values))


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
