"""Reconstruct the exact footprint of one published Po row or HYSOGs group."""
import math

import numpy as np
from osgeo import ogr

from .basin import _read
from .basin_hydrology import _basin, _check, _pixel, _surface_area
from .clc2000 import _polygons
from .internal_po import _origin
from .po_reference_breakdown import _Classes, _FIELDS, _UNKNOWN, _changes, _pixels
from .soil_basin import _vectorize_mask


class _Selection:
    """Keep the internal grid in GDAL and read only one reference pixel at a time."""

    def __init__(self, classes, selection):
        self.classes = classes
        self.selection = selection
        self.mixes = getattr(classes, 'mixes', {})
        self.simple = np.array([i not in self.mixes and self._matches(i, value)
                                for i, (_, value) in enumerate(classes.labels)])
        self.mixed = np.array([i in self.mixes for i in range(len(classes.labels))])

    def _matches(self, index, value):
        key = self.classes.labels[index][0]
        if len(self.selection) == 1:
            return key[0] == self.selection[0]
        return key == self.selection[:len(_FIELDS)] and value == self.selection[-1]

    def parts(self, shape, cancelled):
        classes = self.classes
        gt = classes.gt
        xmin, xmax, ymin, ymax = shape.GetEnvelope()
        left, top, width, height = classes.window(shape)
        if width <= 0 or height <= 0:
            if self.simple[0]:
                yield shape
            return
        ids = _read(classes.index.GetRasterBand(1), left, top, width, height)
        if ids.max() >= len(classes.labels):
            raise ValueError('Hay códigos sin identificar en la malla de clases de Po.')
        mask = self.simple[ids]
        edits = {}
        for r, c, value in _changes(classes.edit, left, top, width, height):
            if ids[r, c] in self.mixes:
                edits[r, c] = value
            elif ids[r, c]:
                mask[r, c] = self._matches(ids[r, c], value)

        # A mixed cell has a dominant label, but that label does not describe
        # its entire footprint. Only its original subpolygons may be selected.
        if self.mixes:
            for r, c in zip(*np.nonzero(self.mixed[ids])):
                _check(cancelled)
                for label, _, hex_wkb in self.mixes[ids[r, c]]:
                    value = edits.get((r, c), classes.labels[label][1])
                    if self._matches(label, value):
                        part = ogr.CreateGeometryFromWkb(bytes.fromhex(hex_wkb))
                        yield part.Intersection(shape)

        # Any area outside the internal grid belongs to the unclassified row.
        origin = _origin(gt, left, top)
        if (xmin < gt[0] or xmax > gt[0] + classes.index.RasterXSize * gt[1]
                or ymax > gt[3] or ymin < gt[3] + classes.index.RasterYSize * gt[5]):
            window = _pixel((origin[0], gt[1] * width, 0., origin[3], 0., gt[5] * height), 0, 0)
            if self.simple[0]:
                yield shape.Difference(window)
            shape = shape.Intersection(window)
        if mask.all():
            yield shape
        elif mask.any():
            # Polygonize contiguous runs, not every cell of a fine MDT.
            region = _vectorize_mask(mask, origin, None, cancelled)
            yield region.Intersection(shape)


def selection_wkb(analysis, result, internal_result, selection, *, cancelled=lambda: False):
    """Return polygonal WKBs in the basin CRS, without the crop buffer.

    The reference and internal Po are the unrounded row values. A one-element
    selection identifies a group across all valid reference values.
    """
    _check(cancelled)
    if len(selection) not in (1, len(_FIELDS) + 2):
        raise ValueError('Selecciona un grupo o una fila del desglose de Po.')
    basin, ref, _ = _basin(analysis)
    selector = None
    if internal_result:
        try:
            selector = _Selection(_Classes(analysis, internal_result, ref), selection)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            if selection[0] != _UNKNOWN[0]:
                raise
    if selector is None and selection[0] != _UNKNOWN[0]:
        raise ValueError('Falta la clasificación interna para localizar este uso.')

    pieces = []
    area = weighted = 0.
    # _pixels and _Classes both use _edit, including its digest and offset checks.
    for po, shape, overlap in _pixels(analysis, result, basin, ref, cancelled):
        _check(cancelled)
        area += overlap
        weighted += po * overlap
        if len(selection) != 1 and po != selection[-2]:
            continue
        for part in selector.parts(shape, cancelled) if selector else (shape,):
            if _surface_area(part) > 0:
                pieces.append(bytes(_polygons(part).ExportToWkb()))
    _check(cancelled)
    if not math.isclose(area, result['valid_area_m2'], rel_tol=1e-7, abs_tol=1e-5) or (
            area and not math.isclose(weighted / area, result['mean_mm'], rel_tol=1e-7, abs_tol=1e-7)):
        raise ValueError('El ráster de Po ha cambiado. Vuelve a abrir la tabla detallada.')
    return pieces
