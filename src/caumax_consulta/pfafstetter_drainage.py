"""Trace the D8 cells downstream of the official Pfafstetter headwaters."""
import math

import numpy as np
from qgis.core import QgsGeometry, QgsLineString, QgsPointXY

from .basin import _check_cancel
from .pfafstetter_data import drainage_reaches


_MIN_CARTOGRAPHIC_TOLERANCE_M = 20.
_CORRIDOR_SAMPLES = 17
_MIN_CORRIDOR_MATCHES = 14


def _geometry(raw):
    geometry = QgsGeometry()
    geometry.fromWkb(bytes(raw))
    return geometry


def _basin_reach(raw, basin):
    """Retain the upstream and downstream order of the portion inside the basin."""
    reach = _geometry(raw)
    inside = reach.intersection(basin)
    stations = []
    for part in inside.asGeometryCollection():
        line = part.constGet()
        if isinstance(line, QgsLineString) and line.length() > 0:
            for point in (line.startPoint(), line.endPoint()):
                stations.append(reach.lineLocatePoint(QgsGeometry.fromPointXY(QgsPointXY(point))))
    if stations and 0. <= min(stations) < max(stations):
        return QgsGeometry(reach.constGet().curveSubstring(min(stations), max(stations)))
    return None


def _endpoint(point):
    # Clipping and reprojection may introduce sub-millimetre differences at a junction.
    return round(point.x(), 3), round(point.y(), 3)


def _heads(analysis, cancelled):
    basin = _geometry(analysis.geometry_wkb)
    reaches = []
    for raw in drainage_reaches(analysis, cancelled):
        _check_cancel(cancelled)
        reach = _basin_reach(raw, basin)
        if reach is not None:
            reaches.append(reach)
    ends = {_endpoint(reach.constGet().endPoint()) for reach in reaches}
    return [reach for reach in reaches if _endpoint(reach.constGet().startPoint()) not in ends]


def _overlap(first, second, tolerance):
    stations = np.linspace(0., first.length(), _CORRIDOR_SAMPLES)
    return sum(0. <= second.distance(first.interpolate(float(at))) <= tolerance
               for at in stations) >= _MIN_CORRIDOR_MATCHES


def _centre(node, grid, width):
    x0, y0, dx, dy = grid
    row, col = divmod(int(node), width)
    return x0 + (col + .5) * dx, y0 - (row + .5) * dy


def _head_candidates(point, grid, shape, downstream, outlet, tolerance):
    height, width = shape
    x0, y0, dx, dy = grid
    x, y = point.x(), point.y()
    left = max(0, math.floor((x - tolerance - x0) / dx))
    right = min(width, math.floor((x + tolerance - x0) / dx) + 1)
    top = max(0, math.floor((y0 - y - tolerance) / dy))
    bottom = min(height, math.floor((y0 - y + tolerance) / dy) + 1)
    nearby = []
    for row in range(top, bottom):
        for col in range(left, right):
            node = row * width + col
            if node != outlet and downstream[node] >= 0:
                offset = math.dist(_centre(node, grid, width), (x, y))
                if offset <= tolerance:
                    nearby.append((offset, node))
    return [node for _, node in sorted(nearby)]


def _route_to_reach_end(start, end, grid, width, downstream, outlet, tolerance, cancelled):
    path = [_centre(start, grid, width)]
    node, closest, offset = start, 0, math.dist(path[0], end)
    while node != outlet:
        if len(path) % 512 == 0:
            _check_cancel(cancelled)
        node = int(downstream[node])
        path.append(_centre(node, grid, width))
        gap = math.dist(path[-1], end)
        if gap < offset:
            closest, offset = len(path) - 1, gap
    if closest and offset <= tolerance:
        return QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in path[:closest + 1]])
    return None


def _match(reach, grid, shape, downstream, outlet, tolerance, cancelled):
    line = reach.constGet()
    end = line.endPoint().x(), line.endPoint().y()
    for node in _head_candidates(line.startPoint(), grid, shape, downstream, outlet, tolerance):
        _check_cancel(cancelled)
        route = _route_to_reach_end(node, end, grid, shape[1], downstream, outlet, tolerance, cancelled)
        # A nearby endpoint or crossing alone does not identify a corresponding reach.
        if route is not None and _overlap(route, reach, tolerance) and _overlap(reach, route, tolerance):
            return node
    return None


def pfafstetter_nodes(analysis, grid, shape, downstream, outlet, cancelled):
    """Return origins of the unique D8 links selected from the matched headwaters."""
    _check_cancel(cancelled)
    tolerance = max(_MIN_CARTOGRAPHIC_TOLERANCE_M, math.hypot(*grid[2:]))
    found = {outlet}
    try:
        for reach in _heads(analysis, cancelled):
            node = _match(reach, grid, shape, downstream, outlet, tolerance, cancelled)
            if node is None:
                continue
            while node not in found:
                if len(found) % 512 == 0:
                    _check_cancel(cancelled)
                found.add(node)
                node = int(downstream[node])
    except InterruptedError:
        raise
    except (ValueError, RuntimeError, TypeError):
        # The optional official data may be unavailable or invalid for this basin.
        return None
    _check_cancel(cancelled)
    found.remove(outlet)
    return np.fromiter(found, dtype=np.intp) if found else None
