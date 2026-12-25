"""Load reference maps and station points without changing the map or results.

The catalogue is deliberately explicit: WMS layer names and styles are server
identifiers, not translated labels. WMS images and the dated AEMET station map
are references, not inputs to calculations. Neither carries delineation ownership.
"""
from dataclasses import dataclass
from pathlib import Path
from weakref import WeakSet

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QTimer, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem,
                       QgsDataSourceUri, QgsLayerTreeGroup, QgsPalettedRasterRenderer, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsSettings, QgsTask)
from .improved_storage import caumax_po_500_path
from .clc2000_wms import CURRENT_WMS_URL, CURRENT_LAYER_NAME, HISTORICAL_WMS_URL
from .erosivity_source import (SOURCE_METADATA_URL as R_METADATA_URL,
                               SOURCE_UNITS as R_SOURCE_UNITS, WCS_URL as R_WCS_URL)


ROOT_TITLE = 'HidroCAUMAX · Capas de referencia'
ROOT_PROPERTY = 'HidroCAUMAX/reference_group'
SERVICE_PROPERTY = 'HidroCAUMAX/service_id'
LAYER_PROPERTY = 'HidroCAUMAX/layer_id'
FLAT_SERVICE_IDS = frozenset(('aemet', 'google_satellite', 'pfafstetter', 'erosivity_r'))
_reference_loaders = WeakSet()


def reference_layers(project):
    """Ownership survives layer renaming, moving and restoring a project."""
    return [layer for layer in project.mapLayers().values()
            if layer.customProperty(SERVICE_PROPERTY, '')
            and layer.customProperty(LAYER_PROPERTY, '')]


def _project_loaders(project):
    return [loader for loader in tuple(_reference_loaders)
            if not sip.isdeleted(loader) and not loader._disposed and loader.project is project]


def references_loading(project):
    return any(loader.busy for loader in _project_loaders(project))


def is_reference_group(group):
    return (group.customProperty(ROOT_PROPERTY, '') == 'v1'
            or bool(group.customProperty(SERVICE_PROPERTY, '')))


def clear_reference_layers(project):
    """Cancel this project's reference loads and detach layers, keeping files."""
    for loader in _project_loaders(project):
        loader.cancel()
    identifiers = [layer.id() for layer in reference_layers(project)]
    project.removeMapLayers(identifiers)
    def prune(parent):
        for node in list(parent.children()):
            if isinstance(node, QgsLayerTreeGroup):
                prune(node)
                if not node.children() and is_reference_group(node):
                    parent.removeChildNode(node)
    prune(project.layerTreeRoot())
    return len(identifiers)


def _retire_soilgrids_references(project):
    """Detach the catalogue's old SoilGrids entries when reloading references."""
    identifiers = [layer.id() for layer in reference_layers(project)
                   if layer.customProperty(SERVICE_PROPERTY) == 'soilgrids']
    if identifiers:
        project.removeMapLayers(identifiers)
    for group in reversed(project.layerTreeRoot().findGroups(recursive=True)):
        if group.customProperty(SERVICE_PROPERTY) == 'soilgrids' and not group.children():
            group.parent().removeChildNode(group)


@dataclass(frozen=True)
class WmsLayerSpec:
    layer_id: str
    title: str
    name: str
    style: str = ''
    crs: str = 'EPSG:25830'
    image_format: str = 'image/png'
    visible: bool = True
    description: str = ''
    url: str = ''


@dataclass(frozen=True)
class WmsServiceSpec:
    service_id: str
    title: str
    url: str
    layers: tuple
    visible: bool = True
    exclusive: bool = False
    description: str = ''
    version: str = '1.3.0'


@dataclass(frozen=True)
class XyzLayerSpec:
    layer_id: str
    title: str
    visible: bool = False
    description: str = ''


@dataclass(frozen=True)
class XyzServiceSpec:
    service_id: str
    title: str
    url: str
    layers: tuple
    visible: bool = False
    exclusive: bool = False
    description: str = ''
    zmin: int = 0
    zmax: int = 19
    attribution: str = ''
    attribution_url: str = ''


@dataclass(frozen=True)
class StationLayerSpec:
    layer_id: str
    title: str
    visible: bool = True
    description: str = ''


@dataclass(frozen=True)
class StationServiceSpec:
    service_id: str
    title: str
    layers: tuple
    visible: bool = True
    exclusive: bool = False
    description: str = ''


@dataclass(frozen=True)
class LocalRasterServiceSpec:
    service_id: str
    title: str
    path: Path
    layers: tuple
    visible: bool = False
    exclusive: bool = False
    description: str = ''
    attribution: str = ''
    attribution_url: str = ''


@dataclass(frozen=True)
class ClimateRasterSpec:
    layer_id: str
    title: str
    rcp: str
    horizon: str
    period: int
    visible: bool = False
    description: str = 'Tasa de cambio de Pd (%) respecto al clima de referencia.'


@dataclass(frozen=True)
class GroupedRasterServiceSpec:
    service_id: str
    title: str
    layers: tuple
    visible: bool = False
    exclusive: bool = False
    description: str = ''
    attribution: str = ''
    attribution_url: str = ''


@dataclass(frozen=True)
class WcsServiceSpec:
    service_id: str
    title: str
    url: str
    identifier: str
    layers: tuple
    visible: bool = False
    exclusive: bool = False
    description: str = ''
    crs: str = 'EPSG:25830'
    version: str = '2.0.1'
    attribution: str = ''
    attribution_url: str = ''


_AGRO_LAYERS = (
    ('papadakis', 'Clasificación climáticos', 'Agricultura_ClimaticosClasificacion'),
    ('summer', 'Tipos de verano de la clasificación climática de Papadakis', 'Agricultura_Verano'),
    ('temperature_min', 'Temperatura mínima', 'Agricultura_TemperaturaMin'),
    ('temperature_mean', 'Temperatura media anual', 'Agricultura_TemperaturaMedia'),
    ('temperature_max', 'Temperatura máxima', 'Agricultura_TemperaturaMax'),
    ('thermal_regime', 'Regímenes térmicos según Papadakis', 'Agricultura_RegimenesTermicos'),
    ('moisture_regime', 'Regímenes de humedad', 'Agricultura_RegimenesHumedad'),
    ('rainfall', 'Pluviometría media anual', 'Agricultura_Pluviometria'),
    ('dry_period', 'Duración media del período seco', 'Agricultura_PeriodoSeco'),
    ('cold_period', 'Duración media del período frío', 'Agricultura_PeriodoFrio'),
    ('warm_period', 'Duración media del período cálido', 'Agricultura_PeriodoCalido'),
    ('winter', 'Tipos de invierno de la clasificación climática de Papadakis', 'Agricultura_Invierno'),
    ('r_factor', 'Factor R', 'Agricultura_FactorR'),
    ('evapotranspiration', 'Evapotranspiración', 'Agricultura_Evapotranspiracion'),
    ('turc_rainfed', 'Índice de potencialidad agrícola de índice Turc en secano', 'Agricultura_covtusec'),
    ('turc_irrigated', 'Índice potencialidad agrícola de índice Turc en regadío', 'Agricultura_covtureg'),
    ('aridity', 'Aridez', 'Agricultura_Aridez'),
)


