"""Owned QGIS background layers for the active native DEM."""
import math
from pathlib import Path
from uuid import uuid4

from qgis.PyQt import sip
from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsProject, QgsWkbTypes

from .layer_order import (create_result_group, ensure_results_above_official, retire_other_result_groups,
                          ungroup_retired_result)
from .dem_display import apply_terrain_style, RESOLUTION_PROPERTY, SOURCE_PROPERTY
from .map_canvas import register_layer


_BASIN_BOUNDS_PROPERTY = 'hidrocaumax/dem_basin_bounds'
_BASIN_CRS_PROPERTY = 'hidrocaumax/dem_basin_crs'
_TERRAIN_OWNER = 'HidroCAUMAX/terrain_owner'


def _native_resolution(width, height):
    return math.isclose(abs(float(width)), 500.) and math.isclose(abs(float(height)), 500.)


def remove_native_terrain(project=None):
    """Retire our obsolete 500 m background, preserving source data and user layers."""
    project = project or QgsProject.instance()
    root = project.layerTreeRoot()
    ids = []
    for layer in project.mapLayers().values():
        resolution = layer.customProperty(RESOLUTION_PROPERTY, [])
        try:
            native = len(resolution) == 2 and _native_resolution(*resolution)
        except (TypeError, ValueError):
            native = False
        if layer.customProperty(_TERRAIN_OWNER, '') and native:
            ids.append(layer.id())
    groups = [g for g in root.findGroups() if g.customProperty(_TERRAIN_OWNER, '') and (
        any(n.layerId() in ids for n in g.findLayers()) or
        g.name() == 'HidroCAUMAX · MDT 500 × 500 m · Relieve')]
    project.removeMapLayers(ids)
    for group in reversed(groups):
        if sip.isdeleted(group) or group.parent() is None:
            continue
        parent = group.parent()
        index = parent.children().index(group)
        for child in list(group.children()):
            parent.insertChildNode(index, child.clone())
            index += 1
        parent.removeChildNode(group)
    return len(ids)


def _basin_context(analysis):
    """Return the active basin bounds in their own CRS, never a guessed extent."""
    raw = getattr(analysis, 'geometry_wkb', None)
    wkt = getattr(analysis, 'crs_wkt', None)
    if raw is None or not wkt:
        return None
    try:
        geometry = QgsGeometry()
        geometry.fromWkb(bytes(raw))
        if (geometry.isNull() or geometry.isEmpty()
                or QgsWkbTypes.geometryType(geometry.wkbType()) != QgsWkbTypes.PolygonGeometry
                or not geometry.isGeosValid()
                or not QgsCoordinateReferenceSystem.fromWkt(str(wkt)).isValid()):
            return None
        extent = geometry.boundingBox()
        bounds = [extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()]
        if (not all(math.isfinite(value) for value in bounds)
                or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]):
            return None
        return bounds, str(wkt)
    except (RuntimeError, TypeError, ValueError, OverflowError):
        return None


def _set_basin_context(layers, context):
    if context is None:
        return
    bounds, wkt = context
    for layer in layers:
        if sip.isdeleted(layer):
            continue
        for key, value in ((_BASIN_CRS_PROPERTY, wkt), (_BASIN_BOUNDS_PROPERTY, bounds)):
            if layer.customProperty(key) != value:
                # QGIS emits customPropertyChanged(key) and persists the value
                # in project files. Listeners can debounce both context fields.
                layer.setCustomProperty(key, value)


def _retire_free_terrain(project, active, current_layers=()):
    from .free_basin_cleanup import RESULT, working_directory
    from .free_relief_files import RELIEF_FILE_PROPERTY, plan_relief_files, remove_relief_files

    root = project.layerTreeRoot()
    active_ids = {layer.id() for layer in current_layers}
    removed, kept = [], []
    for layer in project.mapLayers().values():
        eligible = False
        if layer.customProperty(_TERRAIN_OWNER, ''):
            source = layer.customProperty(SOURCE_PROPERTY, '') or layer.source()
            eligible = (layer.customProperty(RESULT, False) or layer.customProperty(RELIEF_FILE_PROPERTY, False)
                        or working_directory(source) is not None)
        (removed if eligible and layer.id() not in active_ids else kept).append(layer)
    ids = {layer.id() for layer in removed}
    groups = [group for group in root.findGroups(recursive=True) if group is not active
              and group.customProperty(_TERRAIN_OWNER, '')
              and (group.customProperty(RESULT, False) or any(node.layerId() in ids for node in group.findLayers()))]
    files = plan_relief_files(removed, kept) if removed else None
    del removed, kept
    project.removeMapLayers(list(ids))
    for group in reversed(groups):
        ungroup_retired_result(group)
    return remove_relief_files(files) if files is not None else ()


