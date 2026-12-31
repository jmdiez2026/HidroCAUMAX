"""Hydrologic hyetograph and direct-runoff chart for the event dialog."""
import math
from datetime import timedelta
import numpy as np
from qgis.PyQt.QtCore import Qt,QPointF,QRectF,pyqtSignal
from qgis.PyQt.QtGui import QPainter,QColor,QPen,QPainterPath,QFont
from qgis.PyQt.QtWidgets import QWidget,QToolTip
from .chart_export import ChartContextMenu
from .chart_workbook import Chart, Series
from .clark_rain_table import _depth_ticks
from .clark_output import NAMES

COLORS={'clark':'#135eae','clark_d8':'#287cce','modclark_ki':'#0088bb'}
STYLES={'clark':Qt.SolidLine,'clark_d8':Qt.DashLine,'modclark_ki':Qt.DashDotLine}
RAIN='#1769b5'
RUNOFF='#dc3545'
RUNOFF_COLORS=(RUNOFF,'#9b286e','#c26d00')

def magnitude(value):
    """Keep small, positive interval amounts distinguishable from a dry interval."""
    return format(value, '.3g').replace('.',',')


def fmt(value,dec=2):
    if 0 < abs(value) < 10**(-dec):
        return magnitude(value)
    return f'{value:.{dec}f}'.replace('.',',')

def axis_fmt(value):
    """Axis labels with at most one decimal and Spanish decimal separator."""
    return f'{value:.1f}'.rstrip('0').rstrip('.').replace('.',',')


