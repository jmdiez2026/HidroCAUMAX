"""Outlet hydrograph shared by the map canvas and video."""
from qgis.PyQt.QtCore import Qt, QPointF, QRectF, QSize
from qgis.PyQt.QtGui import QColor, QPainter, QPen, QPainterPath, QImage, QFont
from qgis.PyQt.QtWidgets import QWidget
from qgis.core import QgsMapSettings, QgsMapRendererParallelJob, QgsPointXY


def draw_chart(p, panel, index):
    series = panel.result['methods']['modclark_ki']
    values = series['q']
    scale = max(float(series['peak_m3s']), 1.e-12)
    step = panel.result['event'].step_seconds
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor('#b1c9da'),1))
    p.setBrush(QColor(255,255,255,246))
    p.drawRoundedRect(QRectF(1,1,306,144),9,9)
    p.setPen(QColor('#103956'))
    font=QFont('Segoe UI')
    font.setPixelSize(14)
    font.setBold(True)
    p.setFont(font)
    p.drawText(12,22,('ModClark    Q = %.3f m³/s' % values[index]).replace('.',','))
    font.setPixelSize(12)
    font.setBold(False)
    p.setFont(font)
    p.drawText(12,40,('Pico %.3f m³/s' % series['peak_m3s']).replace('.',','))
    p.drawText(12,135,('Tiempo %.2f / %.2f h' % ((index+1)*step/3600,len(values)*step/3600)).replace('.',','))
    p.setPen(QColor('#b1c9da'))
    p.drawLine(13,46,13,115)
    p.drawLine(13,115,294,115)
    path=QPainterPath()
    for j in range(index+1):
        point=QPointF(13+281*(j+.5)/len(values),115-68*float(values[j])/scale)
        if j: path.lineTo(point)
        else: path.moveTo(point)
    p.setPen(QPen(QColor('#126db8'),2))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.setBrush(QColor('#126db8'))
    p.drawEllipse(point,3.5,3.5)
    p.restore()


class OutletChart(QWidget):
    def __init__(self,canvas,panel):
        super().__init__(canvas.viewport())
        self.canvas=canvas
        self.panel=panel
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(308,146)
        canvas.extentsChanged.connect(self.reposition)
        canvas.mapCanvasRefreshed.connect(self.reposition)
        self.reposition()

    def reposition(self):
        layer=self.panel.project.mapLayer(self.panel._point_id) if self.panel._point_id else None
        if not layer:
            self.hide()
            return
        a=self.panel.context.analysis
        settings=self.canvas.mapSettings()
        pos=settings.layerToMapCoordinates(layer,QgsPointXY(a.outlet_x,a.outlet_y))
        pixel=settings.mapToPixel().transform(pos)
        x,y=round(pixel.x()),round(pixel.y())
        w,h=self.parentWidget().width(),self.parentWidget().height()
        self.setVisible(0<=x<w and 0<=y<h)
        left=x+20 if x+328<=w else x-328
        self.move(max(0,min(w-308,left)),max(0,min(h-146,y-73)))
        self.raise_()
        self.update()

    def paintEvent(self,event):
        if self.panel.result is None:return
        painter=QPainter(self)
        try:draw_chart(painter,self.panel,self.panel.slider.value())
        finally:painter.end()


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
        p.translate(816,230)
        p.scale(1.44,1.44)
        draw_chart(p,panel,index)
    finally:p.end()
    return image
