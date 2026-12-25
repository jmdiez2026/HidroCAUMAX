"""Publish the connected wet area of a 1D unsteady reach in the QGIS canvas."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsColorRampShader, QgsDataProvider, QgsProject, QgsRasterLayer,
                       QgsRasterShader, QgsSingleBandPseudoColorRenderer)
from .layer_order import EXPORT_OWNER_PROPERTY
from .map_canvas import register_layer


MAPS = ('Extensión del agua', 'Calado (m)', 'Velocidad media (m/s)')
NOTICE = ('Proyección de resultados 1D sobre el MDT. La velocidad media de cada sección '
          'se interpola entre secciones. No es un modelo 2D.')
_NODATA = -9999.


def _renderer(layer, index, limits):
    lo, hi = limits
    if index == 0:
        colors = ['#008bc7']
        stops = [1.]
    elif index == 1:
        colors = ['#bae6ff', '#51bcfa', '#0676cc', '#06439c', '#001943']
        stops = np.linspace(lo, hi, len(colors))
    elif lo < 0:
        colors = ['#473d9c', '#77b9ee', '#fdf9db', '#f49a33', '#b41221']
        stops = [lo, lo/2, 0., hi/2, hi]
    else:
        colors = ['#fff0ad', '#f9c040', '#ef8628', '#d73725', '#801232']
        stops = np.linspace(lo, hi, len(colors))
    suffix = ('', ' m', ' m/s')[index]
    ramp = QgsColorRampShader(lo, hi)
    ramp.setColorRampType(QgsColorRampShader.Interpolated)
    ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(
        float(v), QColor(c), f'{v:.2f}'.replace('.', ',')+suffix if index else 'Zona mojada')
        for v, c in zip(stops, colors)])
    shader = QgsRasterShader(lo, hi)
    shader.setRasterShaderFunction(ramp)
    renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    renderer.setOpacity(.80 if not index else .9)
    return renderer


def _write(path, grid, values, index, dry):
    rows, cols = values.shape
    ds = gdal.GetDriverByName('GTiff').Create(str(path), cols, rows, 1, gdal.GDT_Float32,
            options=['TILED=YES', 'COMPRESS=LZW', 'SPARSE_OK=TRUE'])
    if ds is None:
        raise OSError('No se pudo crear el fotograma de '+MAPS[index]+'.')
    try:
        ds.SetProjection(grid.projection)
        ds.SetGeoTransform(grid.transform)
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(_NODATA)
        band.SetDescription(MAPS[index])
        band.SetUnitType(('', 'm', 'm/s')[index])
        if dry:
            # A fully dry frame is intentionally all NoData. Prevent GDAL scanning
            # it for a display range and raising "no valid pixels" on every layer.
            band.Fill(_NODATA)
            band.SetStatistics(0., 0., 0., 0.)
            band.SetMetadataItem('STATISTICS_VALID_PERCENT', '0')
        else:
            for start in range(0, rows, 256):
                block = values[start:start+256]
                if index == 0:
                    block = np.where(block > 0., np.float32(1.), np.float32(_NODATA))
                if band.WriteArray(block, 0, start) != 0:
                    raise OSError('No se pudo guardar el fotograma de '+MAPS[index]+'.')
        band = None
        ds.FlushCache()
    finally:
        ds = None


class ReachMap:
    """Only these three layer IDs belong to this particular open dialog."""
    def __init__(self, dem_path, sections, result, bed):
        from .reach_frames import ReachGrid
        self.grid = ReachGrid(dem_path, sections)
        self.result = result
        # The same scale applies to every instant, including the initial dry bed.
        self.limits = [(0., 1.), (0., max(.1, float((result['stage'].max(axis=0)-bed).max()))),
                       (min(0., float(result['velocity'].min())), max(.1, float(result['velocity'].max())))]
        self.project = QgsProject.instance()
        self.ids = []
        self.counter = 0
        self.temp = TemporaryDirectory(prefix='hidrocaumax-tramo-', ignore_cleanup_errors=True)
        self.group = self.project.layerTreeRoot().insertGroup(0, 'HidroCAUMAX · Crecida')

    def show(self, selected):
        for index, key in enumerate(self.ids):
            node = self.project.layerTreeRoot().findLayer(key)
            if node is not None:
                node.setItemVisibilityChecked(index == selected)

    def update(self, i, stamp):
        maps = self.grid.frame(self.result['stage'][i], self.result['velocity'][i])
        dry = maps['depth'].max() <= 0
        self.counter += 1
        folder = Path(self.temp.name)
        for index, name in enumerate(MAPS):
            path = folder / f'{self.counter}-{index}.tif'
            values = maps['velocity'] if index == 2 else maps['depth']
            _write(path, self.grid, values, index, dry)
            adding = index >= len(self.ids)
            if adding:
                layer = QgsRasterLayer(str(path), name)
            else:
                layer = self.project.mapLayer(self.ids[index])
                if layer is None:
                    raise ValueError('Se ha retirado una capa de la animación.')
                layer.setDataSource(str(path), name, 'gdal', QgsDataProvider.ProviderOptions())
            if not layer.isValid():
                raise ValueError('No se pudo abrir la capa de '+name+'.')
            layer.setRenderer(_renderer(layer, index, self.limits[index]))
            if adding:
                layer.setCustomProperty(EXPORT_OWNER_PROPERTY, 'HidroCAUMAX')
                register_layer(self.project, layer, False)
                self.ids.append(layer.id())
                self.group.addLayer(layer).setExpanded(False)
            layer.triggerRepaint()
        self.group.setName(f'HidroCAUMAX · Crecida · {stamp:%d/%m/%Y %H:%M:%S}')
        # QGIS can still hold a file open briefly while drawing the previous frame.
        for old in folder.iterdir():
            if not old.name.startswith(f'{self.counter}-'):
                try:
                    old.unlink()
                except OSError:
                    pass

    def close(self):
        ids, self.ids = self.ids, []
        self.project.removeMapLayers([key for key in ids if self.project.mapLayer(key)])
        if not sip.isdeleted(self.group) and not self.group.children() and self.group.parent():
            self.group.parent().removeChildNode(self.group)
        self.temp.cleanup()
