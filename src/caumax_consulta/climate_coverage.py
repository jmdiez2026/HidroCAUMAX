"""Verified offline extension; official rates and estimates remain distinguishable."""
import json
import math
import tempfile
from pathlib import Path

import numpy as np
from osgeo import gdal

from . import climate_cedex as cc

BASIS = 'official_mean_spatial_extension'
METHODS = ('ordinary_kriging', 'regression_kriging_altitude')


def resolve_operational_sources(rcp, horizon, period, cancelled=lambda: False):
    catalogue = cc.BUNDLED_CATALOGUE.parent / 'completed' / 'catalogue.json'
    records = cc._bundled_records(catalogue)
    document = json.loads(catalogue.read_text(encoding='utf-8'))
    mask_path = cc._verified_file(document['mask_path'], document['mask_sha256'], catalogue)
    mask_ds = gdal.Open(str(mask_path))
    mask = mask_ds.ReadAsArray()
    sources, methods, errors = [], [], []
    for anchor, weight in cc.period_anchors(period):
        if cancelled():
            raise InterruptedError('Cálculo CEDEX cancelado.')
        record = records[(rcp, horizon, anchor)]
        official = cc.official_raster(None, rcp, horizon, anchor, cancelled, all_mean=True)
        official_record = cc._bundled_records(catalogue.parent.parent / 'all_mean/catalogue.json')[(rcp, horizon, anchor)]
        if record['official_sha256'] != official_record['sha256'] or record['method'] not in METHODS:
            raise ValueError('La extensión climática no identifica su fuente y método.')
        path = cc._verified_file(record['path'], record['sha256'], catalogue)
        cc._verified_file(record['model_sd_path'], record['model_sd_sha256'], catalogue)
        original, completed = gdal.Open(official), gdal.Open(str(path))
        a, b = original.ReadAsArray(), completed.ReadAsArray()
        if (a.shape != b.shape or mask.shape != a.shape
                or original.GetGeoTransform() != completed.GetGeoTransform()
                or original.GetGeoTransform() != mask_ds.GetGeoTransform()
                or not original.GetSpatialRef().IsSame(completed.GetSpatialRef())
                or not original.GetSpatialRef().IsSame(mask_ds.GetSpatialRef())
                or not np.array_equal(mask == 1, a != original.GetRasterBand(1).GetNoDataValue())
                or not np.array_equal(a[mask == 1], b[mask == 1])
                or not np.all(np.isfinite(b[mask > 0]) & (b[mask > 0] > -100))
                or not np.all(b[mask < 0] == completed.GetRasterBand(1).GetNoDataValue())):
            raise ValueError('La extensión climática altera las celdas oficiales o su cobertura.')
        error = float(record['selected_cv_rmse_percent'])
        if not math.isfinite(error) or error < 0:
            raise ValueError('Validación de la estimación climática no válida.')
        sources.append((str(path), weight))
        methods.append(record['method'])
        errors.append(error)
    return sources, dict(spatial_methods=sorted(set(methods)),
                         spatial_cv_rmse_percent=max(errors),
                         spatial_max_distance_km=float(document['max_support_distance_km']))


def operational_factor_statistics(analysis, path, significant_sources, official_sources,
                                  provenance, *, period, rcp, horizon, cancelled=lambda: False):
    from .basin_hydrology import basin_raster_mean
    record = cc.complete_factor_statistics(analysis, path, significant_sources,
        period=period, rcp=rcp, horizon=horizon, cancelled=cancelled)
    with tempfile.TemporaryDirectory(prefix='hidrocaumax-official-') as folder:
        original = Path(folder) / 'official.tif'
        cc.factor_raster(official_sources, original, period=period, rcp=rcp, horizon=horizon,
                         cancelled=cancelled, data_basis='official_mean_complete')
        coverage = basin_raster_mean(analysis, str(original), physical_unit='ratio', cancelled=cancelled)
    official = min(record['valid_fraction'], max(record['significant_fraction'], float(coverage['valid_fraction'])))
    record.update(data_basis=BASIS, official_fraction=official,
                  non_significant_fraction=max(0., official - record['significant_fraction']),
                  estimated_fraction=max(0., record['valid_fraction'] - official),
                  official_sources=[source for source, _ in official_sources], **provenance)
    return record
