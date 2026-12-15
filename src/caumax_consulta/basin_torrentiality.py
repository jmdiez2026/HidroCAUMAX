"""Dimensionless I1/Id on the active basin, using exact pixel overlap areas."""
from copy import deepcopy
from pathlib import Path
import sys

from .basin_hydrology import basin_fingerprint, basin_raster_mean


def source_path(query, project):
    """Respect a custom rational I1Id even if the native group still shows its default."""
    from qgis.core import QgsRasterLayer

    get = query.get if isinstance(query, dict) else lambda key, default='': getattr(query, key, default)
    if get('source_kind', 'caumax_raster') == 'rational':
        from .project_calculation_settings import capture_settings
        custom = capture_settings().get('layers', {}).get('I1ID')
        if custom:
            return custom
    root = project.layerTreeRoot()
    for group_name in ('CAPAS_CAUMAX', 'CAUMAX_CAPAS'):
        group = root.findGroup(group_name)
        if group is None:
            continue
        for node in group.findLayers():
            layer = node.layer()
            name = ''.join(c for c in layer.name().casefold() if c.isalnum()) if layer else ''
            if isinstance(layer, QgsRasterLayer) and name == 'i1id':
                # An unavailable explicitly loaded layer must not silently be
                # replaced by a different configured raster.
                return str(layer.source()).split('|', 1)[0]
    modules = [module for name, module in tuple(sys.modules.items())
               if module is not None and 'caumax' in name.lower() and name.endswith('.layers')]
    for module in modules:
        getter, key = getattr(module, 'getLayerPath', None), getattr(module, 'I1ID', None)
        if callable(getter) and key is not None:
            try:
                if get('source_kind', 'caumax_raster') != 'rational':
                    defaults = getattr(module, '_defaultLayerPaths', {})
                    if key in defaults:
                        return str(defaults[key] or '').split('|', 1)[0]
                    continue
                return str(getter(key) or '').split('|', 1)[0]
            except (KeyError, AttributeError, RuntimeError):
                continue
    for reference in (get('flow_layer_path', ''), get('dem_path', '')):
        if reference and '|' not in str(reference):
            path = Path(str(reference)).expanduser().parent / 'i1id.tif'
            if path.is_file():
                return str(path)
    return ''


def ratio_result(record):
    """Adapt the shared weighted-raster result without assigning rainfall units."""
    result = deepcopy(record)
    if 'mean_mm' in result:
        result['mean'] = result.pop('mean_mm')
    result.pop('statistics', None)
    result.pop('distribution', None)
    result['notes'] = [str(note).replace('P0/precipitación', 'I1/Id')
                       .replace('P₀/precipitación', 'I1/Id') for note in result.get('notes', ())]
    return result


def torrentiality_mean(analysis, source, **options):
    return ratio_result(basin_raster_mean(analysis, source, physical_unit='ratio', **options))


def normalise_snapshot(value, analysis):
    """Validate already computed data without opening any referenced raster."""
    from .session_store import _basin_raster_stats, _bool, _keys, _text

    _keys(value, {'version', 'basin_fingerprint', 'result'}, 'torrencialidad de la lluvia', {'clip'})
    if type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Versión de torrencialidad desconocida.')
    fingerprint = _text(value['basin_fingerprint'], 'cuenca de torrencialidad', 64)
    if fingerprint != basin_fingerprint(analysis):
        raise ValueError('La torrencialidad guardada pertenece a otra cuenca.')
    record = value['result']
    if not isinstance(record, dict) or 'mean' not in record or 'mean_mm' in record:
        raise ValueError('Falta el factor I1/Id de la cuenca.')
    record = deepcopy(record)
    record['mean_mm'] = record.pop('mean')
    record = ratio_result(_basin_raster_stats(record, float(analysis.area_m2)))
    if record['mean'] is not None and record['mean'] <= 0:
        raise ValueError('El factor I1/Id debe ser positivo.')
    result = dict(version=1, basin_fingerprint=fingerprint, result=record)
    if 'clip' in value:
        from pathlib import PureWindowsPath

        clip = value['clip']
        _keys(clip, {'path', 'source_path', 'sha256', 'buffer_visible'}, 'recorte K')
        path = _text(clip['path'], 'ruta del recorte K', 4096)
        if (not path.lower().endswith(('.tif', '.tiff')) or
                not (Path(path).is_absolute() or PureWindowsPath(path).is_absolute())):
            raise ValueError('La ruta del recorte K no es válida.')
        source = _text(clip['source_path'], 'origen del recorte K', 4096)
        if source != record['source_path'] or record['status'] not in ('ok', 'partial'):
            raise ValueError('El recorte K no corresponde a los resultados guardados.')
        digest = _text(clip['sha256'], 'huella del recorte K', 64)
        if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('La huella del recorte K no es válida.')
        if (record.get('edited_clip_path') and
                (record['edited_clip_path'] != path or record.get('edited_clip_sha256') != digest)):
            raise ValueError('El recorte K editado no coincide con su estadística.')
        result['clip'] = dict(path=path, source_path=source, sha256=digest,
                              buffer_visible=_bool(clip['buffer_visible'], 'buffer de K'))
    return result
