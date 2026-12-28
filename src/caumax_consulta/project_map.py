"""Portable, inert map snapshot for a single HidroCAUMAX consultation.

Only layers marked by the plugin participate. The enclosing project stores
and relocates the absolute filenames. No QGS, QML, provider URI, action,
Python expression or remote layer is loaded from the project document.
"""
from contextlib import closing
import math
from pathlib import Path
import re
from uuid import uuid4
from xml.etree import ElementTree as ET

from osgeo import gdal, ogr
from qgis.PyQt.QtGui import QPainter
from qgis.PyQt.QtXml import QDomDocument
from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem, QgsGeometry, QgsHillshadeRenderer,
    QgsLayerTreeGroup, QgsMultiBandColorRenderer, QgsPalettedRasterRenderer,
    QgsRasterLayer, QgsReadWriteContext, QgsSingleBandGrayRenderer,
    QgsSingleBandPseudoColorRenderer, QgsSingleSymbolRenderer,
    QgsVectorFileWriter, QgsVectorLayer,
)

from .basin_archive import OWNERS, _primitive
from .delineation_cleanup import HYPSOMETRIC_SELECTION_OWNER, OWNER_PROPERTIES
from .map_canvas import register_layer

_PREFIX = 'HidroCAUMAX/'
_ORIGINAL = _PREFIX + 'project_original_id'
_CLIP = _PREFIX + 'hydrology_clip_path'
_SOURCE = 'hidrocaumax/dem_source'
_OWNERS = set(OWNERS) | set(OWNER_PROPERTIES) | {
    _PREFIX + 'manual_point', _PREFIX + 'hydrology_clipped',
}
_PROPERTIES = _OWNERS | {_PREFIX + name for name in (
    'free_table', 'free_threshold', 'free_delineation_result',
    'soil_basin_clip/manual', 'boundary_kind', 'boundary_query', 'boundary_updated_ns', 'boundary_default_collapsed',
    'drainage_role', 'drainage_published', 'satellite_product_id', 'order_rank', 'manual_mode', 'return_period',
    'po_style', 'po_supervised', 'ramp_key', 'ramp_kind', 'ramp_display_range_mm', 'ccc_ramp',
    'po_display_range_mm', 'po_true_range_mm', 'hydrology_buffer_band',
    'hydrology_basin_fingerprint', 'hydrology_edited', 'selected_point_x', 'selected_point_y',
)} | {'hidrocaumax/' + name for name in (
    'dem_display_role', 'dem_resolution', 'dem_style_revision', 'dem_range_m',
    'dem_visible_range_m', 'dem_native_grid', 'dem_basin_bounds',
)}
_RASTER = {'singlebandpseudocolor': QgsSingleBandPseudoColorRenderer,
           'paletted': QgsPalettedRasterRenderer, 'hillshade': QgsHillshadeRenderer,
           'singlebandgray': QgsSingleBandGrayRenderer, 'multibandcolor': QgsMultiBandColorRenderer}
_VECTOR = {'singleSymbol': QgsSingleSymbolRenderer, 'categorizedSymbol': QgsCategorizedSymbolRenderer}
_VECTOR_TAGS = set('renderer-v2 symbols symbol layer Option categories category source-symbol'.split())
_RASTER_TAGS = set(('rasterrenderer minMaxOrigin limits extent statAccuracy cumulativeCutLower '
                    'cumulativeCutUpper stdDevFactor rasterTransparency singleValuePixelList '
                    'threeValuePixelList pixelListEntry contrastEnhancement redContrastEnhancement '
                    'greenContrastEnhancement blueContrastEnhancement minValue maxValue algorithm '
                    'rampLegendSettings numericFormat Option rastershader colorrampshader colorramp '
                    'item colorPalette paletteEntry').split())
_EXTENSIONS = {'vector': {'.gpkg', '.shp'}, 'raster': {'.tiff', '.tif'}}
_FORBIDDEN = {'caumax_capas', 'capas_caumax'}


def _require(ok):
    if not ok:
        raise ValueError('El proyecto contiene una referencia cartográfica no válida.')


def _number(value):
    return type(value) in (float, int) and abs(value) <= 1e15 and math.isfinite(value)


def _text(value, maximum=1024):
    return isinstance(value, str) and len(value) <= maximum and '\x00' not in value