class TerrainLayers:
    """Keep the active colored DEM and hillshade as normal project layers."""

    def __init__(self, iface, retain_variants=False):
        self.iface = iface
        self.owner_key = uuid4().hex
        self.layers = []
        self._group = None
        self._signature = None
        self._resolution = None
        self.note = ''
        self.retain_variants = bool(retain_variants)
        self._variants = {}

    def _discard_layers(self):
        project = QgsProject.instance()
        for layer in self.layers:
            if (not sip.isdeleted(layer)
                    and layer.customProperty(_TERRAIN_OWNER) == self.owner_key
                    and project.mapLayer(layer.id()) is layer):
                project.removeMapLayer(layer.id())
        self.layers = []
        self._signature = None

    def _select_retained_variant(self, project, group, layers, signature, resolution, *, free_basin):
        if self._resolution != resolution or self._group is None or sip.isdeleted(self._group):
            for node in group.findLayers():
                node.setItemVisibilityChecked(True)
            # Keep the child layers ready for a single manual group toggle.
            group.setItemVisibilityChecked(False)
        elif self._group is not group:
            # A new source at the same resolution (e.g. after generating D8)
            # inherits the display choices without reactivating a hidden group.
            for old, new in zip(self.layers, layers):
                node = None if sip.isdeleted(old) else self._group.findLayer(old.id())
                replacement = group.findLayer(new.id())
                if node is not None and replacement is not None:
                    replacement.setItemVisibilityChecked(node.itemVisibilityChecked())
            visible = self._group.itemVisibilityChecked()
            group.setItemVisibilityChecked(visible)
        self.layers, self._group, self._signature = layers, group, signature
        self._resolution = resolution
        if free_basin:
            if _retire_free_terrain(project, group, layers):
                self.note = 'El archivo del relieve anterior sigue en uso y se ha conservado.'
        else:
            retire_other_result_groups(project, group, _TERRAIN_OWNER)
        self._variants = {signature[:3]: dict(layers=layers, group=group)}
        return list(layers)

    def update(self, analysis, query):
        project = QgsProject.instance()
        ensure_results_above_official(project)
        context = _basin_context(analysis)
        # Retained backgrounds follow the active basin's styling window.
        existing = list(self.layers)
        for variant in self._variants.values():
            existing.extend(variant['layers'])
        for layer in existing:
            if not sip.isdeleted(layer) and project.mapLayer(layer.id()) is layer:
                apply_terrain_style(layer)
        _set_basin_context((layer for layer in existing
                            if not sip.isdeleted(layer)
                            and layer.customProperty(_TERRAIN_OWNER) == self.owner_key
                            and project.mapLayer(layer.id()) is layer), context)
        resolution = (analysis.cell_width, analysis.cell_height)
        free_basin = getattr(query, 'source_kind', '') == 'free_basin'
        if _native_resolution(*resolution) and not free_basin:
            remove_native_terrain(project)
            if self.retain_variants:
                retire_other_result_groups(project, None, _TERRAIN_OWNER)
                self._variants.clear()
            self._resolution = resolution
            self.layers, self._group, self._signature, self.note = [], None, None, ''
            return []
        path = Path(query.dem_path)
        self.note = ''
        if not path.is_file():
            if not self.retain_variants and not free_basin:
                self._discard_layers()
            else:
                if free_basin:
                    _retire_free_terrain(project, None)
                    self._variants.clear()
                self.layers, self._group, self._signature = [], None, None
                self._resolution = None
            self.note = ('La consulta conserva los resultados y su captura; el MDT no está '
                         'disponible para volver a dibujar el relieve en el mapa.')
            return []
        stat = path.stat()
        elevation_range = (analysis.z_min, analysis.z_max)
        signature = (str(path.resolve()), stat.st_size, stat.st_mtime_ns, elevation_range)
        if self.retain_variants or free_basin:
            key = signature[:3]
            previous = self._variants.get(key)
            if previous and not sip.isdeleted(previous['group']) and all(
                                not sip.isdeleted(layer) and project.mapLayer(layer.id()) is layer
                                for layer in previous['layers']):
                return self._select_retained_variant(project, previous['group'], previous['layers'],
                                                     signature, resolution, free_basin=free_basin)
            from .dem_display import build_terrain_layers
            display = None
            if free_basin:
                from .free_basin_cleanup import RESULT
                from .free_relief_files import RELIEF_FILE_PROPERTY, create_relief_file
                try:
                    display = create_relief_file(path)
                except (OSError, RuntimeError, ValueError):
                    self.note = 'No se pudo crear el archivo de relieve. QGIS usa el MDT directamente.'
            try:
                layers = build_terrain_layers(str(path), elevation_range=elevation_range, display_path=display)
            except Exception:
                if display is not None:
                    display.unlink(missing_ok=True)
                raise
            _set_basin_context(layers, context)
            group = create_result_group(project,
                f'HidroCAUMAX · MDT {analysis.cell_width:g} × {analysis.cell_height:g} m · Relieve', 30)
            group.setCustomProperty(_TERRAIN_OWNER, self.owner_key)
            if free_basin:
                group.setCustomProperty(RESULT, True)
            group.setExpanded(False)
            group.setItemVisibilityChecked(False)
            for index, layer in enumerate(layers):
                layer.setCustomProperty(_TERRAIN_OWNER, self.owner_key)
                if free_basin:
                    layer.setCustomProperty(RESULT, True)
                    if display is not None:
                        layer.setCustomProperty(RELIEF_FILE_PROPERTY, True)
                register_layer(project, layer, False)
                node = group.insertLayer(index, layer)
                node.setItemVisibilityChecked(False)
                node.setExpanded(False)
            ensure_results_above_official(project)
            return self._select_retained_variant(project, group, layers, signature, resolution,
                                                 free_basin=free_basin)
        if self._resolution != resolution and self._group is not None and not sip.isdeleted(self._group):
            self._group.setItemVisibilityChecked(False)
        self._resolution = resolution
        if (signature == self._signature and len(self.layers) == 2
                and all(not sip.isdeleted(layer) and project.mapLayer(layer.id()) is layer
                        for layer in self.layers)):
            return list(self.layers)
        from .dem_display import build_terrain_layers
        # Build first so a bad raster does not remove a valid current background.
        layers = build_terrain_layers(str(path), elevation_range=elevation_range)
        _set_basin_context(layers, context)
        self._discard_layers()
        if self._group is None or sip.isdeleted(self._group):
            self._group = create_result_group(project, 'HidroCAUMAX · MDT y relieve', 30)
            self._group.setCustomProperty(_TERRAIN_OWNER, self.owner_key)
            self._group.setExpanded(False)
            self._group.setItemVisibilityChecked(False)
        self._group.setName(f'HidroCAUMAX · MDT {analysis.cell_width:g} × {analysis.cell_height:g} m · Relieve')
        for index, layer in enumerate(layers):
            layer.setCustomProperty(_TERRAIN_OWNER, self.owner_key)
            register_layer(project, layer, False)
            node = self._group.insertLayer(index, layer)
            node.setItemVisibilityChecked(False)
            node.setExpanded(False)
        self.layers = layers
        self._signature = signature
        ensure_results_above_official(project)
        return list(layers)

    def remove(self):
        """Explicit cleanup; normal dialog closure keeps the GIS result."""
        if self.retain_variants:
            for item in list(self._variants.values()):
                self.layers, self._group = item['layers'], item['group']
                self._discard_layers()
                if self._group is not None and not sip.isdeleted(self._group) and not self._group.children():
                    self._group.parent().removeChildNode(self._group)
            self._variants.clear()
            self._group = None
            self._resolution = None
            return
        self._discard_layers()
        if self._group is not None and not sip.isdeleted(self._group) and not self._group.children():
            self._group.parent().removeChildNode(self._group)
        self._group = None
