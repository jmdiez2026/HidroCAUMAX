"""Delineation from the official D8 service or an aligned local D8 grid."""

from dataclasses import replace
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
import math

import numpy as np

from osgeo import gdal, osr

from .basin import _geotransform, _open_raster, _read, _spatial_reference
from .dem_hydrology import DemResult, _check, _memory_feasibility


MDD_URL = 'https://gis.miteco.gob.es/geoserver/agua/MDD25/wcs'
MDD_ATTRIBUTION = 'MITECO / CEDEX · Mapa de Direcciones de Drenaje 25 × 25 m'
_MDD_NODATA = 2147483647
_MDD_TRANSFORM = (-1005409.2908, 25., 0., 4859266.4492, 0., -25.)
_MDD_BLOCK_SIZE = 256
_MDD_DIRECTIONS = {value: value for value in (0, 1, 2, 4, 8, 16, 32, 64, 128)}
# CEDEX defines 3 as a terminal sink in the raster catalogue.
_MDD_DIRECTIONS[3] = 0


def _reference(epsg):
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(epsg)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


def transform_point(x, y, source, target):
    """Use conventional X/Y order for click coordinates in either CRS."""
    source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    if source.IsSame(target):
        return x, y
    tx, ty, _ = osr.CoordinateTransformation(source, target).TransformPoint(x, y)
    if not (math.isfinite(tx) and math.isfinite(ty)):
        raise ValueError('No se puede proyectar el punto sobre la red D8.')
    return tx, ty


class MitecoD8:
    """Read exact native windows from the WCS instead of a nationwide download."""

    RasterXSize = XSize = 85293
    RasterYSize = YSize = 70221
    RasterCount = 1

    def __init__(self, cancelled=lambda: False):
        self.cancelled = cancelled
        self.crs = _reference(25830)

    def GetGeoTransform(self, can_return_null=False):
        return _MDD_TRANSFORM

    def GetProjectionRef(self):
        return self.crs.ExportToWkt()

    def GetRasterBand(self, index):
        if index != 1:
            raise ValueError('La red D8 oficial consta de una banda.')
        return self

    def GetBlockSize(self):
        return _MDD_BLOCK_SIZE, _MDD_BLOCK_SIZE

    def GetNoDataValue(self):
        return _MDD_NODATA

    def GetMaskFlags(self):
        return gdal.GMF_NODATA

    def ReadAsArray(self, col, row, width, height):
        _check(self.cancelled)
        origin_x, step, _, origin_y, _, _ = _MDD_TRANSFORM
        left, top = origin_x+col*step, origin_y-row*step
        query = urlencode([
            ('service', 'WCS'), ('version', '2.0.1'), ('request', 'GetCoverage'),
            ('coverageId', 'agua__MDD25'), ('format', 'image/tiff'),
            ('subset', f'E({left:.4f},{left+width*step:.4f})'),
            ('subset', f'N({top-height*step:.4f},{top:.4f})'),
        ])
        request = Request(MDD_URL+'?'+query, headers={'User-Agent': 'HidroCAUMAX QGIS'})
        limit = 2*1024**2
        try:
            with urlopen(request, timeout=25) as response:
                payload = response.read(limit+1)
        except (URLError, TimeoutError, OSError) as exc:
            _check(self.cancelled)
            raise ConnectionError('No se ha podido leer la red D8 de MITECO.') from exc
        _check(self.cancelled)
        if not payload or len(payload) > limit or payload[:4] not in (b'II*\0', b'MM\0*'):
            raise ValueError('El servicio D8 no ha devuelto un GeoTIFF válido.')
        virtual = f'/vsimem/hidrocaumax_d8_{uuid4().hex}.tif'
        gdal.FileFromMemBuffer(virtual, payload)
        raster = None
        try:
            raster = _open_raster(virtual, 'direcciones D8 oficiales')
            expected = (left, step, 0., top, 0., -step)
            if ((raster.RasterXSize, raster.RasterYSize) != (width, height)
                    or not _spatial_reference(raster, 'direcciones D8').IsSame(self.crs)
                    or any(not math.isclose(value, target, rel_tol=0., abs_tol=1e-6)
                           for value, target in zip(_geotransform(raster, 'direcciones D8'), expected))):
                raise ValueError('El servicio D8 devolvió un bloque fuera de su malla nativa.')
            band = raster.GetRasterBand(1)
            if band.GetNoDataValue() != _MDD_NODATA:
                raise ValueError('El servicio D8 cambió su código de celdas sin cobertura.')
            values = band.ReadAsArray()
            band = None
            return values
        finally:
            raster = None
            gdal.Unlink(virtual)