# Keep the existing flat river-segments layer and its project ownership intact.
# Draw river lines above the successively larger official catchment polygons.
PFAFSTETTER_SERVICE = WmsServiceSpec(
    'pfafstetter_basins', 'Cuencas y ríos · Pfafstetter',
    'https://gis.miteco.gob.es/geoserver/agua/wms',
    tuple(WmsLayerSpec(name, title, name, style, visible=False)
          for name, title, style in (
              ('rios_comp_pfaf', 'Ríos completos', ''),
              ('subcuencas_pfaf_cx', 'Subcuencas de tramos de río', 'subcuencas_pfaf_cx_estilo'),
              ('subcuencas_rios_comp_pfaf', 'Subcuencas de ríos completos', 'subcuencas_rios_comp_pfaf_estilo'),
              ('cuencas_rios_comp_pfaf', 'Cuencas de ríos principales', 'cuencas_rios_comp_pfaf_estilo'))),
    visible=False,
    description='Cartografía oficial del MITECO según la clasificación Pfafstetter modificada. '
                'Permite comparar la divisoria activa con las cuencas y subcuencas de referencia.')


WMS_SERVICES = (
    WmsServiceSpec('snczi', 'Peligrosidad de inundación · SNCZI',
        'https://servicios.idee.es/wms-inspire/riesgos-naturales/inundaciones',
        tuple(WmsLayerSpec(f'fluvial_t{period}', f'Calados T={period} años',
                          f'NZ.Flood.FluvialT{period}', visible=period == 100)
              for period in (10, 100, 500)), exclusive=True,
        description='Fuente: MITECO, Sistema Nacional de Cartografía de Zonas Inundables. '
                    'Calados de inundación fluvial, con la leyenda oficial en tonos azules. '
                    'Se muestra un escenario de período de retorno cada vez.'),
    WmsServiceSpec('pfafstetter', 'Clasificación Pfafstetter · tramos de ríos',
        'https://gis.miteco.gob.es/geoserver/agua/rios_pfaf_cx/wms',
        (WmsLayerSpec('river_segments', 'Tramos de ríos · Pfafstetter',
                      'rios_pfaf_cx', 'generic'),),
        description='Fuente: MITECO. Clasificación Pfafstetter de los tramos de ríos.'),
    PFAFSTETTER_SERVICE,
    WmsServiceSpec('agroclima', 'Caracterización agroclimática',
        'https://wms.mapama.gob.es/sig/Agricultura/CaractAgroClimaticas',
        tuple(WmsLayerSpec(key, 'Clasificación climática de Papadakis' if key == 'papadakis' else name,
                          name, style, visible=key == 'papadakis')
              for key, name, style in _AGRO_LAYERS), visible=False,
        description='Fuente: Ministerio de Agricultura, Pesca y Alimentación (MAPA). '
                    'Diecisiete mapas de caracterización agroclimática. Active el grupo '
                    'y seleccione la variable que desee consultar.'),
    WmsServiceSpec('igme', 'IGME · Mapa Hidrogeológico (1:1.000.000)',
        'https://mapas.igme.es/gis/services/Cartografia_Tematica/IGME_Hidrogeologico_1M/MapServer/WMSServer',
        (WmsLayerSpec('hydrogeological_units', 'Unidades hidrogeológicas', '2', 'default'),
         WmsLayerSpec('river_basins', 'Cuencas hidrográficas', '1', 'default'),
         WmsLayerSpec('hydrogeology', 'Hidrogeología 1:1.000.000', '0', 'default'),
         WmsLayerSpec('permeability_200', 'Permeabilidad IGME 1:200.000 (SIOSE2CN)', '0', 'default',
             visible=False, url='https://mapas.igme.es/gis/services/Cartografia_Tematica/IGME_Permeabilidad_200/MapServer/WMSServer',
             description='Cinco clases cualitativas de permeabilidad; no es una capa de conductividad hidráulica numérica. Fuente utilizada por SIOSE2CN.')),
        visible=False,
        description='Fuente: Instituto Geológico y Minero de España (IGME-CSIC). '
                    'Mapa Hidrogeológico de España a escala 1:1.000.000. Incluye '
                    'hidrogeología, cuencas hidrográficas y unidades hidrogeológicas. '
                    'El relleno hidrogeológico se muestra al acercarse más allá de '
                    'aproximadamente 1:1.890.000, según los límites de escala del servicio.'),
    WmsServiceSpec('corine', 'Uso del Suelo', HISTORICAL_WMS_URL,
        (WmsLayerSpec('land_cover', 'Corine Land Cover · 1:100.000',
                     'corine2018', 'corine', visible=False,
                     description='CORINE Land Cover 2018 (1:100.000), capa histórica específica; '
                                 'no cambia de inventario al ampliar el mapa.'),
         WmsLayerSpec('siose_ar', 'SIOSE AR · 1:1.000-5.000',
                     CURRENT_LAYER_NAME, 'LC.LandCoverSurfaces.Default',
                     crs='EPSG:3857', visible=False, url=CURRENT_WMS_URL,
                     description='WMS multiescala: CORINE Land Cover 2018, SIOSE 2014 y '
                                 'SIOSE de Alta Resolución 2017 al acercarse a escalas de detalle.')),
        visible=False,
        description='Fuente: IGN / Sistema Cartográfico Nacional de España (SCNE), CC BY 4.0.'),
)


AEMET_SERVICE = StationServiceSpec('aemet', 'Red estaciones AEMET',
    (StationLayerSpec('precipitation_stations', 'Estaciones AEMET · precipitación (inventario histórico)'),))
FLOOD_EXTENT_SERVICE = WmsServiceSpec('snczi_extent', 'Extensión zonas inundables', '',
    tuple(WmsLayerSpec(f'extent_t{period}', title, f'Zi_laminas_q{period}',
        style=f'Zi_laminas_q{period}_estilo', crs='EPSG:25830', visible=False,
        url=f'https://gis.miteco.gob.es/geoserver/agua/Zi_laminas_q{period}/wms')
        for period, title in (
            (10, 'Z.I con alta probabilidad (T=10)'),
            (50, 'Z.I. de inundación frecuente (T=50)'),
            (100, 'Z.I. probabilidad media u ocasional (T=100)'),
            (500, 'Z.I. con probabilidad baja o excepcional (T=500)'))),
    visible=False,
    description='Fuente: MITECO, SNCZI. Extensión de zonas inundables de origen fluvial. '
                'Visualización oficial a partir de 1:1.000.000; acerca el mapa para consultar la zona. '
                'https://www.miteco.gob.es/es/cartografia-y-sig/ide/directorio_datos_servicios/agua.html')
GOOGLE_SERVICE = XyzServiceSpec('google_satellite', 'Google Satellite',
    'https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}',
    (XyzLayerSpec('satellite', 'Google Satellite'),),
    description='Imágenes de satélite de Google. © Google y proveedores de imágenes. '
                'Fuente: https://maps.google.com',
    attribution='© Google y proveedores de imágenes', attribution_url='https://maps.google.com')
PO_TITLE = 'Po España (CLC2000) 100mx100m · AdrLBallesteros'
PO_SERVICE = LocalRasterServiceSpec('po_clc2000', PO_TITLE,
    Path(__file__).resolve().parent / 'ResolucionMejorada' / 'Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif',
    (StationLayerSpec('runoff_threshold', PO_TITLE, visible=False),),
    description='Umbral de escorrentía Po · España · CLC2000 · AdrLBallesteros. '
                'Ráster local de 100 × 100 m, ETRS89 / UTM huso 30N (EPSG:25830), '
                'incluido en ResolucionMejorada y disponible para selección manual como P0; '
                'cargar su referencia en el mapa no cambia la configuración.')
