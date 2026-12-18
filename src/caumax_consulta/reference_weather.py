"""Latest available images from exactly the Meteorología providers in Satélite.

Snapshots cover the current map neighbourhood (up to 400 km across). Dates
are selected from provider listings and are included in layer names/metadata.
No old image is relabelled as live. The user can refresh with a new location.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import math
import uuid

import numpy as np
from osgeo import osr, gdal

from . import satellite_gibs, satellite_rainfall, satellite_radar

PROVIDERS = (satellite_gibs, satellite_rainfall, satellite_radar)
PRODUCTS = {p['id']: (provider, p) for provider in PROVIDERS for p in provider.PRODUCTS}


def default_context():
    # A study in the absence of a map: central peninsular Spain.
    return (420000., 4475000., 820000., 4875000.)


def neighbourhood(bounds):
    xmin, ymin, xmax, ymax = map(float, bounds)
    if not all(map(math.isfinite, (xmin,ymin,xmax,ymax))) or xmin >= xmax or ymin >= ymax:
        return default_context()
    x, y = (xmin+xmax)/2, (ymin+ymax)/2
    hx = max(10000., min(200000., (xmax-xmin)/2))
    hy = max(10000., min(200000., (ymax-ymin)/2))
    return (x-hx, y-hy, x+hx, y+hy)


def latest_weather_image(product_id, bounds, directory, cancelled=lambda: False, now=None):
    """Return a verified actual observation, trying earlier listed dates only
    when coverage for a more recent date is unavailable."""
    if cancelled():
        raise InterruptedError()
    provider, product = PRODUCTS[product_id]
    bounds = neighbourhood(bounds)
    xmin,ymin,xmax,ymax = bounds
    crs, geo = osr.SpatialReference(), osr.SpatialReference()
    crs.ImportFromEPSG(25830); geo.ImportFromEPSG(4326)
    for ref in (crs,geo):
        ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    geographic = osr.CoordinateTransformation(crs,geo).TransformBounds(*bounds,21)
    now = now or datetime.now(timezone.utc)
    end = now.date().isoformat()
    interval = 14 if provider is satellite_gibs else 2
    start = (now.date()-timedelta(days=interval)).isoformat()
    scenes = provider.search(product_id, geographic, start, end, None, cancelled)
    # Radar returns ascending times, satellite products generally descending.
    # Do not silently use a future timestamp or relabel it as now.
    current = now.strftime('%Y-%m-%dT%H:%MZ')
    scenes = sorted((s for s in scenes if s['date'] <= current),
                    key=lambda s:s['date'], reverse=True)
    if not scenes:
        raise ValueError('No hay observaciones recientes publicadas para este producto.')
    step = product['resolution']
    x0,y0 = math.floor(xmin/step)*step,math.ceil(ymax/step)*step
    width,height = math.ceil((xmax-x0)/step),math.ceil((y0-ymin)/step)
    grid = dict(width=width,height=height,wkt=crs.ExportToWkt(),
                gt=(x0,step,0.,y0,0.,-step))
    error = None
    for scene in scenes[:3]:
        if cancelled():
            raise InterruptedError()
        try:
            data = provider.fetch(product_id,scene,grid,False,cancelled,lambda p:None)
            if data.ndim == 2 and not np.isfinite(data).any():
                raise ValueError('NoData en toda la imagen.')
            if data.ndim == 3 and not data[3].any():
                raise ValueError('Imagen sin cobertura.')
            break
        except InterruptedError:
            raise
        except (ValueError,RuntimeError,OSError) as exc:
            error=exc
    else:
        raise ValueError('No hay cobertura reciente en la zona: '+str(error))
    if cancelled():
        raise InterruptedError()
    stamp=scene['date']
    directory=Path(directory); directory.mkdir(parents=True,exist_ok=True)
    path=directory/(product_id+'_'+stamp.replace(':','').replace('-','')+'_'+uuid.uuid4().hex[:8]+'.tif')
    numeric=data.ndim==2
    ds=gdal.GetDriverByName('GTiff').Create(str(path),width,height,1 if numeric else 4,
        gdal.GDT_Float32 if numeric else gdal.GDT_Byte,options=['TILED=YES','COMPRESS=DEFLATE'])
    if ds is None:
        raise OSError('No se pudo guardar la observación meteorológica.')
    try:
        ds.SetProjection(grid['wkt']);ds.SetGeoTransform(grid['gt'])
        ds.SetMetadata({'OBSERVACION_UTC':stamp,'PRODUCTO':product['label'],
                        'FUENTE':scene.get('detail',''),'UNIDADES':product.get('units','imagen RGB')})
        if numeric:
            band=ds.GetRasterBand(1);band.SetNoDataValue(-9999.)
            if band.WriteArray(np.where(np.isfinite(data),data,-9999.)) not in (0,None):
                raise OSError('No se pudo escribir la observación.')
            band=None
        else:
            for i,ci in enumerate((gdal.GCI_RedBand,gdal.GCI_GreenBand,gdal.GCI_BlueBand,gdal.GCI_AlphaBand)):
                band=ds.GetRasterBand(i+1);band.SetColorInterpretation(ci)
                if band.WriteArray(data[i]) not in (0,None):
                    raise OSError('No se pudo escribir la observación.')
                band=None
        ds.FlushCache()
    finally:
        ds=None
    return str(path),stamp,scene.get('detail','')
