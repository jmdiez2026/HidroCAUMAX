"""Freeze a QGIS watershed in metres before handing its footprint to a worker."""
from dataclasses import dataclass
import math

from qgis.PyQt.QtGui import QTransform
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                       QgsGeometry, QgsProject, QgsUnitTypes, QgsVectorLayer, QgsWkbTypes)

from .boundary_layers import OWNER_PROPERTY, UPDATED_PROPERTY, KIND_PROPERTY

SATELLITE_OWNER = 'HidroCAUMAX/satellite_boundary'


@dataclass(frozen=True)
class StudyArea:
    boundary: str
    polygon: bytes
    wkt: str
    extent: tuple
    bounds: tuple
    buffer_m: int
    basin_km2: float
    total_km2: float
    basin_polygon: bytes

    def grid(self, resolution):
        """One pixel origin for both dates, aligned to multiples of the output step."""
        if not math.isfinite(resolution) or resolution <= 0:
            raise ValueError('Resolución de salida no válida.')
        xmin, ymin, xmax, ymax = self.extent
        x0, y0 = math.floor(xmin / resolution), math.ceil(ymax / resolution)
        width = math.ceil(xmax / resolution) - x0
        height = y0 - math.floor(ymin / resolution)
        if width * height > 12_000_000 or max(width, height) > 8192:
            raise ValueError('La malla es demasiado grande. Aumenta el tamaño de píxel o reduce el buffer.')
        return dict(width=width, height=height, wkt=self.wkt,
                    gt=(x0 * resolution, resolution, 0., y0 * resolution, 0., -resolution))

    def outline(self, grid):
        return image_outline(self.basin_polygon, grid)


def image_outline(basin_polygon, grid):
    """Map every ring to the unit image, including the grid's alignment margins."""
    geometry = QgsGeometry()
    geometry.fromWkb(basin_polygon)
    x0, dx, _, y0, _, dy = grid['gt']
    sx, sy = 1 / (dx * grid['width']), 1 / (dy * grid['height'])
    transform = QTransform(sx, 0., 0., sy, -x0 * sx, -y0 * sy)
    return transform.map(geometry.constGet().asQPainterPath())


def boundaries(project, active=None):
    """Prefer a current, visible HidroCAUMAX outline over an older hidden one."""
    rows = []
    for node in project.layerTreeRoot().findLayers():
        layer = node.layer()
        if (not isinstance(layer, QgsVectorLayer) or not layer.isValid()
                or layer.geometryType() != QgsWkbTypes.PolygonGeometry):
            continue
        managed = bool(layer.customProperty(OWNER_PROPERTY))
        if not managed and 'divisoria' not in layer.name().casefold():
            continue
        try:
            stamp = int(layer.customProperty(UPDATED_PROPERTY, 0))
        except (ValueError, TypeError):
            stamp = 0
        smooth = layer.customProperty(KIND_PROPERTY) == 'suavizada'
        rank = (managed, node.isVisible(), layer == active, stamp, not smooth)
        rows.append((rank, layer))
    return [layer for _, layer in sorted(rows, key=lambda pair: pair[0], reverse=True)]


def _transform(geometry, source, target, project):
    result = QgsGeometry(geometry)
    try:
        if result.transform(QgsCoordinateTransform(source, target, project)) != 0:
            raise ValueError('No se pudo transformar la divisoria.')
    except QgsCsException as error:
        raise ValueError('No se pudo transformar la divisoria a la malla de trabajo.') from error
    return result


def freeze_area(layer, buffer_m, project=None):
    """Use the actual outline, including holes. Never measure kilometres in degrees."""
    project = project or QgsProject.instance()
    if not layer or not layer.isValid() or not layer.crs().isValid():
        raise ValueError('Selecciona una divisoria con un sistema de coordenadas válido.')
    if not isinstance(buffer_m, int) or not 0 <= buffer_m <= 50000:
        raise ValueError('El buffer debe estar entre 0 y 50 km.')
    selected = layer.selectedFeatureCount() if not layer.customProperty(OWNER_PROPERTY) else 0
    iterator = layer.getSelectedFeatures() if selected else layer.getFeatures()
    shapes = []
    for feature in iterator:
        if len(shapes) >= 500:
            raise ValueError('Selecciona solo las entidades de la divisoria que quieres consultar.')
        if feature.hasGeometry():
            shapes.append(feature.geometry())
    if not shapes:
        raise ValueError('La divisoria está vacía.')
    polygon = QgsGeometry.unaryUnion(shapes) if len(shapes) > 1 else shapes[0]
    if (polygon.isEmpty() or polygon.type() != QgsWkbTypes.PolygonGeometry
            or not polygon.isGeosValid() or polygon.area() <= 0):
        raise ValueError('La divisoria debe ser un polígono válido con superficie positiva.')
    wgs = QgsCoordinateReferenceSystem('EPSG:4326')
    metric = layer.crs()
    if metric.mapUnits() != QgsUnitTypes.DistanceMeters or metric.authid() == 'EPSG:3857':
        centre = _transform(polygon.centroid(), metric, wgs, project).asPoint()
        zone = max(1, min(60, math.floor((centre.x() + 180.) / 6) + 1))
        metric = QgsCoordinateReferenceSystem.fromEpsgId((32600 if centre.y() >= 0 else 32700) + zone)
        polygon = _transform(polygon, layer.crs(), metric, project)
    study = polygon.buffer(buffer_m, 16) if buffer_m else polygon
    if study.isEmpty() or study.area() <= 0:
        raise ValueError('No se pudo construir la franja de la cuenca.')
    box = study.boundingBox()
    if max(box.width(), box.height()) > 300000:
        raise ValueError('La zona abarca más de 300 km. Selecciona una cuenca o reduce el buffer.')
    world = _transform(study, metric, wgs, project).boundingBox()

    def coords(rect):
        return rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()

    bounds = coords(world)
    if not (-180 <= bounds[0] < bounds[2] <= 180 and -90 <= bounds[1] < bounds[3] <= 90):
        raise ValueError('La divisoria queda fuera del ámbito de consulta.')
    return StudyArea(str(layer.customProperty(OWNER_PROPERTY) or layer.id()), bytes(study.asWkb()),
                     metric.toWkt(), coords(box), bounds, buffer_m,
                     polygon.area() / 1e6, study.area() / 1e6, bytes(polygon.asWkb()))
