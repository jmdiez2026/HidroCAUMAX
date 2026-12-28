"""Persist the clicked catchment and a local drainage network from the same D8 grid."""
from dataclasses import dataclass, replace
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal, ogr, osr

from .basin import DIRECTIONS, _open_raster, _read
from .dem_hydrology import _accumulation, _check
from .continuous_d8_outlet import OutletSuggestion, nearby_outlet
from .drainage_threshold import recommended_threshold
from .grid import cell_at_point


@dataclass(frozen=True)
class Watershed:
    terrain: object
    path: Path | None
    threshold_m2: float
    segments: int
    provider: str
    nearby_channel_distance: float | None = None
    outlet_suggestion: OutletSuggestion | None = None

    @property
    def analysis(self):
        return self.terrain.analysis


def _streams(data, counts, threshold, outlet, transform, cancelled):
    """Trace downstream between headwaters, junctions and the selected cell.

    The network includes the surroundings so users can see nearby channels
    even if they clicked a ridge. It never feeds back into the outlet choice.
    """
    rows, cols = counts.shape
    channels = counts >= threshold
    incoming = np.zeros(counts.shape, dtype=np.uint8)
    steps = {}
    for dc, dr, code in DIRECTIONS:
        _check(cancelled)
        steps[code] = -dc, -dr
        source = (slice(max(0, dr), min(rows, rows+dr)), slice(max(0, dc), min(cols, cols+dc)))
        receiver = (slice(max(0, -dr), min(rows, rows-dr)), slice(max(0, -dc), min(cols, cols-dc)))
        incoming[receiver] += channels[source] & (data[source] == code)
    incoming[outlet] = 2  # Split lines at the section even on an unbranched channel.
    for top in range(0, rows, 128):
        _check(cancelled)
        block = slice(top, top+128)
        starts = np.nonzero(channels[block] & (incoming[block] != 1))
        for r, c in zip(*starts):
            row, col = int(r)+top, int(c)
            line = ogr.Geometry(ogr.wkbLineString)
            while True:
                if line.GetPointCount() % 1024 == 0:
                    _check(cancelled)
                line.AddPoint_2D(transform[0]+(col+.5)*transform[1], transform[3]+(row+.5)*transform[5])
                if line.GetPointCount() > 1 and incoming[row, col] != 1:
                    break
                delta = steps.get(int(data[row, col]))
                if not delta:
                    break
                nr, nc = row+delta[1], col+delta[0]
                if not (0 <= nr < rows and 0 <= nc < cols and channels[nr, nc]):
                    break
                if counts[nr, nc] <= counts[row, col]:
                    raise ValueError('Las direcciones D8 no corresponden a su acumulación.')
                row, col = nr, nc
            if line.GetPointCount() > 1:
                yield line, int(counts[row, col])


def _layer(dataset, name, crs, kind, fields):
    layer = dataset.CreateLayer(name, crs, kind)
    if layer is None:
        raise ValueError('No se pudo crear la capa ' + name)
    for field in fields:
        if layer.CreateField(ogr.FieldDefn(field, ogr.OFTReal)) != ogr.OGRERR_NONE:
            raise ValueError('No se pudo crear el campo ' + field)
    return layer


def _feature(layer, geometry, *attributes):
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(geometry)
    for index, value in enumerate(attributes):
        feature.SetField(index, float(value))
    if layer.CreateFeature(feature) != ogr.OGRERR_NONE:
        raise ValueError('Error al guardar la capa ' + layer.GetName())


def _vectors(path, analysis, data, counts, threshold, outlet, transform, cancelled):
    crs = osr.SpatialReference(wkt=analysis.crs_wkt)
    dataset = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
    if dataset is None:
        raise ValueError('No se pudo crear el GeoPackage de la cuenca.')
    polygon = point = network = None
    try:
        polygon = _layer(dataset, 'divisoria', crs, ogr.wkbMultiPolygon,
                         ('area_m2', 'perim_m', 'celdas', 'mdt_m', 'x_clic', 'y_clic'))
        point = _layer(dataset, 'cierre', crs, ogr.wkbPoint, ('x_celda', 'y_celda', 'mdt_m'))
        network = _layer(dataset, 'red_d8', crs, ogr.wkbLineString, ('umbral_m2', 'area_fin_m2'))
        geom = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
        if geom is None or geom.IsEmpty() or not math.isclose(geom.GetArea(), analysis.area_m2, rel_tol=1e-6):
            raise ValueError('El polígono no reproduce el área de las celdas aportantes.')
        click = ogr.Geometry(ogr.wkbPoint)
        click.AddPoint_2D(analysis.selected_x, analysis.selected_y)
        dataset.StartTransaction()
        _feature(polygon, ogr.ForceToMultiPolygon(geom), analysis.area_m2, analysis.perimeter_m,
                 analysis.cell_count, analysis.cell_width, analysis.selected_x, analysis.selected_y)
        _feature(point, click, analysis.outlet_x, analysis.outlet_y, analysis.cell_width)
        cell = analysis.cell_width * analysis.cell_height
        segments = 0
        for line, count in _streams(data, counts, threshold, outlet, transform, cancelled):
            _feature(network, line, threshold * cell, count * cell)
            segments += 1
        _check(cancelled)
        if dataset.CommitTransaction() != ogr.OGRERR_NONE:
            raise ValueError('No se pudo guardar la cuenca y su red.')
        return segments
    finally:
        polygon = point = network = dataset = None