def _properties(item):
    result = {}
    keys = item.customPropertyKeys() if hasattr(item, 'customPropertyKeys') else item.customProperties()
    for key in _PROPERTIES.intersection(keys):
        value = item.customProperty(key)
        if isinstance(value, (tuple, list)) and len(value) <= 4 and all(map(_number, value)):
            result[key] = list(value)
        elif _primitive(value) is not None and (not isinstance(value, str) or _text(value)):
            result[key] = value
    return result


def _owned(props):
    return any(props.get(key) for key in _OWNERS)


def _canvas(obj):
    iface = getattr(obj, 'iface', obj)
    getter = getattr(iface, 'mapCanvas', None)
    return getter() if callable(getter) else None


def _active_grid(props, analysis):
    resolution = props.get('hidrocaumax/dem_resolution')
    if not isinstance(resolution, (list, tuple)) or len(resolution) != 2:
        return True
    return all(math.isclose(abs(value), size, rel_tol=1e-6) for value, size in
               zip(resolution, (analysis.cell_width, analysis.cell_height)))


def keep_active_map(data, session, analysis, fingerprint):
    """Prune previous runs from the serialized tree, without changing the open map."""
    from types import SimpleNamespace
    from .boundary_layers import boundary_key
    query = session['query']
    crs = QgsCoordinateReferenceSystem.fromWkt(query['crs_wkt'])
    key = boundary_key(analysis, SimpleNamespace(crs=crs, x=query['x'], y=query['y']))
    layers, used = [], set()
    for layer in data['layers']:
        props = layer['properties']
        if not _active_grid(props, analysis):
            continue
        if any(props.get(_PREFIX + field) not in (None, '', key)
               for field in ('boundary_owner', 'boundary_query')):
            continue
        if props.get(_PREFIX + 'hydrology_basin_fingerprint') not in (None, '', fingerprint):
            continue
        layers.append(layer)
        group = layer['group']
        while group is not None and group not in used:
            used.add(group)
            group = data['groups'][group]['group']
    groups = [data['groups'][i] for i in sorted(used)]
    indexes = {old: new for new, old in enumerate(sorted(used))}
    for record in groups + layers:
        if record['group'] is not None:
            record['group'] = indexes[record['group']]
    data.update(layers=layers, groups=groups)


def _scope(dialog):
    """Match controller ids and basin signatures, never a layer name alone."""
    owners, ids = {}, {}
    if dialog is None:
        return lambda *_: True
    manual = hasattr(dialog, 'point_layer_id')
    storm = getattr(dialog, '_storm', None) if manual else None
    hydro = getattr(storm, 'hydrology', None) if manual else dialog
    analysis = getattr(hydro, 'analysis', None)
    fingerprint = ''
    if analysis is not None and getattr(analysis, 'geometry_wkb', None):
        from .basin_hydrology import basin_fingerprint
        fingerprint = basin_fingerprint(analysis)
    free_basin = getattr(getattr(dialog, 'query', None), 'source_kind', '') == 'free_basin'
    for role in ('terrain', 'course', 'drainage'):
        key = _PREFIX + role + '_owner'
        controller = getattr(dialog, '_' + role + '_layers', None)
        if free_basin and role in ('terrain', 'drainage'):
            owners[key] = set()
        elif getattr(controller, 'owner_key', None):
            owners[key] = {controller.owner_key}
    owners[_PREFIX + 'free_basin'] = set()
    if free_basin and analysis:
        from .boundary_layers import boundary_key
        owners[_PREFIX + 'free_basin'].add(boundary_key(analysis, dialog.query))
    boundary = getattr(dialog, '_boundary_layers', None)
    if getattr(boundary, '_result_keys', None):
        key = getattr(boundary, 'key', None)
        current = {key} if key else boundary._result_keys
        owners[_PREFIX + 'boundary_owner'] = current
        owners[_PREFIX + 'satellite_boundary'] = current
    for attr, role, key in (
            ('_clc2000_controller', 'clc2000_basin_clip', '_layers'),
            ('_agroclimate_controller', 'agroclimate_basin_clip', '_layer_ids'),
            ('_igme_hydrogeology_controller', 'igme_hydrogeology_basin_clip', '_layers'),
            ('terrain_raster_panel', 'terrain_raster_product', '_layers'),
            ('_soil_basin_controller', 'soil_basin_clip', '_clip_id'),
            ('_climate_panel', 'climate_ccc', '_clip_layer_id')):
        controller = getattr(hydro, attr, None)
        if manual and attr == '_agroclimate_controller':
            controller = getattr(getattr(storm, 'agro', None), 'controller', None)
        if controller is not None or manual:
            current = getattr(controller, key, None)
            ids[_PREFIX + role] = set(current.values()) if isinstance(current, dict) else {current}
    if manual:
        ids[_PREFIX + 'manual_point'] = {dialog.point_layer_id}
    elif analysis is not None:
        ids[_PREFIX + 'manual_point'] = set()
    points = []
    for obj, x, y in ((analysis, 'selected_x', 'selected_y'), (analysis, 'outlet_x', 'outlet_y'),
                      (getattr(dialog, 'query', None), 'x', 'y')):
        xy = getattr(obj, x, None), getattr(obj, y, None)
        if all(map(_number, xy)):
            points.append(xy)

    def matches(layer, props):
        if free_basin and props.get(HYPSOMETRIC_SELECTION_OWNER) == 'true':
            return False
        if not manual and analysis is not None and not _active_grid(props, analysis):
            return False
        if manual and not props.keys() & ids.keys():
            return False
        xy = props.get(_PREFIX + 'selected_point_x'), props.get(_PREFIX + 'selected_point_y')
        if points and all(map(_number, xy)) and all(math.dist(xy, pt) > .01 for pt in points):
            return False
        if any(key in props and props[key] not in choices for key, choices in owners.items()):
            return False
        if any(key in props and layer.id() not in choices for key, choices in ids.items()):
            return False
        saved = props.get(_PREFIX + 'hydrology_basin_fingerprint')
        return not (fingerprint and saved and saved != fingerprint)
    return matches


