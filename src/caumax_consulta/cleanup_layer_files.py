"""Disk portion of an explicit, reviewed toolbar cleanup. Never scan a directory."""
from pathlib import Path
import os
import re
import sqlite3
import stat
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree


_RASTERS = {'.tif', '.tiff', '.vrt', '.asc', '.img', '.jpg', '.jpeg', '.png', '.jp2', '.bil'}
_VECTORS = {'.shp', '.dbf', '.geojson', '.gpkg', '.kml', '.gml', '.csv', '.gpx', '.fgb'}
_SHAPE = ('.shx', '.dbf', '.prj', '.qpj', '.cpg', '.qix', '.sbn', '.sbx', '.shp.xml')
_WORLD = {'.tif': '.tfw', '.tiff': '.tfw', '.jpg': '.jgw', '.jpeg': '.jgw', '.png': '.pgw'}
_CLIP = 'HidroCAUMAX/hydrology_clip_path'
_VIEWS = 'HidroCAUMAX/hydrology_clip_view_files'


class _Plan(tuple):
    """Keep the identities approved by the user with the immutable list of paths."""
    def __new__(cls, root, families):
        obj = super().__new__(cls, sorted({p for group in families for p in group}))
        obj.root = root
        obj.families = families
        return obj


def _local(path):
    # Reject UNC, device paths, alternate streams, relative paths and mapped network drives.
    if (not path.is_absolute() or str(path).startswith(('\\\\', '//')) or
            any(part == '..' or ':' in part for part in path.parts[1:])):
        return False
    if os.name == 'nt':
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6)
    return True


def _plain(path, *, folder=False):
    """Test components in order, before looking through a link or junction."""
    if not _local(path):
        return None
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            return None
    if folder:
        return stat.S_ISDIR(info.st_mode)
    if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
    return None


def _inside(path, root):
    return (path != root and root.parent != root and path.is_relative_to(root)
            and _local(path) and not any(p.endswith(('.', ' ')) for p in path.parts[1:]))


def _source(layer):
    provider = layer.providerType()
    if provider not in ('ogr', 'gdal', 'delimitedtext', 'spatialite'):
        return None, None
    raw, *options = layer.source().split('|')
    table = next((opt[10:] for opt in options if opt.lower().startswith('layername=')), None)
    if provider == 'delimitedtext' or raw.lower().startswith('file:'):
        url = urlsplit(raw)
        if url.scheme != 'file' or url.netloc:
            return None, None
        raw = unquote(url.path)
        if os.name == 'nt':
            raw = raw.removeprefix('/')
    elif provider == 'spatialite':
        from qgis.core import QgsDataSourceUri
        uri = QgsDataSourceUri(raw)
        raw, table = uri.database(), uri.table()
    elif raw.upper().startswith('GPKG:'):
        from qgis.core import QgsProviderRegistry
        uri = QgsProviderRegistry.instance().decodeUri(provider, raw)
        raw, table = uri.get('path') or '', uri.get('layerName')
    path = Path(raw)
    if not _local(path):
        return None, None
    return path, table


def _family(path):
    yield path
    suffix = path.suffix.lower()
    if suffix == '.shp':
        for extra in _SHAPE:
            yield path.with_suffix(extra)
    elif suffix in _RASTERS:
        for extra in ('.aux.xml', '.ovr', '.msk', '.msk.ovr'):
            yield Path(str(path) + extra)
        if suffix in _WORLD:
            yield path.with_suffix(_WORLD[suffix])
        if suffix in ('.asc', '.bil'):
            yield path.with_suffix('.prj')
    elif suffix == '.csv':
        yield path.with_suffix('.csvt')


def _package_has_journal(path):
    for suffix in ('-wal', '-journal', '-shm'):
        try:
            path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        return True
    return False


def _whole_package(path, selected):
    # A connection or an unfinished transaction can hide changes from an immutable reader.
    if _package_has_journal(path):
        return False
    db = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        tables = {r[0] for r in db.execute('SELECT table_name FROM gpkg_contents')}
        # QGIS projects and non-spatial user tables need not be in gpkg_contents.
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"):
            if name in tables or name.startswith(('gpkg_', 'sqlite_')):
                continue
            if not any(name.startswith('rtree_' + table + '_') for table in tables):
                return False
        return bool(tables) and (tables <= selected or (len(tables) == 1 and None in selected))
    finally:
        db.close()


def _dependencies(path):
    """Read VRT links as data only, without invoking remote GDAL sources."""
    if not _plain(path) or path.stat().st_size > 16 * 1024**2:
        raise ValueError('No se pudo verificar un ráster virtual protegido.')
    xml = ElementTree.parse(path)
    for elem in xml.iter():
        if elem.tag in ('SourceFilename', 'SourceDataset', 'SrcDataSource') and elem.text:
            ref = Path(elem.text)
            if not ref.is_absolute():
                ref = path.parent / ref
            ref = Path(os.path.normpath(ref))
            if _local(ref):
                yield ref


