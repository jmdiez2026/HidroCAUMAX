"""Download the integrated PNOA LiDAR MDT02 tiles published for Castilla y León."""

import math
from http.client import HTTPException
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from osgeo import gdal

from .dem_provider import MAX_CELLS, _bounds, _epsg, _reference, _transform_bounds
from .local_mdt2 import LocalMdt2CoverageError, prepare_local_mdt2


REGIONAL_MDT2_INDEX = 'https://ss3.scayle.es/lidaroutput/LidarPNOA2_CyL_MDT02_BLOQUES2x2km_enConstruccion.txt'
REGIONAL_MDT2_CATALOGUE = 'https://open.scayle.es/dataset/modelo-digital-del-terreno-mdt02'
_PROVIDER = 'IGN / Junta de Castilla y León / ITACyL · SCAYLE'
_ATTRIBUTION = 'Obra derivada de MDT02LidarPNOA2 de IGN, Junta de Castilla y León e ITACyL, CC BY.'
_TILE_URL = re.compile(r'https://ss3\.scayle\.es/lidaroutput/mdt02/integrado/mdt02_([0-9]{3})_([0-9]{4})\.tiff')
_ASC_INDEXES = tuple('https://ss3.scayle.es/lidaroutput/LidarPNOA2_CyL_'+q+'_MDT02.txt'
                     for q in ('CE','NE','NW','SE'))
_ASC_URL = re.compile(r'https://ss3\.scayle\.es/lidaroutput/mdt02/(ce|ne|nw|se)/([0-9]{3})_([0-9]{4})\.asc')

# The EPSG:25830 and EPSG:25829 layer extents in the publisher's mallasLidarPNOA2_CyL.gpkg.
# Their easting ranges are disjoint, so the documented tile naming determines its UTM zone.
_SOURCE_EXTENTS = (
    (25829, (654000, 4438000, 800000, 4800000)),
    (25830, (164000, 4440000, 602000, 4790000)),
)
_STEP = 2
_TILE_SIZE = 2000
_TILE_PIXELS = _TILE_SIZE // _STEP
_MAX_INDEX_BYTES = 2 * 1024**2
_MAX_TILE_BYTES = 16 * 1024**2
_MAX_DOWNLOAD_BYTES = 448 * 1024**2
_MAX_TILE_COUNT = 112
_HTTP_TIMEOUT = 15
_DOWNLOAD_DEADLINE = 180


class RegionalMdt2Unavailable(ValueError):
    """The publisher has insufficient coverage for the requested window."""


