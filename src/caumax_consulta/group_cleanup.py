"""Review the two result groups before the explicit toolbar cleanup."""
from pathlib import Path
import re
from tempfile import mkdtemp
from weakref import WeakValueDictionary

from qgis.PyQt import sip

from .generated_cleanup import (_family, _plain_file, _protected_sources,
                                _stamp, group_files)
from .po_clip import (CLIP_PATH_PROPERTY, CLIP_VIEW_FILES_PROPERTY,
                      _vrt_uses_crop, retire_crop_files, tracked_crop_files)
from .po_layer_group import NAME as PO_GROUP
from .storage_layout import results_directory


ANIMATION_GROUP = 'HidroCAUMAX · Animación Clark-ModClark'
OWNER = 'HidroCAUMAX/result_group_v1'
_LEGACY_NAMES = {ANIMATION_GROUP: 'animation', PO_GROUP: 'po',
                 'HidroCAUMAX · Umbral P₀': 'po'}
_PO_KEYS = ('soil_basin_clip', 'clc2000_basin_clip', 'igme_hydrogeology_basin_clip',
            'igmeGroups', 'land_cover_wms', 'siose_wms', 'siose_ar',
            'siose_coverage_audit')
_STORES = WeakValueDictionary()


def _belongs(layer, kind):
    if kind == 'animation':
        return bool(layer.customProperty('HidroCAUMAX/clark_modclark', False))
    return (layer.customProperty('HidroCAUMAX/hydrology_clipped') in
            ('po', 'po500', 'po_internal', 'po_siose') or
            any(layer.customProperty('HidroCAUMAX/' + key, '') for key in _PO_KEYS))


def _source(layer):
    if layer.providerType() in ('ogr', 'gdal'):
        return layer.source().split('|', 1)[0]
    return ''


def _references(layer, files):
    """Include duplicates, VRT dependencies and indirect hydrology clips."""
    try:
        source = _source(layer)
        clip = layer.customProperty(CLIP_PATH_PROPERTY, '')
        if any(path and str(Path(path).resolve()) in files for path in (source, clip)):
            return True
        if source and source.lower().endswith('.vrt'):
            return _vrt_uses_crop(Path(source), files)
        return False
    except (OSError, ValueError, RuntimeError):
        return True


class AnimationFrames:
    """Remove only frames we wrote. Never recursively delete the temp folder."""
    def __init__(self, project, timer=None):
        self.name = mkdtemp(prefix='hidroclark-animation-')
        self.project = project
        self.timer = timer
        self.files = {}
        self.keep = False
        _STORES[Path(self.name)] = self
        project.writeProject.connect(self._project_saved)

    def _project_saved(self, *_):
        # A QGS/QGZ can point at the frame shown when the user saved it.
        self.files.clear()

    def remember(self, path):
        self.files[path] = {file: _stamp(file) for file in _family(path) if _plain_file(file)}

    def drop(self, path):
        if self.keep or path not in self.files:
            return
        try:
            files = self.files[path]
            names = {str(file.resolve()) for file in files}
            if any(_references(layer, names) for layer in self.project.mapLayers().values()
                   if _source(layer).lower().endswith('.vrt') or path.name in _source(layer).lower()):
                return
            for file, stamp in files.items():
                if _plain_file(file) and _stamp(file) == stamp and file.stat().st_nlink == 1:
                    file.unlink()
            self.files.pop(path, None)
        except (OSError, RuntimeError, ValueError):
            pass

    def cleanup(self):
        for path in tuple(self.files):
            self.drop(path)
        try:
            Path(self.name).rmdir()  # succeeds only when empty
        except OSError:
            pass


