"""Track generated datasets and remove their loaded layers from QGIS."""
import json
import os
from pathlib import Path
import sys
import tempfile
from weakref import WeakKeyDictionary

from osgeo import gdal
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsApplication, QgsProject

from .delineation_cleanup import (
    _owned, _refresh_canvases, clear_delineations, clc_has_pending_edits, refresh_canvas, remove_overlay,
)

REGISTRY = 'HidroCAUMAX/generated_files_v1'
# A project can be reopened or imported. Its serialized registry alone must
# never authorize a deletion. Keep a second, session-only proof of creation.
_session_files = WeakKeyDictionary()


def preserve_group_files(project):
    """Keep live references used by saved QGIS projects and legacy basin JSON."""
    _session_files.get(project, {}).clear()


def group_files(project):
    return _session_files.get(project, {})


SHAPE_SUFFIXES = ('.shp', '.shx', '.dbf', '.prj', '.cpg', '.qix', '.sbn', '.sbx', '.qpj', '.qml', '.shp.xml')


def _plain_file(path):
    path = Path(path).absolute()
    return (path.is_file() and not any(p.is_symlink() or
            (hasattr(p, 'is_junction') and p.is_junction()) for p in (path, *path.parents)))


def _stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ino]


def _matches_reviewed_file(path, stamp, view_identity=None):
    if not _plain_file(path):
        return False
    current = _stamp(path)
    if current == stamp:
        return True
    if view_identity is None or current[2] != stamp[2]:
        return False
    from .crop_buffer_view import buffer_view_identity

    return buffer_view_identity(path) == view_identity and _stamp(path) == current


def _family(path):
    path = Path(path)
    if path.suffix.lower() == '.shp':
        return [path.with_suffix(s) for s in SHAPE_SUFFIXES if path.with_suffix(s).is_file()]
    if path.suffix.lower() == '.gpkg':
        return [p for p in (path, Path(str(path) + '-wal'), Path(str(path) + '-shm')) if p.is_file()]
    return [p for p in (path, Path(str(path) + '.aux.xml'), Path(str(path) + '.ovr'),
                        Path(str(path) + '.msk')) if p.is_file()]


def _registry(project):
    try:
        value = json.loads(project.customVariables().get(REGISTRY, '{}'))
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def _save_registry(project, records):
    variables = project.customVariables()
    if records:
        variables[REGISTRY] = json.dumps(records)
    else:
        variables.pop(REGISTRY, None)
    project.setCustomVariables(variables)


def register_dataset(path, project=None):
    """Call only after successful creation, never when merely opening a file."""
    project = project or QgsProject.instance()
    records = _registry(project)
    if project not in _session_files:
        recent = _session_files[project] = {}
        project.writeProject.connect(lambda *_: recent.clear())
        project.cleared.connect(recent.clear)
    recent = _session_files[project]
    for file in _family(path):
        if _plain_file(file):
            name = str(file.resolve())
            records[name] = recent[name] = _stamp(file)
    _save_registry(project, records)


def cache_roots():
    # Do not include TauDEM executables, original CAUMAX data or arbitrary
    # parent directories. Earlier QGIS sessions use the ordinary Windows TEMP.
    from .boundary_layers import storage_directory
    from .storage_layout import is_soils_preview_profile, temporary_namespace
    if is_soils_preview_profile():
        temporary = Path(tempfile.gettempdir())
        runtime = Path.home() / 'AppData/Local/Temp' if os.name == 'nt' else temporary
        return (storage_directory(), temporary / temporary_namespace('HidroCAUMAX') / 'dem_variants',
                runtime / temporary_namespace('hc_gis') / 'cache')
    return tuple({storage_directory(), Path(tempfile.gettempdir()) / 'HidroCAUMAX' / 'dem_variants',
        Path.home() / 'AppData/Local/Temp/HidroCAUMAX/dem_variants',
        Path.home() / 'AppData/Local/Temp/hc_gis/cache'})


def _generated_raster(path):
    if path.suffix.lower() not in ('.tif', '.tiff') or not _plain_file(path):
        return False
    dataset = None
    try:
        dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
        if dataset is None:
            return False
        tags = dataset.GetMetadata()
        if (tags.get('HIDROCAUMAX_EDITED') == '1'
                and tags.get('HIDROCAUMAX_PRODUCT') in ('PO_BASIN_CLIP', 'PO_INTERNAL_CLIP', 'PD_BASIN_CLIP', 'CCC_BASIN_CLIP')):
            # A permanent export is byte-identical to the edited intermediate.
            # Only the registry and private cache scopes can make it disposable.
            return False
        return bool(tags.get('HIDROCAUMAX_PRODUCT') or
                    (tags.get('CAUMAX_DEM_KEY') and tags.get('MDT_PROVIDER')) or
                    (tags.get('SOURCE_KEY') and tags.get('HYDRO_VERSION')))
    except RuntimeError:
        return False
    finally:
        dataset = None


def _reference_files(project):
    from .map_services import reference_layers
    protected = set()
    for layer in reference_layers(project):
        if layer.providerType() not in ('gdal', 'ogr'):
            continue
        path = Path(layer.source().split('|', 1)[0])
        if _plain_file(path):
            protected.update(str(file.resolve()) for file in _family(path))
    return protected


def _legacy_preserved_path(path):
    """Old project sources must remain available after the non-destructive move.

    This is deliberately limited to the old plugin's *generated* folder and
    previous profile output stores. It never protects arbitrary external files.
    """
    from .improved_storage import PLUGIN_ROOT, FOLDER_NAME
    from .storage_layout import legacy_profile_root, results_root
    old_roots = (PLUGIN_ROOT / FOLDER_NAME, legacy_profile_root())
    current = results_root().resolve()
    try:
        resolved = Path(path).resolve()
        return any(root.resolve() != current and
                   resolved.is_relative_to(root.resolve()) for root in old_roots)
    except (OSError, ValueError):
        return False


