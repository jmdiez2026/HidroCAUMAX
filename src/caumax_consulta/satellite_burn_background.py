"""Visual context from the exact Sentinel-2 A or B acquisition date."""
from datetime import date
from pathlib import Path
import math,json,hashlib,os
from uuid import uuid4
import numpy as np
from osgeo import osr,gdal
from qgis.core import QgsTask
from . import satellite_sentinel
from .satellite_output import _write

MARGIN=.20
MAX_PIXELS=11_500_000


def background_selection(folder,dates,slot='B'):
    """Use the original scenario even if classification sorted dates chronologically."""
    if slot not in ('A','B'): raise ValueError('Escenario Sentinel-2 no válido.')
    p=Path(folder)/'consulta.json'
    if p.is_file():
        try:
            manifest=json.loads(p.read_text(encoding='utf-8'))
            b=next(row for row in manifest['observations'] if row.get('label')==slot)
            day=date.fromisoformat(b['day']).isoformat()
            if day not in dates:raise ValueError(f'La fecha {slot} no pertenece a la revisión.')
            ids=tuple(sorted({str(item['id']) for item in b.get('acquisitions',[]) if item.get('id')}))
            return day,ids,True
        except (OSError,ValueError,TypeError,KeyError,StopIteration):
            pass
    return date.fromisoformat(dates[0 if slot=='A' else -1]).isoformat(),(),False


def expanded_grid(grid):
    """Extend to the visual editor margins while keeping the classification origin."""
    w,h=grid['width'],grid['height']
    mx=math.ceil(max(1.,MARGIN*w,.08*h));my=math.ceil(max(1.,MARGIN*h,.08*w))
    width,height=w+2*mx,h+2*my
    factor=max(1,math.ceil(max(width/8192,height/8192,math.sqrt(width*height/MAX_PIXELS))))
    while math.ceil(width/factor)*math.ceil(height/factor)>MAX_PIXELS:factor+=1
    x,dx,rx,y,ry,dy=grid['gt']
    if rx or ry or dx<=0 or dy>=0:raise ValueError('Malla de revisión no orientada al norte.')
    result=dict(width=math.ceil(width/factor),height=math.ceil(height/factor),wkt=grid['wkt'],
                gt=(x-mx*dx,dx*factor,0.,y-my*dy,0.,dy*factor))
    return result,(-mx,-my),factor


def _bounds(grid):
    ref=osr.SpatialReference();ref.ImportFromWkt(grid['wkt'])
    geo=osr.SpatialReference();geo.ImportFromEPSG(4326)
    ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER);geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr=osr.CoordinateTransformation(ref,geo)
    x,dx,_,y,_,dy=grid['gt'];w,h=grid['width'],grid['height']
    points=[tr.TransformPoint(x+u*dx,y+v*dy) for u,v in
            ((0,0),(w,0),(0,h),(w,h),(w/2,0),(w/2,h),(0,h/2),(w,h/2))]
    return (min(p[0] for p in points),min(p[1] for p in points),
            max(p[0] for p in points),max(p[1] for p in points))


def load_background(folder,grid,day,ids,cancel,progress):
    output,offset,factor=expanded_grid(grid)
    identity=json.dumps([day,ids,output],sort_keys=True,ensure_ascii=False)
    key=hashlib.sha256(identity.encode()).hexdigest()[:16]
    cache=Path(folder)/'revision_incendios'/'fondos_sentinel2'
    cache.mkdir(parents=True,exist_ok=True)
    path=cache/f'Sentinel2_ColorNatural_{day}_{key}.tif'
    if cancel():raise InterruptedError()
    if path.is_file():
        try:
            ds=gdal.OpenEx(str(path),gdal.OF_RASTER|gdal.OF_READONLY,allowed_drivers=['GTiff'])
            if (ds is not None and ds.RasterCount==4 and ds.GetGeoTransform()==output['gt']
                    and ds.RasterXSize==output['width'] and ds.RasterYSize==output['height']
                    and ds.GetMetadataItem('BACKGROUND_ID')==key):
                rgba=ds.ReadAsArray();ds=None
                if rgba.dtype==np.uint8 and rgba[3].any():
                    progress(100.);return rgba,offset,factor
            ds=None
        except (RuntimeError,OSError):pass
    scenes=satellite_sentinel.search('s2_rgb',_bounds(output),day,day,100,cancel)
    scene=next((s for s in scenes if s['date']==day),None)
    if scene is None:raise ValueError(f'No hay color natural Sentinel-2 para {day}. No se usa otra fecha.')
    if ids:
        items=[item for item in scene['items'] if item['id'] in ids]
        if {item['id'] for item in items}!=set(ids):
            raise ValueError(f'No están disponibles todas las escenas originales ({day}). No se sustituye la imagen por otra fecha.')
        scene={**scene,'items':items}
    # Clouds remain visible in a visual background. This NEVER changes masks,
    # classification, scores, supervised pixels or computed runoff threshold.
    rgba=satellite_sentinel.fetch('s2_rgb',scene,output,False,cancel,progress)
    if cancel():raise InterruptedError()
    if rgba.shape!=(4,output['height'],output['width']) or rgba.dtype!=np.uint8 or not rgba[3].any():
        raise ValueError('La imagen no contiene píxeles de color natural válidos.')
    tmp=cache/f'.{uuid4().hex}.tif'
    try:
        _write(tmp,output,rgba,dict(HIDROCAUMAX_PRODUCT='SATELLITE',PRODUCT_ID='s2_rgb',
                     DATE_UTC=day,BACKGROUND_ID=key,VARIABLE='RGB',BACKGROUND_ONLY=True))
        if cancel():raise InterruptedError()
        os.replace(tmp,path)
    finally:
        if tmp.exists():tmp.unlink()
    return rgba,offset,factor


class BackgroundTask(QgsTask):
    def __init__(self,folder,grid,day,ids,callback):
        super().__init__('HidroCAUMAX · Sentinel-2 color natural',QgsTask.CanCancel)
        self.folder=folder;self.grid=dict(grid);self.day=day;self.ids=ids;self.callback=callback
        self.result=None;self.error=''

    def run(self):
        try:
            self.result=load_background(self.folder,self.grid,self.day,self.ids,self.isCanceled,self.setProgress)
            return not self.isCanceled()
        except InterruptedError:return False
        except (ValueError,OSError,RuntimeError,TypeError,KeyError) as error:self.error=str(error);return False

    def finished(self,ok):
        cb,self.callback=self.callback,None
        if cb:cb(self,ok)
