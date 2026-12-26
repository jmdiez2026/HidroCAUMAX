"""Local D8 preview layers."""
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
