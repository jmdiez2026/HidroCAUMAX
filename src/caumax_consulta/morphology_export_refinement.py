"""Rebuild one free-basin export without switching the project's active grid."""
from dataclasses import dataclass
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from .basin import _check_cancel
from .basin_morphology import calculate, Morphology
from .dem_provider import _reference
from .free_basin_products import delineate
from .morphology_buffer import clip_terrain, covers_buffer
from .morphology_display_terrain import prepare_display_terrain
from .morphology_geomorphons import calculate_forms, GEOMORPHONS
from .morphology_relief import Terrain
from .pfafstetter import MODE, Official
from .pfafstetter_data import classify
from .supervised_outlet import validate_basin
from .terrain import Analysis


@dataclass(frozen=True)
class RefinedExport:
    analysis: Analysis
    data: Morphology
    terrain: Terrain


def _same_grid(analysis, step):
    return all(math.isclose(float(size), step, abs_tol=1e-6, rel_tol=0.)
               for size in (analysis.cell_width, analysis.cell_height))


def _verify(reference, candidate, step):
    try:
        if not _same_grid(candidate, step):
            raise ValueError('La malla no corresponde a la resolución elegida.')
        if candidate.touches_boundary:
            raise ValueError('La divisoria toca el borde del MDT.')
        if not _reference(reference.crs_wkt, metric=True).IsSame(_reference(candidate.crs_wkt, metric=True)):
            raise ValueError('El sistema de coordenadas no coincide con la cuenca activa.')
        validate_basin(candidate, reference.area_m2, reference, verify_coarse=True)
    except (ValueError, RuntimeError) as error:
        raise ValueError(f'No se pudo confirmar la misma cuenca a {step} m. {error} '
                         f'Revisa el cierre a {step} m en Análisis de cuenca antes de exportar.') from error


def _source(analysis, query, step, existing, directory, cancelled, publish):
    if _same_grid(analysis, step):
        return analysis, query.dem_path, query.directions_path
    if existing is not None:
        cached = existing['query']
        if all(path and Path(path).is_file() for path in (cached.dem_path, cached.directions_path)):
            candidate = existing['analysis']
            _verify(analysis, candidate, step)
            return candidate, cached.dem_path, cached.directions_path
    # Keep the approved point. Never pick another channel silently during export.
    result = delineate(analysis.selected_x, analysis.selected_y, directory, cancelled,
                       lambda text, percent: publish(text, .60 * percent),
                       reference=analysis, step=float(step))
    _check_cancel(cancelled)
    _verify(analysis, result.analysis, step)
    return result.analysis, result.terrain.dem_path, result.terrain.directions_path


def refine_export(analysis, query, resolution, mode, widths, drainage_threshold, buffer_m,
                  cancelled, publish, *, existing=None, wide=False, outlet_adjusted=True):
    """Return in-memory export data and release any private DEM and D8 files."""
    if resolution not in (25, 5):
        raise ValueError('Elige 25 o 5 m para recalcular la cuenca de exportación.')
    step = int(resolution)
    _check_cancel(cancelled)
    publish(f'Preparando la cuenca de exportación a {step} m…', 0)
    with TemporaryDirectory(prefix='hidrocaumax-export-') as folder:
        target, dem, directions = _source(analysis, query, step, existing, Path(folder), cancelled, publish)
        _check_cancel(cancelled)
        data = calculate(target, dem, directions, drainage_threshold, cancelled,
                         lambda p: publish(f'Calculando la morfología a {step} m…', 60 + .20 * p),
                         widths=widths, with_thresholds=True, outlet_adjusted=outlet_adjusted)
        _check_cancel(cancelled)
        if mode == GEOMORPHONS:
            publish('Calculando las formas del relieve…', 81)
            data.geomorphons = calculate_forms(target, dem, directions, cancelled)
        elif mode == MODE:
            publish('Recortando los tramos y subcuencas del MITECO…', 81)
            rows = classify(target, cancelled)
            if not rows:
                raise ValueError('No hay tramos ni subcuencas Pfafstetter en la divisoria de exportación.')
            data.official = Official(rows=rows)
        _check_cancel(cancelled)
        terrain = data.terrain
        if not covers_buffer(terrain, target.geometry_wkb, buffer_m):
            terrain = prepare_display_terrain(target, step, cancelled,
                lambda text, p: publish(text, 85 + .14 * p), dem_paths=(dem,), buffer_m=buffer_m).terrain
        if not wide:
            terrain = clip_terrain(terrain, target.geometry_wkb, buffer_m, target.crs_wkt)
        _check_cancel(cancelled)
    publish('Cuenca de exportación preparada.', 100)
    return RefinedExport(target, data, terrain)
