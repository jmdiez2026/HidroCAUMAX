"""Non-raster sketch layers and exact all-intersecting freehand selection."""
import math
import numpy as np
from osgeo import gdal, ogr
from qgis.core import (Qgis, QgsCoordinateTransform, QgsFeature, QgsFillSymbol,
    QgsGeometry, QgsLineSymbol, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer,
    QgsWkbTypes)
from .map_canvas import register_layer

_OWNER = 'HidroCAUMAX/raster_editor_sketch'
_GROUP = 'HidroCAUMAX/drawing_group'


def polygon_cell_mask(geometry, transform, valid):
    """Select valid cells intersected by a polygon, including boundary-only contacts.

    Rasterization handles the interior in C; exact GEOS intersection is limited
    to cells near the rasterized boundary, also catching grid-aligned edges.
    """
    west, dx, _, north, _, dy = transform
    height, width = valid.shape
    mask = np.zeros_like(valid, dtype=bool)
    if geometry.isEmpty():
        return mask
    bounds = geometry.boundingBox()
    left = max(0, math.floor((bounds.xMinimum()-west)/dx)-1)
    right = min(width, math.floor((bounds.xMaximum()-west)/dx)+2)
    top = max(0, math.floor((bounds.yMaximum()-north)/dy)-1)
    bottom = min(height, math.floor((bounds.yMinimum()-north)/dy)+2)
    if left >= right or top >= bottom:
        return mask
    xoff, yoff = west+left*dx, north+top*dy
    ds = gdal.GetDriverByName('MEM').Create('', right-left, bottom-top, 2, gdal.GDT_Byte)
    ds.SetGeoTransform((xoff, dx, 0, yoff, 0, dy))
    ogr_ds = ogr.GetDriverByName('Memory').CreateDataSource('')
    for band, geom in ((1,geometry),(2,geometry.constGet().boundary())):
        if band == 2:
            geom = QgsGeometry(geom)
        layer = ogr_ds.CreateLayer('area' if band == 1 else 'edge', geom_type=ogr.wkbUnknown)
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(ogr.CreateGeometryFromWkb(bytes(geom.asWkb())))
        layer.CreateFeature(feature)
        if gdal.RasterizeLayer(ds, [band], layer, burn_values=[1],
                               options=['ALL_TOUCHED=TRUE']) != 0:
            raise ValueError('No se pudo rasterizar el contorno dibujado.')
    interior = ds.GetRasterBand(1).ReadAsArray().astype(bool)
    edge = ds.GetRasterBand(2).ReadAsArray().astype(bool)
    near = edge.copy()
    # RasterizeLayer can choose just one side of an exactly grid-aligned edge.
    # Check its 8 neighbours against the original geometry, not a buffer.
    padded = np.pad(edge, 1)
    for row in range(3):
        for col in range(3):
            near |= padded[row:row+edge.shape[0], col:col+edge.shape[1]]
    subvalid = valid[top:bottom,left:right]
    engine = QgsGeometry.createGeometryEngine(geometry.constGet())
    engine.prepareGeometry()
    for r,c in zip(*np.nonzero(near & subvalid)):
        x0, x1 = xoff+c*dx, xoff+(c+1)*dx
        y0, y1 = yoff+(r+1)*dy, yoff+r*dy
        cell = QgsGeometry.fromRect(QgsRectangle(x0,y0,x1,y1))
        interior[r,c] = engine.intersects(cell.constGet())
    mask[top:bottom,left:right] = interior & subvalid
    return mask


