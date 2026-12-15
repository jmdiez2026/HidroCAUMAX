"""Daily colour imagery from NASA GIBS, in the caller's exact projected grid.

WMS 1.1.1 follows longitude, latitude order. The dates come from its time extents,
including gaps. GIBS does not guarantee local coverage of a published day.
https://nasa-gibs.github.io/gibs-api-docs/access-basics/
"""
from datetime import date, timedelta
from http.client import HTTPException
import math
import struct
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
from xml.etree import ElementTree

import numpy as np
from osgeo import gdal, osr


_WMS = 'https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi'
# Nominal resolution of the image, per the EPSG:4326 WMTS TileMatrixSet.
# This is not a claim about the resolution of the underlying measurement.
_LAYERS = {
    'gibs_lst_day': 'MODIS_Aqua_Land_Surface_Temp_Day',
    'gibs_lst_night': 'MODIS_Aqua_Land_Surface_Temp_Night',
    'gibs_cloud_fraction': 'MODIS_Aqua_Cloud_Fraction_Day',
    'gibs_cloud_top': 'MODIS_Aqua_Cloud_Top_Temp_Day',
    'gibs_precipitation': 'IMERG_Precipitation_Rate',
    'gibs_snow': 'MODIS_Aqua_NDSI_Snow_Cover',
    'gibs_smap_observed': 'SMAP_L3_Passive_Enhanced_Day_Soil_Moisture',
    'gibs_smap_surface': 'SMAP_L4_Analyzed_Surface_Soil_Moisture',
    'gibs_smap_root': 'SMAP_L4_Analyzed_Root_Zone_Soil_Moisture',
}


def _product(key, label, metres, legend, description, category='weather', sampling=None):
    return dict(id=key, label=label, resolution=metres, kind='rgb', category=category,
                sampling=sampling or metres,
                note=f'NASA GIBS · Imagen en color, sin valores brutos. {description}',
                legend=f'https://gibs.earthdata.nasa.gov/legends/{legend}_H.png')


PRODUCTS = (
    _product('gibs_lst_day', 'Temperatura superficial de día · Aqua MODIS', 1000,
             'MODIS_Land_Surface_Temp', 'Temperatura de la superficie terrestre en K, con cielo despejado.'),
    _product('gibs_lst_night', 'Temperatura superficial de noche · Aqua MODIS', 1000,
             'MODIS_Land_Surface_Temp', 'Temperatura de la superficie terrestre en K, con cielo despejado.'),
    _product('gibs_cloud_fraction', 'Nubosidad diurna · Aqua MODIS', 2000,
             'MODIS_Cloud_Fraction', 'Fracción de cubierta nubosa en %.'),
    _product('gibs_cloud_top', 'Temperatura del tope nuboso · Aqua MODIS', 2000,
             'MODIS_Cloud_Top_Temp', 'Temperatura diurna del tope de las nubes en K.'),
    _product('gibs_precipitation', 'Tasa de precipitación · GPM IMERG', 2000,
             'GPM_Precipitation_Rate', 'Tasa en mm/h sobre una malla original de 0,1°. No equivale al acumulado diario.'),
    _product('gibs_snow', 'Cubierta de nieve NDSI · Aqua MODIS', 500,
             'MODIS_NDSI_Snow_Cover', 'Índice de nieve NDSI. La leyenda usa una escala de 1 a 100.'),
    _product('gibs_smap_observed', 'SMAP L3 · Humedad superficial observada', 9000,
             'SMAP_Soil_Moisture', 'Estimación radiométrica de humedad superficial en m³/m³. '
             'Producto diario en malla de 9 km: contexto regional, no detalle parcelario.',
             category='soil', sampling=8000),
    _product('gibs_smap_surface', 'SMAP L4 · Humedad superficial estimada', 9000,
             'SMAP_Analyzed_Soil_Moisture', 'Análisis con modelo y datos SMAP a las 12 UTC en m³/m³. '
             'Malla original de 9 km: contexto regional, no detalle parcelario.',
             category='soil', sampling=8000),
    _product('gibs_smap_root', 'SMAP L4 · Humedad zona radicular estimada', 9000,
             'SMAP_Analyzed_Soil_Moisture', 'Análisis con modelo y datos SMAP a las 12 UTC en m³/m³. '
             'Malla original de 9 km: contexto regional, no detalle parcelario.',
             category='soil', sampling=8000),
)
_BY_ID = {item['id']: item for item in PRODUCTS}
_CATALOGUE = None