def _time_ticks(start, seconds, minutes, width):
    """Civil hours and midnights, plus a separate grid anchored at event start."""
    clock = (start - start.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()

    def positions(period, first=0., resolution=1):
        # Bound drawing work when many ticks would occupy a single pixel.
        stride = max(1, math.ceil(resolution * seconds / (width * period)))
        count = math.floor((seconds - first + 1.e-6) / period)
        return tuple(first + k * period for k in range(0, count + 1, stride))

    hours = positions(3600, (-clock) % 3600)
    # A midnight exactly at the end does not begin a new visible day.
    midnights = tuple(t for t in positions(86400, 86400-clock) if t < seconds-1.e-6)
    majors = sorted({0., *hours, *midnights})
    major_pixels = {round(t*width/seconds) for t in majors}
    minors = [t for t in positions(60*minutes, resolution=2)
              if round(t*width/seconds) not in major_pixels]
    return majors, minors, midnights


def _vertical_scale(peak, height, digit_height):
    """Use whole ticks without flattening small discharges into the baseline."""
    exponent = math.floor(math.log10(peak)) if 0 < peak < 1 or peak >= 100000 else 0
    unit = 10. ** exponent
    capacity = max(2, min(12, int(height / max(15, digit_height+4))))
    ticks = _depth_ticks(peak / unit, capacity)
    return ticks, unit, exponent


def _draw_vertical(p, rect, title, units, peak, color):
    """Each strip has its own zero and linear scale. Label ticks in physical units."""
    metrics=p.fontMetrics()
    ticks,unit,_=_vertical_scale(peak,rect.height(),metrics.height())
    line=metrics.height()
    left=rect.left()
    p.save()
    label_width=metrics.horizontalAdvance('Escorrentía')+12
    center=rect.center().y()
    p.fillRect(QRectF(5,center-line,3,2*line),QColor(color))
    p.setPen(QColor(color))
    font=p.font()
    font.setBold(True)
    p.setFont(font)
    p.drawText(QRectF(13,center-line,label_width,line),Qt.AlignLeft|Qt.AlignVCenter,title)
    p.restore()
    p.save()
    p.setPen(QColor('#516b79'))
    p.drawText(QRectF(13,center,label_width,line),Qt.AlignLeft|Qt.AlignVCenter,units)
    for value in (ticks if peak else (0,)):
        y=rect.bottom()-rect.height()*value/ticks[-1]
        p.setPen(QPen(QColor('#dae5eb' if value else '#8ca6b3'),1))
        p.drawLine(QPointF(left-3,y),QPointF(rect.right(),y))
        p.setPen(QColor('#375465'))
        label=format(value*unit,'.6g').replace('.',',')
        p.drawText(QRectF(left-74,y-line/2,67,line),Qt.AlignRight|Qt.AlignVCenter,label)
    p.restore()
    return ticks[-1]*unit


def _draw_clock(p, rects, start, duration, ticks):
    """Draw ticks over the bars, and give each date its own band below the clock."""
    upper, lower = rects[0], rects[-1]
    hours, minor, midnights = ticks
    scale = lower.width()/duration
    def x(t):
        return lower.left()+scale*t

    p.save()
    ink = QColor('#284959')
    accent = QColor('#12506c')
    for rect in rects:
        y = rect.bottom()
        p.setPen(QPen(QColor('#7794a1'),1))
        for t in minor:
            p.drawLine(QPointF(x(t),y),QPointF(x(t),y+3))
        p.setPen(QPen(ink,1.4))
        for t in hours:
            p.drawLine(QPointF(x(t),y-6),QPointF(x(t),y+6))

    line = p.fontMetrics().height()
    label_width = p.fontMetrics().horizontalAdvance('00:00')+5
    bottom = lower.bottom()
    p.setPen(ink)
    # Prioritise full hours. Show secondary labels only when space permits.
    label_times = hours
    if len(hours)==1 and not minor and duration>=60:
        label_times = [0.,duration]
    elif minor and (len(hours)==1 or minor[0]*scale >= label_width):
        label_times = sorted(hours+minor)
    major_set = set(hours)
    previous = -label_width
    next_hour = iter(hours)
    upcoming = next(next_hour,None)
    for t in label_times:
        if t in major_set:
            upcoming = next(next_hour,None)
        elif upcoming is not None and (upcoming-t)*scale < label_width:
            continue
        if x(t)-previous < label_width:
            continue
        stamp = start + timedelta(seconds=t)
        p.drawText(QRectF(x(t)-label_width/2,bottom+7,label_width,line),Qt.AlignCenter,stamp.strftime('%H:%M'))
        previous = x(t)

    band = bottom+line+9
    p.setPen(QPen(accent,2))
    for t in midnights:
        p.drawLine(QPointF(x(t),upper.top()),QPointF(x(t),bottom+6))
        p.drawLine(QPointF(x(t),band),QPointF(x(t),band+line))
    font = p.font()
    font.setBold(True)
    p.setFont(font)
    width = p.fontMetrics().horizontalAdvance('00/00')+6
    last = -width
    for a,b in zip((0.,)+midnights,midnights+(duration,)):
        center = (x(a)+x(b))/2
        # Keep dates on the correct side even when midnight is near the edge.
        if x(b)-x(a)<width:
            if a==0: center=x(b)-width/2
            elif b==duration: center=x(a)+width/2
        center = min(p.device().width()-width/2,max(width/2,center))
        if center-last<width:
            continue
        date = (start+timedelta(seconds=a)).strftime('%d/%m')
        p.setPen(QPen(QColor('#b2c7d2'),1))
        if x(b)-x(a)>width+20:
            p.drawLine(QPointF(x(a)+4,band+line/2),QPointF(center-width/2,band+line/2))
            p.drawLine(QPointF(center+width/2,band+line/2),QPointF(x(b)-4,band+line/2))
        p.setPen(accent)
        p.drawText(QRectF(center-width/2,band,width,line),Qt.AlignCenter,date)
        last = center
    p.restore()


class HydrographPlot(QWidget):
    rowHovered = pyqtSignal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.result=None
        self.selected=-1
        self.axis_minutes=30
        self.setMinimumSize(520,300)
        self.setMouseTracking(True)
        self.chart_menu = ChartContextMenu(self, 'Hidrogramas Clark y ModClark',
                                           dataset=self._export_dataset,
                                           available=lambda: self.result is not None)

    def _export_dataset(self):
        if self.result is None:
            return None
        result = self.result
        methods = tuple(result['methods'])
        time = 'Tiempo (h)'
        step = result['event'].step_seconds / 3600
        headers = (time, 'Lluvia (mm/paso)',
                   *(f'Escorrentía · {NAMES[m]} (mm/paso)' for m in methods),
                   'Inicio del paso (h)', *(f'Caudal · {NAMES[m]} (m³/s)' for m in methods))
        excess = [result['methods'][m]['excess_mm'] for m in methods]
        discharge = [result['methods'][m]['q'] for m in methods]
        rows = [(0., None, *([None] * len(methods)), 0., *([0.] * len(methods)))]
        count = len(result['rain'])
        rows.extend(zip((i * step for i in range(1, count + 1)), result['rain'], *excess,
                        (i * step for i in range(count)), *discharge))
        charts = (
            Chart('Lluvia', time, headers[1], (Series('Lluvia', 0, 1, RAIN[1:], first_row=1),), kind='bar'),
            Chart('Escorrentía', time, 'Escorrentía (mm/paso)',
                  tuple(Series(NAMES[m], 0, i + 2, RUNOFF_COLORS[i][1:], first_row=1)
                        for i, m in enumerate(methods)), kind='bar'),
            Chart('Caudal', time, 'Caudal (m³/s)',
                  tuple(Series(NAMES[m], len(methods) + 2, len(methods) + i + 3, COLORS[m][1:])
                        for i, m in enumerate(methods))),
        )
        return headers, rows, charts

    def set_result(self,result):
        self.result=result
        self.selected=-1
        self._clear_tip()
        hours=len(result['rain'])*result['event'].step_seconds/3600 if result else 0
        spacing=self.fontMetrics().horizontalAdvance('00:00')+6
        self.setMinimumWidth(max(520,min(8192,self._left_margin()+30+math.ceil(hours*spacing))))
        self.update()

    def set_axis_minutes(self,value):
        self.axis_minutes=max(1,value)
        self.update()

    def set_row(self,row):
        if self.selected!=row:
            self.selected=row
            self.update()

    def _left_margin(self):
        metrics=self.fontMetrics()
        return max(120,metrics.horizontalAdvance('Escorrentía')+metrics.horizontalAdvance('0,00001')+32)

    def _plot_rects(self):
        left,right=self._left_margin(),self.width()-max(25,self.fontMetrics().horizontalAdvance('00:00')//2+5)
        gap=self.fontMetrics().height()+6
        available=self.height()-2*gap-44-3*self.fontMetrics().height()
        h=available*.29
        rain=QRectF(left,12,right-left,h)
        runoff=QRectF(left,rain.bottom()+gap,right-left,h)
        flow=QRectF(left,runoff.bottom()+gap,right-left,available-2*h)
        return rain,runoff,flow

    def _clear_tip(self):
        if self.toolTip():
            self.setToolTip('')
            QToolTip.hideText()

    def _inspect(self,event,click=False):
        if not self.result:return
        point=QPointF(event.pos())
        upper,middle,lower=self._plot_rects()
        rain=upper.contains(point) or middle.contains(point)
        # The bottom ordinate can fall between pixels. Accept its rounded screen position.
        if not rain and not lower.adjusted(0,0,0,.5).contains(point):
            self._clear_tip()
            return
        r=self.result
        n=len(r['rain'])
        pos=n*(point.x()-upper.left())/upper.width()
        # Rainfall occupies the full block. Pick the nearest ordinate on the curve.
        i=min(n-1,max(0,int(pos) if rain else round(pos)))
        origin=(not rain and point.x()-lower.left()<=4 and abs(point.y()-lower.bottom())<=5)
        row=0 if origin else i+1
        if click or self.selected!=row:
            self.set_row(row)
            self.rowHovered.emit(row)
        dt=r['event'].step_seconds
        start=r['event'].start+timedelta(seconds=i*dt)
        end=r['event'].start+timedelta(seconds=(i+1)*dt)
        end_text=end.strftime('%H:%M' if start.date()==end.date() else '%d/%m/%Y %H:%M')
        lines=[f'Inicio: {start:%d/%m/%Y %H:%M}' if origin else
               f'Intervalo: {start:%d/%m/%Y %H:%M} – {end_text}']
        if rain:
            lines.append(f"Precipitación: {fmt(r['rain'][i])} mm")
            for method,data in r['methods'].items():
                label=NAMES[method]+' · ' if len(r['methods'])>1 else ''
                lines.append(f"{label}Escorrentía: {fmt(data['excess_mm'][i])} mm")
        else:
            for method,data in r['methods'].items():
                lines.append(f"{NAMES[method]}: {fmt(0 if origin else data['q'][i])} m³/s")
        info='\n'.join(lines)
        self.setToolTip(info)
        if click or QToolTip.isVisible():
            QToolTip.showText(event.globalPos(),info,self)

    def mouseMoveEvent(self,event):
        self._inspect(event)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self._inspect(event,True)
        else:
            super().mousePressEvent(event)

    def leaveEvent(self,event):
        self._clear_tip()
        super().leaveEvent(event)

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            self._draw(p)
        finally:
            p.end()

    def _draw(self,p):
        p.setRenderHint(QPainter.Antialiasing,True)
        p.fillRect(self.rect(),QColor('#ffffff'))
        p.setPen(QColor('#264353'))
        if self.result is None:
            p.drawText(self.rect(),Qt.AlignCenter,'Calcule un episodio para ver el pluviograma y los hidrogramas.')
            return
        r=self.result
        n=len(r['rain'])
        duration=n*r['event'].step_seconds
        upper,middle,lower=self._plot_rects()
        left,width=upper.left(),upper.width()
        ticks=_time_ticks(r['event'].start,duration,self.axis_minutes,width)
        font=p.font()
        font.setPointSizeF(max(7.5,font.pointSizeF()-.75))
        p.setFont(font)
        methods=r['methods']
        runoff_series=[(RUNOFF_COLORS[j],v['excess_mm']) for j,v in enumerate(methods.values())]
        rain_peak=float(np.max(r['rain']))
        runoff_peak=max(float(np.max(series)) for _,series in runoff_series)
        q_peak=max(float(np.max(v['q'])) for v in methods.values())
        rainmax=_draw_vertical(p,upper,'Lluvia','mm / paso',rain_peak,RAIN)
        runoffmax=_draw_vertical(p,middle,'Escorrentía','mm / paso',runoff_peak,RUNOFF)
        qmax=_draw_vertical(p,lower,'Caudal','m³/s',q_peak,'#08677e')
        for rect in (upper,middle,lower):
            for positions,color in ((ticks[1],'#edf2f5'),(ticks[0],'#cedee6')):
                p.setPen(QPen(QColor(color),1))
                for t in positions:
                    x=left+width*t/duration
                    p.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()))
            p.setPen(QPen(QColor('#9eb4bf'),1))
            p.drawRect(rect)

        # Preserve positive peaks when many intervals share a screen pixel.
        # Each method keeps its own horizontal pixel in the runoff strip.
        def bars(rect,series,maximum):
            bins=min(n,max(1,int(width/len(series))))
            edges=np.linspace(0,n,bins+1,dtype=int)
            for j,(color,values) in enumerate(series):
                heights=np.maximum.reduceat(np.asarray(values),edges[:-1])*rect.height()/maximum
                for k in np.flatnonzero(heights>0):
                    w=width*(edges[k+1]-edges[k])/n/len(series)
                    x=left+width*edges[k]/n+j*w
                    p.fillRect(QRectF(x,rect.bottom()-heights[k],w,heights[k]),QColor(color))
        bars(upper,[(RAIN,r['rain'])],rainmax)
        bars(middle,runoff_series,runoffmax)
        if runoff_peak==0:
            p.setPen(QColor('#6f5058'))
            p.drawText(middle,Qt.AlignCenter,'Sin escorrentía en este episodio')
        count=min(n,max(1,int(width)))
        boundaries=np.linspace(0,n,count+1,dtype=int)
        for m,v in r['methods'].items():
            q=v['q']
            # The initial condition and the first interval mean share x=0.
            path=QPainterPath(QPointF(left,lower.bottom()))
            for k in range(count):
                a,b=boundaries[k:k+2]
                if b<=a:continue
                i=a+int(np.argmax(q[a:b]))
                path.lineTo(left+width*i/n,lower.bottom()-lower.height()*float(q[i])/qmax)
            p.setPen(QPen(QColor(COLORS[m]),2.1,STYLES[m]))
            p.drawPath(path)
        _draw_clock(p,(upper,middle,lower),r['event'].start,duration,ticks)
        if 0<=self.selected<=n:
            i=max(0,self.selected-1)
            x=left+width*i/n
            p.setPen(QPen(QColor('#596771'),1,Qt.DashLine))
            p.drawLine(QPointF(x,upper.top()),QPointF(x,lower.bottom()))
            for method,data in r['methods'].items():
                q=float(data['q'][i]) if self.selected else 0.
                y=lower.bottom()-lower.height()*q/qmax
                p.setPen(QPen(QColor('#ffffff'),1))
                p.setBrush(QColor(COLORS[method]))
                p.drawEllipse(QPointF(x,y),3.5,3.5)
        # A patch identifies the runoff bars, the stroke identifies its hydrograph.
        legend_x=left
        y=lower.bottom()+2*p.fontMetrics().height()+21
        for j,m in enumerate(methods):
            p.fillRect(QRectF(legend_x,y-4,9,9),QColor(RUNOFF_COLORS[j]))
            p.setPen(QPen(QColor(COLORS[m]),2.5,STYLES[m]))
            p.drawLine(QPointF(legend_x+13,y),QPointF(legend_x+36,y))
            p.setPen(QColor('#334553'))
            p.drawText(QPointF(legend_x+41,y+4),NAMES[m])
            legend_x+=p.fontMetrics().horizontalAdvance(NAMES[m])+62