def _local(path, kind, folder=None):
    """No connection strings, virtual files, UNC, ADS, symlinks or traversal."""
    _require(_text(path, 4096) and path and not path.startswith(('//', '\\\\'))
             and not any(c in path for c in '|?*\r\n') and '://' not in path)
    source = Path(path)
    _require(source.is_absolute() and '..' not in source.parts and ':' not in path[len(source.drive):]
             and source.suffix.lower() in _EXTENSIONS[kind])
    if folder is not None:
        _require(source.resolve().is_relative_to(Path(folder).resolve()))
    return source


def _vector_path(layer, project, folder):
    raw = layer.source().split('|', 1)[0]
    source = Path(raw)
    if (layer.providerType() == 'ogr' and source.suffix.lower() in _EXTENSIONS['vector']
            and not layer.isEditable() and not layer.subsetString() and source.is_file()
            and len(layer.dataProvider().subLayers()) <= 1):
        return source.resolve()
    # Export only the current layer of a multi-table source, never its other tables.
    path = folder / ('vector_' + uuid4().hex + '.gpkg')
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding, options.layerName = 'GPKG', 'UTF-8', 'features'
    status = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, str(path), project.transformContext(), options)
    if status[0] != QgsVectorFileWriter.NoError:
        raise ValueError(f'No se pudo guardar la capa {layer.name()}. {status[1]}')
    return path


def _raster_path(source, folder):
    if source.suffix.lower() in _EXTENSIONS['raster']:
        return source.resolve()
    # Materialise a two-band buffer view, including its alpha mask. The source
    # TIFF remains a separate reference for further edits after reopening.
    path = folder / ('raster_' + uuid4().hex + '.tif')
    vrt = gdal.OpenEx(str(source), gdal.OF_RASTER, allowed_drivers=['VRT'])
    if vrt is None or not vrt.RasterCount:
        raise ValueError('No se puede leer la vista ráster ' + source.name)
    # TIFF uses a single sample type for every band. Promote the Byte
    # alpha mask to the common lossless type rather than casting the data.
    dtype = vrt.GetRasterBand(1).DataType
    for index in range(2, vrt.RasterCount + 1):
        dtype = gdal.DataTypeUnion(dtype, vrt.GetRasterBand(index).DataType)
    dataset = gdal.Translate(str(path), vrt, format='GTiff', outputType=dtype,
                             creationOptions=['TILED=YES', 'COMPRESS=DEFLATE', 'BIGTIFF=IF_SAFER'])
    if dataset is None:
        raise ValueError('No se pudo guardar la vista ráster de ' + source.name)
    dataset = None
    return path