PO_CAUMAX_TITLE = 'Po España (CLC2000) 500mx500v MITECO'
PO_CAUMAX_SOURCE_URL = ('https://www.miteco.gob.es/es/cartografia-y-sig/'
                        'ide/descargas/agua/mapa-caudales.html')
PO_CAUMAX_SERVICE = LocalRasterServiceSpec(
    'po_caumax_500', PO_CAUMAX_TITLE, caumax_po_500_path(),
    (StationLayerSpec('runoff_threshold', PO_CAUMAX_TITLE, visible=False),),
    description='Umbral de escorrentía P₀ del CAUMAX 3.0 para España peninsular. '
                'GeoTIFF original del MITECO y el CEDEX basado en CLC2000, '
                'actualizado con los cambios de CLC2006, 2012 y 2018. '
                'Celda de 500 × 500 m en ETRS89 / UTM 30N (EPSG:25830).',
    attribution='MITECO · Dirección General del Agua y Centro de Estudios Hidrográficos del CEDEX',
    attribution_url=PO_CAUMAX_SOURCE_URL)
LUCAS_TEXTURE_URL = ('https://esdac.jrc.ec.europa.eu/content/'
                     'topsoil-physical-properties-europe-based-lucas-topsoil-data')
LUCAS_TEXTURE_TITLE = 'LUCAS · Textura USDA (0–20 cm, 500 m)'
_LUCAS_TEXTURE_SETTING = 'HidroCAUMAX/reference/lucas_texture_path'
HYSOGS_ORIGINAL_URL = 'https://doi.org/10.3334/ORNLDAAC/1566'
_HYSOGS_SETTING = 'HidroCAUMAX/reference/hysogs_original_path'
_HYSOGS_CITATION = 'Ross et al. (2018), HYSOGs250m, ORNL DAAC'
HYSOGS_SERVICE = LocalRasterServiceSpec(
    'hysogs250m', 'HYSOGs250m · Grupos hidrológicos',
    Path(__file__).resolve().parent / 'data' / 'HYSOGs250m_Espana.tif',
    (StationLayerSpec('hydrologic_groups', 'HYSOGs250m · Grupos hidrológicos', visible=False),),
    description='Grupos hidrológicos del suelo a unos 250 m. A indica menor potencial '
                'de escorrentía y D mayor. El GeoTIFF conserva las clases dobles y '
                'cubre la España peninsular, Baleares, Canarias, Ceuta y Melilla.',
    attribution=_HYSOGS_CITATION, attribution_url=HYSOGS_ORIGINAL_URL)


def _lucas_texture(path):
    return LocalRasterServiceSpec(
        'lucas_texture', LUCAS_TEXTURE_TITLE, Path(path),
        (StationLayerSpec('usda_texture', LUCAS_TEXTURE_TITLE, visible=False),),
        description='Fuente: Centro Europeo de Datos de Suelos, JRC–Comisión Europea. '
                    'Clases USDA del suelo superficial basadas en LUCAS. ' + LUCAS_TEXTURE_URL)


def _hysogs_original(path):
    title = 'HYSOGs250m · Grupos hidrológicos (original)'
    return LocalRasterServiceSpec(
        HYSOGS_SERVICE.service_id, title, Path(path),
        (StationLayerSpec(HYSOGS_SERVICE.layers[0].layer_id, title, visible=False),),
        description='Grupos hidrológicos del suelo a unos 250 m. Las clases dobles '
                    'indican el grupo con drenaje / sin drenaje.',
        attribution=_HYSOGS_CITATION, attribution_url=HYSOGS_ORIGINAL_URL)


R_SERVICE = WcsServiceSpec(
    'erosivity_r', 'Factor R · Erosividad de la lluvia · INES', R_WCS_URL, 'INES__FactorR',
    (StationLayerSpec('r_factor', 'Factor R · Erosividad de la lluvia · INES', visible=False),),
    description='Fuente: MITECO · Inventario Nacional de Erosión de Suelos (2002–2019), '
                'integración nacional 2022. Ráster continuo FactorR de 25 × 25 m; '
                'Península, Baleares y Canarias. Unidad: ' + R_SOURCE_UNITS + '. '
                'La rampa cpt-city precip2_17lev representa R creciente; '
                'su rango nacional se obtiene de una muestra acotada para visualizar. '
                'Los cálculos de cuenca utilizan los valores nativos del subconjunto descargado.',
    attribution='Ministerio para la Transición Ecológica y el Reto Demográfico · INES',
    attribution_url=R_METADATA_URL)


from .climate_cedex import SCENARIOS, HORIZONS, PERIODS as CLIMATE_PERIODS
# Keep the exact 24 combinations used in the operational climate calculation.
CLIMATE_SERVICE = GroupedRasterServiceSpec('climate_change','Cambio climático',
    tuple(ClimateRasterSpec(f'{rcp}_{horizon}_T{period}',
        f'{rcp} · {horizon} · T={period} años · ΔPd (%)', rcp, horizon, period)
        for rcp in SCENARIOS for horizon in HORIZONS for period in CLIMATE_PERIODS),
    description='CEDEX: tasa porcentual media; extensión espacial operativa de HidroCAUMAX, '
                'conserva los valores oficiales y estima únicamente las celdas sin dato. No equivale a ΔQ.',
    attribution='CEDEX / HidroCAUMAX', attribution_url='https://ceh.cedex.es/web/Imp_CClimatico_Pmax.htm')

# Exact catalogue of products listed in the Meteorología tab of Satélite.
from . import satellite_gibs, satellite_rainfall, satellite_radar
WEATHER_SERVICE = GroupedRasterServiceSpec('meteorology','Meteorología',
    tuple(StationLayerSpec(p['id'],p['label'], False, p.get('note',''))
          for module in (satellite_gibs, satellite_rainfall, satellite_radar) for p in module.PRODUCTS),
    description='Últimas observaciones disponibles en la zona del mapa; fecha/hora UTC incluida. '
                'Actualizar Meteorología para obtener una nueva observación y zona.')

REFERENCE_SERVICES = ((AEMET_SERVICE, FLOOD_EXTENT_SERVICE, WMS_SERVICES[0])
                      + WMS_SERVICES[1:-1] + (HYSOGS_SERVICE, WMS_SERVICES[-1],
                                              PO_CAUMAX_SERVICE, PO_SERVICE, CLIMATE_SERVICE, WEATHER_SERVICE, R_SERVICE))


HYSOGS_GROUPS = {1: 'A', 2: 'B', 3: 'C', 4: 'D', 11: 'A/D', 12: 'B/D', 13: 'C/D', 14: 'D/D'}


def hysogs_style_classes(layer=None):
    """Use the source palette or the standard HYSOGs legend for unstyled TIFFs."""
    if layer is not None:
        renderer = layer.renderer()
        if isinstance(renderer, QgsPalettedRasterRenderer):
            classes = renderer.classes()
            if classes:
                return classes
        provider = layer.dataProvider()
        colors = provider.colorTable(1) if provider is not None else []
        if colors:
            return [QgsPalettedRasterRenderer.Class(item.value, item.color, item.label)
                    for item in colors]
    classes = [(1, '#177c80', 'A · Bajo'), (2, '#8ca43e', 'B · Moderadamente bajo'),
               (3, '#ee9f32', 'C · Moderadamente alto'), (4, '#a53653', 'D · Alto'),
               (11, '#6dcbc7', 'A/D'), (12, '#c7d680', 'B/D'),
               (13, '#ffcf80', 'C/D'), (14, '#d78b9d', 'D/D')]
    return [QgsPalettedRasterRenderer.Class(value, QColor(color), label) for value, color, label in classes]


