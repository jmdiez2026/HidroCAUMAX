"""Use the official Pfafstetter head of the matching main course as a D8 cutoff."""
import math

import numpy as np
from qgis.core import QgsGeometry, QgsLineString, QgsPointXY

from .pfafstetter_data import complete_rivers


_MIN_CARTOGRAPHIC_TOLERANCE_M = 20.
_CORRIDOR_SAMPLES = 17
_MIN_CORRIDOR_MATCHES = 14


def _geometry(raw):
    geometry = QgsGeometry()
    geometry.fromWkb(bytes(raw))
    return geometry


def _point(x, y):
    return QgsGeometry.fromPointXY(QgsPointXY(float(x), float(y)))


def _course(analysis, grid, mass):
    raw = getattr(analysis, 'main_course_wkb', None)
    if not raw:
        return None
    vertices = _geometry(raw).asPolyline()
    if len(vertices) < 3:
        return None
    points = np.array([(point.x(), point.y()) for point in vertices])
    outlet = (analysis.outlet_x, analysis.outlet_y)
    if np.allclose(points[-1], outlet, atol=1e-6, rtol=0.):
        points = points[::-1]
    if not np.allclose(points[0], outlet, atol=1e-6, rtol=0.):
        return None
    x0, y0, dx, dy = grid
    if mass.ndim != 2 or not (dx > 0. and dy > 0.):
        return None
    columns = (points[:, 0] - x0) / dx - .5
    rows = (y0 - points[:, 1]) / dy - .5
    cells = np.rint(np.column_stack((rows, columns)))
    if not (np.allclose(cells[:, 0], rows, atol=1e-6, rtol=0.)
            and np.allclose(cells[:, 1], columns, atol=1e-6, rtol=0.)
            and np.all((0 <= cells) & (cells < mass.shape))
            and np.all(np.abs(np.diff(cells, axis=0)).max(axis=1) == 1)):
        return None
    areas = mass[tuple(cells.astype(np.intp).T)]
    if not (np.all(np.isfinite(areas) & (areas > 0.)) and np.all(np.diff(areas) < -1e-8)):
        return None
    return points, areas


def _overlap(first, second, tolerance):
    stations = np.linspace(0., first.length(), _CORRIDOR_SAMPLES)
    return sum(0. <= second.distance(first.interpolate(float(at))) <= tolerance
               for at in stations) >= _MIN_CORRIDOR_MATCHES


def _matching_heads(official, basin, points, outlet, tolerance):
    if official.isMultipart():
        official = official.mergeLines()
    line = official.constGet()
    if not isinstance(line, QgsLineString) or not 0. <= official.distance(outlet) <= tolerance:
        return
    projection = official.lineLocatePoint(outlet)
    if not projection >= 0.:
        return
    # Use the original river endpoints so a cut at the basin or WFS envelope
    # can never create an artificial headwater.
    for head, station in ((line.startPoint(), 0.), (line.endPoint(), line.length())):
        if abs(station - projection) < 2 * tolerance or not basin.contains(_point(head.x(), head.y())):
            continue
        distances = np.hypot(points[:, 0] - head.x(), points[:, 1] - head.y())
        index = int(np.argmin(distances))
        if index < 2 or distances[index] > tolerance:
            continue
        route = QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in points[:index + 1]])
        reach = QgsGeometry(line.curveSubstring(min(station, projection), max(station, projection)))
        # A nearby endpoint or a crossing alone cannot identify the same river.
        if _overlap(route, reach, tolerance) and _overlap(reach, route, tolerance):
            yield index


def pfafstetter_threshold(analysis, grid, mass, cancelled):
    """Return the matching main-course D8 cell's contributing area in m²."""
    try:
        course = _course(analysis, grid, mass)
        if course is None:
            return None
        points, areas = course
        basin = _geometry(analysis.geometry_wkb)
        outlet = _point(*points[0])
        tolerance = max(_MIN_CARTOGRAPHIC_TOLERANCE_M, math.hypot(*grid[2:]))
        matches = set()
        for _, raw in complete_rivers(analysis, tolerance, cancelled):
            if cancelled():
                raise InterruptedError('Consulta Pfafstetter cancelada.')
            matches.update(_matching_heads(_geometry(raw), basin, points, outlet, tolerance))
            if len(matches) > 1:
                # The official cartography does not resolve a single head.
                return None
        if matches:
            # Accumulation decreases strictly upstream. This exact cutoff
            # includes the matched cell while excluding its upstream neighbour.
            return float(areas[matches.pop()])
    except InterruptedError:
        raise
    except (ValueError, RuntimeError, TypeError):
        # Preserve the provisional threshold if the optional service or
        # geometries do not supply a trustworthy correspondence.
        return None
    return None
