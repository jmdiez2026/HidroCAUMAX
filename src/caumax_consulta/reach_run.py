"""Prepare a downstream reach in the worker, without touching QGIS layers."""
from math import ceil, dist, hypot, isfinite
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal, ogr, osr

from .reach_dem import prepare_dem
from .reach_terrain import (Section, _sample_elevations, cross_sections,
                            crossing_sections, path_length, route_downstream)
from .reach_unsteady import solve_unsteady


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Preparación del tramo cancelada.')


def _utm():
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(25830)
    return crs


def _sector(start, length, end, margin):
    """Reserve upstream contributing terrain and room for bends and snapping."""
    x, y = start
    if end is None:
        corners = [(x-length, y-length), (x+length, y+length)]
        pad = max(250., margin+50.)
    else:
        corners = [start, end]
        pad = max(250., dist(start, end)/4 + margin+50.)
    # D8 keeps several arrays and the directed graph alive at once.
    dx, dy = (abs(a-b)+2*pad for a, b in zip(*corners))
    if (dx/5+2)*(dy/5+2) > 16_000_000:
        raise ValueError('El sector D8 superaría los 16 millones de celdas. Acorte el tramo, '
                         'marque el punto final o seleccione una red de drenaje existente.')
    return corners, pad


def _network(filename, cancelled):
    dataset = ogr.Open(str(filename))
    layer = dataset.GetLayer(0) if dataset else None
    try:
        if layer is None or not layer.GetSpatialRef() or not layer.GetSpatialRef().IsSame(_utm()):
            raise ValueError('No se puede leer la red de drenaje D8 en EPSG:25830.')
        for feature in layer:
            _check(cancelled)
            line = feature.GetGeometryRef()
            if line and not line.IsEmpty():
                yield line.GetPoints()
    finally:
        line = feature = layer = dataset = None


def _publish(work, files):
    """Keep earlier runs intact, also if publication fails halfway through."""
    created = []
    try:
        for file in files:
            if os.name == 'nt':
                os.rename(work/file.name, file)
            else:
                os.link(work/file.name, file)
            created.append(file)
    except OSError:
        for file in created:
            file.unlink(missing_ok=True)
        raise


def _write_lines(filename, fields, records, cancelled, xyz=False):
    kind = ogr.wkbLineString25D if xyz else ogr.wkbLineString
    ds = ogr.GetDriverByName('GPKG').CreateDataSource(str(filename))
    if ds is None:
        raise OSError(f'No se puede crear {filename.name}.')
    layer = feature = None
    try:
        layer = ds.CreateLayer(filename.stem, _utm(), kind)
        if layer is None:
            raise OSError(f'No se puede crear la capa {filename.stem}.')
        for field in fields:
            if layer.CreateField(ogr.FieldDefn(field, ogr.OFTReal)):
                raise OSError(f'No se puede crear el campo {field}.')
        for points, attributes in records:
            _check(cancelled)
            line = ogr.Geometry(kind)
            for point in points:
                if xyz:
                    line.AddPoint(*point)
                else:
                    line.AddPoint_2D(*point)
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetGeometry(line)
            for i, value in enumerate(attributes):
                feature.SetField(i, float(value))
            if layer.CreateFeature(feature):
                raise OSError(f'No se puede guardar una línea de {filename.stem}.')
        if layer.SyncToDisk():
            raise OSError(f'No se puede completar la escritura de {filename.name}.')
    finally:
        feature = layer = ds = None


def _cuts(sections):
    for i, section in enumerate(sections):
        coords = [(x, y, z) for (x, y), (_, z) in zip(section.coords, section.points)]
        yield coords, (i, section.station, section.points[-1][0])


def _adjust(sections, pairs, dem, cancelled):
    """Parallel cuts within each crossing group, preserving stations and width.

    Only accept a chord which follows the local flow direction throughout the
    group, with at most a 45° change to any transverse. Sample real elevations
    on the replacement cuts. Reject switchbacks and any new intersections.
    """
    groups = []
    for first, last in sorted(pairs):
        if groups and first <= groups[-1][1]:
            groups[-1][1] = max(last, groups[-1][1])
        else:
            groups.append([first, last])
    fixed = sections.copy()
    ds = gdal.Open(str(dem))
    try:
        for first, last in groups:
            centers = np.array([s.center for s in sections[first:last+1]])
            vector = centers[-1]-centers[0]
            size = hypot(*vector)
            if size < 1.e-6 or np.any(np.diff(centers, axis=0) @ vector <= 0):
                return None
            right = np.array([vector[1], -vector[0]]) / size
            for i in range(first, last+1):
                _check(cancelled)
                s = sections[i]
                width = s.points[-1][0]
                old = np.subtract(s.coords[-1], s.coords[0]) / width
                if old @ right < 2**-.5 - 1.e-8:
                    return None
                offsets = np.array([p[0] for p in s.points])
                xy = np.array(s.center) + (offsets-width/2)[:, None]*right
                z = _sample_elevations(ds.GetRasterBand(1), ds.GetGeoTransform(), xy, s.station)
                fixed[i] = Section(s.station, s.center, tuple(zip(offsets.tolist(), z.tolist())),
                                   tuple(map(tuple, xy.tolist())))
    finally:
        ds = None
    return None if crossing_sections(fixed) else fixed


