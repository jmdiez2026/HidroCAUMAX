"""Bounded, faithful geographic raster previews for the QGIS consultation PDF.

Reads a bounded sample of the clipped GeoTIFF for drawing and uses the same
physical scale as QGIS. NoData has a separate hatch. The exact numerical
values and CRS remain in the GeoTIFF referenced in the PDF.
"""
import math
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QBuffer, QIODevice, QRectF, Qt
from qgis.PyQt.QtGui import (QBrush, QColor, QImage, QLinearGradient,
                             QPainter, QPen)
from qgis.core import QgsRasterLayer

from .po_style import RAMP_DEFAULTS, _palette, color_scale_labels, raster_color_scale

_MAX_WIDTH = 760
_MAX_HEIGHT = 375


def _interpolate_rgb(values, valid, hex_colors, lower, upper):
    """Produce RGB pixels without modifying any raster or inventing NoData."""
    positions = np.linspace(0., 1., len(hex_colors))
    colors = np.array([[QColor(color).red(), QColor(color).green(),
                        QColor(color).blue()] for color in hex_colors], dtype=float)
    rgb = np.zeros((*values.shape, 3), dtype=np.uint8)
    if np.any(valid):
        # Uniform P₀/Pd-T has one central color, never a misleading extreme.
        if upper <= lower:
            scaled = np.full(int(np.count_nonzero(valid)), 0.5, dtype=float)
        else:
            selected = np.clip(values[valid], lower, upper)
            if lower < 0. < upper:
                # Normalize first in case the difference of two finite
                # endpoints cannot be represented as a float.
                factor = max(abs(lower), upper)
                scaled = (selected / factor - lower / factor) / (upper / factor - lower / factor)
            else:
                scaled = (selected - lower) / (upper - lower)
        for channel in range(3):
            rgb[..., channel][valid] = np.rint(np.interp(
                scaled, positions, colors[:, channel])).astype(np.uint8)
    return rgb


def _nodata_hatch(painter, rectangle):
    painter.fillRect(rectangle, QColor('#F0F1F1'))
    painter.fillRect(rectangle, QBrush(QColor('#A5ADB1'), Qt.BDiagPattern))


