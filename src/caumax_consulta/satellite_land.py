"""Local land-cover and soil context for a frozen satellite study area."""
from itertools import islice
import math
from pathlib import Path
from types import SimpleNamespace

from qgis.core import QgsSettings

from .basin_hydrology import _reference
from .clc2000 import CLC_NAMES, clip_basin, summarize_clip
from .clc2000_controller import _LOCAL_SOURCE_SETTING, _find_cnig_archive
from .map_services import HYSOGS_GROUPS, HYSOGS_SERVICE, _HYSOGS_SETTING
from .soil_basin import summarize_hysogs
from .storage_layout import results_directory


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Consulta del contexto de la cuenca cancelada.')


def _local(path, extensions):
    if not path or str(path).startswith(('\\', '//', '/vsi')) or '://' in str(path):
        return False
    file = Path(path)
    return file.is_absolute() and file.suffix.lower() in extensions and file.is_file()


def _cover_sources(clc):
    if clc is not None:
        yield clc
    # Never call clip_basin with a missing path: that would start a web query.
    configured = QgsSettings().value(_LOCAL_SOURCE_SETTING, '', type=str)
    if _local(configured, ('.gpkg', '.shp', '.zip')):
        yield Path(configured)
    archive = _find_cnig_archive()
    if archive and archive != configured and _local(archive, ('.zip',)):
        yield Path(archive)
    # Only the plugin's own basin clips, never its exterior buffer layers.
    folder = results_directory('CLC2000Recortes')
    yield from islice(folder.glob('CLC2000_basin_*.gpkg'), 8)


def _soil_files():
    configured = QgsSettings().value(_HYSOGS_SETTING, '', type=str)
    if _local(configured, ('.tif', '.tiff')):
        yield Path(configured)
    if _local(HYSOGS_SERVICE.path, ('.tif', '.tiff')) and HYSOGS_SERVICE.path != Path(configured or ''):
        yield HYSOGS_SERVICE.path


def _dominant(rows):
    """Keep percentages relative to the whole basin. Omit gaps and ties."""
    ranked = sorted(rows, key=lambda row: row[1], reverse=True)
    if not math.isclose(math.fsum(pct for _, pct in ranked), 100., rel_tol=1e-6):
        return None
    name, pct = ranked[0]
    if len(ranked) > 1 and math.isclose(pct, ranked[1][1], abs_tol=1e-8):
        return None
    return name, min(100., float(pct))


def _cover(area, source, cancelled):
    if isinstance(source, Path):
        summary = clip_basin(area.basin_polygon, area.wkt, source_path=source, cancelled=cancelled)
    else:
        # A previous analysis may concern a different watershed. Re-intersect
        # its frozen polygons instead of trusting a matching area or name.
        if not _reference(area.wkt, 'La cuenca').IsSame(_reference(source.crs_wkt, 'CLC2000')):
            return None
        summary = summarize_clip(source.features, area.basin_polygon, area.wkt, cancelled=cancelled)
    return _dominant((CLC_NAMES[r.code], r.percent) for r in summary.rows if r.code in CLC_NAMES)


def _soil(area, source, cancelled):
    analysis = SimpleNamespace(geometry_wkb=area.basin_polygon, crs_wkt=area.wkt,
                               area_m2=area.basin_km2 * 1e6)
    summary = summarize_hysogs(analysis, source, cancelled=cancelled)
    return _dominant((HYSOGS_GROUPS[r.code], r.percent) for r in summary.classes)


def land_context(area, cancelled=lambda: False, *, clc=None):
    """Read local sources only. Optional clc is a CLCCrop, never a QGIS layer."""
    result = {}
    for kind, sources, measure in (('cover', _cover_sources(clc), _cover),
                                   ('soil', _soil_files(), _soil)):
        _check(cancelled)
        try:
            for source in sources:
                _check(cancelled)
                try:
                    match = measure(area, source, cancelled)
                except InterruptedError:
                    raise
                except (OSError, RuntimeError, ValueError):
                    continue
                if match:
                    result[kind], result[kind + '_pct'] = match
                    break
        except InterruptedError:
            raise
        except (OSError, RuntimeError, ValueError):
            # Context is optional. A missing inventory must not cancel an image.
            continue
    _check(cancelled)
    return result
