"""Prepare a local terrain background without using analysis elevations or directions."""

from dataclasses import dataclass, replace
from hashlib import sha256
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal, ogr

from .basin import _geotransform, _spatial_reference
from .crop_buffer_view import _rasterize_basin_mask
from .dem_provider import _check, _reference, discover_resolutions, download_dem
from .morphology_relief import Terrain, sample
from .national_mdt2 import prepare_mdt2
from .storage_layout import results_directory


DISPLAY_RESOLUTIONS = (25, 5, 2)
MAX_DISPLAY_CELLS = 12_000_000
_SOURCE_ERRORS = (ValueError, RuntimeError, OSError)


@dataclass(frozen=True)
class DisplayTerrain:
    terrain: Terrain
    path: Path
    resolution: int
    provider: str


def _bounds(geometry):
    left, right, bottom, top = geometry.GetEnvelope()
    if not all(map(math.isfinite, (left, bottom, right, top))) or left >= right or bottom >= top:
        raise ValueError('La divisoria necesita una extensión válida para mostrar el relieve.')
    return left, bottom, right, top


def _request_bounds(basin, step):
    left, bottom, right, top = basin
    padding = max(.16 * max(right-left, top-bottom), 2*step)
    for margin in (padding, 2*step):
        bounds = (math.floor((left-margin)/step)*step, math.floor((bottom-margin)/step)*step,
                  math.ceil((right+margin)/step)*step, math.ceil((top+margin)/step)*step)
        x0, y0, x1, y1 = bounds
        if ((x1-x0)//step) * ((y1-y0)//step) <= MAX_DISPLAY_CELLS:
            return bounds
    raise ValueError(f'La cuenca supera el tamaño de descarga del MDT visual de {step} m. '
                     'Elige una resolución visual más gruesa.')


def _crop_window(dataset, basin, bounds, step):
    left, _, _, top, _, _ = _geotransform(dataset, 'MDT visual')
    cols, rows = dataset.RasterXSize, dataset.RasterYSize
    extent = left, top-rows*step, left+cols*step, top
    if any(edge > start+1e-6 for edge, start in zip(extent[:2], basin[:2])) or any(
            edge < end-1e-6 for edge, end in zip(extent[2:], basin[2:])):
        raise ValueError('El MDT visual no cubre toda la divisoria.')
    x0 = max(0,math.floor((bounds[0]-left)/step))
    y0 = max(0,math.floor((top-bounds[3])/step))
    x1 = min(cols,math.ceil((bounds[2]-left)/step))
    y1 = min(rows,math.ceil((top-bounds[1])/step))
    width, height = x1-x0, y1-y0
    if min(width,height) <= 0 or width*height > MAX_DISPLAY_CELLS:
        raise ValueError('La ventana de visualización del MDT no tiene un tamaño válido.')
    return x0, y0, width, height


def _require_coverage(terrain, geometry_wkb, wkt):
    if terrain is None:
        raise ValueError('El MDT visual no contiene cotas válidas para esta cuenca.')
    rows, cols = terrain.heights.shape
    west, south, east, north = terrain.extent
    mask = gdal.GetDriverByName('MEM').Create('', cols, rows, 1, gdal.GDT_Byte)
    mask.SetProjection(wkt)
    mask.SetGeoTransform((west,(east-west)/cols,0,north,0,-(north-south)/rows))
    _rasterize_basin_mask(mask, geometry_wkb, wkt)
    inside = mask.ReadAsArray() != 0
    if not inside.any():
        # A small headwater may occupy only part of one coarser display cell.
        _rasterize_basin_mask(mask, geometry_wkb, wkt, all_touched=True)
        inside = mask.ReadAsArray() != 0
    if not inside.any() or not np.isfinite(terrain.heights[inside]).all():
        raise ValueError('Faltan cotas del MDT visual dentro de la divisoria.')


def _read_display(path, step, reference, geometry_wkb, basin, bounds, cancelled, provider):
    _check(cancelled)
    if not path.is_file():
        raise ValueError('No se encuentra el archivo del MDT visual.')
    dataset = gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    if dataset is None or dataset.RasterCount != 1:
        raise ValueError('El MDT visual debe ser un GeoTIFF con una banda de elevaciones.')
    transform = _geotransform(dataset, 'MDT visual')
    if (not _spatial_reference(dataset, 'MDT visual').IsSame(reference)
            or not math.isclose(transform[1],step,rel_tol=0,abs_tol=1e-6)
            or not math.isclose(-transform[5],step,rel_tol=0,abs_tol=1e-6)):
        raise ValueError('El MDT visual no tiene el SRC o la resolución solicitados.')
    window = _crop_window(dataset, basin, bounds, step)
    cropped = gdal.Translate('', dataset, format='VRT', srcWin=window)
    if cropped is None:
        raise ValueError('No se ha podido recortar el MDT visual.')
    terrain = sample(cropped, (0,0,cropped.RasterXSize,cropped.RasterYSize))
    _check(cancelled)
    _require_coverage(terrain, geometry_wkb, reference.ExportToWkt())
    _check(cancelled)
    return DisplayTerrain(terrain, path, step, dataset.GetMetadataItem('MDT_PROVIDER') or provider)


def _download(step, geometry, bounds, wkt, staged, cancelled, publish, read):
    def report(text, start, span):
        return lambda p: publish(text,start+span*p/100)

    point = geometry.PointOnSurface()
    x, y = point.GetX(), point.GetY()
    probe = x-step, y-step, x+step, y+step
    try:
        text = f'Comprobando cobertura del MDT visual de {step} m…'
        publish(text,8)
        options = discover_resolutions(probe, wkt, cancelled=cancelled,
                                       progress=report(text,8,7), resolutions=(step,))
        option = next((o for o in options if o.available and o.resolution_m == step), None)
        if option is None:
            reason = next((o.status for o in options if o.resolution_m == step), '')
            raise ValueError(f'El IGN no ofrece el MDT visual de {step} m en esta zona. ' + reason)
        text = f'Descargando MDT visual de {step} m…'
        download_dem(option,bounds,wkt,staged,cancelled=cancelled,
                     progress=report(text,15,75),allow_partial=True)
        publish('Comprobando cotas de la vista…',92)
        return read(staged, option.provider)
    except InterruptedError:
        raise
    except _SOURCE_ERRORS:
        if step != 2:
            raise
    _check(cancelled)
    staged.unlink(missing_ok=True)
    text = 'Buscando MDT02 del CNIG o de un proveedor regional…'
    publish(text,15)
    prepare_mdt2(bounds,wkt,staged,cancelled=cancelled,progress=report(text,15,75))
    publish('Comprobando cotas de la vista…',92)
    return read(staged, 'MDT02')


def prepare_display_terrain(analysis, resolution, cancelled=lambda:False, publish=lambda text,percent:None,
                            *, dem_paths=()):
    """Use a same-resolution local grid or fetch only the basin's visual window."""
    _check(cancelled)
    step = float(resolution)
    if step not in DISPLAY_RESOLUTIONS:
        raise ValueError('Elige un MDT visual de 25, 5 o 2 m.')
    step = int(step)
    reference = _reference(analysis.crs_wkt,metric=True)
    wkt = reference.ExportToWkt()
    geometry_wkb = bytes(analysis.geometry_wkb)
    geometry = ogr.CreateGeometryFromWkb(geometry_wkb)
    if (geometry is None or geometry.IsEmpty() or not geometry.IsValid()
            or ogr.GT_Flatten(geometry.GetGeometryType()) not in (ogr.wkbPolygon,ogr.wkbMultiPolygon)):
        raise ValueError('La divisoria activa no es válida para preparar el MDT visual.')
    basin = _bounds(geometry)
    bounds = _request_bounds(basin, step)
    key = sha256(repr((step,bounds,wkt)).encode('utf-8')).hexdigest()[:24]
    folder = results_directory('Morfologia','MDT_visual',key)
    destination = folder / f'mdt{step}.tif'

    def read(path,provider='MDT del proyecto'):
        return _read_display(path,step,reference,geometry_wkb,basin,bounds,cancelled,provider)

    publish(f'Buscando un MDT visual de {step} m en caché…',2)
    sources = (Path(path) for path in dem_paths if path)
    for path in dict.fromkeys((*sources,destination)):
        try:
            result = read(path)
        except InterruptedError:
            raise
        except _SOURCE_ERRORS:
            continue
        publish('MDT visual listo.',100)
        return result

    folder.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        staged = Path(temp) / destination.name
        result = _download(step,geometry,bounds,wkt,staged,cancelled,publish,read)
        _check(cancelled)
        try:
            staged.replace(destination)
        except OSError:
            # Another completed request can hold the same validated cache file.
            result = read(destination)
    publish('MDT visual listo.',100)
    return replace(result,path=destination)