def hydrograph_icon():
    """Compact original two-series icon; independent of QGIS theme resources."""
    from qgis.PyQt.QtGui import QPixmap,QIcon
    pix=QPixmap(24,24);pix.fill(Qt.transparent)
    p=QPainter(pix);p.setRenderHint(QPainter.Antialiasing,True)
    p.setPen(QPen(QColor('#506b7b'),1.4))
    p.drawLine(3,3,3,21);p.drawLine(3,21,22,21)
    for x,h in ((5,2),(9,5),(13,8),(17,4)):
        p.fillRect(x,3,3,h,QColor('#82b9db'))
    p.setPen(QPen(QColor('#147d6c'),2.1))
    path=QPainterPath(QPointF(4,20))
    path.cubicTo(8,20,9,10,12,11);path.cubicTo(16,12,17,18,22,20)
    p.drawPath(path);p.end()
    return QIcon(pix)


class TimeAreaPlot(QWidget):
    """Cumulative curve and interval columns with a clickable method legend."""
    rowHovered=pyqtSignal(int)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.result=None;self.edges=None;self.grouped={};self.histogram=False;self.selected=-1
        self.visible={}
        self.setMinimumHeight(155);self.setMouseTracking(True)
        self.chart_menu = ChartContextMenu(self, 'Curva tiempo–área',
                                           dataset=self._export_dataset, available=self._has_export)

    def _has_export(self):
        return self.edges is not None and any(self.visible.get(m, True) for m in self.grouped)

    def _export_dataset(self):
        if not self._has_export():
            return None
        methods = [m for m in self.grouped if self.visible.get(m, True)]
        x_title, y_title = 'Tiempo de aportación (h)', 'Área (km²)'
        area = self.result['area_m2'] / 1e6
        edges = np.asarray(self.edges)
        if self.histogram:
            times = (edges[1:] + edges[:-1]) / 2
            values = [np.asarray(self.grouped[m]) * area for m in methods]
            title, kind = 'Área aportante por intervalo', 'bar'
        else:
            times = edges
            values = [np.concatenate(([0.], np.cumsum(self.grouped[m]) * area)) for m in methods]
            title, kind = 'Superficie aportante acumulada', 'scatter'
        series = tuple(Series(NAMES[m], 0, i, COLORS[m][1:]) for i, m in enumerate(methods, 1))
        return (x_title, *(NAMES[m] for m in methods)), tuple(zip(times, *values)), (
            Chart(title, x_title, y_title, series, kind=kind),)

    def set_result(self,result,edges=None,grouped=None):
        self.result=result;self.edges=edges;self.grouped=grouped or {};self.selected=-1
        self.visible={m:self.visible.get(m,True) for m in self.grouped}
        self.update()

    def set_histogram(self,on):
        self.histogram=on;self.update()

    def set_row(self,row):
        if row!=self.selected:self.selected=row;self.update()

    def _rect(self):
        return QRectF(72,48,max(10,self.width()-104),max(10,self.height()-104))

    def _legend_rects(self):
        x=65;items=[];metrics=self.fontMetrics()
        for method in (self.grouped or {}):
            width=12+5+metrics.horizontalAdvance(NAMES[method])+25
            items.append((method,QRectF(x,20,width,20)))
            x+=width
        return items

    def _legend_at(self,point):
        return next((method for method,rect in self._legend_rects() if rect.contains(point)),None)

    def mouseMoveEvent(self,event):
        if not self.result or self.edges is None or not self.grouped:return
        point=QPointF(event.pos())
        legend=self._legend_at(point)
        if legend is not None:
            state='visible' if self.visible.get(legend,True) else 'oculta'
            self.setToolTip(f'{NAMES[legend]} · {state}. Clic para activar/desactivar la serie.')
            return
        rect=self._rect()
        if not rect.contains(point):
            self.setToolTip('')
            return
        t=(event.pos().x()-rect.left())/rect.width()*self.edges[-1]
        i=min(len(self.edges)-2,max(0,int(np.searchsorted(self.edges,t,side='right')-1)))
        methods=list(self.grouped)
        visible=[method for method in methods if self.visible.get(method,True)]
        if not visible:
            self.setToolTip('Activa una serie desde la leyenda para consultar sus valores.')
            return
        area=self.result['area_m2']/1e6
        if self.histogram:
            within=(t-self.edges[i])/max(1e-12,self.edges[i+1]-self.edges[i])
            method=visible[min(len(visible)-1,int(within*len(visible)))]
        else:
            y=(rect.bottom()-event.pos().y())/rect.height()*area
            method=min(visible,key=lambda m:abs(sum(self.grouped[m][:i+1])*area-y))
        j=methods.index(method);row=j*(len(self.edges)-1)+i
        self.set_row(row);self.rowHovered.emit(row)
        values=self.grouped[method]
        self.setToolTip(f'{NAMES[method]} · {fmt(self.edges[i])}–{fmt(self.edges[i+1])} h\n'
            f'Área parcial: {fmt(values[i]*area,2)} km² · acumulada: {fmt(sum(values[:i+1])*area,2)} km²')

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            method=self._legend_at(QPointF(event.pos()))
            if method is not None:
                self.visible[method]=not self.visible.get(method,True)
                self.setToolTip(f'{NAMES[method]} · '+('activada' if self.visible[method] else 'desactivada'))
                self.update()
                return
        self.mouseMoveEvent(event)

    def leaveEvent(self,event):
        self.setToolTip('')
        super().leaveEvent(event)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing,True)
        p.fillRect(self.rect(),QColor('white'))
        if not self.result or self.edges is None or not self.grouped:
            p.drawText(self.rect(),Qt.AlignCenter,'Curva tiempo–área e histograma de isocronas')
            return
        rect=self._rect();area=self.result['area_m2']/1e6
        edges=self.edges;methods=list(self.grouped);maximum=float(edges[-1])
        visible=[method for method in methods if self.visible.get(method,True)]
        candidates=visible or methods
        ymax=max(.00001,max(float(max(self.grouped[m]))*area for m in candidates)) if self.histogram else area
        step=max(1,int(math.ceil(ymax/8.0)))
        ytop=max(step,int(math.ceil(ymax/step))*step)
        p.setPen(QColor('#294958'))
        p.drawText(QPointF(65,15),'Área aportante por intervalo' if self.histogram else 'Superficie aportante acumulada')
        for method,legend_rect in self._legend_rects():
            enabled=self.visible.get(method,True)
            color=QColor(COLORS[method]) if enabled else QColor('#aab4ba')
            style=STYLES[method] if enabled else Qt.DotLine
            p.setPen(QPen(color,2,style))
            p.drawLine(QPointF(legend_rect.left(),31),QPointF(legend_rect.left()+12,31))
            p.setPen(QColor('#294958') if enabled else QColor('#89949a'))
            p.drawText(QPointF(legend_rect.left()+17,35),NAMES[method])
        for value in range(0,ytop+1,step):
            y=rect.bottom()-rect.height()*value/ytop
            p.setPen(QPen(QColor('#dce6eb'),1));p.drawLine(QPointF(rect.left(),y),QPointF(rect.right(),y))
            p.setPen(QColor('#496273'))
            p.drawText(QRectF(19,y-9,45,18),Qt.AlignRight|Qt.AlignVCenter,str(int(value)))
        bins=len(edges)-1
        tick_font=QFont(p.font());tick_font.setPointSizeF(max(7.0,tick_font.pointSizeF()-1.0));p.setFont(tick_font)
        for i in range(bins):
            x0=rect.left()+rect.width()*edges[i]/maximum
            x1=rect.left()+rect.width()*edges[i+1]/maximum
            p.setPen(QPen(QColor('#e1e8ec'),1));p.drawLine(QPointF(x0,rect.top()),QPointF(x0,rect.bottom()))
            p.setPen(QColor('#496273'))
            p.drawText(QRectF(x0,rect.bottom()+3,max(1.0,x1-x0),17),Qt.AlignCenter,axis_fmt((edges[i]+edges[i+1])/2))
        p.setPen(QPen(QColor('#e1e8ec'),1));p.drawLine(QPointF(rect.right(),rect.top()),QPointF(rect.right(),rect.bottom()))
        if self.histogram:
            count=max(1,len(visible))
            for j,method in enumerate(visible):
                for i,value in enumerate(self.grouped[method]):
                    x=rect.left()+rect.width()*edges[i]/maximum
                    w=rect.width()*(edges[i+1]-edges[i])/maximum/count
                    h=rect.height()*value*area/ytop
                    p.fillRect(QRectF(x+j*w,rect.bottom()-h,max(.5,w-1),h),QColor(COLORS[method]))
        else:
            for method in visible:
                path=QPainterPath(QPointF(rect.left(),rect.bottom()))
                for t,value in zip(edges[1:],np.cumsum(self.grouped[method])):
                    path.lineTo(rect.left()+rect.width()*t/maximum,rect.bottom()-rect.height()*value*area/ytop)
                p.setPen(QPen(QColor(COLORS[method]),2.0,STYLES[method]));p.drawPath(path)
        if 0<=self.selected<len(methods)*bins:
            j,i=divmod(self.selected,bins)
            x=rect.left()+rect.width()*edges[i]/maximum
            w=rect.width()*(edges[i+1]-edges[i])/maximum
            p.setPen(QPen(QColor('#425363'),1,Qt.DashLine));p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(x,rect.top(),w,rect.height()))
        p.setPen(QColor('#294958'))
        p.drawText(QRectF(rect.left(),rect.bottom()+21,rect.width(),18),Qt.AlignCenter,'Tiempo de aportación (h)')
        p.save();p.translate(12,rect.center().y());p.rotate(-90)
        p.drawText(QRectF(-rect.height()/2,-9,rect.height(),18),Qt.AlignCenter,'Área (km²)')
        p.restore()
