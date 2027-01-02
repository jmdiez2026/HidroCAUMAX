"""A georeferenced cartographic copy, separate from the quantitative source grids."""
from uuid import uuid4

import numpy as np
from osgeo import gdal
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                       QgsProject, QgsRasterLayer)
from qgis.gui import QgsMapTool
from qgis.PyQt.QtCore import QEvent, QPoint, QRectF, Qt, QTimer
from qgis.PyQt.QtGui import QImage, QPainter

from .morphology_charts import mapped_rect, paint_layers
from .morphology_map import options, satellite
from .morphology_relief import image
from .storage_layout import results_directory
from .morphology_geomorphons import GEOMORPHONS
from .pfafstetter import MODE
from .map_canvas import clear_selection_labels, preserve_view, register_layer


def render_plan(dialog, destination):
    """Render north up regardless of perspective, zoom, panning or window size."""
    data = dialog.data
    mode = dialog.background.currentData()
    west,south,east,north = data.extent
    span = max(east-west,north-south)
    if dialog.mode_key==MODE and data.official and data.official.picture:
        west,south,east,north = data.official.bounds
        span = max(east-west,north-south)
        margin = 0.
    else:
        margin = .12*span
    scale = 1024/span
    w = round((east-west+2*margin)*scale)
    h = round((north-south+2*margin)*scale)
    center = (west+east)/2,(south+north)/2
    canvas = QImage(w,h,QImage.Format_RGBA8888)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    try:
        # Keep the outline and markers legible at typical GIS canvas sizes.
        painter.scale(2,2)
        def rect(extent):
            return mapped_rect(extent,QRectF(0,0,w/2,h/2),scale/2,center)
        terrain = dialog.display_terrain
        if mode in ('area','basin','multidirectional') and terrain is not None:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(rect(terrain.extent),image(terrain.pixels))
            painter.setRenderHint(QPainter.SmoothPixmapTransform,False)
        paint_layers(painter,rect(data.extent),data,*options(dialog),backdrop=mode!='plain',
                     contours=dialog.contours,highlight_opacity=dialog.highlight_opacity,
                     highlight_color=dialog.highlight_color,threshold=dialog.threshold_filter.overlay,
                     emphasize_background=dialog._free_basin)
    finally:
        painter.end()
    ptr = canvas.constBits()
    ptr.setsize(w*h*4)
    colors = np.frombuffer(ptr,np.uint8).reshape(h,w,4)
    ds = gdal.GetDriverByName('GTiff').Create(str(destination),w,h,4,gdal.GDT_Byte,
        options=['COMPRESS=DEFLATE','TILED=YES','PHOTOMETRIC=RGB','ALPHA=YES'])
    if ds is None:
        raise ValueError('No se pudo crear el GeoTIFF de morfología.')
    try:
        ds.SetProjection(dialog.analysis.crs_wkt)
        ds.SetGeoTransform((center[0]-w/(2*scale),1/scale,0,center[1]+h/(2*scale),0,-1/scale))
        ds.SetMetadataItem('DESCRIPTION','Vista cartográfica de Morfología · '+dialog.mode.currentText())
        for i in range(4):
            if ds.GetRasterBand(i+1).WriteArray(colors[:,:,i]) != gdal.CE_None:
                raise ValueError('No se pudo escribir la vista de morfología.')
        ds.FlushCache()
    finally:
        ds = None


