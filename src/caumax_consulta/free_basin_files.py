"""Plan removal of working datasets from specifically identified free-basin jobs."""

from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
from xml.etree import ElementTree

from .cleanup_layer_files import (
    _inside, _package_has_journal, _plain, _plan_datasets, _protected, _source,
)
from .free_relief_files import (_RELIEF_DIRECTORY, _relief_datasets, _remember_relief_contents,
                                remove_relief_files)
from .storage_layout import results_root


_JOB = re.compile(r'[a-f0-9]{12}')
_BOUNDARY = re.compile(r'[a-f0-9]{32}')
_ANALYSIS = r'[a-f0-9]{20}'
_EXTENT = rf'{_ANALYSIS}/extension_[1-9][0-9]*'
_HYDROLOGY = rf'{_EXTENT}/hidrologia'
_TAUDEM = rf'{_HYDROLOGY}/taudem_d8_[a-f0-9]{{24}}'
_TEMPORARY = r'tmp[a-z0-9_]{8}'
_REGIONAL = rf'{_EXTENT}/{_TEMPORARY}'
_MDT_STAGE = r'\.caumax_mdt(?:02)?_[a-z0-9_]{8}'
_ACCUMULATION = r'acc_[a-f0-9]{32}\.tif'
_OUTPUTS = tuple((re.compile(parent), re.compile(files)) for parent, files in (
    (r'', rf'cuenca\.gpkg|(?:mdt|d8)(?:_cuenca)?\.tif|{_ACCUMULATION}'),
    (_TEMPORARY, r'cuenca\.gpkg|elevacion\.tif|mdt05\.tif|grid\.tif'),
    (_EXTENT, rf'(?:mdt[0-9]+(?:[._][0-9]+)?|origen25|{_MDT_STAGE})\.tif'),
    (rf'{_EXTENT}/\.caumax_dem_cache', r'[a-f0-9]{64}\.tif|mdt_[a-z0-9_]{8}\.tif'),
    (rf'{_EXTENT}/{_MDT_STAGE}', r'(?:result|source)\.tif'),
    (_REGIONAL, r'(?:native|aggregate|source[0-9]+|eus[0-9]+)\.tif'),
    (rf'{_REGIONAL}/{_MDT_STAGE}', r'(?:result|source)\.tif'),
    (_HYDROLOGY, rf'd8_[a-f0-9]{{32}}\.tif|d8_[a-z0-9_]{{8}}\.part|{_ACCUMULATION}'),
    (_TAUDEM, rf'(?:filled|d8_tau|slope_tau|d8_caumax)\.tif|source\.json|{_ACCUMULATION}'),
))
_DIRECTORIES = (re.compile(_ANALYSIS), *(parent for parent, _ in _OUTPUTS if parent.pattern))
_WATERSHED_TABLES = {
    'divisoria': ('MULTIPOLYGON', 'area_m2 perim_m celdas mdt_m x_clic y_clic'),
    'cierre': ('POINT', 'x_celda y_celda mdt_m'),
    'red_d8': ('LINESTRING', 'umbral_m2 area_fin_m2'),
}
_BOUNDARY_TABLES = {
    'divisoria': ('MULTIPOLYGON', 'TIPO GRADO RES_X_M RES_Y_M X_CIERRE Y_CIERRE'),
}
_GPKG_SYSTEM_TABLES = {
    'gpkg_contents', 'gpkg_extensions', 'gpkg_geometry_columns', 'gpkg_ogr_contents',
    'gpkg_spatial_ref_sys', 'gpkg_tile_matrix', 'gpkg_tile_matrix_set', 'sqlite_sequence',
}


@dataclass(frozen=True)
class FreeBasinFilePlan:
    _files: tuple
    _directory_stamps: tuple
    _late_raster_sidecars: tuple = ()

    @property
    def paths(self):
        return tuple(self._files)

    @property
    def directories(self):
        return tuple(path for path, _ in self._directory_stamps)


def _known_output(relative):
    parent = relative.parent.as_posix() if len(relative.parts) > 1 else ''
    return any(folder.fullmatch(parent) and files.fullmatch(relative.name)
               for folder, files in _OUTPUTS)


def _owned_job(path, root):
    if not _inside(path, root):
        return None
    relative = path.relative_to(root)
    if not _JOB.fullmatch(relative.parts[0]):
        return None
    inside_job = Path(*relative.parts[1:])
    if (len(relative.parts) > 1 and not _known_output(inside_job)
            and not any(directory.fullmatch(inside_job.as_posix()) for directory in _DIRECTORIES)):
        return None
    return root / relative.parts[0]


def _directory_stamp(path):
    if _plain(path, folder=True):
        info = path.lstat()
        return info.st_dev, info.st_ino
    return None


def _working_outputs(job, folder, datasets, directories, protected):
    try:
        if folder in protected or not (stamp := _directory_stamp(folder)):
            return
        directories[folder] = stamp
        for path in folder.iterdir():
            relative = path.relative_to(job)
            if _known_output(relative):
                datasets[path] = set()
            elif relative.name.endswith('.tif.aux.xml'):
                raster = path.with_name(path.name.removesuffix('.aux.xml'))
                if _known_output(raster.relative_to(job)) and not raster.exists():
                    datasets[path] = set()
            elif any(pattern.fullmatch(relative.as_posix()) for pattern in _DIRECTORIES):
                _working_outputs(job, path, datasets, directories, protected)
    except OSError:
        # A cancelled worker or provider may have removed files in this folder.
        return


