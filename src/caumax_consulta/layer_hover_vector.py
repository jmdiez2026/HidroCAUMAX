"""Lectura local de una entidad visible para la ayuda emergente del mapa."""
from itertools import chain
import math
import re
import unicodedata

from qgis.PyQt.QtCore import Qt
from qgis.core import (
    QgsExpressionContextUtils, QgsFeatureRequest, QgsGeometry, QgsMapLayerType,
    QgsProject, QgsRectangle, QgsRenderContext, QgsUnitTypes, QgsVariantUtils,
    QgsWkbTypes,
)


def _key(name):
    text = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode()
    return re.sub(r'\W+', '_', text.upper()).strip('_')


def _number(value, digits=2):
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        return ''
    if not math.isfinite(value):
        return ''
    return f'{value:.{digits}f}'.rstrip('0').rstrip('.').replace('.', ',')


def _text(value, digits=2):
    if QgsVariantUtils.isNull(value) or not isinstance(value, (str, int, float)):
        return ''
    if isinstance(value, float):
        return _number(value, digits)
    # No interpretar etiquetas, saltos de línea ni controles de los atributos.
    text = re.sub(r'<[^>]*>|[\x00-\x1f<>]', ' ', str(value)[:512])
    return ' '.join(text.split())


def _summary(layer, feature):
    values = {}
    for field, value in zip(feature.fields(), feature.attributes()):
        key = _key(field.name())
        values[key] = _text(value, 5 if key == 'SLOPE' else 2)
    rows = []

    def get(*keys):
        return next((values[k] for k in keys if values.get(k)), '')

    def add(*parts):
        text = ' · '.join(p for p in parts if p)
        if text and text not in rows:
            rows.append(text if len(text) <= 55 else text[:54].rstrip() + '…')

    def metric(label, unit, *keys):
        value = get(*keys)
        return f'{label} {value} {unit}' if value else ''

    def coordinates(x, y):
        return f'X {get(x)} · Y {get(y)}' if get(x) and get(y) else ''

    # Los nombres son los de las capas de trabajo y sus equivalentes en SHP.
    name = get('NOMBRE', 'NAME', 'NOM_RIO', 'RIO', 'CAUCE', 'DENOMINACION', 'DENOMINACI')
    description = get('DESCRIPCION', 'DESCRIPCIO', 'DESCRIPTION', 'DESCRIP')
    clc = get('CODIGO_CLC', 'CODE_00', 'CLC_CODE', 'CLC2000', 'CLC_NAC')
    if clc or get('USO_SUELO'):
        add('CLC ' + clc if clc else '', get('USO_SUELO', 'USO') or name or description)
        if get('CLC_NAC') and get('CLC_NAC') != clc:
            add('Código nacional ' + get('CLC_NAC'))
        elif get('SNCZI_EST'):
            add('SNCZI estimado con SIOSE 2005 · ' + get('SNCZI_EST'))
    elif get('INDICATIVO'):
        add(get('INDICATIVO'), name)
        add(get('PROVINCIA'), metric('Altitud', 'm', 'ALTITUD_M'))
        add(get('TIPO'))
    elif get('LINKNO'):
        add('Tramo ' + get('LINKNO'), 'Orden ' + get('ORDER') if get('ORDER') else '')
        add(metric('Longitud', 'm', 'LENGTH'), metric('Pendiente', 'm/m', 'SLOPE'))
    elif get('RADIO_M'):
        add(metric('Radio', 'm', 'RADIO_M'))
        add(coordinates('X_UTM', 'Y_UTM'))
    elif get('X_PICADO'):
        add('Selección ' + coordinates('X_PICADO', 'Y_PICADO'))
        if coordinates('X_CIERRE', 'Y_CIERRE') != coordinates('X_PICADO', 'Y_PICADO'):
            add('Cierre ' + coordinates('X_CIERRE', 'Y_CIERRE'))
    else:
        add(get('CODIGO', 'CODE', 'COD'), name or get('CLASE', 'USO', 'TIPO'))
        if description != name:
            add(description)
        add(metric('Cota', 'm', 'COTA_M', 'COTA', 'ALTITUD_M', 'ALTITUD', 'ELEVATION'))
        add(metric('Área', 'km²', 'AREA_KM2', 'AREA_TOT', 'SUP_KM2'),
            metric('Perímetro', 'km', 'PERIM_KM'))
        add(metric('Longitud', 'km', 'L_KM', 'LONG_KM'))
        add(metric('Q', 'm³/s', 'Q_M3S', 'QP_M3S'), metric('T', 'años', 'T_ANOS'))
        if get('RES_X_M') and get('RES_Y_M'):
            add(f"Malla {get('RES_X_M')} × {get('RES_Y_M')} m")
        add(coordinates('X_CIERRE', 'Y_CIERRE') or coordinates('X_SALIDA', 'Y_SALIDA'))

    if not rows:
        # Otros proveedores (p. ej. tramos de río) pueden usar su propio
        # campo identificativo. No se evalúan expresiones de presentación.
        field = layer.displayField()
        if field and _key(field) not in ('FID', 'ID', 'OBJECTID'):
            add(get(_key(field)))
    geometry = feature.geometry()
    if (len(rows) < 3 and layer.crs().mapUnits() == QgsUnitTypes.DistanceMeters
            and not get('AREA_KM2', 'AREA_TOT', 'SUP_KM2', 'L_KM', 'LONG_KM', 'LENGTH', 'RADIO_M')):
        if geometry.type() == QgsWkbTypes.PolygonGeometry:
            area = geometry.area()
            add('Superficie ' + (_number(area / 1e6, 3) + ' km²' if area >= 1000
                                  else _number(area) + ' m²'))
        elif geometry.type() == QgsWkbTypes.LineGeometry:
            add(f'Longitud {_number(geometry.length())} m')
    if not rows:
        add(f'Entidad {feature.id()}')
    return rows[:3]


