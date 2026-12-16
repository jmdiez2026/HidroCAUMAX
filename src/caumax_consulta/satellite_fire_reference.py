"""Independent reference maps and public Copernicus EMS product discovery."""
from pathlib import Path
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import numpy as np
from osgeo import gdal, ogr, osr

EMS_API = 'https://rapidmapping.emergency.copernicus.eu/backend/dashboard-api/public-activations/'
EMS_HOST = 'rapidmapping.emergency.copernicus.eu'


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def ems_products(code, dates, bbox, cancel=lambda: False):
    """Retrieve product metadata for a known, public wildfire activation.

    Only delivered and feasible products overlapping the date interval and
    study footprint are returned. Coverage and product interpretation still
    need verification; no metadata is treated as a burned-area pixel label.
    """
    code = str(code).strip().upper()
    if not re.fullmatch(r'EMSR[0-9]{2,6}', code):
        raise ValueError('Introduce un código de activación EMSR válido.')
    if cancel():
        raise InterruptedError()
    request = Request(EMS_API + '?' + urlencode({'code': code}),
                      headers={'Accept': 'application/json', 'User-Agent': 'HidroCAUMAX QGIS'})
    try:
        with build_opener(_NoRedirect()).open(request, timeout=20) as response:
            payload = response.read(8 * 1024 * 1024 + 1)
    except OSError:
        raise ValueError('No se pudo consultar la API pública Copernicus EMS.') from None
    if len(payload) > 8 * 1024 * 1024:
        raise ValueError('Respuesta EMS demasiado grande.')
    try:
        data = json.loads(payload)
    except (ValueError, UnicodeError):
        raise ValueError('Respuesta JSON EMS no válida.') from None
    if not isinstance(data, dict) or not isinstance(data.get('results'), list):
        raise ValueError('La API EMS no ha devuelto activaciones reconocibles.')
    west, south, east, north = map(float, bbox)
    output = []
    for event in data['results']:
        if cancel():
            raise InterruptedError()
        if event.get('code') != code or event.get('sensitive') or not any(
                word in (str(event.get('category'))+' '+str(event.get('subCategory'))).lower()
                for word in ('fire', 'wildfire')):
            continue
        if not dates[0] <= str(event.get('eventTime', ''))[:10] <= dates[1]:
            continue
        for aoi in event.get('aois', []):
            for product in aoi.get('products', []):
                if not product.get('feasible') or product.get('type') not in ('DEL', 'GRA', 'FEP'):
                    continue
                version = product.get('version') or {}
                if version.get('statusCode') != 'F':
                    continue
                try:
                    footprint = ogr.CreateGeometryFromWkt(product.get('extent') or aoi['extent'])
                    left,right,bottom,top = footprint.GetEnvelope()
                except (TypeError, KeyError, AttributeError, RuntimeError):
                    continue
                if not (left < east and right > west and bottom < north and top > south):
                    continue
                link = product.get('downloadPath') or ''
                parsed = urlsplit(link)
                if (parsed.scheme != 'https' or parsed.netloc != EMS_HOST
                        or parsed.query or parsed.fragment or not parsed.path.startswith('/backend/'+code+'/')
                        or not parsed.path.endswith('.zip') or '..' in parsed.path):
                    continue
                output.append(dict(source='copernicus_ems', code=code, name=event.get('name'),
                                   aoi=aoi.get('name'), product=product.get('type'),
                                   version=version.get('number'), delivery=version.get('deliveryTime'),
                                   images=[{'sensor': p.get('sensorName'), 'date': p.get('acquisitionTime')}
                                           for p in product.get('images', [])],
                                   download_url=link))
    return output


def _rasterize(path, grid, layer_name=None):
    """Rasterize a user-selected polygon layer by target pixel centres."""
    path = Path(path)
    if not path.is_file() or path.suffix.lower() not in ('.gpkg', '.shp', '.geojson', '.json'):
        raise ValueError('Selecciona un archivo vectorial local GPKG, SHP o GeoJSON.')
    src = gdal.OpenEx(str(path), gdal.OF_VECTOR | gdal.OF_READONLY,
                      allowed_drivers=['GPKG', 'ESRI Shapefile', 'GeoJSON'])
    if src is None:
        raise ValueError('No se pudo abrir la cartografía vectorial.')
    lyr = src.GetLayerByName(layer_name) if layer_name else (src.GetLayer(0) if src.GetLayerCount() == 1 else None)
    if lyr is None or lyr.GetSpatialRef() is None:
        raise ValueError('La capa debe ser única (o nombrada) y tener un CRS definido.')
    target_crs = osr.SpatialReference()
    if target_crs.ImportFromWkt(grid['wkt']) != 0:
        raise ValueError('CRS de la malla no válido.')
    source_crs = lyr.GetSpatialRef().Clone()
    for crs in (source_crs, target_crs):
        crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform = osr.CoordinateTransformation(source_crs, target_crs)
    mem = (ogr.GetDriverByName('MEM') or ogr.GetDriverByName('Memory')).CreateDataSource('')
    target = mem.CreateLayer('area', target_crs, ogr.wkbUnknown)
    count = 0
    for f in lyr:
        geom = f.GetGeometryRef()
        if geom is None or geom.IsEmpty():
            continue
        geom = geom.Clone()
        if ogr.GT_Flatten(geom.GetGeometryType()) not in (ogr.wkbPolygon, ogr.wkbMultiPolygon) or not geom.IsValid():
            raise ValueError('Se requieren polígonos válidos de referencia.')
        if geom.Transform(transform) != 0:
            raise ValueError('No se pudo reproyectar el polígono de referencia.')
        feature = ogr.Feature(target.GetLayerDefn()); feature.SetGeometry(geom)
        if target.CreateFeature(feature) != 0:
            raise ValueError('No se pudo copiar el polígono de referencia.')
        count += 1
        if count > 100000:
            raise ValueError('Cartografía demasiado extensa; recórtala previamente.')
    if not count:
        raise ValueError('No hay polígonos en la referencia.')
    ds = gdal.GetDriverByName('MEM').Create('', grid['width'], grid['height'], 1, gdal.GDT_Byte)
    ds.SetGeoTransform(grid['gt']); ds.SetProjection(grid['wkt'])
    if gdal.RasterizeLayer(ds, [1], target, burn_values=[1]) != 0:
        raise ValueError('No se pudo rasterizar la referencia.')
    return ds.ReadAsArray().astype(bool)


def vector_reference(burned_path, surveyed_path, grid, *, burned_layer=None, surveyed_layer=None):
    """A positive perimeter is not a negative label outside surveyed coverage."""
    burned = _rasterize(burned_path, grid, burned_layer)
    surveyed = _rasterize(surveyed_path, grid, surveyed_layer)
    if not surveyed.any():
        raise ValueError('La cobertura evaluada no intersecta la malla.')
    if np.any(burned & ~surveyed):
        raise ValueError('El perímetro quemado contiene píxeles fuera de la cobertura evaluada.')
    reference = np.full(surveyed.shape, np.nan, np.float32)
    reference[surveyed] = burned[surveyed].astype(np.float32)
    return reference