def _check(cancel):
    if cancel():
        raise InterruptedError('Consulta a NASA GIBS cancelada.')


def _request(parameters, limit, cancel):
    _check(cancel)
    query = urlencode({'SERVICE': 'WMS', 'VERSION': '1.1.1', **parameters}, safe=':/,')
    request = Request(f'{_WMS}?{query}', headers={'User-Agent': 'HidroCAUMAX QGIS'})
    deadline = monotonic() + 40
    data = bytearray()
    try:
        with urlopen(request, timeout=20) as response:
            while True:
                _check(cancel)
                if monotonic() > deadline:
                    raise TimeoutError('Tiempo de espera agotado.')
                chunk = response.read(65536)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > limit:
                    raise ValueError('La respuesta de NASA GIBS supera el tamaño permitido.')
    except InterruptedError:
        raise
    except (OSError, HTTPException) as exc:
        _check(cancel)
        raise RuntimeError(f'No se pudo consultar NASA GIBS. {exc}') from exc
    _check(cancel)
    return bytes(data)


def _catalogue(cancel):
    """Reuse only parsed daily layer extents, never project or location data."""
    global _CATALOGUE
    _check(cancel)
    cache = _CATALOGUE
    if cache and monotonic() < cache[0]:
        return cache[1]
    raw = _request({'REQUEST': 'GetCapabilities'}, 8 * 1024**2, cancel)
    if b'<!ENTITY' in raw:
        raise ValueError('Respuesta XML de NASA GIBS no válida.')
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise ValueError('NASA GIBS no devolvió su catálogo de capas.') from exc
    layers = {}
    for layer in root.iter('Layer'):
        name = layer.findtext('Name')
        if name in _LAYERS.values():
            times = layer.findtext("Extent[@name='time']")
            if times:
                layers[name] = times
    _check(cancel)
    if not layers:
        raise ValueError('El catálogo de NASA GIBS no incluye las capas esperadas.')
    _CATALOGUE = monotonic() + 600, layers
    return layers


def _date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except (TypeError, ValueError):
        pass
    raise ValueError('Indica una fecha válida en formato AAAA-MM-DD.')


def _dates(product, start, end, cancel):
    if product not in _LAYERS:
        raise ValueError('Producto de NASA GIBS no reconocido.')
    first, last = _date(start), _date(end)
    if not 0 <= (last - first).days < 366:
        raise ValueError('Selecciona de 1 a 366 días consecutivos para NASA GIBS.')
    extent = _catalogue(cancel).get(_LAYERS[product])
    if not extent:
        raise ValueError('NASA GIBS no publica fechas para esta capa.')
    dates = set()
    for entry in extent.split(','):
        _check(cancel)
        fields = entry.strip().split('/')
        if len(fields) == 1:
            day = _date(fields[0])
            if first <= day <= last:
                dates.add(day.isoformat())
        elif len(fields) == 3 and fields[2] == 'P1D':
            a, b = max(first, _date(fields[0])), min(last, _date(fields[1]))
            dates.update((a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1))
        else:
            raise ValueError('La capa de NASA GIBS ya no tiene la frecuencia diaria esperada.')
    return sorted(dates, reverse=True)


def search(product, bounds, start, end, cloud, cancel):
    """Published dates inclusive. The daily mosaics have no scene-level cloud filter."""
    _check(cancel)
    west, south, east, north = bounds
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError('El área de consulta de NASA GIBS no es válida.')
    return [dict(date=day, product=product, detail='NASA GIBS · Cobertura local al descargar')
            for day in _dates(product, start, end, cancel)]