def _visible_distance(symbols, geometry, distance, point, active):
    # La divisoria y el círculo manual carecen de relleno. No deben tapar
    # los datos del interior, salvo que se consulte esa capa expresamente.
    outline = False
    for symbol in symbols:
        if not symbol or symbol.opacity() <= 0:
            continue
        for part in symbol.symbolLayers():
            if not part.enabled():
                continue
            if part.layerType() == 'SimpleFill':
                if part.brushStyle() != Qt.NoBrush and part.fillColor().alpha():
                    return distance
                if part.strokeStyle() != Qt.NoPen and part.strokeColor().alpha():
                    outline = True
            elif part.layerType() == 'SimpleLine':
                if part.penStyle() != Qt.NoPen and part.color().alpha():
                    if geometry.type() != QgsWkbTypes.PolygonGeometry:
                        return distance
                    outline = True
            elif part.layerType() == 'SimpleMarker':
                if part.fillColor().alpha() or (part.strokeStyle() != Qt.NoPen and part.strokeColor().alpha()):
                    return distance
            else:
                return distance
    if not outline:
        return math.inf
    if active or distance > 0:
        return distance
    squared = geometry.closestSegmentWithContext(point)[0]
    return math.sqrt(squared) if squared >= 0 else math.inf


def _pick(layer, point, tolerance, settings, active):
    # El proveedor restringe la búsqueda a la ventana del cursor. La distancia
    # a la geometría real descarta esquinas, huecos y cajas de multipartes.
    radius = max(tolerance, max(abs(point.x()), abs(point.y()), 1) * 1e-14)
    box = QgsRectangle(point.x() - radius, point.y() - radius,
                       point.x() + radius, point.y() + radius)
    request = QgsFeatureRequest().setFilterRect(box).setFlags(QgsFeatureRequest.ExactIntersect)
    cursor = QgsGeometry.fromPointXY(point)
    features = layer.getFeatures(request)
    first = next(features, None)
    if first is None:
        return None

    # Clonar evita alterar los símbolos empleados en el repintado del lienzo.
    renderer = layer.renderer().clone()
    context = QgsRenderContext.fromMapSettings(settings) if settings else QgsRenderContext()
    expression = context.expressionContext()
    expression.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    if settings:
        expression.appendScope(QgsExpressionContextUtils.mapSettingsScope(settings))
    expression.setFields(layer.fields())
    best = None
    renderer.startRender(context, layer.fields())
    try:
        for feature in chain((first,), features):
            geometry = feature.geometry()
            if geometry.isEmpty():
                continue
            distance = geometry.distance(cursor)
            if not 0 <= distance <= tolerance:
                continue
            expression.setFeature(feature)
            if not renderer.willRenderFeature(feature, context):
                continue
            symbols = renderer.symbolsForFeature(feature, context)
            distance = _visible_distance(symbols, geometry, distance, point, active)
            if distance > tolerance or (best is not None and distance == tolerance):
                continue
            best, tolerance = feature, distance
            if distance == 0:
                break
    finally:
        renderer.stopRender(context)
        features.close()
    return best


def vector_lines(layer, point, tolerance, map_settings=None, *, active=False):
    """Hasta tres líneas de texto plano. Punto y radio en el CRS de la capa."""
    try:
        tolerance = float(tolerance)
        if (layer.type() != QgsMapLayerType.VectorLayer or not layer.isValid()
                or not layer.isSpatial() or layer.opacity() <= 0 or not layer.renderer()
                or tolerance < 0 or not all(map(math.isfinite, (point.x(), point.y(), tolerance)))):
            return []
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if node is not None and not node.isVisible():
            return []
        if map_settings is None:
            from qgis.utils import iface
            if iface is not None:
                map_settings = iface.mapCanvas().mapSettings()
        if map_settings and not layer.isInScaleRange(map_settings.scale()):
            return []
        feature = _pick(layer, point, tolerance, map_settings, active)
        return _summary(layer, feature) if feature is not None else []
    except (AttributeError, RuntimeError, TypeError, ValueError, OverflowError):
        # El usuario puede retirar una capa o terminar su edición durante la espera.
        return []
