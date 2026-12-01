"""Explicit, verified repair of rational MDT/D8 sources from QGIS products.

The visible QGIS layers and CAUMAX's QSettings-backed calculation paths can
differ. Reconcile them only after a user accepts the proposed correction.
Never resample D8, shift the outlet, or alter the user's other climate rasters.
"""
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace
from uuid import uuid4

from osgeo import gdal
from qgis.PyQt.QtCore import QSettings

from .rational_grid_validation import (
    _INFLOW, _cell, _inflow_at_closure, _valid, verify_fine_rational_pair,
)


def _active_source_signature(paths):
    """Track the original rasters and sidecars that can affect their data."""
    from .hydro_export import _open_raster

    signature = []
    for path in map(Path, paths):
        stat = path.stat()
        mask = Path(str(path) + '.msk')
        mask_stamp = None
        if mask.is_file():
            info = mask.stat()
            mask_stamp = [info.st_size, info.st_mtime_ns]
        # A read-only provider may create or update PAM statistics on .aux.xml.
        # Compare what the reader uses, including geometry and band properties
        # from PAM, rather than treating a timestamp on the cache as new data.
        dataset = band = None
        try:
            dataset = _open_raster(path)
            band = dataset.GetRasterBand(1)
            signature.append(dict(
                path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns,
                mask_stamp=mask_stamp, dimensions=[dataset.RasterXSize, dataset.RasterYSize],
                transform=list(dataset.GetGeoTransform()), crs=dataset.GetProjectionRef(),
                datatype=band.DataType, unit=band.GetUnitType(), mask_flags=band.GetMaskFlags(),
                # Strings keep the optional NaN NoData stable in JSON comparisons.
                nodata=repr(band.GetNoDataValue()), scale=repr(band.GetScale()),
                offset=repr(band.GetOffset()),
                encoding=dataset.GetMetadataItem('FLOW_DIRECTION_ENCODING'),
                product=dataset.GetMetadataItem('HIDROCAUMAX_PRODUCT'),
            ))
        finally:
            band = dataset = None
    return signature


def _configured_copies_match(paths, active_sources):
    if len(paths) != 2:
        return False
    for path in paths:
        dataset = None
        try:
            if not path.is_file():
                return False
            dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
            provenance = json.loads(dataset.GetMetadataItem('HIDROCAUMAX_PROVENANCE') or '{}')
            if provenance.get('active_pair_sources') != active_sources:
                return False
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
            return False
        finally:
            dataset = None
    # Provenance alone does not establish that the copied files still match
    # what was published. Their pair in the normal export index must be intact.
    from .improved_storage import exported_pairs
    return any(paths == pair for pair in exported_pairs())


def _verified_pair(dem_source, d8_source, x, y, analysis=None):
    verified = verify_fine_rational_pair(dem_source, d8_source, x, y)
    if not verified:
        raise ValueError('El par de capas activo no es de 25 o 5 m.')
    if analysis is not None:
        resolution = verified['resolution_m']
        if not all(math.isclose(float(size), resolution, rel_tol=0, abs_tol=1e-7)
                   for size in (analysis.cell_width, analysis.cell_height)):
            raise ValueError('El MDT y D8 ya no coinciden con la resolución activa de HidroCAUMAX.')
        _verify_adjusted_outlet(dem_source, d8_source,
                                float(analysis.outlet_x), float(analysis.outlet_y))
        if not _has_valid_inflow(d8_source, verified['col'], verified['row']):
            raise ValueError(
                'El punto original de CAUMAX no recibe flujo de otras celdas en el D8 activo. '
                'Selecciona en CAUMAX un cierre conectado a la red D8 y vuelve a abrir el análisis.')
    return verified


def _has_valid_inflow(d8_path, col, row):
    from .hydro_export import _open_raster
    dataset = band = None
    try:
        dataset = _open_raster(d8_path)
        band = dataset.GetRasterBand(1)
        left, top = max(0, col - 1), max(0, row - 1)
        right, bottom = min(dataset.RasterXSize, col + 2), min(dataset.RasterYSize, row + 2)
        window = (left, top, right - left, bottom - top)
        directions = band.ReadAsArray(*window)
        if directions is None:
            raise ValueError('No se pudieron leer las direcciones vecinas al cierre de CAUMAX.')
        valid = _valid(band, directions, window)
        for dx, dy, code in _INFLOW:
            x, y = col + dx, row + dy
            if (left <= x < right and top <= y < bottom
                    and valid[y - top, x - left] and directions[y - top, x - left] == code):
                return True
        return False
    finally:
        band = dataset = None


