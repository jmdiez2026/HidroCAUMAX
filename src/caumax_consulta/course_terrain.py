"""Terrain measurements along the existing outlet-to-headwater D8 course."""
from collections import defaultdict
import math

import numpy as np

from .outlet_hypsometry import PROFILE_HEIGHTS


MEAN_SLOPE = 'main_course_mean_slope'
CENTRAL_SLOPE = 'main_course_mean_slope_10_85'


def cell_slopes(centres, heights, *, stations_m=None):
    """Signed rise upstream over the selected horizontal centroid distance."""
    slopes = np.full(len(heights), np.nan)
    if len(heights) < 2:
        return slopes
    indices = np.arange(len(heights))
    downstream = np.maximum(0, indices - 1)
    upstream = np.minimum(len(heights) - 1, indices + 1)
    if stations_m is None:
        delta = centres[upstream] - centres[downstream]
        distance = np.hypot(delta[:, 0], delta[:, 1])
    else:
        distance = stations_m[upstream] - stations_m[downstream]
    valid = (distance > 0) & np.isfinite(heights)
    np.divide(heights[upstream] - heights[downstream], distance, out=slopes, where=valid)
    return slopes


def station_range(stations, lower, upper):
    tolerance = upper * 1e-12
    return (stations >= lower - tolerance) & (stations <= upper + tolerance)


def mean_slopes(stations, slopes):
    valid = np.isfinite(slopes)
    central = station_range(stations, .10 * stations[-1], .85 * stations[-1])
    return {
        MEAN_SLOPE: float(slopes[valid].mean()) if valid.any() else None,
        CENTRAL_SLOPE: float(slopes[valid & central].mean()) if (valid & central).any() else None,
    }


def read_course_heights(dem_path, crs_wkt, centres, cancelled):
    """Recover elevations for an older saved analysis from its original MDT."""
    from osgeo import gdal, osr
    from . import basin

    dem = basin._open_raster(dem_path, 'MDT del perfil longitudinal')
    raster_crs, course_crs = osr.SpatialReference(), osr.SpatialReference()
    if (raster_crs.ImportFromWkt(dem.GetProjectionRef()) != 0
            or course_crs.ImportFromWkt(crs_wkt) != 0
            or not raster_crs.IsSame(course_crs)):
        raise ValueError('El CRS del MDT guardado no coincide con el del curso.')
    inverse = gdal.InvGeoTransform(dem.GetGeoTransform())
    if inverse is None:
        raise ValueError('El MDT guardado no tiene una malla válida.')
    band = dem.GetRasterBand(1)
    block_width, block_height = band.GetBlockSize()
    blocks = defaultdict(list)
    heights = np.full(len(centres), np.nan)
    for index, (x, y) in enumerate(centres):
        if index % 1000 == 0:
            basin._check_cancel(cancelled)
        col, row = (math.floor(value) for value in gdal.ApplyGeoTransform(inverse, x, y))
        if 0 <= col < dem.RasterXSize and 0 <= row < dem.RasterYSize:
            blocks[col // block_width, row // block_height].append((index, col, row))
    nodata = band.GetNoDataValue()
    has_mask = not band.GetMaskFlags() & gdal.GMF_ALL_VALID
    for (block_col, block_row), samples in blocks.items():
        basin._check_cancel(cancelled)
        left, top = block_col * block_width, block_row * block_height
        window = (left, top, min(block_width, dem.RasterXSize - left),
                  min(block_height, dem.RasterYSize - top))
        values = basin._read(band, *window)
        mask = basin._read(band.GetMaskBand(), *window) if has_mask else None
        for index, col, row in samples:
            r, c = row - top, col - left
            value = float(values[r, c])
            if math.isfinite(value) and value != nodata and (mask is None or mask[r, c]):
                heights[index] = value
    return heights