def delineate(x, y, directory, cancelled, publish, *, persist_vectors=True, **options):
    from .free_basin import build_free_basin
    terrain = build_free_basin(x, y, directory, cancelled,
        lambda text, p: publish(text, .8*p), standalone=True, **options)
    return build_layers(terrain, directory, cancelled, publish, persist_vectors=persist_vectors)


def export_grid(source, destination, cancelled=lambda: False, progress=lambda value: None):
    """Make an independent, atomic GeoTIFF copy. Never overwrite the source."""
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError('Elige un archivo distinto del original.')
    def update(fraction, *_):
        progress(fraction)
        return int(not cancelled())
    _check(cancelled)
    with TemporaryDirectory(dir=destination.parent) as temp:
        path = Path(temp)/'grid.tif'
        ds = gdal.Translate(str(path), str(source), format='GTiff', callback=update,
                            creationOptions=['TILED=YES','COMPRESS=DEFLATE','BIGTIFF=IF_SAFER'])
        _check(cancelled)
        if ds is None or ds.FlushCache() not in (None, gdal.CE_None):
            raise ValueError('No se pudo copiar la malla de la cuenca.')
        ds = None
        path.replace(destination)


def redelineate(result, x, y, directory, cancelled, publish, *, click_epsg=None, review_session=None,
                persist_vectors=True):
    """Reposition a closure using precisely the D8 and MDT shown in the picker."""
    from .dem_hydrology import _preflight_analysis, DemResult
    from .continuous_d8 import _reference, transform_point
    from .free_basin import INITIAL_RESOLUTION, _footprint, _near_edges
    from .outlet_errors import IncompleteD8Coverage
    from .terrain import analyze_basin
    _check(cancelled)
    old = result.terrain
    grid = _open_raster(old.directions_path, 'direcciones D8')
    geo = grid.GetGeoTransform()
    rows, cols = grid.RasterYSize, grid.RasterXSize
    grid_crs = osr.SpatialReference(wkt=grid.GetProjectionRef())
    if click_epsg is not None:
        x, y = transform_point(x, y, _reference(click_epsg), grid_crs)
    grid = None
    bounds = (geo[0], geo[3]+rows*geo[5], geo[0]+cols*geo[1], geo[3])

    original = x, y

    def restart():
        return delineate(*review_session.extended_point, directory, cancelled, publish,
                         step=geo[1], review_session=review_session, persist_vectors=persist_vectors)

    if review_session and review_session.extended_point:
        return restart()

    def extend(message):
        if geo[1] in (5., INITIAL_RESOLUTION):
            publish(f'Ampliando el MDT{geo[1]:g} para el nuevo cierre…', 0)
            xx, yy = transform_point(x, y, grid_crs, _reference(25830))
            if review_session is not None:
                # A different grid must be reviewed again, even at the same scale.
                review_session.extended_point = xx, yy
                review_session.chosen = None
                return restart()
            return delineate(xx, yy, directory, cancelled, publish, step=geo[1], persist_vectors=persist_vectors)
        raise ValueError(message + ' Desmarca «Conservar MDT» para delimitar primero a 25 m.')

    try:
        selected = cell_at_point(x, y, *bounds, cols, rows)
    except ValueError:
        return extend('Punto fuera de la malla activa.')
    if geo[1] in (5., INITIAL_RESOLUTION) and any(_near_edges((x, y, x, y), bounds, geo[1])):
        return extend('El cierre se aproxima al borde del MDT activo.')
    if review_session is not None:
        x, y = review_session.select(old.directions_path, selected, original, cancelled,
                                     lambda f: publish('Leyendo red D8…', 20*f))
        selected = cell_at_point(x, y, *bounds, cols, rows)
    publish('Comprobando el nuevo cierre en la red D8…', 0)
    try:
        count, window, boundary, memory = _preflight_analysis(
            old.directions_path, selected, cancelled, require_direction_halo=True)
    except IncompleteD8Coverage as exc:
        return extend(str(exc))
    if boundary:
        return extend('Esta cuenca llega al borde del MDT activo.')
    analysis = analyze_basin(old.directions_path, old.dem_path, x, y, cancelled=cancelled,
                             follow_d8_course=True,
                             progress=lambda n: publish('Calculando la nueva divisoria…',
                                                        min(50, 50*n/max(count,1))))
    if geo[1] in (5., INITIAL_RESOLUTION) and any(_near_edges(_footprint(analysis), bounds, geo[1])):
        return extend('La cuenca se aproxima al borde del MDT activo.')
    if analysis.touches_boundary or analysis.diagnostics.get('tri_excluded_cells', 0):
        return extend('Faltan cotas alrededor de la cuenca.')
    details = result.analysis.diagnostics.get('dem_hydrology', {})
    metadata = {k:details[k] for k in ('engine','engine_flags','conditioning','native_resolution',
                'output_resolution','mdt_source','elevation_source') if k in details}
    metadata.update(basin_cells=count, analysis_window_cells=window, raster_cells=cols*rows,
                    raster_boundary_touched=False, memory_feasibility=memory, cache_reused=True,
                    outlet_snapped_to_channel=False, outlet_reference_checked=False)
    analysis = replace(analysis, diagnostics=dict(analysis.diagnostics, dem_hydrology=metadata),
                       notes=(*analysis.notes, f'Cierre elegido sobre la red D8 activa. {result.provider}.'))
    if review_session is not None:
        from .supervised_outlet import validate_basin
        validate_basin(analysis)
        metadata['outlet_snapped_to_channel'] = True
        analysis = replace(analysis, diagnostics=dict(analysis.diagnostics, supervised_outlet={
            'original': list(original), 'chosen': [x,y], 'distance_m': math.dist(original, (x,y)),
            'previous_area_m2': 0}))
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # A previous project can own temporary files. Its dialog closes on success.
    dem, d8 = directory/'mdt.tif', directory/'d8.tif'
    export_grid(old.dem_path, dem, cancelled, lambda n: publish('Conservando el MDT…', 50+15*n))
    export_grid(old.directions_path, d8, cancelled, lambda n: publish('Conservando la malla D8…', 65+15*n))
    return build_layers(DemResult(analysis,str(d8),str(dem),metadata),directory,cancelled,publish,
                        persist_vectors=persist_vectors)