def _style_root(xml, kind):
    """Allow only the static renderer families actually produced by this plugin."""
    _require(_text(xml, 2_000_000) and '<!' not in xml and '<?' not in xml)
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise ValueError('Estilo cartográfico no válido.') from None
    raster = kind == 'raster'
    _require(root.tag == ('rasterrenderer' if raster else 'renderer-v2'))
    _require(root.get('type') in (_RASTER if raster else _VECTOR))
    tags = _RASTER_TAGS if raster else _VECTOR_TAGS
    pending = [(root, 0)]
    while pending:
        node, depth = pending.pop()
        _require(depth <= 12 and node.tag in tags)
        pending.extend((child, depth + 1) for child in node)
        if node.tag == 'Option':
            _require(node.get('type') in (None, 'QString', 'int', 'uint', 'double', 'bool', 'invalid', 'Map'))
            _require(node.get('name', '').lower() not in ('expression', 'path', 'file', 'source', 'url'))
        elif node.tag == 'layer':
            _require(node.get('class') in ('SimpleLine', 'SimpleFill', 'SimpleMarker', 'MarkerLine'))
        elif node.tag == 'symbol':
            _require(node.get('type') in ('marker', 'line', 'fill'))
        elif node.tag == 'colorramp':
            _require(node.get('type') in ('gradient', 'colorbrewer', 'random'))
        elif node.tag == 'numericFormat':
            _require(node.get('id') == 'basic')
    if not raster:
        _require(bool(root.findall('./symbols/symbol/layer')))
        if root.get('type') == 'categorizedSymbol':
            _require(re.fullmatch(r'[\w ]{1,100}', root.get('attr', '')))
    return root


def _style(layer, kind):
    renderer = layer.renderer()
    if renderer is None:
        return ''
    doc = QDomDocument()
    if kind == 'raster':
        parent = doc.createElement('renderer')
        doc.appendChild(parent)
        renderer.writeXml(doc, parent)
        root = ET.fromstring(doc.toString())[0]
    else:
        doc.appendChild(renderer.save(doc, QgsReadWriteContext()))
        root = ET.fromstring(doc.toString())
        # Data-defined expressions, executable actions and symbol effects are
        # deliberately outside the portable presentation contract.
        for parent in root.iter():
            for child in list(parent):
                if child.tag not in _VECTOR_TAGS:
                    parent.remove(child)
    text = ET.tostring(root, encoding='unicode')
    try:
        _style_root(text, kind)
    except ValueError:
        # Keep the data and visibility of unsupported custom user renderers.
        return ''
    return text


def _appearance(layer, info, *, keep_owners=False):
    xml = info['renderer']
    if xml:
        doc = QDomDocument()
        doc.setContent(xml)
        element = doc.documentElement()
        if info['kind'] == 'raster':
            renderer = _RASTER[element.attribute('type')].create(element, layer.dataProvider())
        else:
            if element.attribute('type') == 'categorizedSymbol':
                _require(element.attribute('attr') in layer.fields().names())
            renderer = _VECTOR[element.attribute('type')].create(element, QgsReadWriteContext())
        _require(renderer is not None)
        layer.setRenderer(renderer)
    if info['kind'] == 'vector':
        layer.setOpacity(info['opacity'])
        if info['contour_interval'] and 'cota_m' in layer.fields().names():
            from .hypsometry import _set_contour_labeling
            levels = [(float(f['cota_m']), None) for f in layer.getFeatures() if _number(f['cota_m'])]
            if levels:
                _set_contour_labeling(layer, info['contour_interval'], levels, True)
    elif layer.renderer():
        layer.renderer().setOpacity(info['opacity'])
    layer.setBlendMode(QPainter.CompositionMode(info['blend']))
    for key, value in info['properties'].items():
        # A dialog may have already regenerated a course or DEM with a new
        # controller token. Keep that live binding on the existing layer.
        if not (keep_owners and key in _OWNERS and layer.customProperty(key, None)):
            layer.setCustomProperty(key, value)
    if 'hidrocaumax/dem_basin_bounds' in info['properties']:
        layer.setCustomProperty('hidrocaumax/dem_basin_crs', layer.crs().toWkt())
    if info.get('clip_path'):
        layer.setCustomProperty(_CLIP, info['clip_path'])
    if 'hidrocaumax/dem_display_role' in info['properties']:
        layer.setCustomProperty(_SOURCE, info['path'])
    layer.setCustomProperty(_ORIGINAL, info['id'])
    layer.triggerRepaint()


