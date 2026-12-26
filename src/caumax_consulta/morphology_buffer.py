"""Metric basin outlines and masks for the display terrain only."""
from dataclasses import replace
import math

import numpy as np
from osgeo import gdal, ogr

from .crop_buffer_view import _rasterize_basin_mask
from .dem_provider import _reference


def _metres(distance_m):
    distance = float(distance_m)
    if not math.isfinite(distance) or distance < 0:
        raise ValueError('La distancia de la franja debe ser finita y no negativa.')
    return distance


def _polygon(geometry_wkb):
    geometry = ogr.CreateGeometryFromWkb(bytes(geometry_wkb))
    if (geometry is None or geometry.IsEmpty() or
            ogr.GT_Flatten(geometry.GetGeometryType()) not in (ogr.wkbPolygon, ogr.wkbMultiPolygon)):
        raise ValueError('La divisoria necesita una geometría poligonal válida.')
    return geometry


def buffer_geometry(geometry_wkb, distance_m):
    """Return a true polygon offset in the basin's metric CRS, preserving holes."""
    distance = _metres(distance_m)
    geometry = _polygon(geometry_wkb)
    if not geometry.IsValid():
        raise ValueError('La divisoria no es válida para calcular la franja.')
    if distance == 0:
        return bytes(geometry_wkb)
    buffered = geometry.Buffer(distance, 64)
    if buffered is None or buffered.IsEmpty() or not buffered.IsValid():
        raise ValueError('No se pudo calcular la franja de la divisoria.')
    return bytes(buffered.ExportToWkb())


def buffer_bounds(geometry_wkb, distance_m):
    """Exact envelope of a metric buffer, without constructing its polygon."""
    distance = _metres(distance_m)
    west, east, south, north = _polygon(geometry_wkb).GetEnvelope()
    return west-distance, south-distance, east+distance, north+distance


def visible_extent(terrain, geometry_wkb, distance_m):
    """Fit the current preview to the requested outline and available window."""
    west, south, east, north = buffer_bounds(geometry_wkb, distance_m)
    if terrain is None:
        return west, south, east, north
    left, bottom, right, top = terrain.extent
    return max(west, left), max(south, bottom), min(east, right), min(north, top)


def covers_buffer(terrain, geometry_wkb, distance_m):
    """Check spatial coverage, allowing offshore NoData within a coastal fringe."""
    if terrain is None:
        return False
    west, south, east, north = buffer_bounds(geometry_wkb, distance_m)
    left, bottom, right, top = terrain.extent
    return (left <= west+1e-6 and bottom <= south+1e-6
            and right >= east-1e-6 and top >= north-1e-6)


def terrain_mask(terrain, geometry_wkb, crs_wkt):
    """Rasterize against the sampled grid, which may have unequal pixel steps."""
    rows, cols = terrain.heights.shape
    west, south, east, north = terrain.extent
    mask = gdal.GetDriverByName('MEM').Create('', cols, rows, 1, gdal.GDT_Byte)
    mask.SetProjection(crs_wkt)
    mask.SetGeoTransform((west, (east-west)/cols, 0, north, 0, -(north-south)/rows))
    _rasterize_basin_mask(mask, geometry_wkb, crs_wkt)
    inside = mask.ReadAsArray() != 0
    if not inside.any():
        # A small headwater may occupy only part of one coarser display cell.
        _rasterize_basin_mask(mask, geometry_wkb, crs_wkt, all_touched=True)
        inside = mask.ReadAsArray() != 0
    return inside


def clip_terrain(terrain, geometry_wkb, distance_m, crs_wkt):
    """Mask a reusable sample without modifying elevations, tints or georeferencing."""
    if terrain is None:
        return None
    _reference(crs_wkt, metric=True)
    polygon = buffer_geometry(geometry_wkb, distance_m)
    visible = terrain_mask(terrain, polygon, crs_wkt) & np.isfinite(terrain.heights)
    heights = np.where(visible, terrain.heights, np.nan)
    pixels = terrain.pixels.copy()
    pixels[~visible, 3] = 0
    return replace(terrain, heights=heights, pixels=pixels)
