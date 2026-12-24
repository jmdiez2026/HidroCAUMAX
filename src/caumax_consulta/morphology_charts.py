"""Cartography and statistics shared by the basin explorer and its PDF."""
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import math

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import (QColor, QFont, QImage, QPainter, QPdfWriter, QPen, QPolygonF)

from .hypsometry import curve_plot_data, paint_hypsometric_curve


_PALETTE = ('#165678','#127c8b','#259893','#57ad8b','#8bc17c','#bed581',
            '#e9dc82','#f4c767','#ef9e55','#dd794b','#b85241','#893743')
_WATER = ('#6dbbd3','#2987ba','#1261a0','#233d83','#312460','#191c4a')
_INK = '#18354a'


def fmt(n, digits=3):
    if n is None:
        return '—'
    if 0 < abs(n) < 10**-digits:
        return f'{n:.3g}'.replace('.',',')
    return f'{n:.{digits}f}'.rstrip('0').rstrip('.').replace('.',',')


def _font(p, size, bold=False):
    f = QFont(p.font())
    f.setBold(bold)
    f.setPixelSize(size)
    p.setFont(f)
    p.setPen(QColor(_INK))


def _ramp(count, network):
    palette = _WATER if network else _PALETTE
    return [QColor(palette[round(i*(len(palette)-1)/max(1,count-1))])
            for i in range(count)]


def _raster(image, colors, selected=-1):
    array = np.ascontiguousarray(image)
    rows,cols = array.shape
    indexed = QImage(array.data,cols,rows,cols,QImage.Format_Indexed8).copy()
    indexed.setColorTable([0]+[col.rgba() if selected in (-1,i) else QColor('#dde6e7').rgba()
                               for i,col in enumerate(colors)])
    return indexed


def draw_map(p, box, data, field=None, *, dimensions=False, network=False, selected=-1,
             section=None):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.fillRect(box,QColor('#f6f9fa'))
    west,south,east,north = data.extent
    width,height = east-west,north-south
    scale = min((box.width()-52)/width,(box.height()-82)/height)
    if scale <= 0:
        p.restore()
        return
    rect = QRectF(box.center().x()-width*scale/2,box.center().y()-height*scale/2,
                  width*scale,height*scale)
    paint_layers(p,rect,data,field,dimensions,network,selected,section)
    map_key(p,box,data,field,network,scale)
    p.restore()


def mapped_rect(bounds, frame, scale, center):
    west,south,east,north = bounds
    return QRectF(frame.center().x()+(west-center[0])*scale,
                  frame.center().y()+(center[1]-north)*scale,(east-west)*scale,(north-south)*scale)


