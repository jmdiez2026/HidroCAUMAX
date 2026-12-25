"""Public basemaps and styled official Pfafstetter layers for the outlet picker."""

from urllib.parse import quote, urlencode

from qgis.core import QgsDataSourceUri, QgsRasterLayer

from .command_crs import WORKING_CRS
from .map_services import PFAFSTETTER_SERVICE


RELIEF_SOURCES = {
    'ign_hillshade': ('Relieve sombreado · Topónimos IGN', 'Instituto Geográfico Nacional'),
}
CLASSIFICATION_OPTIONS = (
    ('Tramos de ríos', ('rivers',)),
    ('Subcuencas', ('basins',)),
    ('Ríos y Cuencas', ('basins', 'rivers')),
    ('No', ()),
)
PFAFSTETTER_STYLES = {
    'rivers': ('rios_pfaf_cx', 'Tramos de ríos · Pfafstetter', 'LineSymbolizer', '#00f0ff'),
    'basins': ('subcuencas_pfaf_cx', 'Subcuencas · Pfafstetter', 'PolygonSymbolizer', '#ff2a9c'),
}


def map_layer(title, attribution, **params):
    uri = QgsDataSourceUri()
    for name, value in params.items():
        uri.setParam(name, value)
    layer = QgsRasterLayer(bytes(uri.encodedUri()).decode('utf-8'), title, 'wms')
    layer.setAttribution(attribution)
    return layer


def relief_layer(key):
    title, attribution = RELIEF_SOURCES[key]
    return map_layer(title, attribution, url='https://www.ign.es/wms-inspire/ign-base',
                     layers='IGNBaseTodo-nofondo', styles='default', format='image/png',
                     crs=WORKING_CRS, IgnoreGetMapUrl='1')


def classification_layer(key):
    layer, title, symbolizer, color = PFAFSTETTER_STYLES[key]
    # The polygon symbolizer uses only the outline over imagery and relief.
    sld = (
        '<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">'
        f'<NamedLayer><Name>{layer}</Name><UserStyle><FeatureTypeStyle><Rule>'
        f'<{symbolizer}><Stroke><CssParameter name="stroke">{color}</CssParameter>'
        '<CssParameter name="stroke-width">2</CssParameter>'
        '<CssParameter name="stroke-linejoin">round</CssParameter>'
        f'</Stroke></{symbolizer}></Rule></FeatureTypeStyle></UserStyle></NamedLayer>'
        '</StyledLayerDescriptor>'
    )
    # QGIS decodes the datasource's nested URL before requesting GetMap.
    # Preserve the color prefix so it reaches GeoServer as %23, not a URL fragment.
    query = urlencode({'SLD_BODY': sld}, quote_via=quote).replace('%23', '%2523')
    url = PFAFSTETTER_SERVICE.url + '?' + query
    return map_layer(title, 'MITECO · Clasificación Pfafstetter modificada',
                     url=url, layers=layer, styles='', format='image/png',
                     crs='EPSG:25830', IgnoreGetMapUrl='1', IgnoreGetFeatureInfoUrl='1')
