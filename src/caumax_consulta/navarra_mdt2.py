"""Official Navarra IDENA WCS: native 2 m terrain, LiDAR 2024.

Use only the named bare-ground coverage, never the MDS or a resampled
lower-resolution product. Verify the service's grid and all output cells.
"""
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import URLError
from xml.etree import ElementTree as ET

from osgeo import gdal

from .dem_provider import MAX_CELLS, _aligned_grid, _bounds, _check, _epsg, _open_raster, _reference, _transform_bounds
from .local_mdt2 import prepare_local_mdt2

WCS_URL = 'https://idena.navarra.es/ogc/wcs'
COVERAGE_ID = 'IDENA.WCS__ELEVAC_Ras_MDT_2M'
PROVIDER = 'Gobierno de Navarra · IDENA MDT 2 m (2024)'
ATTRIBUTION = 'Obra derivada del MDT de Navarra 2024 · Gobierno de Navarra, IDENA, CC BY 4.0'
_CRS = 'http://www.opengis.net/def/crs/EPSG/0/25830'
# Bounding box advertised by IDENA. It is not a guarantee of valid pixels.
_FOOTPRINT = (539160.375, 4639999.625, 686574.375, 4796999.625)
_TILE_SIZE = 2000.
_MAX_TILE_BYTES = 16 * 1024**2
_MAX_TOTAL_BYTES = 448 * 1024**2
_MAX_TILES = 112
_NS = {'gml':'http://www.opengis.net/gml/3.2','wcs':'http://www.opengis.net/wcs/2.0'}


