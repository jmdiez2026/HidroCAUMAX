"""Interpolated contour overlay for the sampled terrain and its 3D texture."""
from dataclasses import dataclass
import math

import numpy as np
from osgeo import gdal, ogr
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import (QColor, QImage, QPainter, QPainterPath, QPdfWriter, QPen,
                             QPolygonF, QTransform)

from .contour_levels import _levels, _NODATA


@dataclass
class Contours:
    """Paths normalized to the visual terrain, independent of the analysis grid."""
    interval: float
    extent: tuple
    minor: list
    major: list
    labels: dict
    # None keeps the original automatic placement outside the basin.
    show_labels: bool | None = None


def _check_density(z, valid, levels, minimum):
    # A noisy surface can generate millions of crossings even with few levels.
    # Bound the cost *before* asking GDAL to build the in-memory line layer.
    rank = np.searchsorted(levels, z, side='right')
    if levels[0] == minimum:
        rank[z == levels[0]] = 0
    crossings = 0
    for axis in (0, 1):
        mask = np.swapaxes(valid, 0, axis)
        delta = np.diff(np.swapaxes(rank, 0, axis), axis=0)
        crossings += np.abs(delta[mask[1:] & mask[:-1]]).sum()
    if not valid.all():
        # Include diagonally adjacent valid samples around NoData gaps.
        for samples, mask in ((rank, valid), (rank[:, ::-1], valid[:, ::-1])):
            gaps = (mask[1:, 1:] & mask[:-1, :-1] & ~mask[1:, :-1] & ~mask[:-1, 1:])
            crossings += np.abs(samples[1:, 1:][gaps] - samples[:-1, :-1][gaps]).sum()
    if crossings > 400_000:
        raise ValueError('Demasiadas líneas para la vista del MDT. Aumenta la equidistancia.')


def _paths(terrain, valid, levels, interval):
    z = terrain.heights
    rows, cols = z.shape
    raster = gdal.GetDriverByName('MEM').Create('', cols, rows, 1, gdal.GDT_Float64)
    # Positive Y down, normalized to the outer edges of the terrain rectangle.
    # GDAL interpolates between the centres of adjacent valid cells.
    raster.SetGeoTransform((0, 1./cols, 0, 0, 0, 1./rows))
    band = raster.GetRasterBand(1)
    if band.WriteArray(np.where(valid, z.astype(np.float64, copy=False), _NODATA)) != gdal.CE_None:
        raise ValueError('No se puede preparar la muestra de cotas del MDT.')
    vectors = ogr.GetDriverByName('Memory').CreateDataSource('')
    layer = vectors.CreateLayer('curvas', geom_type=ogr.wkbLineString)
    layer.CreateField(ogr.FieldDefn('altitud_m', ogr.OFTReal))
    options = [f'NODATA={_NODATA:.17g}', 'ELEV_FIELD=0',
               'FIXED_LEVELS=' + ','.join(format(v, '.17g') for v in levels)]
    if gdal.ContourGenerateEx(band, layer, options) != gdal.CE_None:
        raise ValueError('GDAL no ha podido generar las curvas de nivel.')
    if layer.GetFeatureCount() > 10_000:
        raise ValueError('Demasiadas curvas discontinuas. Aumenta la equidistancia.')
    simplify = getattr(ogr, 'GetGEOSVersionMajor', lambda: 0)() > 0
    result = Contours(interval, tuple(terrain.extent), [], [], {})
    for feature in layer:
        elevation = feature.GetField(0)
        major = round(elevation / interval) % 5 == 0
        # Remove subpixel bends to keep repeated repaints responsive.
        line = feature.GetGeometryRef()
        if simplify:
            line = line.Simplify(.12 / max(cols, rows)) or line
        points = line.GetPoints()
        if len(points) < 2:
            continue
        polyline = QPolygonF([QPointF(x, y) for x, y in points])
        (result.major if major else result.minor).append(polyline)
        # One label per index contour, on its longest connected section.
        if major and line.Length() > result.labels.get(elevation, (0,))[0]:
            result.labels[elevation] = line.Length(), polyline
    if not result.minor and not result.major:
        raise ValueError('No hay curvas de nivel con esa equidistancia en la vista del MDT.')
    return result


def build_contours(terrain, interval, *, show_labels=None):
    """Build once per terrain and interval. Only the display sample is read."""
    try:
        interval = float(interval)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('La equidistancia de curvas debe ser un valor numérico.') from error
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError('La equidistancia de curvas debe ser positiva y finita.')
    if terrain is None:
        raise ValueError('Falta el MDT para mostrar curvas de nivel.')
    z = terrain.heights
    valid = np.isfinite(z)
    if not valid.any():
        raise ValueError('El MDT no tiene cotas válidas para mostrar curvas de nivel.')
    values = z[valid]
    minimum = float(values.min())
    levels = _levels(interval, minimum, float(values.max()), None, None)
    if not levels:
        raise ValueError('No hay curvas de nivel con esa equidistancia en la vista del MDT.')
    _check_density(z, valid, levels, minimum)
    try:
        paths = _paths(terrain, valid, levels, interval)
        paths.show_labels = show_labels
        return paths
    except RuntimeError as error:
        raise ValueError('GDAL no ha podido generar las curvas de nivel.') from error


