"""Independent point queries of the configured Pd/I1Id and CEDEX Ccc rasters."""

import math
from pathlib import Path

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject, QgsRasterLayer)

from .rational_manual import checked, rainfall_anchors


def sample_cell(path, point, crs, project):
    """Return the single pixel at the exact study point, never a buffer mean."""
    path = str(path or '')
    if not path:
        raise ValueError('No se encuentra el ráster configurado.')
    layer = QgsRasterLayer(path, 'HidroCAUMAX · consulta puntual')
    if not layer.isValid() or not layer.crs().isValid():
        raise ValueError('Ráster no disponible o sin CRS: ' + Path(path).name)
    transformed = QgsPointXY(point)
    if crs != layer.crs():
        transformed = QgsCoordinateTransform(crs, layer.crs(), project).transform(transformed)
    value, valid = layer.dataProvider().sample(transformed, 1)
    if not valid or not math.isfinite(value):
        raise ValueError('Sin dato válido en el punto: ' + Path(path).name)
    return float(value)


def weighted_sample(sources, point, crs, project):
    values = [sample_cell(path, point, crs, project) * weight for path, weight in sources]
    return math.fsum(values)


def query_point(point, crs, period, scenario, horizon, *, project=None, dem_path='', keys=None):
    """Each field is independently resolved, with failures left blank.

    The point's 500 m graphic is not used as a sampling footprint. CEDEX's
    complete official mean rates are preferred; only an explicitly identified
    existing operational extension is used when a point has no official data.
    """
    from .basin_hydrology import source_paths
    from .basin_torrentiality import source_path
    from .climate_cedex import resolve_complete_sources
    from .climate_coverage import resolve_operational_sources

    project = project if project is not None else QgsProject.instance()
    query = {'source_kind': 'rational', 'dem_path': dem_path}
    requested = set(keys) if keys is not None else {'pd', 'ccc', 'torrentiality'}
    values, notes, errors = {}, {}, {}

    def store(key, getter):
        try:
            value, note = getter()
            values[key] = checked(key, value)
            notes[key] = note
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError, ArithmeticError) as error:
            errors[key] = str(error)

    def pd():
        paths = source_paths(query)['rainfall']
        anchors = rainfall_anchors(period)
        sources = [(paths[str(t)], weight) for t, weight in anchors]
        value = weighted_sample(sources, point, crs, project)
        # Negative sentinel values from any raster cannot be averaged away.
        for path, _ in sources:
            checked('pd', sample_cell(path, point, crs, project))
        note = 'CEDEX · celda del punto · T=' + str(period)
        if len(anchors) == 2:
            note += ' · interpolación lineal en ln(T) entre ' + ' y '.join(str(t) for t, _ in anchors) + ' años'
        note += '\n' + '\n'.join(str(path) for path, _ in sources)
        return value, note

    def ccc():
        # The verified CEDEX range begins at T=10. Never extrapolate it.
        official = resolve_complete_sources(scenario, horizon, period)
        try:
            value = weighted_sample(official, point, crs, project)
            for path, _ in official:
                checked('ccc', sample_cell(path, point, crs, project))
            provenance = 'CEDEX · media oficial'
        except (ValueError, RuntimeError):
            sources, record = resolve_operational_sources(scenario, horizon, period)
            value = weighted_sample(sources, point, crs, project)
            provenance = 'CEDEX + extensión espacial estimada (' + ', '.join(record['spatial_methods']) + ')'
        return value, f'{provenance} · {scenario} · {horizon} · T={period:g} años · celda del punto'

    def torrentiality():
        path = source_path(query, project)
        return sample_cell(path, point, crs, project), 'I1/Id · celda del punto\n' + str(path)

    for key, getter in (('pd', pd), ('ccc', ccc), ('torrentiality', torrentiality)):
        if key in requested:
            store(key, getter)
    return values, notes, errors
