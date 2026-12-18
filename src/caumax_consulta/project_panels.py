"""Persist the data behind study panels, independently of open map layers.

The parent project writer relocates existing raster files. Polygon geometry,
areas and all calculated table values travel in the JSON itself.
"""
from base64 import b64decode, b64encode
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path

from qgis.PyQt.QtCore import QSignalBlocker, Qt

from .basin_hydrology import basin_fingerprint


def _identity(analysis):
    # A polygon can be identical on two DEMs, even if its statistics differ.
    width = getattr(analysis, 'cell_width', None) or 0
    height = getattr(analysis, 'cell_height', None) or 0
    return f'{basin_fingerprint(analysis)}@{width:g}x{height:g}'


def _layer(project, original_id, owner, role):
    if not original_id:
        return None
    for layer in project.mapLayers().values():
        if (layer.isValid() and layer.customProperty(owner) == role and
                (layer.id() == original_id or
                 layer.customProperty('HidroCAUMAX/project_original_id', '') == original_id)):
            return layer
    return None


def _encode_features(features):
    for feature in features:
        feature['geometry_wkb'] = b64encode(feature['geometry_wkb']).decode('ascii')
    return features


def _decode_features(features, cls):
    return tuple(cls(**dict(f, geometry_wkb=b64decode(f['geometry_wkb'], validate=True))) for f in features)


def _vector(controller, clc):
    result = controller.result
    if clc:
        layer = controller._basin_layer()
        if layer is not None and layer.isEditable() and layer.isModified():
            # Include the edits in the snapshot without committing the QGIS layer.
            edited = controller._summarize_edition(layer)
            result = replace(result, rows=edited.rows, features=edited.features,
                             uncovered_km2=edited.uncovered_km2)
    item = asdict(result)
    for key in ('features', 'buffered_features'):
        _encode_features(item[key])
    data = dict(result=item, layers=dict(controller._layers), buffer=controller.widget.buffer_check.isChecked())
    if clc:
        data['palette'] = controller.widget.selected_palette()
    return data


def _vector_result(item, clc):
    from .clc2000 import CLCFeature, CLCRow, CLCCrop
    from .igme_hydrogeology import HydrogeologyFeature, HydrogeologyRow, HydrogeologyResult
    feature, row, result = ((CLCFeature, CLCRow, CLCCrop) if clc else
                            (HydrogeologyFeature, HydrogeologyRow, HydrogeologyResult))
    record = dict(item)
    record['rows'] = tuple(row(**r) for r in record['rows'])
    for key in ('features', 'buffered_features'):
        record[key] = _decode_features(record[key], feature)
    return result(**record)


def _restore_vector(controller, analysis, data, clc):
    from .delineation_cleanup import CLC_OWNER, IGME_OWNER
    result = _vector_result(data['result'], clc)
    controller.set_analysis(analysis)
    if not clc:
        from .igme_hydrogeology_source import IGME_SOURCE_ID
        if result.source_id != IGME_SOURCE_ID:
            # Never present a saved 1:1M hydrogeology result as 1:200k permeability.
            # Detach only the old saved analysis layers; keep the source files.
            stale = [_layer(controller.project, layer_id, IGME_OWNER, role)
                     for role, layer_id in data['layers'].items() if role in ('basin', 'buffer')]
            controller.project.removeMapLayers([layer.id() for layer in stale if layer is not None])
            controller._show_on_map = bool(data['layers'].get('basin'))
            controller.widget.set_buffer(bool(data['buffer']))
            if controller.result is None and controller._task is None:
                controller._timer.start(0)
            return
    controller._cancel()
    controller._show_on_map = False
    widget = controller.widget
    with QSignalBlocker(widget.buffer_check):
        widget.buffer_check.setChecked(data['buffer'])
    if clc:
        controller.result = result
        controller._show_summary(result.rows)
        ready = bool(result.features)
        widget.set_download_visible(False)
        widget.set_actions_enabled(clip=True, export=ready, edit=ready,
                                   buffer=bool(result.buffered_features), palette=ready)
        for action in widget._palette_actions.actions():
            if action.data() == data['palette']:
                action.setChecked(True)
    else:
        controller.show_result(result)
    for role, layer_id in data['layers'].items():
        if role not in ('basin', 'buffer'):
            continue
        layer = _layer(controller.project, layer_id, CLC_OWNER if clc else IGME_OWNER, role)
        if layer is None:
            continue
        layer.setReadOnly(role == 'buffer' or not clc)
        if clc and role == 'basin' and controller._layers.get(role) != layer.id():
            controller.bind_edition(layer)
        controller._layers[role] = layer.id()
        controller._paths[role] = Path(layer.source().split('|', 1)[0])
    controller._show_on_map = bool(controller._layers.get('basin'))


