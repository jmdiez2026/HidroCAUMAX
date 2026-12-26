"""Local D8 preview layers and explicit export of a delineation."""
from pathlib import Path
from types import SimpleNamespace

from qgis.PyQt.QtCore import QPoint
from qgis.PyQt.QtWidgets import QFileDialog, QMenu, QMessageBox
from qgis.core import QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol, QgsVectorLayer


OWNER = 'HidroCAUMAX/free_basin'


def map_layers(result):
    """Create unregistered layers for the closure preview."""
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



def export_menu(dialog, button, product):
    """Offer the active D8 grids and create the vector package on demand."""
    from .free_basin_products import build_layers, export_grid
    from .terrain import analyze_basin

    query = dialog.query
    menu = QMenu(button)
    title = f'MDT de {dialog.analysis.cell_width:g} m'
    if product:
        title += f' · Umbral de la red {product.threshold_m2:g} m²'
    menu.addAction(title).setEnabled(False)
    menu.addSeparator()
    items = {
        menu.addAction('Guardar MDT…'): ('mdt', query.dem_path),
        menu.addAction('Guardar direcciones Esri-D8…'): ('direcciones_d8', query.directions_path),
        menu.addAction('Guardar red D8, cierre y divisoria…'): ('cuenca_d8', product.path if product else None),
    }
    selected = menu.exec_(button.mapToGlobal(QPoint(0, button.height())))
    menu.deleteLater()
    if selected not in items or dialog._disposed:
        return
    name, source = items[selected]
    vectors = name == 'cuenca_d8'
    suffix, pattern = ('.gpkg', 'GeoPackage (*.gpkg)') if vectors else ('.tif', 'GeoTIFF (*.tif)')
    filename, _ = QFileDialog.getSaveFileName(dialog, 'Exportar D8', name + suffix, pattern)
    if not filename or dialog._disposed:
        return
    path = Path(filename if filename.lower().endswith(suffix) else filename + suffix)
    try:
        if path.resolve() in {Path(value).resolve() for _, value in items.values() if value}:
            raise ValueError('Elige una ruta fuera de los archivos de trabajo actuales.')
        if vectors:
            terrain = product.terrain if product is not None else None
            if (terrain is None or terrain.directions_path != query.directions_path
                    or terrain.dem_path != query.dem_path):
                analysis = analyze_basin(query.directions_path, query.dem_path, query.x, query.y)
                terrain = SimpleNamespace(analysis=analysis, directions_path=query.directions_path,
                                          dem_path=query.dem_path)
            build_layers(terrain, path.parent, destination=path)
        else:
            export_grid(source, path)
        dialog._set_resolution_status_text('Guardado en ' + str(path))
    except (OSError, ValueError, RuntimeError) as error:
        QMessageBox.warning(dialog, 'Exportar D8', str(error))