class RegionalMdt2ServiceError(ConnectionError):
    """The regional catalogue or one of its listed files could not be used."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect())


def _windows(bounds, reference):
    for epsg, extent in _SOURCE_EXTENTS:
        west, south, east, north = _transform_bounds(bounds, reference, _epsg(epsg))
        window = (max(west, extent[0]), max(south, extent[1]), min(east, extent[2]), min(north, extent[3]))
        if window[0] < window[2] and window[1] < window[3]:
            yield epsg, window


def can_try_regional_mdt2(bounds, crs_wkt):
    """Check only whether the source footprints intersect, without accessing the network."""
    try:
        return bool(list(_windows(_bounds(bounds), _reference(crs_wkt, metric=True))))
    except (ValueError, RuntimeError, OverflowError):
        return False


def _remaining(deadline, cancelled):
    if cancelled():
        raise InterruptedError('Descarga del MDT02 cancelada.')
    left = deadline - monotonic()
    if left <= 0:
        raise RegionalMdt2ServiceError('La descarga del MDT02 regional ha superado el tiempo disponible.')
    return left


def _download(url, path, max_bytes, deadline, cancelled):
    if (url != REGIONAL_MDT2_INDEX and url not in _ASC_INDEXES
            and _TILE_URL.fullmatch(url) is None and _ASC_URL.fullmatch(url) is None):
        raise RegionalMdt2ServiceError('El enlace no pertenece al catálogo oficial de MDT02 regional.')
    timeout = min(_HTTP_TIMEOUT, _remaining(deadline, cancelled))
    request = Request(url, headers={'User-Agent': 'HidroCAUMAX-MDT02'})
    try:
        response = _OPENER.open(request, timeout=timeout)
    except (URLError, OSError, HTTPException) as error:
        raise RegionalMdt2ServiceError(f'No se pudo acceder al MDT02 regional: {error}') from error

    size = 0
    with response, path.open('wb') as output:
        declared_size = response.headers.get('Content-Length', '')
        expected = int(declared_size) if declared_size.isdecimal() else None
        if expected is not None and expected > max_bytes:
            raise RegionalMdt2ServiceError('La descarga del MDT02 regional supera el tamaño permitido.')
        while True:
            _remaining(deadline, cancelled)
            try:
                content = response.read(64 * 1024)
            except (OSError, HTTPException) as error:
                raise RegionalMdt2ServiceError(f'Se interrumpió la descarga del MDT02 regional: {error}') from error
            if not content:
                if expected is not None and size != expected:
                    raise RegionalMdt2ServiceError('La descarga del MDT02 regional quedó incompleta.')
                return size
            size += len(content)
            if size > max_bytes:
                raise RegionalMdt2ServiceError('La descarga del MDT02 regional supera el tamaño permitido.')
            output.write(content)


def _listed_tiles(manifest, windows, preferred_epsg):
    entries = {}
    for line in manifest.read_text(encoding='ascii', errors='replace').splitlines():
        if match := _TILE_URL.fullmatch(line.strip()):
            x, y = (int(value) * 1000 for value in match.groups())
            entries[x, y] = match.group()
    if not entries:
        raise RegionalMdt2ServiceError('El catálogo regional no devolvió un listado válido de teselas MDT02.')

    tiles = []
    # If two husos overlap, let the mosaic prefer native tiles of the output CRS.
    for epsg, (west, south, east, north) in sorted(windows, key=lambda window: window[0] == preferred_epsg):
        for column in range(math.floor(west / _TILE_SIZE), math.ceil(east / _TILE_SIZE)):
            for row in range(math.floor(south / _TILE_SIZE) + 1, math.ceil(north / _TILE_SIZE) + 1):
                x, y = column * _TILE_SIZE, row * _TILE_SIZE
                if url := entries.get((x, y)):
                    tiles.append((epsg, x, y, url))
    return tiles


def _set_tile_reference(path, epsg, x, y):
    raster = None
    try:
        raster = gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_UPDATE, allowed_drivers=['GTiff'])
        if (raster is None or raster.RasterCount != 1
                or (raster.RasterXSize, raster.RasterYSize) != (_TILE_PIXELS, _TILE_PIXELS)
                or raster.GetGeoTransform() != (x, _STEP, 0, y, 0, -_STEP)):
            raise RegionalMdt2ServiceError('Una tesela oficial no coincide con la cuadrícula regional MDT02.')
        reference = raster.GetSpatialRef()
        expected = _epsg(epsg)
        if reference is None or reference.IsLocal():
            # The integrated TIFFs may contain only an unnamed local CRS.
            # Restore the published zone in the temporary copy after checking all grid coordinates.
            if raster.SetSpatialRef(expected) != gdal.CE_None:
                raise RegionalMdt2ServiceError('No se pudo asignar el CRS documentado de la tesela MDT02.')
        elif not reference.IsSame(expected):
            raise RegionalMdt2ServiceError('El CRS de la tesela no coincide con el huso publicado para el MDT02.')
    except RuntimeError as error:
        raise RegionalMdt2ServiceError(f'No se pudo leer una tesela regional MDT02: {error}') from error
    finally:
        raster = None


def prepare_regional_mdt2(bounds, crs_wkt, destination, cancelled=lambda: False, progress=lambda n: None):
    """Fetch only intersecting 2 m tiles and assemble the same grid as local MDT02 files."""
    bounds = _bounds(bounds)
    reference = _reference(crs_wkt, metric=True)
    windows = list(_windows(bounds, reference))
    if not windows:
        raise RegionalMdt2Unavailable('La extensión está fuera de la cobertura regional publicada para el MDT02.')
    columns = math.ceil(bounds[2] / _STEP) - math.floor(bounds[0] / _STEP)
    rows = math.ceil(bounds[3] / _STEP) - math.floor(bounds[1] / _STEP)
    if columns * rows > MAX_CELLS:
        raise ValueError(f'La ventana MDT02 supera el límite de {MAX_CELLS:,} celdas.')
    preferred = 25829 if reference.IsSame(_epsg(25829)) else 25830

    deadline = monotonic() + _DOWNLOAD_DEADLINE
    progress(0)
    with TemporaryDirectory(prefix='hidrocaumax_mdt02_') as folder:
        temporary = Path(folder)
        manifest = temporary / 'inventario.txt'
        _download(REGIONAL_MDT2_INDEX, manifest, _MAX_INDEX_BYTES, deadline, cancelled)
        tiles = _listed_tiles(manifest, windows, preferred)
        if not tiles:
            raise RegionalMdt2Unavailable('El catálogo regional MDT02 no ofrece teselas en la extensión solicitada.')
        if len(tiles) > _MAX_TILE_COUNT:
            raise ValueError(f'La ventana MDT02 supera el límite de {_MAX_TILE_COUNT} teselas por descarga.')
        progress(5)
        downloaded = 0
        paths = []
        for index, (epsg, x, y, url) in enumerate(tiles, 1):
            path = temporary / f'mdt02_{epsg}_{x}_{y}.tif'
            limit = min(_MAX_TILE_BYTES, _MAX_DOWNLOAD_BYTES - downloaded)
            downloaded += _download(url, path, limit, deadline, cancelled)
            _set_tile_reference(path, epsg, x, y)
            paths.append(path)
            progress(5 + int(75 * index / len(tiles)))
        last_reported = 80

        def mosaic_progress(value):
            nonlocal last_reported
            percentage = 80 + int(value / 5)
            if percentage > last_reported:
                last_reported = percentage
                progress(percentage)

        try:
            return prepare_local_mdt2(paths, bounds, crs_wkt, destination, cancelled,
                                      mosaic_progress,
                                      provider=_PROVIDER, attribution=_ATTRIBUTION)
        except LocalMdt2CoverageError as error:
            raise RegionalMdt2Unavailable(str(error)) from error

def _listed_ascii_tiles(manifests, windows, preferred_epsg):
    """The same tile may be partial in several flights: keep every component."""
    entries = {}
    for manifest in manifests:
        for line in manifest.read_text(encoding='ascii',errors='replace').splitlines():
            match = _ASC_URL.fullmatch(line.strip())
            if match:
                x,y = int(match[2])*1000,int(match[3])*1000
                entries.setdefault((x,y),set()).add(match[0])
    if not entries:
        raise RegionalMdt2ServiceError('No se han obtenido listados válidos de los cuadrantes MDT02 en ASC.')
    tiles = []
    for epsg,(west,south,east,north) in sorted(windows,key=lambda w:w[0]==preferred_epsg):
        for col in range(math.floor(west/_TILE_SIZE),math.ceil(east/_TILE_SIZE)):
            for row in range(math.floor(south/_TILE_SIZE)+1,math.ceil(north/_TILE_SIZE)+1):
                x,y = col*_TILE_SIZE,row*_TILE_SIZE
                tiles.extend((epsg,x,y,url) for url in sorted(entries.get((x,y),())))
    return tiles


def _convert_ascii(source, destination, epsg, x, y):
    """The public ASC names encode the grid; do not guess the CRS from data."""
    raster = output = None
    try:
        raster = gdal.OpenEx(str(source),gdal.OF_RASTER,allowed_drivers=['AAIGrid'])
        if (raster is None or raster.RasterCount != 1
                or (raster.RasterXSize,raster.RasterYSize)!=(_TILE_PIXELS,_TILE_PIXELS)
                or raster.GetGeoTransform()!=(x,_STEP,0,y,0,-_STEP)
                or raster.GetRasterBand(1).GetNoDataValue() is None):
            raise RegionalMdt2ServiceError('Una hoja ASC oficial no coincide con la cuadrícula MDT02.')
        reference = raster.GetSpatialRef()
        expected = _epsg(epsg)
        if reference and not reference.IsLocal() and not reference.IsSame(expected):
            raise RegionalMdt2ServiceError('El CRS de la hoja ASC no coincide con el huso publicado.')
        output = gdal.Translate(str(destination),raster,format='GTiff',outputSRS=expected.ExportToWkt(),
                               creationOptions=['TILED=YES','COMPRESS=DEFLATE'])
        if output is None:
            raise RegionalMdt2ServiceError('No se ha podido convertir la hoja ASC del MDT02.')
    except RuntimeError as error:
        raise RegionalMdt2ServiceError('No se ha podido leer la hoja ASC de MDT02: '+str(error)) from error
    finally:
        output = raster = None


def prepare_ascii_mdt2(bounds, crs_wkt, destination, cancelled=lambda:False, progress=lambda n:None):
    """Fallback to the published CE, NE, NW and SE flight inventories."""
    bounds = _bounds(bounds)
    reference = _reference(crs_wkt,metric=True)
    windows = list(_windows(bounds,reference))
    if not windows:
        raise RegionalMdt2Unavailable('La extensión está fuera de los cuadrantes MDT02 publicados.')
    cols = math.ceil(bounds[2]/_STEP)-math.floor(bounds[0]/_STEP)
    rows = math.ceil(bounds[3]/_STEP)-math.floor(bounds[1]/_STEP)
    if cols*rows > MAX_CELLS:
        raise ValueError(f'La ventana MDT02 supera el límite de {MAX_CELLS:,} celdas.')
    _remaining(monotonic()+_DOWNLOAD_DEADLINE,cancelled)
    deadline = monotonic()+_DOWNLOAD_DEADLINE
    preferred = 25829 if reference.IsSame(_epsg(25829)) else 25830
    progress(0)
    with TemporaryDirectory(prefix='hidrocaumax_mdt02_asc_') as folder:
        folder = Path(folder)
        manifests = []
        errors = []
        for i,url in enumerate(_ASC_INDEXES):
            path = folder/f'index_{i}.txt'
            try:
                _download(url,path,_MAX_INDEX_BYTES,deadline,cancelled)
                manifests.append(path)
            except RegionalMdt2ServiceError as error:
                errors.append(str(error))
        if not manifests:
            raise RegionalMdt2ServiceError('No se pudo consultar ningún cuadrante MDT02: '+'; '.join(errors))
        tiles = _listed_ascii_tiles(manifests,windows,preferred)
        if not tiles:
            raise RegionalMdt2Unavailable('Los cuadrantes MDT02 publicados no ofrecen hojas para la extensión solicitada.')
        if len(tiles)>_MAX_TILE_COUNT:
            raise ValueError(f'La ventana MDT02 supera el límite de {_MAX_TILE_COUNT} hojas ASC.')
        progress(5)
        downloaded = 0
        paths = []
        for i,(epsg,x,y,url) in enumerate(tiles):
            source = folder/f'part_{i}.asc'
            target = source.with_suffix('.tif')
            downloaded += _download(url,source,min(32*1024**2,_MAX_DOWNLOAD_BYTES-downloaded),deadline,cancelled)
            _remaining(deadline,cancelled)
            _convert_ascii(source,target,epsg,x,y)
            source.unlink()
            paths.append(target)
            progress(5+75*(i+1)/len(tiles))
        try:
            return prepare_local_mdt2(paths,bounds,crs_wkt,destination,cancelled,
                lambda n:progress(80+n/5),provider=_PROVIDER+' · cuadrantes ASC',attribution=_ATTRIBUTION)
        except LocalMdt2CoverageError as error:
            raise RegionalMdt2Unavailable(str(error)) from error


def prepare_extended_regional_mdt2(bounds,crs_wkt,destination,cancelled=lambda:False,progress=lambda n:None):
    """Prefer integrated TIFF; use the other official sheets if coverage is incomplete."""
    try:
        return prepare_regional_mdt2(bounds,crs_wkt,destination,cancelled,progress)
    except (RegionalMdt2Unavailable,RegionalMdt2ServiceError) as incomplete:
        _remaining(monotonic()+_DOWNLOAD_DEADLINE,cancelled)
        try:
            return prepare_ascii_mdt2(bounds,crs_wkt,destination,cancelled,progress)
        except (RegionalMdt2Unavailable,RegionalMdt2ServiceError) as error:
            raise RegionalMdt2Unavailable(f'MDT02 TIFF: {incomplete} · Cuadrantes ASC: {error}') from error