class _PickMorphology(QgsMapTool):
    def __init__(self,canvas,link):
        super().__init__(canvas)
        from .layer_hover import SUPPRESS_LAYER_HOVER
        self.setProperty(SUPPRESS_LAYER_HOVER, True)
        self.link = link
        self.press = None
        self.setCursor(Qt.CrossCursor)

    def locate(self,event):
        d = self.link.dialog
        if not d.isVisible() or not d.data or d.link is not self.link:
            return None
        project = QgsProject.instance()
        if not project.mapLayer(self.link.layer_id):
            return None
        node = project.layerTreeRoot().findLayer(self.link.layer_id)
        if not node or not node.isVisible():
            return None
        try:
            settings = self.canvas().mapSettings()
            transform = QgsCoordinateTransform(settings.destinationCrs(),
                QgsCoordinateReferenceSystem.fromWkt(d.analysis.crs_wkt),project)
            point = transform.transform(event.originalMapPoint())
            nearby = transform.transform(self.toMapCoordinates(event.pos()+QPoint(3,0)))
            tolerance = max(.001,point.distance(nearby))
            return d.map.row_at_xy(point.x(),point.y(),tolerance)
        except QgsCsException:
            return None

    def canvasPressEvent(self,event):
        self.press = (event.pos() if event.button()==Qt.LeftButton
                      and event.modifiers()==Qt.NoModifier else None)

    def canvasDoubleClickEvent(self,event):
        self.press = None

    def canvasMoveEvent(self,event):
        if self.press is not None and (event.pos()-self.press).manhattanLength() > 3:
            self.press = None

    def canvasReleaseEvent(self,event):
        press, self.press = self.press, None
        if (press is not None and event.button()==Qt.LeftButton and event.modifiers()==Qt.NoModifier
                and (event.pos()-press).manhattanLength() <= 3):
            self.link.dialog.select_row(self.locate(event))

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape:
            self.link.escape_picking()
            event.accept()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        # QGIS can consume Escape to abort a pending render before forwarding
        # the key to the active tool.
        if event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress) and event.key()==Qt.Key_Escape:
            event.accept()
            if event.type()==QEvent.KeyPress:
                self.link.escape_picking()
            return True
        return super().eventFilter(watched, event)

    def activate(self):
        super().activate()
        self.canvas().installEventFilter(self)
        self.canvas().viewport().installEventFilter(self)
        self.link.dialog.pick.setChecked(True)

    def deactivate(self):
        self.canvas().removeEventFilter(self)
        self.canvas().viewport().removeEventFilter(self)
        self.press = None
        self.link.dialog.preview_row(None)
        self.link.dialog.pick.setChecked(False)
        super().deactivate()


