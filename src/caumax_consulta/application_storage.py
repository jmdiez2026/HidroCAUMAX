"""Safe, one-time rename of legacy Proyectos to IC-5.2 Aplicaciones.

No data are lost or overwritten. If the destination already exists, merge only
verified, nonconflicting files and remove the legacy directory once empty.
A conflicting filename or linked directory stops migration *before* mutation.
"""
import hashlib
import os
from pathlib import Path
import shutil

APPLICATIONS_FOLDER = 'IC-5.2 Aplicaciones'
LEGACY_FOLDER = 'Proyectos'


def _linked(path):
    return path.is_symlink() or bool(getattr(path, 'is_junction', lambda: False)())


def _check_path(path):
    if any(_linked(part) for part in (path, *path.parents)):
        raise OSError('No se migran carpetas con enlaces o uniones: ' + str(path))


def _digest(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
    return checksum.hexdigest()


def _same_contents(left, right):
    return (left.is_file() and right.is_file()
            and left.stat().st_size == right.stat().st_size
            and _digest(left) == _digest(right))


def _old_files(old):
    """Inventory a regular directory tree without traversing links/junctions."""
    files, directories = [], [old]
    for current, dirs, names in os.walk(old, followlinks=False):
        root = Path(current)
        _check_path(root)
        for directory in dirs:
            child = root / directory
            _check_path(child)
            if not child.is_dir():
                raise OSError('La carpeta antigua contiene una entrada no válida: ' + str(child))
            directories.append(child)
        for name in names:
            child = root / name
            _check_path(child)
            if not child.is_file():
                raise OSError('La carpeta antigua contiene una entrada no válida: ' + str(child))
            files.append(child)
    return files, directories


def _copy_verified_then_remove(source, destination):
    """Never overwrite the destination; remove the source after hash verification."""
    created = False
    try:
        with source.open('rb') as original, destination.open('xb') as output:
            created = True
            shutil.copyfileobj(original, output, length=1024 * 1024)
            output.flush()
            os.fsync(output.fileno())
        if not _same_contents(source, destination):
            raise OSError('La copia de la aplicación no coincide con el original: ' + str(source))
        shutil.copystat(source, destination)
        source.unlink()
    except Exception:
        if created and source.exists():
            destination.unlink(missing_ok=True)
        raise


def prepare_applications_directory(root):
    """Rename/merge legacy Proyectos and return the single application folder.

    A plain directory rename is atomic on the same drive. For an existing
    destination, preflight *all* names and avoid partial changes on conflicts.
    Interrupted nonconflicting copies may be resumed by calling this again.
    """
    base = Path(root)
    _check_path(base)
    base.mkdir(parents=True, exist_ok=True)
    old = base / LEGACY_FOLDER
    new = base / APPLICATIONS_FOLDER
    _check_path(old)
    _check_path(new)
    if old.exists() and not old.is_dir():
        raise OSError('La ruta antigua Proyectos no es una carpeta: ' + str(old))
    if new.exists() and not new.is_dir():
        raise OSError('El destino IC-5.2 Aplicaciones no es una carpeta: ' + str(new))
    if not old.exists():
        new.mkdir(parents=True, exist_ok=True)
        return new

    files, directories = _old_files(old)
    if not new.exists():
        old.rename(new)
        return new

    # Check every collision before moving any file.
    to_move, identical = [], []
    for source in files:
        target = new / source.relative_to(old)
        _check_path(target)
        if target.exists():
            if not _same_contents(source, target):
                raise OSError(
                    'Conflicto al renombrar Proyectos; ambos archivos se conservan: '
                    + str(target))
            identical.append(source)
        else:
            if any(parent.exists() and not parent.is_dir()
                   for parent in (target.parent, *target.parent.parents)
                   if parent == new or new in parent.parents):
                raise OSError('El destino contiene un archivo donde debe haber una carpeta: '
                              + str(target.parent))
            to_move.append((source, target))

    for source, target in to_move:
        target.parent.mkdir(parents=True, exist_ok=True)
        _check_path(target.parent)
        _copy_verified_then_remove(source, target)
    # Duplicate bytes are present at the destination: originals can now go.
    for source in identical:
        source.unlink()
    for folder in sorted(directories, key=lambda p: len(p.parts), reverse=True):
        folder.rmdir()
    return new