def style_hysogs(layer):
    existing = layer.renderer()
    if isinstance(existing, QgsPalettedRasterRenderer) and existing.classes():
        return
    renderer = QgsPalettedRasterRenderer(layer.dataProvider(), 1, hysogs_style_classes(layer))
    renderer.setOpacity(0.62)
    layer.setRenderer(renderer)


def build_wms_uri(service, layer):
    """Encode Unicode, spaces, empty styles and nested URL query parameters."""
    uri = QgsDataSourceUri()
    for key, value in (('url', layer.url or service.url), ('layers', layer.name),
                       ('styles', layer.style), ('crs', layer.crs),
                       ('format', layer.image_format), ('version', service.version),
                       ('transparent', 'true')):
        uri.setParam(key, value)
    return bytes(uri.encodedUri()).decode('utf-8')


def build_xyz_uri(service):
    uri = QgsDataSourceUri()
    for key, value in (('type', 'xyz'), ('url', service.url), ('crs', 'EPSG:3857'),
                       ('zmin', str(service.zmin)), ('zmax', str(service.zmax))):
        uri.setParam(key, value)
    return bytes(uri.encodedUri()).decode('utf-8')


@dataclass(frozen=True)
class LayerFailure:
    service_id: str
    layer_id: str
    title: str
    detail: str


@dataclass(frozen=True)
class LoadReport:
    added: int
    existing: int
    failures: tuple = ()

    @property
    def failed(self):
        return len(self.failures)

    @property
    def message(self):
        text = f'Capas de referencia añadidas: {self.added}; ya presentes: {self.existing}.'
        if self.failures:
            titles = list(dict.fromkeys(failure.title for failure in self.failures))
            text += f' Sin cargar: {self.failed} ({"; ".join(titles)}).'
        return text


def _owned_layers(project):
    return {(str(layer.customProperty(SERVICE_PROPERTY, '')),
             str(layer.customProperty(LAYER_PROPERTY, ''))): layer
            for layer in project.mapLayers().values()
            if layer.customProperty(SERVICE_PROPERTY, '') and layer.customProperty(LAYER_PROPERTY, '')}


def soil_reference_layer(project, selection):
    """Return the registered soil reference when its local GeoTIFF exists."""
    key = (('lucas_texture', 'usda_texture') if selection == 'lucas' else
           (HYSOGS_SERVICE.service_id, HYSOGS_SERVICE.layers[0].layer_id))
    layer = _owned_layers(project).get(key)
    if (layer is not None and layer.isValid() and layer.providerType() == 'gdal'
            and Path(layer.source()).is_file()):
        return layer
    return None


def soil_reference_path(project, selection):
    """Resolve the same local GeoTIFF used by the source layer in the map."""
    layer = soil_reference_layer(project, selection)
    if layer is not None:
        return Path(layer.source())
    setting, bundled = ((_LUCAS_TEXTURE_SETTING, None) if selection == 'lucas' else
                        (_HYSOGS_SETTING, HYSOGS_SERVICE.path))
    configured = QgsSettings().value(setting, '', type=str)
    if configured and Path(configured).is_file():
        return Path(configured)
    return bundled if bundled is not None and bundled.is_file() else None


def _legacy_corine_source(layer, service, spec):
    # Old releases used the same multiscale service for the CORINE reference.
    if service.service_id != 'corine' or spec.layer_id != 'land_cover' or layer.providerType() != 'wms':
        return False
    uri = QgsDataSourceUri()
    uri.setEncodedUri(layer.source())
    return uri.param('layers') == CURRENT_LAYER_NAME


def _group_land_use_references(root):
    # Move the old flat entry in-place, preserving its layer and visibility.
    service = WMS_SERVICES[-1]
    group = next((node for node in root.children()
                  if isinstance(node, QgsLayerTreeGroup)
                  and node.customProperty(SERVICE_PROPERTY, '') == service.service_id), None)
    if group is not None:
        group.setName(service.title)
    for node in list(root.children()):
        layer = node.layer() if hasattr(node, 'layer') else None
        if layer is None or layer.customProperty(SERVICE_PROPERTY, '') != service.service_id:
            continue
        if group is None:
            group = root.insertGroup(root.children().index(node), service.title)
            group.setCustomProperty(SERVICE_PROPERTY, service.service_id)
            group.setExpanded(False)
            group.setItemVisibilityChecked(node.itemVisibilityChecked())
        visible = node.itemVisibilityChecked()
        placeholder = node.clone()
        group.addChildNode(placeholder)
        root.takeChild(node)
        group.insertChildNode(group.children().index(placeholder), node)
        group.removeChildNode(placeholder)
        if visible:
            group.setItemVisibilityChecked(True)
        node.setItemVisibilityChecked(visible)
    if group is not None:
        titles = {spec.layer_id: spec.title for spec in service.layers}
        for node in group.findLayers():
            layer = node.layer()
            if layer and layer.customProperty(SERVICE_PROPERTY, '') == service.service_id:
                title = titles.get(layer.customProperty(LAYER_PROPERTY, ''))
                if (title and layer.name() == 'Corine Land Cover · Ocupación del suelo'
                        and not _legacy_corine_source(layer, service, service.layers[0])):
                    layer.setName(title)
    return group


def _pending_layers(project, services):
    existing = _owned_layers(project)
    pending, failures, present = [], [], 0
    for service in services:
        missing = []
        for spec in service.layers:
            layer = existing.get((service.service_id, spec.layer_id))
            if layer is None or _legacy_corine_source(layer, service, spec):
                missing.append(spec)
            elif layer.isValid():
                if service.service_id == R_SERVICE.service_id:
                    from .erosivity_source import upgrade_legacy_erosivity_style
                    upgrade_legacy_erosivity_style(layer)
                present += 1
            else:
                failures.append(LayerFailure(service.service_id, spec.layer_id, service.title,
                                             'La capa ya está en el proyecto, pero no es válida.'))
        if missing:
            pending.append((service, tuple(missing)))
    return pending, present, failures


