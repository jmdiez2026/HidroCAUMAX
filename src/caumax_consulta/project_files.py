"""Binary storage for portable projects. Never modify or move a source file."""
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from .basin_archive import MAX_ENTRIES, MAX_INPUT_BYTES
from .session_store import MAX_FILE_BYTES, _no_duplicates

MANIFEST = 'hidrocaumax.json'
FORMAT = 'hidrocaumax-portable'
_PREFIX = 'hc-file:'
_BLOCK = 1024 * 1024
_RASTERS = {'.tif', '.tiff', '.asc', '.img', '.bil', '.dem', '.jp2', '.grd', '.flt',
            '.sdat', '.rst', '.hgt', '.nc', '.bsq', '.bip', '.ers', '.ecw', '.adf'}
_DATA = _RASTERS | {'.shp', '.gpkg', '.geojson'}
_SHAPE = ('.dbf', '.shx', '.prj', '.qpj', '.cpg', '.sbn', '.sbx', '.qix')
_AUX = ('.aux.xml', '.msk', '.ovr', '.shp.xml', '.tfw', '.tifw', '.wld',
        '.prj', '.hdr', '.ige', '.sgrd', '.rdc', '.clr', '.stx')
_MAX_MANIFEST = 2 * MAX_FILE_BYTES
_EPISODE_REQUIRED = {'episodio/estado.json', 'episodio/cuenca.wkb'}
_EPISODE_FILES = _EPISODE_REQUIRED | {
    'episodio/' + name + '.bin' for name in ('rain', 'travel_seconds', 'mask', 'distances', 'po', 'po_ii')
} | {
    'episodio/' + method + '/' + series + '.bin'
    for method in ('clark', 'clark_d8', 'modclark_ki')
    for series in ('q', 'excess_mm', 'arrival', 'time_area')
}


def is_portable(path):
    if not Path(path).is_file():
        return False
    try:
        with ZipFile(path) as archive:
            return MANIFEST in archive.namelist()
    except BadZipFile:
        return False


def _siose_json(path):
    name=Path(path).name.lower()
    return name.endswith('.siose.json') or (name.startswith('siose_ar_wfs_') and name.endswith('.json'))


def _check_name(name):
    if isinstance(name, str) and name in _EPISODE_FILES:
        return
    if not isinstance(name, str) or not re.fullmatch(r'datos/[0-9]{4}/[^/\\:*?"<>|\x00-\x1f]+', name):
        raise ValueError('Ruta de archivo no permitida en el proyecto.')
    leaf = name.rsplit('/', 1)[-1]
    if (len(leaf) > 255 or leaf.endswith((' ', '.')) or PureWindowsPath(leaf).is_reserved()
            or not (leaf.lower().endswith(tuple(_DATA) + _SHAPE + _AUX) or _siose_json(leaf))):
        raise ValueError('Nombre o formato de archivo no permitido en el proyecto.')


def _companions(path):
    ext = path.suffix.lower()
    if ext == '.shp':
        for suffix in _SHAPE:
            yield path.with_suffix(suffix)
        yield Path(str(path) + '.xml')
    if ext in _RASTERS:
        for suffix in ('.msk', '.aux.xml', '.ovr'):
            yield Path(str(path) + suffix)
        for suffix in ('.prj', '.wld', '.tfw', '.tifw', '.hdr', '.ige', '.sgrd', '.rdc', '.clr', '.stx'):
            yield path.with_suffix(suffix)
        if ext in ('.tif', '.tiff') and not path.name.lower().endswith('.classes.tif'):
            yield path.with_suffix('.classes.tif')
        if ext == '.adf':
            yield from path.parent.glob('*.adf')


def _transfer(source, target, limit):
    digest = hashlib.sha256()
    size = 0
    while True:
        chunk = source.read(_BLOCK)
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise ValueError('El tamaño real del archivo no coincide con el proyecto.')
        digest.update(chunk)
        target.write(chunk)
    return size, digest.hexdigest()


