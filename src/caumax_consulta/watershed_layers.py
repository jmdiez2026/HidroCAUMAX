"""Show standalone watershed layers in the picker or keep them in the QGIS project."""
from qgis.PyQt.QtCore import QTimer
from qgis.core import (QgsFillSymbol, QgsLayerTreeGroup, QgsLineSymbol, QgsMarkerSymbol,
                       QgsProject, QgsRasterLayer, QgsVectorLayer)
from .layer_order import move_root_node_before
from .map_canvas import register_layer


def map_layers(result):
    """The preview and QGIS own separate layer instances, backed by the same files."""
    def vector(table, title, symbol):
        layer = QgsVectorLayer(f'{result.path}|layername={table}', title, 'ogr')
        if not layer.isValid() or not layer.crs().isValid():
            raise ValueError('No se puede cargar la capa ' + title)
        layer.renderer().setSymbol(symbol)
        layer.setAttribution(result.provider)
        return layer

    point = vector('cierre', 'Sección de cierre', QgsMarkerSymbol.createSimple({
        'name': 'circle', 'color': '#fa5529', 'outline_color': 'white',
        'outline_width': '0.55', 'size': '3.8'}))
    polygon = vector('divisoria', 'Divisoria', QgsFillSymbol.createSimple({
        'color': '255,166,38,53', 'outline_color': '#bb3417',
        'outline_style': 'solid', 'outline_width': '0.65', 'joinstyle': 'round'}))
    network = vector('red_d8', 'Red de drenaje D8', QgsLineSymbol.createSimple({
        'line_color': '0,106,187,190', 'line_width': '0.34', 'capstyle': 'round'}))
    return point, polygon, network


OWNER = 'HidroCAUMAX/free_basin'


class _D8Position(QTimer):
    """Coalesce asynchronous root insertions, leaving checkbox changes alone."""

    # The Python layer tree wrapper can be collected while QGIS still owns the
    # C++ root. Retain the Python timer and slots until that root is destroyed.
    _watchers = {}

    def __init__(self, root):
        super().__init__(root)
        self._watchers[root] = self
        self.destroyed.connect(lambda: _D8Position._watchers.pop(root, None))
        self.ids = set()
        self.setSingleShot(True)
        self.timeout.connect(self.place)
        root.addedChildren.connect(self._queue)
        root.removedChildren.connect(self._queue)

    def _queue(self, node, *_):
        if self.ids and node is self.parent():
            self.start(0)

    def place(self):
        # A previous group may have been destroyed before this queued callback.
        # Resolve live nodes afresh from IDs, never from a saved SIP wrapper.
        root = self.parent()
        group = next((node for node in root.children()
                      if isinstance(node, QgsLayerTreeGroup) and node.customProperty(OWNER, '')
                      and any(n.layerId() in self.ids for n in node.findLayers())), None)
        if group is None:
            self.ids.clear()
            return
        others = [node for node in root.children() if node is not group]
        if not others:
            return
        last = others[-1]
        if root.children()[-2] is not group:
            move_root_node_before(root, group, last)
        if root.hasCustomLayerOrder():
            # Only reposition generated layers. Do not reorder user layers or bases.
            owned = [n.layer() for n in group.findLayers()
                     if n.layer() and n.layer().customProperty(OWNER, '') == group.customProperty(OWNER)]
            below = {n.layerId() for n in (last.findLayers() if isinstance(last, QgsLayerTreeGroup) else [last])}
            current = root.customLayerOrder()
            remaining = [layer for layer in current if layer not in owned]
            index = next((i for i, layer in enumerate(remaining) if layer.id() in below), len(remaining))
            updated = remaining[:index] + owned + remaining[index:]
            if current != updated:
                root.setCustomLayerOrder(updated)


def _place_d8(root, group):
    order = _D8Position._watchers.get(root) or _D8Position(root)
    order.ids = {n.layerId() for n in group.findLayers() if n.layer() and n.layer().customProperty(OWNER, '')}
    order.place()


def restored_product(project, dialog):
    """Reuse the verified local GeoPackage when the user returns to this resolution."""
    from pathlib import Path
    from types import SimpleNamespace
    from .free_basin_products import Watershed
    from .boundary_layers import boundary_key
    key = boundary_key(dialog.analysis, dialog.query)
    root = QgsProject.instance().layerTreeRoot()
    for info in project.map_data['layers']:
        props = info['properties']
        if props.get(OWNER) != key or props.get('HidroCAUMAX/free_table') != 'red_d8':
            continue
        path = Path(info['path'])
        if not path.resolve().is_relative_to(Path(project.folder).resolve()):
            continue
        # Match the restored network, even if a previous calculation has
        # the same outlet and grid or the saved group was nested.
        for group in root.findGroups(recursive=True):
            if group.customProperty(OWNER, '') != key:
                continue
            if not any(n.layer() and (n.layerId() == info['id'] or
                       n.layer().customProperty('HidroCAUMAX/project_original_id', '') == info['id'])
                       for n in group.findLayers()):
                continue
            group.setItemVisibilityChecked(False)
            if group.parent() is not root:
                move_root_node_before(root, group, root.children()[-1])
            _place_d8(root, group)
            break
        terrain = SimpleNamespace(analysis=dialog.analysis, directions_path=dialog.query.directions_path,
                                  dem_path=dialog.query.dem_path)
        return Watershed(terrain, path, float(props.get('HidroCAUMAX/free_threshold', 0)),
                         0, 'MDT del proyecto')