def _nearby_channel_distance(counts, click, x, y):
    """Flag an alternative visible on the MDT25 network without changing the outlet."""
    if click.width != 25 or click.height != 25:
        return None
    radius = 350
    n = math.ceil(radius / click.width)
    row, col = click.row, click.col
    top, left = max(0, row-n), max(0, col-n)
    cells = counts[top:row+n+1, left:col+n+1]
    threshold = max(25*int(counts[row, col]), math.ceil(5e6/(click.width*click.height)))
    rr, cc = np.nonzero(cells >= threshold)
    if rr.size:
        distance = float(np.hypot(click.x-x+(cc+left-col)*click.width,
                                  click.y-y-(rr+top-row)*click.height).min())
        if distance <= radius:
            return distance
    return None


def build_layers(terrain, directory, cancelled=lambda: False, publish=lambda text, value: None,
                 *, persist_vectors=True, destination=None):
    """Verify the cross-section independently with inclusive flow accumulation."""
    analysis = terrain.analysis
    if analysis.touches_boundary:
        raise ValueError('La cuenca toca el borde del MDT. La divisoria quedaría truncada.')
    _check(cancelled)
    counts, _, _ = _accumulation(terrain.directions_path, cancelled,
        lambda p: publish('Acumulando el flujo D8…', 80 + 14*p))
    ds = _open_raster(terrain.directions_path, 'direcciones D8')
    transform = ds.GetGeoTransform()
    rows, cols = counts.shape
    click = cell_at_point(analysis.selected_x, analysis.selected_y,
        transform[0], transform[3]+rows*transform[5], transform[0]+cols*transform[1], transform[3],
        cols, rows)
    outlet = click.row, click.col
    if (int(counts[outlet]) != analysis.cell_count
            or not math.isclose(click.x, analysis.outlet_x, abs_tol=1e-6, rel_tol=0)
            or not math.isclose(click.y, analysis.outlet_y, abs_tol=1e-6, rel_tol=0)):
        raise ValueError('La divisoria y la acumulación D8 no coinciden en la celda marcada.')
    data = _read(ds.GetRasterBand(1)) if persist_vectors else None
    ds = None
    cell = click.width * click.height
    # Keep an informative neighbourhood on small hillslopes without making
    # every cell a channel. This cartographic threshold never limits delineation.
    threshold = max(8, math.ceil(recommended_threshold(analysis.area_m2, cell) / cell),
                    math.ceil(counts.size / 6000))
    dem = _open_raster(terrain.dem_path, 'elevaciones')
    provider = dem.GetMetadataItem('MDT_PROVIDER') or 'MDT local'
    dem = None
    package, segments = None, 0
    if persist_vectors:
        publish('Guardando divisoria, cierre y red de drenaje…', 94)
        package = Path(destination) if destination is not None else Path(directory) / 'cuenca.gpkg'
        with TemporaryDirectory(dir=package.parent) as folder:
            temporary = Path(folder) / package.name
            segments = _vectors(temporary, analysis, data, counts, threshold, outlet, transform, cancelled)
            _check(cancelled)
            temporary.replace(package)
    publish('Cuenca hidrográfica calculada', 100)
    distance = _nearby_channel_distance(counts, click, analysis.selected_x, analysis.selected_y)
    suggestion = nearby_outlet(counts, transform, analysis.selected_x, analysis.selected_y)
    return Watershed(terrain, package, threshold * cell, segments, provider, distance, suggestion)