def _protected_sources(project):
    """Neither bundled P0 nor native CAUMAX default datasets are disposable."""
    from .improved_storage import FOLDER_NAME, PO_REFERENCE_FILES, po_path
    from .map_services import HYSOGS_SERVICE, soil_reference_path
    from .storage_layout import results_directory

    protected = _reference_files(project)
    soil_sources = (HYSOGS_SERVICE.path, soil_reference_path(project, 'groups'),
                    soil_reference_path(project, 'lucas'))
    for path in soil_sources:
        if path is not None and _plain_file(path):
            protected.update(str(file.resolve()) for file in _family(path))
    for folder in (po_path().parent, results_directory(FOLDER_NAME)):
        # Both exact reference locations are permanent. Include expected
        # sidecar paths even before GDAL writes them during provider release.
        for name in PO_REFERENCE_FILES:
            protected.add(str((folder / name).resolve()))
    module = sys.modules.get('caumax.layers')
    defaults = getattr(module, '_defaultLayerPaths', {}) if module else {}
    for value in defaults.values() if isinstance(defaults, dict) else ():
        try:
            path = Path(os.fspath(value))
            if _plain_file(path):
                protected.update(str(p.resolve()) for p in _family(path))
        except (OSError, ValueError, TypeError):
            pass
    # Retain the former sources while existing .qgz/.qgs projects still
    # reference them. A deliberate migration never authorizes their deletion.
    tracked = tuple(_registry(project))
    for layer in project.mapLayers().values():
        if layer.providerType() in ('ogr', 'gdal'):
            tracked += (layer.source().split('|', 1)[0],)
    for name in tracked:
        if name and _legacy_preserved_path(name):
            protected.add(str(Path(name).resolve()))
    return protected


def _owned_storage_roots():
    """Identify loaded files in the result stores without opening folders."""
    from .improved_storage import FOLDER_NAME, backup_directory
    from .storage_layout import results_directory
    return (results_directory(FOLDER_NAME), backup_directory(), *cache_roots())


def _clear_native_rational_overlays():
    """Remove only the map drawings from the native Método racional dialog."""
    for dialog in QApplication.topLevelWidgets():
        try:
            if not any(cls.__module__.endswith('.rationalmethoddialog')
                       and cls.__name__ == 'RationalMethodDialog'
                       for cls in type(dialog).__mro__):
                continue
            for name in ('rubberBand', 'outletMarker', 'maxDistanceMarker'):
                item = getattr(dialog, name, None)
                if item is not None:
                    remove_overlay(item)
                    setattr(dialog, name, None)
        except (RuntimeError, AttributeError):
            pass


def _cancel_plugin_tasks(*, preserve_references=False):
    """Cancel remaining HidroCAUMAX background work, never another plugin's tasks."""
    try:
        manager = QgsApplication.taskManager()
        for task in tuple(manager.tasks()):
            if preserve_references and type(task).__module__ == __package__ + '.map_services':
                continue
            if type(task).__module__.startswith('caumax_consulta.'):
                task.cancel()
    except (AttributeError, RuntimeError):
        pass


def _loaded_results(project, *, skip_ids=()):
    """Recognize loaded results through ownership, file identity or metadata."""
    from .layer_order import EXPORT_OWNER_PROPERTY

    protected = _protected_sources(project)
    records = _registry(project)
    roots = tuple(Path(root).resolve() for root in _owned_storage_roots())
    official = project.layerTreeRoot().findGroup('CAUMAX_CAPAS')
    official_ids = {node.layerId() for node in official.findLayers()} if official is not None else set()
    for layer in project.mapLayers().values():
        if layer.id() in skip_ids or clc_has_pending_edits(layer):
            continue
        if (_owned(layer) or layer.customProperty(EXPORT_OWNER_PROPERTY, '') == 'HidroCAUMAX'
                or layer.customProperty('HidroCAUMAX/hydrology_edited', False)
                or layer.customProperty('HidroCAUMAX/hydrology_clipped') in ('po', 'pd')):
            yield layer.id()
            continue
        if layer.id() in official_ids or layer.providerType() not in ('gdal', 'ogr'):
            continue
        source = layer.source().split('|', 1)[0]
        if not source:
            continue
        path = Path(source)
        try:
            if not _plain_file(path):
                continue
            resolved = path.resolve()
            if str(resolved) in protected:
                continue
            if (any(resolved.is_relative_to(root) for root in roots)
                    or records.get(str(resolved)) == _stamp(resolved)
                    or _generated_raster(resolved)):
                yield layer.id()
        except (OSError, ValueError):
            continue


def clear_loaded_layers(project=None, canvas=None, *, group_plan=None):
    """Retire QGIS results and references while retaining every file on disk."""
    from .improved_layers import remove_improved_folder_group

    project = QgsProject.instance() if project is None else project
    before = set(project.mapLayers())
    result_ids = set(_loaded_results(project, skip_ids=group_plan.keep if group_plan else ()))
    if group_plan:
        result_ids.update(group_plan.remove)
    clear_delineations(close_dialogs=True, project=project, include_exports=True,
                       include_references=True, preserve_generated_files=True)
    if project is QgsProject.instance():
        _cancel_plugin_tasks()
        _clear_native_rational_overlays()
    remove_improved_folder_group(project)
    if result_ids:
        project.removeMapLayers([layer_id for layer_id in result_ids if project.mapLayer(layer_id)])
    if group_plan:
        group_plan.remove_empty_groups()
    if canvas is not None:
        refresh_canvas(canvas)
    _refresh_canvases()
    return len(before - set(project.mapLayers()))
