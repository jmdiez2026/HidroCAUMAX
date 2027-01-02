"""Select only the free delineations that belong to the current QGIS project."""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QTimer
from qgis.core import QgsApplication, QgsProject, QgsTask, QgsVectorLayer, QgsWkbTypes

from .boundary_layers import KIND_PROPERTY as BOUNDARY_KIND, OWNER_PROPERTY as BOUNDARY, boundary_key
from .dem_display import SOURCE_PROPERTY
from .delineation_cleanup import HYPSOMETRIC_SELECTION_OWNER, TERRAIN_RASTER_OWNER, refresh_canvas
from .free_basin_files import (FreeBasinFilePlan, plan_free_basin_files, plan_legacy_view_files,
                               remove_free_basin_files)
from .free_relief_files import RELIEF_FILE_PROPERTY, remove_relief_files, retry_relief_files
from .layer_order import ungroup_retired_result
from .storage_layout import results_directory
from .watershed_layers import OWNER as WATERSHED


RESULT = 'HidroCAUMAX/free_delineation_result'
COURSE = 'HidroCAUMAX/course_owner'
TERRAIN = 'HidroCAUMAX/terrain_owner'
DRAINAGE = 'HidroCAUMAX/drainage_owner'
PROJECT_ENTRY = 'delineado/directorios'
PENDING_BOUNDARIES = 'delineado/divisorias-pendientes'
_REFERENCE_GROUP = 'HidroCAUMAX · Referencias del cierre'
_REFERENCE_TABLES = {'layername=cierre', 'layername=divisoria', 'layername=red_d8'}


def working_directory(source):
    if not source:
        return None
    base = results_directory('DelineadoCuenca')
    path = Path(str(source).split('|', 1)[0])
    if path.is_absolute() and path.is_relative_to(base):
        parts = path.relative_to(base).parts
        if parts and re.fullmatch(r'[0-9a-f]{12}', parts[0]):
            return base / parts[0]
    return None


def working_directories(project):
    saved, _ = project.readListEntry('HidroCAUMAX', PROJECT_ENTRY)
    return {folder for value in saved if (folder := working_directory(value)) is not None}


def remember_work(task, directory, project=None):
    project = QgsProject.instance() if project is None else project
    folder = working_directory(directory)
    if folder is not None:
        task.free_delineation_project = project
        current = working_directories(project)
        if folder not in current:
            project.writeEntry('HidroCAUMAX', PROJECT_ENTRY, sorted(map(str, current | {folder})))


def pending_work(project):
    return any(getattr(task, 'free_delineation_project', None) is project
               and task.status() not in (QgsTask.Complete, QgsTask.Terminated)
               for task in QgsApplication.taskManager().tasks())


def tag_layer(layer, query):
    """Persist provenance with newly generated course, relief and boundary layers."""
    if getattr(query, 'source_kind', '') == 'free_basin':
        layer.setCustomProperty(RESULT, True)
        group = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if group is not None and group.parent().parent() is not None:
            group.parent().setCustomProperty(RESULT, True)


def _watershed_reference(layer, watershed_sources):
    if not isinstance(layer, QgsVectorLayer) or layer.providerType() != 'ogr':
        return False
    source, *options = layer.source().split('|')
    path = Path(source)
    return (path.name == 'cuenca.gpkg' and bool(_REFERENCE_TABLES.intersection(options))
            and (source in watershed_sources or working_directory(source) == path.parent))


def _private_point_reference(layer):
    if (not isinstance(layer, QgsVectorLayer) or layer.providerType() != 'ogr'
            or layer.geometryType() != QgsWkbTypes.PointGeometry):
        return False
    source, *options = layer.source().split('|')
    path = Path(source)
    return not options and path.is_absolute() and path.suffix.casefold() == '.shp' and layer.name() == path.stem


def _saved_references(groups, watershed_sources):
    """Recognize project copies of the old picker's three generated references."""
    for group in groups:
        if group.name() != _REFERENCE_GROUP:
            continue
        for node in group.findLayers():
            layer = node.layer()
            if _watershed_reference(layer, watershed_sources):
                yield layer.id()


def remove_legacy_outlet_references(project=None):
    """Remove the former picker's reserved group without changing the map view."""
    project = QgsProject.instance() if project is None else project
    root = project.layerTreeRoot()
    groups = [group for group in root.findGroups(recursive=True) if group.name() == _REFERENCE_GROUP]
    if not groups:
        return 0
    watershed_sources = {layer.source().split('|', 1)[0] for layer in project.mapLayers().values()
                         if layer.customProperty(WATERSHED, '')}
    nodes = root.findLayers()
    references = set()
    for node in nodes:
        if node.parent() not in groups:
            continue  # The old picker only added direct children.
        layer = node.layer()
        if (layer is None or layer.isEditable() or layer.customProperty(WATERSHED, '')
                or layer.customProperty(RESULT, False)):
            continue
        if _watershed_reference(layer, watershed_sources) or _private_point_reference(layer):
            references.add(node)

    # A layer-tree node and its provider registration have different lifetimes.
    # If the layer also has a user node, remove just its old picker membership.
    kept_ids = {node.layerId() for node in nodes if node not in references}
    remove_ids = set()
    for node in references:
        layer_id = node.layerId()
        if layer_id in kept_ids:
            node.parent().removeChildNode(node)
        else:
            remove_ids.add(layer_id)
    if remove_ids:
        project.removeMapLayers(list(remove_ids))
    for group in reversed(groups):
        ungroup_retired_result(group)
    return len(groups)


