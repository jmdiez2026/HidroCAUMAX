"""A georeferenced cartographic copy, separate from the quantitative source grids."""
from uuid import uuid4

import numpy as np
from osgeo import gdal
from qgis.core import (QgsCoordinateTransform, QgsProject, QgsRasterLayer, QgsRectangle)
from qgis.PyQt.QtCore import QRectF, Qt, QTimer
from qgis.PyQt.QtGui import QImage, QPainter

from .morphology_charts import mapped_rect, paint_layers
from .morphology_map import options, satellite
from .morphology_relief import image
from .storage_layout import results_directory
from .pfafstetter import MODE


def render_plan(dialog, destination):
    """Render north up regardless of perspective, zoom, panning or window size."""
    data = dialog.data
    mode = dialog.background.currentData()
    west,south,east,north = data.extent
    span = max(east-west,north-south)
    if dialog.mode.currentText()==MODE and data.official and data.official.picture:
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
        if mode in ('relief','3d') and data.terrain:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(rect(data.terrain.extent),image(data.terrain.pixels))
            painter.setRenderHint(QPainter.SmoothPixmapTransform,False)
        paint_layers(painter,rect(data.extent),data,*options(dialog),backdrop=mode!='plain',
                     contours=dialog.contours)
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


class MorphologyLayer:
    def __init__(self, dialog):
        self.dialog = dialog
        self.new_grid()
        self.layer_id = self.satellite_id = None
        self.timer = QTimer(dialog)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.update)

    def new_grid(self):
        self.folder = results_directory('Morfologia',uuid4().hex[:12])

    def schedule(self):
        self.timer.start(160)

    def update(self):
        d = self.dialog
        if d.link is self and d.data and QgsProject.instance().mapLayer(self.layer_id):
            try:
                self.show(False)
            except (RuntimeError, ValueError, OSError) as exc:
                d.status.setText('No se pudo actualizar la capa. '+str(exc))

    def show(self, focus=True):
        self.timer.stop()
        d = self.dialog
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        canvas = d.basin.iface.mapCanvas()
        layer = project.mapLayer(self.layer_id) if self.layer_id else None
        mode = d.background.currentData()
        name = 'Morfología · '+d.mode.currentText()
        if d.selected>=0:
            row = d.selected
            if d.mode.currentText()=='Dimensiones':
                row += len(d.data.dimensions)
            if d.mode.currentText()==MODE:
                name += ' · '+d.data.official.rows[row].code
            elif d.mode.currentText()=='Hipsometría':
                name += ' ≥ '+d.table.item(row,1).text()+' m'
            else:
                name += ' · '+d.table.item(row,0).text()
                if d.field:
                    name += ' '+d.field.unit
        interval = d.contours.interval if d.contours else 0
        if interval:
            name += (' · Curvas cada '+format(interval,'g').replace('.',',')+' m')
        # Separate files keep layers already saved in a project usable on Windows.
        path = self.folder/f'{mode}_{d.mode.currentIndex()}_{d.selected}_{interval}.tif'
        if not path.exists():
            self.folder.mkdir(parents=True,exist_ok=True)
            temp = self.folder/(uuid4().hex+'.tif')
            render_plan(d,temp)
            temp.replace(path)
        if layer is None:
            layer = QgsRasterLayer(str(path),name,'gdal')
            if not layer.isValid():
                raise ValueError('GeoTIFF de morfología no válido.')
            project.addMapLayer(layer,False)
            root.insertLayer(0,layer)
            self.layer_id = layer.id()
        elif layer.source()!=str(path):
            layer.setDataSource(str(path),name,'gdal')
            layer.setName(name)
            layer.triggerRepaint()
        node = root.findLayer(layer.id())
        if node and focus:
            node.setItemVisibilityCheckedParentRecursive(True)
        base = root.findLayer(self.satellite_id) if self.satellite_id else None
        if mode=='satellite' and not base and node:
            xyz = satellite()
            project.addMapLayer(xyz,False)
            parent = node.parent()
            base = parent.insertLayer(parent.children().index(node)+1,xyz)
            self.satellite_id = xyz.id()
        if base:
            base.setItemVisibilityChecked(mode=='satellite')
        if focus:
            transform = QgsCoordinateTransform(layer.crs(),canvas.mapSettings().destinationCrs(),project)
            canvas.setExtent(transform.transformBoundingBox(QgsRectangle(layer.extent())))
            if hasattr(d.basin.iface,'setActiveLayer'):
                d.basin.iface.setActiveLayer(layer)
            d.qgis.setText('Ver en QGIS ✓')
            d.qgis.setToolTip('Capa vinculada en planta. Pulsa de nuevo para centrarla en QGIS.')
        canvas.refresh()