def _suggest_outlet(source, basin, x, y, cancelled):
    from .continuous_d8_outlet import OutletChoiceRequired, nearby_outlet
    from .dem_hydrology import _flow_accumulation_data

    outlet = basin.outlet
    area = basin.cell_count*outlet.width*outlet.height
    grid = _geotransform(source, 'direcciones D8')
    band = source.GetRasterBand(1)
    radius = math.ceil(1600/outlet.width)
    col, row = max(0, outlet.col-radius), max(0, outlet.row-radius)
    width = min(source.RasterXSize-col, outlet.col+radius+1-col)
    height = min(source.RasterYSize-row, outlet.row+radius+1-row)
    try:
        data = _read(band, col, row, width, height)
    except (ConnectionError, RuntimeError, ValueError):
        # The comparison is optional. Its local window can fail even when
        # the contributing cells at the exact click were fully verified.
        _check(cancelled)
        return
    if isinstance(source, MitecoD8):
        data[data == 3] = 0
    valid = np.isin(data, (0, 1, 2, 4, 8, 16, 32, 64, 128))
    if band.GetNoDataValue() is not None:
        valid &= data != band.GetNoDataValue()
    if band.GetMaskFlags() not in (gdal.GMF_ALL_VALID, gdal.GMF_NODATA):
        valid &= band.GetMaskBand().ReadAsArray(col, row, width, height) != 0
    try:
        counts = _flow_accumulation_data(data, valid, cancelled)
    except ValueError:
        # An unrelated cycle in the preview rectangle does not invalidate
        # the already verified upstream catchment.
        return
    transform = (grid[0]+col*grid[1], grid[1], 0., grid[3]+row*grid[5], 0., grid[5])
    suggestion = nearby_outlet(counts, transform, x, y)
    if suggestion:
        crs = _spatial_reference(source, 'direcciones D8')
        sx, sy = transform_point(suggestion.x, suggestion.y, crs, _reference(25830))
        raise OutletChoiceRequired(replace(suggestion, x=sx, y=sy), area)


def delineate(x, y, directory, cancelled, publish, *, d8_path=None, suggest_outlet=False, persist_vectors=True):
    """Trace first, then acquire elevations only for the resulting footprint."""
    from .continuous_d8_dem import download_basin_dem
    from .continuous_d8_grid import trace_basin, write_directions
    from .free_basin_products import build_layers
    from .terrain import analyze_basin

    source = _open_raster(d8_path, 'direcciones D8 locales') if d8_path else MitecoD8(cancelled)
    crs = _spatial_reference(source, 'direcciones D8')
    x, y = transform_point(x, y, _reference(25830), crs)
    source_name = Path(d8_path).name if d8_path else MDD_ATTRIBUTION
    text = 'Siguiendo la red D8 aguas arriba…'
    publish(text, 0)
    try:
        basin = trace_basin(source, x, y, cancelled,
            lambda count: publish(f'{text} {count:,} celdas', min(28., 4.*math.log10(1+count))),
            encoding='esri' if d8_path else _MDD_DIRECTIONS)
        if suggest_outlet:
            _suggest_outlet(source, basin, x, y, cancelled)
    except ValueError as exc:
        if d8_path is None and ('sin cobertura' in str(exc) or 'NoData' in str(exc)):
            raise ValueError(f'{exc} La red pública de MITECO solo cubre territorio español. '
                             'Para esta cuenca usa un D8 local que incluya toda la cabecera.') from exc
        raise
    finally:
        source = None

    window_cells = basin.mask.size
    memory = _memory_feasibility(window_cells, window_cells)
    if not memory['feasible']:
        raise ValueError('La ventana de la cuenca no cabe en memoria. '+memory['reason'])
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    d8 = write_directions(directory/'d8_cuenca.tif', basin, cancelled,
                          metadata={'D8_PROVIDER': source_name})
    dem = download_basin_dem(basin, directory/'mdt_cuenca.tif', cancelled,
        lambda percent: publish('Descargando elevaciones de la cuenca y su halo…', 30+.31*percent))
    publish('Calculando la morfometría y el perfil…', 62)
    analysis = analyze_basin(d8, dem, x, y, cancelled=cancelled,
                             follow_d8_course=True,
                             progress=lambda count: publish('Calculando el perfil D8…',
                                                            min(79., 62+17*count/basin.cell_count)))
    if (analysis.cell_count != basin.cell_count or analysis.touches_boundary
            or analysis.diagnostics.get('tri_excluded_cells', 0)):
        raise ValueError('La divisoria analizada o sus cotas no cubren la cuenca completa de la red D8.')
    metadata = {'engine': source_name, 'native_resolution': (basin.outlet.width, basin.outlet.height),
                'precomputed_d8': True, 'raster_boundary_touched': False,
                'basin_cells': basin.cell_count, 'outlet_snapped_to_channel': False,
                'memory_feasibility': memory}
    analysis = replace(analysis, diagnostics=dict(analysis.diagnostics, dem_hydrology=metadata),
                       notes=(*analysis.notes, f'D8 precalculado. Fuente {source_name}. '
                              'Elevaciones descargadas después de delimitar la cuenca.'))
    return build_layers(DemResult(analysis, str(d8), str(dem), metadata), directory, cancelled, publish,
                        persist_vectors=persist_vectors)
