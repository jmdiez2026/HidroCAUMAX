"""Interactive basin preview; the navigation state never changes the analysis."""
from math import atan2, ceil, cos, degrees, isfinite, radians, sin

import numpy as np
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                       QgsPointXY, QgsProject, QgsRasterLayer)
from qgis.PyQt.QtCore import QPointF, QRectF, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPen, QTransform
from qgis.PyQt.QtWidgets import QMenu, QToolTip, QWidget

from .basin_morphology import hypsometric_curve
from .map_services import GOOGLE_SERVICE, build_xyz_uri
from .morphology_background import BACKGROUND_OPTIONS, BackgroundLoader
from .morphology_buffer import buffer_bounds, visible_extent
from .morphology_charts import (_draw_mask, _highlight_color, _raster, mapped_rect, map_key,
                                map_key_rectangles, paint_layers)
from .morphology_relief import DEFAULT_TILT, MAX_TILT, MIN_TILT, Perspective, camera_pose, image, shade
from .morphology_raster_view import (RasterDrape, draw_raster_legend, raster_style_key,
                                     selection_mask)
from .pfafstetter import MODE


_REMOTE = frozenset(key for _, key in BACKGROUND_OPTIONS)
PROFILE_MODE = 'Perfil longitudinal'


def _hypsometry_mask(values, preview):
    if isinstance(preview, tuple):
        return selection_mask(values, preview)
    return values <= preview


def satellite():
    layer = QgsRasterLayer(build_xyz_uri(GOOGLE_SERVICE), GOOGLE_SERVICE.title, 'wms')
    if not layer.isValid():
        raise ValueError('Google Satellite no disponible.')
    layer.setAttribution(GOOGLE_SERVICE.attribution)
    layer.setAttributionUrl(GOOGLE_SERVICE.attribution_url)
    return layer


def options(d, preview=False):
    mode = d.mode_key
    selected = (-1 if mode == PROFILE_MODE or d.raster_mode
                else (d.active_row if preview or d.threshold_filter.active else d.selected))
    section = selected if mode=='Dimensiones' and selected>=0 else None
    above = None
    if mode=='Hipsometría' and selected>=0:
        curve = hypsometric_curve(d.data,d.analysis)
        above = curve['elevation_m'][selected]
        if getattr(d.data,'outlet_hypsometry',None) is not None and above == curve['zmin_m']:
            above = -float('inf')
    return d.field,mode=='Dimensiones',mode==MODE,selected,section,above