def _prepare_layers(pending, layer_factory, cancelled=lambda: False, progress=lambda *args: None,
                    station_factory=None, weather_bounds=None):
    """Create unregistered layers. No project or canvas is accessed here."""
    prepared, failures = [], []
    total = sum(len(layers) for _, layers in pending)
    completed = 0
    for service, specifications in pending:
        unavailable, previous_endpoint = '', None
        for spec in specifications:
            if cancelled():
                break
            progress(spec.title, completed, total)
            endpoint = (spec.layer_id if isinstance(service, GroupedRasterServiceSpec) else
                        getattr(spec, 'url', '') or getattr(service, 'url', ''))
            if endpoint != previous_endpoint:
                unavailable, previous_endpoint = '', endpoint
            layer = None
            error = unavailable
            if not unavailable:
                try:
                    if service.service_id == 'climate_change':
                        from .climate_coverage import resolve_operational_sources
                        sources, provenance = resolve_operational_sources(spec.rcp, spec.horizon, spec.period, cancelled)
                        if len(sources) != 1 or sources[0][1] != 1:
                            raise ValueError('Se requiere una capa original del periodo de referencia.')
                        layer = layer_factory(sources[0][0], spec.title, 'gdal')
                    elif service.service_id == 'meteorology':
                        from .reference_weather import latest_weather_image, default_context
                        from .storage_layout import results_directory
                        path, stamp, detail = latest_weather_image(spec.layer_id, weather_bounds or default_context(),
                            results_directory('Meteorologia', create=True), cancelled)
                        layer = layer_factory(path, spec.title + ' · ' + stamp.replace('T',' ') + ' UTC', 'gdal')
                        layer.setCustomProperty('HidroCAUMAX/weather_utc', stamp)
                        layer.setCustomProperty('HidroCAUMAX/weather_detail', detail)
                    elif isinstance(service, LocalRasterServiceSpec):
                        layer = layer_factory(str(service.path), spec.title, 'gdal')
                    elif isinstance(service, WcsServiceSpec):
                        from .erosivity_source import reference_descriptor
                        layer = layer_factory(str(reference_descriptor()), spec.title, 'gdal')
                    elif isinstance(service, StationServiceSpec):
                        if station_factory is None:
                            from .aemet_stations import create_station_layer
                            layer = create_station_layer(spec.title, cancelled=cancelled)
                        else:
                            layer = station_factory(spec.title, cancelled=cancelled)
                    else:
                        uri = build_xyz_uri(service) if isinstance(service, XyzServiceSpec) else build_wms_uri(service, spec)
                        layer = layer_factory(uri, spec.title, 'wms')
                    if not layer.isValid():
                        error = layer.error().summary() or 'La fuente de referencia no está disponible.'
                    elif service.service_id == 'lucas_texture' and not layer.crs().isValid():
                        error = 'El GeoTIFF LUCAS debe tener un sistema de coordenadas definido.'
                    elif service.service_id == 'hysogs250m' and (not layer.crs().isValid() or layer.bandCount() != 1):
                        error = 'El GeoTIFF HYSOGs250m debe tener una banda y un sistema de coordenadas definido.'
                    else:
                        if isinstance(service, GroupedRasterServiceSpec):
                            if not layer.crs().isValid():
                                raise ValueError('La capa de referencia carece de CRS válido.')
                            if service.service_id == 'climate_change':
                                from .reference_layer_styles import style_climate_rate
                                style_climate_rate(layer)
                            elif spec.layer_id == 'h40b':
                                from .reference_layer_styles import style_rain_rate
                                style_rain_rate(layer)
                        if service.service_id in (PO_SERVICE.service_id, PO_CAUMAX_SERVICE.service_id):
                            from .po_style import apply_po_style
                            apply_po_style(layer)
                        elif service.service_id == 'hysogs250m':
                            style_hysogs(layer)
                        elif service.service_id == R_SERVICE.service_id:
                            from .erosivity_source import apply_erosivity_style
                            apply_erosivity_style(layer)
                        layer.setCustomProperty(SERVICE_PROPERTY, service.service_id)
                        layer.setCustomProperty(LAYER_PROPERTY, spec.layer_id)
                        metadata = layer.metadata()
                        content = ('Lectura local de la zona visible a la escala del mapa.'
                            if isinstance(service, (LocalRasterServiceSpec, GroupedRasterServiceSpec)) else
                            'Cobertura numérica WCS en línea; descarga únicamente la vista solicitada. '
                            'Las medias de cuenca se calculan a partir de un GeoTIFF local independiente.'
                            if isinstance(service, WcsServiceSpec) else
                            metadata.abstract() if isinstance(service, StationServiceSpec) else (
                            ('Visualización mediante teselas XYZ en línea; ' if isinstance(service, XyzServiceSpec)
                             else 'Visualización mediante WMS en línea; ') +
                            'requiere conexión y no descarga un ráster local ni aporta datos al cálculo hidrológico.'))
                        description = ' '.join(filter(None, (service.description, spec.description, content,
                            layer.customProperty('HidroCAUMAX/weather_utc',''),
                            layer.customProperty('HidroCAUMAX/weather_detail',''))))
                        metadata.setTitle(layer.name())
                        metadata.setAbstract(description)
                        layer.setMetadata(metadata)
                        if service.service_id == 'corine' and spec.layer_id == 'siose_ar':
                            layer.setCustomProperty('HidroCAUMAX/siose_wms', True)
                        if isinstance(service, (XyzServiceSpec, LocalRasterServiceSpec, WcsServiceSpec, GroupedRasterServiceSpec)) and service.attribution:
                            layer.setAttribution(service.attribution)
                            layer.setAttributionUrl(service.attribution_url)
                        prepared.append((service, spec, layer))
                except Exception as exception:
                    error = str(exception) or type(exception).__name__
                if error:
                    # Avoid seventeen repeated network timeouts on one failed
                    # source. Other sources are still attempted independently.
                    unavailable = error
                    if layer is not None:
                        sip.delete(layer)
            if error:
                failures.append(LayerFailure(service.service_id, spec.layer_id, service.title, error))
            completed += 1
            progress(spec.title, completed, total)
        if cancelled():
            break
    return prepared, failures


def _collapse_service_children(node, expanded):
    if (expanded and isinstance(node, QgsLayerTreeGroup)
            and node.customProperty(SERVICE_PROPERTY, '') in ('agroclima', 'snczi')):
        for child in node.children():
            child.setExpanded(False)


def _bind_collapsed_groups(group):
    for node in group.findGroups():
        if node.customProperty(SERVICE_PROPERTY, '') not in ('agroclima', 'snczi'):
            continue
        previous = getattr(node, '_hidrocaumax_collapse_slot', None)
        if previous is _collapse_service_children:
            continue
        if previous is not None:
            try:
                node.expandedChanged.disconnect(previous)
            except (TypeError, RuntimeError):
                pass
        try:
            node.expandedChanged.connect(_collapse_service_children, Qt.UniqueConnection)
            node._hidrocaumax_collapse_slot = _collapse_service_children
        except TypeError:
            pass