def _agro(controller):
    results = {}
    for key, crop in controller._results.items():
        result = asdict(crop)
        for path in ('path', 'buffer_path'):
            result[path] = str(result[path]) if result[path] and result[path].is_file() else None
        results[key] = result
    widget = controller.widget
    return dict(results=results, errors=dict(controller._errors), edited=sorted(controller._edited_keys),
                layers=dict(controller._layer_ids), palettes=dict(controller._palettes),
                checked=list(widget.checked_keys()), selected=widget.current_key(),
                buffer=widget.buffer_check.isChecked())


def _climate_crop(entry):
    from .agroclimate import ClimateCrop, ClimateStatistics, ClimateClass
    return ClimateCrop(**dict(entry, path=Path(entry['path'] or ''),
        buffer_path=Path(entry['buffer_path']) if entry['buffer_path'] else None,
        categories=tuple(ClimateClass(**c) for c in entry['categories']),
        statistics=ClimateStatistics(**entry['statistics'])))


def _soil_result(record):
    from .soil_basin import SoilClassArea, SoilClipSummary
    return SoilClipSummary(**dict(record, classes=tuple(SoilClassArea(**r) for r in record['classes'])))


def _restore_agro(controller, data):
    from .agroclimate_source import AGROCLIMATE_BY_KEY
    from .agroclimate_widget import _CHECK
    from .delineation_cleanup import CLIMATE_OWNER
    controller._cancel()
    crops, retired, layers = {}, set(), {}
    for key, entry in data['results'].items():
        if key not in AGROCLIMATE_BY_KEY:
            continue
        crop = _climate_crop(entry)
        if not crop.path.is_file():
            # Removing a working crop deliberately retained its statistics.
            retired.add(key)
        if crop.buffer_path and not crop.buffer_path.is_file():
            crop = replace(crop, buffer_path=None)
        crops[key] = crop
        layer = _layer(controller.project, data['layers'].get(key), CLIMATE_OWNER, key)
        if layer is not None:
            layers[key] = layer.id()
            node = controller.project.layerTreeRoot().findLayer(layer.id())
            if node and node.parent() and node.parent().customProperty(CLIMATE_OWNER):
                node.parent().setCustomProperty(CLIMATE_OWNER, str(id(controller)))
    controller._results = crops
    controller._errors = dict(data['errors'])
    controller._retired_keys = retired
    controller._edited_keys = set(data['edited'])
    controller._palettes = dict(data['palettes'])
    controller._layer_ids = layers
    controller._visible_keys = set(layers)
    widget = controller.widget
    widget.set_busy(False)
    widget.set_buffer(data['buffer'])
    for key, palette in controller._palettes.items():
        widget.set_palette(key, palette)
    controller._refresh()
    widget.focus_key(data['selected'])
    for key, row in widget._indices.items():
        widget.table.item(row, _CHECK).setCheckState(Qt.Checked if key in data['checked'] else Qt.Unchecked)


def _pending_clc_po(dialog):
    """Keep live QGIS edits open until the Po derived from them is available."""
    internal = getattr(dialog, '_internal_po_controller', None)
    state = (dialog.basin_hydrology_widget.snapshot() or {}) if internal else {}
    if not state.get('po_internal_result'):
        return ''
    clc = internal.clc
    layer = clc._basin_layer()
    if layer is not None and layer.isEditable() and layer.isModified():
        return ('La edición de CLC2000 sigue abierta. Pulsa «Guardar edición» y espera a que se '
                'actualice el Po interno antes de guardar el proyecto.')
    # A committed edit schedules the task on the next Qt turn. A relocated
    # project can legitimately have no cached inputs until the first edit.
    # A failed request for a wider buffer alone leaves a valid basin result.
    failed = internal._failed and internal._failed[0] != (state.get('po_internal_info') or {}).get('basis')
    if internal.busy or (clc.result is not None and internal._restored_grid is None and
                         (clc.result is not internal._cached_clc or failed)):
        return 'El Po interno de CLC2000 está pendiente de actualización. Revisa el cálculo antes de guardar.'
    return ''


