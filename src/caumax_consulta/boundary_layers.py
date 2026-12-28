"""Durable, reusable watershed outlines backed by profile-local GeoPackages."""
import hashlib
import json
import math
from pathlib import Path
import re
import time

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QVariant, QTimer
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature,
                       QgsField, QgsFillSymbol, QgsGeometry, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, QgsMessageLog, Qgis)

from .layer_order import (ORDER_PROPERTY, activate_result_group, create_result_group,
                          ensure_results_above_official, retire_other_result_groups)
from .storage_layout import results_directory
from .map_canvas import register_layer

OWNER_PROPERTY = 'HidroCAUMAX/boundary_owner'
KIND_PROPERTY = 'HidroCAUMAX/boundary_kind'
QUERY_PROPERTY = 'HidroCAUMAX/boundary_query'
UPDATED_PROPERTY = 'HidroCAUMAX/boundary_updated_ns'
DEFAULT_COLLAPSED_PROPERTY = 'HidroCAUMAX/boundary_default_collapsed'
DEFAULT_BOUNDARY_TRANSPARENCY = 80
_NAMES = {'original': 'Divisoria original', 'suavizada': 'Divisoria suavizada'}


def boundary_fill_alpha(transparency):
    return round(255 * (100 - transparency) / 100)


def boundary_display_name(analysis):
    """Short, spatial-resolution-only name for our QGIS watershed layers."""
    return (f'HidroCAUMAX · Divisoria '
            f'{float(analysis.cell_width):g}x{float(analysis.cell_height):g} m')


def storage_directory():
    """Use durable QGIS profile data, not the operating system temporary folder."""
    return results_directory('boundaries')


def boundary_key(analysis, query):
    crs = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
    query_crs = getattr(query, 'crs', crs)
    # A downloaded/clipped/TauDEM MDT can have a different cache path while
    # representing the same calculation point and resolution.
    identity = [crs.authid() or crs.toWkt(), query_crs.authid() or query_crs.toWkt(),
                float(query.x), float(query.y), float(analysis.outlet_x), float(analysis.outlet_y),
                float(analysis.cell_width), float(analysis.cell_height)]
    if getattr(query, 'source_kind', '') == 'free_basin':
        identity.append('free_basin')
    return hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode('utf-8')).hexdigest()[:32]


_FINE_RESOLUTIONS = (500., 25., 5.)


def _fine_resolution(width, height):
    try:
        for size in _FINE_RESOLUTIONS:
            if (math.isclose(abs(float(width)), size, rel_tol=0, abs_tol=1e-6)
                    and math.isclose(abs(float(height)), size, rel_tol=0, abs_tol=1e-6)):
                return size
    except (TypeError, ValueError):
        pass
    return None


def _is_25m(width, height):
    return _fine_resolution(width, height) == 25.


def _managed_fine(project):
    for layer in project.mapLayers().values():
        if (not isinstance(layer, QgsVectorLayer) or not layer.isValid()
                or not layer.customProperty(OWNER_PROPERTY, '')
                or layer.customProperty(KIND_PROPERTY) not in _NAMES
                or any(layer.fields().indexFromName(name) < 0 for name in ('RES_X_M', 'RES_Y_M'))
                or layer.featureCount() != 1):
            continue
        feature = next(layer.getFeatures(), None)
        if feature is not None:
            resolution = _fine_resolution(feature['RES_X_M'], feature['RES_Y_M'])
            if resolution is not None:
                yield resolution, layer


def _managed_25m(project):
    for resolution, layer in _managed_fine(project):
        if resolution == 25.:
            yield layer


