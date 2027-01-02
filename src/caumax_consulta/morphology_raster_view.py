"""Drape a native QGIS terrain raster, legend, and highlighted cells."""

import math

import numpy as np
from qgis.PyQt.QtCore import QRectF
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.core import (QgsColorRampShader, QgsPalettedRasterRenderer, QgsRectangle,
                       QgsSingleBandGrayRenderer, QgsSingleBandPseudoColorRenderer)

from .morphology_charts import _raster, draw_vertical_classes, draw_vertical_ramp, fmt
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
        selection = raster.get('selection')
        selected = next((index for index, (value, _, _) in enumerate(stops)
                         if selection is not None and value == selection[0]), None)
        return draw_vertical_classes(painter, box, entries, title=title, selected=selected)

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


def native_values(data, extent, u, v):
    """Return original cell values at the visible ground samples, without mixing classes."""
    west, south, east, north = extent
    left, bottom, right, top = data.extent
    height, width = data.values.shape
    x = ((west - left) + u * (east - west)) * (width / (right - left))
    y = ((top - north) + v * (north - south)) * (height / (top - bottom))
    inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    cols = x.clip(0, width - 1).astype(np.int32)
    rows = y.clip(0, height - 1).astype(np.int32)
    return np.where(inside & data.valid[rows, cols], data.values[rows, cols], np.nan)


def selection_mask(values, selection):
    lower, upper, include_upper = selection
    upper_match = values <= upper if include_upper else values < upper
    return (values >= lower) & upper_match


class RasterDrape:
    def __init__(self):
        self._color = self._projected = self._highlight = None

    def paint(self, painter, target, extent, layer, *, opacity=1.):
        if target.isEmpty():
            return
        renderer = layer.renderer()
        if renderer is None:
            return
        # QGIS determines the actual colors, masks, and transparency, just as
        # it does for the corresponding layer in the project canvas.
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

    def projected_highlight(self, mesh, extent, data, selection, color):
        source = mesh, data
        if self._projected is None or any(a is not b for a, b in zip(self._projected[0], source)):
            self._projected = source, native_values(data, extent, *mesh.uv)
            self._highlight = None
        key = selection, color
        if self._highlight is None or self._highlight[0] != key:
            left, top, width, height = mesh.clip
            rows, cols = mesh.dest
            pixels = np.zeros((height, width), np.uint8)
            pixels[rows - top, cols - left] = selection_mask(self._projected[1], selection)
            self._highlight = key, _raster(pixels, [QColor(color)])
        return self._highlight[1]

    def flat_highlight(self, painter, target, data, selection, color, opacity):
        if target.isEmpty():
            return
        width = min(1536, max(2, round(target.width())))
        height = min(1536, max(2, round(target.height())))
        u = (np.arange(width)[None, :] + .5) / width
        v = (np.arange(height)[:, None] + .5) / height
        values = native_values(data, data.extent, u, v)
        mask = selection_mask(values, selection).astype(np.uint8)
        painter.save()
        painter.setOpacity(opacity)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.drawImage(target, _raster(mask, [QColor(color)]))
        painter.restore()
