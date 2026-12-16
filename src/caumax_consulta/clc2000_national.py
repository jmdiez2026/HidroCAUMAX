"""Spain's original CODE_00_5 polygons from the IGN CLC2000 v2 collection.

The MiraMon edition is in WGS84. Use the actual CLC polygon, never the
value of a Po pixel, to attribute the national subclass.
"""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

from .clc2000 import (CLC_NAMES, _bounds, _check_cancelled, _crop_from_records,
                      _projected_polygon, _transformation)
from .internal_po_rules import options_for


# Fixed *only* for the authenticated POL 1.1 edition. Its polygon directory
# follows the topology section. Each 64-byte entry starts with xmin, xmax,
# ymin, ymax as little-endian doubles. Skip the exterior polygon (id 0).
# All 186201 entries were compared to OGR GetEnvelope, in FID order.
_POL_SHA = '401ef1c49345a52da7eaf58a4aca10eaf2d6c35e9e1f81967d93939ec24f9c1a'
_COUNT = 186201
_FIRST = 3945504
_ENTRY = 64


def _candidates(path, bounds):
    """Use the verified directory as a spatial filter, avoiding a full scan."""
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != _POL_SHA:
        raise ValueError('Versión del índice CLC2000 nacional no reconocida.')
    extents = np.ndarray((_COUNT, 4), dtype='<f8', buffer=raw, offset=_FIRST, strides=(_ENTRY, 8))
    return _intersecting(extents, bounds)


def _intersecting(extents, bounds):
    west, south, east, north = bounds
    return np.flatnonzero((extents[:, 0] <= east) & (extents[:, 1] >= west) &
                          (extents[:, 2] <= north) & (extents[:, 3] >= south))


def _records(layer, ids, operation, cancelled):
    for fid in ids:
        _check_cancelled(cancelled)
        feature = layer.GetFeature(int(fid))
        if feature is None or int(feature.GetField('ID_GRAFIC')) != int(fid) + 1:
            raise ValueError('Identificador de polígono CLC2000 nacional incorrecto.')
        # CODE is an older field. Some entries were corrected in CODE_00_5.
        code = str(feature.GetField('CODE_00_5') or '').strip()
        if len(code) != 5 or code[:3] not in CLC_NAMES or not options_for(code):
            continue
        geometry = feature.GetGeometryRef()
        if geometry is None or geometry.IsEmpty():
            continue
        yield (code[:3], CLC_NAMES[code[:3]],
               _projected_polygon(geometry.ExportToWkb(), operation, True), code, '')


def _read(path, basin_crs, basin, buffered, band, cancelled):
    source = osr.SpatialReference()
    source.ImportFromEPSG(4326)
    source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    bounds = _bounds(buffered, _transformation(basin_crs, source))
    ids = _candidates(path, bounds)
    if not ids.size:
        return None
    _check_cancelled(cancelled)
    dataset = gdal.OpenEx(str(path), gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=['MiraMonVector'])
    if dataset is None or dataset.GetLayerCount() != 1:
        return None
    layer = dataset.GetLayer(0)
    if layer.GetFeatureCount() != _COUNT or not layer.TestCapability(ogr.OLCRandomRead):
        return None
    operation = _transformation(source, basin_crs)
    records = _records(layer, ids, operation, cancelled)
    return _crop_from_records(records, basin_crs, basin, band, cancelled)


def national_crop(basin_crs, basin, buffered, band, cancelled):
    if gdal.GetDriverByName('MiraMonVector') is None:
        return None
    from .clc2000_miramon import (MIRAMON_ATTRIBUTION, MIRAMON_DATASET_URL, MIRAMON_NAME,
                                  get_miramon_path)
    try:
        path = get_miramon_path(cancelled)
        if path is None:
            return None
        crop = _read(path, basin_crs, basin, buffered, band, cancelled)
        if crop is not None:
            return replace(crop, source_name=MIRAMON_NAME, source_url=MIRAMON_DATASET_URL,
                           attribution=MIRAMON_ATTRIBUTION)
    except InterruptedError:
        raise
    except (RuntimeError, ValueError, TypeError, OSError):
        _check_cancelled(cancelled)
    return None
