"""Write morphometry products on the active MDT grid, clipped to the basin."""
from dataclasses import dataclass
import math
from pathlib import Path
from uuid import uuid4

import numpy as np
from osgeo import gdal, ogr, osr

from . import basin
from .crop_buffer_view import _rasterize_basin_mask
from .flow_animation_data import _band_data
from .terrain_morphometry import GEOMORPHON_RADIUS


@dataclass(frozen=True)
class Product:
    title: str
    unit: str
    tooltip: str
    compact: str = ''
    caption: str = ''


PRODUCTS = {
    'slope': Product('Pendientes', '%', 'Descenso hasta la celda receptora D8. El selector aplica la unidad elegida al ráster.', caption='Pendiente'),
    'tri': Product('TRI', 'm', 'Índice de irregularidad del terreno de Riley. Diferencias de cota respecto a las ocho celdas vecinas.'),
    'tpi': Product('TPI', 'm', 'Índice de posición topográfica. Diferencia entre la cota de la celda y la media de sus ocho vecinas.'),
    'profile_curvature': Product('Curvatura perfil', 'm⁻¹', 'Curvatura a lo largo de la pendiente. Los valores positivos indican un perfil convexo.', 'Curvatura\nperfil'),
    'plan_curvature': Product('Curvatura planta', 'm⁻¹', 'Curvatura transversal a la pendiente. Los valores positivos indican divergencia.', 'Curvatura\nplanta'),
    'geomorphons': Product('Geomorphons', '', 'Clasifica diez formas del relieve a partir de ocho direcciones de observación.'),
    'direction': Product('Dirección de Flujo D8', '', 'Dirección hacia la celda receptora con la codificación Esri-D8 del MDT activo.', 'Dirección\nflujo D8', 'Dirección flujo D8'),
    'accumulation': Product('Acumulación de flujo', 'celdas', 'Número de celdas aportantes por D8 dentro de la divisoria activa, incluida la propia celda. Sin umbral.', 'Acumulación\nFlujo', 'Acumulación Flujo'),
    'hillshade': Product('Sombreado multidireccional', '', 'Relieve sombreado combinando varias direcciones de iluminación.', 'Sombreado\nmulti-d', 'Sombreado multi-d'),
}
PANEL_PRODUCTS = tuple(key for key in PRODUCTS if key not in ('profile_curvature', 'plan_curvature'))
FLOW_DIRECTIONS = {0: 'Sin salida', 1: 'Este', 2: 'Sureste', 4: 'Sur', 8: 'Suroeste',
                   16: 'Oeste', 32: 'Noroeste', 64: 'Norte', 128: 'Noreste'}
LANDFORMS = ('Llanura', 'Cumbre', 'Cresta', 'Hombro', 'Espolón', 'Ladera',
             'Vaguada', 'Pie de ladera', 'Valle', 'Depresión')

LANDFORM_COLORS = (
    '#dfe1c4', '#a12036', '#ce6144', '#e6a054', '#d2bd62', '#90a655', '#7896a3', '#569879',
    '#3775ab', '#433c7f',
)

_DRAINAGE = {'slope', 'direction', 'accumulation'}
_CATEGORICAL = {'direction', 'geomorphons'}


def _window(dem, analysis):
    transform = basin._geotransform(dem, 'MDT')
    reference = basin._spatial_reference(dem, 'MDT')
    basin_reference = osr.SpatialReference()
    if basin_reference.ImportFromWkt(analysis.crs_wkt) != 0:
        raise ValueError('La cuenca activa no tiene un CRS válido.')
    basin_reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    x, dx, _, y, _, dy = transform
    if (not reference.IsSame(basin_reference)
            or not math.isclose(dx, analysis.cell_width)
            or not math.isclose(-dy, analysis.cell_height)):
        raise ValueError('El MDT no coincide con la malla de la cuenca activa.')
    geometry = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
    if geometry is None or geometry.IsEmpty():
        raise ValueError('La divisoria activa está vacía.')
    xmin, xmax, ymin, ymax = geometry.GetEnvelope()
    left = max(0, math.floor((xmin - x) / dx + 1e-8))
    right = min(dem.RasterXSize, math.ceil((xmax - x) / dx - 1e-8))
    top = max(0, math.floor((ymax - y) / dy + 1e-8))
    bottom = min(dem.RasterYSize, math.ceil((ymin - y) / dy - 1e-8))
    if right <= left or bottom <= top:
        raise ValueError('La divisoria queda fuera del MDT.')
    return transform, (left, top, right - left, bottom - top)


def _origin(transform, left, top):
    x, dx, _, y, _, dy = transform
    return (x + left * dx, dx, 0., y + top * dy, 0., dy)


def _mask(transform, xsize, ysize, crs, analysis):
    mask = gdal.GetDriverByName('MEM').Create('', xsize, ysize, 1, gdal.GDT_Byte)
    if mask is None:
        raise ValueError('No se pudo reservar la máscara de la cuenca.')
    mask.SetGeoTransform(transform)
    mask.SetProjection(crs)
    _rasterize_basin_mask(mask, analysis.geometry_wkb, analysis.crs_wkt)
    return basin._read(mask.GetRasterBand(1)) != 0


def _direction_data(directions, window):
    left, top, width, height = window
    columns = min(width, directions.RasterXSize - left)
    rows = min(height, directions.RasterYSize - top)
    pointers = np.full((height, width), 255, dtype=np.uint8)
    if columns > 0 and rows > 0:
        data, valid = _band_data(directions.GetRasterBand(1), (left, top, columns, rows))
        valid &= np.isin(data, tuple(basin._VALID_CODES))
        pointers[:rows, :columns][valid] = data[valid]
    return pointers