def _window(grid, metres):
    """Align the source to the GIBS 512 px tile matrix, with one pixel of margin."""
    width, height = grid['width'], grid['height']
    gt = grid['gt']
    if (not all(isinstance(n, int) and 1 <= n <= 8192 for n in (width, height))
            or width * height > 12_000_000 or len(gt) != 6 or not all(map(math.isfinite, gt))
            or gt[1] <= 0 or gt[5] >= 0 or gt[2] or gt[4]):
        raise ValueError('Malla de salida de NASA GIBS no válida o demasiado grande.')
    target, wgs = osr.SpatialReference(), osr.SpatialReference()
    if (target.ImportFromWkt(grid['wkt']) != 0 or not target.IsProjected()
            or not math.isclose(target.GetLinearUnits(), 1.) or wgs.ImportFromEPSG(4326) != 0):
        raise ValueError('Se requiere una malla proyectada en metros.')
    for crs in (target, wgs):
        crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform = osr.CoordinateTransformation(target, wgs)
    west, south, east, north = transform.TransformBounds(
        gt[0], gt[3] + gt[5] * height, gt[0] + gt[1] * width, gt[3], 21)
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError('No se puede proyectar esta malla en el ámbito de NASA GIBS.')
    step = 360. / (512 * {500: 160, 1000: 80, 2000: 40, 8000: 10}[metres])
    x0 = max(-180., (math.floor(west / step) - 1) * step)
    y0 = max(-90., (math.floor(south / step) - 1) * step)
    x1 = min(180., (math.ceil(east / step) + 1) * step)
    y1 = min(90., (math.ceil(north / step) + 1) * step)
    columns, rows = round((x1 - x0) / step), round((y1 - y0) / step)
    if max(columns, rows) > 2048:
        raise ValueError('La imagen de NASA GIBS es demasiado grande. Reduce la zona de consulta.')
    return (x0, y0, x1, y1), columns, rows, wgs.ExportToWkt()


def _decode(data, columns, rows):
    """Reject OGC exceptions and unexpected PNG layouts before allocating pixels."""
    if (len(data) < 33 or not data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
            or struct.unpack('>IIBB', data[16:26]) != (columns, rows, 8, 6)):
        raise ValueError('NASA GIBS no devolvió el mapa PNG en color con transparencia solicitado.')
    name = f'/vsimem/hidrocaumax_gibs_{uuid4().hex}.png'
    ds = None
    try:
        gdal.FileFromMemBuffer(name, data)
        ds = gdal.OpenEx(name, gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['PNG'])
        if ds is None or ds.RasterCount != 4:
            raise ValueError('No se pudo abrir la imagen de NASA GIBS.')
        return gdal.GetDriverByName('MEM').CreateCopy('', ds)
    finally:
        ds = None
        gdal.Unlink(name)


def fetch(product, scene, grid, mask_clouds, cancel, progress):
    """Return unmasked RGBA. Keep the native display palette and transparency."""
    _check(cancel)
    day = scene.get('date')
    if scene.get('product', product) != product or not _dates(product, day, day, cancel):
        raise ValueError('Esta fecha no figura en el catálogo del producto de NASA GIBS.')
    item = _BY_ID[product]
    box, width, height, wkt = _window(grid, item['sampling'])
    progress(10.)
    data = _request(dict(REQUEST='GetMap', LAYERS=_LAYERS[product], STYLES='', TIME=day,
                         SRS='EPSG:4326', BBOX=','.join(map(str, box)), WIDTH=width, HEIGHT=height,
                         FORMAT='image/png', TRANSPARENT='TRUE'), 20 * 1024**2, cancel)
    progress(65.)
    _check(cancel)
    src = _decode(data, width, height)
    x0, y0, x1, y1 = box
    src.SetProjection(wkt)
    src.SetGeoTransform((x0, (x1 - x0) / width, 0., y1, 0., (y0 - y1) / height))
    dst = gdal.GetDriverByName('MEM').Create('', grid['width'], grid['height'], 4, gdal.GDT_Byte)
    dst.SetProjection(grid['wkt'])
    dst.SetGeoTransform(grid['gt'])
    # GDAL treats PNG alpha as coverage. Without a marked destination alpha
    # band it would reproject RGB only and leave every output pixel transparent.
    for i in range(1, 5):
        dst.GetRasterBand(i).SetColorInterpretation(src.GetRasterBand(i).GetColorInterpretation())
    progress(75.)
    _check(cancel)
    if gdal.ReprojectImage(src, dst, wkt, grid['wkt'], gdal.GRA_NearestNeighbour) != 0:
        raise ValueError('No se pudo reproyectar la imagen de NASA GIBS.')
    _check(cancel)
    rgba = dst.ReadAsArray()
    if rgba is None or not np.any(rgba[3]):
        raise ValueError(f'{item["label"]} · {day}. No hay píxeles visibles en esta zona. Elige otra fecha.')
    progress(100.)
    return rgba
