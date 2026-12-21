"""Add an editable Clark run to the same portable project as its basin."""
from contextlib import contextmanager
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .basin_archive import MAX_INPUT_BYTES
from .clark_episode_archive import write_episode
from .project_files import (FORMAT, MANIFEST, _manifest, _MAX_MANIFEST, _EPISODE_FILES, _extract_verified,
                            _companions, _map_references, _PREFIX)

_STANDALONE = {'format': 'hidrocaumax-clark', 'version': 1}
_LEGACY_BASIN = 'proyecto/cuenca.hidrocuenca'


def file_stamp(path):
    stat = Path(path).stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def project_has_episode(path, *, standalone_only=False):
    with ZipFile(path) as archive:
        if not any(name.startswith('episodio/') for name in archive.namelist()):
            return False
        return not standalone_only or _manifest(archive)['session'] == _STANDALONE


def check_basin(project, context):
    """Match the exact native geometry, grid and outlet before pairing a saved episode."""
    if project['session'] == _STANDALONE:
        if any(not name.startswith('episodio/') for name in project['files']):
            raise ValueError('El episodio sin consulta contiene datos de otro proyecto.')
        return
    basin = project['session']['analysis']['basin']
    analysis = context.analysis
    if (base64.b64decode(basin['geometry_wkb'], validate=True) != bytes(analysis.geometry_wkb)
            or any(basin[key] != getattr(analysis, key) for key in
                   ('crs_wkt', 'cell_width', 'cell_height', 'area_m2', 'cell_count', 'outlet_x', 'outlet_y'))):
        raise ValueError('La cuenca del proyecto y la del hidrograma no coinciden.')


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Guardado cancelado.')


@contextmanager
def _native_source(source):
    """Read native projects directly and recover the original inside older Clark exports."""
    if source is not None:
        with ZipFile(source) as archive:
            if MANIFEST in archive.namelist():
                yield archive, _manifest(archive)
                return
            if Path(source).suffix.lower() != '.zip':
                raise ValueError('Falta el proyecto de cuenca original.')
            if _LEGACY_BASIN in archive.namelist():
                info = archive.getinfo(_LEGACY_BASIN)
                if info.compress_type != ZIP_STORED or info.file_size > MAX_INPUT_BYTES:
                    raise ValueError('El proyecto adjunto del episodio no es válido.')
                with archive.open(info) as stream, ZipFile(stream) as nested:
                    yield nested, _manifest(nested)
                return
    # A legacy calculation can have a complete Clark grid without a native IC-5.2
    # consultation. Keep its basin geometry and inputs without inventing a query.
    yield None, dict(format=FORMAT, version=1, files={}, session=_STANDALONE,
                     map={}, settings={}, panels={}, tab=-1)


def _referenced_members(project):
    """Include sidecars of every embedded input, without accessing local paths."""
    used = set()

    def remember(raw, **kwargs):
        if raw.startswith(_PREFIX):
            name = raw[len(_PREFIX):].partition('|')[0]
            if name not in project['files']:
                raise ValueError('Falta el archivo de una de las capas guardadas.')
            used.add(name)
        return raw

    _map_references(project, remember)
    adf_dirs = set()
    for name in tuple(used):
        path = PurePosixPath(name)
        if path.suffix.lower() == '.adf':
            # Arc/Info grids comprise all .adf members in their own directory.
            adf_dirs.add(path.parent)
        else:
            used.update(str(item) for item in _companions(path))
    for name in project['files']:
        if name.lower().endswith('.adf') and PurePosixPath(name).parent in adf_dirs:
            used.add(name)
    return used


def _keep_active_resolution(project, context):
    """A previous portable basin can contain several historical MDT runs."""
    state = project['session'].get('resolution_state')
    if not state:
        return
    from .project_map import keep_active_map
    from .project_panels import _identity
    from .session_store import active_resolution_state
    panels = project['panels'].get('variants', {})
    current = active_resolution_state(state)
    if len(state['variants']) > 1 or len(panels) > 1:
        before = _referenced_members(project)
        keep_active_map(project['map'], project['session'], context.analysis, context.fingerprint)
        if panels:
            active = _identity(context.analysis)
            project['panels']['variants'] = {active: panels[active]} if active in panels else {}
        project['session']['resolution_state'] = current
        # A discarded DEM can be a required native input or a map layer too.
        for name in before - _referenced_members(project):
            project['files'].pop(name, None)
    else:
        project['session']['resolution_state'] = current


def _copy_verified(original, archive, name, record, cancelled):
    digest = hashlib.sha256()
    size = 0
    with original.open(name) as src, archive.open(name, 'w', force_zip64=True) as dst:
        while True:
            _check(cancelled)
            block = src.read(1024**2)
            if not block:
                break
            digest.update(block)
            size += len(block)
            dst.write(block)
    if size != record['size'] or digest.hexdigest() != record['sha256']:
        raise ValueError('El archivo de la cuenca está dañado: ' + name)


def save_project(destination, source, source_stamp, target_stamp, context, grid, result, state,
                 cancelled=lambda: False, progress=lambda value: None, *, episode_cache=None):
    """Copy the original inventory once, replace any prior run and commit atomically."""
    destination = Path(destination)
    temporary = None

    def unchanged():
        if source is not None and file_stamp(source) != source_stamp:
            raise ValueError('El archivo de origen ha cambiado. Vuelve a abrirlo antes de guardar.')
        current = file_stamp(destination) if destination.exists() else None
        if current != target_stamp or destination.is_symlink():
            raise ValueError('El destino ha cambiado. Elige de nuevo el archivo que quieres guardar.')

    try:
        _check(cancelled)
        unchanged()
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.hc-clark-',
                                         suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            with _native_source(source) as (original, project), ZipFile(
                    handle, 'w', compression=ZIP_DEFLATED, compresslevel=1) as archive:
                check_basin(project, context)
                _keep_active_resolution(project, context)
                files = {k:v for k,v in project['files'].items() if not k.startswith('episodio/')}
                project['files'] = files
                for index, (name, record) in enumerate(files.items()):
                    _copy_verified(original, archive, name, record, cancelled)
                    progress(75 * (index + 1) / len(files))
                write_episode(archive, context, grid, result, state, cancelled, inventory=files)
                raw = json.dumps(project, ensure_ascii=False, allow_nan=False,
                                 separators=(',', ':')).encode('utf-8')
                if len(raw) > _MAX_MANIFEST:
                    raise ValueError('Se ha superado el límite de información del proyecto.')
                archive.writestr(MANIFEST, raw)
            handle.flush()
            os.fsync(handle.fileno())
        with ZipFile(temporary) as check:
            inventory = _manifest(check)['files']
            if episode_cache is not None:
                # The open analysis must retain this exact run on its next save,
                # even if the user later moves or replaces the project file.
                for name in _EPISODE_FILES.intersection(inventory):
                    _check(cancelled)
                    _extract_verified(check, Path(episode_cache), name, inventory[name])
        _check(cancelled)
        unchanged()
        os.replace(temporary, destination)
        temporary = None
        progress(100)
        return file_stamp(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
