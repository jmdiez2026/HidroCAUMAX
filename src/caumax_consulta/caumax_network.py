"""Classify an accepted outlet using the CAUMAX Red 10 km² vector network."""

import math
from pathlib import Path

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
    QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsRectangle, QgsVectorLayer, QgsWkbTypes,
)

from .native_layers_view import _normal_name


def _classified_line_layer(layer):
    return (isinstance(layer, QgsVectorLayer) and layer.isValid()
            and layer.geometryType() == QgsWkbTypes.LineGeometry
            and layer.crs().isValid() and layer.fields().lookupField('sup') >= 0)


def project_network(project):
    for layer in project.mapLayers().values():
        if _classified_line_layer(layer) and (
                _normal_name(layer.name()) == 'red10km2'
                or Path(layer.source().split('|', 1)[0]).stem.casefold() == 'red10km'):
            return layer
    return None


def installed_network():
    from qgis.utils import pluginDirectory, plugin_paths

    roots = [Path(path) / 'caumax' for path in plugin_paths]
    try:
        roots.insert(0, Path(pluginDirectory('caumax')))
    except KeyError:
        pass
    for root in roots:
        path = root / 'data' / 'red10km.gpkg'
        if path.is_file():
            layer = QgsVectorLayer(str(path), 'Red 10 km²', 'ogr')
            if _classified_line_layer(layer):
                return layer
    return None


def outlet_class(layer, analysis, project):
    if layer is None:
        return None
    crs = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
    if not crs.isValid() or crs.isGeographic():
        return None
    # Allow for differences between the CAUMAX line and the centre of a cell
    # in the active metric grid. At a shared node use the downstream category.
    radius = max(25., math.hypot(analysis.cell_width, analysis.cell_height) / 2.)
    x, y = analysis.outlet_x, analysis.outlet_y
    point = QgsGeometry.fromPointXY(QgsPointXY(x, y))
    search = QgsRectangle(x - radius, y - radius, x + radius, y + radius)
    to_layer = QgsCoordinateTransform(crs, layer.crs(), project)
    to_outlet = QgsCoordinateTransform(layer.crs(), crs, project)
    field = layer.fields().lookupField('sup')
    nearest = None
    try:
        request = QgsFeatureRequest().setFilterRect(to_layer.transformBoundingBox(search))
        request.setSubsetOfAttributes([field])
        for feature in layer.getFeatures(request):
            code = str(feature[field])
            geometry = feature.geometry()
            if code not in ('1', '2') or geometry.isEmpty():
                continue
            if geometry.transform(to_outlet) != 0:
                continue
            distance = geometry.distance(point)
            if 0 <= distance <= radius:
                match = round(distance, 3), -int(code)
                nearest = match if nearest is None else min(nearest, match)
    except QgsCsException:
        return None
    return -nearest[1] if nearest is not None else None