class MorphologyLayer:
    def __init__(self, dialog):
        self.dialog = dialog
        self.new_grid()
        self.layer_id = self.satellite_id = None
        self.picker = self.previous_tool = None
        self.resume_picking = False
        self.timer = QTimer(dialog)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.update)

    def start_picking(self):
        canvas = self.dialog.basin.iface.mapCanvas()
        if self.picker is None:
            self.picker = _PickMorphology(canvas,self)
        if canvas.mapTool() is not self.picker:
            self.previous_tool = canvas.mapTool()
            canvas.setMapTool(self.picker)

    def escape_picking(self):
        canvas = self.dialog.basin.iface.mapCanvas()
        cleared = clear_selection_labels(canvas)
        if self.picker is None or canvas.mapTool() is not self.picker:
            return cleared
        self.stop_picking()
        return True

    def stop_picking(self):
        if self.picker is None:
            return
        canvas = self.picker.canvas()
        if canvas and canvas.mapTool() is self.picker:
            try:
                if self.previous_tool is not None:
                    canvas.setMapTool(self.previous_tool)
                else:
                    canvas.unsetMapTool(self.picker)
            except RuntimeError:
                canvas.unsetMapTool(self.picker)
        self.dialog.pick.setChecked(False)
        self.picker.deleteLater()
        self.picker = self.previous_tool = None

    def new_grid(self):
        self.folder = results_directory('Morfologia',uuid4().hex[:12])

    @property
    def visible(self):
        root = QgsProject.instance().layerTreeRoot()
        node = root.findLayer(self.layer_id) if self.layer_id else None
        return node is not None and node.isVisible()

    def hide(self):
        self.timer.stop()
        self.resume_picking = self.dialog.pick.isChecked()
        self.stop_picking()
        iface = self.dialog.basin.iface
        root = QgsProject.instance().layerTreeRoot()
        with preserve_view(iface):
            for layer_id in (self.layer_id, self.satellite_id):
                node = root.findLayer(layer_id) if layer_id else None
                if node is not None:
                    node.setItemVisibilityChecked(False)
        self.dialog.qgis.setText('Ver en QGIS')
        self.dialog.pick.setEnabled(False)
        iface.mapCanvas().refresh()

    def schedule(self):
        if self.visible and not self.dialog.raster_mode:
            self.timer.start(160)

    def update(self):
        d = self.dialog
        if d.link is self and d.data and self.visible and not d.raster_mode:
            try:
                self.show(False)
            except (RuntimeError, ValueError, OSError) as exc:
                d.status.setText('No se pudo actualizar la capa. '+str(exc))

    def show(self, activate=True):
        iface = self.dialog.basin.iface
        with preserve_view(iface):
            self._show_layer(activate)
        iface.mapCanvas().refresh()

    def _show_layer(self, activate):
        self.timer.stop()
        d = self.dialog
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        layer = project.mapLayer(self.layer_id) if self.layer_id else None
        mode = d.background.currentData()
        view_mode = d.mode_key
        name = 'Morfología · '+d.mode.currentText()
        threshold = d.threshold_filter.overlay
        selected = -1 if d.threshold_filter.active else d.selected
        if threshold:
            name += f' ≥ {threshold.value:g} {threshold.unit}'
        elif selected>=0:
            row = d.selected
            if view_mode=='Dimensiones':
                row += len(d.data.dimensions)
            if view_mode==MODE:
                name += ' · '+d.data.official.rows[row].code
            elif view_mode=='Hipsometría':
                name += ' ≥ '+d.table.item(row,1).text()+' m'
            else:
                name += ' · '+d.table.item(row,0).text()
                if d.field and d.field.name!=GEOMORPHONS:
                    name += ' '+d.field.unit
        interval = d.contours.interval if d.contours else 0
        if interval:
            name += (' · Curvas cada '+format(interval,'g').replace('.',',')+' m')
        # Separate files keep layers already saved in a project usable on Windows.
        transparency = f'_{d.highlight_transparency.value()}' if selected>=0 or threshold else ''
        threshold_id = f'_T{d.plot_metric.currentIndex()}_{threshold.value:.3f}' if threshold else ''
        labels = '_labels' if d.contours and d.contours.show_labels else ''
        path = self.folder/f'{mode}_{d.mode.currentIndex()}_{selected}_{interval}{labels}{transparency}{threshold_id}.tif'
        if not path.exists():
            self.folder.mkdir(parents=True,exist_ok=True)
            temp = self.folder/(uuid4().hex+'.tif')
            render_plan(d,temp)
            temp.replace(path)
        if layer is None:
            layer = QgsRasterLayer(str(path),name,'gdal')
            if not layer.isValid():
                raise ValueError('GeoTIFF de morfología no válido.')
            register_layer(project, layer, False)
            root.insertLayer(0,layer)
            self.layer_id = layer.id()
        elif layer.source()!=str(path):
            layer.setDataSource(str(path),name,'gdal')
            layer.setName(name)
            layer.triggerRepaint()
        node = root.findLayer(layer.id())
        if node and activate:
            node.setItemVisibilityCheckedParentRecursive(True)
        base = root.findLayer(self.satellite_id) if self.satellite_id else None
        if mode=='satellite' and not base and node:
            xyz = satellite()
            register_layer(project, xyz, False)
            parent = node.parent()
            base = parent.insertLayer(parent.children().index(node)+1,xyz)
            self.satellite_id = xyz.id()
        if base:
            base.setItemVisibilityChecked(mode=='satellite' and self.visible)
        if activate:
            d.qgis.setText('Ver en QGIS ✓')
