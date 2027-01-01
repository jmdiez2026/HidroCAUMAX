"""Drape a native QGIS terrain raster, legend, and highlighted cells."""

import math

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QLinearGradient, QPainter
from qgis.core import (QgsColorRampShader, QgsPalettedRasterRenderer, QgsRectangle,
                       QgsSingleBandGrayRenderer, QgsSingleBandPseudoColorRenderer)

from .morphology_charts import _raster, fmt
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


def draw_raster_legend(painter, box, raster):
    if raster is None:
        return
    title = str(raster.get('title') or '')
    unit = str(raster.get('unit') or '')
    layer = raster['layer']
    renderer = layer.renderer()
    categorical, colors = legend_colors(renderer)
    metrics = painter.fontMetrics()
    bounds = box.adjusted(8, 0, -8, 0)
    if not colors:
        painter.drawText(bounds, Qt.AlignLeft | Qt.AlignVCenter,
                         metrics.elidedText(title, Qt.ElideRight, int(bounds.width())))
        return
    if categorical and raster.get('selection') is not None:
        selected = raster['selection'][0]
        label = next((name for value, _, name in colors if value == selected), '')
        if label:
            title = f'{title} · {label}' if title else label
    title_box = QRectF(bounds.left(), bounds.top() + 1, bounds.width(), 14)
    bar = QRectF(bounds.left(), bounds.top() + 16, bounds.width(), 7)
    labels = QRectF(bounds.left(), bar.bottom() + 1, bounds.width(), 15)
    painter.save()
    painter.setRenderHint(painter.Antialiasing, False)
    painter.drawText(title_box, Qt.AlignLeft | Qt.AlignVCenter,
                     metrics.elidedText(title, Qt.ElideRight, int(title_box.width())))
    if categorical:
        _draw_categories(painter, bar, labels, colors)
    elif (isinstance(renderer, QgsSingleBandPseudoColorRenderer)
          and renderer.shader().rasterShaderFunction().colorRampType() == QgsColorRampShader.Discrete):
        low, high = renderer.classificationMin(), renderer.classificationMax()
        if high > low:
            start = bar.left()
            for index, (edge, color, _) in enumerate(colors):
                last = index == len(colors) - 1
                upper = high if last else math.nextafter(edge, math.inf)
                end = bar.left() + bar.width() * (upper - low) / (high - low)
                if last and end <= start:
                    # The last integer class can contain only the exact maximum.
                    start = max(bar.left(), end - 2.)
                painter.fillRect(QRectF(start, bar.top(), end - start + (0. if last else .15), bar.height()),
                                 color)
                start = end
        else:
            painter.fillRect(bar, colors[-1][1])
    else:
        low, high = colors[0][0], colors[-1][0]
        if high > low:
            gradient = QLinearGradient(QPointF(bar.left(), 0), QPointF(bar.right(), 0))
            for value, color, _ in colors:
                gradient.setColorAt((value - low) / (high - low), color)
            painter.fillRect(bar, gradient)
        else:
            painter.fillRect(bar, colors[-1][1])
    if not categorical:
        half_width = int(labels.width() / 2)
        if high > low:
            painter.drawText(labels, Qt.AlignLeft | Qt.AlignVCenter,
                             metrics.elidedText(fmt(low), Qt.ElideRight, half_width))
        painter.drawText(labels, Qt.AlignRight | Qt.AlignVCenter,
                         metrics.elidedText(f'{fmt(high)} {unit}'.rstrip(), Qt.ElideLeft, half_width))
    painter.restore()


def _draw_categories(painter, bar, labels, colors):
    """Keep all swatches and leave room for their first and last readable codes."""
    width = bar.width() / len(colors)
    metrics = painter.fontMetrics()
    codes = []
    for index, (value, color, _) in enumerate(colors):
        x = bar.left() + index * width
        painter.fillRect(QRectF(x, bar.top(), width + .15, bar.height()), color)
        text = fmt(value)
        text_width = metrics.horizontalAdvance(text) + 2
        left = min(max(labels.left(), x + (width - text_width) / 2), labels.right() - text_width)
        codes.append((QRectF(left, labels.top(), text_width, labels.height()), text))
    right_limit = codes[-1][0].left() - 2
    previous_right = labels.left() - 2
    for rect, text in codes[:-1]:
        if rect.left() >= previous_right + 2 and rect.right() <= right_limit:
            painter.drawText(rect, Qt.AlignCenter, text)
            previous_right = rect.right()
    rect, text = codes[-1]
    painter.drawText(rect, Qt.AlignCenter, text)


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

    def flat_highlight(self, painter, target, data, selection, color, opacity, *, emphasize=False):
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
        if emphasize:
            painter.setCompositionMode(QPainter.CompositionMode_HardLight)
        painter.drawImage(target, _raster(mask, [QColor(color)]))
        painter.restore()