def _contour_interval(layer, props):
    if not props.get(_PREFIX + 'hypsometry_contours_owner') or not layer.labelsEnabled():
        return None
    settings = layer.labeling().settings()
    match = re.search(r'"cota_m"\s*/\s*([0-9.]+)', settings.fieldName)
    return float(match.group(1)) if match else None


def capture_map(project, folder, dialog=None):
    """Capture on the Qt main thread, before the project packager relocates paths."""
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    root = project.layerTreeRoot()
    groups, layers, group_ids = [], [], {}
    canvas = _canvas(dialog)
    crs = canvas.mapSettings().destinationCrs() if canvas is not None else project.crs()
    data = dict(version=1, crs=crs.authid() if crs.isValid() else '', extent=None,
                rotation=0., groups=groups, layers=layers)
    if canvas is not None:
        rect = canvas.extent()
        if not rect.isEmpty():
            data['extent'] = [rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()]
        data['rotation'] = float(canvas.rotation())
    matches = _scope(dialog)

    def position(node):
        parent = node.parent()
        if parent is root or parent == root:
            group_id = None
        else:
            if parent not in group_ids:
                info = position(parent)
                group_ids[parent] = len(groups)
                groups.append(dict(info, name=parent.name(), properties=_properties(parent)))
            group_id = group_ids[parent]
        return dict(group=group_id, order=parent.children().index(node), visible=node.itemVisibilityChecked(),
                    expanded=node.isExpanded())

    seen = set()
    for node in root.findLayers():
        layer = node.layer()
        if layer is None or layer.id() in seen or not layer.isValid():
            continue
        props = _properties(layer)
        if not _owned(props) or not matches(layer, props):
            continue
        parent = node.parent()
        while parent is not None and parent.name().strip().casefold() not in _FORBIDDEN:
            parent = parent.parent()
        if parent is not None:
            continue
        provider = layer.providerType()
        if provider not in ('memory', 'ogr', 'gdal'):
            continue
        if provider != 'memory':
            raw = layer.source().split('|', 1)[0]
            source = Path(raw)
            if (not source.is_absolute() or raw.startswith(('//', '\\\\', '/vsi')) or '://' in raw
                    or not source.is_file()):
                continue
        if isinstance(layer, QgsVectorLayer):
            kind, path, opacity = 'vector', _vector_path(layer, project, folder), layer.opacity()
            if _PREFIX + 'free_table' in props and path.parent == folder:
                # A staged export has one table named features, not the original GeoPackage.
                props.pop(_PREFIX + 'free_table')
        elif isinstance(layer, QgsRasterLayer) and provider == 'gdal':
            if source.suffix.lower() not in ('.tif', '.tiff', '.vrt'):
                continue
            if source.suffix.lower() == '.vrt':
                from .free_relief_files import relief_source
                source = relief_source(layer, source)
            kind, path = 'raster', _raster_path(source, folder)
            opacity = layer.renderer().opacity() if layer.renderer() else 1.
        else:
            continue
        info = dict(position(node), id=layer.id(), kind=kind, path=str(path), name=layer.name(),
                    properties=props, renderer=_style(layer, kind), blend=int(layer.blendMode()),
                    opacity=float(opacity), contour_interval=_contour_interval(layer, props) if kind == 'vector' else None)
        clip_path = layer.customProperty(_CLIP, '')
        if kind == 'raster' and clip_path and Path(clip_path).is_file():
            info['clip_path'] = str(Path(clip_path).resolve())
        layers.append(info)
        seen.add(layer.id())
    return validate_map(data)


