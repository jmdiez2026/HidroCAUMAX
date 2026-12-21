"""Prepare read-only P₀ inputs from a satellite outline when no basin is open."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from . import clc2000, dem_provider, po_soil
from .basin_hydrology import _basin, _check


_STEP = 25.


def snapshot_sources():
    """Resolve the same local sources as basin analysis on the QGIS thread."""
    from qgis.core import QgsProject, QgsSettings
    from .clc2000_controller import _CNIG_ARCHIVE, _LOCAL_SOURCE_SETTING, _find_cnig_archive
    from .map_services import soil_reference_path

    hysogs = soil_reference_path(QgsProject.instance(), 'groups')
    local = QgsSettings().value(_LOCAL_SOURCE_SETTING, '', type=str)
    if not local or not Path(local).is_file():
        local = _find_cnig_archive()
    return SimpleNamespace(hysogs=hysogs, clc_path=local,
                           cnig_archive=bool(local and Path(local).name.upper() == _CNIG_ARCHIVE))


def _land_cover(analysis, sources, cancelled):
    # A configured clip may belong to a different study. Retry the public
    # inventory without changing the user's CLC settings in that case.
    for path in ([sources.clc_path, None] if sources.clc_path else [None]):
        _check(cancelled)
        try:
            crop = clc2000.clip_basin(analysis.geometry_wkb, analysis.crs_wkt,
                                      source_path=path, refine=True, cancelled=cancelled,
                                      cnig_archive=bool(path and sources.cnig_archive))
        except InterruptedError:
            raise
        except (OSError, RuntimeError, ValueError):
            if path:
                continue
            raise
        if crop.features and crop.uncovered_km2 <= max(1e-6, crop.area_km2 * 1e-6):
            return crop
    raise ValueError('El recorte CLC2000 no cubre toda la divisoria.')


def prepare_basin(area, sources, *, cancelled, progress):
    """Build the input context in a worker. Its lifetime owns the MDT25."""
    _check(cancelled)
    if not sources.hysogs or not Path(sources.hysogs).is_file():
        raise ValueError('No se encuentra el ráster HYSOGs para el cálculo automático de P₀.')
    analysis = SimpleNamespace(geometry_wkb=area.basin_polygon, crs_wkt=area.wkt,
                               area_m2=area.basin_km2 * 1e6, cell_width=_STEP, cell_height=_STEP)
    basin, _, _ = _basin(analysis)
    # Give the 3×3 slope calculation one cell on each side. The satellite
    # image buffer is unrelated to this grid and must not enter the P₀ mean.
    left, right, bottom, top = basin.GetEnvelope()
    bounds = (left - _STEP, bottom - _STEP, right + _STEP, top + _STEP)
    bounds, width, height = dem_provider._aligned_grid(bounds, _STEP)
    # Apply the same limits as StudyArea.grid before contacting any service.
    if width * height > 12_000_000 or max(width, height) > 8192:
        raise ValueError('La extensión es demasiado grande para descargar el MDT25 automáticamente. '
                         'Abre o vincula la cuenca para usar su MDT.')

    directory = TemporaryDirectory(prefix='hc-satellite-po-')
    stage = 'el MDT25 del IGN'
    try:
        options = dem_provider.discover_resolutions(
            bounds, area.wkt, cancelled=cancelled, progress=lambda v: progress(v * .1),
            resolutions=(_STEP,))
        _check(cancelled)
        if not options or not options[0].available:
            raise ValueError(options[0].status if options else 'No hay cobertura para esta zona.')
        dem = dem_provider.download_dem(
            options[0], bounds, area.wkt, Path(directory.name) / 'mdt25.tif',
            cancelled=cancelled, progress=lambda v: progress(10 + v * .55))
        stage = 'el recorte CLC2000'
        crop = _land_cover(analysis, sources, cancelled)
        _check(cancelled)
        progress(100)
        return SimpleNamespace(analysis=analysis, clc=crop, dem=dem, directory=directory,
                               choice=po_soil.normalise_choice(), overrides={},
                               sources=dict(hysogs=sources.hysogs, igme=None))
    except Exception as error:
        directory.cleanup()
        if isinstance(error, InterruptedError):
            raise
        _check(cancelled)
        raise ValueError(f'No se pudo obtener {stage}. {error}') from error