class BasinMap(QWidget):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        free_basin = getattr(dialog, '_free_basin', False)
        self._background_color = QColor('white' if free_basin else '#edf3f5')
        self.image_menu = QMenu(self) if free_basin else None
        if self.image_menu is not None:
            # Some platforms send a context event on press, before a rotation drag.
            self.setContextMenuPolicy(Qt.PreventContextMenu)
        self._map_key_areas = ()
        self._raster_drape = RasterDrape()
        self._raster_hover_panel = None
        self.setMinimumSize(310,185)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.request)
        self.loader = BackgroundLoader(self)
        self.loader.ready.connect(self._background_ready)
        self.loader.failed.connect(self._background_failed)
        self._requested = self.photo = self.cache = self.base = None
        self._base_key = self._surface = None
        self._capture_terrain = self._capture_scope = self._capture_frame = None
        self.message = ''
        self.drag = self.press = self.target = None
        self.rotation_mode = False
        self.spin = None
        self.rotating = False
        self.plan_angle = 0.
        self.angle = -32
        self.tilt = DEFAULT_TILT
        self.roll = 0.
        self.mesh = self.prepared = self.preview_texture = None
        self._hypsometry_projection = self._hypsometry_image = None
        self._altimetry_classes = None
        self.target_rotation = QTransform()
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

    def _is_3d(self):
        return self.dialog.view.currentData() == '3d'

    def zoom_by(self, steps, pos=None):
        old = self.zoom
        self.zoom = max(.35,min(12.,old*1.22**steps))
        anchor = QPointF() if pos is None else QPointF(pos)-QRectF(self.rect()).center()
        anchor += QPointF(0,18 if self._is_3d() else 12)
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
            perspective = self._is_3d()
            azimuth = self.angle if perspective else self.plan_angle
            alabeo = self.roll if perspective and event.modifiers() & Qt.ShiftModifier else None
            self.spin = button,event.localPos(),perspective,azimuth,self.tilt,alabeo
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        elif button == Qt.LeftButton:
            self.drag = self.press = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()

    def _rotate_at(self, pos):
        _, start, perspective, azimuth, tilt, roll = self.spin
        delta = pos-start
        if not self.rotating:
            if delta.manhattanLength() <= 3:
                return
            self.rotating = True
            self.timer.stop()
            catalogue = self._sentinel_catalogue
            if catalogue is not None:
                catalogue.cancel()
            self.dialog.clear_chart_hover('map')
            self.clear_profile_hover()
            self.dialog.preview_row(None)
        angle = (azimuth+.9*delta.x()) % 360
        if roll is not None:
            self.roll = (roll+.9*delta.x()) % 360.
            self.target = None
        elif perspective:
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
            if self.dialog.linked_chart_mode:
                self._preview_altitude(event.pos())
            elif self.dialog.mode_key == PROFILE_MODE:
                self._preview_profile(event.pos(), event.globalPos())
            elif self.dialog.raster_mode:
                self._preview_raster(event.pos())
            else:
                row = self.row_at(event.pos())
                self.setCursor(Qt.PointingHandCursor if row is not None else self._idle_cursor())
                self.dialog.hint(self,event.globalPos(),row)
        else:
            if self.press is not None and (event.pos()-self.press).manhattanLength() <= 3:
                return
            if self.press is not None:
                self.dialog.clear_chart_hover('map')
                self.clear_profile_hover()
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
            elif self.image_menu is not None and self.rect().contains(event.pos()):
                self.image_menu.popup(event.globalPos())
        elif button == Qt.LeftButton and self.drag is not None:
            if self.press is not None and (event.pos()-self.press).manhattanLength() <= 3:
                self._select_at(event.pos())
            self.drag = self.press = None
        else:
            return
        self.setCursor(self._idle_cursor())
        event.accept()

    def _select_at(self, pos):
        if self.dialog.linked_chart_mode:
            self._preview_altitude(pos, pin=True)
            return
        if self.dialog.mode_key == PROFILE_MODE:
            self.select_profile_at(pos)
            return
        if self.dialog.raster_mode:
            self._preview_raster(pos, pin=True)
            return
        row = self.row_at(pos)
        if row is not None:
            self.dialog.select_row(row)

    def row_at(self,pos):
        ground = self._ground_at(pos)
        if ground is not None:
            return self.row_at_xy(*ground)
        return None

    def _ground_at(self, pos):
        d = self.dialog
        box = QRectF(self.rect())
        pos = QPointF(pos)
        key_areas = self._map_key_areas if getattr(d, '_free_basin', False) else map_key_rectangles(box)
        if not d.data or not box.contains(pos) or any(panel.contains(pos) for panel in key_areas):
            return
        scale,center = self.frame()
        if self._is_3d() and self.target is not None and self.mesh:
            box = self.target
            pos = self.target_rotation.inverted()[0].map(pos)
            uv = self.mesh.locate((pos.x()-box.left())*self.mesh.clip[2]/box.width(),
                                  (pos.y()-box.top())*self.mesh.clip[3]/box.height())
            if uv is None:
                return
            west,south,east,north = self.prepared[0].extent
            x,y = west+uv[0]*(east-west),north-uv[1]*(north-south)
        else:
            if self._is_3d() and d.map_terrain is not None and not self._flat_fallback:
                return
            unrotated = self._plan_rotation(box).inverted()[0].map(pos)
            delta = unrotated-box.center()
            x,y = center[0]+delta.x()/scale,center[1]-delta.y()/scale
        return x, y, 3 / scale

    def _preview_raster(self, pos, *, pin=False):
        raster = self._terrain_raster()
        ground = self._ground_at(pos)
        panel = getattr(self.dialog, 'terrain_raster_panel', None)
        if raster is None or ground is None or panel is None:
            self.clear_raster_hover()
            return
        point = QgsPointXY(*ground[:2])
        analysis = self.dialog.analysis
        source = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
        target = raster['layer'].crs()
        if source != target:
            try:
                transform = QgsCoordinateTransform(source, target, QgsProject.instance())
                point = transform.transform(point)
            except QgsCsException:
                self.clear_raster_hover()
                return
        self._raster_hover_panel = panel
        panel.set_raster_3d_hover(point, pin=pin)
        self.setCursor(Qt.CrossCursor)

    def clear_raster_hover(self):
        panel, self._raster_hover_panel = self._raster_hover_panel, None
        if panel is not None:
            panel.set_raster_3d_hover(None)

    def row_at_xy(self,x,y,tolerance):
        d = self.dialog
        mode = d.mode_key
        if mode == PROFILE_MODE or d.raster_mode:
            return None
        west,south,east,north = d.data.extent
        u,v = (x-west)/(east-west),(north-y)/(north-south)
        if not (0 <= u < 1 and 0 <= v < 1):
            return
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
            curve = hypsometric_curve(d.data,d.analysis)
            heights = curve.get('elevation_m',[])
            if len(heights):
                z = d.data.elevations[int(v*grid.shape[0]),int(u*grid.shape[1])]
                if getattr(d.data,'outlet_hypsometry',None) is not None and z <= curve['zmin_m']:
                    return len(heights)-1
                return min(range(len(heights)),key=lambda i:abs(heights[i]-z))
        else:
            return index

    def _altitude_at(self, pos):
        ground = self._ground_at(pos)
        if ground is None:
            return None, None
        x, y = ground[:2]
        data = self.dialog.data
        west, south, east, north = data.extent
        u, v = (x - west) / (east - west), (north - y) / (north - south)
        if not (0 <= u < 1 and 0 <= v < 1):
            return None, None
        heights = data.elevations
        z = float(heights[int(v * heights.shape[0]), int(u * heights.shape[1])])
        return (z, (x, y)) if isfinite(z) else (None, None)

    def _preview_altitude(self, pos, *, pin=False):
        elevation, point = self._altitude_at(pos)
        found = self.dialog.apply_chart_altitude(elevation, 'map', pin=pin, point=point)
        self.setCursor(Qt.CrossCursor if found else self._idle_cursor())

    def leaveEvent(self,event):
        self.dialog.clear_chart_hover('map')
        self.clear_profile_hover()
        self.clear_raster_hover()
        self.dialog.preview_row(None)
        super().leaveEvent(event)

    def showEvent(self,event):
        self.refresh()

    def hideEvent(self,event):
        self.dialog.clear_chart_hover('map')
        self.clear_profile_hover()
        self.clear_raster_hover()
        self.spin = self.drag = self.press = self.preview_texture = None
        self.rotating = False
        self.setCursor(self._idle_cursor())
        super().hideEvent(event)

    def resizeEvent(self,event):
        self.refresh()

    def stop(self):
        self.timer.stop()
        self.loader.cancel()
        self._requested = None
        catalogue = self._sentinel_catalogue
        if catalogue is not None:
            catalogue.cancel()

    @property
    def _sentinel_catalogue(self):
        # A temporary export view must not trigger or cancel the live catalogue.
        if getattr(self.dialog, 'map', None) is self:
            return getattr(self.dialog, 'sentinel_search', None)
        return None

    def terrain_changed(self):
        self._surface = self._base_key = self.base = self.mesh = self.prepared = None
        self.cache = self.preview_texture = self.target = None
        self._hypsometry_projection = self._hypsometry_image = None
        self.refresh()

    def refresh(self,*_):
        self.timer.stop()
        d = self.dialog
        catalogue = self._sentinel_catalogue
        if catalogue is not None:
            catalogue.cancel()
        if self._is_3d() and self.in_context:
            self.in_context = False
        mode = d.background.currentData()
        if d.data and mode == 'sentinel' and catalogue is not None:
            if self._requested and self._requested[0] != mode:
                self.loader.cancel()
                self._requested = None
            if self.photo and self.photo.key != mode:
                self.photo = None
            self.timer.start(250)
            self.update()
            return
        if d.data and mode in _REMOTE:
            day = d.background_date if mode == 'sentinel' else None
            if self.photo and (self.photo.key,self.photo.date) != (mode,day):
                self.photo = None
            spec = self._background_spec(day)
            if spec != self._requested:
                self.loader.cancel()
                self._requested = None
                self.message = 'Cargando el fondo…'
                self.timer.start(220)
        else:
            self.stop()
            self.photo = None
            self.message = ''
        self.update()

    def _scope(self):
        if self._capture_scope is not None:
            return self._capture_scope
        d = self.dialog
        terrain = d.map_terrain
        distance = d.buffer_distance
        wide = d.background.currentData() == 'area' and not distance
        key = (id(d.analysis),id(terrain),distance,wide)
        if self._surface is None or self._surface[0] != key:
            if wide and terrain is not None:
                bounds = projected = terrain.extent
            else:
                geometry = d.analysis.geometry_wkb
                bounds = buffer_bounds(geometry,distance) if distance else d.data.extent
                projected = (visible_extent(terrain,geometry,distance) if terrain is not None
                             else None) or bounds
            self._surface = key,bounds,projected
        return self._surface[1:]

    def capture_image(self, terrain=None, *, recalculated=None):
        """Render the current viewport at three times its logical resolution."""
        view = self
        if terrain is not None or recalculated is not None:
            view = BasinMap(recalculated or self.dialog)
            view.hide()
            view.resize(self.size())
            view._capture_terrain = terrain
            view._capture_scope = self._scope()
            view._capture_frame = self.frame()
            view.photo, view.message = self.photo, self.message
            view.in_context = self.in_context
            view.zoom, view.offset = self.zoom, QPointF(self.offset)
            view.plan_angle = self.plan_angle
            view.angle, view.tilt, view.roll = self.angle, self.tilt, self.roll
        try:
            factor = 3
            output = QImage(self.width()*factor, self.height()*factor, QImage.Format_RGB32)
            if output.isNull():
                raise ValueError('No se pudo reservar la imagen de la cuenca.')
            output.setDevicePixelRatio(factor)
            output.setDotsPerMeterX(11811)
            output.setDotsPerMeterY(11811)
            output.fill(view._background_color)
            with QPainter(output) as painter:
                view.render(painter)
            if view is not self and view._flat_fallback:
                raise ValueError('No se pudo crear la perspectiva con el MDT de exportación.')
            return output
        finally:
            if view is not self:
                view.stop()
                view.deleteLater()

    def frame(self):
        if self._capture_frame is not None:
            return self._capture_frame
        data = self.dialog.data
        bounds,_ = self._scope()
        left,bottom,right,top = (data.official.bounds if self.in_context and data.official
                                 and data.official.picture else bounds)
        width,height = right-left,top-bottom
        scale = min((self.width()-48)/width,(self.height()-76)/height)
        if self.plan_angle and not self._is_3d():
            theta = radians(self.plan_angle)
            c,s = abs(cos(theta)),abs(sin(theta))
            scale = min(scale,(self.width()-48)/(width*c+height*s),
                        (self.height()-76)/(width*s+height*c))
        scale *= self.zoom
        return scale,((left+right)/2-self.offset.x()/scale,(top+bottom)/2+(self.offset.y()+12)/scale)

    def _plan_rotation(self, box):
        return self._rotation(box.center()+self.offset-QPointF(0,12),
                              self.plan_angle if not self._is_3d() else 0.)

    @staticmethod
    def _rotation(center, angle):
        transform = QTransform()
        if angle:
            transform.translate(center.x(),center.y())
            transform.rotate(angle)
            transform.translate(-center.x(),-center.y())
        return transform

    def _background_spec(self, day):
        mode = self.dialog.background.currentData()
        if self._is_3d() and self.dialog.map_terrain is not None:
            _,bounds = self._scope()
            left,bottom,right,top = bounds
            width,height = right-left,top-bottom
            factor = 1440/max(width,height)
            size = max(1,ceil(width*factor)),max(1,ceil(height*factor))
        else:
            scale,(x,y) = self.frame()
            box = QRectF(self.rect())
            view = self._plan_rotation(box).inverted()[0].mapRect(box)
            shift = view.center()-box.center()
            x,y = x+shift.x()/scale,y-shift.y()/scale
            size = ceil(view.width()),ceil(view.height())
            w,h = size[0]/(2*scale),size[1]/(2*scale)
            bounds = x-w,y-h,x+w,y+h
        return mode, bounds, size, day

    def request(self):
        d = self.dialog
        mode = d.background.currentData()
        if not self.isVisible() or not d.data or mode not in _REMOTE:
            return
        catalogue = self._sentinel_catalogue
        if mode == 'sentinel' and catalogue is not None:
            try:
                bounds, size = self.sentinel_visible_view()
            except ValueError as error:
                catalogue.unavailable(str(error))
                return
            catalogue.request(bounds, d.analysis.crs_wkt, size)
            return
        spec = self._background_spec(d.background_date if mode == 'sentinel' else None)
        if spec == self._requested:
            return
        self._requested = spec
        mode,bounds,size,day = spec
        self.loader.request(mode,bounds,d.analysis.crs_wkt,size,date=day)

    def sentinel_visible_view(self):
        if not (self._is_3d() and self.target is not None and self.mesh is not None):
            _, bounds, size, _ = self._background_spec(None)
            return bounds, size
        target, mesh = self.target, self.mesh
        clip_x, clip_y, width, height = mesh.clip
        rows, cols = mesh.dest
        x = target.left() + (cols - clip_x + .5) * target.width() / width
        y = target.top() + (rows - clip_y + .5) * target.height() / height
        rotation = self.target_rotation
        screen_x = rotation.m11()*x + rotation.m21()*y + rotation.dx()
        screen_y = rotation.m12()*x + rotation.m22()*y + rotation.dy()
        visible = (0 <= screen_x) & (screen_x < self.width()) & (0 <= screen_y) & (screen_y < self.height())
        if not visible.any():
            raise ValueError('Desplaza la vista hasta mostrar terreno para buscar imágenes Sentinel-2.')
        u, v = mesh.uv[0][visible], mesh.uv[1][visible]
        terrain = self.prepared[0]
        west, south, east, north = terrain.extent
        dx, dy = east-west, north-south
        margin_x, margin_y = .5*dx/terrain.heights.shape[1], .5*dy/terrain.heights.shape[0]
        bounds = (max(west, west + float(u.min())*dx - margin_x),
                  max(south, north - float(v.max())*dy - margin_y),
                  min(east, west + float(u.max())*dx + margin_x),
                  min(north, north - float(v.min())*dy + margin_y))
        return bounds, (self.width(), self.height())

    def sentinel_catalogue_loading(self):
        if (self._requested is not None and
                (self.photo is None or (self.photo.bounds, self.photo.date) != (self._requested[1], self._requested[3]))):
            self.loader.cancel()
            self._requested = None

    def show_sentinel_scene(self, scene=None, bounds=None, crs_wkt=None, size=None):
        if scene is None:
            self.loader.cancel()
            self._requested = self.photo = None
            self.message = ''
        else:
            day = scene['date']
            spec = 'sentinel', bounds, size, day, scene
            if spec == self._requested:
                return
            if self.photo and self.photo.date != day:
                self.photo = None
            self._requested = spec
            self.message = 'Cargando el fondo…'
            self.loader.request('sentinel', bounds, crs_wkt, size, date=day, scene=scene)
        self.update()

    def _background_ready(self, photo):
        if self._requested and (photo.key,photo.date) == (self._requested[0],self._requested[3]):
            self.photo = photo
            self.message = ''
            self.update()

    def _background_failed(self, message):
        if self._sentinel_catalogue is not None and self._requested and self._requested[0] == 'sentinel':
            self._requested = None
        self.message = message
        self.update()

    def scene(self, terrain, data, args, *, transient_highlight=False, classes=None, drape=None):
        _,extent = self._scope()
        if self.prepared is None or self.prepared[0] is not terrain or self.prepared[1] != extent:
            self.prepared = terrain,extent,Perspective.prepare(terrain,extent)
            self.mesh = None
        screen_pixels = max(self.width(), self.height()) * self.devicePixelRatioF()
        # The projected basin occupies only part of the square raster. Keep
        # detail on large/HiDPI views and reuse the projection after zoom out.
        if self.rotating:
            resolution = 384
        else:
            resolution = min(2048, max(1280, 256 * ceil(2.8 * screen_pixels * max(1., self.zoom) / 256)))
        if self.mesh is None or self.mesh.resolution < resolution:
            azimuth,tilt,_ = camera_pose(self.angle,self.tilt,self.roll)
            self.mesh = Perspective(terrain,extent,azimuth,resolution=resolution,
                                    tilt=tilt,prepared=self.prepared[2],cut_walls=self.dialog._free_basin)
            self.cache = None
            self._hypsometry_projection = self._hypsometry_image = None
        contours = self.dialog.contours
        opacity = self.dialog.highlight_opacity
        raster_mode = self.dialog.raster_mode
        threshold = None if transient_highlight or raster_mode else self.dialog.threshold_filter.overlay
        threshold_key = (threshold.metric, threshold.value) if threshold else None
        profile = self._profile()
        profile_key = (id(profile.rows), len(profile.relief_routes()[1])) if profile is not None else None
        key = (self.dialog.mode_key,args[3],id(contours),id(args[0]),id(data.official),
               id(self.base),id(self.photo),threshold_key,opacity if args[3]>=0 or threshold else None,
               profile_key, raster_style_key(drape['layer']) if drape is not None else None,
               id(classes))
        if not self.cache or self.cache[0]!=key:
            if self.rotating and self.preview_texture is not None and self.preview_texture[0] == key:
                texture = self.preview_texture[1]
            else:
                texture = self._draped_texture(terrain, data, args, contours, opacity, threshold,
                                               raster_mode, drape, classes)
                if self.rotating:
                    self.preview_texture = key,texture
            self.cache = key,self.mesh.render(texture)
        return self.cache[1]

    def _draped_texture(self, terrain, data, args, contours, opacity, threshold, raster_mode=False, raster=None,
                        classes=None):
        west,south,east,north = terrain.extent
        left,bottom,right,top = self.prepared[1]
        span = max(right-left,top-bottom)
        factor = min(4096/max(east-west,north-south), .62*self.mesh.resolution/span)
        terrain_image = self.base.scaled(max(2,round((east-west)*factor)),
                                         max(2,round((north-south)*factor)),Qt.IgnoreAspectRatio,
                                         Qt.SmoothTransformation)
        texture = QImage(terrain_image)
        painter = QPainter(texture)
        try:
            center = (west+east)/2,(south+north)/2
            if self.photo:
                original = QRectF(texture.rect())
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.drawImage(mapped_rect(self.photo.bounds,original,factor,center),self.photo.image)
                painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
                painter.drawImage(0,0,terrain_image)
                painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            if raster is not None:
                self._raster_drape.paint(painter, QRectF(texture.rect()), terrain.extent, raster['layer'], opacity=.84)
            stroke = max(1., factor*span/520)
            painter.scale(stroke,stroke)
            frame = QRectF(0,0,texture.width()/stroke,texture.height()/stroke)
            rect = mapped_rect(data.extent,frame,factor/stroke,center)
            backdrop = self.dialog.background.currentData() != 'plain'
            profile = self._profile()
            paint_layers(painter,rect,data,*args,backdrop=backdrop,contours=contours,perspective=True,
                         highlight_opacity=opacity,highlight_color=self.dialog.highlight_color,
                         threshold=threshold,
                         emphasize_background=self.dialog._free_basin,
                         profile=profile.relief_routes() if profile is not None else None,
                         show_classes=not raster_mode, classes=classes)
        finally:
            painter.end()
        return texture

    def _hypsometry_overlay(self, terrain, data, elevation, color):
        grid = data.distributions[0].image
        source = data, self.mesh, grid
        projection = self._hypsometry_projection
        if projection is None or any(a is not b for a, b in zip(projection[0], source)):
            # Reuse the visible ground lookup. The basin grid and the display
            # terrain can have different resolutions and extents.
            west, south, east, north = terrain.extent
            left, bottom, right, top = data.extent
            height, width = grid.shape
            u, v = self.mesh.uv
            x = ((west - left) + u * (east - west)) * (width / (right - left))
            y = ((top - north) + v * (north - south)) * (height / (top - bottom))
            inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
            cols = x.clip(0, width - 1).astype(np.int32)
            rows = y.clip(0, height - 1).astype(np.int32)
            values = np.where(inside & (grid[rows, cols] > 0), data.elevations[rows, cols], np.inf)
            self._hypsometry_projection = projection = source, values
            self._hypsometry_image = None

        key = elevation, color.rgba()
        if self._hypsometry_image is None or self._hypsometry_image[0] != key:
            left, top, width, height = self.mesh.clip
            rows, cols = self.mesh.dest
            pixels = np.zeros((height, width), np.uint8)
            pixels[rows - top, cols - left] = _hypsometry_mask(projection[1], elevation)
            self._hypsometry_image = key, _raster(pixels, [color])
        return self._hypsometry_image[1]

    def _altimetry_style(self, data):
        distribution = self.dialog.linked_altimetry()
        if distribution is None or not distribution.rows:
            self._altimetry_classes = None
            return None, None
        rows = distribution.rows
        cached = self._altimetry_classes
        if cached is None or cached[0] is not data or cached[1] is not rows:
            elevations = data.elevations
            minimum, maximum = rows[0][0], rows[-1][1]
            grid = np.searchsorted([row[0] for row in rows], elevations, side='right')
            valid = np.isfinite(elevations) & (elevations <= maximum)
            if self.dialog.use_outlet_minimum:
                # The displayed MDT retains cells below the closure elevation.
                np.maximum(grid, 1, out=grid)
            grid[~valid] = 0
            colors = [QColor(distribution.color_for_index(i)) for i in range(len(rows))]
            self._altimetry_classes = cached = data, rows, (grid, colors), (colors, minimum, maximum)
        return cached[2], cached[3]

    def _local_image(self, terrain, mode):
        key = id(terrain),mode
        if self.base is None or self._base_key != key:
            pixels = terrain.pixels
            if mode == 'multidirectional':
                west,south,east,north = terrain.extent
                h,w = terrain.heights.shape
                pixels = shade(terrain.heights,(east-west)/w,(north-south)/h,multidirectional=True)
            elif mode == 'plain':
                pixels = pixels.copy()
                pixels[:,:,:3] = 224,233,237
            self.base = image(pixels).convertToFormat(QImage.Format_RGBA8888_Premultiplied)
            self._base_key = key
        return self.base

    def _draw_perspective(self, painter, box, photo, preview=None, *, opacity=1.):
        azimuth,tilt,roll = camera_pose(self.angle,self.tilt,self.roll)
        theta = radians(roll)
        c,s = abs(cos(theta)),abs(sin(theta))
        w,h = photo.width(),photo.height()
        size = min((self.width()-24)/(w*c+h*s),(self.height()-55)/(w*s+h*c))*self.zoom
        target = QRectF(0,0,w*size,h*size)
        target.moveCenter(box.center()+self.offset-QPointF(0,18))
        self.target = target
        self.target_rotation = self._rotation(target.center(),roll)
        painter.save()
        painter.setWorldTransform(self.target_rotation,True)
        painter.drawImage(target,photo)
        if preview is not None:
            painter.setOpacity(opacity)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            painter.drawImage(target, preview)
        painter.restore()
        direction = radians(azimuth)
        return roll+degrees(atan2(sin(direction),sin(radians(tilt))*cos(direction)))

    def _profile_selection_at(self, pos):
        profile = self._profile()
        ground = self._ground_at(pos)
        if profile is None or ground is None or profile.analysis is not self.dialog.analysis:
            return None
        location = profile.relief_location(ground[:2])
        if location is None:
            return None
        index, fraction, xy = location
        if self._is_3d() and self.target is not None and self.mesh is not None:
            point = self._profile_point(xy, require_visible=True)
        else:
            scale, center = self.frame()
            box = QRectF(self.rect())
            delta = QPointF(scale * (xy[0] - center[0]), -scale * (xy[1] - center[1]))
            point = self._plan_rotation(box).map(box.center() + delta)
        if point is None or (point.x() - pos.x()) ** 2 + (point.y() - pos.y()) ** 2 > 7 ** 2:
            return None
        return index, fraction

    def _preview_profile(self, pos, global_pos):
        selection = self._profile_selection_at(pos)
        self.setCursor(Qt.PointingHandCursor if selection is not None else self._idle_cursor())
        if selection is None:
            self.clear_profile_hover()
            return
        profile = self._profile()
        profile.preview_relief_location(selection)
        QToolTip.showText(global_pos, profile.details(*selection), self)

    def select_profile_at(self, pos):
        selection = self._profile_selection_at(pos)
        if selection is not None:
            self._profile().select_relief_location(selection)

    def clear_profile_hover(self):
        profile = getattr(self.dialog, 'course_profile', None)
        if profile is not None:
            profile.preview_relief_location(None)

    def _profile(self):
        if self.dialog.mode_key == PROFILE_MODE:
            return getattr(self.dialog, 'course_profile', None)
        return None

    def _terrain_raster(self):
        if self.dialog.raster_mode:
            return self.dialog.current_terrain_raster()
        return None

    def _profile_point(self, xy, *, require_visible=False):
        # A station symbol can locate the course even when a nearer slope hides it.
        result = self.mesh.project_ground(*xy, require_visible=require_visible)
        if result is None:
            return None
        x, y = result
        pixel_width, pixel_height = self.mesh.clip[2:]
        point = QPointF(self.target.left() + self.target.width() * x / pixel_width,
                        self.target.top() + self.target.height() * y / pixel_height)
        return self.target_rotation.map(point)

    @staticmethod
    def _draw_profile_points(painter, profile, position):
        from .course_terrain_widget import CENTRAL_COLOR, ENDPOINT_COLOR

        def marker(xy, outline, color):
            point = position(xy)
            if point is not None:
                painter.setPen(QPen(QColor(outline), 2))
                painter.setBrush(QColor(color))
                painter.drawEllipse(point, 5, 5)

        _, central = profile.relief_routes()
        if len(central):
            marker(central[0], CENTRAL_COLOR, ENDPOINT_COLOR)
            marker(central[-1], CENTRAL_COLOR, ENDPOINT_COLOR)
        point = profile.relief_point()
        if point is not None:
            marker(point, '#b75617', '#ffa145')

    def paintEvent(self,event):
        d = self.dialog
        if d.data is None:
            self._map_key_areas = ()
            return
        data = d.data
        terrain = self._capture_terrain if self._capture_terrain is not None else d.map_terrain
        mode = d.background.currentData()
        perspective = self._is_3d()
        scale,center = self.frame()
        box = QRectF(self.rect())
        def place(bounds):
            return mapped_rect(bounds,box,scale,center)
        p = QPainter(self)
        try:
            p.fillRect(box,self._background_color)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            gain = self.target = None
            north = self.plan_angle if not perspective else 0.
            self._flat_fallback = False
            args = options(d,preview=True)
            profile = self._profile()
            raster_mode = d.raster_mode
            raster = self._terrain_raster()
            raster_data = raster.get('data') if raster is not None else None
            raster_selection = raster.get('selection') if raster_data is not None else None
            # While filtering, cache the uncoloured terrain once. The native
            # cell mask and colour change independently of the 3D projection.
            drape = raster if raster_selection is None else None
            preview_opacity = d.highlight_opacity
            if raster_selection is not None:
                raster_color = raster.get('selection_color') or d.highlight_color
                preview_opacity *= raster['layer'].renderer().opacity()
            classes, class_key = self._altimetry_style(data)
            highlight = d.chart_highlight()
            if highlight is not None:
                # The hover temporarily takes the place of the ordinary
                # highlight without changing rows or filter controls.
                args = (*args[:3], -1, None, None)
            p.save()
            p.setWorldTransform(self._plan_rotation(box), True)
            if terrain is not None and perspective:
                try:
                    self._local_image(terrain,mode)
                    photo = self.scene(terrain,data,args, transient_highlight=highlight is not None,
                                       classes=classes, drape=drape)
                except ValueError as exc:
                    if self._capture_terrain is None:
                        d.status.setText(str(exc)+' Se muestra el mapa en planta.')
                    self._flat_fallback = True
                else:
                    gain = self.mesh.gain
                    preview = (self._hypsometry_overlay(terrain, data, *highlight)
                               if highlight is not None and d.highlight_opacity > 0 else None)
                    if raster_selection is not None and preview_opacity > 0:
                        preview = self._raster_drape.projected_highlight(
                            self.mesh, terrain.extent, raster_data, raster_selection, raster_color)
                    north = self._draw_perspective(p, box, photo, preview, opacity=preview_opacity)
                    if profile is not None:
                        self._draw_profile_points(p, profile, self._profile_point)
            if gain is None:
                if self.photo:
                    p.drawImage(place(self.photo.bounds),self.photo.image)
                elif terrain is not None and mode != 'plain':
                    p.drawImage(place(terrain.extent),self._local_image(terrain,mode))
                if drape is not None:
                    bounds = drape['layer'].extent()
                    extent = bounds.xMinimum(), bounds.yMinimum(), bounds.xMaximum(), bounds.yMaximum()
                    self._raster_drape.paint(p, place(extent), extent, drape['layer'])
                p.setRenderHint(QPainter.SmoothPixmapTransform,False)
                backdrop = mode != 'plain' and (self.photo is not None or terrain is not None)
                paint_layers(p,place(data.extent),data,*args,backdrop=backdrop,contours=d.contours,
                             highlight_opacity=d.highlight_opacity,highlight_color=d.highlight_color,
                             threshold=d.threshold_filter.overlay if highlight is None and not raster_mode else None,
                             emphasize_background=d._free_basin,
                             profile=profile.relief_routes() if profile is not None else None,
                             show_classes=not raster_mode, classes=classes)
                if highlight is not None and d.highlight_opacity > 0:
                    elevation, pigment = highlight
                    mask = (data.distributions[0].image > 0) & _hypsometry_mask(data.elevations, elevation)
                    color = _highlight_color(d.highlight_opacity, pigment)
                    _draw_mask(p, place(data.extent), mask, color)
                if raster_selection is not None and preview_opacity > 0:
                    self._raster_drape.flat_highlight(
                        p, place(raster_data.extent), raster_data, raster_selection, raster_color,
                        preview_opacity)
                if profile is not None:
                    self._draw_profile_points(p, profile, lambda xy: QPointF(
                        box.center().x() + scale * (xy[0] - center[0]),
                        box.center().y() - scale * (xy[1] - center[1])))
            p.restore()
            legend = (lambda painter, rect: draw_raster_legend(painter, rect, raster)) if raster_mode else None
            self._map_key_areas = map_key(
                p,box,data,d.field,args[2],scale,gain,True,north,draw_legend=legend,class_key=class_key,
                free_basin=d._free_basin)
            label = self.message or (self.photo.attribution if self.photo else '')
            if mode in _REMOTE and label:
                p.fillRect(QRectF(0,0,min(self.width()-38,p.fontMetrics().horizontalAdvance(label)+16),21),
                           QColor(255,255,255,220))
                p.drawText(6,15,label)
        finally:
            p.end()
