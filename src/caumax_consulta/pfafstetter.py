"""MITECO Pfafstetter reference for a basin. The analysis grid remains local."""
from dataclasses import dataclass
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from qgis.core import QgsTask
from qgis.PyQt.QtCore import QPointF, Qt
from qgis.PyQt.QtGui import QImage, QPainterPath, QPainterPathStroker, QPolygonF

from .dem_provider import _reference
from .map_services import PFAFSTETTER_SERVICE


MODE = 'Pfafstetter · MITECO'
PRINCIPAL = 'cuencas_rios_comp_pfaf'
LAYERS = PRINCIPAL+',subcuencas_pfaf_cx,rios_pfaf_cx'
METRICS = ['Área interior (ha)', 'Área interior (%)', 'Cauce interior (m)']


@dataclass
class Official:
    rows: tuple = ()
    principal: str = ''
    subbasin: str = ''
    bounds: tuple = ()
    png: bytes = b''
    notice: str = ''
    picture: QImage = None
    paths: tuple = ()
    crossings: tuple = ()

    def prepare(self):
        """Prepare display-only geometries on the GUI thread."""
        if self.png:
            picture = QImage.fromData(self.png,'PNG')
            if picture.isNull():
                self.notice += ' No se pudo leer la imagen del WMS.'
            else:
                self.picture = picture
            self.png = b''
        self.paths = tuple(_path(r) for r in self.rows)

        # A reach can enter the analysis even if its own polygon does not.
        crossings = []
        for i,row in enumerate(self.rows):
            if row.polygons:
                continue
            for line in row.lines:
                path = QPainterPath()
                path.addPolygon(QPolygonF([QPointF(x,y) for x,y in line]))
                crossings.append((i,path))
        self.crossings = tuple(crossings)

    def locate(self,x,y,tolerance=1.):
        point = QPointF(x,y)
        for i,path in self.crossings:
            if path.boundingRect().adjusted(-tolerance,-tolerance,tolerance,tolerance).contains(point):
                stroke = QPainterPathStroker()
                stroke.setWidth(2*tolerance)
                if stroke.createStroke(path).contains(point):
                    return i
        for i,path in enumerate(self.paths):
            if path.boundingRect().contains(point) and path.contains(point):
                return i


def _path(row):
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    for polygon in row.polygons:
        for ring in polygon:
            path.addPolygon(QPolygonF([QPointF(x,y) for x,y in ring]))
    return path


def _get(params,limit):
    url = PFAFSTETTER_SERVICE.url+'?'+urlencode(params)
    with urlopen(Request(url,headers={'User-Agent':'HidroCAUMAX QGIS'}),timeout=18) as response:
        payload = response.read(limit+1)
    if not payload or len(payload)>limit:
        raise ValueError('Respuesta WMS vacía o demasiado grande.')
    return payload


def _params(analysis,bounds,width,height,layers):
    crs = _reference(analysis.crs_wkt,metric=True)
    epsg = crs.GetAuthorityCode(None)
    if not epsg or not epsg.isdigit() or crs.GetAuthorityName(None)!='EPSG':
        raise ValueError('El WMS necesita un sistema de coordenadas EPSG.')
    return dict(service='WMS',version='1.1.1',format='image/png',transparent='true',
                srs='EPSG:'+epsg,bbox=','.join(f'{v:.4f}' for v in bounds),
                width=width,height=height,styles='',layers=layers)


def identify(analysis):
    # Request a single central pixel at the exact outlet, not the geometry of
    # a whole principal catchment (which may cover several countries).
    x,y = analysis.outlet_x,analysis.outlet_y
    layers = PRINCIPAL+',subcuencas_pfaf_cx'
    params = _params(analysis,(x-.5,y-.5,x+.5,y+.5),101,101,layers)
    params.update(request='GetFeatureInfo',query_layers=layers,x=50,y=50,
                  info_format='text/plain',feature_count=4,
                  propertyName='(cod_mar,nom_rio,cod_pfafrio)(cod_mar,nom_rio,cod_pfafcuen)')
    text = _get(params,65536).decode('utf-8','replace')
    groups = {'cod_pfafrio':[], 'cod_pfafcuen':[]}
    for block in re.split(r'-{8,}',text):
        fields = dict(re.findall(r'^([a-z_]+)[ \t]*= *(.*)$',block,re.M))
        for key,labels in groups.items():
            code = fields.get('cod_mar','').strip()+fields.get(key,'').strip()
            if re.fullmatch(r'[AM][0-9]+',code):
                name = fields.get('nom_rio','').strip()[:100] or 'Sin topónimo'
                labels.append(name+' · '+code)
    if not any(groups.values()):
        raise ValueError('Sin identificación del WMS en el cierre.')
    return tuple(' / '.join(dict.fromkeys(names)) for names in groups.values())


def context_map(analysis,extent):
    west,south,east,north = extent
    cx,cy = (west+east)/2,(south+north)/2
    radius = max(800.,.8*max(east-west,north-south))
    bounds = cx-radius,cy-radius,cx+radius,cy+radius
    params = _params(analysis,bounds,1200,1200,LAYERS)
    params['request'] = 'GetMap'
    image = _get(params,8*1024**2)
    if (image[:8]!=b'\x89PNG\r\n\x1a\n' or int.from_bytes(image[16:20],'big')!=1200
            or int.from_bytes(image[20:24],'big')!=1200):
        raise ValueError('El WMS no devolvió el mapa solicitado.')
    return bounds,image


class OfficialTask(QgsTask):
    """The WMS and WFS may be independently unavailable. Never substitute D8."""
    def __init__(self,analysis,extent,callback):
        super().__init__('MITECO · Ríos y cuencas Pfafstetter',QgsTask.CanCancel)
        self.analysis,self.extent,self.callback = analysis,extent,callback
        self.result = Official()

    def run(self):
        from .pfafstetter_data import classify
        errors = []
        for i,service in enumerate(('Mapa WMS','Cuenca principal','Tramos y subcuencas WFS')):
            if self.isCanceled():
                return False
            try:
                if i==0:
                    self.result.bounds,self.result.png = context_map(self.analysis,self.extent)
                elif i==1:
                    self.result.principal,self.result.subbasin = identify(self.analysis)
                else:
                    self.result.rows = classify(self.analysis,self.isCanceled)
                    if not self.result.rows:
                        errors.append('Sin subcuencas oficiales en esta divisoria.')
            except InterruptedError:
                return False
            except Exception as exc:
                detail = str(exc)[:155] if isinstance(exc,ValueError) else 'Servicio no disponible.'
                errors.append(service+' · '+detail)
            self.setProgress(100*(i+1)/3)
        self.result.notice = ' '.join(errors)
        return not self.isCanceled()

    def finished(self,success):
        if self.callback:
            self.callback(self,success)