def _root_group(project, create=True):
    """Place the reference block immediately below CAUMAX_CAPAS at root level."""
    root = project.layerTreeRoot()
    group = next((item for item in root.findGroups(recursive=True)
                  if item.customProperty(ROOT_PROPERTY, '') == 'v1'), None)
    if group is None and not create:
        return None
    official = root.findGroup('CAUMAX_CAPAS')
    while official is not None and official.parent() is not root:
        official = official.parent()
    if official is group:
        official = None
    target = root
    position = target.children().index(official) + 1 if official is not None else 0
    placed = (group is not None and group.parent() is target and
              target.children().index(group) == position)
    current = list(root.customLayerOrder()) if root.hasCustomLayerOrder() else None
    if group is None:
        group = target.insertGroup(position, ROOT_TITLE)
        group.setCustomProperty(ROOT_PROPERTY, 'v1')
        # Set the initial state only. Later services must respect user expansion.
        group.setExpanded(False)
    elif not placed:
        # Keep a clone in the tree while detaching: the registry bridge must
        # never interpret this move as deletion of the registered map layers.
        descendants, exclusive_groups = [], []
        def remember(parent):
            children = list(parent.children())
            if isinstance(parent, QgsLayerTreeGroup) and parent.isMutuallyExclusive():
                selected = next((index for index, child in enumerate(children)
                                 if child.itemVisibilityChecked()), -1)
                exclusive_groups.append((parent, selected, parent.itemVisibilityChecked()))
            if children:
                descendants.append((parent, children))
                for child in children:
                    remember(child)
        remember(group)
        placeholder = group.clone()
        target.insertChildNode(position, placeholder)
        for parent, _, _ in exclusive_groups:
            parent.setIsMutuallyExclusive(False)
        group.parent().takeChild(group)
        for parent, children in reversed(descendants):
            parent.insertChildNodes(0, children)
        target.insertChildNode(target.children().index(placeholder), group)
        for parent, selected, checked in exclusive_groups:
            parent.setIsMutuallyExclusive(True, selected)
            parent.setItemVisibilityChecked(checked)
        target.removeChildNode(placeholder)
    _group_land_use_references(group)
    # Upgrade existing projects as well as new loads, retaining layer IDs,
    # styles and effective visibility when removing a disabled wrapper.
    for wrapper in list(group.children()):
        service_id = wrapper.customProperty(SERVICE_PROPERTY, '')
        if not isinstance(wrapper, QgsLayerTreeGroup) or service_id not in FLAT_SERVICE_IDS:
            continue
        for node in list(wrapper.children()):
            layer = node.layer() if hasattr(node, 'layer') else None
            if layer is None or layer.customProperty(SERVICE_PROPERTY, '') != service_id:
                continue
            visible = node.isVisible()
            placeholder = node.clone()
            group.insertChildNode(group.children().index(wrapper), placeholder)
            wrapper.takeChild(node)
            group.insertChildNode(group.children().index(placeholder), node)
            group.removeChildNode(placeholder)
            node.setCustomProperty(SERVICE_PROPERTY, service_id)
            node.setItemVisibilityChecked(visible)
            node.setExpanded(False)
        if not wrapper.children():
            group.removeChildNode(wrapper)
    if current is not None:
        reference_ids = {node.layerId() for node in group.findLayers()}
        references = [layer for layer in current if layer.id() in reference_ids]
        others = [layer for layer in current if layer.id() not in reference_ids]
        native_ids = ({node.layerId() for node in official.findLayers()} - reference_ids
                      if official is not None else set())
        native_positions = [i for i, layer in enumerate(others) if layer.id() in native_ids]
        index = (0 if official is None else
                 (native_positions[-1] + 1 if native_positions else None))
        if index is not None:
            updated = others[:index] + references + others[index:]
            if root.customLayerOrder() != updated:
                root.setCustomLayerOrder(updated)
    _bind_collapsed_groups(group)
    for node in group.findLayers():
        layer = node.layer()
        if (layer is not None and layer.customProperty(SERVICE_PROPERTY, '')
                in (PO_SERVICE.service_id, PO_CAUMAX_SERVICE.service_id)
                and not layer.customProperty('HidroCAUMAX/po_style', '')):
            from .po_style import apply_po_style
            apply_po_style(layer)
    from .native_layers_view import place_satellite_below_terrain
    place_satellite_below_terrain(project)
    return group


def _publish_layers(project, prepared, services, failures=(), *, replace_local=False):
    """Publish on the GUI thread; preserve existing groups and visibility."""
    original_crs = QgsCoordinateReferenceSystem(project.crs())
    existing = _owned_layers(project)
    root, groups, created, added = _root_group(project, create=bool(prepared)), {}, set(), 0
    ordered = list(REFERENCE_SERVICES) + [item for item in services
        if item.service_id not in {known.service_id for known in REFERENCE_SERVICES}]
    # Optional local references (e.g. LUCAS) precede R as well, even when
    # their asynchronous load finishes after the national WCS reference.
    ordered = [item for item in ordered if item.service_id != R_SERVICE.service_id] + [R_SERVICE]
    order = {item.service_id: index for index, item in enumerate(ordered)}
    try:
        for service, spec, layer in prepared:
            key = service.service_id, spec.layer_id
            previous = existing.get(key)
            if previous is not None and not (replace_local and isinstance(service, LocalRasterServiceSpec) or service.service_id == 'meteorology' or _legacy_corine_source(previous, service, spec)):
                layer.deleteLater()
                continue
            if root is None:
                root = _root_group(project)
            if service.service_id == 'google_satellite':
                project.addMapLayer(layer, False)
                node = project.layerTreeRoot().addLayer(layer)
                node.setCustomProperty(SERVICE_PROPERTY, service.service_id)
                node.setItemVisibilityChecked(False)
                node.setExpanded(False)
                existing[key] = layer
                added += 1
                continue
            if isinstance(service, LocalRasterServiceSpec) or service.service_id in FLAT_SERVICE_IDS:
                project.addMapLayer(layer, False)
                siblings = root.children()
                old_node = root.findLayer(previous.id()) if previous is not None else None
                position = siblings.index(old_node) if old_node in siblings else next(
                    (index for index, node in enumerate(siblings)
                    if order.get(str(node.customProperty(SERVICE_PROPERTY, '')), len(order))
                    > order[service.service_id]), len(siblings))
                node = root.insertLayer(position, layer)
                node.setCustomProperty(SERVICE_PROPERTY, service.service_id)
                node.setItemVisibilityChecked(old_node is not None and old_node.isVisible())
                node.setExpanded(False)
                if previous is not None:
                    project.removeMapLayer(previous.id())
                existing[key] = layer
                added += 1
                continue
            group = groups.get(service.service_id)
            if group is None:
                group = next((node for node in root.children()
                              if isinstance(node, QgsLayerTreeGroup)
                              and node.customProperty(SERVICE_PROPERTY, '') == service.service_id), None)
                if group is None:
                    position = next((index for index, node in enumerate(root.children())
                        if order.get(str(node.customProperty(SERVICE_PROPERTY, '')), len(order))
                        > order[service.service_id]), len(root.children()))
                    group = root.insertGroup(position, service.title)
                    group.setCustomProperty(SERVICE_PROPERTY, service.service_id)
                    group.setExpanded(False)
                    group.setItemVisibilityChecked(False)
                    created.add(service.service_id)
                groups[service.service_id] = group
            project.addMapLayer(layer, False)
            if service.service_id in ('meteorology', 'corine'):
                ranks = {item.layer_id:i for i,item in enumerate(service.layers)}
                position = next((i for i,n in enumerate(group.children())
                    if hasattr(n,'layer') and n.layer() is not None and
                    ranks.get(str(n.layer().customProperty(LAYER_PROPERTY,'')),len(ranks)) >= ranks[spec.layer_id]),
                    len(group.children()))
                node = group.insertLayer(position,layer)
            else:
                node = group.addLayer(layer)
            # Repeating the command does not change the user's selected scene.
            old_node = group.findLayer(previous.id()) if previous is not None else None
            node.setItemVisibilityChecked(old_node.itemVisibilityChecked() if old_node is not None else False)
            node.setExpanded(False)
            if previous is not None and (service.service_id == 'meteorology' or _legacy_corine_source(previous, service, spec)):
                project.removeMapLayer(previous.id())
            existing[key] = layer
            added += 1
        for service in services:
            if service.exclusive and service.service_id in created:
                group = groups[service.service_id]
                selected = next((index for index, node in enumerate(group.children())
                                 if node.itemVisibilityChecked()), -1)
                group.setIsMutuallyExclusive(True, selected)
        # Include newly added references in custom drawing order as well.
        _root_group(project, create=False)
    finally:
        if project.crs() != original_crs:
            project.setCrs(original_crs)
    valid = sum(1 for service in services for spec in service.layers
                if (service.service_id, spec.layer_id) in existing
                and existing[(service.service_id, spec.layer_id)].isValid())
    return LoadReport(added, valid - added, tuple(failures))


def load_reference_layers(project, services=REFERENCE_SERVICES, layer_factory=QgsRasterLayer,
                          station_factory=None):
    """Synchronous core for headless callers. The plugin uses the task below."""
    _retire_soilgrids_references(project)
    pending, _, failures = _pending_layers(project, services)
    prepared, errors = _prepare_layers(pending, layer_factory, station_factory=station_factory)
    return _publish_layers(project, prepared, services, failures + errors)


