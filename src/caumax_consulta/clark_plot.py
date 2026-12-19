"""Hydrologic hyetograph and direct-runoff chart for the event dialog."""
import math
from datetime import timedelta
import numpy as np
from qgis.PyQt.QtCore import Qt,QPointF,QRectF
from qgis.PyQt.QtGui import QPainter,QColor,QPen,QPainterPath
from qgis.PyQt.QtWidgets import QWidget
from .clark_output import NAMES

COLORS={'clark':'#1962a4','clark_d8':'#925eb0','modclark':'#0a8a73'}
RAIN='#82b9db'
EXCESS={'clark':'#204c81','clark_d8':'#925eb0','modclark':'#06906d'}


class HydrographPlot(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.result=None
        self.setMinimumSize(520,285)
        self.setMouseTracking(True)

    def set_result(self,result):
        self.result=result;self.update()

    def mouseMoveEvent(self,event):
        if not self.result:return
        x=event.pos().x()
        if 62<=x<=self.width()-24:
            r=self.result;n=len(r['rain'])
            i=min(n-1,max(0,int(n*(x-62)/max(1,self.width()-86))))
            at=r['event'].start+timedelta(seconds=(i+.5)*r['event'].step_seconds)
            lines=[at.strftime('%d/%m/%Y %H:%M:%S'),f"Lluvia: {r['rain'][i]:.3f} mm"]
            for method,data in r['methods'].items():
                lines.append(f"{NAMES[method]}: {data['q'][i]:.3f} m³/s · Pe: {data['excess_mm'][i]:.3f} mm")
            self.setToolTip('\n'.join(lines))
        else:self.setToolTip('')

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
        left,right=62,self.width()-24
        upper=QRectF(left,50,right-left,max(85,self.height()*.28))
        lower=QRectF(left,upper.bottom()+34,right-left,max(95,self.height()-upper.bottom()-91))
        width=upper.width()
        legend_x=left
        for color,label in ((RAIN,'Lluvia total'),*((EXCESS[m],'Pe '+('ModClark' if m=='modclark' else 'Clark')) for m in r['methods'] if m!='clark_d8' or 'clark' not in r['methods'])):
            p.fillRect(QRectF(legend_x,9,13,10),QColor(color));p.setPen(QColor('#334553'))
            p.drawText(QPointF(legend_x+17,19),label);legend_x+=p.fontMetrics().horizontalAdvance(label)+34
        p.setPen(QColor('#334553'));p.drawText(QPointF(left,42),'Precipitación / escorrentía efectiva (mm por intervalo)')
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
                p.drawText(QRectF(2,y-8,left-8,16),Qt.AlignRight|Qt.AlignVCenter,f'{value:.2f}')
                p.setPen(QPen(QColor('#dce6eb'),1))
            for j in range(6):
                x=left+width*j/5
                p.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()))
            p.setPen(QPen(QColor('#6f8b96'),1));p.drawRect(rect)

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
            effective=list(r['methods'].items())
            for j,(m,v) in enumerate(effective):
                if m=='clark_d8' and 'clark' in r['methods']:continue
                vv=float(np.max(v['excess_mm'][a:b]))/rainmax*upper.height()
                bw=barw/max(1,len(effective))
                p.fillRect(QRectF(x+j*bw,upper.top(),max(1,bw),vv),QColor(EXCESS[m]))
        p.setPen(QColor('#334553'));p.drawText(QPointF(left,lower.top()-11),'Caudal de escorrentía directa (m³/s)')
        for m,v in r['methods'].items():
            q=v['q'];path=QPainterPath()
            for k in range(count):
                a,b=boundaries[k:k+2]
                if b<=a:continue
                i=a+int(np.argmax(q[a:b]))
                pos=QPointF(left+width*(i+.5)/n,lower.bottom()-lower.height()*float(q[i])/qmax)
                if k==0:path.moveTo(pos)
                else:path.lineTo(pos)
            p.setPen(QPen(QColor(COLORS[m]),2.1));p.drawPath(path)
        # Time-axis labels carry date and clock for multi-day events.
        font=p.font();font.setPointSizeF(max(7.5,font.pointSizeF()-.75));p.setFont(font)
        p.setPen(QColor('#334553'))
        for j in range(6):
            at=r['event'].start+timedelta(seconds=n*dt*j/5)
            x=left+width*j/5
            text=at.strftime('%d/%m %H:%M')
            p.drawText(QRectF(x-43,lower.bottom()+4,86,17),Qt.AlignCenter,text)
        legend_x=left
        for m in r['methods']:
            p.setPen(QPen(QColor(COLORS[m]),2.5))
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
    """Cumulative area curves for each selected translation model."""
    def __init__(self,parent=None):
        super().__init__(parent);self.result=None;self.setMinimumHeight(155)

    def set_result(self,result):self.result=result;self.update()

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing,True)
        p.fillRect(self.rect(),QColor('white'))
        if not self.result:
            p.drawText(self.rect(),Qt.AlignCenter,'Curva tiempo–área acumulada')
            return
        r=self.result;dt=r['event'].step_seconds/3600
        rect=QRectF(58,26,max(10,self.width()-90),max(10,self.height()-65))
        p.setPen(QColor('#294958'));p.drawText(QPointF(58,18),'Superficie aportante acumulada (%)')
        for i in range(5):
            y=rect.bottom()-rect.height()*i/4
            p.setPen(QPen(QColor('#dce6eb'),1));p.drawLine(QPointF(rect.left(),y),QPointF(rect.right(),y))
            p.setPen(QColor('#496273'));p.drawText(QRectF(0,y-9,52,18),Qt.AlignRight|Qt.AlignVCenter,str(i*25))
        maximum=max(r['tc_h'],max(len(v['time_area'])*dt for v in r['methods'].values()))
        for i in range(5):
            x=rect.left()+rect.width()*i/4
            p.setPen(QPen(QColor('#dce6eb'),1));p.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()))
            p.setPen(QColor('#496273'));p.drawText(QRectF(x-24,rect.bottom()+3,48,18),Qt.AlignCenter,f'{maximum*i/4:.2f}')
        for m,v in r['methods'].items():
            f=np.r_[0.,np.cumsum(v['time_area'])]
            xs=np.arange(len(f))*dt
            path=QPainterPath(QPointF(rect.left(),rect.bottom()))
            for t,area in zip(xs[1:],f[1:]):
                path.lineTo(rect.left()+rect.width()*t/maximum,rect.bottom()-rect.height()*area)
            p.setPen(QPen(QColor(COLORS[m]),2.0));p.drawPath(path)
        p.setPen(QColor('#294958'));p.drawText(QRectF(rect.left(),rect.bottom()+18,rect.width(),19),Qt.AlignCenter,'Tiempo de aportación (h)')
