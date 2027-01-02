"""Drape the complete native terrain raster and draw its palette."""

import math

import numpy as np
from qgis.PyQt.QtCore import QRectF
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsColorRampShader, QgsPalettedRasterRenderer, QgsRectangle,
                       QgsSingleBandGrayRenderer, QgsSingleBandPseudoColorRenderer)

from .morphology_charts import draw_vertical_classes, draw_vertical_ramp, fmt
from .terrain_raster_style import RASTER_STYLE_REVISION


RASTER_MODE = 'Ráster de morfología y drenaje'


def raster_style_key(layer):
    renderer = layer.renderer()
    if renderer is None:
        return None
    revision = layer.customProperty(RASTER_STYLE_REVISION, 0)
    return layer.id(), renderer.opacity(), revision


def legend_colors(renderer):
    """Return palette classes or ordered gradient stops in the renderer's units."""
    if isinstance(renderer, QgsPalettedRasterRenderer):
        return True, tuple((item.value, item.color, item.label) for item in renderer.classes())
    if isinstance(renderer, QgsSingleBandPseudoColorRenderer):
        shader = renderer.shader()
        ramp = shader.rasterShaderFunction() if shader is not None else None
        if ramp is not None:
            discrete = ramp.colorRampType() == QgsColorRampShader.Discrete
            return False, tuple((item.value, item.color, item.label)
                                for item in ramp.colorRampItemList()
                                if np.isfinite(item.value) and (not discrete or item.color.alpha()))
    if isinstance(renderer, QgsSingleBandGrayRenderer):
        contrast = renderer.contrastEnhancement()
        low, high = ((contrast.minimumValue(), contrast.maximumValue()) if contrast is not None
                     else (0., 255.))
        if not (np.isfinite(low) and np.isfinite(high)):
            low, high = 0., 255.
        return False, ((low, QColor('black'), ''), (high, QColor('white'), ''))
    return False, ()


def raster_category_label(value, name):
    code = fmt(value)
    if not name:
        return code
    return name if name == code or name.startswith(f'{code} · ') else f'{code} · {name}'


def draw_raster_legend(painter, box, raster):
    if raster is None:
        return None
    title = str(raster.get('title') or '')
    unit = str(raster.get('unit') or '')
    renderer = raster['layer'].renderer()
    categorical, stops = legend_colors(renderer)
    if categorical or not stops:
        entries = tuple((raster_category_label(value, name), color) for value, color, name in stops)
        return draw_vertical_classes(painter, box, entries, title=title)

    discrete = (isinstance(renderer, QgsSingleBandPseudoColorRenderer)
                and renderer.shader().rasterShaderFunction().colorRampType() == QgsColorRampShader.Discrete)
    if discrete:
        low, high = renderer.classificationMin(), renderer.classificationMax()
    else:
        low, high = stops[0][0], stops[-1][0]
    upper_label = f'{fmt(high)} {unit}'.rstrip()
    if high <= low:
        return draw_vertical_ramp(painter, box, [stops[-1][1]], '', upper_label, title=title)

    colors = [color for _, color, _ in stops]
    if discrete:
        edges = [min(1., max(0., (math.nextafter(edge, math.inf)-low)/(high-low)))
                 for edge, _, _ in stops[:-1]]
        positions = [0., *edges, 1.]
    else:
        positions = [(value-low)/(high-low) for value, _, _ in stops]
    return draw_vertical_ramp(painter, box, colors, fmt(low), upper_label, title=title,
                              positions=positions, interpolate=not discrete)


def selection_mask(values, selection):
    lower, upper, include_upper = selection
    upper_match = values <= upper if include_upper else values < upper
    return (values >= lower) & upper_match


class RasterDrape:
    def __init__(self):
        self._color = None

    def paint(self, painter, target, extent, layer, *, opacity=1.):
        if target.isEmpty() or opacity <= 0.:
            return
        renderer = layer.renderer()
        if renderer is None:
            return
        # Use the layer's complete palette rather than the map canvas's temporary style override.
        width = min(2048, max(2, round(target.width())))
        height = min(2048, max(2, round(target.height())))
        key = raster_style_key(layer), extent, width, height
        if self._color is None or self._color[0] != key:
            block = renderer.block(1, QgsRectangle(*extent), width, height)
            image = None
            if block is not None and not block.isEmpty():
                image = block.image().copy()
            self._color = key, image
        image = self._color[1]
        if image is not None and not image.isNull():
            painter.save()
            painter.setOpacity(opacity)
            painter.drawImage(QRectF(target), image)
            painter.restore()
