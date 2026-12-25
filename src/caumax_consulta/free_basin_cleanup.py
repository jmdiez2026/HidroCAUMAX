"""Select only the free delineations that belong to the current QGIS project."""

from collections import defaultdict
from pathlib import Path
import re

from qgis.PyQt import sip
from qgis.core import QgsApplication, QgsProject, QgsTask, QgsVectorLayer, QgsWkbTypes

from .boundary_layers import OWNER_PROPERTY as BOUNDARY, boundary_key
from .dem_display import SOURCE_PROPERTY
from .delineation_cleanup import refresh_canvas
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


def remove_delineation_layers(project, layer_ids, groups, canvas):
    canvas.stopRendering()
    project.removeMapLayers([layer_id for layer_id in layer_ids if project.mapLayer(layer_id)])
    for group in reversed(groups):
        if not sip.isdeleted(group) and group.parent() is not None and not group.children():
            group.parent().removeChildNode(group)
    refresh_canvas(canvas)
