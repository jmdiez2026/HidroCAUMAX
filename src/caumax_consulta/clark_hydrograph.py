"""Synchronized ModClark charts for the map canvas and video."""
import math
import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QPointF, QRect, QRectF, QSize
from qgis.PyQt.QtGui import QColor, QPainter, QPen, QPainterPath, QImage, QFont, QFontMetrics
from qgis.PyQt.QtWidgets import QWidget
from qgis.core import QgsMapSettings, QgsMapRendererParallelJob, QgsPointXY, QgsCsException

from .chart_export import ChartContextMenu
from .chart_workbook import Chart, Series
from .clark_output import NAMES

WIDTH, HEIGHT = 308, 146
LEFT, TOP, BASE, SPAN = 13, 47, 115, 281


def _number(value):
    return f'{value:.2f}'.replace('.', ',')


def _chart_base(p, panel, index, title, current, detail):
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor('#b1c9da'),1))
    p.setBrush(QColor(255,255,255,248))
    p.drawRoundedRect(QRectF(1,1,WIDTH-2,HEIGHT-2),9,9)
    p.setPen(QColor('#103956'))
    font=QFont('Segoe UI')
    font.setPixelSize(14)
    font.setBold(True)
    while font.pixelSize()>10 and QFontMetrics(font).horizontalAdvance(title+'   '+current)>WIDTH-25:
        font.setPixelSize(font.pixelSize()-1)
    p.setFont(font)
    p.drawText(12,22,title)
    p.drawText(QRectF(105,4,190,24), Qt.AlignRight|Qt.AlignVCenter, current)
    font.setPixelSize(12)
    font.setBold(False)
    p.setFont(font)
    p.drawText(12,40,detail)
    dt = panel.result['event'].step_seconds / 3600.
    total = len(panel.result['rain'])*dt
    p.drawText(12,135,f'Tiempo {_number(index*dt)} / {_number(total)} h')
    p.setPen(QColor('#b1c9da'))
    p.drawLine(LEFT,TOP,LEFT,BASE)
    p.drawLine(LEFT,BASE,LEFT+SPAN,BASE)


def draw_chart(p, panel, index):
    series = panel.result['methods']['modclark_ki']
    values = series['q']
    scale = max(float(series['peak_m3s']), 1.e-12)
    p.save()
    _chart_base(p,panel,index,NAMES['modclark_ki'],f'Q = {_number(values[index])} m³/s',
                f"Qp = {_number(series['peak_m3s'])} m³/s")
    path=QPainterPath(QPointF(LEFT,BASE))
    for j in range(index+1):
        point=QPointF(LEFT+SPAN*j/len(values),BASE-(BASE-TOP)*float(values[j])/scale)
        path.lineTo(point)
    p.setPen(QPen(QColor('#126db8'),2))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.setBrush(QColor('#126db8'))
    p.drawEllipse(point,3.5,3.5)
    p.restore()


def draw_rain(p, panel, index):
    """Show the computed rainfall blocks and the current interval on the same timeline as Q."""
    rain = panel.result['rain']
    count = len(rain)
    p.save()
    _chart_base(p,panel,index,'Lluvia',f'P = {_number(rain[index])} mm',
                f'Acumulada = {_number(panel._cumulative[index])} mm')
    # Preserve short bursts even when multiple time steps share one pixel.
    bins = min(SPAN,count)
    edges = np.linspace(0,count,bins+1,dtype=int)
    heights = np.maximum.reduceat(rain,edges[:-1])
    scale = (BASE-TOP)/max(float(heights.max()),1.e-12)
    dx = SPAN/count
    p.setRenderHint(QPainter.Antialiasing,False)
    for a,b,depth in zip(edges,edges[1:],heights):
        if depth<=0:continue
        color = '#187caf' if b<=index else '#d3e6ee'
        height = max(1.,depth*scale)
        p.fillRect(QRectF(LEFT+a*dx,BASE-height,max(1.,(b-a)*dx-1),height),QColor(color))
    cursor = LEFT+index*dx
    orange = QColor('#cb580e')
    height = rain[index]*scale
    if height>0:
        p.fillRect(QRectF(cursor,BASE-height,max(1.,dx-1),height),orange)
    p.setPen(QPen(orange,1.5))
    p.drawLine(QPointF(cursor,TOP),QPointF(cursor,BASE+2))
    p.restore()