class SketchLayers:
    """One project-owned group with separate, genuinely typed memory layers."""

    def __init__(self, canvas):
        self.canvas = canvas
        self.project = QgsProject.instance()

    def _group(self, create=False):
        root = self.project.layerTreeRoot()
        group = next((g for g in root.findGroups() if g.customProperty(_GROUP, False)), None)
        if group is None and create:
            group = root.insertGroup(0, 'Dibujos de orientación · HidroCAUMAX')
            group.setCustomProperty(_GROUP, True)
        return group

    def layers(self):
        group = self._group()
        return [n.layer() for n in group.findLayers()
                if n.layer() and n.layer().customProperty(_OWNER, '')] if group else []

    def ensure(self, kind):
        layer = next((l for l in self.layers() if l.customProperty(_OWNER) == kind), None)
        if layer is not None:
            return layer
        group = self._group(True)
        polygon = kind == 'polygon'
        layer = QgsVectorLayer('Polygon' if polygon else 'LineString',
                               'Polígonos' if polygon else 'Líneas', 'memory')
        layer.setCrs(self.canvas.mapSettings().destinationCrs())
        layer.setCustomProperty(_OWNER, kind)
        if polygon:
            symbol = QgsFillSymbol.createSimple({'color':'186,145,250,20',
                'outline_color':'255,225,65,255','outline_width':'0.65',
                'outline_style':'solid','joinstyle':'round'})
        else:
            symbol = QgsLineSymbol.createSimple({'line_color':'255,225,65,255',
                'line_width':'0.7','line_style':'solid','capstyle':'round'})
        layer.renderer().setSymbol(symbol)
        register_layer(self.project, layer, False)
        group.insertLayer(0, layer)
        root = self.project.layerTreeRoot()
        if root.hasCustomLayerOrder():
            order = [l for l in root.customLayerOrder() if l != layer]
            root.setCustomLayerOrder([layer] + order)
        return layer

    def add(self, kind, geometry):
        layer = self.ensure(kind)
        canvas_crs = self.canvas.mapSettings().destinationCrs()
        if layer.crs() != canvas_crs:
            geometry = QgsGeometry(geometry)
            transform = QgsCoordinateTransform(canvas_crs,layer.crs(),self.project)
            geometry.transform(transform)
        if geometry.isMultipart():
            geometries = geometry.asGeometryCollection()
        else:
            geometries = [geometry]
        provider = layer.dataProvider()
        features = []
        for geom in geometries:
            feature = QgsFeature(layer.fields())
            feature.setGeometry(geom)
            features.append(feature)
        if not provider.addFeatures(features)[0]:
            raise ValueError('No se ha podido guardar el dibujo.')
        layer.updateExtents()
        layer.triggerRepaint()
        self.canvas.refresh()

    def count(self):
        return sum(layer.featureCount() for layer in self.layers())

    def erase_nearest(self, point):
        """One click removes only the closest drawing in a visible sketch layer."""
        target = QgsGeometry.fromPointXY(point)
        tolerance = self.canvas.mapUnitsPerPixel()*9
        best = None
        for layer in self.layers():
            if not self.project.layerTreeRoot().findLayer(layer.id()).isVisible():
                continue
            transform = QgsCoordinateTransform(layer.crs(),
                self.canvas.mapSettings().destinationCrs(),self.project)
            for feature in layer.getFeatures():
                geom = QgsGeometry(feature.geometry())
                geom.transform(transform)
                if layer.geometryType() == QgsWkbTypes.PolygonGeometry:
                    border = QgsGeometry(geom.constGet().boundary())
                    distance = border.distance(target)
                    score = distance if distance <= tolerance else (
                        tolerance+1 if geom.contains(target) else math.inf)
                else:
                    distance = geom.distance(target)
                    score = distance if distance <= tolerance else math.inf
                if math.isfinite(score) and (best is None or score < best[0]):
                    best = score,layer,feature.id()
        if best is None:
            return False
        _,layer,fid = best
        if not layer.dataProvider().deleteFeatures([fid]):
            return False
        layer.updateExtents()
        layer.triggerRepaint()
        self.canvas.refresh()
        return True

    def clear(self):
        for layer in self.layers():
            ids = [f.id() for f in layer.getFeatures()]
            if ids:
                layer.dataProvider().deleteFeatures(ids)
                layer.updateExtents()
                layer.triggerRepaint()
        self.canvas.refresh()