def _verify_adjusted_outlet(dem_path, d8_path, x, y):
    """Check the displayed closure in the grids already validated above."""
    if not all(math.isfinite(value) for value in (x, y)):
        raise ValueError('El cierre de la cuenca activa no tiene coordenadas válidas.')
    from .hydro_export import _open_raster
    for path, label in ((dem_path, 'MDT'), (d8_path, 'D8')):
        dataset = band = None
        try:
            dataset = _open_raster(path)
            col, row = _cell(dataset, dataset.GetGeoTransform(), x, y, label)
            band = dataset.GetRasterBand(1)
            window = (col, row, 1, 1)
            values = band.ReadAsArray(*window)
            if values is not None and _valid(band, values, window)[0, 0]:
                continue
            if label == 'D8' and values is not None and _inflow_at_closure(dataset, col, row):
                continue
            raise ValueError(f'La celda del cierre ajustado no tiene datos válidos en el {label}.')
        finally:
            band = dataset = None


def apply_active_rational_pair(native_dialog, query, analysis):
    """Return `(paths, changed)` after applying the verified active 25/5 m pair.

    The native coordinates are compared against the original query. The
    displayed closure may be adjusted to a different cell; both locations
    must be viable and neither is moved by applying the source paths.
    """
    from qgis.core import QgsCoordinateReferenceSystem
    from .rational_inputs import _rational_coordinate
    from .rational_layers_bridge import _native_module

    reference = QgsCoordinateReferenceSystem('EPSG:25830')
    if (getattr(query, 'source_kind', None) != 'rational' or analysis is None
            or query.crs != reference
            or QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt) != reference):
        raise ValueError('El análisis activo debe pertenecer al Método racional en EPSG:25830.')
    module = _native_module(native_dialog)
    layers = (sys.modules.get(module.__name__.rsplit('.', 1)[0] + '.layers')
              if module is not None else None)
    if not (layers is not None and callable(getattr(layers, 'getLayerPath', None))
            and all(hasattr(layers, key) for key in ('MDT', 'FLOWDIRS'))):
        raise ValueError('El diálogo del Método racional ya no está disponible.')
    x, y = float(query.x), float(query.y)

    def require_current_point():
        # outletPoint() also queries BASINS and can show a native modal; use
        # precisely the same fields via the existing Spanish decimal parser.
        try:
            entered = tuple(_rational_coordinate(field.text())
                            for field in (native_dialog.txtX, native_dialog.txtY))
        except (AttributeError, RuntimeError, TypeError, ValueError) as error:
            raise ValueError('El cierre nativo del Método racional no está disponible.') from error
        if not all(math.isclose(a, b, rel_tol=0, abs_tol=1e-7)
                   for a, b in zip(entered, (x, y))):
            raise ValueError('El cierre nativo ha cambiado desde la consulta activa de HidroCAUMAX.')

    require_current_point()
    paths = tuple(Path(path).expanduser().resolve()
                  for path in (query.dem_path, query.directions_path))
    try:
        configured = tuple(Path(layers.getLayerPath(key)).expanduser().resolve()
                           for key in (layers.MDT, layers.FLOWDIRS))
    except (OSError, RuntimeError, TypeError, ValueError, KeyError):
        configured = ()
    if paths == configured:
        _verified_pair(*paths, x, y, analysis)
        require_current_point()
        return tuple(map(str, paths)), False
    active_sources = _active_source_signature(paths)
    if _configured_copies_match(configured, active_sources):
        _verified_pair(*configured, x, y, analysis)
        require_current_point()
        if _active_source_signature(paths) != active_sources:
            raise ValueError('El MDT o el D8 activo ha cambiado durante la verificación.')
        return tuple(map(str, configured)), False
    paths = activate_verified_qgis_pair(layers, *paths, x, y, analysis=analysis,
                                         ensure_current=require_current_point,
                                         active_sources=active_sources)
    return paths, True