class _MapChart(QWidget):
    def __init__(self,canvas,panel,draw):
        super().__init__(canvas.viewport())
        self.panel=panel
        self.draw=draw
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(WIDTH,HEIGHT)
        name = 'Lluvia del episodio' if draw is draw_rain else NAMES['modclark_ki']
        self.chart_menu = ChartContextMenu(self, name, dataset=self._export_dataset,
                                           available=lambda: self.panel.result is not None)

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.RightButton:
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _export_dataset(self):
        result = self.panel.result
        if result is None:
            return None
        step = result['event'].step_seconds / 3600
        if self.draw is draw_rain:
            values = result['rain']
            title, y_title, kind = 'Lluvia', 'Precipitación (mm)', 'bar'
            rows = [(i * step, depth) for i, depth in enumerate(values, 1)]
        else:
            values = result['methods']['modclark_ki']['q']
            title, y_title, kind = NAMES['modclark_ki'], 'Caudal (m³/s)', 'scatter'
            rows = [(0., 0.)]
            rows.extend((i * step, value) for i, value in enumerate(values[:self.panel.slider.value() + 1]))
        x_title = 'Tiempo (h)'
        return (x_title, y_title), rows, (Chart(title, x_title, y_title, (Series(y_title, 0, 1),), kind=kind),)

    def paintEvent(self,event):
        if self.panel.result is None:return
        painter=QPainter(self)
        try:
            painter.scale(self.width()/WIDTH,self.height()/HEIGHT)
            self.draw(painter,self.panel,self.panel.slider.value())
        finally:painter.end()