def _clip_dependencies(layer, path, root):
    """Only follow verified links from the plugin's own masked preview."""
    if (path.parent != root / 'boundaries' / 'vistas_recortes'
            or not re.fullmatch(r'vista_[a-f0-9]{32}\.vrt', path.name)
            or not hasattr(layer, 'customProperty')):
        return
    views = layer.customProperty(_VIEWS, []) or ()
    if not views or Path(views[0]) != path:
        return
    linked = set(_dependencies(path))
    mask = path.with_name(path.stem + '_alfa.tif')
    if mask in linked and mask in map(Path, views[1:]):
        yield mask
    clip = Path(layer.customProperty(_CLIP, '') or '')
    if (clip.parent == root / 'PoRecortes' and clip in linked
            and re.fullmatch(r'Po_(?:Cuenca|SIOSE_AR|SIOSE_vista)_[a-f0-9]{32}'
                             r'(?:_[0-9.]+x[0-9.]+|\.recorte|\.classes)?\.tif', clip.name)):
        yield clip


def _protected(layers, protected_paths):
    pending = [Path(p) for p in protected_paths]
    for layer in layers:
        path, _ = _source(layer)
        if path is not None:
            pending.append(path)
        if hasattr(layer, 'customProperty'):
            clip = layer.customProperty(_CLIP, '')
            if clip:
                pending.append(Path(clip))
            pending.extend(Path(v) for v in (layer.customProperty(_VIEWS, []) or ()))
    protected = set()
    while pending:
        path = pending.pop()
        if path in protected or not _local(path):
            continue
        # A retained layer can point through a local alias to a candidate.
        path = path.resolve()
        if path in protected:
            continue
        protected.update(_family(path))
        if path.suffix.lower() == '.vrt' and path.exists():
            pending.extend(_dependencies(path))
    return protected


def plan_layer_files(removed_layers, kept_layers, root, *, protected_paths=()):
    """Return only verified source files and sidecars inside the specific results root."""
    root = Path(root)
    try:
        if root.parent == root or not _plain(root, folder=True):
            return _Plan(root, [])
        protected = _protected(kept_layers, protected_paths)
    except (OSError, RuntimeError, TypeError, ValueError, ElementTree.ParseError):
        return _Plan(root, [])
    datasets = {}
    for layer in removed_layers:
        try:
            path, table = _source(layer)
            if path is None or not _inside(path, root) or path.suffix.lower() not in _RASTERS | _VECTORS:
                continue
            datasets.setdefault(path, set()).add(table)
            for linked in _clip_dependencies(layer, path, root):
                datasets.setdefault(linked, set()).add(None)
        except (OSError, RuntimeError, TypeError, ValueError, ElementTree.ParseError):
            continue
    return _plan_datasets(datasets, root, protected)


def _plan_datasets(datasets, root, protected, *, package_check=_whole_package):
    """Record current identities of checked datasets and their file families."""
    families = []
    for path, selected in datasets.items():
        try:
            if not _inside(path, root) or path in protected or not _plain(path):
                continue
            if path.suffix.lower() == '.gpkg' and not package_check(path, selected):
                continue
            family = {}
            for file in _family(path):
                try:
                    stamp = _plain(file)
                except FileNotFoundError:
                    continue
                if not stamp or file in protected or file.resolve() in protected:
                    break
                family[file] = stamp
            else:
                if path in family:
                    families.append(family)
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            continue
    return _Plan(root, families)


def remove_layer_files(paths, root):
    """Once providers close, delete only unchanged files in the exact reviewed plan."""
    root = Path(root)
    if not isinstance(paths, _Plan) or root != paths.root:
        return tuple(paths)
    pending = set(paths)
    for family in paths.families:
        try:
            main = next(iter(family))
            remaining = {}
            for path, stamp in family.items():
                if path not in pending or not _inside(path, root):
                    continue
                try:
                    remaining[path] = _plain(path)
                except FileNotFoundError:
                    # The provider may already have removed its files on close.
                    pending.discard(path)
            if any(family[p] != stamp for p, stamp in remaining.items()):
                continue
            if main in remaining and main.suffix.lower() == '.gpkg' and _package_has_journal(main):
                continue
            for path, stamp in remaining.items():
                try:
                    if _plain(path) != stamp:
                        break
                    path.unlink()
                except FileNotFoundError:
                    pass
                pending.discard(path)
        except (OSError, ValueError, RuntimeError):
            continue
    return tuple(sorted(pending))