def export_menu(dialog, button, product):
    """Offer the existing D8 outputs, without recalculating or moving the closure."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from osgeo import gdal
    from qgis.PyQt.QtCore import QPoint
    from qgis.PyQt.QtWidgets import QMenu, QFileDialog, QMessageBox
    from .free_basin_products import export_grid
    menu = QMenu(button)
    title = f'MDT de {dialog.analysis.cell_width:g} m'
    if product:
        title += f' · Umbral de la red {product.threshold_m2:g} m²'
    menu.addAction(title).setEnabled(False)
    menu.addSeparator()
    items = {
        menu.addAction('Guardar MDT…'): ('mdt', dialog.query.dem_path),
        menu.addAction('Guardar direcciones Esri-D8…'): ('direcciones_d8', dialog.query.directions_path),
    }
    if product:
        items[menu.addAction('Guardar red D8, cierre y divisoria…')] = ('cuenca_d8', product.path)
    selected = menu.exec_(button.mapToGlobal(QPoint(0,button.height())))
    menu.deleteLater()
    if selected not in items or dialog._disposed:
        return
    name, source = items[selected]
    vectors = name == 'cuenca_d8'
    suffix, pattern = ('.gpkg','GeoPackage (*.gpkg)') if vectors else ('.tif','GeoTIFF (*.tif)')
    filename, _ = QFileDialog.getSaveFileName(dialog, 'Exportar D8', name+suffix, pattern)
    if not filename:
        return
    path = Path(filename if filename.lower().endswith(suffix) else filename+suffix)
    try:
        if path.resolve() in {Path(value).resolve() for _,value in items.values()}:
            raise ValueError('Elige una ruta fuera de los archivos de trabajo actuales.')
        if vectors:
            with TemporaryDirectory(dir=path.parent) as temp:
                staged = Path(temp)/'cuenca.gpkg'
                ds = gdal.VectorTranslate(str(staged),str(source),format='GPKG',
                                          layers=['divisoria','cierre','red_d8'])
                if ds is None or ds.GetLayerCount() != 3:
                    raise ValueError('No se pudieron guardar las tres capas de la cuenca.')
                ds = None
                staged.replace(path)
        else:
            export_grid(source,path)
        dialog._set_resolution_status_text('Guardado en ' + str(path))
    except (OSError,ValueError,RuntimeError) as error:
        QMessageBox.warning(dialog,'Exportar D8',str(error))


def add_to_project(iface, result, query):
    """BoundaryLayers owns the only live polygon used by analysis and satellite."""
    project = QgsProject.instance()
    canvas = iface.mapCanvas()
    root = project.layerTreeRoot()
    previous = [node for node in root.children()
                if isinstance(node, QgsLayerTreeGroup) and node.customProperty(OWNER, '')]
    step = f'{result.analysis.cell_width:g}'.replace('.', ',')
    point, _, network = map_layers(result)
    directions = QgsRasterLayer(str(result.terrain.directions_path), 'Direcciones de flujo D8', 'gdal')
    if not directions.isValid():
        raise ValueError('Comprueba el archivo de direcciones de flujo.')
    network.setName(f'Red de drenaje D8 · {step} m')
    network.setAbstract(f'Umbral de representación {result.threshold_m2:g} m². '
                        'El cierre se obtiene de la celda del clic.')
    from .boundary_layers import boundary_key
    key = boundary_key(result.analysis, query)
    point.setCustomProperty('HidroCAUMAX/free_table', 'cierre')
    network.setCustomProperty('HidroCAUMAX/free_table', 'red_d8')
    network.setCustomProperty('HidroCAUMAX/free_threshold', result.threshold_m2)
    group = root.insertGroup(max(0, len(root.children())-1), f'Cuenca hidrográfica · D8 · {step} m')
    group.setItemVisibilityChecked(False)
    group.setCustomProperty(OWNER, key)
    added = []
    try:
        for layer in (point, network, directions):
            layer.setCustomProperty(OWNER, key)
            if not register_layer(project, layer, False):
                raise ValueError('No se ha podido añadir ' + layer.name())
            added.append(layer.id())
            node = group.addLayer(layer)
            node.setItemVisibilityChecked(layer is not directions)
            node.setExpanded(False)
    except Exception:
        project.removeMapLayers(added)
        root.removeChildNode(group)
        raise
    for old in previous:
        owned = old.customProperty(OWNER)
        ids = [node.layerId() for node in old.findLayers() if node.layer()
               and node.layer().customProperty(OWNER, '') == owned and not node.layer().isEditable()]
        project.removeMapLayers(ids)
        if not old.children():
            root.removeChildNode(old)
    _place_d8(root, group)
    canvas.refresh()
