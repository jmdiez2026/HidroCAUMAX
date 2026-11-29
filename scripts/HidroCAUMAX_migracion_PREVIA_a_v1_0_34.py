# -*- coding: utf-8 -*-
"""MIGRAR PRIMERO: ejecuta en la consola Python de QGIS antes de instalar v1.0.34.

Copia (sin borrar) los resultados que v1.0.33 aún guarda en la carpeta del
complemento y en el perfil QGIS. No requiere instalar el nuevo complemento.
El reporte se escribe en C:/HidroCAUMAX/migracion_resultados_informe.json.
"""

"""Verified, non-destructive relocation of earlier HidroCAUMAX result files.

This module does not interact with QGIS providers. Run it from a QgsTask only
when requested: high-resolution rasters may be gigabytes. The old sources are
NEVER removed, and collisions are NEVER overwritten. Existing QGIS projects
retain working old references until deliberately re-saved/relinked.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile


MIGRATED_NAMES = (
    'ResolucionMejorada', 'Capas_Generadas', 'ConsultaMapasMaximos',
    'Informes', 'PoRecortes', 'PdRecortes', 'boundaries', 'courses',
    'reference_layers', 'CuencasGuardadas', 'Proyectos',
)
SKIP_DIR_PREFIXES = ('.hidrocaumax_export_', '.hc-index-')
REPORT_FILENAME = 'migracion_resultados_informe.json'


@dataclass(frozen=True)
class MigrationItem:
    source: Path
    destination: Path
    origin: str
    size: int


def _linked(path):
    return path.is_symlink() or bool(getattr(path, 'is_junction', lambda: False)())


def _safe_parents(path):
    return not any(_linked(part) for part in (path, *path.parents))


def _source_files(folder):
    """Traverse only ordinary folders; never follow links or junctions."""
    if not folder.is_dir() or not _safe_parents(folder):
        return
    for current, dirs, filenames in os.walk(folder, followlinks=False):
        base = Path(current)
        dirs[:] = [name for name in dirs
                   if not name.startswith(SKIP_DIR_PREFIXES)
                   and not _linked(base / name)]
        for name in filenames:
            path = base / name
            if path.is_file() and not _linked(path):
                yield path


def migration_plan(*, old_profile=None, plugin_root=None, destination_root=None):
    """Inventory only the known result stores; preserve all source paths."""
    if old_profile is None or plugin_root is None or destination_root is None:
        from .storage_layout import legacy_profile_root, results_root
        if old_profile is None:
            old_profile = legacy_profile_root()
        if plugin_root is None:
            plugin_root = Path(__file__).resolve().parent
        if destination_root is None:
            destination_root = results_root()
    old_profile, plugin_root, destination_root = map(
        Path, (old_profile, plugin_root, destination_root))
    sources = [('instalacion_antigua', plugin_root / 'ResolucionMejorada',
                destination_root / 'ResolucionMejorada')]
    sources.extend(('perfil_anterior', old_profile / name,
                    destination_root / name) for name in MIGRATED_NAMES)
    items = []
    for origin, source_root, target_root in sources:
        # If profile data are already located at the destination (Linux or
        # repeated invocation), never attempt a recursive copy of themselves.
        if source_root.resolve() == target_root.resolve():
            continue
        for source in _source_files(source_root):
            if origin == 'instalacion_antigua' and source.name.startswith(
                    'Po_Spain_CLC2000_100x100_30N_AdrLBallesteros'):
                # This reference is a bundled input, not a generated result;
                # prepare_export_directory installs it separately in the new
                # root without moving its immutable plugin original.
                continue
            relative = source.relative_to(source_root)
            if any(part in ('..', '.', '') for part in relative.parts):
                continue
            items.append(MigrationItem(source, target_root / relative,
                                       origin, source.stat().st_size))
    return items


def _sha256(path, cancel=None):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            if cancel is not None and cancel():
                raise InterruptedError('Migración cancelada.')
            digest.update(block)
    return digest.hexdigest()


def _copy_verified(item, cancel, staging_directory=None):
    """Compare before publishing; publish through exclusive creation only."""
    source, target = item.source, item.destination
    if not source.is_file() or not _safe_parents(source):
        return 'omitido'
    if not _safe_parents(target):
        raise OSError('Ruta de destino con enlaces o uniones: ' + str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or _linked(target):
        if (target.is_file() and not _linked(target)
                and source.stat().st_size == target.stat().st_size
                and _sha256(source, cancel) == _sha256(target, cancel)):
            return 'existente_identico'
        return 'conflicto'
    before = source.stat()
    staging_directory = Path(staging_directory or target.parent)
    if not _safe_parents(staging_directory):
        raise OSError('Directorio temporal de migración inseguro.')
    staging_directory.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix='.hidrocaumax-migrar-',
                                         suffix='.part', dir=str(staging_directory))
    temporary = Path(temporary_name)
    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, 'wb') as output, source.open('rb') as original:
            while True:
                if cancel and cancel():
                    raise InterruptedError('Migración cancelada.')
                block = original.read(4 * 1024 * 1024)
                if not block:
                    break
                output.write(block)
                digest.update(block)
        after = source.stat()
        if (before.st_size != after.st_size
                or before.st_mtime_ns != after.st_mtime_ns
                or digest.hexdigest() != _sha256(temporary, cancel)):
            raise OSError('Archivo modificado durante la copia: ' + str(source))
        shutil.copystat(source, temporary)
        try:
            os.link(temporary, target)   # Atomic, fails if another writer exists.
        except FileExistsError:
            return 'conflicto'
        except OSError:
            # Some Windows volumes disallow hard links. Exclusive 'xb' never
            # replaces another user's file and also works across volumes.
            try:
                with temporary.open('rb') as original, target.open('xb') as output:
                    shutil.copyfileobj(original, output, 4 * 1024 * 1024)
                shutil.copystat(temporary, target)
            except FileExistsError:
                return 'conflicto'
            except Exception:
                target.unlink(missing_ok=True)
                raise
        if target.stat().st_size != before.st_size:
            target.unlink(missing_ok=True)
            raise OSError('Tamaño incorrecto en el archivo migrado: ' + str(target))
        return 'copiado'
    finally:
        temporary.unlink(missing_ok=True)


def run_migration(*, old_profile=None, plugin_root=None, destination_root=None,
                  cancelled=lambda: False, progress=lambda value: None):
    """Return/write a reproducible report; never delete the original files.

    This is safe to run again after interruption. A collision remains in the
    old source and is listed in the report for deliberate manual resolution.
    """
    if destination_root is None:
        from .storage_layout import results_root
        destination_root = results_root()
    destination_root = Path(destination_root)
    if not _safe_parents(destination_root):
        raise OSError('La ubicación de resultados contiene una unión o enlace.')
    plan = migration_plan(old_profile=old_profile, plugin_root=plugin_root,
                          destination_root=destination_root)
    report = dict(version=1, destination=str(destination_root),
                  started=datetime.now(timezone.utc).isoformat(),
                  scanned=len(plan), copied=0, identical=0, skipped=0,
                  bytes_copied=0, conflicts=[], errors=[], cancelled=False,
                  originals_preserved=True)
    total = sum(item.size for item in plan) or 1
    processed = 0
    staging_directory = destination_root / '.MigracionEnCurso'
    for item in plan:
        if cancelled():
            report['cancelled'] = True
            break
        try:
            outcome = _copy_verified(item, cancelled, staging_directory)
            if outcome == 'copiado':
                report['copied'] += 1
                report['bytes_copied'] += item.size
            elif outcome == 'existente_identico':
                report['identical'] += 1
            elif outcome == 'conflicto':
                report['conflicts'].append({'original': str(item.source),
                                            'destino': str(item.destination)})
            else:
                report['skipped'] += 1
        except InterruptedError:
            report['cancelled'] = True
            break
        except (OSError, ValueError) as error:
            report['errors'].append({'original': str(item.source),
                                     'error': str(error)})
        finally:
            processed += item.size
            progress(min(100., 100. * processed / total))
    if staging_directory.is_dir():
        try:
            staging_directory.rmdir()  # Never delete files belonging to another job.
        except OSError:
            pass
    report['completed'] = datetime.now(timezone.utc).isoformat()
    report['ok'] = not (report['conflicts'] or report['errors'] or report['cancelled'])
    destination_root.mkdir(parents=True, exist_ok=True)
    output = destination_root / REPORT_FILENAME
    fd, temp = tempfile.mkstemp(prefix='.hc-migration-report-',
                                dir=str(destination_root), suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False)
        os.replace(temp, output)
    finally:
        Path(temp).unlink(missing_ok=True)
    report['report'] = str(output)
    return report


def iniciar_migracion_previa():
    from qgis.core import QgsApplication, QgsTask
    from qgis.PyQt.QtWidgets import QMessageBox
    from pathlib import Path

    profile = Path(QgsApplication.qgisSettingsDirPath())
    plugin = profile / 'python' / 'plugins' / 'caumax_consulta'
    destination = Path('C:/HidroCAUMAX')
    plan = migration_plan(old_profile=profile / 'HidroCAUMAX',
                          plugin_root=plugin, destination_root=destination)
    files = len(plan)
    gib = sum(item.size for item in plan) / 1024 ** 3
    print('HidroCAUMAX: se han localizado', files, 'archivos,',
          f'{gib:.2f} GiB; destino:', destination)
    if not files:
        print('No hay archivos antiguos que copiar. Puedes actualizar el complemento.')
    else:
        reply = QMessageBox.question(
            None, 'HidroCAUMAX · Migración previa',
            f'¿Copiar {files} archivos ({gib:.2f} GiB) a {destination}?\n'
            'No se borrará ningún original ni se sobrescribirán conflictos.\n'
            'Guarda el proyecto y no ejecutes cálculos durante la copia.',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes:
            def _migrar(task):
                return run_migration(old_profile=profile / 'HidroCAUMAX',
                    plugin_root=plugin, destination_root=destination,
                    cancelled=task.isCanceled, progress=task.setProgress)
            def _finalizar(error, report):
                if error is not None:
                    print('ERROR EN MIGRACIÓN:', error)
                    QMessageBox.warning(None, 'HidroCAUMAX', str(error))
                    return
                if report is None:
                    print('La migración no ha devuelto informe.')
                    return
                print('Migración completada:', report)
                if report['ok']:
                    QMessageBox.information(None, 'HidroCAUMAX',
                        'Migración de datos completada.\nInforme: ' + report['report'] +
                        '\nYa puedes instalar HidroCAUMAX v1.0.34.')
                else:
                    QMessageBox.warning(None, 'HidroCAUMAX',
                        'Migración incompleta. Revisa antes de actualizar:\n' +
                        report['report'])
            _hc_task = QgsTask.fromFunction('HidroCAUMAX: migración previa a v1.0.34',
                                            _migrar, on_finished=_finalizar)
            QgsApplication.taskManager().addTask(_hc_task)
            print('Migración iniciada como tarea QGIS; revisa su progreso antes de actualizar.')


# La consola Python de QGIS también ejecuta archivos con otro __name__.
iniciar_migracion_previa()
