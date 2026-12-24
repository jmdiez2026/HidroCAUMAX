"""Load EURADCLIM accumulations obtained from the Copernicus CDS."""
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
from osgeo import gdal, osr

from .satellite_opera import clip_numeric

SOURCE_URL = 'https://cds.climate.copernicus.eu/datasets/insitu-gridded-observations-euradclim?tab=download'
FIRST = date(2013, 1, 1)
LAST = date(2025, 12, 31)
PRODUCTS = tuple(
    dict(id=f'euradclim_{hours}h', label='EURADCLIM · Lluvia ajustada', kind='rate',
         resolution=2000, unit='mm', radar_institution='copernicus', cadence=f'{hours} h, cada hora',
         legend=SOURCE_URL, credit='© Copernicus C3S · KNMI · EURADCLIM · CC BY 4.0',
         note=f'Acumulado de {hours} h ajustado con pluviómetros. Descarga el archivo en CDS e impórtalo aquí.')
    for hours in (1, 24)
)


def search(product, bounds, start, end, cloud, cancel):
    """Offer the nominal CDS clock hours. A local file verifies actual availability."""
    first = max(FIRST, date.fromisoformat(start))
    last = min(LAST, date.fromisoformat(end))
    if (last - first).days >= 366:
        raise ValueError('Selecciona un intervalo de hasta 366 días para EURADCLIM.')
    scenes = []
    while first <= last:
        if cancel():
            raise InterruptedError()
        scenes.extend(dict(date=f'{first}T{h:02d}:00Z', product=product,
                           detail='Hora de fin del acumulado · Archivo CDS') for h in range(24))
        first += timedelta(days=1)
    return scenes


def _odim(ds, stamp, hours):
    """Decode a numeric ODIM accumulation from its published coordinates and scaling."""
    metadata = ds.GetMetadata()
    prefix = 'dataset1_what_'
    end = metadata.get(prefix + 'enddate', '') + metadata.get(prefix + 'endtime', '')
    start = metadata.get(prefix + 'startdate', '') + metadata.get(prefix + 'starttime', '')
    if end != stamp.strftime('%Y%m%d%H%M%S') or start != (stamp - timedelta(hours=hours)).strftime('%Y%m%d%H%M%S'):
        raise ValueError('La fecha UTC o la duración del archivo ODIM no coincide con la selección.')
    rain_prefix = 'dataset1_data1_what_'
    if metadata.get(rain_prefix + 'quantity') != 'ACRR':
        raise ValueError('El archivo ODIM seleccionado no contiene acumulación de lluvia.')
    if ds.GetDriver().ShortName == 'HDF5Image':
        rain = ds
    else:
        name = next((name for name, _ in ds.GetSubDatasets()
                     if name.endswith('://dataset1/data1/data')), None)
        if not name:
            raise ValueError('Falta la matriz de lluvia en el archivo ODIM.')
        rain = gdal.Open(name)
    try:
        band = rain.GetRasterBand(1)
        raw = band.ReadAsArray()
        where = 'where_'
        crs = osr.SpatialReference()
        crs.ImportFromProj4(metadata[where + 'projdef'])
        crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        wgs = osr.SpatialReference()
        wgs.ImportFromEPSG(4326)
        wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        transform = osr.CoordinateTransformation(wgs, crs)
        x, y, _ = transform.TransformPoint(float(metadata[where + 'LL_lon']),
                                            float(metadata[where + 'LL_lat']))
        dx = float(metadata[where + 'xscale'])
        dy = float(metadata[where + 'yscale'])
        gain = float(metadata[rain_prefix + 'gain'])
        offset = float(metadata[rain_prefix + 'offset'])
        missing = float(metadata[rain_prefix + 'nodata'])
        undetect = float(metadata[rain_prefix + 'undetect'])
    except (KeyError, TypeError, ValueError, RuntimeError) as error:
        raise ValueError('Faltan metadatos de proyección o escala de EURADCLIM.') from error
    values = raw.astype(np.float32) * gain + offset
    values[(raw == missing) | (raw == undetect)] = np.nan
    raster = gdal.GetDriverByName('MEM').Create('', rain.RasterXSize, rain.RasterYSize, 1, gdal.GDT_Float32)
    raster.SetProjection(crs.ExportToWkt())
    raster.SetGeoTransform((x, dx, 0, y + dy * rain.RasterYSize, 0, -dy))
    raster.GetRasterBand(1).WriteArray(values)
    return raster


def fetch_local(product, scene, grid, path, cancel, progress):
    if cancel():
        raise InterruptedError()
    stamp = datetime.strptime(scene['date'], '%Y-%m-%dT%H:%MZ')
    if scene.get('product') != product or stamp.minute or not FIRST <= stamp.date() <= LAST:
        raise ValueError('Selecciona una hora UTC válida de EURADCLIM.')
    hours = 1 if product == 'euradclim_1h' else 24
    ds = gdal.OpenEx(str(path), gdal.OF_READONLY | gdal.OF_RASTER,
                     allowed_drivers=['HDF5', 'HDF5Image', 'GTiff'])
    if ds is None:
        raise ValueError('Abre un archivo HDF5 ODIM de CDS o un GeoTIFF numérico convertido a mm.')
    if Path(path).suffix.lower() in ('.h5', '.hdf5') and ds.GetDriver().ShortName in ('HDF5', 'HDF5Image'):
        ds = _odim(ds, stamp, hours)
    elif ds.RasterCount == 1:
        band = ds.GetRasterBand(1)
        if band.GetScale() not in (0, 1, None) or band.GetOffset() not in (0, None):
            raise ValueError('Convierte el GeoTIFF a valores físicos en mm antes de importarlo.')
        if band.GetUnitType().strip().lower() not in ('', 'mm', 'millimeters', 'millimetres'):
            raise ValueError('El GeoTIFF debe expresar precipitación acumulada en mm.')
    return clip_numeric(ds, grid, cancel, progress)
