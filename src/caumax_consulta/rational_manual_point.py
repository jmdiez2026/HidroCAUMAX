"""Study-circle and point queries of the configured Pd/I1Id and CEDEX Ccc rasters."""

import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from qgis.core import (QgsCoordinateTransform, QgsCsException, QgsGeometry,
                       QgsPointXY, QgsProject, QgsRasterLayer)

from .rational_manual import checked, period_number, rainfall_anchors


STUDY_RADIUS_M = 500.0


def study_polygon(point):
    """The displayed and sampled polygon share the same centre in EPSG:25830."""
    centre = QgsPointXY(point)
    if not all(math.isfinite(x) for x in (centre.x(), centre.y())):
        raise ValueError('El punto de estudio no tiene coordenadas válidas.')
    polygon = QgsGeometry.fromPointXY(centre).buffer(STUDY_RADIUS_M, 180)
    if polygon.isEmpty() or not polygon.isGeosValid():
        raise ValueError('No se pudo crear el círculo de estudio.')
    return polygon


def _coverage(record):
    if record.get('status') != 'partial':
        return ''
    fraction = f"{100 * record['valid_fraction']:.2f}".replace('.', ',')
    return f'\nCobertura parcial del círculo. El {fraction} % de su superficie tiene datos válidos.'


def _zone_mean(zone, source, key):
    """Use the same metric pixel intersections as in IC-5.2, including edge cells."""
    from .basin_hydrology import basin_raster_mean
    unit = 'mm' if key == 'pd' else 'ratio'
    record = basin_raster_mean(zone, source, physical_unit=unit)
    if record.get('mean_mm') is None:
        label = 'Pd' if key == 'pd' else 'I1/Id'
        raise ValueError(f'Sin datos válidos de {label} en el círculo de estudio. '
                         + ' '.join(record.get('notes', ())))
    return checked(key, record['mean_mm']), _coverage(record)


def _zone_climate(zone, period, scenario, horizon, *, cancelled=lambda: False):
    from .basin_hydrology import basin_raster_mean
    from .climate_cedex import factor_raster, resolve_complete_sources
    from .climate_coverage import resolve_operational_sources

    def statistics(sources, basis):
        # A rate may be negative. Interpolate the verified maps as positive
        # multipliers before taking their zonal mean, then return a percentage.
        with TemporaryDirectory(prefix='hidrocaumax-manual-') as folder:
            path = factor_raster(sources, Path(folder) / 'factor.tif', period=period,
                                 rcp=scenario, horizon=horizon, data_basis=basis, cancelled=cancelled)
            return basin_raster_mean(zone, path, physical_unit='ratio', cancelled=cancelled)

    official = resolve_complete_sources(scenario, horizon, period, cancelled=cancelled)
    record = statistics(official, 'official_mean_complete')
    provenance = 'CEDEX · media oficial'
    if record.get('mean_mm') is None:
        # Preserve the existing, explicitly identified extension for gaps in
        # official coverage. Never extrapolate below CEDEX's first T anchor.
        sources, metadata = resolve_operational_sources(scenario, horizon, period, cancelled=cancelled)
        record = statistics(sources, 'official_mean_spatial_extension')
        if record.get('mean_mm') is None:
            raise ValueError('Sin cobertura CEDEX en el círculo de estudio.')
        methods = ', '.join(metadata['spatial_methods'])
        provenance = f'CEDEX + extensión espacial estimada ({methods})'
    rate = 100. * (record['mean_mm'] - 1.)
    return rate, (f'{provenance} · {scenario} · {horizon} · T={period:g} años' + _coverage(record))


def query_zone(geometry, crs, period, scenario, horizon, *, project=None, dem_path='', keys=None,
               rainfall_means=None):
    """Sample the study polygon only. Its area must never become the catchment area."""
    from .basin_hydrology import source_paths
    from .basin_torrentiality import source_path

    project = project if project is not None else QgsProject.instance()
    query = {'source_kind': 'rational', 'dem_path': dem_path}
    zone = SimpleNamespace(geometry_wkb=bytes(geometry.asWkb()), crs_wkt=crs.toWkt(),
                           area_m2=geometry.area())

    def pd():
        paths = source_paths(query)['rainfall']
        anchors = rainfall_anchors(period)
        terms = []
        details = ['CEDEX · precipitación máxima diaria media en el círculo']
        if len(anchors) == 2:
            details.append('Interpolación lineal en ln(T) entre '
                           + ' y '.join(str(t) for t, _ in anchors) + ' años')
        for t, weight in anchors:
            path = paths[str(t)]
            value, coverage = _zone_mean(zone, path, 'pd')
            if rainfall_means is not None:
                rainfall_means[t] = value
            terms.append(value * weight)
            details.append(f'T={t} años · {path}' + coverage)
        return math.fsum(terms), '\n'.join(details)

    def ccc():
        if scenario is None:
            return 0., 'Sin cambio climático'
        return _zone_climate(zone, period_number(period), scenario, horizon)

    def torrentiality():
        path = source_path(query, project)
        value, coverage = _zone_mean(zone, path, 'torrentiality')
        return value, 'I1/Id · media en el círculo\n' + str(path) + coverage

    return _collect(keys, pd, ccc, torrentiality)


def _collect(keys, pd, ccc, torrentiality):
    """A missing source should never clear the other independently valid data."""
    requested = set(keys) if keys is not None else {'pd', 'ccc', 'torrentiality'}
    values, notes, errors = {}, {}, {}
    for key, getter in (('pd', pd), ('ccc', ccc), ('torrentiality', torrentiality)):
        if key not in requested:
            continue
        try:
            value, note = getter()
            values[key] = checked(key, value)
            notes[key] = note
        except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError,
                ArithmeticError, QgsCsException) as error:
            errors[key] = str(error)
    return values, notes, errors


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


def weighted_sample(sources, point, crs, project, key):
    values = [checked(key, sample_cell(path, point, crs, project)) * weight
              for path, weight in sources]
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

    def pd():
        paths = source_paths(query)['rainfall']
        anchors = rainfall_anchors(period)
        sources = [(paths[str(t)], weight) for t, weight in anchors]
        value = weighted_sample(sources, point, crs, project, 'pd')
        note = 'CEDEX · celda del punto · T=' + str(period)
        if len(anchors) == 2:
            note += ' · interpolación lineal en ln(T) entre ' + ' y '.join(str(t) for t, _ in anchors) + ' años'
        note += '\n' + '\n'.join(str(path) for path, _ in sources)
        return value, note

    def ccc():
        # The verified CEDEX range begins at T=10. Never extrapolate it.
        official = resolve_complete_sources(scenario, horizon, period)
        try:
            value = weighted_sample(official, point, crs, project, 'ccc')
            provenance = 'CEDEX · media oficial'
        except (ValueError, RuntimeError):
            sources, record = resolve_operational_sources(scenario, horizon, period)
            value = weighted_sample(sources, point, crs, project, 'ccc')
            provenance = 'CEDEX + extensión espacial estimada (' + ', '.join(record['spatial_methods']) + ')'
        return value, f'{provenance} · {scenario} · {horizon} · T={period:g} años · celda del punto'

    def torrentiality():
        path = source_path(query, project)
        return sample_cell(path, point, crs, project), 'I1/Id · celda del punto\n' + str(path)

    return _collect(keys, pd, ccc, torrentiality)
