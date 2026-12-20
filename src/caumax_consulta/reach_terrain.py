"""Trace a reach along a directed drainage network in ETRS89 / UTM 30N.

The caller supplies line parts in downstream order and metre coordinates.
Only shared vertices connect lines. Snapping a pick must never bridge a gap
between nearby branches or turn a geometric crossing into a confluence.
"""
from collections import defaultdict
from dataclasses import dataclass
from math import ceil, dist, fsum, hypot, isfinite

import numpy as np


def path_length(path):
    """Return chainage in metres, including fractional first and last edges."""
    return fsum(dist(a, b) for a, b in zip(path, path[1:]))


def _xy(point):
    try:
        x, y = float(point[0]), float(point[1])
        if isfinite(x) and isfinite(y):
            return x, y
    except (ValueError, TypeError, IndexError, OverflowError):
        pass
    raise ValueError('La red y los puntos del tramo deben tener coordenadas válidas.')


def _snap(graph, point, tolerance, label):
    """Insert a pick as a node on its nearest edge, retaining flow direction."""
    x, y = _xy(point)
    best = float('inf')
    candidates = set()
    for a, downstream in graph.items():
        dx, dy = x-a[0], y-a[1]
        for b in downstream:
            vx, vy = b[0]-a[0], b[1]-a[1]
            fraction = (dx*vx+dy*vy)/(vx*vx+vy*vy)
            if fraction <= 0 or fraction >= 1:
                snap, edge = (a if fraction <= 0 else b), None
            else:
                snap, edge = (a[0]+fraction*vx, a[1]+fraction*vy), (a, b)
            gap = dist((x, y), snap)
            if gap < best-1e-8:
                best = gap
                candidates.clear()
            if abs(gap-best) <= 1e-8:
                candidates.add((snap, edge))
    if best > tolerance+1e-8:
        raise ValueError(f'El {label} está a más de {tolerance:g} m de la red. Revise el punto y la capa.')
    if len(candidates) != 1:
        raise ValueError(f'El {label} es equidistante de varios tramos. Seleccione un punto inequívoco.')
    node, edge = candidates.pop()
    if edge:
        a, b = edge
        graph[a].remove(b)
        graph[a].add(node)
        graph[node].add(b)
    return node


def _ancestors(graph, node):
    """All vertices that can reach a given endpoint in the flow direction."""
    upstream = defaultdict(list)
    for a, downstream in graph.items():
        for b in downstream:
            upstream[b].append(a)
    seen = {node}
    pending = [node]
    while pending:
        for previous in upstream.get(pending.pop(), ()):
            if previous not in seen:
                pending.append(previous)
                seen.add(previous)
    return seen


def route_downstream(lines, start, length=None, end=None, tolerance=50.0):
    """Return (x,y) vertices between the outlet and a chainage or map pick.

    All coordinates, lengths and point-to-network tolerances are in metres.
    A picked destination can disambiguate a fork. Never guess which of two
    arms to follow if both lead to the same destination.
    """
    if (length is None) == (end is None):
        raise ValueError('Indique una longitud fluvial o un punto final, solo uno de los dos.')
    if not isfinite(tolerance) or tolerance < 0:
        raise ValueError('La tolerancia de ajuste debe ser finita y no negativa.')
    if length is not None and (not isfinite(length) or length <= 0):
        raise ValueError('La longitud fluvial debe ser positiva y finita.')
    graph = defaultdict(set)
    for line in lines:
        previous = None
        for point in line:
            node = _xy(point)
            if previous is not None and previous != node:
                graph[previous].add(node)
            previous = node
    if not graph:
        raise ValueError('La capa no contiene tramos de cauce válidos.')

    origin = _snap(graph, start, tolerance, 'punto de cierre')
    target = reachable = None
    if end is not None:
        target = _snap(graph, end, tolerance, 'punto final')
        reachable = _ancestors(graph, target)
        if origin == target or origin not in reachable:
            raise ValueError('El punto final debe estar aguas abajo, conectado al cierre en el sentido de la red.')

    path = [origin]
    visited = {origin}
    remaining = length
    while path[-1] != target:
        current = path[-1]
        choices = graph.get(current, set())
        if reachable is not None:
            choices = choices & reachable
        if not choices:
            raise ValueError(f'La red termina a {path_length(path):.1f} m del cierre. '
                             'Revise el sentido del cauce o amplíe la red aguas abajo.')
        if len(choices) > 1:
            raise ValueError('Hay una bifurcación. Marque el punto final en el ramal deseado o seleccione una red sin ambigüedades.')
        following = next(iter(choices))
        if following in visited:
            raise ValueError('La red contiene un ciclo. Revise la dirección del cauce.')
        if remaining is not None:
            segment = dist(current, following)
            if remaining <= segment+1e-8:
                if remaining < segment-1e-8:
                    following = tuple(a+(b-a)*remaining/segment for a, b in zip(current, following))
                path.append(following)
                break
            remaining -= segment
        visited.add(following)
        path.append(following)
    return path


@dataclass(frozen=True)
class Section:
    """One terrain profile from river left to river right, looking downstream."""
    station: float
    center: tuple
    points: tuple  # transverse distance from left end (m), elevation (m)
    coords: tuple  # corresponding EPSG:25830 coordinates