def _draw_labels(painter, transform, labels, view, basin_rect, perspective, over_basin):
    font = painter.font()
    font.setPixelSize(10 if perspective else 11)
    font.setBold(True)
    painter.setFont(font)
    occupied = []
    if perspective and basin_rect:
        # Keep whole labels on the visible top of the block (see Perspective).
        pad = .14 * max(basin_rect.width(), basin_rect.height())
        view = view.intersected(basin_rect.adjusted(-pad, -pad, pad, pad))
    else:
        # Leave room for the north arrow and the bottom scale and colour key.
        view = view.adjusted(0, 0, 0, -40)
        occupied.append(QRectF(view.right()-40, view.top(), 40, 54))
    if basin_rect and not over_basin and not basin_rect.contains(view):
        occupied.append(basin_rect.adjusted(-1, -1, 1, 1))
    view = view.adjusted(1, 1, -1, -1)
    if view.isEmpty() or not labels:
        return
    budget = max(1, round(view.width() * view.height() / 19000))
    # Prefer central elevations and sample along the line until a label fits.
    middle = (min(labels) + max(labels)) / 2
    for z in sorted(labels, key=lambda value: abs(value-middle)):
        _, line = labels[z]
        text = f'{z:.6f}'.rstrip('0').rstrip('.').replace('.', ',')
        box = QRectF(0, 0, painter.fontMetrics().horizontalAdvance(text) + 5, 14)
        segment = QPainterPath()
        segment.addPolygon(transform.map(line))
        if segment.length() < box.width() * 2.5:
            continue
        # Prefer the visible middle of the line, away from foreshortened
        # corners of the terrain when the view is draped in perspective.
        anchors = [segment.pointAtPercent(i/48) for i in range(1, 48)]
        anchors.sort(key=lambda point: (point-view.center()).manhattanLength())
        for point in anchors:
            box.moveCenter(point)
            if perspective and basin_rect:
                centre = basin_rect.center()
                if (abs(point.x()-centre.x()) > .45*basin_rect.width() and
                        abs(point.y()-centre.y()) > .45*basin_rect.height()):
                    continue
            if not view.contains(box) or any(b.intersects(box) for b in occupied):
                continue
            occupied.append(box.adjusted(-45, -24, 45, 24))
            painter.setBrush(QColor(255, 253, 243, 224))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(box, 3, 3)
            painter.setPen(QColor('#392821'))
            painter.drawText(box, Qt.AlignCenter, text)
            budget -= 1
            if budget == 0:
                return
            break


def _draw(painter, rect, contours, view, basin_rect, perspective):
    transform = QTransform().translate(rect.left(), rect.top()).scale(rect.width(), rect.height())
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(Qt.NoBrush)
    for path, width, opacity in ((contours.minor, .7, 150), (contours.major, 1.25, 218)):
        lines = [transform.map(line) for line in path]
        for color, stroke in ((QColor(255, 253, 239, 100), width + 1.1),
                              (QColor(62, 40, 35, opacity), width)):
            painter.setPen(QPen(color, stroke, Qt.SolidLine, Qt.RoundCap, Qt.BevelJoin))
            for line in lines:
                painter.drawPolyline(line)
    if contours.show_labels is not False:
        _draw_labels(painter, transform, contours.labels, view, basin_rect, perspective,
                     contours.show_labels)


def draw_contours(painter, rect, contours, basin_rect=None, perspective=False):
    """Drape cached normalized paths onto the mapped terrain extent."""
    if contours is None or rect.isEmpty():
        return
    view = painter.combinedTransform().inverted()[0].mapRect(QRectF(painter.viewport()))
    if painter.hasClipping():
        view = view.intersected(painter.clipBoundingRect())
    if view.isEmpty():
        return
    if isinstance(painter.device(), QPdfWriter):
        # Qt may emit invalid closepath operators for clipped, stroked polylines
        # in PDF. A supersampled transparent overlay keeps reports compact.
        overlay = QImage(round(view.width()*2), round(view.height()*2), QImage.Format_ARGB32_Premultiplied)
        overlay.fill(Qt.transparent)
        layer = QPainter(overlay)
        try:
            layer.scale(2, 2)
            layer.translate(-view.left(), -view.top())
            layer.setClipRect(view.adjusted(0, 0, 0, -38))
            _draw(layer, rect, contours, view, basin_rect, perspective)
        finally:
            layer.end()
        painter.drawImage(view, overlay)
        return
    painter.save()
    try:
        _draw(painter, rect, contours, view, basin_rect, perspective)
    finally:
        painter.restore()