def _prune_obsolete_files(paths, directories, project):
    """Delete only superseded, unreferenced GeoPackages inside owned stores."""
    if not paths:
        return
    roots = tuple(Path(root).resolve() for root in directories)
    if not roots:
        return
    sources = {str(Path(layer.source().split('|', 1)[0]).resolve())
               for layer in project.mapLayers().values()
               if isinstance(layer, QgsVectorLayer) and layer.providerType() == 'ogr'}
    for raw in sorted(set(paths)):
        path = Path(raw)
        try:
            # A symlink must never bypass the profile-store allowlist.
            if path.is_symlink():
                continue
            actual = path.resolve()
            if (actual.parent not in roots or not re.fullmatch(
                    r'[0-9a-f]{32}_(original|suavizada)\.gpkg', actual.name)
                    or str(actual) in sources or not actual.is_file()
                    or actual.is_symlink()):
                continue
            actual.unlink()
            # These SQLite files, if present, belong to the same retired GPKG.
            for suffix in ('-wal', '-shm'):
                sidecar = Path(str(actual) + suffix)
                if sidecar.is_file() and not sidecar.is_symlink():
                    sidecar.unlink()
        except OSError as error:
            QgsMessageLog.logMessage('No se pudo retirar la divisoria antigua ' +
                                     str(path) + ': ' + str(error),
                                     'HidroCAUMAX', Qgis.Warning)


def _keep_latest_fine(project, preferred):
    """Keep the latest managed 500, 25 AND 5 m outline, one query per size."""
    root = project.layerTreeRoot()
    candidates = list(_managed_fine(project))
    obsolete_ids, obsolete_paths = [], []
    for resolution in _FINE_RESOLUTIONS:
        selected = [layer for size, layer in candidates if size == resolution]
        if not selected or any(layer.isEditable() for layer in selected):
            continue
        def priority(layer):
            try:
                updated = int(layer.customProperty(UPDATED_PROPERTY, '0'))
            except (TypeError, ValueError):
                updated = 0
            node = root.findLayer(layer.id())
            return (layer.id() not in preferred, -updated,
                    not bool(node and node.isVisible()),
                    layer.customProperty(KIND_PROPERTY) != 'original')
        selected.sort(key=priority)
        current = selected[0].customProperty(OWNER_PROPERTY)
        kept = {}
        for layer in selected:
            kind = layer.customProperty(KIND_PROPERTY)
            if layer.customProperty(OWNER_PROPERTY) != current or kind in kept:
                obsolete_ids.append(layer.id())
                if layer.providerType() == 'ogr':
                    obsolete_paths.append(layer.source().split('|', 1)[0])
            else:
                kept[kind] = layer
        for layer in kept.values():
            nodes = [node for node in root.findLayers() if node.layerId() == layer.id()]
            nodes.sort(key=lambda node: (
                node.parent().customProperty(OWNER_PROPERTY) != current,
                not node.isVisible()))
            for node in nodes[1:]:
                node.parent().removeChildNode(node)
    if obsolete_ids:
        project.removeMapLayers(obsolete_ids)
    return obsolete_ids, obsolete_paths