def activate_verified_qgis_pair(layers_module, dem_source, d8_source, x, y, *,
                                 analysis=None, ensure_current=None, active_sources=None):
    """Persist a proven plugin-owned pair and select it for native CAUMAX.

    Caller confirms the change first and verifies project-layer ownership.
    New, uniquely named files leave prior user exports untouched. Settings
    only change after both published rasters pass read-back validation.
    """
    if not (hasattr(layers_module, '_layerPaths')
            and all(hasattr(layers_module, key) for key in ('MDT', 'FLOWDIRS'))):
        raise ValueError('CAUMAX no permite actualizar las fuentes racionales de forma segura.')
    verified = _verified_pair(dem_source, d8_source, x, y, analysis)
    from .improved_storage import (APPLIED_COMPATIBLE_D8_PRODUCT, export_directory,
                                   record_exports, _compatible)
    from .hydro_export import _raster_export, _open_raster
    directory = export_directory().resolve()
    resolution = verified['resolution_m']
    token = uuid4().hex[:12]
    targets = (directory / f'MDT_{resolution}m_{token}.tif',
               directory / f'Direccion_D8_caumax_{resolution}m_{token}.tif')
    products = SimpleNamespace(metadata={'engine': 'TauDEM', 'source': 'QGIS owned drainage results',
                                         'resolution_m': resolution})
    direction_product = 'FLOW_DIRECTION'
    if active_sources is not None:
        products.metadata['active_pair_sources'] = active_sources
        # Older compatible ESRI grids can use 0 for no outgoing flow. Keep
        # the same validation rules when tagging their bit-for-bit data copy.
        if active_sources[1]['product'] not in ('FLOW_DIRECTION', 'CAUMAX_FLOW_DIRECTIONS'):
            direction_product = APPLIED_COMPATIBLE_D8_PRODUCT
    created = []
    try:
        # The export helper verifies georeferencing, values and NoData against
        # the source, then tags the materialised copies for CAUMAX/ESRI use.
        for source_path, target, product, encoding in (
                (dem_source, targets[0], 'ELEVATION', None),
                (d8_source, targets[1], direction_product, 'caumax')):
            raster = _open_raster(source_path)
            try:
                written = _raster_export(products, raster, target, product, encoding, False)
            finally:
                raster = None
            created.append(Path(written))
        _verified_pair(*targets, x, y, analysis)
        if not _compatible(*targets):
            raise ValueError('Los TIFF publicados no conservan una pareja ESRI-D8 válida.')
        if active_sources is not None and _active_source_signature(
                (dem_source, d8_source)) != active_sources:
            raise ValueError('El MDT o el D8 activo ha cambiado durante la exportación.')
        if ensure_current is not None:
            ensure_current()
        record_exports({'dem': str(targets[0]), 'directions_caumax': str(targets[1])})
    except Exception:
        # None of the native CAUMAX sources have been changed at this point.
        for path in created:
            try:
                path.unlink()
            except OSError:
                pass
        raise

    keys = (layers_module.MDT, layers_module.FLOWDIRS)
    previous = tuple(layers_module._layerPaths.get(key) for key in keys)
    settings = QSettings()
    reader = getattr(settings, 'value', None)
    previous_settings = (tuple(reader('/caumax/' + str(key)) for key in keys)
                         if callable(reader) else previous)
    if ensure_current is not None:
        ensure_current()
    try:
        for key, path in zip(keys, targets):
            layers_module._layerPaths[key] = str(path)
            settings.setValue('/caumax/' + str(key), str(path))
        settings.sync()
        if settings.status() != QSettings.NoError:
            raise OSError('No se pudieron guardar las nuevas rutas CAUMAX.')
        # CAUMAX also caches QgsRasterLayer providers; they must no longer
        # expose previous file contents after configuration changes.
        cached = getattr(layers_module, '_layers', None)
        if isinstance(cached, dict):
            for key in keys:
                cached.pop(key, None)
    except Exception:
        for key, old, saved in zip(keys, previous, previous_settings):
            if old is None:
                layers_module._layerPaths.pop(key, None)
            else:
                layers_module._layerPaths[key] = old
            if saved is None:
                settings.remove('/caumax/' + str(key))
            else:
                settings.setValue('/caumax/' + str(key), saved)
        settings.sync()
        raise
    return tuple(map(str, targets))
