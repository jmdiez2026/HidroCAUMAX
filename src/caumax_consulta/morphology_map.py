"""Interactive basin preview; the navigation state never changes the analysis."""
from math import atan2, ceil, cos, degrees, radians, sin

from qgis.core import (QgsCoordinateReferenceSystem, QgsMapRendererParallelJob,
                       QgsMapSettings, QgsRasterLayer, QgsRectangle)
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QTransform
from qgis.PyQt.QtWidgets import QWidget

from .map_services import GOOGLE_SERVICE, build_xyz_uri
from .morphology_charts import mapped_rect, map_key, map_key_rectangles, paint_layers
from .morphology_relief import DEFAULT_TILT, MAX_TILT, MIN_TILT, Perspective, image
from .pfafstetter import MODE


def satellite():
    layer = QgsRasterLayer(build_xyz_uri(GOOGLE_SERVICE), GOOGLE_SERVICE.title, 'wms')
    if not layer.isValid():
        raise ValueError('Google Satellite no disponible.')
    layer.setAttribution(GOOGLE_SERVICE.attribution)
    layer.setAttributionUrl(GOOGLE_SERVICE.attribution_url)
    return layer


def options(d, preview=False):
    mode = d.mode.currentText()
    selected = d.active_row if preview else d.selected
    section = selected if mode=='Dimensiones' and selected>=0 else None
    above = None
    if mode=='Hipsometría' and selected>=0:
        above = d.analysis.diagnostics['hypsometric_curve']['elevation_m'][selected]
    return d.field,mode=='Dimensiones',mode==MODE,selected,section,above