def deduplicate_boundaries(project=None, preferred_ids=(), *, storage_roots=()):
    """Keep the latest managed outlines and apply their initial legend state."""
    project = project or QgsProject.instance()
    root = project.layerTreeRoot()
    preferred = set(preferred_ids)
    candidates = [layer for layer in project.mapLayers().values()
                  if isinstance(layer, QgsVectorLayer) and layer.isValid()
                  and not layer.isEditable() and layer.customProperty(OWNER_PROPERTY, '')
                  and layer.customProperty(KIND_PROPERTY) in _NAMES]
    def priority(layer):
        node = root.findLayer(layer.id())
        return (layer.id() not in preferred, not bool(node and node.isVisible()))
    candidates.sort(key=priority)
    kept = {}
    duplicates = []
    fields = ('TIPO', 'GRADO', 'RES_X_M', 'RES_Y_M', 'X_CIERRE', 'Y_CIERRE')
    for layer in candidates:
        if any(layer.fields().indexFromName(name) < 0 for name in fields):
            continue
        records = list(layer.getFeatures())
        if len(records) != 1:
            continue
        feature = records[0]
        if _fine_resolution(feature['RES_X_M'], feature['RES_Y_M']) is not None:
            continue  # Managed resolutions keep the newest query for each size.
        geometry = QgsGeometry(feature.geometry())
        if geometry.isNull() or geometry.isEmpty():
            continue
        geometry.convertToMultiType()
        geometry.normalize()
        signature = (layer.crs().authid() or layer.crs().toWkt(),
                     str(layer.customProperty(KIND_PROPERTY)),
                     tuple(feature[name] for name in fields), bytes(geometry.asWkb()))
        query = layer.customProperty(QUERY_PROPERTY, '')
        equivalent = next((other for other in kept.get(signature, [])
                           if not query or not other.customProperty(QUERY_PROPERTY, '')
                           or query == other.customProperty(QUERY_PROPERTY)), None)
        if equivalent is not None:
            duplicates.append(layer.id())
        else:
            kept.setdefault(signature, []).append(layer)
    if duplicates:
        project.removeMapLayers(duplicates)
    obsolete_ids, obsolete_paths = _keep_latest_fine(project, preferred)
    for group in reversed(root.findGroups()):
        owner = group.customProperty(OWNER_PROPERTY, '')
        if not owner:
            continue
        if not group.children():
            group.parent().removeChildNode(group)
        elif not group.customProperty(DEFAULT_COLLAPSED_PROPERTY, False) and any(
                node.layer() is not None and node.layer().customProperty(OWNER_PROPERTY) == owner
                for node in group.findLayers()):
            group.setExpanded(False)
            group.setCustomProperty(DEFAULT_COLLAPSED_PROPERTY, True)
    if obsolete_paths:
        # On project opening we also clean the private profile-local store.
        # Never delete external output folders unless an owning controller
        # explicitly supplied their root directory.
        paths = tuple(obsolete_paths)
        directories = (storage_directory(), *tuple(storage_roots))
        # Defer unlink until OGR/QGIS releases the replaced layer.
        QTimer.singleShot(0, lambda: _prune_obsolete_files(paths, directories, project))
    return len(duplicates) + len(obsolete_ids)


def boundary_symbol(kind):
    return QgsFillSymbol.createSimple({
        'style': 'no', 'outline_style': 'solid',
        'outline_color': '190,0,0,220' if kind == 'original' else '0,80,210,255',
        'outline_width': '0.5' if kind == 'original' else '0.75',
        'outline_width_unit': 'MM', 'joinstyle': 'round'})


def _polygon(geometry):
    result = QgsGeometry(geometry)
    if (result.isNull() or result.isEmpty()
            or QgsWkbTypes.geometryType(result.wkbType()) != QgsWkbTypes.PolygonGeometry
            or not result.isGeosValid()):
        raise ValueError('La divisoria debe ser un polígono válido y no vacío.')
    result.convertToMultiType()
    return result