class OutletChart(_MapChart):
    """Manage both overlays together so neither obscures the other."""
    def __init__(self,canvas,panel):
        super().__init__(canvas,panel,draw_chart)
        self.canvas=canvas
        self.rain_chart=_MapChart(canvas,panel,draw_rain)
        self._signals=(canvas.extentsChanged,canvas.destinationCrsChanged,
                       canvas.rotationChanged,canvas.mapCanvasRefreshed)
        for signal in self._signals:signal.connect(self.reposition)
        self.reposition()

    def update_frame(self):
        self.update()
        self.rain_chart.update()

    def reposition(self,*_):
        panel=self.panel
        point=panel.project.mapLayer(panel._point_id) if panel._point_id else None
        raster=panel.project.mapLayer(panel._raster_id) if panel._raster_id else None
        if not point or not raster:
            self.hide()
            self.rain_chart.hide()
            return
        a=panel.context.analysis
        settings=self.canvas.mapSettings()
        transform=settings.mapToPixel()
        try:
            pos=settings.layerToMapCoordinates(point,QgsPointXY(a.outlet_x,a.outlet_y))
            outlet=transform.transform(pos)
            # The D8 grid is cropped to the catchment boundary. Project its
            # corners to screen space also when the map is rotated.
            box=settings.layerExtentToOutputExtent(raster,raster.extent())
            corners=[transform.transform(QgsPointXY(x,y))
                     for x in (box.xMinimum(),box.xMaximum())
                     for y in (box.yMinimum(),box.yMaximum())]
        except QgsCsException:
            self.hide()
            self.rain_chart.hide()
            return
        if not all(math.isfinite(v) for pt in [outlet,*corners] for v in (pt.x(),pt.y())):
            self.hide()
            self.rain_chart.hide()
            return

        w,h=self.parentWidget().width(),self.parentWidget().height()
        gap=8
        scale=min(1.,max(.01,(w-2*gap)/WIDTH),max(.01,(h-3*gap)/(2*HEIGHT)))
        cw,ch=round(WIDTH*scale),round(HEIGHT*scale)
        self.setFixedSize(cw,ch)
        self.rain_chart.setFixedSize(cw,ch)
        x,y=round(outlet.x()),round(outlet.y())
        visible=0<=x<w and 0<=y<h
        self.setVisible(visible)
        if visible:
            left=x+20 if x+20+cw<=w else x-cw-20
            self.move(max(0,min(w-cw,left)),max(0,min(h-ch,y-ch//2)))
            self.raise_()

        xmin,xmax=min(pt.x() for pt in corners),max(pt.x() for pt in corners)
        ymin,ymax=min(pt.y() for pt in corners),max(pt.y() for pt in corners)
        if xmax<0 or xmin>w or ymax<0 or ymin>h:
            self.rain_chart.hide()
            return
        center=round((xmin+xmax-cw)/2)
        top=round(ymin)-ch-gap
        def at(left,upper):
            return QRect(max(0,min(w-cw,left)),max(0,min(h-ch,upper)),cw,ch)
        positions=[at(center,max(gap,top)),at(gap,gap),at(w-cw-gap,gap),
                   at(center,h-ch-gap),at(gap,h-ch-gap),at(w-cw-gap,h-ch-gap)]
        avoid=self.geometry().adjusted(-gap,-gap,gap,gap)
        chosen=next((r for r in positions if not visible or not r.intersects(avoid)),None)
        if chosen is None:
            # Very short canvases may need both charts aligned with the edges.
            self.move(self.x(),h-ch)
            chosen=positions[0]
            chosen.moveTop(0)
        self.rain_chart.move(chosen.topLeft())
        self.rain_chart.show()
        self.rain_chart.raise_()
        self.update_frame()

    def dispose(self):
        if sip.isdeleted(self):return
        for signal in self._signals:
            signal.disconnect(self.reposition)
        for widget in (self.rain_chart,self):
            widget.hide()
            widget.deleteLater()


def video_frame(panel,index):
    layer=panel.project.mapLayer(panel._raster_id)
    point=panel.project.mapLayer(panel._point_id)
    if not layer or not point:
        raise ValueError('Faltan las capas de animación.')
    settings=QgsMapSettings()
    settings.setDestinationCrs(layer.crs())
    settings.setLayers([point,layer])
    settings.setOutputSize(QSize(780,600))
    extent=layer.extent()
    extent.scale(1.12)
    settings.setExtent(extent)
    settings.setBackgroundColor(QColor('#f1f6fa'))
    job=QgsMapRendererParallelJob(settings)
    job.start()
    job.waitForFinished()
    if job.errors():raise ValueError(job.errors()[0].message)
    image=QImage(1280,720,QImage.Format_RGB32)
    image.fill(QColor('white'))
    p=QPainter(image)
    try:
        p.drawImage(20,65,job.renderedImage())
        p.setPen(QColor('#103956'))
        font=QFont('Segoe UI')
        font.setPixelSize(20)
        p.setFont(font)
        p.drawText(24,40,panel.variable.currentText())
        font.setPixelSize(16)
        p.setFont(font)
        p.drawText(24,698,panel.frame_summary.text())
        if panel.variable.currentData()=='routed_q':
            items=layer.renderer().legendSymbologyItems()
            if items:
                # The blue ramp is relative to each frame, also in exported video.
                label=items[-1][0] if len(items)==1 else 'Máximo del intervalo = '+items[-1][0]
                p.drawText(818,625,label)
                for j,(_,color) in enumerate(items):
                    p.fillRect(QRectF(818+438*j/len(items),638,438/len(items),12),color)
        for y,draw in ((122,draw_rain),(375,draw_chart)):
            p.save()
            p.translate(816,y)
            p.scale(1.44,1.44)
            draw(p,panel,index)
            p.restore()
    finally:p.end()
    return image
