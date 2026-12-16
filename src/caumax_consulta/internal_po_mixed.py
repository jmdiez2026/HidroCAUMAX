"""Area-weighted CLC polygons inside coarse DEM cells.

The group and slope are still those measured on the DEM grid. The fractional
areas describe actual land-cover boundaries, not artificial subdivisions of
the published thresholds. Store them with the class index so later edits,
map selections and the two independent reference overlays remain reproducible.
"""
import math
from collections import defaultdict

import numpy as np
from osgeo import ogr

from .basin_hydrology import _check, _pixel, _surface_area
from .clc2000 import _polygons


def _intersections(layer, pixel, lookup, observed):
    xmin, xmax, ymin, ymax = pixel.GetEnvelope()
    layer.SetSpatialFilterRect(xmin, ymin, xmax, ymax)
    parts = defaultdict(list)
    for feature in layer:
        shape = _polygons(feature.GetGeometryRef().Intersection(pixel))
        if not shape.IsEmpty():
            index = feature.GetField(0)
            observed.add(index)
            parts[int(lookup[index])].append(shape)
    for label, shapes in sorted(parts.items()):
        # A duplicate polygon with the same code must not count twice.
        shape = shapes[0]
        for extra in shapes[1:]:
            shape = shape.Union(extra)
        yield label, shape.GetArea(), shape


def mix_cells(classes, gt, weights, edges, tier, group, codes, basin, cancelled):
    """Split only cell boundaries crossed by a CLC polygon inside the basin."""
    layer = classes.strict.GetLayer(0)
    try:
        for n, (r, c) in enumerate(zip(*np.nonzero((weights > 0) & edges & (group > 0)))):
            if n % 32 == 0:
                _check(cancelled)
            pixel = _pixel(gt, int(c), int(r))
            if weights[r, c] < -gt[1] * gt[5]:
                pixel = pixel.Intersection(basin)
            lookup = classes.lookup[:, tier[r, c], group[r, c]]
            pieces = list(_intersections(layer, pixel, lookup, classes.observed))
            total = math.fsum(area for _, area, _ in pieces)
            if not pieces or not math.isclose(total, weights[r, c], abs_tol=1e-5, rel_tol=1e-8):
                # Never spread a known value over an unsurveyed part of a cell.
                classes.missing_clc = True
                codes[r, c] = 0
                continue
            if any(not label for label, _, _ in pieces):
                classes.missing_slope |= bool(tier[r, c] == 2)
                codes[r, c] = 0
                continue
            if len(pieces) == 1:
                codes[r, c] = pieces[0][0]
                continue
            parts = [(label, area / total, bytes(shape.ExportToWkb()).hex())
                     for label, area, shape in pieces]
            po = math.fsum(classes.labels[i]['po'] * fraction for i, fraction, _ in parts)
            dominant = max(parts, key=lambda part: part[1])[0]
            codes[r, c] = len(classes.labels)
            classes.labels.append(dict(classes.labels[dominant], po=po, parts=parts))
    finally:
        layer.SetSpatialFilter(None)


def intersect_parts(parts, shape, area):
    """Clip each actual land-use polygon to the footprint of a reference pixel."""
    found = []
    for label, _, hex_wkb in parts:
        geometry = ogr.CreateGeometryFromWkb(bytes.fromhex(hex_wkb))
        overlap = _surface_area(geometry.Intersection(shape))
        if overlap > 0:
            found.append((label, overlap))
    if not math.isclose(math.fsum(a for _, a in found), area, rel_tol=1e-7, abs_tol=1e-5):
        raise ValueError('El cruce de usos no reproduce la superficie del píxel de referencia.')
    return found
