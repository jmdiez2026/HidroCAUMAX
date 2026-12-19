"""Open official land-cover maps without substituting the CLC2000 vector analysis."""

from qgis.core import QgsDataSourceUri, QgsOwsConnection, QgsProject, QgsRasterLayer, QgsSettings


CURRENT_WMS_URL = 'https://servicios.idee.es/wms-inspire/ocupacion-suelo'
HISTORICAL_WMS_URL = CURRENT_WMS_URL + '-historico'
CURRENT_LAYER_NAME = 'LC.LandCoverSurfaces'
HISTORICAL_LAYER_NAME = 'corine2000'
_OWNER_PROPERTY = 'HidroCAUMAX/land_cover_wms'


def _spec(historical):
    if historical:
        return (HISTORICAL_WMS_URL, HISTORICAL_LAYER_NAME, 'corine',
                'CORINE 2000 · IGN', 'HidroCAUMAX · CORINE histórico',
                'Visualización oficial de CORINE Land Cover 2000. '
                'La imagen WMS no sustituye los polígonos ni las superficies del recorte CLC2000.')
    return (CURRENT_WMS_URL, CURRENT_LAYER_NAME, 'LC.LandCoverSurfaces.Default',
            'Superficies de cubierta terrestre · IGN', 'HidroCAUMAX · Ocupación del suelo',
            'Visualización oficial multiescala: CLC2018, SIOSE2014 y SIOSE AR2017. '
            'Este servicio no ofrece el año 2000 ni sustituye el análisis vectorial CLC2000.')


def _normal_url(value):
    return value.rstrip('/?&')


def register_land_cover_wms_connection(*, historical=False):
    """Register a public WMS connection in the active QGIS profile; return its name."""
    url, _, _, _, base_name, _ = _spec(historical)
    existing = set(QgsOwsConnection.connectionList('WMS'))
    name, suffix = base_name, 2
    while name in existing:
        connection = QgsOwsConnection('WMS', name)
        if _normal_url(connection.uri().param('url')) == _normal_url(url):
            QgsOwsConnection.setSelectedConnection('WMS', name)
            return name
        name, suffix = f'{base_name} ({suffix})', suffix + 1

    # QGIS >= 3.30 stores OWS connections in the settings tree. Its entry
    # objects are not exposed by all Python builds (including QGIS 3.44).
    settings = QgsSettings()
    entry = getattr(QgsOwsConnection, 'settingsUrl', None)
    if entry is not None:
        entry.setValue(url, ['wms', name])
    else:
        settings.setValue(f'connections/ows/items/wms/connections/items/{name}/url', url)
    settings.sync()
    if (name not in QgsOwsConnection.connectionList('WMS')
            or QgsOwsConnection('WMS', name).uri().param('url') != url):
        raise RuntimeError('No se pudo guardar la conexión WMS de ocupación del suelo en QGIS.')
    QgsOwsConnection.setSelectedConnection('WMS', name)
    return name


def _uri(historical):
    url, name, style, _, _, _ = _spec(historical)
    uri = QgsDataSourceUri()
    for key, value in (('url', url), ('layers', name), ('styles', style),
                       ('crs', 'EPSG:3857'), ('format', 'image/png'),
                       ('version', '1.3.0'), ('transparent', 'true')):
        uri.setParam(key, value)
    return bytes(uri.encodedUri()).decode('utf-8')


def _matches(layer, historical):
    if layer.providerType() != 'wms' or not layer.isValid() or layer.customProperty('HidroCAUMAX/siose_wms',False):
        return False
    url, name, style, _, _, _ = _spec(historical)
    uri = QgsDataSourceUri()
    uri.setEncodedUri(layer.source())
    return (_normal_url(uri.param('url')) == _normal_url(url)
            and uri.param('layers') == name and uri.param('styles') in ('', style))


def _show_layer(project, layer):
    node = project.layerTreeRoot().findLayer(layer.id())
    if node is None:
        node = project.layerTreeRoot().addLayer(layer)
    node.setItemVisibilityCheckedParentRecursive(True)
    node.setExpanded(False)
    layer.triggerRepaint()


def add_land_cover_wms_layer(*, historical=False, project=None):
    """Register and show/reuse the chosen map; return a valid QgsRasterLayer.

    No basin or vector result is needed. A WMS supplies a rendered image only;
    this function never updates the CLC2000 table or any calculation input.
    """
    if project is None:
        project = QgsProject.instance()
    register_land_cover_wms_connection(historical=historical)
    for existing in project.mapLayers().values():
        if _matches(existing, historical):
            _show_layer(project, existing)
            return existing

    url, name, _, title, _, description = _spec(historical)
    layer = QgsRasterLayer(_uri(historical), title, 'wms')
    if not layer.isValid():
        detail = layer.error().summary()
        raise RuntimeError(f'No se pudo abrir el WMS «{title}». Comprueba la conexión '
                           'y vuelve a intentarlo.' + (f' {detail}' if detail else ''))
    layer.setCustomProperty(_OWNER_PROPERTY, name)
    metadata = layer.metadata()
    metadata.setTitle(title)
    metadata.setAbstract(description + ' Fuente: ' + url)
    layer.setMetadata(metadata)
    if project.addMapLayer(layer) is None:
        raise RuntimeError(f'QGIS no pudo añadir la capa WMS «{title}» al proyecto.')
    _show_layer(project, layer)
    return layer
