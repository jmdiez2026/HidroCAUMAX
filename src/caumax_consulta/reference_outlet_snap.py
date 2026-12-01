"""Suggest a 25 m outlet near the reference course using the active D8 grid."""
import math

from osgeo import osr
from qgis.core import QgsGeometry, QgsPointXY

from . import basin
from .dem_hydrology import (_flow_accumulation, _positive_finite, _preflight_analysis,
                            _require_accumulation_memory)
from .grid import cell_at_point
from .refinement_snap import NEAREST_CHAIN_SELECTION_POLICY, _geometry, select_reference_outlet


def propose_reference_course_outlet(context, x, y, cancelled=lambda: False):
    """Return a cell centre on the reference-compatible chain without applying it."""
    basin._check_cancel(cancelled)
    if not context.get('enable_reference_course_snap'):
        raise ValueError('El ajuste al cauce de referencia no está disponible.')
    radius = _positive_finite(context['search_radius_m'], 'El radio del ajuste al cauce')
    directions_path = context['directions_path']
    reference = {
        'geometry_wkb': bytes.fromhex(context['reference_geometry_wkb_hex']),
        'main_course_wkb': bytes.fromhex(context['reference_course_wkb_hex']),
        'crs_wkt': context['reference_crs_wkt'],
        'selection_policy': NEAREST_CHAIN_SELECTION_POLICY,
    }

    directions = band = None
    try:
        directions = basin._open_raster(directions_path, 'direcciones del ajuste al cauce')
        transform = basin._geotransform(directions, 'direcciones del ajuste al cauce')
        if not (math.isclose(transform[1], 25., abs_tol=1e-7)
                and math.isclose(transform[5], -25., abs_tol=1e-7)):
            raise ValueError('El ajuste al cauce necesita la malla activa de 25 × 25 m.')
        source = osr.SpatialReference()
        if source.ImportFromWkt(reference['crs_wkt']) != 0:
            raise ValueError('El curso de referencia no tiene un CRS válido.')
        source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        target = basin._spatial_reference(directions, 'direcciones del ajuste al cauce')
        course = _geometry(reference['main_course_wkb'], source, target, 'el curso original')
        line = QgsGeometry()
        line.fromWkb(bytes(course.ExportToWkb()))
        if line.isEmpty():
            raise ValueError('El curso de referencia está vacío.')
        position = QgsGeometry.fromPointXY(QgsPointXY(x, y))
        closest = line.nearestPoint(position)
        if closest.isEmpty():
            raise ValueError('No se pudo proyectar el cierre sobre el curso de referencia.')
        projected = closest.asPoint()
        if math.hypot(projected.x() - x, projected.y() - y) > radius:
            raise ValueError('El punto propuesto queda fuera del radio del curso de referencia.')
        _require_accumulation_memory(directions.RasterXSize * directions.RasterYSize, 32)
        band = directions.GetRasterBand(1)
        counts = _flow_accumulation(band, cancelled)
    finally:
        band = directions = None

    # Keep the valid picked cell as the search anchor. The projection can fall
    # on a cell edge or on NoData. Rank the proven chain by proximity to it.
    _, proof = select_reference_outlet(
        directions_path, counts, x, y, radius, reference, cancelled,
        reference_area_m2=context['reference_area_m2'])
    area = transform[1] * -transform[5]
    reference_count = round(proof['reference_raster_area_m2'] / area)
    candidates = []
    for row, col, _, count, overlap in proof['candidate_chain_cells']:
        if count <= 1 or 2 * overlap <= max(reference_count, count):
            continue
        cx = transform[0] + (col + .5) * transform[1]
        cy = transform[3] + (row + .5) * transform[5]
        distance = math.hypot(cx - projected.x(), cy - projected.y())
        if distance <= radius:
            candidates.append((distance, count, cx, cy))
    if not candidates:
        raise ValueError('No se encontró una celda aportante cerca del tramo de referencia.')
    nearest = min(item[0] for item in candidates)
    tolerance = transform[1] * 1e-7
    _, expected_count, cx, cy = min(
        (item for item in candidates if item[0] <= nearest + tolerance),
        key=lambda item: (item[1], item[2], item[3]))
    cell = cell_at_point(cx, cy, *proof['reference_grid_bounds'], *proof['reference_grid_size'])
    count, _, touches_boundary, _ = _preflight_analysis(directions_path, cell, cancelled)
    if count != expected_count:
        raise ValueError('La acumulación D8 cambió durante la comprobación del cierre.')
    # A border contact remains visible as a warning in the preview. The
    # existing apply path can try larger coverage, but cannot publish it as is.
    distance_to_course = line.distance(QgsGeometry.fromPointXY(QgsPointXY(cx, cy)))
    return dict(x=cx, y=cy, reference_distance_m=distance_to_course,
                requires_larger_coverage=touches_boundary)