def _capture(dialog):
    panels = {}
    for key, attr in (('clc', '_clc2000_controller'), ('igme', '_igme_hydrogeology_controller')):
        controller = getattr(dialog, attr, None)
        if (controller and controller.result is not None and controller.analysis is not None
                and _identity(controller.analysis) == _identity(dialog.analysis)):
            panels[key] = _vector(controller, key == 'clc')
    internal = getattr(dialog, '_internal_po_controller', None)
    if 'clc' in panels and internal and internal.expanded_clc:
        metres, features = internal.expanded_clc
        panels['clc']['extended'] = dict(metres=metres, features=_encode_features([asdict(f) for f in features]))
    soil = getattr(dialog, '_soil_basin_controller', None)
    if soil and soil.summary is not None and soil._fingerprint == basin_fingerprint(dialog.analysis):
        path = soil._summary_key[1] if soil._summary_key else None
        panels['soil'] = dict(summary=asdict(soil.summary), layer=soil._clip_id,
                              path=str(path) if path and Path(path).is_file() else None)
    agro = getattr(dialog, '_agroclimate_controller', None)
    if (agro and (agro._results or agro._errors) and agro.analysis is not None
            and _identity(agro.analysis) == _identity(dialog.analysis)):
        panels['agroclimate'] = _agro(agro)
    return panels


def _restore(dialog, panels):
    analysis = dialog.analysis
    for key, attr in (('clc', '_clc2000_controller'), ('igme', '_igme_hydrogeology_controller')):
        controller = getattr(dialog, attr, None)
        if controller and key in panels:
            _restore_vector(controller, analysis, panels[key], key == 'clc')
    internal = getattr(dialog, '_internal_po_controller', None)
    if internal and 'clc' in panels:
        from .clc2000 import CLCFeature
        extra = panels['clc'].get('extended')
        internal.expanded_clc = ((extra['metres'], _decode_features(extra['features'], CLCFeature))
                                 if extra else None)
    if internal and (dialog.basin_hydrology_widget.snapshot() or {}).get('po_internal_result'):
        if panels.get('_pending_clc_po'):
            internal._inputs_changed()
        else:
            internal.use_project_result()
    soil = getattr(dialog, '_soil_basin_controller', None)
    if 'soil' in panels and soil:
        from .soil_basin_controller import SOIL_CROP_PROPERTY
        from .map_services import soil_reference_path
        soil.set_analysis(analysis)
        soil.cancel()
        path = panels['soil'].get('path')
        soil.project_source = Path(path) if path and Path(path).is_file() else None
        key = (basin_fingerprint(analysis), soil.project_source or soil_reference_path(soil.project, 'groups'))
        record = panels['soil']['summary']
        result = _soil_result(record)
        soil.show_summary(analysis, key, result)
        layer = _layer(soil.project, panels['soil']['layer'], SOIL_CROP_PROPERTY, 'groups')
        if layer is not None:
            soil._clip_id, soil._clip_key = layer.id(), key
            soil._clip_path = Path(layer.source().split('|', 1)[0])
            soil.widget.set_soil_groups_export_available(True)
    if 'agroclimate' in panels:
        _restore_agro(dialog._agroclimate_controller, panels['agroclimate'])


def _manual(panel):
    series = panel.series
    base = series.base
    data = dict(point=[base.x, base.y], scenario=base.scenario, horizon=base.horizon,
                requested=series._requested, current_pd=series.current_pd,
                sampled_pd={str(k): v for k, v in series.sampled_pd.items()},
                errors=list(base.errors), edits=[[k, t, v] for (k, t), v in series.edits.items()])
    for name in ('rainfall', 'rainfall_records', 'climate', 'climate_notes', 'correctors'):
        data[name] = {str(k): deepcopy(v) for k, v in getattr(base, name).items()}
    storm = panel._storm
    if storm is None:
        return data
    data['tab'] = storm.analysis_tabs.currentIndex()
    hydro = storm.hydrology
    if hydro and hydro.analysis is not None:
        data['hydrology'] = dict(panels=_capture(hydro), po=deepcopy(hydro._po_records),
                                 erosivity=deepcopy(hydro._r_record))
    if storm.agro and (storm.agro.controller._errors or storm.agro.controller._results):
        data['agroclimate'] = _agro(storm.agro.controller)
    return data