def _working_path(path):
    """Exclude edits, external files, user exports, archives and raw data."""
    whitelist = (
        (('PoRecortes',), r'Po_(?:Cuenca|SIOSE_AR|SIOSE_vista)_[a-f0-9]{32}'
                         r'(?:_[0-9.]+x[0-9.]+|\.recorte|\.classes)?\.tif'),
        (('SuelosRecortes',), r'HYSOGs_[a-f0-9]{32}\.tif'),
        (('CLC2000Recortes',), r'CLC2000_(?:basin|buffer)_[a-f0-9]{32}\.gpkg'),
        (('Permeabilidad_Trabajo',), r'IGME_(?:basin|buffer)_[a-f0-9]{32}\.gpkg'),
        (('boundaries', 'vistas_recortes'), r'vista_[a-f0-9]{32}(?:\.vrt|_alfa\.tif)'),
    )
    return any(path.parent == results_directory(*folder).absolute() and re.fullmatch(pattern, path.name)
               for folder, pattern in whitelist)


class GroupCleanup:
    """Take a snapshot before releasing live dialogs and QGIS providers."""
    def __init__(self, project):
        self.project = project
        self.groups, self.crops, self.frames = [], {}, set()
        self.remove, self.keep = set(), set()
        self.paths = set()
        self._sources = set()
        protected = _protected_sources(project)
        for group in project.layerTreeRoot().findGroups(recursive=True):
            marker = group.customProperty(OWNER, '')
            kind = marker or _LEGACY_NAMES.get(group.name())
            if kind not in ('po', 'animation'):
                continue
            owns = False
            for node in group.findLayers():
                layer = node.layer()
                if layer is None:
                    continue
                if not _belongs(layer, kind):
                    self.keep.add(layer.id())
                    continue
                owns = True
                if layer.isEditable() and layer.isModified():
                    self.keep.add(layer.id())
                    continue
                self.remove.add(layer.id())
                source = _source(layer)
                if not source:
                    continue
                try:
                    path = Path(source)
                    self._sources.add(str(path.resolve()))
                    if kind == 'animation':
                        store = _STORES.get(path.parent)
                        if store and store.project is project and path in store.files:
                            self.frames.add(store)
                    elif not layer.customProperty('HidroCAUMAX/hydrology_edited', False):
                        self._review_crop(layer, path, protected)
                except (OSError, ValueError, RuntimeError):
                    continue
            # A bare name never establishes ownership of a foreign empty group.
            if marker or owns:
                self.groups.append(group)
        for store in self.frames:
            self.paths.update(file for files in store.files.values() for file in files)
        for layer in project.mapLayers().values():
            if self._sources and layer.id() not in self.remove and _references(layer, self._sources):
                self.keep.add(layer.id())

    def _review_crop(self, layer, source, protected):
        clip = Path(layer.customProperty(CLIP_PATH_PROPERTY, '') or source)
        views = layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])
        if source != (Path(views[0]) if views else clip):
            return
        recent = group_files(self.project)
        files = tracked_crop_files(clip, layer, self.project)
        family = {}
        for path in (clip, *(Path(v) for v in views)):
            if not _working_path(path) or not _plain_file(path):
                continue
            name = str(path.resolve())
            self._sources.add(name)
            if name not in files or name in protected or recent.get(name) != _stamp(path):
                continue
            for file in _family(path):
                key = str(file.resolve())
                if (key in files and key not in protected and recent.get(key) == files[key][0]
                        and recent[key] == _stamp(file) and file.stat().st_nlink == 1):
                    family[key] = files[key]
        if family:
            self.crops[source] = family
            self.paths.update(map(Path, family))

    def remove_empty_groups(self):
        for group in reversed(self.groups):
            if not sip.isdeleted(group) and not group.children() and group.parent() is not None:
                group.parent().removeChildNode(group)

    def preserve_frames(self):
        for store in self.frames:
            store.keep = True

    def delete_files(self):
        # A saved project or a file changed while the question was open wins.
        recent = group_files(self.project)
        for store in self.frames:
            store.cleanup()
        for family in self.crops.values():
            try:
                if all(recent.get(name) == stamp and _plain_file(Path(name))
                       and Path(name).stat().st_nlink == 1 for name, (stamp, _) in family.items()):
                    retire_crop_files(family, self.project)
                    for name in family:
                        if not Path(name).exists():
                            recent.pop(name, None)
            except (OSError, ValueError, RuntimeError):
                continue
        return sum(not path.exists() for path in self.paths)