def prepare_reach(source, lines, length, end, width, spacing, manning, dem, folder,
                  cancelled=lambda:False, progress=lambda _:None):
    """Lengths in metres, coordinates in EPSG:25830, interval means in m³/s.

    A peak alone opens the permanent-flow tool. With interval discharge the
    unsteady solver runs here. Only complete outputs survive in the new folder.
    """
    _check(cancelled)
    if (length is None) == (end is None):
        raise ValueError('Indique una longitud fluvial o un punto final, solo uno de los dos.')
    if not all(isfinite(v) and v > 0 for v in (width, spacing, manning, source.peak)):
        raise ValueError('Revise el ancho, la separación, la rugosidad de Manning y el caudal punta.')
    if not all(isfinite(v) for v in source.outlet):
        raise ValueError('Revise las coordenadas del cierre.')
    if length is not None and (not isfinite(length) or length <= 0):
        raise ValueError('La longitud fluvial debe ser positiva y finita.')
    if end is not None and (not all(isfinite(v) for v in end) or not dist(source.outlet, end)):
        raise ValueError('Indique un punto final válido distinto del cierre.')
    if dem is not None and not dem:
        raise ValueError('Seleccione las hojas locales de MDT de 5 m.')
    unsteady = source.inflow is not None
    if unsteady and (source.dt is None or not isfinite(source.dt) or source.dt <= 0
                     or len(source.inflow) == 0 or not all(isfinite(q) and q >= 0 for q in source.inflow)):
        raise ValueError('Revise el hidrograma de entrada y su paso de tiempo.')
    folder = Path(folder)
    terrain, axis, cuts = (folder/name for name in ('mdt05.tif', 'eje.gpkg', 'secciones.gpkg'))
    for file in (terrain, axis, cuts):
        if file.exists() or file.is_symlink():
            raise FileExistsError(f'Ya existe el archivo {file}.')
    warnings = []
    margin = width/2+10
    progress(0)
    # Share a progress scale between the optional D8 phase, clipping and solver.
    limit = 45 if unsteady else 100
    def stage(a, b):
        return lambda p: progress(limit*(a+(b-a)*p/100))

    with TemporaryDirectory(prefix='.tramo_', dir=folder) as tmp:
        work = Path(tmp)
        automatic = lines is None
        if automatic:
            corners, pad = _sector(source.outlet, length, end, margin)
            from .hydraulics.drainage import generate
            sector = prepare_dem(corners, pad, work/'sector.tif', dem, cancelled, stage(0, .35))
            network = generate(str(sector), str(work), cancelled, stage(.35, .65))
            lines = _network(network, cancelled)
            dem = [sector]
        _check(cancelled)
        path = route_downstream(lines, source.outlet, length, end)
        total = path_length(path)
        if total > 100*spacing+1.e-8:
            raise ValueError(f'Se superan los 100 intervalos. Use una separación de al menos {ceil(total/100)} m.')
        for label, point, snapped in (('de cierre', source.outlet, path[0]), ('final', end, path[-1])):
            if point is not None and dist(point, snapped) > 5.:
                warnings.append(f'El punto {label} se ajustó {dist(point, snapped):.1f} m a la red. '
                                'Compruebe el cauce seleccionado.')
        clipped = prepare_dem(path, margin, work/terrain.name, dem, cancelled,
                              stage(.65 if automatic else 0, .84))
        sections = cross_sections(path, clipped, spacing, width, cancelled)
        pairs = crossing_sections(sections)
        if pairs:
            detail = ', '.join(f'ST{i}–ST{j}' for i, j in pairs[:4])
            if len(pairs) > 4:
                detail += f' y otros {len(pairs)-4} pares'
            if unsteady:
                sections = _adjust(sections, pairs, clipped, cancelled)
                if sections is None:
                    raise ValueError(f'Se cruzan las secciones {detail}. Reduzca el ancho o revise el eje.')
                warnings.append(f'Se reorientaron y remuestrearon las secciones por cruces en {detail}. '
                                'Revise los cortes o reduzca el ancho.')
            else:
                warnings.append(f'Se cruzan las secciones {detail}. Revise los cortes y reduzca el ancho '
                                'antes de interpretar los resultados.')
        progress(.92*limit)
        _write_lines(work/axis.name, ('long_m', 'qp_m3s'), [(path, (total, source.peak))], cancelled)
        _write_lines(work/cuts.name, ('st', 'dist_m', 'ancho_m'), _cuts(sections), cancelled, xyz=True)
        result = None
        if unsteady:
            result = solve_unsteady([s.station for s in sections], [s.points for s in sections],
                                    source.inflow, source.dt, manning, cancelled,
                                    lambda p: progress(limit+(99-limit)*p/100))
        _check(cancelled)
        _publish(work, (terrain, axis, cuts))
    progress(100)
    return dict(dem=terrain, axis=axis, cuts=cuts, sections=sections, path=path, result=result,
                source=source, width=width, manning=manning, warnings=warnings)
