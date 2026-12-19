"""Hydrologic hyetograph and direct-runoff chart for the event dialog."""
import math
from datetime import timedelta
import numpy as np
from qgis.PyQt.QtCore import Qt,QPointF,QRectF,pyqtSignal
from qgis.PyQt.QtGui import QPainter,QColor,QPen,QPainterPath
from qgis.PyQt.QtWidgets import QWidget
from .clark_output import NAMES

COLORS={'clark':'#135eae','clark_d8':'#287cce','modclark_ki':'#0088bb'}
STYLES={'clark':Qt.SolidLine,'clark_d8':Qt.DashLine,'modclark_ki':Qt.DashDotLine}
RAIN='#1769b5'
RUNOFF='#ff2028'

def fmt(value,dec=2):return f'{value:.{dec}f}'.replace('.',',')

def axis_fmt(value):
    """Axis labels with at most one decimal and Spanish decimal separator."""
    return f'{value:.1f}'.rstrip('0').rstrip('.').replace('.',',')


class HydrographPlot(QWidget):
    rowHovered=pyqtSignal(int)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.result=None;self.selected=-1;self.axis_minutes=30
        self.setMinimumSize(520,285)
        self.setMouseTracking(True)

    def set_result(self,result):
        self.result=result;self.selected=-1;self.update()

    def set_axis_minutes(self,value):
        self.axis_minutes=value;self.update()

    def set_row(self,row):
        if self.selected!=row:self.selected=row;self.update()

    def _plot_rects(self):
        left,right=78,self.width()-24
        upper,lower=self._plot_rects()
        return upper,lower

    def mouseMoveEvent(self,event):
        if not self.result:return
        point=QPointF(event.pos())
        upper,lower=self._plot_rects()
        if not upper.contains(point) and not lower.contains(point):
            self.setToolTip('')
            return
        r=self.result;n=len(r['rain'])
        x=event.pos().x()
        i=min(n-1,max(0,int(n*(x-upper.left())/max(1,upper.width()))))
        start=r['event'].start+timedelta(seconds=i*r['event'].step_seconds)
        end=start+timedelta(seconds=r['event'].step_seconds)
        at=start+timedelta(seconds=.5*r['event'].step_seconds)
        self.set_row(i);self.rowHovered.emit(i)
        lines=[f"Intervalo: {start.strftime('%d/%m/%Y %H:%M:%S')} – {end.strftime('%H:%M:%S')}",
               f"Tiempo central: {at.strftime('%d/%m/%Y %H:%M:%S')}"]
        if upper.contains(point):
            lines.append(f"Precipitación: {fmt(r['rain'][i],3)} mm")
            if r['methods']:
                runoff=next(iter(r['methods'].values()))['excess_mm'][i]
                lines.append(f"Escorrentía: {fmt(runoff,3)} mm")
        else:
            for method,data in r['methods'].items():
                lines.append(f"{NAMES[method]}: {fmt(data['q'][i],3)} m³/s")
        self.setToolTip('\n'.join(lines))

    def mousePressEvent(self,event):self.mouseMoveEvent(event)

    def leaveEvent(self,event):
        self.setToolTip('')
        super().leaveEvent(event)

    @staticmethod
    def _line(painter,a,b,color,width=1):
        painter.setPen(QPen(QColor(color),width));painter.drawLine(a,b)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        p.fillRect(self.rect(),QColor('#ffffff'))
        p.setPen(QColor('#264353'))
        if self.result is None:
            p.drawText(self.rect(),Qt.AlignCenter,'Calcule un episodio para ver el pluviograma y los hidrogramas.')
            return
        r=self.result;dt=r['event'].step_seconds;n=len(r['rain'])
        hours=n*dt/3600
        left,right=78,self.width()-24
        upper=QRectF(left,50,right-left,max(85,self.height()*.28))
        lower=QRectF(left,upper.bottom()+34,right-left,max(95,self.height()-upper.bottom()-91))
        width=upper.width()
        legend_x=left
        legend_items=[(RAIN,'Precipitación')]
        if r['methods']:
            # Effective rainfall is calculated once from P₀ and is common to
            # Clark and ModClark; do not duplicate it in the legend.
            legend_items.append((RUNOFF,'Escorrentía'))
        for color,label in legend_items:
            p.fillRect(QRectF(legend_x,9,13,10),QColor(color));p.setPen(QColor('#334553'))
            p.drawText(QPointF(legend_x+17,19),label);legend_x+=p.fontMetrics().horizontalAdvance(label)+34
        rainmax=max(.01,float(np.max(r['rain'])),*(float(np.max(v['excess_mm'])) for v in r['methods'].values()))
        qmax=max(.01,*(float(np.max(v['q'])) for v in r['methods'].values()))
        # Five grid lines, numeric ticks, inverted hyetograph.
        for rect,maximum,invert in ((upper,rainmax,True),(lower,qmax,False)):
            p.setPen(QPen(QColor('#dce6eb'),1))
            for j in range(5):
                ratio=j/4;y=rect.top()+rect.height()*ratio
                p.drawLine(QPointF(left,y),QPointF(right,y))
                value=maximum*(ratio if invert else 1-ratio)
                p.setPen(QColor('#45616e'))
                p.drawText(QRectF(18,y-8,left-26,16),Qt.AlignRight|Qt.AlignVCenter,axis_fmt(value))
                p.setPen(QPen(QColor('#dce6eb'),1))
            ticks=max(1,int(math.ceil(hours*60/self.axis_minutes)))
            stride=max(1,math.ceil(ticks/500))
            for j in range(0,ticks+1,stride):
                fraction=j*self.axis_minutes/(hours*60)
                if fraction>1:break
                x=left+width*fraction
                p.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()))
            p.setPen(QPen(QColor('#6f8b96'),1));p.drawRect(rect)

        # Vertical axis titles; numeric tick labels remain horizontal.
        for rect,label in ((upper,'Volumen (mm)'),(lower,'Caudal (m³/s)')):
            p.save();p.translate(11,rect.center().y());p.rotate(-90)
            p.drawText(QRectF(-rect.height()/2,-10,rect.height(),20),Qt.AlignCenter,label)
            p.restore()

        # Bin only the drawing when there are more intervals than pixels.
        # The CSV/model retains the original computational ordinates.
        count=min(n,max(1,int(width)))
        boundaries=np.linspace(0,n,count+1,dtype=int)
        for k in range(count):
            a,b=boundaries[k:k+2]
            if b<=a:continue
            x=left+width*a/n;barw=max(1.,width*(b-a)/n)
            height=float(np.max(r['rain'][a:b]))/rainmax*upper.height()
            p.fillRect(QRectF(x,upper.top(),barw,height),QColor(RAIN))
            if r['methods']:
                # The same effective-rainfall hyetograph feeds all routing
                # methods, so draw its red bars once rather than once/method.
                runoff=next(iter(r['methods'].values()))['excess_mm']
                vv=float(np.max(runoff[a:b]))/rainmax*upper.height()
                p.fillRect(QRectF(x,upper.top(),barw,vv),QColor(RUNOFF))
        for m,v in r['methods'].items():
            q=v['q'];path=QPainterPath()
            for k in range(count):
                a,b=boundaries[k:k+2]
                if b<=a:continue
                i=a+int(np.argmax(q[a:b]))
                pos=QPointF(left+width*(i+.5)/n,lower.bottom()-lower.height()*float(q[i])/qmax)
                if k==0:path.moveTo(pos)
                else:path.lineTo(pos)
            p.setPen(QPen(QColor(COLORS[m]),2.1,STYLES[m]));p.drawPath(path)
        # Time-axis labels carry date and clock for multi-day events.
        font=p.font();font.setPointSizeF(max(7.5,font.pointSizeF()-.75));p.setFont(font)
        p.setPen(QColor('#334553'))
        ticks=max(1,int(math.ceil(hours*60/self.axis_minutes)))
        label_stride=max(1,math.ceil(ticks*95/max(1,width)))
        for j in range(0,ticks+1,label_stride):
            seconds=j*self.axis_minutes*60
            if seconds>n*dt:break
            at=r['event'].start+timedelta(seconds=seconds)
            x=left+width*seconds/(n*dt)
            text=at.strftime('%d/%m %H:%M')
            p.drawText(QRectF(x-43,lower.bottom()+4,86,17),Qt.AlignCenter,text)
        if 0<=self.selected<n:
            x=left+width*(self.selected+.5)/n
            p.setPen(QPen(QColor('#596771'),1,Qt.DashLine))
            p.drawLine(QPointF(x,upper.top()),QPointF(x,lower.bottom()))
            for method,data in r['methods'].items():
                y=lower.bottom()-lower.height()*float(data['q'][self.selected])/qmax
                p.setBrush(QColor(COLORS[method]));p.drawEllipse(QPointF(x,y),3,3)
        legend_x=left
        for m in r['methods']:
            p.setPen(QPen(QColor(COLORS[m]),2.5,STYLES[m]))
            y=lower.bottom()+35;p.drawLine(QPointF(legend_x,y),QPointF(legend_x+16,y))
            p.setPen(QColor('#334553'));p.drawText(QPointF(legend_x+21,y+4),NAMES[m])
            legend_x+=p.fontMetrics().horizontalAdvance(NAMES[m])+35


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
    """Cumulative curve and interval columns, sharing the grouped data table."""
    rowHovered=pyqtSignal(int)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.result=None;self.edges=None;self.grouped={};self.histogram=False;self.selected=-1
        self.setMinimumHeight(155);self.setMouseTracking(True)

    def set_result(self,result,edges=None,grouped=None):
        self.result=result;self.edges=edges;self.grouped=grouped or {};self.selected=-1;self.update()

    def set_histogram(self,on):
        self.histogram=on;self.update()

    def set_row(self,row):
        if row!=self.selected:self.selected=row;self.update()

    def _rect(self):
        return QRectF(65,39,max(10,self.width()-96),max(10,self.height()-78))

    def mouseMoveEvent(self,event):
        if not self.result or self.edges is None or not self.grouped:return
        rect=self._rect()
        if not rect.contains(QPointF(event.pos())):return
        t=(event.pos().x()-rect.left())/rect.width()*self.edges[-1]
        i=min(len(self.edges)-2,max(0,int(np.searchsorted(self.edges,t,side='right')-1)))
        methods=list(self.grouped)
        area=self.result['area_m2']/1e6
        if self.histogram:
            within=(t-self.edges[i])/max(1e-12,self.edges[i+1]-self.edges[i])
            j=min(len(methods)-1,int(within*len(methods)))
        else:
            y=(rect.bottom()-event.pos().y())/rect.height()*area
            j=min(range(len(methods)),key=lambda k:abs(sum(self.grouped[methods[k]][:i+1])*area-y))
        row=j*(len(self.edges)-1)+i
        self.set_row(row);self.rowHovered.emit(row)
        values=self.grouped[methods[j]]
        self.setToolTip(f'{NAMES[methods[j]]} · {fmt(self.edges[i])}–{fmt(self.edges[i+1])} h\n'
            f'Área parcial: {fmt(values[i]*area,3)} km² · acumulada: {fmt(sum(values[:i+1])*area,3)} km²')

    def mousePressEvent(self,event):self.mouseMoveEvent(event)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing,True)
        p.fillRect(self.rect(),QColor('white'))
        if not self.result or self.edges is None or not self.grouped:
            p.drawText(self.rect(),Qt.AlignCenter,'Curva tiempo–área e histograma de isocronas');return
        rect=self._rect();area=self.result['area_m2']/1e6
        edges=self.edges;methods=list(self.grouped);maximum=float(edges[-1])
        ymax=max(.00001,max(float(max(f))*area for f in self.grouped.values())) if self.histogram else area
        p.setPen(QColor('#294958'));p.drawText(QPointF(65,15),'Área aportante por intervalo (km²)' if self.histogram else 'Superficie aportante acumulada (km²)')
        legend_x=65
        for m in methods:
            p.setPen(QPen(QColor(COLORS[m]),2,STYLES[m]));p.drawLine(QPointF(legend_x,25),QPointF(legend_x+12,25))
            p.setPen(QColor('#294958'));p.drawText(QPointF(legend_x+17,29),NAMES[m])
            legend_x+=p.fontMetrics().horizontalAdvance(NAMES[m])+25
        for i in range(5):
            y=rect.bottom()-rect.height()*i/4
            p.setPen(QPen(QColor('#dce6eb'),1));p.drawLine(QPointF(rect.left(),y),QPointF(rect.right(),y))
            p.setPen(QColor('#496273'));p.drawText(QRectF(0,y-9,59,18),Qt.AlignRight|Qt.AlignVCenter,fmt(ymax*i/4,3))
        steps=min(10,max(4,len(edges)-1))
        for i in range(steps+1):
            t=maximum*i/steps;x=rect.left()+rect.width()*i/steps
            p.setPen(QPen(QColor('#dce6eb'),1));p.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()))
            p.setPen(QColor('#496273'));p.drawText(QRectF(x-25,rect.bottom()+3,50,18),Qt.AlignCenter,fmt(t))
        for j,m in enumerate(methods):
            f=self.grouped[m]
            if self.histogram:
                for i,v in enumerate(f):
                    x=rect.left()+rect.width()*edges[i]/maximum
                    w=rect.width()*(edges[i+1]-edges[i])/maximum/len(methods)
                    h=rect.height()*v*area/ymax
                    p.fillRect(QRectF(x+j*w,rect.bottom()-h,max(.5,w-1),h),QColor(COLORS[m]))
            else:
                path=QPainterPath(QPointF(rect.left(),rect.bottom()))
                for t,v in zip(edges[1:],np.cumsum(f)):
                    path.lineTo(rect.left()+rect.width()*t/maximum,rect.bottom()-rect.height()*v)
                p.setPen(QPen(QColor(COLORS[m]),2.0,STYLES[m]));p.drawPath(path)
        if 0<=self.selected<len(methods)*(len(edges)-1):
            j,i=divmod(self.selected,len(edges)-1)
            x=rect.left()+rect.width()*edges[i]/maximum;w=rect.width()*(edges[i+1]-edges[i])/maximum
            p.setPen(QPen(QColor('#425363'),1,Qt.DashLine));p.setBrush(Qt.NoBrush);p.drawRect(QRectF(x,rect.top(),w,rect.height()))
        p.setPen(QColor('#294958'));p.drawText(QRectF(rect.left(),rect.bottom()+19,rect.width(),19),Qt.AlignCenter,'Tiempo de aportación (h)')