def paint_layers(p,rect,data,field,dimensions,network,selected,section,backdrop=False):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    west,south,east,north = data.extent
    scale = rect.width()/(east-west)
    def xy(pt):
        return QPointF(rect.left()+scale*(pt[0]-west),rect.top()+scale*(north-pt[1]))
    def path(points, color, size, style=Qt.SolidLine):
        if len(points)<2:
            return
        p.setPen(QPen(QColor(color),size,style,Qt.RoundCap,Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([xy(a) for a in points]))
    field = field or data.distributions[0]
    colors = _ramp(len(field.area),False)
    opacity = (.18 if dimensions or network else .42) if backdrop else (.34 if network else .8 if dimensions else 1.)
    p.setOpacity(opacity)
    p.drawImage(rect,_raster(field.image,colors,-1 if network or dimensions else selected))
    p.setOpacity(1.)
    if backdrop and not network and not dimensions and selected >= 0:
        masked = np.where(field.image==selected+1,field.image,0).astype(np.uint8)
        p.drawImage(rect,_raster(masked,colors))
    if network and data.orders:
        colors = _ramp(len(data.orders),True)
        p.drawImage(rect,_raster(data.network,colors,selected))
    for ring in data.outline:
        if backdrop:
            path(ring,'#ffffff',3.2)
        path(ring,_INK,1.5 if backdrop else 1.3)
    if dimensions:
        path(data.course,'#ffffff',3.6)
        path(data.course,'#0064bf',2.2)
        path([data.origin,data.far],'#1b2b3d',2.2,Qt.DashLine)
        endpoints = data.sections[data.widest if section is None else section][2:]
        path(endpoints,'#ffffff',4)
        path(endpoints,'#9b2859',2.6)
        p.setPen(QPen(QColor('white'),1.8))
        p.setBrush(QColor('#9b2859'))
        pt = xy(data.high)
        p.drawPolygon(QPolygonF([pt+QPointF(0,-6),pt+QPointF(-6,5),pt+QPointF(6,5)]))
        p.setBrush(QColor(_INK))
        p.drawEllipse(xy(data.origin),4.,4.)
    p.setPen(QPen(QColor('white'),1.7))
    p.setBrush(QColor('#ed501c'))
    p.drawEllipse(xy(data.outlet),5.,5.)
    p.restore()


def map_key(p,box,data,field,network,scale,perspective=None,backdrop=False,angle=0):
    field = field or data.distributions[0]
    colors = _ramp(len(data.orders),True) if network else _ramp(len(field.area),False)
    if backdrop:
        p.fillRect(QRectF(box.right()-36,box.top()+4,30,46),QColor(255,255,255,215))
        p.fillRect(QRectF(box.left(),box.bottom()-40,box.width(),40),QColor(255,255,255,225))
    _font(p,12,True)
    p.drawText(QRectF(box.right()-34,box.top()+6,26,19),Qt.AlignCenter,'N')
    p.setPen(QPen(QColor(_INK),2))
    nx,ny = box.right()-21,box.top()+24
    p.save()
    if perspective is not None:
        a = math.radians(angle)
        p.translate(nx,ny+10)
        p.rotate(math.degrees(math.atan2(math.sin(a),.65*math.cos(a))))
        p.translate(-nx,-ny-10)
    p.drawLine(QPointF(nx,ny),QPointF(nx,ny+20))
    p.setBrush(QColor(_INK))
    p.drawPolygon(QPolygonF([QPointF(nx,ny),QPointF(nx-3,ny+7),QPointF(nx+3,ny+7)]))
    p.restore()
    x,y = box.left()+12,box.bottom()-18
    if perspective is not None:
        p.drawText(QRectF(x,y-15,box.width()*.5,22),Qt.AlignLeft,
                   'MDT 3D · Z × '+fmt(perspective,2))
    else:
        target = box.width()*.21/scale
        unit = 10**math.floor(math.log10(target))
        dist = max(x*unit for x in (1,2,5) if x*unit<=target)
        p.drawLine(QPointF(x,y),QPointF(x+dist*scale,y))
        p.drawText(QRectF(x,y-20,110,17),Qt.AlignLeft,fmt(dist)+' m')
    if not network or data.orders:
        start = box.right()-box.width()*.42
        step = box.width()*.38/len(colors)
        for i,col in enumerate(colors):
            p.fillRect(QRectF(start+i*step,y-10,step+.2,8),col)
        _font(p,11)
        low,high = (('Orden 1',str(len(data.orders))) if network else
                    (fmt(field.edges[0],2),fmt(field.edges[-1],2)+' '+field.unit))
        p.drawText(QRectF(start,y,84,17),Qt.AlignLeft,low)
        p.drawText(QRectF(start,y,step*len(colors),17),Qt.AlignRight,high)



def draw_plot(p, box, data, analysis, mode, field, selected=-1, relative=False):
    if mode=='Hipsometría':
        paint_hypsometric_curve(p,box,curve_plot_data(analysis,relative),compact=True)
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.fillRect(box,QColor('white'))
    chart = box.adjusted(52,30,-21,-34)
    if mode=='Dimensiones':
        values = [s[1] for s in data.sections]
        xs = [s[0] for s in data.sections]
        caption = 'Anchura continua (m) según distancia longitudinal (m)'
    elif mode=='Red D8':
        values = [s[2]/1000 for s in data.orders]
        xs = list(range(1,1+len(values)))
        caption = 'Longitud de cauces (km) por orden de Strahler'
    else:
        values = 100*field.area/field.valid_m2
        xs = field.edges
        caption = 'Superficie válida (%) por intervalo de '+field.name.lower()+' ('+field.unit+')'
    _font(p,12,True)
    p.drawText(box.adjusted(6,5,-6,0),Qt.AlignTop | Qt.AlignHCenter,caption)
    if not len(values) or max(values) <= 0 or chart.width() <= 0 or chart.height() <= 0:
        p.drawText(box,Qt.AlignCenter,'Sin tramos para el umbral seleccionado')
        p.restore()
        return
    top = max(values)
    _font(p,11)
    for i in range(5):
        y = chart.bottom()-chart.height()*i/4
        p.setPen(QPen(QColor('#dae5e9'),.7))
        p.drawLine(QPointF(chart.left(),y),QPointF(chart.right(),y))
        p.setPen(QColor(_INK))
        p.drawText(QRectF(chart.left()-52,y-8,47,16),Qt.AlignRight|Qt.AlignVCenter,fmt(top*i/4,2))
    if mode=='Dimensiones':
        pts = [QPointF(chart.left()+chart.width()*(x-xs[0])/max(.00001,xs[-1]-xs[0]),
                       chart.bottom()-chart.height()*v/top) for x,v in zip(xs,values)]
        p.setPen(QPen(QColor('#007a80'),1.7))
        p.drawPolyline(QPolygonF(pts))
        marker = pts[data.widest if selected<0 else selected]
        p.setBrush(QColor('#9b2859'))
        p.drawEllipse(marker,4.,4.)
    else:
        step = chart.width()/len(values)
        colors = _ramp(len(values),mode=='Red D8')
        for i,v in enumerate(values):
            h = chart.height()*v/top
            p.fillRect(QRectF(chart.left()+i*step+1,chart.bottom()-h,step-2,h),
                       colors[i] if selected in (-1,i) else QColor('#d9e3e7'))
    _font(p,11)
    for i in range(len(xs)):
        if mode!='Red D8' and i not in (0,len(xs)//2,len(xs)-1):
            continue
        fraction = ((i+.5)/len(xs) if mode=='Red D8' else
                    (xs[i]-xs[0])/max(1.e-9, xs[-1]-xs[0]))
        x = min(box.right()-30,max(box.left()+30,chart.left()+chart.width()*fraction))
        p.drawText(QRectF(x-31,chart.bottom()+5,62,18),Qt.AlignCenter,fmt(xs[i],2))
    p.restore()


def export_csv(path, data, analysis):
    with Path(path).open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream,delimiter=';')
        def line(*values):
            writer.writerow([fmt(n,9) if isinstance(n,float) else n for n in values])
        line('Cierre X (m)','Cierre Y (m)','MDT (m)','Umbral de red (m²)')
        line(*data.outlet,analysis.cell_width,data.threshold)
        line('Parámetro','Unidad','Valor','Criterio')
        for row in data.dimensions:
            line(*row)
        for field in data.distributions:
            line(field.name,field.unit,'Desde','Hasta','Área (m²)','Superficie válida (%)')
            for i,v in enumerate(field.area):
                line(field.name,field.unit,field.edges[i],field.edges[i+1],v,100*v/field.valid_m2)
        line('Área relativa acumulada por encima','Cota (m)')
        curve = analysis.diagnostics.get('hypsometric_curve',{})
        for pair in zip(curve.get('fraction',[]),curve.get('elevation_m',[])):
            line(*pair)
        line('Orden de Strahler','Cursos','Longitud (m)')
        for row in data.orders:
            line(*row)
        line('Distancia al origen (m)','Ancho (m)','X1','Y1','X2','Y2')
        for x,w,a,z in data.sections:
            line(x,w,*a,*z)


def _pdf(path,data,analysis):
    pdf = QPdfWriter(str(path))
    pdf.setResolution(120)
    pdf.setTitle('Morfología de la cuenca · HidroCAUMAX')
    p = QPainter(pdf)
    if not p.isActive():
        raise OSError('No se puede crear el informe.')
    try:
        p.setWindow(0,0,840,1188)
        def header(title,page):
            if page>1 and not pdf.newPage():
                raise OSError('No se pudo completar el informe.')
            _font(p,15,True)
            p.drawText(28,33,'HidroCAUMAX    /    Morfología de la cuenca')
            p.drawText(775,33,f'{page} / 3')
            _font(p,27,True)
            p.drawText(28,77,title)
            _font(p,14)
            p.drawText(28,108,f'MDT {fmt(analysis.cell_width)} m     ·     Cierre de cálculo   X {fmt(data.outlet[0])}    Y {fmt(data.outlet[1])}     ·     Área {fmt(data.area/1e6,6)} km²')
        header('Forma, dimensiones y relieve',1)
        draw_map(p,QRectF(25,125,790,316),data,dimensions=True)
        _font(p,13)
        p.drawText(30,464,'● Cierre naranja     ▲ Cota máxima     Azul · curso principal     Discontinua · eje     Granate · anchura máxima')
        p.drawText(QRectF(30,480,778,72),Qt.TextWordWrap,data.note)
        for i,(name,unit,value,definition) in enumerate(data.dimensions):
            y=560+21*i
            if i%2==0:
                p.fillRect(QRectF(24,y-15,792,21),QColor('#ecf3f5'))
            _font(p,13)
            p.drawText(30,y,name)
            p.drawText(QRectF(237,y-15,134,19),Qt.AlignRight|Qt.AlignVCenter,fmt(value,5)+' '+unit)
            _font(p,11)
            p.drawText(QRectF(382,y-14,431,18),Qt.AlignVCenter|Qt.AlignLeft,definition)
        header('Frecuencias de altitud, pendiente y rugosidad',2)
        for index,field in enumerate(data.distributions):
            top=148+327*index
            _font(p,17,True)
            p.drawText(28,top,field.name)
            draw_map(p,QRectF(25,top+14,380,236),data,field)
            draw_plot(p,QRectF(413,top+14,400,236),data,analysis,field.name,field)
            _font(p,14)
            p.drawText(29,top+278,f'Media {fmt(field.mean)} {field.unit}    ·    Desviación típica {fmt(field.deviation)} {field.unit}    ·    Cobertura válida {fmt(100*field.valid_m2/data.area,2)} %')
        header('Hipsometría y red de drenaje',3)
        draw_plot(p,QRectF(25,132,790,330),data,analysis,'Hipsometría',None)
        draw_map(p,QRectF(25,483,380,320),data,network=True)
        draw_plot(p,QRectF(410,483,400,320),data,analysis,'Red D8',None)
        _font(p,15,True)
        p.drawText(30,844,'Umbral de inicio de cauce   '+fmt(data.threshold)+' m²')
        _font(p,14)
        p.drawText(30,875,'Orden                  Cursos               Longitud total (m)               Longitud media (m)')
        for i,(order,count,length) in enumerate(data.orders):
            for x,v in zip((30,175,320,555),(str(order),str(count),fmt(length),fmt(length/count if count else None))):
                p.drawText(x,900+18*i,v)
        _font(p,12)
        p.drawText(30,1171,'La red procede del MDT y del umbral elegido. Verifica los cauces sobre cartografía o en campo.')
    finally:
        p.end()


def export(path,data,analysis):
    path = Path(path)
    with TemporaryDirectory(dir=path.parent) as temp:
        target = Path(temp)/path.name
        if path.suffix.lower()=='.pdf':
            _pdf(target,data,analysis)
        else:
            export_csv(target,data,analysis)
        target.replace(path)