class BasinMap(QWidget):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.setMinimumSize(310,185)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.request)
        self.job = self.layer = self.photo = self.cache = self.base = None
        self.message = ''
        self.drag = self.press = self.target = None
        self.rotation_mode = False
        self.spin = None
        self.rotating = False
        self.plan_angle = 0.
        self.angle = -32
        self.tilt = DEFAULT_TILT
        self.mesh = self.prepared = self.preview_texture = None
        self._flat_fallback = False
        self.fit()

    def fit(self):
        self.in_context = False
        self.zoom = 1.
        self.offset = QPointF()
        self.refresh()

    def context(self):
        self.fit()
        self.in_context = True

    def set_rotation_mode(self, enabled):
        self.rotation_mode = enabled
        if self.spin is None and self.drag is None:
            self.setCursor(self._idle_cursor())

    def _idle_cursor(self):
        return Qt.SizeAllCursor if self.rotation_mode else Qt.OpenHandCursor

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
        button = event.button()
        if self.spin is not None or self.drag is not None:
            return
        if button == Qt.RightButton or (button == Qt.LeftButton and self.rotation_mode):
            perspective = self.dialog.background.currentData() == '3d'
            azimuth = self.angle if perspective else self.plan_angle
            self.spin = button, event.localPos(), perspective, azimuth, self.tilt
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        elif button == Qt.LeftButton:
            self.drag = self.press = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()

    def _rotate_at(self, pos):
        _, start, perspective, azimuth, tilt = self.spin
        delta = pos-start
        if not self.rotating:
            if delta.manhattanLength() <= 3:
                return
            self.rotating = True
            self.timer.stop()
            self.dialog.preview_row(None)
        angle = (azimuth+.9*delta.x()) % 360
        if perspective:
            self.angle = angle
            self.tilt = min(MAX_TILT,max(MIN_TILT,tilt+.45*delta.y()))
            self.cache = self.mesh = self.target = None
            self._flat_fallback = False
        else:
            self.plan_angle = angle
        self.update()

    def mouseMoveEvent(self,event):
        if self.spin is not None:
            self._rotate_at(event.localPos())
        elif self.drag is None:
            row = self.row_at(event.pos())
            self.setCursor(Qt.PointingHandCursor if row is not None else self._idle_cursor())
            self.dialog.hint(self,event.globalPos(),row)
        else:
            if self.press is not None and (event.pos()-self.press).manhattanLength() <= 3:
                return
            self.press = None
            self.offset += QPointF(event.pos()-self.drag)
            self.drag = event.pos()
            self.refresh()

    def mouseReleaseEvent(self,event):
        button = event.button()
        if self.spin is not None and button == self.spin[0]:
            self._rotate_at(event.localPos())
            moved = self.rotating
            self.spin = None
            self.rotating = False
            self.preview_texture = None
            if moved:
                self.refresh()
            elif button == Qt.LeftButton:
                self._select_at(event.pos())
        elif button == Qt.LeftButton and self.drag is not None:
            if self.press is not None and (event.pos()-self.press).manhattanLength() <= 3:
                self._select_at(event.pos())
            self.drag = self.press = None
        else:
            return
        self.setCursor(self._idle_cursor())
        event.accept()

    def _select_at(self, pos):
        row = self.row_at(pos)
        if row is not None:
            self.dialog.select_row(row)

    def row_at(self,pos):
        d = self.dialog
        box = QRectF(self.rect())
        pos = QPointF(pos)
        if not d.data or not box.contains(pos) or any(panel.contains(pos) for panel in map_key_rectangles(box)):
            return
        scale,center = self.frame()
        if d.background.currentData()=='3d' and self.target is not None and self.mesh:
            box = self.target
            uv = self.mesh.locate((pos.x()-box.left())*self.mesh.clip[2]/box.width(),
                                  (pos.y()-box.top())*self.mesh.clip[3]/box.height())
            if uv is None:
                return
            west,south,east,north = d.display_terrain.extent
            x,y = west+uv[0]*(east-west),north-uv[1]*(north-south)
        else:
            if d.background.currentData()=='3d' and d.display_terrain is not None and not self._flat_fallback:
                return
            unrotated = self._plan_rotation(box).inverted()[0].map(pos)
            delta = unrotated-box.center()
            x,y = center[0]+delta.x()/scale,center[1]-delta.y()/scale
        return self.row_at_xy(x,y,3/scale)

    def row_at_xy(self,x,y,tolerance):
        d = self.dialog
        west,south,east,north = d.data.extent
        u,v = (x-west)/(east-west),(north-y)/(north-south)
        if not (0 <= u < 1 and 0 <= v < 1):
            return
        mode = d.mode.currentText()
        field = d.field or d.data.distributions[0]
        if mode==MODE:
            if d.data.official:
                return d.data.official.locate(x,y,tolerance)
            return
        grid = field.image
        index = int(grid[int(v*grid.shape[0]),int(u*grid.shape[1])])-1
        if index < 0:
            return
        if mode=='Dimensiones':
            a,b = d.data.origin,d.data.far
            dx,dy = b[0]-a[0],b[1]-a[1]
            station = ((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy)**.5
            return d.section_row(station)
        elif mode=='Hipsometría':
            heights = d.analysis.diagnostics.get('hypsometric_curve',{}).get('elevation_m',[])
            if len(heights):
                z = d.data.elevations[int(v*grid.shape[0]),int(u*grid.shape[1])]
                return min(range(len(heights)),key=lambda i:abs(heights[i]-z))
        else:
            return index

    def leaveEvent(self,event):
        self.dialog.preview_row(None)
        super().leaveEvent(event)

    def showEvent(self,event):
        self.refresh()

    def hideEvent(self,event):
        self.spin = self.drag = self.press = self.preview_texture = None
        self.rotating = False
        self.setCursor(self._idle_cursor())
        super().hideEvent(event)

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
        if d.background.currentData()=='3d' and self.in_context:
            self.in_context = False
        if d.data and d.background.currentData()=='satellite':
            self.message = 'Cargando Google Satellite…'
            self.timer.start(220)
        else:
            self.photo = None
            self.message = ''
        self.update()

    def frame(self):
        data = self.dialog.data
        left,bottom,right,top = (data.official.bounds if self.in_context and data.official
                                 and data.official.picture else data.extent)
        width,height = right-left,top-bottom
        scale = min((self.width()-48)/width,(self.height()-76)/height)
        if self.plan_angle and self.dialog.background.currentData() != '3d':
            theta = radians(self.plan_angle)
            c,s = abs(cos(theta)),abs(sin(theta))
            scale = min(scale,(self.width()-48)/(width*c+height*s),
                        (self.height()-76)/(width*s+height*c))
        scale *= self.zoom
        return scale,((left+right)/2-self.offset.x()/scale,(top+bottom)/2+(self.offset.y()+12)/scale)

    def _plan_rotation(self, box):
        transform = QTransform()
        if self.plan_angle and self.dialog.background.currentData() != '3d':
            center = box.center()+self.offset-QPointF(0,12)
            transform.translate(center.x(),center.y())
            transform.rotate(self.plan_angle)
            transform.translate(-center.x(),-center.y())
        return transform

    def request(self):
        d = self.dialog
        if not self.isVisible() or not d.data or d.background.currentData()!='satellite':
            return
        try:
            if self.layer is None:
                self.layer = satellite()
            scale,(x,y) = self.frame()
            box = QRectF(self.rect())
            view = self._plan_rotation(box).inverted()[0].mapRect(box)
            shift = view.center()-box.center()
            x,y = x+shift.x()/scale,y-shift.y()/scale
            size = QSize(ceil(view.width()),ceil(view.height()))
            w,h = size.width()/(2*scale),size.height()/(2*scale)
            settings = QgsMapSettings()
            settings.setLayers([self.layer])
            settings.setDestinationCrs(QgsCoordinateReferenceSystem.fromWkt(d.analysis.crs_wkt))
            settings.setBackgroundColor(QColor(Qt.transparent))
            settings.setOutputSize(size)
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
        terrain = self.dialog.display_terrain
        if self.prepared is None or self.prepared[0] is not terrain or self.prepared[1] != data.extent:
            self.prepared = terrain,data.extent,Perspective.prepare(terrain, data.extent)
            self.mesh = None
        screen_pixels = max(self.width(), self.height()) * self.devicePixelRatioF()
        # The projected basin occupies only part of the square raster. Keep
        # detail on large/HiDPI views and reuse the projection after zoom out.
        if self.rotating:
            resolution = 384
        else:
            resolution = min(2048, max(1280, 256 * ceil(2.8 * screen_pixels * max(1., self.zoom) / 256)))
        if self.mesh is None or self.mesh.resolution < resolution:
            self.mesh = Perspective(terrain, data.extent, self.angle, resolution=resolution,
                                    tilt=self.tilt, prepared=self.prepared[2])
            self.cache = None
        contours = self.dialog.contours
        opacity = self.dialog.highlight_opacity
        key = (self.dialog.mode.currentIndex(),args[3],id(contours),id(args[0]),id(data.official),
               id(self.base),opacity if args[3]>=0 else None)
        if not self.cache or self.cache[0]!=key:
            if self.rotating and self.preview_texture is not None and self.preview_texture[0] == key:
                texture = self.preview_texture[1]
            else:
                texture = self._draped_texture(terrain, data, args, contours, opacity)
                if self.rotating:
                    self.preview_texture = key,texture
            self.cache = key,self.mesh.render(texture)
        return self.cache[1]

    def _draped_texture(self, terrain, data, args, contours, opacity):
        west,south,east,north = terrain.extent
        left,bottom,right,top = data.extent
        span = max(right-left,top-bottom)
        factor = min(4096/max(east-west,north-south), .62*self.mesh.resolution/span)
        texture = self.base.scaled(max(2,round((east-west)*factor)),
                                   max(2,round((north-south)*factor)),Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
        painter = QPainter(texture)
        try:
            stroke = max(1., factor*span/520)
            painter.scale(stroke,stroke)
            frame = QRectF(0,0,texture.width()/stroke,texture.height()/stroke)
            rect = mapped_rect(data.extent,frame,factor/stroke,((west+east)/2,(south+north)/2))
            paint_layers(painter,rect,data,*args,backdrop=True,contours=contours,perspective=True,
                         highlight_opacity=opacity)
        finally:
            painter.end()
        return texture

    def paintEvent(self,event):
        d = self.dialog
        if d.data is None:
            return
        data = d.data
        terrain = d.display_terrain
        mode = d.background.currentData()
        scale,center = self.frame()
        box = QRectF(self.rect())
        def place(bounds):
            return mapped_rect(bounds,box,scale,center)
        p = QPainter(self)
        try:
            p.fillRect(box,QColor('#edf3f5'))
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            gain = self.target = None
            self._flat_fallback = False
            args = options(d,preview=True)
            p.save()
            p.setWorldTransform(self._plan_rotation(box), True)
            if mode=='satellite' and self.photo:
                p.drawImage(place(self.photo[1]),self.photo[0])
            if mode in ('relief','3d') and terrain is not None:
                if self.base is None:
                    self.base = image(terrain.pixels).convertToFormat(QImage.Format_RGBA8888_Premultiplied)
                if mode=='3d':
                    try:
                        photo = self.scene(data,args)
                    except ValueError as exc:
                        d.status.setText(str(exc)+' Se muestra el mapa en planta.')
                        photo = None
                        self._flat_fallback = True
                if mode=='3d' and photo is not None:
                    gain = self.mesh.gain
                    size = photo.size().scaled(self.width()-24,self.height()-55,Qt.KeepAspectRatio)
                    target = QRectF(0,0,size.width()*self.zoom,size.height()*self.zoom)
                    target.moveCenter(box.center()+self.offset-QPointF(0,18))
                    self.target = target
                    p.drawImage(target,photo)
                else:
                    p.drawImage(place(terrain.extent),self.base)
            p.setRenderHint(QPainter.SmoothPixmapTransform,False)
            if gain is None:
                paint_layers(p,place(data.extent),data,*args,backdrop=mode!='plain',contours=d.contours,
                             highlight_opacity=d.highlight_opacity)
            p.restore()
            north = self.plan_angle if mode != '3d' else 0.
            if gain is not None:
                theta = radians(self.angle)
                north = degrees(atan2(sin(theta),sin(radians(self.tilt))*cos(theta)))
            map_key(p,box,data,d.field,args[2],scale,gain,True,north)
            if mode=='satellite':
                label = self.message or GOOGLE_SERVICE.attribution
                p.fillRect(QRectF(0,0,min(self.width()-38,p.fontMetrics().horizontalAdvance(label)+16),21),
                           QColor(255,255,255,220))
                p.drawText(6,15,label)
        finally:
            p.end()
