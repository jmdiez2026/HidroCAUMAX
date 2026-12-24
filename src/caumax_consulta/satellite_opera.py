"""Public OPERA numerical mosaics. Catalogued missing times stay missing."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
import xml.etree.ElementTree as ET

import numpy as np
from osgeo import gdal

ROOT = 'https://s3.r1.cloud.eumetsat.int/'
SOURCE_URL = 'https://eumetnet.github.io/openradardata-documentation/2-ORD-API-discovering-and-accessing-data'
PRODUCTS = tuple(
    dict(id=pid, label=label, kind='rate', resolution=2000, unit=unit,
         radar_institution='eumetnet', cadence=cadence, legend=SOURCE_URL,
         credit='© EUMETNET OPERA · CC BY 4.0', note=note)
    for pid, label, unit, cadence, note in (
        ('opera_rate', 'OPERA · Intensidad', 'mm/h', 'cada 15 min',
         'Intensidad instantánea. El mapa puede contener celdas sin detección.'),
        ('opera_acrr', 'OPERA · Acumulado', 'mm', '1 h, cada 15 min',
         'Lluvia en la hora anterior. Las ventanas publicadas cada 15 min se solapan.'),
    )
)
_CODES = {'opera_rate': 'RATE', 'opera_acrr': 'ACRR'}


def _request(resource, limit, cancel):
    if cancel():
        raise InterruptedError()
    request = Request(ROOT + resource, headers={'User-Agent': 'HidroCAUMAX QGIS'})
    with urlopen(request, timeout=22) as response:
        payload = bytearray()
        while True:
            if cancel():
                raise InterruptedError()
            chunk = response.read(64 * 1024)
            if not chunk:
                return payload
            payload.extend(chunk)
            if len(payload) > limit:
                raise ValueError('Respuesta excesiva del archivo de OPERA.')


def _key(stamp, code):
    return stamp.strftime('%Y/%m/%d/OPERA/COMP/OPERA@%Y%m%dT%H%M@0@') + code + '.tiff'


def _archive(day):
    return day.strftime('openradar-archive-%Y%m')


def search(product, bounds, start, end, cloud, cancel):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if not 0 <= (last - first).days < 62:
        raise ValueError('Selecciona un intervalo de hasta 62 días para consultar OPERA.')
    code = _CODES[product]
    recent = datetime.now(timezone.utc).date() - timedelta(days=1)
    scenes = {}
    day = first
    while day <= last:
        prefix = day.strftime('%Y/%m/%d/OPERA/COMP/OPERA@')
        pattern = re.compile(re.escape(prefix + day.strftime('%Y%m%dT')) +
                             r'(\d{4})@0@' + code + r'\.tiff')
        buckets = ('openradar-24h', _archive(day)) if day >= recent else (_archive(day),)
        for bucket in buckets:
            try:
                xml = ET.fromstring(_request(bucket + '/?' + urlencode({'prefix': prefix}),
                                             2 * 1024**2, cancel))
            except HTTPError as error:
                if error.code == 404 or (error.code == 403 and bucket == _archive(day)):
                    continue
                raise
            if xml.findtext('{*}IsTruncated') == 'true':
                raise ValueError('El inventario diario de OPERA devolvió una lista incompleta.')
            for item in xml.findall('.//{*}Key'):
                match = pattern.fullmatch(item.text or '')
                if match is None:
                    continue
                t = match[1]
                if int(t[:2]) >= 24 or t[2:] not in ('00', '15', '30', '45'):
                    continue
                stamp = f'{day.isoformat()}T{t[:2]}:{t[2:]}Z'
                scenes.setdefault(stamp, dict(date=stamp, product=product, bucket=bucket,
                                               detail=f'OPERA · {code}'))
        day += timedelta(days=1)
    return list(scenes.values())


def clip_numeric(src, grid, cancel, progress):
    if src is None or src.RasterCount != 1 or not src.GetProjection() or src.GetGeoTransform(can_return_null=True) is None:
        raise ValueError('El archivo de lluvia debe contener una banda numérica georreferenciada.')
    band = src.GetRasterBand(1)
    if band.GetColorInterpretation() not in (gdal.GCI_GrayIndex, gdal.GCI_Undefined):
        raise ValueError('El ráster contiene colores en lugar de valores numéricos de lluvia.')
    dst = gdal.GetDriverByName('MEM').Create('', grid['width'], grid['height'], 1, gdal.GDT_Float32)
    dst.SetProjection(grid['wkt'])
    dst.SetGeoTransform(grid['gt'])
    nodata = -9999.
    dst.GetRasterBand(1).SetNoDataValue(nodata)
    dst.GetRasterBand(1).Fill(nodata)
    if cancel():
        raise InterruptedError()
    if gdal.ReprojectImage(src, dst, src.GetProjection(), grid['wkt'], gdal.GRA_NearestNeighbour) != 0:
        raise ValueError('No se pudo reproyectar el ráster de lluvia.')
    if cancel():
        raise InterruptedError()
    data = dst.ReadAsArray()
    data[~np.isfinite(data) | (data < 0)] = np.nan
    if not np.any(np.isfinite(data)):
        raise ValueError('El ráster no tiene valores cuantificables en esta zona y hora UTC.')
    progress(100.)
    return data


@contextmanager
def open_native(product, scene, cancel, progress=lambda value: None):
    stamp = datetime.strptime(scene['date'], '%Y-%m-%dT%H:%MZ')
    if scene.get('product') != product or stamp.minute % 15:
        raise ValueError('Selecciona una hora UTC válida de OPERA.')
    bucket = scene.get('bucket')
    if bucket not in ('openradar-24h', _archive(stamp)):
        raise ValueError('Almacén de OPERA desconocido.')
    code = _CODES[product]
    try:
        data = _request(bucket + '/' + _key(stamp, code), 32 * 1024**2, cancel)
    except HTTPError as error:
        if bucket != 'openradar-24h' or error.code != 404:
            raise
        data = _request(_archive(stamp) + '/' + _key(stamp, code), 32 * 1024**2, cancel)
    progress(65.)
    path = f'/vsimem/hc-opera-{uuid4().hex}.tif'
    gdal.FileFromMemBuffer(path, bytes(data))
    try:
        source = gdal.OpenEx(path, gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
        if (source is None or not source.RasterCount or
                source.GetRasterBand(1).GetDescription() != code or
                source.GetMetadataItem('enddate') != stamp.strftime('%Y%m%d') or
                source.GetMetadataItem('endtime') != stamp.strftime('%H%M%S')):
            raise ValueError('La hora o la variable del GeoTIFF no corresponde al producto OPERA solicitado.')
        band = source.GetRasterBand(1)
        if band.GetOffset() not in (None, 0) or band.GetScale() not in (None, 1):
            raise ValueError('El GeoTIFF de OPERA contiene una escala numérica no esperada.')
        yield source
    finally:
        gdal.Unlink(path)


def fetch(product, scene, grid, mask_clouds, cancel, progress):
    with open_native(product, scene, cancel, progress) as source:
        # The second band is quality, never rain.
        rain = gdal.Translate('', source, format='MEM', bandList=[1])
        return clip_numeric(rain, grid, cancel, progress)