def is_legacy_view(get_property):
    return bool(get_property(WATERSHED, '') or
                (get_property(TERRAIN, '') and
                 (get_property(RESULT, False) or get_property(RELIEF_FILE_PROPERTY, False))))


def _retry_legacy_view_files(project):
    """Recheck the current layers before retrying files after providers close."""
    if sip.isdeleted(project):
        return ()
    plans = getattr(project, '_hidrocaumax_pending_legacy_views', ())
    layers = list(project.mapLayers().values())
    remaining = []
    for plan, paths in plans:
        if pending := retry_relief_files(plan, paths, layers):
            remaining.append((plan, pending))
    project._hidrocaumax_pending_legacy_views = remaining
    return tuple(path for _, paths in remaining for path in paths)


def remove_legacy_views(project, canvas=None):
    """Drop the old free-basin D8 and relief displays from a loaded QGIS project."""
    layers = list(project.mapLayers().values())
    obsolete = [layer for layer in layers
                if is_legacy_view(layer.customProperty) and not layer.isEditable()]
    ids = {layer.id() for layer in obsolete}
    files = plan_legacy_view_files(obsolete, [layer for layer in layers if layer.id() not in ids],
                                  working_directories(project))
    del layers, obsolete
    groups = [group for group in project.layerTreeRoot().findGroups(recursive=True)
              if is_legacy_view(group.customProperty)]
    if ids:
        if canvas is not None:
            canvas.stopRendering()
        project.removeMapLayers(list(ids))
    for group in reversed(groups):
        ungroup_retired_result(group)
    if canvas is not None and (ids or groups):
        refresh_canvas(canvas)
    remaining = _retry_legacy_view_files(project)
    if pending := remove_relief_files(files):
        project._hidrocaumax_pending_legacy_views.append((files, pending))
        QTimer.singleShot(500, lambda: _retry_legacy_view_files(project))
    return remaining + pending


def without_legacy_views(data):
    """Keep the saved free-basin view without obsolete or temporary overlays."""
    def obsolete(info):
        properties = info['properties']
        # A free-basin archive can contain obsolete automatic terrain and D8 displays.
        return is_legacy_view(properties.get) or bool(properties.get(TERRAIN) or properties.get(DRAINAGE))

    parents = {None: (None, True)}
    groups = []
    for index, info in enumerate(data['groups']):
        parent, visible = parents[info['group']]
        if obsolete(info):
            parents[index] = parent, visible and info['visible']
        else:
            parents[index] = len(groups), True
            groups.append(dict(info, group=parent, visible=visible and info['visible']))
    layers = []
    for info in data['layers']:
        properties = info['properties']
        if (obsolete(info) or properties.get(HYPSOMETRIC_SELECTION_OWNER) == 'true'
                or properties.get(TERRAIN_RASTER_OWNER) == 'accumulation'):
            continue
        parent, visible = parents[info['group']]
        if (info['kind'] == 'vector' and properties.get(BOUNDARY)
                and properties.get(BOUNDARY_KIND) in ('original', 'suavizada')):
            # Older free-basin archives applied the fill slider to these outlines.
            info = dict(info, opacity=1.)
        layers.append(dict(info, group=parent, visible=visible and info['visible']))
    return dict(data, groups=groups, layers=layers)


