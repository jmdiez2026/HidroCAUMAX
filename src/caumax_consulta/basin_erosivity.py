"""Rainfall erosivity on the active basin, retaining the source raster grid."""
from copy import deepcopy
import math
import os
from pathlib import Path, PureWindowsPath
import tempfile

from .basin_hydrology import basin_fingerprint, basin_raster_mean


R_UNITS = '10²·J·cm·m⁻²·h⁻¹ (media anual)'
R_BAND_UNIT = 'hJ cm m-2 h-1'
R_SOURCE_LABEL = 'MITECO · INES · Factor R'
R_BAND_UNITS = ('hj cm m-2 h-1', 'hj cm m^-2 h^-1',
                '10²·j·cm·m⁻²·h⁻¹', '10² j cm m-2 h-1',
                '10^2 j cm m^-2 h^-1')


def source_path(query, project):
    """Resolve an available local source without network I/O on the UI thread."""
    from .erosivity_source import source_path as find_source
    return find_source(query, project)


def erosivity_result(record):
    """Give the shared exact-area statistics their R-specific names and units."""
    result = deepcopy(record)
    if 'mean_mm' in result:
        result['mean'] = result.pop('mean_mm')
        stats = result.pop('statistics', None) or {}
        result.update(minimum=stats.get('min_mm'), maximum=stats.get('max_mm'),
                      stddev=stats.get('stddev_mm'))
        source = result.get('source_path')
        if source and Path(source).is_file():
            from .erosivity_source import source_metadata
            try:
                metadata = source_metadata(source)
            except (OSError, ValueError, RuntimeError):
                metadata = {}
            for key in ('source_units', 'source_label'):
                result[key] = str(metadata.get(key) or '')
    result.pop('distribution', None)
    result.setdefault('source_units', '')
    result.setdefault('source_label', 'Factor R')
    result['notes'] = [str(note).replace('P0/precipitación', 'factor R')
                       .replace('P₀/precipitación', 'factor R') for note in result.get('notes', ())]
    return result


def erosivity_mean(analysis, source, **options):
    """Area-weighted mean and population deviation; no R-to-MDT resampling."""
    return erosivity_result(basin_raster_mean(analysis, source, statistics=True,
                                             physical_unit='erosivity', **options))


def unavailable_result(analysis, source='', note=''):
    from .basin_hydrology import _result
    record = _result(source, analysis.area_m2)
    record['statistics'] = None
    if note:
        record['notes'] = [str(note)]
    return erosivity_result(record)


def normalise_snapshot(value, analysis):
    """Validate the historical result and provenance without reopening sources."""
    from .session_store import _basin_raster_stats, _bool, _keys, _text

    _keys(value, {'version', 'basin_fingerprint', 'result'}, 'erosividad de la lluvia', {'clip'})
    if type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Versión de erosividad desconocida.')
    fingerprint = _text(value['basin_fingerprint'], 'cuenca de erosividad', 64)
    if fingerprint != basin_fingerprint(analysis):
        raise ValueError('La erosividad guardada pertenece a otra cuenca.')
    record = value['result']
    required = {'source_path', 'source_units', 'source_label', 'mean', 'minimum', 'maximum',
                'stddev', 'basin_area_m2', 'covered_area_m2', 'valid_area_m2',
                'coverage_fraction', 'valid_fraction', 'pixel_count', 'status', 'notes'}
    _keys(record, required, 'estadísticos de erosividad',
          {'edited_clip_path', 'edited_clip_sha256'})
    basic = {key: deepcopy(item) for key, item in record.items()
             if key not in ('source_units', 'source_label', 'minimum', 'maximum', 'stddev', 'mean')}
    basic['mean_mm'] = record['mean']
    basic = _basin_raster_stats(basic, float(analysis.area_m2))
    result_record = dict(basic)
    result_record['mean'] = result_record.pop('mean_mm')
    for key in ('source_units', 'source_label'):
        result_record[key] = _text(record[key], key, 1024)
    for key in ('minimum', 'maximum', 'stddev'):
        raw = record[key]
        if result_record['mean'] is None:
            if raw is not None:
                raise ValueError('Los estadísticos de R no disponibles deben estar vacíos.')
            result_record[key] = None
        else:
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ValueError('Los estadísticos de R deben ser números finitos.')
            number = float(raw)
            if not math.isfinite(number) or number < 0:
                raise ValueError('Los estadísticos de R deben ser finitos y no negativos.')
            result_record[key] = number
    if result_record['mean'] is not None:
        low, high, mean = (result_record[key] for key in ('minimum', 'maximum', 'mean'))
        tolerance = max(1e-9, abs(high) * 1e-12)
        if (low > high or not low - tolerance <= mean <= high + tolerance
                or result_record['stddev'] > (high - low) / 2 + tolerance):
            raise ValueError('La media, los extremos o la desviación de R son incoherentes.')
    result = dict(version=1, basin_fingerprint=fingerprint, result=result_record)
    if 'clip' in value:
        clip = value['clip']
        _keys(clip, {'path', 'source_path', 'sha256', 'buffer_visible'}, 'recorte R')
        path = _text(clip['path'], 'ruta del recorte R', 4096)
        if (not path.lower().endswith(('.tif', '.tiff')) or
                not (Path(path).is_absolute() or PureWindowsPath(path).is_absolute())):
            raise ValueError('La ruta del recorte R no es válida.')
        source = _text(clip['source_path'], 'origen del recorte R', 4096)
        if source != result_record['source_path'] or result_record['status'] not in ('ok', 'partial'):
            raise ValueError('El recorte R no corresponde a los resultados guardados.')
        digest = _text(clip['sha256'], 'huella del recorte R', 64)
        if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('La huella del recorte R no es válida.')
        if (result_record.get('edited_clip_path') and
                (result_record['edited_clip_path'] != path or
                 result_record.get('edited_clip_sha256') != digest)):
            raise ValueError('El recorte R editado no coincide con su estadística.')
        result['clip'] = dict(path=path, source_path=source, sha256=digest,
                              buffer_visible=_bool(clip['buffer_visible'], 'buffer de R'))
    return result


def apply_erosivity_style(layer, *, limits=None):
    """Use precip2_17lev without scanning raster data on the UI thread."""
    from .erosivity_source import apply_erosivity_style as apply_source_style
    return apply_source_style(layer, limits=limits)


def export_erosivity_clip(source, destination, layer, *, expected_sha256=None):
    """Export unchanged R pixels and a sibling QML, refusing existing files."""
    from .po_clip import export_clipped_raster, raster_renderer_xml

    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError('Ya existe el GeoTIFF de destino del factor R.')
    style = destination.with_suffix('.qml')
    if style.exists() or style.is_symlink():
        raise ValueError('Ya existe la simbología QML de destino del factor R.')
    content = raster_renderer_xml(layer)
    if not content:
        raise ValueError('No se pudo obtener la simbología de la capa R para exportarla.')
    handle, temporary = tempfile.mkstemp(prefix='.r-style-export-', suffix='.qml',
                                         dir=destination.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as stream:
            stream.write(content)
        # Match the TIFF exporter: publish atomically without replacing a
        # pre-existing file, even if it appeared after the initial check.
        if os.name == 'nt':
            os.rename(temporary, style)
        else:
            os.link(temporary, style)
        try:
            return export_clipped_raster(source, destination, label='R-USLE',
                                          expected_sha256=expected_sha256)
        except Exception:
            style.unlink(missing_ok=True)
            raise
    finally:
        temporary.unlink(missing_ok=True)