class _Collector:
    def __init__(self, archive):
        self.archive = archive
        self.members = {}
        self.parents = {}
        self.files = {}
        self.total = 0

    def _add(self, path, name=None):
        if path in self.members:
            return self.members[path]
        if name is None:
            index = self.parents.setdefault(path.parent, len(self.parents))
            name = f'datos/{index:04d}/{path.name}'
        _check_name(name)
        before = path.stat()
        self.total += before.st_size
        if self.total > MAX_INPUT_BYTES or len(self.files) >= MAX_ENTRIES - 1:
            raise ValueError('El proyecto supera 12 GiB o el límite de archivos admitido.')
        with path.open('rb') as src, self.archive.open(name, 'w', force_zip64=True) as dst:
            size, digest = _transfer(src, dst, before.st_size)
        after = path.stat()
        if (size != before.st_size or after.st_size != size
                or before.st_mtime_ns != after.st_mtime_ns):
            raise ValueError('El archivo cambió mientras se guardaba. Vuelve a intentarlo con ' + str(path))
        self.files[name] = dict(size=size, sha256=digest, mtime_ns=before.st_mtime_ns)
        self.members[path] = name
        return name

    def add_episode(self, directory):
        """Only the fixed Clark members can accompany a re-saved consultation."""
        folder = Path(directory)
        if not folder.is_dir() or folder.is_symlink():
            raise ValueError('No se encuentra el episodio de la cuenca.')
        for name in sorted(_EPISODE_FILES):
            path = folder / name.split('/', 1)[1]
            if path.parent.is_symlink() or path.is_symlink():
                raise ValueError('Enlace no admitido en el episodio de la cuenca.')
            if path.is_file():
                if folder.resolve() not in path.resolve().parents:
                    raise ValueError('Archivo de episodio fuera de la carpeta de la cuenca.')
                self._add(path, name)
        if not _EPISODE_REQUIRED <= self.files.keys():
            raise ValueError('El episodio de la cuenca está incompleto.')

    def reference(self, raw, *, required=False, raster=False, siose_json=False):
        if not isinstance(raw, str) or len(raw) > 32767 or '\0' in raw or raw.startswith(_PREFIX):
            raise ValueError('Referencia de archivo no válida en el proyecto.')
        filename, sep, options = raw.partition('|')
        path = Path(filename)
        if (not path.is_absolute() or filename.replace('\\', '/').startswith(('//', '/vsi'))
                or not (path.suffix.lower() in (_RASTERS if raster else _DATA) or (siose_json and _siose_json(path)))
                or not path.is_file()):
            if required:
                raise ValueError('No se puede incluir el archivo original. Comprueba su ruta y formato.\n' + raw)
            return raw
        if path not in self.members:
            self._add(path)
            for extra in _companions(path):
                if extra.is_file() and not extra.is_symlink():
                    self._add(extra)
        return _PREFIX + self.members[path] + sep + options