def validate_map(data, folder=None):
    """Check all names, layer files and styles before calling any provider."""
    _require(isinstance(data, dict) and set(data) == {'version', 'crs', 'rotation', 'extent', 'layers', 'groups'})
    _require(type(data['version']) is int and data['version'] == 1)
    _require(_text(data['crs'], 64) and (not data['crs'] or re.fullmatch(r'[A-Z0-9_]+:[A-Z0-9_.-]+', data['crs'])))
    _require(_number(data['rotation']) and abs(data['rotation']) <= 360)
    extent = data['extent']
    if extent is not None:
        _require(isinstance(extent, list) and len(extent) == 4 and all(map(_number, extent))
                 and extent[2] > extent[0] and extent[3] > extent[1])
    ids, depths = set(), []
    common = {'group', 'order', 'name', 'properties', 'visible', 'expanded'}
    fields = common | {'kind', 'id', 'path', 'opacity', 'blend', 'renderer', 'contour_interval'}
    for collection in ('groups', 'layers'):
        records = data[collection]
        _require(isinstance(records, list) and len(records) <= 4000)
        for record in records:
            _require(isinstance(record, dict) and common <= set(record))
            parent = record['group']
            _require(parent is None or type(parent) is int and 0 <= parent < len(depths))
            _require(type(record['order']) is int and 0 <= record['order'] <= 1_000_000)
            _require(type(record['visible']) is bool and type(record['expanded']) is bool)
            _require(_text(record['name']) and record['name'].strip().casefold() not in _FORBIDDEN)
            props = record['properties']
            _require(isinstance(props, dict) and props.keys() <= _PROPERTIES)
            for key, value in props.items():
                _require(_text(value) or _number(value) or type(value) is bool
                         or key not in _OWNERS and isinstance(value, list) and len(value) <= 4
                         and all(map(_number, value)))
            if collection == 'groups':
                _require(set(record) == common)
                depths.append(0 if parent is None else depths[parent] + 1)
                _require(depths[-1] <= 24)
                continue
            _require(set(record) in (fields, fields | {'clip_path'}) and _owned(props))
            key = record['id']
            _require(_text(key) and key and key not in ids)
            ids.add(key)
            kind = record['kind']
            _require(kind in ('vector', 'raster'))
            _local(record['path'], kind, folder)
            if 'clip_path' in record:
                _require(kind == 'raster')
                _local(record['clip_path'], 'raster', folder)
            _require(type(record['blend']) is int and 0 <= record['blend'] <= 37)
            _require(_number(record['opacity']) and 0 <= record['opacity'] <= 1)
            interval = record['contour_interval']
            _require(interval is None or (kind == 'vector' and _number(interval) and .001 <= interval <= 100000))
            if record['renderer'] != '':
                _style_root(record['renderer'], kind)
    return data


def _check_file(path):
    # Reject VRT/connection strings disguised as a permitted filename before
    # letting GDAL choose a driver. A restored layer never loads its own QML.
    signatures = {'.gpkg': (b'SQLite format 3\x00',), '.shp': (b"\x00\x00'\n",)}
    with path.open('rb') as handle:
        prefix = handle.read(16)
    _require(prefix.startswith(signatures.get(path.suffix.lower(), (b'II*\0', b'MM\0*', b'II+\0', b'MM\0+'))))


def _open(info):
    cls = QgsRasterLayer if info['kind'] == 'raster' else QgsVectorLayer
    options = cls.LayerOptions()
    options.loadDefaultStyle = False
    uri = info['path']
    table = info['properties'].get(_PREFIX + 'free_table')
    if table is not None:
        _require(cls is QgsVectorLayer and table in ('cierre', 'red_d8')
                 and _PREFIX + 'free_basin' in info['properties'])
        uri += '|layername=' + table
    layer = cls(uri, info['name'], 'gdal' if cls is QgsRasterLayer else 'ogr', options)
    if not layer.isValid():
        raise ValueError('No se puede recuperar la capa ' + info['name'])
    _appearance(layer, info)
    return layer


