"""Bounded, faithful geographic raster previews for the QGIS consultation PDF.

Reads only a downsampled subset of the clipped GeoTIFF, never the source
rasters or the full native grid. Nodata is shown in light gray, not converted
to zero. The exact numerical values and CRS remain in the GeoTIFF, which is
referenced in the PDF; this is a visual map, not an embedded GIS dataset.
"""
import math
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QBuffer, QIODevice, QRectF, Qt
from qgis.PyQt.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient,
                             QPainter, QPen)

from .po_style import _palette

_MAX_WIDTH = 760
_MAX_HEIGHT = 375


def _interpolate_rgb(values, valid, hex_colors, lower, upper):
    """Produce RGB pixels without modifying any raster or inventing NoData."""
    positions = np.linspace(0., 1., len(hex_colors))
    colors = np.array([[QColor(color).red(), QColor(color).green(),
                        QColor(color).blue()] for color in hex_colors], dtype=float)
    rgb = np.full((*values.shape, 3), 244, dtype=np.uint8)
    if np.any(valid):
        # Uniform P₀/Pd-T has one central color, never a misleading extreme.
        scaled = (np.full(int(np.count_nonzero(valid)), 0.5, dtype=float)
                  if upper <= lower else
                  np.clip((values[valid] - lower) / (upper - lower), 0., 1.))
        for channel in range(3):
            rgb[..., channel][valid] = np.interp(
                scaled, positions, colors[:, channel]).astype(np.uint8)
    return rgb


def render_clip_map(path, *, key='original', kind='po', max_width=_MAX_WIDTH,
                    max_height=_MAX_HEIGHT):
    """Render a bounded PNG and actual values metadata for a clip raster.

    Return a dict with png/min/max/CRS/data fraction. Using an explicitly
    bounded GDAL read avoids loading the entire high-resolution D8 raster.
    """
    from .po_style import _options
    _options(kind)  # Validate the hydrological variable before processing.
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
    values = np.asarray(band.ReadAsArray(
        buf_xsize=width, buf_ysize=height), dtype=float).reshape((height, width))
    mask_band = band.GetMaskBand()
    if mask_band is not None:
        mask = np.asarray(mask_band.ReadAsArray(
            buf_xsize=width, buf_ysize=height), dtype=np.uint8).reshape((height, width)) != 0
    else:
        mask = np.ones(values.shape, dtype=bool)
    nodata = band.GetNoDataValue()
    valid = np.isfinite(values) & mask
    if nodata is not None and math.isfinite(float(nodata)):
        valid &= values != float(nodata)
    if not valid.any():
        raise ValueError('El recorte no contiene celdas con valor válido.')
    low = float(np.min(values[valid]))
    high = float(np.max(values[valid]))
    # Contrast-oriented preview uses visible range; actual min/max are also
    # stated explicitly for transparency, to avoid clipping in the statistics.
    if kind == 'po':
        minimum = float(np.quantile(values[valid], 0.02))
        maximum = float(np.quantile(values[valid], 0.98))
        if maximum <= minimum:
            minimum, maximum = low, high
    else:
        # QGIS renders Pd-T linearly in millimetres (not in quantile classes).
        minimum, maximum = low, high
    palette = _palette(key, kind)
    rgb = _interpolate_rgb(values, valid, palette, minimum, maximum)
    raw = rgb.tobytes()
    preview = QImage(raw, width, height, 3 * width, QImage.Format_RGB888).copy()
    if preview.isNull():
        raise ValueError('No se puede dibujar el mapa del recorte.')
    canvas = QImage(840, 490, QImage.Format_RGB32)
    canvas.fill(Qt.white)
    painter = QPainter(canvas)
    try:
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        slot = QRectF(30, 10, 780, 385)
        ratio = min(slot.width() / width, slot.height() / height)
        w, h = width * ratio, height * ratio
        rectangle = QRectF(slot.center().x() - w / 2,
                           slot.center().y() - h / 2, w, h)
        painter.drawImage(rectangle, preview)
        painter.setPen(QPen(QColor('#51687A'), 1))
        painter.drawRect(rectangle)
        gradient = QLinearGradient(0, 0, 1, 0)
        gradient.setCoordinateMode(QLinearGradient.ObjectBoundingMode)
        for index, color in enumerate(palette):
            gradient.setColorAt(index / (len(palette) - 1), QColor(color))
        legend = QRectF(132, 417, 575, 18)
        painter.fillRect(legend, QBrush(gradient))
        painter.setPen(QPen(QColor('#4A6679'), 1))
        painter.drawRect(legend)
        painter.setPen(QColor('#223949'))
        font = painter.font()
        font.setPixelSize(13)
        painter.setFont(font)
        painter.drawText(QRectF(22, 407, 105, 28), Qt.AlignRight | Qt.AlignVCenter,
                         f'{minimum:.2f} mm')
        painter.drawText(QRectF(713, 407, 116, 28), Qt.AlignLeft | Qt.AlignVCenter,
                         f'{maximum:.2f} mm')
        painter.drawText(QRectF(34, 449, 770, 28), Qt.AlignHCenter,
                         'Vista previa: TIFF original georreferenciado. Gris = NoData.')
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