def _sample_elevations(band, transform, xy, station):
    """Interpolate between pixel centres without reading the whole DEM."""
    from osgeo import gdal
    column = (xy[:, 0]-transform[0])/transform[1]-.5
    row = (xy[:, 1]-transform[3])/transform[5]-.5
    if (column.min() < -1e-8 or column.max() > band.XSize-1+1e-8 or
            row.min() < -1e-8 or row.max() > band.YSize-1+1e-8):
        raise ValueError(f'La sección a {station:.1f} m excede la cobertura útil del MDT. Amplíe el recorte.')
    column = np.clip(column, 0, band.XSize-1)
    row = np.clip(row, 0, band.YSize-1)
    x0, y0 = np.floor(column).astype(int), np.floor(row).astype(int)
    x1, y1 = np.ceil(column).astype(int), np.ceil(row).astype(int)
    left, top = int(x0.min()), int(y0.min())
    window = left, top, int(x1.max())-left+1, int(y1.max())-top+1
    raw = band.ReadAsArray(*window)
    if raw is None:
        raise ValueError(f'No se pudo leer el MDT en la sección a {station:.1f} m.')
    valid = np.isfinite(raw)
    if band.GetMaskFlags() != gdal.GMF_ALL_VALID:
        valid &= band.GetMaskBand().ReadAsArray(*window) != 0
    z = np.zeros(len(xy))
    dx, dy = column-x0, row-y0
    for x, wx in ((x0, 1-dx), (x1, dx)):
        for y, wy in ((y0, 1-dy), (y1, dy)):
            cells = y-top, x-left
            if not valid[cells].all():
                raise ValueError(f'Hay celdas sin datos en la sección a {station:.1f} m del cierre.')
            z += raw[cells]*wx*wy
    scale, offset = band.GetScale(), band.GetOffset()
    z = z*(scale if scale is not None else 1.) + (offset if offset is not None else 0.)
    if not np.isfinite(z).all():
        raise ValueError('Hay cotas no válidas en el MDT.')
    return z


def cross_sections(path, dem_path, spacing, width, cancelled=lambda:False):
    """Sample perpendiculars at equal chainages, including the outlet and end.

    The along-stream spacing and full transverse width are in metres. DEM
    elevations describe the mapped surface, not a submerged channel bed.
    """
    from osgeo import gdal, osr
    if not all(isfinite(value) and value > 0 for value in (spacing, width)):
        raise ValueError('La separación y el ancho total de sección deben ser positivos y finitos.')
    if cancelled():
        raise InterruptedError('Extracción de secciones cancelada.')
    vertices = np.asarray([_xy(p) for p in path])
    if len(vertices) < 2:
        raise ValueError('Defina un tramo de cauce de longitud positiva.')
    lengths = np.hypot(*np.diff(vertices, axis=0).T)
    vertices = vertices[np.r_[True, lengths > 0]]
    chainage = np.r_[0., np.cumsum(lengths[lengths > 0])]
    total = float(chainage[-1])
    if not isfinite(total) or total <= 0:
        raise ValueError('Defina un tramo de cauce de longitud positiva.')
    if total > 100*spacing+1e-8:
        raise ValueError(f'Se superan los 100 intervalos. Use una separación de al menos {ceil(total/100)} m.')
    intervals = min(100, max(1, ceil(total/spacing)))
    # Smooth a D8 staircase using a chord over at least one pixel on each
    # side. Limit the window to avoid averaging the direction over long bends.
    half_chord = min(25., max(5., total/(2*intervals)))
    def at(s):
        return np.array([np.interp(s, chainage, axis) for axis in vertices.T])

    dataset = gdal.Open(str(dem_path), gdal.GA_ReadOnly)
    if dataset is None or dataset.RasterCount != 1:
        raise ValueError('Seleccione un MDT de una banda para las secciones.')
    expected = osr.SpatialReference()
    expected.ImportFromEPSG(25830)
    crs = dataset.GetSpatialRef()
    if crs is None or not crs.IsSame(expected):
        raise ValueError('El MDT del tramo debe estar en EPSG:25830.')
    transform = dataset.GetGeoTransform()
    if not np.allclose((transform[1], transform[2], transform[4], transform[5]),
                       (5., 0., 0., -5.), atol=1e-7, rtol=0):
        raise ValueError('El MDT del tramo debe tener celdas de 5 × 5 m y estar orientado al norte.')
    if width > 5*hypot(dataset.RasterXSize, dataset.RasterYSize):
        raise ValueError('El ancho de la sección excede la cobertura del MDT.')

    # Equal steps <= 5 m. An even number of intervals puts a sample on the axis.
    half_count = ceil(width/10)
    distances = np.linspace(0., width, 2*half_count+1)
    offsets = distances-width/2
    offsets[half_count] = 0.
    sections = []
    try:
        for station in np.linspace(0., total, intervals+1):
            if cancelled():
                raise InterruptedError('Extracción de secciones cancelada.')
            center = at(station)
            dx, dy = at(station+half_chord)-at(station-half_chord)
            chord = hypot(dx, dy)
            if chord < 1e-8:
                raise ValueError(f'No se puede orientar la sección a {station:.1f} m. Revise el eje del cauce.')
            right = np.array([dy, -dx])/chord
            xy = center + offsets[:, None]*right
            elevations = _sample_elevations(dataset.GetRasterBand(1), transform, xy, station)
            sections.append(Section(float(station), tuple(center.tolist()),
                                    tuple(zip(distances.tolist(), elevations.tolist())),
                                    tuple(map(tuple, xy.tolist()))))
    finally:
        dataset = None
    return sections


def crossing_sections(sections):
    """Pairs of zero-based section indices that cross, touch or overlap."""
    from osgeo import ogr
    segments = []
    pairs = []
    for index, section in enumerate(sections):
        segment = ogr.Geometry(ogr.wkbLineString)
        segment.AddPoint_2D(*section.coords[0])
        segment.AddPoint_2D(*section.coords[-1])
        for previous, other in enumerate(segments):
            if segment.Intersects(other):
                pairs.append((previous, index))
        segments.append(segment)
    return pairs