def _same_object(layer, candidate, props, info):
    # Recreated manual circles, closures, courses and divides can have new
    # URIs and controller ids each time a session is opened. Do not equate
    # different basins merely because the display names are the same.
    roles = props.keys() & info['properties'].keys() & _OWNERS
    if not roles:
        return False
    if props.get(_PREFIX + 'free_table') != info['properties'].get(_PREFIX + 'free_table'):
        return False
    if (layer.source().split('|', 1)[0] == info['path']
            or info.get('clip_path') and info['clip_path'] == layer.customProperty(_CLIP, '')):
        return True
    role = props.get('hidrocaumax/dem_display_role')
    if role and role == info['properties'].get('hidrocaumax/dem_display_role'):
        from .free_relief_files import relief_source
        try:
            return relief_source(layer, layer.source()) == Path(info['path'])
        except (OSError, ValueError):
            return False
    if (_PREFIX + 'boundary_owner' in roles
            and props.get(_PREFIX + 'boundary_kind') == info['properties'].get(_PREFIX + 'boundary_kind')
            and props[_PREFIX + 'boundary_owner'] == info['properties'][_PREFIX + 'boundary_owner']):
        return True
    if (not isinstance(layer, QgsVectorLayer) or layer.crs() != candidate.crs()
            or layer.featureCount() != 1 or candidate.featureCount() != 1):
        return False
    # Reading an otherwise unused candidate via a QGIS feature iterator
    # retains an OGR connection in its pool, locking the GPKG on Windows.
    source = ogr.Open(info['path'], 0)
    if source is None:
        return False
    feature = source.GetLayer(0).GetNextFeature()
    if not feature or feature.GetGeometryRef() is None:
        return False
    other = QgsGeometry()
    other.fromWkb(bytes(feature.GetGeometryRef().ExportToWkb()))
    with closing(layer.getFeatures()) as current:
        first = next(current, None)
        return bool(first and first.geometry().isGeosEqual(other))


def _existing(project, info, occupied, candidate):
    for layer in project.mapLayers().values():
        if (layer.id() in occupied or not layer.isValid()
                or not isinstance(layer, QgsRasterLayer if info['kind'] == 'raster' else QgsVectorLayer)):
            continue
        props = _properties(layer)
        if not _owned(props):
            continue
        if layer.id() == info['id'] or layer.customProperty(_ORIGINAL, '') == info['id']:
            return layer
        if layer.name() != info['name']:
            continue
        # A DEM supplies two distinct views. Match both the file and role.
        if _same_object(layer, candidate, props, info):
            return layer
    return None


def _position(node, info):
    node.setItemVisibilityChecked(info['visible'])
    node.setExpanded(info['expanded'])


def restore_map(project, data, iface=None, *, folder=None):
    """Load verified files first, then restore the tree without removing user data."""
    validate_map(data, folder)
    prepared = []
    checked, occupied = set(), set()
    for info in data['layers']:
        for path in (info['path'], info.get('clip_path')):
            if path and path not in checked:
                _check_file(Path(path))
                checked.add(path)
        candidate = _open(info)
        existing = _existing(project, info, occupied, candidate)
        if existing is not None:
            from qgis.PyQt import sip
            occupied.add(existing.id())
            sip.delete(candidate)
            candidate = None
        prepared.append((info, existing, candidate))

    root = project.layerTreeRoot()
    groups = []
    for info in data['groups']:
        parent = root if info['group'] is None else groups[info['group']]
        # Only reuse a group already containing one of our layers or bearing
        # the same owner signature. An unrelated group with the same title
        # must retain its position, visibility and contents.
        group = next((child for child in parent.children()
                      if isinstance(child, QgsLayerTreeGroup) and child.name() == info['name']
                      and (any(node.layerId() in occupied for node in child.findLayers())
                           or (_owned(info['properties']) and _properties(child) == info['properties']))), None)
        if group is None:
            group = parent.insertGroup(min(info['order'], len(parent.children())), info['name'])
        for key, value in info['properties'].items():
            if key not in _OWNERS or not group.customProperty(key, None):
                group.setCustomProperty(key, value)
        _position(group, info)
        groups.append(group)
    restored = []
    for info, existing, candidate in prepared:
        parent = root if info['group'] is None else groups[info['group']]
        if existing is None:
            layer = register_layer(project, candidate, False)
            node = None
        else:
            layer = existing
            layer.setName(info['name'])
            _appearance(layer, info, keep_owners=True)
            node = root.findLayer(layer.id())
        if node is None or node.parent() != parent or parent.children().index(node) != info['order']:
            old = node
            node = parent.insertLayer(min(info['order'], len(parent.children())), layer)
            if old is not None:
                old.parent().removeChildNode(old)
        _position(node, info)
        restored.append(layer)

    # A previous session may have created two indistinguishable P₀ groups.
    # Consolidate only after the actual layer ownership is available.
    from .po_layer_group import merge_groups
    merge_groups(project)

    canvas = _canvas(iface)
    if canvas is not None:
        canvas.refresh()
    return restored