def _restore_manual(panel, data):
    series = panel.series
    base = series.base
    if ([base.x, base.y] != data['point'] or base.scenario != data['scenario']
            or base.horizon != data['horizon']):
        raise ValueError('La serie guardada no corresponde al punto y escenario actuales.')
    series.cancel()
    # JSON object keys are strings. Restore the integer periods required by
    # the frequency curves and keep the DEM path of the reopened form.
    values = {name: {int(k): v for k, v in data[name].items()} for name in
              ('rainfall', 'rainfall_records', 'climate', 'climate_notes', 'correctors')}
    series.base = replace(base, **values, errors=tuple(data['errors']), loading=False)
    series._requested = data['requested']
    series.current_pd = data['current_pd']
    series.sampled_pd = {int(k): v for k, v in data['sampled_pd'].items()}
    series.edits = {(k, t): v for k, t, v in data['edits']}
    panel.recalculate()
    if 'tab' not in data:
        return
    panel._ensure_analysis()
    storm = panel._storm
    if 'hydrology' in data:
        record = data['hydrology']
        storm._enter_page(storm.RAIN)
        hydro = storm.hydrology
        if record['po'] or record['panels']:
            hydro._soil_started = True
            hydro._po.cancel()
            hydro._show_po(record['po'], '')
            hydro.ensure_soil_controllers()
            _restore(hydro, record['panels'])
        if record['erosivity'] is not None:
            hydro._r_started = True
            hydro._r_record = record['erosivity']
            hydro.basin_hydrology_widget.set_erosivity_result(hydro._r_record)
    if 'agroclimate' in data:
        storm._enter_page(storm.AGRO)
        _restore_agro(storm.agro.controller, data['agroclimate'])
    storm.analysis_tabs.setCurrentIndex(data['tab'])


def remember_panels(dialog):
    """Cache completed tables immediately before leaving this resolution."""
    analysis = getattr(dialog, 'analysis', None)
    if analysis is not None:
        data = _capture(dialog)
        if data:
            if _pending_clc_po(dialog):
                # This transient flag never goes into a portable project.
                data['_pending_clc_po'] = True
            cache = dialog.__dict__.setdefault('_project_panel_cache', {})
            cache[_identity(analysis)] = data


def restore_cached_panels(dialog):
    """Never use another delineation's table, even on a grid of the same size."""
    analysis = getattr(dialog, 'analysis', None)
    if analysis is None:
        return False
    cache = getattr(dialog, '_project_panel_cache', {})
    key = _identity(analysis)
    panels = cache.get(key)
    if panels is None:
        return False
    _restore(dialog, panels)
    cache.pop(key, None)
    return True


def capture_panels(dialog):
    """Return a JSON-ready copy, including invisible tables and manual series."""
    if hasattr(dialog, '_ensure_analysis') and hasattr(dialog, 'series'):
        return {'manual': _manual(dialog)}
    pending = _pending_clc_po(dialog)
    if pending:
        raise ValueError(pending)
    variants = deepcopy(getattr(dialog, '_project_panel_cache', {}))
    if getattr(dialog, 'analysis', None) is not None:
        variants[_identity(dialog.analysis)] = _capture(dialog)
    for key, tables in variants.items():
        if tables.get('_pending_clc_po'):
            grid = key.rsplit('@', 1)[-1]
            raise ValueError(f'Vuelve a la resolución {grid} m y espera a que se actualice el Po interno '
                             'de CLC2000 antes de guardar el proyecto.')
    return {'variants': variants}


def _validate_climate(data):
    from .agroclimate_source import AGROCLIMATE_BY_KEY
    for field in ('results', 'errors', 'layers', 'palettes'):
        if not isinstance(data[field], dict) or set(data[field]) - AGROCLIMATE_BY_KEY.keys():
            raise ValueError('Variable agroclimática no válida.')
    for field in ('checked', 'edited'):
        if set(data[field]) - AGROCLIMATE_BY_KEY.keys():
            raise ValueError('Selección agroclimática no válida.')
    if not isinstance(data['buffer'], bool) or data['selected'] not in (None, *AGROCLIMATE_BY_KEY):
        raise ValueError('Selección agroclimática no válida.')
    for item in data['results'].values():
        crop = _climate_crop(item)
        if crop.statistics.pixel_count < 0 or not isinstance(crop.source_path, str):
            raise ValueError('Estadísticas agroclimáticas no válidas.')
        for path in (item['path'], item['buffer_path']):
            if path is not None and Path(path).suffix.lower() not in ('.tif', '.tiff'):
                raise ValueError('Recorte agroclimático no válido.')