class _ReferenceTask(QgsTask):
    layer_progress = pyqtSignal(str, int, int)

    def __init__(self, pending, layer_factory, callback, station_factory=None, weather_bounds=None):
        super().__init__('Cargar capas de referencia HidroCAUMAX', QgsTask.CanCancel)
        self.pending, self.layer_factory, self.callback = pending, layer_factory, callback
        self.station_factory = station_factory
        self.weather_bounds = weather_bounds
        self.prepared, self.failures = [], []
        self.target_thread = QgsApplication.instance().thread()

    def _progress(self, title, done, total):
        self.layer_progress.emit(title, done, total)
        self.setProgress(100. * done / max(total, 1))

    def run(self):
        self.prepared, self.failures = _prepare_layers(
            self.pending, self.layer_factory, self.isCanceled, self._progress, self.station_factory, self.weather_bounds)
        # A provider is created and used only in its worker thread until this
        # transfer. Publication and later map rendering belong to the GUI.
        for _, _, layer in self.prepared:
            layer.moveToThread(self.target_thread)
        return not self.isCanceled()

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, success)


class ReferenceLayerLoader(QObject):
    busy_changed = pyqtSignal(bool)
    state_changed = pyqtSignal()

    def __init__(self, iface, parent=None, *, services=REFERENCE_SERVICES,
                 project=None, layer_factory=QgsRasterLayer, station_factory=None):
        super().__init__(parent)
        self.iface, self.services, self.layer_factory = iface, tuple(services), layer_factory
        self.station_factory = station_factory
        self.project = QgsProject.instance() if project is None else project
        self._tasks, self._retiring, self._message = set(), set(), None
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.setInterval(45000)
        self._timeout.timeout.connect(self._timed_out)
        self._weather_timer = QTimer(self)
        self._weather_timer.setInterval(600000)
        self._weather_timer.timeout.connect(self._refresh_visible_weather)
        if WEATHER_SERVICE in self.services:
            self._weather_timer.start()
        self._added = self._present = 0
        self._failures = []
        self._disposed = False
        _reference_loaders.add(self)
        self.project.cleared.connect(self.cancel)
        self.project.layersAdded.connect(self._state_changed)
        self.project.layersRemoved.connect(self._state_changed)
        self.project.readProject.connect(self._state_changed)
        self.busy_changed.connect(self._state_changed)

    def _reference_ids(self):
        # Ownership survives renaming, moving and restoring a saved project.
        # Do not infer ownership from a layer/group title or its data source.
        return [layer.id() for layer in reference_layers(self.project)
                if layer.customProperty(SERVICE_PROPERTY) != 'soilgrids']

    @property
    def has_references(self):
        return bool(self._reference_ids())

    def _state_changed(self, *unused):
        if not self._disposed:
            self.state_changed.emit()

    def toggle(self, *unused):
        if self._disposed:
            return False
        if self.busy or self.has_references:
            self.remove()
            return True
        return self.load()

    def remove(self):
        """Detach references only; never delete their files or foreign layers."""
        if self._disposed:
            return 0
        count = clear_reference_layers(self.project)
        self._state_changed()
        bar = self._bar()
        if bar is not None:
            bar.pushMessage('HidroCAUMAX',
                f'Capas de referencia retiradas: {count}. Pulsa Capas para cargarlas de nuevo.',
                level=Qgis.Info, duration=5)
        return count

    @property
    def busy(self):
        return bool(self._tasks)

    def _bar(self):
        try:
            return self.iface.messageBar()
        except (AttributeError, RuntimeError):
            return None

    def _remove_message(self):
        bar = self._bar()
        if bar is not None and self._message is not None and not sip.isdeleted(self._message):
            bar.popWidget(self._message)
        self._message = None

    def _weather_extent(self):
        try:
            from qgis.core import QgsCoordinateTransform
            canvas = self.iface.mapCanvas()
            extent = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(),
                QgsCoordinateReferenceSystem('EPSG:25830'), self.project).transformBoundingBox(canvas.extent())
            return (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
        except Exception:
            from .reference_weather import default_context
            return default_context()

    def _refresh_visible_weather(self):
        if self._disposed or self.busy or WEATHER_SERVICE not in self.services:
            return
        group = next((g for g in self.project.layerTreeRoot().findGroups(recursive=True)
                      if g.customProperty(SERVICE_PROPERTY, '') == WEATHER_SERVICE.service_id), None)
        if group is not None and any(node.isVisible() for node in group.findLayers()):
            self.refresh_weather()

    def upgrade_reference_catalogue(self):
        if self._disposed or self.busy:
            return False
        root = self.project.layerTreeRoot()
        if not any(group.customProperty(ROOT_PROPERTY, '') == 'v1'
                   for group in root.findGroups(recursive=True)):
            return False
        keys = _owned_layers(self.project)
        new_services = {CLIMATE_SERVICE.service_id, WEATHER_SERVICE.service_id,
                        PFAFSTETTER_SERVICE.service_id, 'corine'}
        _root_group(self.project, create=False)
        if not any((service.service_id,spec.layer_id) not in keys
                   or _legacy_corine_source(keys[(service.service_id,spec.layer_id)], service, spec)
                   for service in self.services for spec in service.layers
                   if service.service_id in new_services or spec.layer_id == 'permeability_200'):
            return False
        return self.load()

    def refresh_weather(self, *unused):
        if self._disposed or self.busy or WEATHER_SERVICE not in self.services:
            return False
        if any(service.service_id == 'meteorology' for task in self._retiring for service, _ in task.pending):
            return False
        self._added = self._present = 0
        self._failures = []
        bounds = self._weather_extent()
        for spec in WEATHER_SERVICE.layers:
            task = _ReferenceTask([(WEATHER_SERVICE,(spec,))], self.layer_factory, self._finished,
                                  self.station_factory, bounds)
            task.layer_progress.connect(self._progress)
            self._tasks.add(task)
        self.busy_changed.emit(True)
        self._timeout.start(240000)
        for task in tuple(self._tasks):
            QgsApplication.taskManager().addTask(task)
        return True

    def load(self, *unused):
        if self._disposed or self.busy:
            return False
        _retire_soilgrids_references(self.project)
        services = self.services
        if HYSOGS_SERVICE in services:
            path = QgsSettings().value(_LUCAS_TEXTURE_SETTING, '', type=str)
            if path:
                services += (_lucas_texture(path),)
            path = QgsSettings().value(_HYSOGS_SETTING, '', type=str)
            if path and Path(path).is_file():
                services = tuple(_hysogs_original(path) if service is HYSOGS_SERVICE else service
                                 for service in services)
        pending, self._present, self._failures = _pending_layers(self.project, services)
        self._added = 0
        # A cancelled provider may still be leaving a blocking network call.
        # Do not pile up duplicate tasks on repeated clicks while it exits.
        retiring = {service.service_id for task in self._retiring for service, _ in task.pending}
        for service, specs in pending:
            if service.service_id in retiring:
                self._failures.extend(LayerFailure(service.service_id, spec.layer_id, service.title,
                    'La solicitud anterior todavía está terminando. Reintenta en unos segundos.') for spec in specs)
        pending = [(service, specs) for service, specs in pending if service.service_id not in retiring]
        if not pending:
            self._report(self._publish_preserving_view([], self._failures, services=services))
            self._state_changed()
            return True
        # Independent services publish as soon as ready. No national image is
        # downloaded here: native WMS/XYZ providers render the current canvas
        # BBOX, image size and scale when the user enables a layer.
        for service, specs in pending:
            batches = [(service, (spec,)) for spec in specs] if service.service_id == 'meteorology' else [(service, specs)]
            for batch in batches:
                task = _ReferenceTask([batch], self.layer_factory, self._finished, self.station_factory,
                    self._weather_extent() if service.service_id == 'meteorology' else None)
                task.layer_progress.connect(self._progress)
                self._tasks.add(task)
        self.busy_changed.emit(True)
        bar = self._bar()
        if bar is not None:
            # pushMessage returns None in QGIS: keep the actual item so it can
            # be updated and removed, including when another message covers it.
            item = bar.createMessage('HidroCAUMAX', 'Preparando referencias; las capas se activan en el panel de QGIS…')
            self._message = bar.pushWidget(item, Qgis.Info, 0)
        self._timeout.start(240000 if any(service.service_id == 'meteorology' for service, _ in pending) else 45000)
        for task in tuple(self._tasks):
            QgsApplication.taskManager().addTask(task)
        return True

    def _progress(self, title, done, total):
        if not self._disposed and self.sender() in self._tasks:
            if self._message is not None and not sip.isdeleted(self._message):
                self._message.setText(f'Preparando: {title} ({done}/{total}). Servicios pendientes: {len(self._tasks)}.')

    def add_lucas_texture(self, path):
        """Load a user-selected ESDAC file and remember it for reference reloads."""
        return self._add_soil_raster(_lucas_texture(Path(path).absolute()), _LUCAS_TEXTURE_SETTING)

    def add_hysogs_original(self, path):
        """Prefer the original HYSOGs GeoTIFF whenever it is available locally."""
        return self._add_soil_raster(_hysogs_original(Path(path).absolute()), _HYSOGS_SETTING)

    def add_bundled_po500_to_existing_group(self, *unused):
        """Upgrade a reference group already present in an open QGIS project."""
        service = PO_CAUMAX_SERVICE
        if self._disposed or self.busy or service not in self.services:
            return False
        root = self.project.layerTreeRoot()
        if not any(group.customProperty(ROOT_PROPERTY, '') == 'v1'
                   for group in root.findGroups(recursive=True)):
            return False
        previous = _owned_layers(self.project).get((service.service_id, service.layers[0].layer_id))
        if previous is not None and previous.isValid():
            return False
        prepared, failures = _prepare_layers([(service, service.layers)], self.layer_factory)
        report = self._publish_preserving_view(prepared, failures, services=(service,), replace_local=True)
        if report.failed:
            self._report(report)
        return bool(report.added)

    def _add_soil_raster(self, service, setting):
        if self._disposed:
            return False
        spec = service.layers[0]
        previous = _owned_layers(self.project).get((service.service_id, spec.layer_id))
        if (previous is not None and previous.isValid()
                and Path(previous.source()) == service.path):
            report = LoadReport(0, 1)
        else:
            prepared, failures = _prepare_layers([(service, service.layers)], self.layer_factory)
            report = self._publish_preserving_view(prepared, failures, services=(service,), replace_local=True)
        loaded = not report.failed and bool(report.added or report.existing)
        if loaded:
            QgsSettings().setValue(setting, str(service.path))
        self._report(report)
        return loaded

    def _publish_preserving_view(self, prepared, failures, *, services=None, replace_local=False):
        bridge = getattr(self.iface, 'layerTreeCanvasBridge', lambda: None)()
        canvas = getattr(self.iface, 'mapCanvas', lambda: None)()
        extent = QgsRectangle(canvas.extent()) if canvas is not None else None
        crs = QgsCoordinateReferenceSystem(canvas.mapSettings().destinationCrs()) if canvas is not None else None
        automatic = bridge.autoSetupOnFirstLayer() if bridge is not None else None
        if bridge is not None:
            bridge.setAutoSetupOnFirstLayer(False)
        try:
            services = self.services if services is None else services
            result = _publish_layers(self.project, prepared, services, failures, replace_local=replace_local)
            if bridge is not None:
                bridge.setCanvasLayers()
            if canvas is not None:
                if canvas.mapSettings().destinationCrs() != crs:
                    canvas.setDestinationCrs(crs)
                if canvas.extent() != extent:
                    canvas.setExtent(extent)
            return result
        finally:
            if bridge is not None:
                bridge.setAutoSetupOnFirstLayer(automatic)

    def _finished(self, task, success):
        self._retiring.discard(task)
        if self._disposed or task not in self._tasks:
            for _, _, layer in task.prepared:
                layer.deleteLater()
            return
        self._tasks.remove(task)
        try:
            if success:
                services = tuple(service for service, _ in task.pending)
                report = self._publish_preserving_view(task.prepared, task.failures, services=services)
                self._added += report.added
                self._failures.extend(report.failures)
            else:
                for _, _, layer in task.prepared:
                    layer.deleteLater()
                self._failures.extend(LayerFailure(service.service_id, spec.layer_id, service.title,
                    'Preparación cancelada o interrumpida.') for service, specs in task.pending for spec in specs)
        except Exception as error:
            self._failures.extend(LayerFailure(service.service_id, spec.layer_id, service.title,
                str(error)) for service, specs in task.pending for spec in specs)
        finally:
            if not self._tasks:
                self._timeout.stop()
                self._remove_message()
                self._report(LoadReport(self._added, self._present, tuple(self._failures)))
                self.busy_changed.emit(False)

    def _timed_out(self):
        for task in self._tasks:
            self._failures.extend(LayerFailure(service.service_id, spec.layer_id, service.title,
                'Tiempo de espera agotado al preparar el servicio. Puedes reintentar su carga.')
                for service, specs in task.pending for spec in specs)
        self.cancel()
        self._report(LoadReport(self._added, self._present, tuple(self._failures)))

    def _report(self, report):
        bar = self._bar()
        if bar is not None:
            level = Qgis.Warning if report.failed else Qgis.Success if report.added else Qgis.Info
            bar.pushMessage('HidroCAUMAX', report.message, level=level,
                            duration=20 if report.failed else 8)
        logged = set()
        for failure in report.failures:
            if (failure.service_id, failure.detail) in logged:
                continue
            logged.add((failure.service_id, failure.detail))
            from qgis.core import QgsMessageLog
            QgsMessageLog.logMessage(f'{failure.title}: {failure.detail}', 'HidroCAUMAX', Qgis.Warning)

    def cancel(self):
        tasks, self._tasks = self._tasks, set()
        self._timeout.stop()
        self._retiring.update(tasks)
        for task in tasks:
            task.cancel()
        self._remove_message()
        if tasks:
            self.busy_changed.emit(False)

    def dispose(self):
        if self._disposed:
            return
        self.cancel()
        self._weather_timer.stop()
        for node in self.project.layerTreeRoot().findGroups():
            callback = getattr(node, '_hidrocaumax_collapse_slot', None)
            if callback is not None:
                try:
                    node.expandedChanged.disconnect(callback)
                    del node._hidrocaumax_collapse_slot
                except (TypeError, RuntimeError):
                    pass
        self._disposed = True
        _reference_loaders.discard(self)
        for signal in (self.project.layersAdded, self.project.layersRemoved, self.project.readProject,
                       self.busy_changed):
            try:
                signal.disconnect(self._state_changed)
            except (TypeError, RuntimeError):
                pass
        try:
            self.project.cleared.disconnect(self.cancel)
        except (TypeError, RuntimeError):
            pass
