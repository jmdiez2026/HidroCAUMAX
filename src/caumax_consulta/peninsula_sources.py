"""Windowed access to public bare-earth models with 0.5, 1 or 2 m native cells."""
from contextlib import contextmanager
from functools import partial
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic

import numpy as np
from osgeo import gdal

from .dem_provider import (_aligned_grid, _check, _epsg, _open_raster,
                           _reference, _transform_bounds)
from .local_mdt2 import _blocks, _new_raster, _window_info, prepare_local_mdt2
from .national_mdt2 import _envelope, _features, _read

_ICGC_BASE = ('https://datacloud.icgc.cat/datacloud/model-elevacions-terreny/tif_unzip/'
              'model-elevacions-terreny-lidar-catalunya-')
_ICGC = _ICGC_BASE + '2m-2008-2011.tif'
_ICGC_COGS = {
    2.: (_ICGC, '2008-2011'),
    1.: (_ICGC_BASE + '1m-2021-2023.tif', '2021-2023'),
    .5: (_ICGC_BASE + '50cm-2021-2023.tif', '2021-2023'),
}
_ICGC_URLS = frozenset(url for url, _ in _ICGC_COGS.values())
_REDIAM = ('https://portalrediam.cica.es/repositorio/01_CARACTERIZACION_TERRITORIO/'
           '07_BASES_REF_ELEV/01_ELEVACIONES/01_PROYECTOS_REGIONALES/'
           '2020_AND_PNOA_LIDAR_V226_el/InfGeografica/InfRaster/MDT/ETRS89_h30_Horto/'
           'COG/Mos_1m/Mos_MDT_1m_COG.tif')
_EUS = ('https://www.geo.euskadi.eus/geoeuskadi/services/U11/WCS_KARTOGRAFIA/MapServer/'
        'WCSServer?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage'
        '&COVERAGE=MDT_LIDAR_1M_EGUNERATUENA_MAS_ACTUALIZADA&CRS=EPSG:25830')
_ICV = 'https://terramapas.icv.gva.es/030201_'
_LIMIT = 448 * 1024**2


def public_sources(box, output_step=2):
    """Use extents only for routing. Never assume that they imply coverage."""
    x0, y0, x1, y1 = box
    x, y = (x0+x1)/2, (y0+y1)/2
    if output_step in _ICGC_COGS and 735000 < x < 1110000 and 4470000 < y < 4800000:
        url, survey = _ICGC_COGS[output_step]
        yield partial(_prepare, f'ICGC · Catalunya, LiDAR {survey}', output_step, url,
                      output_step=output_step)
    if output_step not in (1, 2):
        return
    if 455000 < x < 610000 and 4690000 < y < 4820000:
        yield partial(_prepare, 'Gobierno Vasco · geoEuskadi, MDT LiDAR', 1, _EUS, output_step=output_step)
    if 96500 < x < 625000 and 3980000 < y < 4291000:
        yield partial(_prepare, 'Junta de Andalucía · REDIAM, PNOA LiDAR 2020-2021', 1, _REDIAM, output_step=output_step)
    if 595000 < x < 810000 and 4180000 < y < 4530000:
        yield partial(_prepare, 'Institut Cartogràfic Valencià · MDT 2015-2017', 1, _ICV, output_step=output_step)


