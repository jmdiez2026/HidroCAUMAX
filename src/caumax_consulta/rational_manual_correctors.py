"""Regional Po factors at the centre of a manual study, without a basin."""

import math
import sys

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
    QgsFeatureRequest, QgsGeometry, QgsProject, QgsVectorLayer,
)

from .rational_frequency import LIMITED_ZONES
from .rational_manual import number, period_number, rainfall_anchors


def _regional_source():
    # Resolve the same configured layer and fields as CAUMAX's native
    # showRecommendedValues() without importing its UI or opening the MDT.
    modules = [sys.modules.get('caumax.layers')]
    modules.extend(module for name, module in tuple(sys.modules.items())
                   if 'caumax' in name.lower() and name.endswith('.layers'))
    for module in modules:
        if hasattr(module, 'ZONES') and callable(getattr(module, 'getLayerPath', None)):
            return module, module.getLayerPath(module.ZONES)
    raise ValueError('CAUMAX no ha cargado la capa de regiones.')


def _region_at(point, path):
    if point is None or not all(math.isfinite(v) for v in (point.x(), point.y())):
        raise ValueError('Selecciona un punto de estudio válido.')
    layer = QgsVectorLayer(str(path or ''), 'Regiones CAUMAX', 'ogr')
    if not layer.isValid() or not layer.crs().isValid():
        raise ValueError('La capa de regiones de CAUMAX no está disponible o no tiene CRS.')
    crs = QgsCoordinateReferenceSystem('EPSG:25830')
    if crs != layer.crs():
        point = QgsCoordinateTransform(crs, layer.crs(), QgsProject.instance()).transform(point)
    # Select the actual centre even when the circle spans two regions.
    centre = QgsGeometry.fromPointXY(point)
    request = QgsFeatureRequest().setFilterRect(centre.boundingBox())
    for feature in layer.getFeatures(request):
        if feature.geometry().intersects(centre):
            return feature
    raise ValueError('El punto de estudio está fuera de las regiones de CAUMAX.')


def _positive(feature, field):
    try:
        value = number(feature[field])
        if value > 0:
            return value
    except (KeyError, ValueError):
        pass
    # Several regions use zeros in all the recommendation columns.
    raise ValueError(f'No hay un valor regional válido para {field}.')


def query_correctors(point, period, *, keys=None):
    """Look up βm and FT independently for a QgsPointXY in EPSG:25830."""
    requested = {'beta', 'ft'}
    if keys is not None:
        requested.intersection_update(keys)
    values, notes, errors = {}, {}, {}
    if not requested:
        return values, notes, errors
    try:
        source, path = _regional_source()
        feature = _region_at(point, path)
        region = _positive(feature, source.ZONE_NAME_FIELD)
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError, QgsCsException) as error:
        return {}, {}, {key: str(error) for key in requested}

    label = f'CAUMAX · región {region:g} · centro del círculo'
    if 'beta' in requested:
        try:
            values['beta'] = _positive(feature, source.ZONE_BETA)
            notes['beta'] = f'{label} · βm recomendado\n{path}'
        except (AttributeError, ValueError) as error:
            errors['beta'] = str(error)
    if 'ft' in requested:
        try:
            period = period_number(period)
            if region in LIMITED_ZONES and period > 25:
                raise ValueError(f'La región {region:g} no admite periodos superiores a 25 años.')
            anchors = rainfall_anchors(period)
            values['ft'] = math.fsum(
                weight * _positive(feature, getattr(source, f'CP0T{t}')) for t, weight in anchors)
            detail = (f' · interpolación en ln(T) entre {anchors[0][0]} y {anchors[1][0]} años'
                      if len(anchors) == 2 else '')
            notes['ft'] = f'{label} · FT para T={period:g} años{detail}\n{path}'
        except (AttributeError, ArithmeticError, ValueError) as error:
            errors['ft'] = str(error)
    return values, notes, errors