def _generated_package(path, _selected):
    """The unprojected divisoria can go only with the known three-table schema."""
    if _package_has_journal(path):
        return False
    expected = _WATERSHED_TABLES if path.name == 'cuenca.gpkg' else _BOUNDARY_TABLES
    database = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        contents = dict(database.execute('SELECT table_name, data_type FROM gpkg_contents'))
        if contents != dict.fromkeys(expected, 'features'):
            return False
        geometries = {table: (column, kind, z, m) for table, column, kind, z, m in database.execute(
            'SELECT table_name, column_name, geometry_type_name, z, m FROM gpkg_geometry_columns')}
        if geometries != {table: ('geom', kind, 0, 0) for table, (kind, _) in expected.items()}:
            return False
        allowed_tables = _GPKG_SYSTEM_TABLES.union(expected)
        for table, (_, fields) in expected.items():
            columns = {record[1] for record in database.execute(f'PRAGMA table_xinfo({table})')}
            if columns != {'fid', 'geom', *fields.split()}:
                return False
            allowed_tables.update(f'rtree_{table}_geom{suffix}' for suffix in ('', '_rowid', '_node', '_parent'))
        tables = {name for (name,) in database.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
        return tables <= allowed_tables
    finally:
        database.close()


def plan_free_basin_files(removed_layers, kept_layers, job_sources, boundary_keys=(), *, protected_paths=()):
    """Record only known working files beneath positively identified job directories."""
    root = Path(results_root())
    try:
        if root.parent == root or not _plain(root, folder=True):
            return FreeBasinFilePlan(_plan_datasets({}, root, set()), ())
        protected = _protected(kept_layers, protected_paths)
    except (OSError, RuntimeError, TypeError, ValueError, ElementTree.ParseError):
        return FreeBasinFilePlan(_plan_datasets({}, root, set()), ())
    removed_layers = tuple(removed_layers)
    jobs = set()
    delineations = root / 'DelineadoCuenca'
    for layer in removed_layers:
        try:
            source, _ = _source(layer)
            job = _owned_job(source, delineations) if source is not None else None
            if job is not None:
                jobs.add(job)
        except (OSError, RuntimeError, TypeError, ValueError):
            continue
    for source in job_sources:
        if source:
            job = _owned_job(Path(source), delineations)
            if job is not None:
                jobs.add(job)
    reliefs = (_relief_datasets(removed_layers, root)
               if root not in protected and root / _RELIEF_DIRECTORY not in protected else {})
    datasets = dict(reliefs)
    directories = {}
    for job in sorted(jobs):
        if any(parent in protected for parent in job.parents):
            continue
        _working_outputs(job, job, datasets, directories, protected)
    boundary_folder = root / 'boundaries'
    if root not in protected and boundary_folder not in protected:
        for key in boundary_keys:
            if isinstance(key, str) and _BOUNDARY.fullmatch(key):
                for kind in ('original', 'suavizada'):
                    for extension in ('.shp', '.gpkg'):
                        datasets[boundary_folder / (f'{key}_{kind}' + extension)] = {'divisoria'}
    files = _remember_relief_contents(
        _plan_datasets(datasets, root, protected, package_check=_generated_package), reliefs)
    planned = set(files)
    # GDAL can first create a PAM sidecar when QGIS releases an old raster.
    # Only consider sidecars of rasters already verified for removal.
    sidecars = []
    for path in planned:
        if path.suffix.casefold() == '.tif':
            sidecar = Path(str(path) + '.aux.xml')
            if sidecar not in planned and sidecar not in protected:
                sidecars.append((path, sidecar))
    stamp_order = sorted(directories.items(), key=lambda entry: (len(entry[0].parts), entry[0]), reverse=True)
    return FreeBasinFilePlan(files, tuple(stamp_order), tuple(sidecars))


def plan_legacy_view_files(removed_layers, kept_layers, job_sources):
    """Retire old view-only VRTs and GeoPackages while keeping calculation grids."""
    root = Path(results_root())
    try:
        if root.parent == root or not _plain(root, folder=True):
            return _plan_datasets({}, root, set())
        protected = _protected(kept_layers, ())
    except (OSError, RuntimeError, TypeError, ValueError, ElementTree.ParseError):
        return _plan_datasets({}, root, set())
    reliefs = _relief_datasets(removed_layers, root)
    datasets = dict(reliefs)
    delineations = root / 'DelineadoCuenca'
    for folder in job_sources:
        path = folder / 'cuenca.gpkg'
        if _owned_job(path, delineations):
            datasets[path] = set()
    for layer in removed_layers:
        try:
            path, _ = _source(layer)
            if path is not None and path.name == 'cuenca.gpkg' and _owned_job(path, delineations):
                datasets[path] = set()
        except (OSError, RuntimeError, TypeError, ValueError):
            continue
    files = _plan_datasets(datasets, root, protected, package_check=_generated_package)
    return _remember_relief_contents(files, reliefs)


def remove_free_basin_files(plan):
    """Unlink unchanged planned files after their providers and workers close."""
    pending = remove_relief_files(plan._files)
    orphans = {sidecar: set() for raster, sidecar in plan._late_raster_sidecars
               if raster not in pending and not raster.exists()}
    if orphans:
        pending += remove_relief_files(_plan_datasets(orphans, plan._files.root, set()))
    for directory, stamp in plan._directory_stamps:
        try:
            if _directory_stamp(directory) == stamp:
                directory.rmdir()
        except OSError:
            # Unknown files and retained datasets legitimately keep a job directory.
            continue
    return pending