@contextmanager
def _http_settings():
    # Keep GDAL settings private to the worker. Prevent sidecar and directory probes.
    config = dict(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_TIMEOUT='25',
                  GDAL_HTTP_CONNECTTIMEOUT='8', GDAL_HTTP_MULTIRANGE='SERIAL',
                  CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif,.TIF')
    previous = {k: gdal.GetThreadLocalConfigOption(k) for k in config}
    try:
        for key, value in config.items():
            gdal.SetThreadLocalConfigOption(key, value)
        yield
    finally:
        for key, value in previous.items():
            gdal.SetThreadLocalConfigOption(key, value)


def _icv_urls(box, cancelled):
    # Reconstruct first-party links from validated sheet identifiers. Never open
    # a URL provided directly by the WFS.
    for year, zone, south, north in (('2017','PCAS',4380000,4530000),
                                     ('2015','PVAL',4280000,4440000),
                                     ('2016','PALI',4180000,4330000)):
        if box[1] >= north or box[3] <= south:
            continue
        code = year + zone + '0100'
        catalog = (_ICV + code + '_hojas?SERVICE=WFS&VERSION=1.1.0&REQUEST=GetFeature'
                   '&TYPENAME=distribucion_descargas&SRSNAME=EPSG:25830&BBOX='
                   + _envelope(box) + ',EPSG:25830&OUTPUTFORMAT=application/json;%20subtype=geojson')
        for feature in _features(catalog, cancelled):
            if not isinstance(feature, dict) or not isinstance(feature.get('properties'), dict):
                continue
            props = feature['properties']
            sheet = str(props.get('hoja', ''))
            if not re.fullmatch(r'[0-9]{4}[A-Z]?', sheet):
                continue
            url = (f'https://descargas.icv.gva.es/dcd/03_mde/02_mdt/{year}_{zone}_0100/'
                   f'01_Malla/01_25830_01_Hoja_CV50_03_TIF/030201_MDT_{code}_25830_01_Hoja_CV50_{sheet}.tif')
            if props.get('link_tif') == url:
                yield url


def _euskadi(box, folder, cancelled, progress):
    (west, south, east, north), _, _ = _aligned_grid(box, 1)
    tiles = [(x, y, min(east,x+2048), min(north,y+2048))
             for x in range(west,east,2048) for y in range(south,north,2048)]
    if len(tiles) > 48:
        raise ValueError('Demasiadas teselas de geoEuskadi para esta extensión.')
    for i, tile in enumerate(tiles):
        path = folder / f'eus{i}.tif'
        url = _EUS + '&BBOX=' + _envelope(tile) + '&RESX=1&RESY=1&FORMAT=GeoTIFF'
        path.write_bytes(_read(url, 24 * 1024**2, cancelled, timeout=30))
        ds = _open_raster(path)
        x, y, right, top = tile
        if (ds.RasterXSize != right-x or ds.RasterYSize != top-y
                or not _reference(ds.GetProjection(), metric=True).IsSame(_epsg(25830))
                or not np.allclose(ds.GetGeoTransform(), (x,1,0,top,0,-1), atol=1e-5, rtol=0)):
            raise ValueError('geoEuskadi devolvió una malla distinta a la solicitada.')
        # The WCS fills cells outside the survey with zero without a NoData
        # tag. A zero here cannot be distinguished from actual sea level.
        values = ds.GetRasterBand(1).ReadAsArray()
        if values is None or not np.isfinite(values).all() or np.any(values == 0):
            raise ValueError('geoEuskadi contiene cotas sin cobertura comprobable o a nivel del mar.')
        ds = None
        progress(100*(i+1)/len(tiles))
        yield path


def _strips(ds, url, path, window, cancelled, progress, budget):
    """Read adjacent compressed ICV scanlines together, without fetching a whole sheet."""
    x, y, width, height = window
    src = ds.GetRasterBand(1)
    if (src.GetBlockSize() != [ds.RasterXSize,1] or src.DataType != gdal.GDT_Float32
            or src.GetNoDataValue() != -9999 or src.GetScale() not in (None,1)
            or src.GetOffset() not in (None,0)):
        raise ValueError('Ha cambiado el formato de la hoja de elevaciones del ICV.')
    raster = gdal.GetDriverByName('GTiff').Create(str(path),width,height,1,gdal.GDT_Float32,
                                                  options=['TILED=YES','COMPRESS=DEFLATE'])
    gt = ds.GetGeoTransform()
    raster.SetGeoTransform((gt[0]+x,1,0,gt[3]-y,0,-1))
    raster.SetProjection(ds.GetProjection())
    band = raster.GetRasterBand(1)
    band.SetNoDataValue(-9999)
    stream = gdal.VSIFOpenL(url, 'rb')
    if not stream:
        raise ValueError('No se pudo leer el MDT del ICV.')
    try:
        for row in range(y, y+height, 64):
            _check(cancelled)
            count = min(64, y+height-row)
            last = row+count-1
            start = int(src.GetMetadataItem(f'BLOCK_OFFSET_0_{row}', 'TIFF') or 0)
            end = (int(src.GetMetadataItem(f'BLOCK_OFFSET_0_{last}', 'TIFF') or 0)
                   + int(src.GetMetadataItem(f'BLOCK_SIZE_0_{last}', 'TIFF') or 0))
            size = end-start
            if start <= 0 or not 0 < size <= min(budget[0], 12*1024**2):
                raise ValueError('La hoja ICV supera el límite de descarga parcial.')
            budget[0] -= size
            if gdal.VSIFSeekL(stream,start,0) or len(gdal.VSIFReadL(1,size,stream)) != size:
                raise ValueError('Descarga incompleta del MDT del ICV.')
            values = src.ReadAsArray(x,row,width,count)
            if values is None or band.WriteArray(values,0,row-y) != gdal.CE_None:
                raise ValueError('Error de lectura de la hoja del ICV.')
            progress(100*(row+count-y)/height)
        if raster.FlushCache() not in (None,gdal.CE_None):
            raise ValueError('No se puede guardar el recorte del ICV.')
    finally:
        gdal.VSIFCloseL(stream)
        band = raster = None


def _clip(url, path, target, aligned, step, cancelled, progress, budget):
    _check(cancelled)
    source = '/vsicurl/' + url
    ds = gdal.OpenEx(source, gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    if ds is None or ds.RasterCount != 1:
        raise ValueError('No se puede acceder a la hoja de elevaciones por rangos.')
    info = _window_info(ds,target,aligned,step)
    if info is None:
        return False
    expected = 25831 if url in _ICGC_URLS else 25830
    if not info[0].IsSame(_epsg(expected)) and info[0].GetAuthorityCode('PROJCS') != str(expected):
        raise ValueError('Sistema de coordenadas inesperado en la hoja regional.')
    if url not in _ICGC_URLS and url != _REDIAM:
        _strips(ds,source,path,info[2],cancelled,progress,budget)
    else:
        def update(fraction, *_):
            progress(100*fraction)
            return int(not cancelled())
        result = gdal.Translate(str(path),ds,srcWin=info[2],format='GTiff',
                                creationOptions=['TILED=YES','COMPRESS=DEFLATE'],callback=update)
        _check(cancelled)
        if result is None:
            raise ValueError('No se ha podido recortar el modelo regional.')
        result = None
    ds = None
    return True


def _average(path, destination, provider, cancelled, progress):
    """Only average complete 2 by 2 blocks after full-resolution validation."""
    ds = _open_raster(path)
    gt = ds.GetGeoTransform()
    width, height = ds.RasterXSize//2, ds.RasterYSize//2
    if (2*width != ds.RasterXSize or 2*height != ds.RasterYSize
            or gt[1:3] != (1.,0.) or gt[4:] != (0.,-1.) or gt[0]%2 or gt[3]%2):
        raise ValueError('No hay una malla de 1 m alineada para obtener el MDT de 2 m.')
    out = _new_raster(destination,width,height,_reference(ds.GetProjection()),(gt[0],2,0,gt[3],0,-2))
    completed = 0
    for x,y,w,h in _blocks(width,height):
        _check(cancelled)
        values = ds.GetRasterBand(1).ReadAsArray(2*x,2*y,2*w,2*h)
        if values is None or not np.isfinite(values).all():
            raise ValueError('Faltan cotas de 1 m en la ventana de cálculo.')
        means = values.reshape(h,2,w,2).mean(axis=(1,3), dtype=np.float64)
        if out.GetRasterBand(1).WriteArray(means,x,y) != gdal.CE_None:
            raise ValueError('No se pudo escribir el MDT agregado.')
        completed += w*h
        progress(100*completed/(width*height))
    out.SetMetadata(ds.GetMetadata())
    out.SetMetadataItem('MDT_PROVIDER',provider + ' · media de 1 a 2 m')
    out.SetMetadataItem('MDT_OUTPUT_RESOLUTION_M','2')
    out.SetMetadataItem('MDT_AGGREGATION','mean_2x2')
    if out.FlushCache() not in (None,gdal.CE_None):
        raise ValueError('No se pudo guardar el MDT agregado.')
    out = ds = None


def _prepare(provider, step, source, bounds, wkt, destination, cancelled, progress, *, output_step=2):
    if output_step not in (.5, 1, 2) or output_step < step:
        raise ValueError('La resolución solicitada es más fina que el MDT de origen.')
    target = _reference(wkt,metric=True)
    aligned, _, _ = _aligned_grid(bounds,output_step)
    box = _transform_bounds(aligned,target,_epsg(25830))
    _aligned_grid(aligned,step)
    deadline = monotonic()+420
    def check_time():
        if monotonic() > deadline:
            raise TimeoutError('Tiempo de descarga regional agotado.')
        return cancelled()
    with TemporaryDirectory(dir=Path(destination).parent) as work:
        folder = Path(work)
        if source == _EUS:
            paths = list(_euskadi(box,folder,check_time,lambda p: progress(.75*p)))
        else:
            urls = list(dict.fromkeys(_icv_urls(box,check_time))) if source == _ICV else [source]
            if not 0 < len(urls) <= 12:
                raise ValueError('No hay una selección de hojas del ICV para esta extensión.')
            paths, budget = [], [_LIMIT]
            with _http_settings():
                for index,url in enumerate(urls):
                    path = folder/f'source{index}.tif'
                    if _clip(url,path,target,aligned,step,check_time,
                             lambda p: progress(.75*(100*index+p)/len(urls)),budget):
                        paths.append(path)
        if not paths:
            raise ValueError('Fuera de la cobertura regional del MDT.')
        native = folder/'native.tif'
        attribution = 'Obra derivada de ' + provider
        if source in _ICGC_URLS:
            attribution += ' · Institut Cartogràfic i Geològic de Catalunya, CC BY 4.0'
        prepare_local_mdt2(paths,aligned,wkt,native,cancelled,
                           lambda p: progress(75+.15*p),step=step,provider=provider,
                           attribution=attribution)
        result = native
        if step == 1 and output_step == 2:
            result = folder/'aggregate.tif'
            _average(native,result,provider,cancelled,lambda p: progress(90+.09*p))
        _check(cancelled)
        result.replace(destination)
        progress(100)
    return Path(destination)