class NavarraMdt2Unavailable(ValueError):
    """No verified complete 2 m terrain is available for this window."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect())


def _contains(outer, inner):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def can_try_navarra_mdt2(bounds, crs_wkt):
    try:
        box = _transform_bounds(_bounds(bounds), _reference(crs_wkt, metric=True), _epsg(25830))
        return _contains(_FOOTPRINT, box)
    except (ValueError, RuntimeError, OverflowError):
        return False


def _url(operation, *parameters):
    return WCS_URL + '?' + urlencode([('SERVICE','WCS'),('VERSION','2.0.1'),
        ('REQUEST',operation),('COVERAGEID',COVERAGE_ID),*parameters])


def _request(url, path, limit, deadline, cancelled):
    _check(cancelled)
    time_left = deadline - monotonic()
    if time_left <= 0 or limit <= 0:
        raise NavarraMdt2Unavailable('Se ha superado el límite de tiempo o volumen del MDT de Navarra.')
    try:
        response = _OPENER.open(Request(url,headers={'User-Agent':'HidroCAUMAX-MDT02'}), timeout=min(20,time_left))
        with response, path.open('wb') as output:
            length = response.headers.get('Content-Length','')
            expected = int(length) if length.isdecimal() else None
            if expected is not None and expected > limit:
                raise NavarraMdt2Unavailable('La respuesta WCS de Navarra supera el tamaño permitido.')
            size = 0
            while True:
                _check(cancelled)
                if monotonic() > deadline:
                    raise NavarraMdt2Unavailable('Se ha agotado el tiempo de descarga del MDT de Navarra.')
                content = response.read(64 * 1024)
                if not content:
                    break
                size += len(content)
                if size > limit:
                    raise NavarraMdt2Unavailable('La respuesta WCS de Navarra supera el tamaño permitido.')
                output.write(content)
            if not size or (expected is not None and size != expected):
                raise NavarraMdt2Unavailable('Respuesta WCS de Navarra incompleta.')
            return size
    except (URLError, OSError) as error:
        # InterruptedError inherits OSError: preserve user cancellation.
        _check(cancelled)
        raise NavarraMdt2Unavailable('No se pudo acceder al MDT de Navarra: '+str(error)) from error


def _describe(path):
    try:
        root = ET.parse(path).getroot()
        description = root.find('wcs:CoverageDescription',_NS)
        if description is None or description.findtext('wcs:CoverageId',namespaces=_NS) != COVERAGE_ID:
            raise ValueError('Cobertura no identificada.')
        envelope = description.find('.//gml:Envelope',_NS)
        offsets = description.findall('.//gml:RectifiedGrid/gml:offsetVector',_NS)
        vectors = [tuple(map(float,v.text.split())) for v in offsets]
        if (envelope is None or envelope.get('srsName') != _CRS
                or envelope.get('axisLabels') != 'E N'
                or vectors != [(2.,0.),(0.,-2.)]):
            raise ValueError('La malla anunciada no es nativa de 2 m en EPSG:25830.')
        lower = tuple(map(float,envelope.findtext('gml:lowerCorner',namespaces=_NS).split()))
        upper = tuple(map(float,envelope.findtext('gml:upperCorner',namespaces=_NS).split()))
        return _bounds(lower+upper)
    except (ET.ParseError, AttributeError, TypeError, ValueError) as error:
        raise NavarraMdt2Unavailable('Metadatos del MDT de Navarra no válidos: '+str(error)) from error


def _windows(box, extent):
    """Disjoint request interiors with a 4 m source margin across seams."""
    west,south,east,north = box
    for i in range(math.ceil((east-west)/_TILE_SIZE)):
        for j in range(math.ceil((north-south)/_TILE_SIZE)):
            x,y = west+i*_TILE_SIZE,south+j*_TILE_SIZE
            yield (max(extent[0],x-4),max(extent[1],y-4),
                   min(extent[2],min(east,x+_TILE_SIZE)+4),
                   min(extent[3],min(north,y+_TILE_SIZE)+4))


def _validate_tile(path, request_bounds):
    ds = None
    try:
        ds = _open_raster(path)
        crs,gt = ds.GetSpatialRef(),ds.GetGeoTransform()
        if (not crs or not crs.IsSame(_epsg(25830)) or (gt[1],gt[2],gt[4],gt[5]) != (2.,0.,0.,-2.)
                or ds.RasterXSize>1020 or ds.RasterYSize>1020):
            raise ValueError('La respuesta no conserva la malla oficial de 2 m.')
        w,s,e,n = request_bounds
        actual = (gt[0],gt[3]-2*ds.RasterYSize,gt[0]+2*ds.RasterXSize,gt[3])
        if max(abs(a-b) for a,b in zip(actual,(w,s,e,n))) > 4:
            raise ValueError('La respuesta no corresponde a la ventana solicitada.')
        band = ds.GetRasterBand(1)
        if band.GetNoDataValue() is None or gdal.DataTypeIsComplex(band.DataType):
            raise ValueError('La respuesta no identifica las cotas NoData del terreno.')
    except (RuntimeError, ValueError) as error:
        raise NavarraMdt2Unavailable('Tesela WCS de Navarra inválida: '+str(error)) from error
    finally:
        ds = None


def prepare_navarra_mdt2(bounds,crs_wkt,destination,cancelled=lambda:False,progress=lambda n:None):
    _check(cancelled)
    aligned,width,height = _aligned_grid(_bounds(bounds),2.)
    reference = _reference(crs_wkt,metric=True)
    native = _transform_bounds(aligned,reference,_epsg(25830))
    if not _contains(_FOOTPRINT,native):
        raise NavarraMdt2Unavailable('El ámbito de cálculo excede el MDT oficial de Navarra.')
    if width*height>MAX_CELLS:
        raise ValueError('La extensión MDT02 supera el límite de celdas.')
    deadline = monotonic()+180
    progress(0)
    with TemporaryDirectory(prefix='hidrocaumax_navarra_mdt02_') as folder:
        folder = Path(folder)
        description = folder/'coverage.xml'
        _request(_url('DescribeCoverage'),description,128*1024,deadline,cancelled)
        extent = _describe(description)
        if not _contains(extent,native):
            raise NavarraMdt2Unavailable('La extensión no está íntegramente dentro de la cobertura WCS de Navarra.')
        windows = list(_windows(native,extent))
        if not windows or len(windows)>_MAX_TILES:
            raise NavarraMdt2Unavailable('La extensión requiere demasiadas teselas WCS del MDT de Navarra.')
        paths = []
        downloaded = 0
        progress(5)
        for i,window in enumerate(windows):
            path = folder/f'tile_{i}.tif'
            w,s,e,n = window
            url = _url('GetCoverage',('FORMAT','image/tiff'),
                       ('SUBSET',f'E({w:.6f},{e:.6f})'),('SUBSET',f'N({s:.6f},{n:.6f})'))
            downloaded += _request(url,path,min(_MAX_TILE_BYTES,_MAX_TOTAL_BYTES-downloaded),deadline,cancelled)
            _validate_tile(path,window)
            paths.append(path)
            progress(5+75*(i+1)/len(windows))
        return prepare_local_mdt2(paths,bounds,crs_wkt,destination,cancelled,
                                 lambda percent:progress(80+percent/5),
                                 provider=PROVIDER,attribution=ATTRIBUTION)
