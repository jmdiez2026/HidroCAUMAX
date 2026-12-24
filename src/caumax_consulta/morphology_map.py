"""Interactive basin preview; the navigation state never changes the analysis."""
from qgis.core import (QgsCoordinateReferenceSystem, QgsMapRendererParallelJob,
                       QgsMapSettings, QgsRasterLayer, QgsRectangle)
from qgis.PyQt.QtCore import QPointF, QRectF, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QWidget

from .map_services import GOOGLE_SERVICE, build_xyz_uri
from .morphology_charts import mapped_rect, map_key, paint_layers
from .morphology_relief import image, Perspective


def satellite():
    layer = QgsRasterLayer(build_xyz_uri(GOOGLE_SERVICE), GOOGLE_SERVICE.title, 'wms')
    if not layer.isValid():
        raise ValueError('Google Satellite no disponible.')
    layer.setAttribution(GOOGLE_SERVICE.attribution)
    layer.setAttributionUrl(GOOGLE_SERVICE.attribution_url)
    return layer


def options(d):
    mode = d.mode.currentText()
    section = d.selected if mode=='Dimensiones' and d.selected>=0 else None
    return d.field,mode=='Dimensiones',mode=='Red D8',d.selected,section


class BasinMap(QWidget):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.setMinimumSize(310,185)
        self.setToolTip('Rueda para acercar o alejar · Arrastra para desplazar · Doble clic para encajar')
        self.setCursor(Qt.OpenHandCursor)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.request)
        self.job = self.layer = self.photo = self.cache = self.base = None
        self.message = ''
        self.drag = None
        self.angle = -32
        self.mesh = None
        self.fit()

    def fit(self):
        self.zoom = 1.
        self.offset = QPointF()
        self.refresh()

    def orbit(self):
        self.angle = (self.angle+45)%360
        self.cache = self.mesh = None
        self.update()

    def zoom_by(self, steps, pos=None):
        old = self.zoom
        self.zoom = max(.35,min(12.,old*1.22**steps))
        anchor = QPointF() if pos is None else QPointF(pos)-QRectF(self.rect()).center()
        anchor += QPointF(0,18 if self.dialog.background.currentData()=='3d' else 12)
        self.offset = anchor+(self.offset-anchor)*(self.zoom/old)
        self.refresh()

    def wheelEvent(self,event):
        self.zoom_by(event.angleDelta().y()/120,event.pos())
        event.accept()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.drag = event.pos()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self,event):
        if self.drag is not None:
            self.offset += QPointF(event.pos()-self.drag)
            self.drag = event.pos()
            self.refresh()

    def mouseReleaseEvent(self,event):
        self.drag = None
        self.setCursor(Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self,event):
        self.fit()

    def showEvent(self,event):
        self.refresh()

    def resizeEvent(self,event):
        self.refresh()

    def stop(self):
        self.timer.stop()
        if self.job:
            job,self.job = self.job,None
            job.finished.disconnect(self.finished)
            job.cancel()
            job.deleteLater()

    def refresh(self,*_):
        self.stop()
        d = self.dialog
        if d.data and d.background.currentData()=='satellite':
            self.message = 'Cargando Google Satellite…'
            self.timer.start(220)
        else:
            self.photo = None
            self.message = ''
        self.update()

    def frame(self):
        left,bottom,right,top = self.dialog.data.extent
        scale = self.zoom*min((self.width()-48)/(right-left),(self.height()-76)/(top-bottom))
        return scale,((left+right)/2-self.offset.x()/scale,(top+bottom)/2+(self.offset.y()+12)/scale)

    def request(self):
        d = self.dialog
        if not self.isVisible() or not d.data or d.background.currentData()!='satellite':
            return
        try:
            if self.layer is None:
                self.layer = satellite()
            scale,(x,y) = self.frame()
            w,h = self.width()/(2*scale),self.height()/(2*scale)
            settings = QgsMapSettings()
            settings.setLayers([self.layer])
            settings.setDestinationCrs(QgsCoordinateReferenceSystem.fromWkt(d.analysis.crs_wkt))
            settings.setBackgroundColor(QColor(Qt.transparent))
            settings.setOutputSize(self.size())
            settings.setExtent(QgsRectangle(x-w,y-h,x+w,y+h))
            self.bounds = (x-w,y-h,x+w,y+h)
            self.job = QgsMapRendererParallelJob(settings)
            self.job.finished.connect(self.finished)
            self.job.start()
        except (ValueError,RuntimeError) as error:
            self.message = str(error)
            self.update()

    def finished(self):
        job = self.job
        if job is None or self.sender()!=job:
            return
        self.job = None
        photo = job.renderedImage()
        job.deleteLater()
        if photo.isNull() or not any(photo.pixelColor(x,y).alpha()
                for x in range(0,photo.width(),32) for y in range(0,photo.height(),32)):
            self.message = 'Sin imagen de Google · Revisa la conexión o el zoom'
        else:
            self.photo = photo,self.bounds
            self.message = ''
        self.update()

    def scene(self, data, args):
        key = (self.dialog.mode.currentIndex(),self.dialog.selected)
        if not self.cache or self.cache[0]!=key:
            t = data.terrain
            west,south,east,north = t.extent
            factor = 1500/max(east-west,north-south)
            texture = self.base.scaled(max(2,round((east-west)*factor)),
                                       max(2,round((north-south)*factor)),Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
            painter = QPainter(texture)
            try:
                painter.scale(2.5,2.5)
                rect = mapped_rect(data.extent,QRectF(0,0,texture.width()/2.5,texture.height()/2.5),factor/2.5,((west+east)/2,(south+north)/2))
                paint_layers(painter,rect,data,*args,backdrop=True)
            finally:
                painter.end()
            if self.mesh is None:
                self.mesh = Perspective(t,data.extent,self.angle)
            self.cache = key,self.mesh.render(texture)
        return self.cache[1]

    def paintEvent(self,event):
        d = self.dialog
        if d.data is None:
            return
        data = d.data
        mode = d.background.currentData()
        scale,center = self.frame()
        box = QRectF(self.rect())
        def place(bounds):
            return mapped_rect(bounds,box,scale,center)
        p = QPainter(self)
        try:
            p.fillRect(box,QColor('#edf3f5'))
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            gain = None
            args = options(d)
            if mode=='satellite' and self.photo:
                p.drawImage(place(self.photo[1]),self.photo[0])
            if mode in ('relief','3d') and data.terrain:
                if self.base is None:
                    self.base = image(data.terrain.pixels)
                if mode=='3d':
                    photo = self.scene(data,args)
                    gain = self.mesh.gain
                    size = photo.size().scaled(self.width()-24,self.height()-55,Qt.KeepAspectRatio)
                    target = QRectF(0,0,size.width()*self.zoom,size.height()*self.zoom)
                    target.moveCenter(box.center()+self.offset-QPointF(0,18))
                    p.drawImage(target,photo)
                else:
                    p.drawImage(place(data.terrain.extent),self.base)
            p.setRenderHint(QPainter.SmoothPixmapTransform,False)
            if gain is None:
                paint_layers(p,place(data.extent),data,*args,backdrop=mode!='plain')
            map_key(p,box,data,d.field,args[2],scale,gain,True,self.angle)
            if mode=='satellite':
                label = self.message or GOOGLE_SERVICE.attribution
                p.fillRect(QRectF(0,0,min(self.width()-38,p.fontMetrics().horizontalAdvance(label)+16),21),
                           QColor(255,255,255,220))
                p.drawText(6,15,label)
        finally:
            p.end()