def _walk(value, convert, key=''):
    """Only GIS file fields are inputs. Do not copy arbitrary text entered by users."""
    if key == 'hidromet':
        # All imported data is embedded JSON. Its metadata cannot name GIS inputs.
        return value
    if isinstance(value, dict):
        if key=='po_siose_info':
            # SIOSE has historically called its paths 'log' and 'clip'.
            # Keep them out of the generic text walker, but embed these
            # specific calculation dependencies. A retired preview is optional.
            mapped={}
            for k,v in value.items():
                if k in ('log','wfs_cache_path') and isinstance(v,str) and v:
                    mapped[k]=convert(v,siose_json=True)
                elif k=='clip' and isinstance(v,str) and v:
                    mapped[k]=convert(v,raster=True)
                else:
                    mapped[k]=_walk(v,convert,k)
            return mapped
        return {k: _walk(v, convert, k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_walk(v, convert, key) for v in value]
    if isinstance(value, str) and value and isinstance(key, str) and (key.endswith(('_path', '_paths')) or key == 'path'):
        return convert(value, required=key in ('edited_clip_path', 'path', 'buffer_path', 'clip_path'))
    return value


def _map_references(payload, convert):
    settings = dict(payload['settings'])
    if settings:
        settings['layers'] = {key: convert(value, required=True, raster=True)
                              for key, value in settings['layers'].items()}
    return dict(payload, settings=settings, session=_walk(payload['session'], convert),
                panels=_walk(payload['panels'], convert), map=_walk(payload['map'], convert))


def write_archive(destination, payload, *, episode_dir=None):
    """Stream each input once and replace the previous project only after success."""
    destination = Path(destination)
    if not destination.parent.is_dir() or destination.is_symlink() or destination.is_dir():
        raise ValueError('Destino de proyecto incorrecto.')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.hc-', suffix='.tmp',
                                         delete=False) as handle:
            temporary = Path(handle.name)
            with ZipFile(handle, 'w', compression=ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
                collect = _Collector(archive)
                data = _map_references(payload, collect.reference)
                if episode_dir is not None:
                    collect.add_episode(episode_dir)
                if len({k.casefold() for k in collect.files}) != len(collect.files):
                    raise ValueError('Hay dos archivos con nombres iguales en la misma carpeta.')
                document = dict(format=FORMAT, version=1, files=collect.files, **data)
                raw = json.dumps(document, allow_nan=False, ensure_ascii=False,
                                 separators=(',', ':')).encode('utf-8')
                if len(raw) > _MAX_MANIFEST:
                    raise ValueError('Se ha superado el límite de información del proyecto.')
                archive.writestr(MANIFEST, raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
        temporary = None
        return destination
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _manifest(archive):
    entries = archive.infolist()
    if (len(entries) > MAX_ENTRIES or len({i.filename.casefold() for i in entries}) != len(entries)
            or sum(i.file_size for i in entries if i.filename != MANIFEST) > MAX_INPUT_BYTES):
        raise ValueError('Proyecto demasiado grande o con archivos duplicados.')
    for info in entries:
        if (info.filename != info.orig_filename or stat.S_ISLNK(info.external_attr >> 16)
                or info.flag_bits & 1 or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
            raise ValueError('Entrada de proyecto no admitida.')
        if info.filename != MANIFEST:
            _check_name(info.filename)
    if MANIFEST not in archive.namelist() or archive.getinfo(MANIFEST).file_size > _MAX_MANIFEST:
        raise ValueError('No se encuentra una ficha de proyecto válida.')
    episode = _EPISODE_FILES.intersection(archive.namelist())
    if episode and not _EPISODE_REQUIRED <= episode:
        raise ValueError('El episodio de la cuenca está incompleto.')
    def invalid(_):
        raise ValueError('Número no válido en el proyecto.')
    data = json.loads(archive.read(MANIFEST).decode('utf-8'), object_pairs_hook=_no_duplicates,
                      parse_constant=invalid)
    if (not isinstance(data, dict) or set(data) != {'format', 'version', 'files', 'session',
            'map', 'settings', 'panels', 'tab'} or data['format'] != FORMAT or data['version'] != 1
            or not all(isinstance(data[key], dict) for key in ('session','files','map','settings','panels'))
            or type(data['tab']) is not int or not -1 <= data['tab'] <= 20
            or set(data['files']) != set(archive.namelist()) - {MANIFEST}):
        raise ValueError('El inventario del proyecto HidroCAUMAX no es válido.')
    for name, rec in data['files'].items():
        if (not isinstance(rec, dict) or type(rec.get('size')) is not int
                or rec['size'] != archive.getinfo(name).file_size or type(rec.get('mtime_ns')) is not int
                or not isinstance(rec.get('sha256'), str)
                or not re.fullmatch('[a-f0-9]{64}', rec['sha256'])):
            raise ValueError('Inventario de archivos incorrecto.')
    return data


def _extract_verified(archive, folder, name, record):
    """Extract one entry from a validated project inventory into private storage."""
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(name) as src, target.open('xb') as dst:
        size, digest = _transfer(src, dst, record['size'])
    if size != record['size'] or digest != record['sha256']:
        raise ValueError('La copia del proyecto no coincide con el original de ' + target.name)
    os.utime(target, ns=(record['mtime_ns'], record['mtime_ns']))


def read_archive(path, folder):
    """Extract verified entries only into the caller's new, private directory."""
    try:
        with ZipFile(path) as archive:
            data = _manifest(archive)
            def relocate(raw, *, required=False, raster=False, siose_json=False):
                if not raw.startswith(_PREFIX):
                    if required:
                        raise ValueError('El proyecto contiene una referencia externa sin incrustar.')
                    return raw
                name, sep, options = raw[len(_PREFIX):].partition('|')
                if (not name.startswith('datos/') or name not in data['files']
                        or not (Path(name).suffix.lower() in (_RASTERS if raster else _DATA) or (siose_json and _siose_json(name)))
                        or (raster and sep)):
                    raise ValueError('Falta el archivo de una de las capas guardadas.')
                return str(folder / name) + sep + options
            result = _map_references(data, relocate)
            for name, rec in data['files'].items():
                _extract_verified(archive, folder, name, rec)
            return result
    except (BadZipFile, AttributeError, TypeError, RecursionError, KeyError, OverflowError) as error:
        raise ValueError('Archivo de proyecto incompleto o dañado.') from error