def _elevation_data(dataset, window):
    band = dataset.GetRasterBand(1)
    values, valid = _band_data(band, window)
    values = values.astype(np.float32, copy=False)
    scale, offset = band.GetScale(), band.GetOffset()
    if scale is not None:
        values *= scale
    if offset is not None:
        values += offset
    return values, valid & np.isfinite(values)


def _compute_block(key, dem, directions, transform, window, inside, cancelled):
    left, top, width, height = window
    _, dx, _, _, _, dy = transform
    halo = {'geomorphons': GEOMORPHON_RADIUS, 'direction': 0, 'accumulation': 0}.get(key, 1)
    x0, y0 = max(left - halo, 0), max(top - halo, 0)
    x1, y1 = min(left + width + halo, dem.RasterXSize), min(top + height + halo, dem.RasterYSize)
    bordered = (x0, y0, x1 - x0, y1 - y0)
    rows = slice(top - y0, top - y0 + height)
    cols = slice(left - x0, left - x0 + width)
    if key in _DRAINAGE:
        from .terrain_drainage import compute_drainage_metric

        pointers = _direction_data(directions, bordered)
        if key == 'slope':
            values, valid = _elevation_data(dem, bordered)
            active = np.zeros(pointers.shape, dtype=bool)
            active[rows, cols] = inside
        else:
            values, valid = pointers, pointers != 255
            active = inside
        data = compute_drainage_metric(key, values, valid, pointers, dx, -dy,
                                       cancelled=cancelled, basin_mask=active)[rows, cols]
    else:
        from .terrain_morphometry import compute_terrain_metric

        values, valid = _elevation_data(dem, bordered)
        data = compute_terrain_metric(key, values, valid, dx, -dy, cancelled=cancelled)[rows, cols]
    data[~inside] = np.nan
    return data


def write_basin_product(key, dem_path, direction_path, analysis, directory, *, cancelled, progress,
                        slope_degrees=False):
    """Return a finished GeoTIFF path and display bounds. Every GDAL handle is worker-local."""
    product = PRODUCTS[key]
    degrees = key == 'slope' and slope_degrees
    dem = basin._open_raster(dem_path, 'MDT')
    transform, (left, top, width, height) = _window(dem, analysis)
    crs = dem.GetProjectionRef()
    directions = None
    if key in _DRAINAGE:
        directions = basin._open_raster(direction_path, 'direcciones D8')
        basin._aligned(directions, dem, same_dimensions=False)
    resolution = f'{transform[1]:g}x{-transform[5]:g}m'
    name = 'slope_degrees' if degrees else key
    target = Path(directory) / f'{name}_{resolution}_{uuid4().hex[:12]}.tif'
    staging = target.with_suffix('.partial.tif')
    categorical = key in _CATEGORICAL
    exact_count = key == 'accumulation'
    data_type = gdal.GDT_Byte if categorical else gdal.GDT_UInt32 if exact_count else gdal.GDT_Float32
    nodata = 255 if categorical else 0 if exact_count else -9999.
    xstep, ystep = (width, height) if exact_count else (1024, 512)
    total_blocks = math.ceil(width / xstep) * math.ceil(height / ystep)
    block_number = 0
    samples = []
    maximum = -np.inf
    output = band = None
    try:
        output = gdal.GetDriverByName('GTiff').Create(
            str(staging), width, height, 1, data_type,
            options=['TILED=YES', 'COMPRESS=DEFLATE', 'BIGTIFF=IF_SAFER'])
        if output is None:
            raise OSError('No se pudo crear el GeoTIFF de morfometría.')
        output.SetGeoTransform(_origin(transform, left, top))
        output.SetProjection(crs)
        band = output.GetRasterBand(1)
        band.SetNoDataValue(nodata)
        band.SetDescription(product.title)
        if product.unit:
            band.SetUnitType('degree' if degrees else product.unit.replace('⁻¹', '^-1'))
        for offset_y in range(0, height, ystep):
            for offset_x in range(0, width, xstep):
                basin._check_cancel(cancelled)
                x, y = left + offset_x, top + offset_y
                columns, rows = min(xstep, width - offset_x), min(ystep, height - offset_y)
                inside = _mask(_origin(transform, x, y), columns, rows, crs, analysis)
                data = None
                if inside.any():
                    result = _compute_block(key, dem, directions, transform, (x, y, columns, rows), inside, cancelled)
                    if degrees:
                        result = np.degrees(np.arctan(result / 100.))
                    valid = np.isfinite(result)
                    if valid.any():
                        maximum = max(maximum, float(np.max(result, where=valid, initial=0)))
                        stride = max(1, math.ceil(math.sqrt(rows * columns / 256)))
                        sample = result[::stride, ::stride]
                        sample = sample[np.isfinite(sample)]
                        samples.append(sample if sample.size else result[valid][:1])
                    data = np.where(valid, result, nodata)
                if data is None:
                    data = np.full(inside.shape, nodata, dtype=np.uint32 if exact_count else np.float32)
                if band.WriteArray(data, offset_x, offset_y) != gdal.CE_None:
                    raise OSError('No se pudo escribir el GeoTIFF de morfometría.')
                block_number += 1
                progress(block_number * 100. / total_blocks)
        basin._check_cancel(cancelled)
        if not samples:
            raise ValueError('No hay celdas válidas para este ráster en la divisoria activa.')
        limits = np.percentile(np.concatenate(samples), [2, 98])
        band = output = None
        staging.replace(target)
        return target, float(limits[0]), float(limits[1]), maximum
    finally:
        band = output = None
        staging.unlink(missing_ok=True)