def render_clip_map(path, *, key=None, kind='po', max_width=_MAX_WIDTH,
                    max_height=_MAX_HEIGHT, limits=None):
    """Render a bounded PNG and actual values metadata for a clip raster.

    Return a dict with png/min/max/CRS/data fraction. Using an explicitly
    bounded GDAL read avoids loading the entire high-resolution D8 raster.
    """
    palette = _palette(RAMP_DEFAULTS.get(kind) if key is None else key, kind)
    source = Path(path)
    if source.suffix.lower() not in ('.tif', '.tiff') or not source.is_file():
        raise ValueError('El ráster recortado no está disponible para el informe.')
    ds = gdal.Open(str(source), gdal.GA_ReadOnly)
    if ds is None or ds.RasterCount != 1 or ds.RasterXSize < 1 or ds.RasterYSize < 1:
        raise ValueError('El ráster recortado no es válido.')
    factor = min(1., float(max_width) / ds.RasterXSize,
                 float(max_height) / ds.RasterYSize)
    width = max(1, int(round(ds.RasterXSize * factor)))
    height = max(1, int(round(ds.RasterYSize * factor)))
    band = ds.GetRasterBand(1)
    raw_values = np.asarray(band.ReadAsArray(
        buf_xsize=width, buf_ysize=height), dtype=float).reshape((height, width))
    mask_band = band.GetMaskBand()
    if mask_band is not None:
        mask = np.asarray(mask_band.ReadAsArray(
            buf_xsize=width, buf_ysize=height), dtype=np.uint8).reshape((height, width)) != 0
    else:
        mask = np.ones(raw_values.shape, dtype=bool)
    nodata = band.GetNoDataValue()
    valid = np.isfinite(raw_values) & mask
    if nodata is not None and math.isfinite(float(nodata)):
        valid &= raw_values != float(nodata)
    scale, offset = band.GetScale(), band.GetOffset()
    scale = 1. if scale is None else float(scale)
    offset = 0. if offset is None else float(offset)
    with np.errstate(over='ignore', invalid='ignore'):
        values = raw_values * scale + offset
    valid &= np.isfinite(values)
    if not valid.any():
        raise ValueError('El recorte no contiene celdas con valor válido.')
    layer = QgsRasterLayer(str(source), '', 'gdal')
    if not layer.isValid():
        raise ValueError('QGIS no puede calcular la escala del recorte.')
    (low, high), (minimum, maximum) = raster_color_scale(layer, kind, limits)
    labels = color_scale_labels(minimum, maximum)
    rgb = _interpolate_rgb(values, valid, palette, minimum, maximum)
    rgba = np.dstack((rgb, valid.astype(np.uint8) * 255))
    preview = QImage(rgba.tobytes(), width, height, 4 * width, QImage.Format_RGBA8888).copy()
    if preview.isNull():
        raise ValueError('No se puede dibujar el mapa del recorte.')
    canvas = QImage(840, 490, QImage.Format_RGB32)
    canvas.fill(Qt.white)
    painter = QPainter(canvas)
    try:
        slot = QRectF(30, 10, 780, 385)
        ratio = min(slot.width() / width, slot.height() / height)
        w, h = width * ratio, height * ratio
        rectangle = QRectF(slot.center().x() - w / 2,
                           slot.center().y() - h / 2, w, h)
        _nodata_hatch(painter, rectangle)
        painter.drawImage(rectangle, preview)
        painter.setPen(QPen(QColor('#51687A'), 1))
        painter.drawRect(rectangle)
        font = painter.font()
        font.setPixelSize(13)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        left_width = max(105, metrics.horizontalAdvance(labels[0] + ' mm') + 4)
        right_width = max(116, metrics.horizontalAdvance(labels[1] + ' mm') + 4)
        uniform = minimum == maximum
        legend_left = 27 + left_width
        legend_right = 823 - right_width
        legend = (QRectF(330, 417, 30, 18) if uniform else
                  QRectF(legend_left, 417, legend_right - legend_left, 18))
        if uniform:
            painter.fillRect(legend, QColor(palette[len(palette) // 2]))
        else:
            gradient = QLinearGradient(0, 0, 1, 0)
            gradient.setCoordinateMode(QLinearGradient.ObjectBoundingMode)
            for index, color in enumerate(palette):
                gradient.setColorAt(index / (len(palette) - 1), QColor(color))
            painter.fillRect(legend, QBrush(gradient))
        painter.setPen(QPen(QColor('#4A6679'), 1))
        painter.drawRect(legend)
        painter.setPen(QColor('#223949'))
        if uniform:
            painter.drawText(QRectF(369, 412, 300, 28), Qt.AlignLeft | Qt.AlignVCenter,
                             labels[0] + ' mm')
        else:
            painter.drawText(QRectF(22, 412, left_width, 28), Qt.AlignRight | Qt.AlignVCenter,
                             labels[0] + ' mm')
            painter.drawText(QRectF(legend_right + 6, 412, right_width, 28), Qt.AlignLeft | Qt.AlignVCenter,
                             labels[1] + ' mm')
        nodata_swatch = QRectF(330, 451, 30, 18)
        _nodata_hatch(painter, nodata_swatch)
        painter.setPen(QPen(QColor('#4A6679'), 1))
        painter.drawRect(nodata_swatch)
        painter.setPen(QColor('#223949'))
        painter.drawText(QRectF(369, 446, 300, 28), Qt.AlignLeft | Qt.AlignVCenter,
                         'Sin datos (NoData)')
    finally:
        painter.end()
    buffer = QBuffer()
    if not buffer.open(QIODevice.WriteOnly) or not canvas.save(buffer, 'PNG'):
        raise OSError('No se ha podido generar la imagen cartográfica del recorte.')
    return {'png': bytes(buffer.data()), 'min': low, 'max': high,
            'display_min': minimum, 'display_max': maximum,
            'fraction_valid': float(np.count_nonzero(valid) / valid.size),
            'crs': ds.GetProjectionRef(), 'width': ds.RasterXSize,
            'height': ds.RasterYSize, 'palette': key}