class BoundaryLayers:
    """Show the latest outlines and keep reusable GeoPackages on disk."""
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory is not None else storage_directory()
        self.layers = {}
        self.key = None
        self._result_keys = set()

    @staticmethod
    def _existing(key):
        return {str(layer.customProperty(KIND_PROPERTY)): layer
                for layer in QgsProject.instance().mapLayers().values()
                if isinstance(layer, QgsVectorLayer) and layer.isValid()
                and layer.customProperty(OWNER_PROPERTY) == key
                and layer.customProperty(KIND_PROPERTY) in _NAMES}

    def existing_state(self, analysis, query):
        """Read legend choices before a newly opened dialog applies defaults."""
        layers = self._existing(boundary_key(analysis, query))
        if not layers:
            return None
        root = QgsProject.instance().layerTreeRoot()
        flags = {kind: bool(root.findLayer(layer.id()).itemVisibilityChecked())
                 for kind, layer in layers.items() if root.findLayer(layer.id()) is not None}
        degree = None
        smooth = layers.get('suavizada')
        if smooth is not None:
            feature = next(smooth.getFeatures(), None)
            if feature is not None:
                degree = feature['GRADO']
        return dict(visibility=flags, degree=degree)

    def _open_or_create(self, key, kind, crs, geometry, attributes, *, shapefile=False):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / (key + '_' + kind + ('.shp' if shapefile else '.gpkg'))
        if not path.exists():
            memory = QgsVectorLayer('MultiPolygon', _NAMES[kind], 'memory')
            memory.setCrs(crs)
            memory.dataProvider().addAttributes([
                QgsField('TIPO', QVariant.String), QgsField('GRADO', QVariant.Int),
                QgsField('RES_X_M', QVariant.Double), QgsField('RES_Y_M', QVariant.Double),
                QgsField('X_CIERRE', QVariant.Double), QgsField('Y_CIERRE', QVariant.Double)])
            memory.updateFields()
            feature = QgsFeature(memory.fields())
            feature.setGeometry(geometry)
            feature.setAttributes(attributes)
            ok, _ = memory.dataProvider().addFeatures([feature])
            if not ok:
                raise ValueError('No se puede preparar la divisoria persistente.')
            options = QgsVectorFileWriter.SaveVectorOptions()
            options.driverName = 'ESRI Shapefile' if shapefile else 'GPKG'
            if not shapefile:
                options.layerName = 'divisoria'
            options.fileEncoding = 'UTF-8'
            options.forceMulti = True
            result = QgsVectorFileWriter.writeAsVectorFormatV3(
                memory, str(path), QgsProject.instance().transformContext(), options)
            if result[0] != QgsVectorFileWriter.NoError:
                raise ValueError('No se puede guardar la divisoria persistente: ' + str(result[1]))
        layer = QgsVectorLayer(str(path) + ('' if shapefile else '|layername=divisoria'), _NAMES[kind], 'ogr')
        if not layer.isValid() or layer.crs() != crs:
            raise ValueError('No se puede abrir la divisoria persistente con su CRS.')
        layer.setCustomProperty(OWNER_PROPERTY, key)
        layer.setCustomProperty(KIND_PROPERTY, kind)
        layer.setCustomProperty(ORDER_PROPERTY, 20)
        layer.renderer().setSymbol(boundary_symbol(kind))
        return layer

    @staticmethod
    def _populate(layer, geometry, attributes):
        previous = list(layer.getFeatures())
        if (len(previous) == 1 and bytes(previous[0].geometry().asWkb()) == bytes(geometry.asWkb())
                and [previous[0][name] for name in ('TIPO','GRADO','RES_X_M','RES_Y_M','X_CIERRE','Y_CIERRE')] == attributes):
            return
        if layer.isEditable():
            raise ValueError('Finaliza la edición de la divisoria antes de actualizarla.')
        if not layer.startEditing():
            raise ValueError('No se puede editar la divisoria persistente.')
        try:
            # GeoPackage adds its primary-key field before our attributes.
            indices = [layer.fields().indexFromName(name) for name in
                       ('TIPO', 'GRADO', 'RES_X_M', 'RES_Y_M', 'X_CIERRE', 'Y_CIERRE')]
            if -1 in indices:
                raise ValueError('Los atributos de la divisoria guardada no son compatibles.')
            if len(previous) == 1:
                fid = previous[0].id()
                ok = layer.changeGeometry(fid, geometry)
                ok = all(layer.changeAttributeValue(fid, index, value)
                         for index, value in zip(indices, attributes)) and ok
            else:
                ok = layer.deleteFeatures([feature.id() for feature in previous])
                feature = QgsFeature(layer.fields())
                feature.setGeometry(geometry)
                for index, value in zip(indices, attributes):
                    feature.setAttribute(index, value)
                ok = layer.addFeature(feature) and ok
            if not ok or not layer.commitChanges():
                raise ValueError('No se puede actualizar la divisoria: ' + '; '.join(layer.commitErrors()))
        except Exception:
            layer.rollBack()
            raise
        layer.updateExtents()
        layer.triggerRepaint()

    def update(self, analysis, query, original, smooth=None, *, degree=0, visibility=None):
        project = QgsProject.instance()
        key = boundary_key(analysis, query)
        crs = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
        if not crs.isValid():
            raise ValueError('El CRS de la divisoria no es válido.')
        geometries = {'original': _polygon(original)}
        if smooth is not None:
            geometries['suavizada'] = _polygon(smooth)
        self._result_keys.add(key)
        layers = self._existing(key)
        resolution = _fine_resolution(analysis.cell_width, analysis.cell_height)
        if resolution is not None:
            if any(layer.isEditable() and layer not in layers.values()
                   for size, layer in _managed_fine(project) if size == resolution):
                raise ValueError('Finaliza la edición de la divisoria de '
                                 + format(resolution, 'g') + ' m antes de sustituirla.')
        root = project.layerTreeRoot()
        group = next((node for node in root.children() if node.customProperty(OWNER_PROPERTY) == key), None)
        title = boundary_display_name(analysis)
        updated = str(time.time_ns())
        for kind, geometry in geometries.items():
            attributes = [kind, int(degree) if kind == 'suavizada' else 0,
                          analysis.cell_width, analysis.cell_height, analysis.outlet_x, analysis.outlet_y]
            layer = layers.get(kind)
            if layer is None:
                layer = self._open_or_create(key, kind, crs, geometry, attributes,
                    shapefile=getattr(query, 'source_kind', '') == 'free_basin')
            self._populate(layer, geometry, attributes)
            layer.setCustomProperty(QUERY_PROPERTY, key)
            layer.setCustomProperty(UPDATED_PROPERTY, updated)
            layer.setName(title + (f' · suavizada (grado {int(degree)})'
                                   if kind == 'suavizada' else ''))
            layers[kind] = layer
        # Prepare every geometry before publishing a replacement in the tree.
        # A failed new result must leave the previous loaded result intact.
        if group is None:
            group = create_result_group(project, title, 20)
            group.setCustomProperty(OWNER_PROPERTY, key)
        else:
            group.setName(title)
        for layer in layers.values():
            if project.mapLayer(layer.id()) is None:
                register_layer(project, layer, False)
            if root.findLayer(layer.id()) is None:
                group.addLayer(layer).setExpanded(False)
        self.layers, self.key = layers, key
        self.set_visibility(visibility or {'original': True, 'suavizada': smooth is not None})
        retire_other_result_groups(project, group, OWNER_PROPERTY)
        deduplicate_boundaries(project, [layer.id() for layer in layers.values()],
                               storage_roots=(self.directory,))
        activate_result_group(project, group, OWNER_PROPERTY)
        ensure_results_above_official(project)
        return dict(layers)

    def set_visibility(self, flags):
        root = QgsProject.instance().layerTreeRoot()
        for kind, layer in self.layers.items():
            if sip.isdeleted(layer):
                continue
            node = root.findLayer(layer.id())
            if node is not None and kind in flags:
                node.setItemVisibilityChecked(bool(flags[kind]))

    def set_opacity(self, opacity):
        for layer in self.layers.values():
            if not sip.isdeleted(layer) and layer.opacity() != opacity:
                layer.setOpacity(opacity)
                layer.triggerRepaint()

    def remove(self):
        """Remove this result's outlines, including earlier outlet/resolution variants.

        Keep the stored GeoPackages and unrelated project layers. Groups that
        contain layers added by the user remain in the tree, even if they also
        used to contain one of our outlines.
        """
        project = QgsProject.instance()
        keys = self._result_keys | ({self.key} if self.key else set())
        ids = [layer.id() for layer in project.mapLayers().values()
               if isinstance(layer, QgsVectorLayer)
               and layer.customProperty(OWNER_PROPERTY) in keys
               and layer.customProperty(KIND_PROPERTY) in _NAMES]
        if ids:
            project.removeMapLayers(ids)
        # findGroups also includes groups the user has moved below another one.
        for group in reversed(project.layerTreeRoot().findGroups()):
            if (not sip.isdeleted(group) and group.customProperty(OWNER_PROPERTY) in keys
                    and not group.children()):
                parent = group.parent()
                if parent is not None:
                    parent.removeChildNode(group)
        self.layers = {}
        self.key = None
        self._result_keys.clear()
        return len(ids)
