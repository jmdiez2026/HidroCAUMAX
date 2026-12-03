"""Read a bounded numerical subset from the official ISRIC SoilGrids mosaic."""
from math import ceil, floor, isfinite
from pathlib import Path
from time import monotonic
from uuid import uuid4

from osgeo import gdal, ogr, osr


_FRACTIONS = ('sand', 'silt', 'clay')
_BASE_URL = 'https://files.isric.org/soilgrids/latest/data'
_SOILGRIDS_CRS = '+proj=igh +datum=WGS84 +units=m +no_defs'
_CELL_SIZE = 250
_MAX_CELLS = 4_000_000
_NETWORK_OPTIONS = {
    'GDAL_DISABLE_READDIR_ON_OPEN': 'EMPTY_DIR',
    'CPL_VSIL_CURL_ALLOWED_EXTENSIONS': '.vrt,.tif',
    'GDAL_HTTP_CONNECTTIMEOUT': '8',
    'GDAL_HTTP_TIMEOUT': '15',
    'GDAL_HTTP_MAX_RETRY': '0',
}


def _coverage_bounds(analysis):
    geometry = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
    if geometry is None or geometry.IsEmpty():
        raise ValueError('La cuenca carece de una divisoria válida.')
    source = osr.SpatialReference()
    native = osr.SpatialReference()
    if source.ImportFromWkt(analysis.crs_wkt) != 0 or native.ImportFromProj4(_SOILGRIDS_CRS) != 0:
        raise ValueError('No se pudo interpretar la proyección de la cuenca o de SoilGrids.')
    for reference in (source, native):
        reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    xmin, xmax, ymin, ymax = geometry.GetEnvelope()
    operation = osr.CoordinateTransformation(source, native)
    bounds = operation.TransformBounds(xmin, ymin, xmax, ymax, 21)
    xmin, ymin, xmax, ymax = bounds
    wide, high = xmax - xmin, ymax - ymin
    if (not all(isfinite(coordinate) for coordinate in bounds)
            or min(wide, high) <= 0):
        raise ValueError('La extensión de la cuenca en SoilGrids no es válida.')
    # Allow for rounding to whole source cells before opening the remote mosaic.
    if (ceil(wide / _CELL_SIZE) + 1) * (ceil(high / _CELL_SIZE) + 1) > _MAX_CELLS:
        raise ValueError('La extensión de la cuenca excede el tamaño de descarga de SoilGrids.')
    return bounds, native


def download_soilgrids_coverage(analysis, fraction, destination, *, cancelled=lambda: False):
    """Save an aligned 250 m window in native units and with the original NoData."""
    if fraction not in _FRACTIONS:
        raise ValueError('La fracción de SoilGrids debe ser arena, limo o arcilla.')
    deadline = monotonic() + 90

    def check():
        if cancelled():
            raise InterruptedError('Descarga de SoilGrids cancelada.')
        if monotonic() >= deadline:
            raise TimeoutError('Se ha agotado el tiempo de descarga de SoilGrids.')

    check()
    (xmin, ymin, xmax, ymax), native = _coverage_bounds(analysis)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f'.soilgrids-{uuid4().hex}.tif')
    url = f'{_BASE_URL}/{fraction}/{fraction}_0-5cm_mean.vrt'
    previous = {key: gdal.GetThreadLocalConfigOption(key) for key in _NETWORK_OPTIONS}
    source = subset = None
    try:
        for key, value in _NETWORK_OPTIONS.items():
            gdal.SetThreadLocalConfigOption(key, value)
        source = gdal.OpenEx('/vsicurl/' + url, gdal.OF_RASTER | gdal.OF_READONLY,
                             allowed_drivers=['VRT'])
        check()
        if source is None or source.RasterCount != 1:
            raise ValueError('No se pudo leer el mosaico numérico oficial de SoilGrids.')
        x0, width, rotation_x, y0, rotation_y, height = source.GetGeoTransform()
        reference = source.GetSpatialRef()
        if ((width, rotation_x, rotation_y, height) != (_CELL_SIZE, 0, 0, -_CELL_SIZE)
                # The mosaic's legacy WKT omits the zero-valued parameters.
                or not reference or reference.ExportToProj4() != native.ExportToProj4()
                or source.GetRasterBand(1).DataType != gdal.GDT_Int16):
            raise ValueError('La cuadrícula de SoilGrids no coincide con el producto de 250 m.')
        left = max(0, floor((xmin - x0) / width))
        right = min(source.RasterXSize, ceil((xmax - x0) / width))
        top = max(0, floor((ymax - y0) / height))
        bottom = min(source.RasterYSize, ceil((ymin - y0) / height))
        if right <= left or bottom <= top:
            raise ValueError('La cuenca queda fuera de la cobertura de SoilGrids.')
        if (right - left) * (bottom - top) > _MAX_CELLS:
            raise ValueError('La extensión de la cuenca excede el tamaño de descarga de SoilGrids.')
        try:
            subset = gdal.Translate(
                str(temporary), source, format='GTiff',
                srcWin=(left, top, right - left, bottom - top),
                creationOptions=['TILED=YES', 'COMPRESS=DEFLATE'],
                callback=lambda *_: not cancelled() and monotonic() < deadline)
        except RuntimeError:
            check()
            raise
        check()
        if subset is None:
            raise ValueError('No se pudo descargar la ventana numérica de SoilGrids.')
        subset.GetRasterBand(1).SetUnitType('g/kg')
        subset.SetMetadataItem('SOURCE_URL', url)
        subset.FlushCache()
        subset = None
        check()
        temporary.replace(destination)
        return destination
    finally:
        subset = source = None
        temporary.unlink(missing_ok=True)
        for key, value in previous.items():
            gdal.SetThreadLocalConfigOption(key, value)