def select_delineations(project, dialog=None):
    layers = list(project.mapLayers().values())
    groups = project.layerTreeRoot().findGroups(recursive=True)
    owners = defaultdict(set)
    keys, _ = project.readListEntry('HidroCAUMAX', PENDING_BOUNDARIES)
    owners[BOUNDARY].update(key for key in keys if re.fullmatch(r'[0-9a-f]{32}', key))
    jobs = working_directories(project)
    watershed_sources = {layer.source().split('|', 1)[0] for layer in layers
                         if layer.customProperty(WATERSHED, '')}
    reference_ids = set(_saved_references(groups, watershed_sources))
    for item in (*layers, *groups):
        if item.customProperty(WATERSHED, ''):
            owners[BOUNDARY].add(item.customProperty(WATERSHED))
        if item.customProperty(RESULT, False) and item.customProperty(BOUNDARY, ''):
            owners[BOUNDARY].add(item.customProperty(BOUNDARY))
        if item.customProperty(COURSE, '') and '· cierre libre' in item.name():
            owners[COURSE].add(item.customProperty(COURSE))

    def add_variant(analysis, query):
        owners[BOUNDARY].add(boundary_key(analysis, query))
        for source in (query.dem_path, query.directions_path):
            if (folder := working_directory(source)) is not None:
                jobs.add(folder)

    if dialog is not None:
        for field, role in (('_course_layers', COURSE), ('_terrain_layers', TERRAIN),
                            ('_drainage_layers', DRAINAGE)):
            owner = getattr(getattr(dialog, field, None), 'owner_key', None)
            if owner:
                owners[role].add(owner)
        boundary = getattr(dialog, '_boundary_layers', None)
        owners[BOUNDARY].update(getattr(boundary, '_result_keys', ()))
        if dialog.analysis is not None:
            add_variant(dialog.analysis, dialog.query)
        controller = getattr(dialog, '_resolution_controller', None)
        for variant in getattr(controller, 'variants', {}).values():
            add_variant(variant['analysis'], variant['query'])
        for watershed in getattr(controller, 'watersheds', {}).values():
            if (folder := working_directory(watershed.path)) is not None:
                jobs.add(folder)

    def owned(item):
        return (item.customProperty(WATERSHED, '') or item.customProperty(RESULT, False)
                or any(item.customProperty(key, '') in values for key, values in owners.items()))

    removed, kept = [], []
    for layer in layers:
        terrain_job = (working_directory(layer.customProperty(SOURCE_PROPERTY, '') or layer.source())
                       if layer.customProperty(TERRAIN, '') else None)
        if owned(layer) or terrain_job is not None or layer.id() in reference_ids:
            removed.append(layer)
            folder = terrain_job or working_directory(layer.source())
            if folder is not None:
                jobs.add(folder)
        else:
            kept.append(layer)
    group_ids = {layer.id() for layer in removed}
    affected_groups = [group for group in groups if owned(group) or (
        (group.customProperty(TERRAIN, '') or group.name() == _REFERENCE_GROUP)
        and any(node.layerId() in group_ids for node in group.findLayers()))]
    return removed, kept, affected_groups, jobs, owners[BOUNDARY]


@dataclass(frozen=True)
class DelineationRemoval:
    layer_ids: frozenset
    groups: tuple
    jobs: frozenset
    boundary_keys: frozenset
    retained_jobs: frozenset
    files: FreeBasinFilePlan


def plan_delineation_removal(project, dialog, *, retained_sources=(), retained_boundary=None):
    """Capture superseded results before publishing any of their replacements."""
    removed, kept, groups, jobs, keys = select_delineations(project, dialog)
    if any(layer.isEditable() and (retained_boundary is not None or layer.isModified()) for layer in removed):
        raise ValueError('Guarda o descarta las ediciones pendientes de la divisoria.')
    retained_jobs = {job for source in retained_sources if (job := working_directory(source)) is not None}
    old_jobs = jobs - retained_jobs
    old_keys = keys - {retained_boundary}
    protected = (*(path for path in retained_sources if path), *retained_jobs)
    if source := project.fileName():
        protected += (source,)
    files = plan_free_basin_files(removed, kept, old_jobs, old_keys, protected_paths=protected)
    return DelineationRemoval(frozenset(layer.id() for layer in removed), tuple(groups),
                              frozenset(old_jobs), frozenset(old_keys), frozenset(retained_jobs), files)


def apply_delineation_removal(project, canvas, plan, *, retained_ids=()):
    """Release providers, delete their working files and keep failed removals tracked."""
    kept = set(retained_ids)
    obsolete = plan.layer_ids - kept
    if obsolete or plan.groups:
        canvas.stopRendering()
        project.removeMapLayers([layer_id for layer_id in obsolete if project.mapLayer(layer_id)])
        for group in reversed(plan.groups):
            if (not sip.isdeleted(group) and group.parent() is not None
                    and not any(node.layerId() in kept for node in group.findLayers())):
                ungroup_retired_result(group)
        refresh_canvas(canvas)
    failed = remove_free_basin_files(plan.files)
    jobs = plan.retained_jobs | plan.jobs if failed else plan.retained_jobs
    if jobs:
        project.writeEntry('HidroCAUMAX', PROJECT_ENTRY, sorted(map(str, jobs)))
    else:
        project.removeEntry('HidroCAUMAX', PROJECT_ENTRY)
    if failed and plan.boundary_keys:
        project.writeEntry('HidroCAUMAX', PENDING_BOUNDARIES, sorted(plan.boundary_keys))
    else:
        project.removeEntry('HidroCAUMAX', PENDING_BOUNDARIES)
    _retry_legacy_view_files(project)
    return failed