def _validate_tables(panels):
    from .map_services import HYSOGS_GROUPS
    from qgis.core import QgsGeometry, QgsWkbTypes
    if not isinstance(panels, dict):
        raise ValueError('Tablas de la cuenca no válidas.')
    for key in ('clc', 'igme'):
        if key not in panels:
            continue
        item = panels[key]
        if (not isinstance(item['buffer'], bool) or not isinstance(item['layers'], dict)
                or (key == 'clc' and not isinstance(item['palette'], str))):
            raise ValueError('Opciones de recorte no válidas.')
        result = _vector_result(item['result'], key == 'clc')
        extra = ()
        if key == 'clc' and 'extended' in item:
            from .clc2000 import CLCFeature
            if not 500 < item['extended']['metres'] <= 10000:
                raise ValueError('Distancia del buffer CLC2000 no válida.')
            extra = _decode_features(item['extended']['features'], CLCFeature)
        for feature in (*result.features, *result.buffered_features, *extra):
            polygon = QgsGeometry()
            polygon.fromWkb(feature.geometry_wkb)
            if polygon.isEmpty() or polygon.type() != QgsWkbTypes.PolygonGeometry:
                raise ValueError('Geometría no válida en los recortes de suelo.')
    if 'soil' in panels:
        soil = panels['soil']
        record = _soil_result(soil['summary'])
        if soil.get('path') and Path(soil['path']).suffix.lower() not in ('.tif', '.tiff'):
            raise ValueError('Archivo de grupos hidrológicos no válido.')
        if ('layer' not in soil or record.basin_area_m2 <= 0
                or any(item.code not in HYSOGS_GROUPS for item in record.classes)):
            raise ValueError('Resumen de grupos hidrológicos no válido.')
    if 'agroclimate' in panels:
        _validate_climate(panels['agroclimate'])


def validate_panels(data):
    """Check all saved resolutions before the current QGIS project is changed."""
    try:
        if not isinstance(data, dict):
            raise ValueError('Datos de las pestañas no válidos.')
        if 'manual' in data:
            manual = data['manual']
            required = {'point', 'scenario', 'horizon', 'requested', 'current_pd', 'errors', 'edits'}
            if required - manual.keys() or len(manual['point']) != 2 or manual.get('tab', 0) not in range(5):
                raise ValueError('Estado del cálculo manual incompleto.')
            for name in ('rainfall', 'rainfall_records', 'climate', 'climate_notes', 'correctors', 'sampled_pd'):
                if any(not 2 <= int(period) <= 500 for period in manual[name].keys()):
                    raise ValueError('Periodo de retorno manual no válido.')
            for field, period, value in manual['edits']:
                if field not in ('pd', 'ccc') or not 2 <= period <= 500:
                    raise ValueError('Edición manual no válida.')
            if 'hydrology' in manual:
                hydro = manual['hydrology']
                if not isinstance(hydro['po'], dict) or 'erosivity' not in hydro:
                    raise ValueError('Consulta de Po manual no válida.')
                _validate_tables(hydro['panels'])
            if 'agroclimate' in manual:
                _validate_climate(manual['agroclimate'])
        elif data:
            for tables in data['variants'].values():
                _validate_tables(tables)
    except (AttributeError, KeyError, TypeError, OverflowError, RuntimeError) as error:
        raise ValueError('Las tablas guardadas están dañadas o incompletas.') from error
    return True


def restore_panels(dialog, data):
    """Restore after the enclosing study and QGIS map have both been opened."""
    if not data:
        dialog._project_panel_cache = {}
        return False
    if 'manual' in data:
        _restore_manual(dialog, data['manual'])
        return True
    dialog._project_panel_cache = deepcopy(data.get('variants', {}))
    return restore_cached_panels(dialog)
