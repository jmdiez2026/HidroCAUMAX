"""Instance-local, reversible support for HidroCAUMAX's fine D8 exports.

The installed CAUMAX files, class, globals and recursion limit stay untouched.
Only calculators created by a watched dialog from an explicitly tagged ESRI
D8 product receive an iterative equivalent of its recursive upstream walk.
"""
from dataclasses import dataclass, field
from contextlib import nullcontext
import functools
import math
import os
import re
import statistics
import sys
import types
import weakref

import numpy as np
from osgeo import gdal, osr
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QAbstractButton, QApplication, QDialog, QMessageBox
from qgis.core import Qgis, QgsMessageLog

from .rational_grid_validation import (verify_fine_rational_pair,
                                       verify_rational_climate_crs)
from .rational_small import (correct_area, local_calculator, parameter_namespace,
                             terrain_for, validate_calculator)


_MISSING = object()
_PRODUCTS = {'FLOW_DIRECTION', 'CAUMAX_FLOW_DIRECTIONS'}
_FINE_RESOLUTIONS = (25., 5.)


class FineGridError(ValueError):
    """An actionable fine-grid mismatch, never a fabricated rational result."""


def _fine_resolution(calculator):
    try:
        cell = abs(float(calculator.cellsize))
        return next((value for value in _FINE_RESOLUTIONS
                     if math.isclose(cell, value, abs_tol=1e-7, rel_tol=0)), None)
    except (AttributeError, TypeError, ValueError):
        return None


_ESRI_D8_CODES = (1, 2, 4, 8, 16, 32, 64, 128)


def _esri_d8_schema_issue(raster, resolution):
    """Validate the selected D8's *values*, not just its advertised encoding.

    TauDEM native codes 1..8 cannot be supplied directly to CAUMAX: it
    expects the ESRI powers-of-two directions. An untagged user GeoTIFF can
    pass this structural test, but without provenance its generating engine
    cannot be independently authenticated.
    """
    encoding = (raster.GetMetadataItem('FLOW_DIRECTION_ENCODING') or '').strip().upper()
    product = raster.GetMetadataItem('HIDROCAUMAX_PRODUCT') or ''
    if encoding == 'TAUDEM_D8':
        return ('El ráster utiliza códigos D8 nativos (1–8) sin recodificar, no Esri-D8. '
                'Selecciona Dirección de flujo D8 · CAUMAX/ESRI en '
                'ResolucionMejorada, no d8_tau.tif.')
    if encoding and encoding != 'ESRI_D8':
        return ('La codificación D8 declarada (' + encoding +
                ') no corresponde al esquema ESRI que utiliza CAUMAX.')
    if product in _PRODUCTS and encoding != 'ESRI_D8':
        return ('La exportación de direcciones HidroCAUMAX no acredita '
                'FLOW_DIRECTION_ENCODING=ESRI_D8.')
    band = raster.GetRasterBand(1)
    if band is None:
        return 'El ráster de direcciones no contiene una banda D8.'
    nodata = band.GetNoDataValue()
    if product in _PRODUCTS and nodata != 255:
        return ('El D8 exportado por HidroCAUMAX debe conservar NoData=255 '
                'y los códigos ESRI 1,2,4,8,16,32,64,128.')
    allowed = _ESRI_D8_CODES if product in _PRODUCTS else (*_ESRI_D8_CODES, 0)
    has_directions = False
    # Never allocate a full second fine raster: only bounded stripes.
    rows = max(1, min(128, 524288 // max(1, raster.RasterXSize)))
    for top in range(0, raster.RasterYSize, rows):
        height = min(rows, raster.RasterYSize - top)
        data = band.ReadAsArray(0, top, raster.RasterXSize, height)
        if data is None:
            return 'No se pueden leer todas las celdas del ráster D8.'
        valid = np.isfinite(data)
        if nodata is not None:
            valid &= data != nodata
        if not (band.GetMaskFlags() & gdal.GMF_ALL_VALID):
            valid &= band.GetMaskBand().ReadAsArray(
                0, top, raster.RasterXSize, height) != 0
        values = data[valid]
        if np.any(~np.isin(values, allowed)):
            offending = values[~np.isin(values, allowed)][0]
            return (f'El ráster D8 de {resolution:g} m contiene el valor '
                    f'{offending:g}; CAUMAX requiere direcciones ESRI '
                    '1,2,4,8,16,32,64,128 (y NoData declarado). '
                    'Es probable que se haya elegido d8_tau.tif sin recodificar.')
        has_directions |= bool(np.any(np.isin(values, _ESRI_D8_CODES)))
    if not has_directions:
        return (f'El D8 de {resolution:g} m no contiene ninguna dirección de '
                'flujo válida para CAUMAX; no se puede delinear una cuenca.')
    return None


def _fine_grid_issue(calculator, direction_path):
    """CAUMAX indexes D8 by DEM row/col: their georeferencing must agree.

    Differing *dimensions* are allowed when the raster origin, cell size and
    CRS coincide. Files and selections remain unchanged.
    """
    size = _fine_resolution(calculator)
    if size is None or not direction_path:
        return None
    raster = None
    try:
        raster = gdal.Open(str(direction_path), gdal.GA_ReadOnly)
        if raster is None or raster.RasterCount != 1:
            return f'No se puede leer el ráster D8 de {size:g} m seleccionado.'
        transform = tuple(raster.GetGeoTransform())
        terrain_transform = tuple(calculator.geoTransform)
        if (len(transform) != 6 or len(terrain_transform) != 6
                or any(not math.isclose(float(a), float(b), rel_tol=0, abs_tol=1e-7)
                       for a, b in zip(transform, terrain_transform))):
            return (f'El MDT y el D8 de {size:g} m no comparten origen y malla. '
                    'CAUMAX relaciona ambos por fila y columna; selecciona dos TIFF '
                    'georreferenciados sobre la misma malla, sin reproyectar el D8.')
        directions = np.asarray(calculator.dirs)
        if directions.shape != (raster.RasterYSize, raster.RasterXSize):
            return 'Las dimensiones del D8 cargado no corresponden al archivo seleccionado.'
        source_crs = osr.SpatialReference()
        dem_crs = osr.SpatialReference()
        if (source_crs.ImportFromWkt(raster.GetProjectionRef() or '') != 0
                or dem_crs.ImportFromWkt(str(calculator.crs)) != 0
                or not source_crs.IsSame(dem_crs)):
            return f'El MDT y el D8 de {size:g} m utilizan CRS diferentes o inválidos.'
        issue = _esri_d8_schema_issue(raster, size)
        if issue:
            return issue
    except (AttributeError, TypeError, ValueError, RuntimeError):
        return f'No se pudo comprobar la compatibilidad del MDT y el D8 de {size:g} m.'
    finally:
        raster = None
    return None


def _fine_failure_message(calculator, error):
    """Report an invalid D8/relief with no made-up length or concentration time."""
    size = _fine_resolution(calculator)
    if size is None:
        return None
    try:
        distance = float(calculator.maxDistance)
        relief = float(calculator.maxH) - float(calculator.minH)
        if not math.isfinite(distance) or distance <= 0:
            return (f'No existe recorrido aguas arriba con longitud positiva '
                    f'en el cierre de {size:g} m (L=0). Comprueba el ráster D8 '
                    'CAUMAX/ESRI, la superposición de su malla con el MDT y '
                    'selecciona un punto de cierre que reciba aportaciones. '
                    'No se calcula Tc ni caudal con una longitud ficticia.')
        if not math.isfinite(relief) or relief <= 0:
            return (f'El recorrido de {size:g} m no tiene un desnivel positivo '
                    '(Hmáx − Hmín ≤ 0). Comprueba el MDT, el D8 y el cierre. '
                    'No se calcula Tc ni caudal con una pendiente ficticia.')
    except (AttributeError, TypeError, ValueError, OverflowError):
        pass
    return None


def _report_fine_failure(iface, message, dialog=None):
    QgsMessageLog.logMessage(str(message), 'HidroCAUMAX', Qgis.Warning)
    # CAUMAX embeds its own QgsMessageBar in Método racional. Use that first
    # so the explanation is visible next to the disabled calculation buttons.
    bars = [getattr(dialog, 'bar', None)] if dialog is not None else []
    bar_method = getattr(iface, 'messageBar', None)
    if callable(bar_method):
        try:
            bars.append(bar_method())
        except (AttributeError, RuntimeError, TypeError):
            pass
    for bar in bars:
        if bar is not None:
            try:
                bar.pushMessage('HidroCAUMAX', str(message),
                                level=Qgis.Warning, duration=15)
            except (AttributeError, RuntimeError, TypeError):
                pass


def _configured_rational_paths(dialog, *, all_sources=False):
    """Resolve actual rational settings, never original maximum-flow paths.

    Include climatic and P0 layers in cache identity, because BasinCalculator
    reads their arrays only once upon construction.
    """
    for cls in type(dialog).__mro__:
        if not cls.__module__.endswith('.rationalmethoddialog'):
            continue
        module = sys.modules.get(cls.__module__.rsplit('.', 1)[0] + '.layers')
        if module is None or not all(hasattr(module, key) for key in ('MDT', 'FLOWDIRS')):
            return None
        reader = getattr(module, 'getLayerPath', None)
        if not callable(reader):
            return None
        try:
            keys = [module.MDT, module.FLOWDIRS]
            if all_sources:
                keys.extend(getattr(module, name) for name in (
                    'I1ID', 'P0', 'RAIN_2', 'RAIN_5', 'RAIN_10',
                    'RAIN_25', 'RAIN_100', 'RAIN_500') if hasattr(module, name))
            terrain = terrain_for(dialog)
            if terrain is not None:
                return terrain.paths + tuple(os.fspath(reader(key)) for key in keys[2:])
            return tuple(os.fspath(reader(key)) for key in keys)
        except (OSError, KeyError, AttributeError, ValueError, TypeError):
            return None
    return None


def _rational_source_identity(paths):
    if not paths:
        return None
    result = []
    for path in paths:
        try:
            full = os.path.normcase(os.path.abspath(path))
            stat = os.stat(full)
            result.append((full, stat.st_size, stat.st_mtime_ns))
        except (OSError, ValueError, TypeError):
            result.append((str(path), None, None))
    return tuple(result)


def _rational_coordinate(text):
    """Read UTM coordinates with Spanish or dot decimal notation."""
    raw = str(text).strip().replace('\u00a0', '').replace(' ', '')
    if ',' in raw:
        raw = raw.replace('.', '').replace(',', '.')
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError('Las coordenadas del cierre no son finitas.')
    return value



def _fine_preflight(dialog, paths):
    """Check configured 25/5 m TIFFs *before* native CAUMAX tests the MDT."""
    if not paths:
        return None
    # Avoid changing behaviour or required data in the original 500 m method.
    filenames = ' '.join(os.path.basename(str(path)).lower() for path in paths)
    named_fine = bool(re.search(r'(?:^|[_-])(?:25|5)(?:m|x25|x5|[_.-])', filenames))
    dem = None
    try:
        dem = gdal.Open(str(paths[0]), gdal.GA_ReadOnly)
        resolution = abs(float(dem.GetGeoTransform()[1])) if dem else None
    except (RuntimeError, TypeError, ValueError):
        resolution = None
    finally:
        dem = None
    linked = terrain_for(dialog)
    if (linked is None and not named_fine and resolution is not None
            and not any(math.isclose(resolution, r, abs_tol=1e-7, rel_tol=0)
                        for r in _FINE_RESOLUTIONS)):
        return None
    if resolution is None and not named_fine:
        return None
    try:
        x = _rational_coordinate(dialog.txtX.text())
        y = _rational_coordinate(dialog.txtY.text())
    except (AttributeError, TypeError, ValueError):
        return None  # Let CAUMAX report an invalid native point.
    options = dict(local_step=linked.step) if linked is not None else {}
    verified = verify_fine_rational_pair(paths[0], paths[1], x, y, **options)
    if verified is not None:
        all_sources = _configured_rational_paths(dialog, all_sources=True)
        if all_sources and len(all_sources) > 2:
            verify_rational_climate_crs(paths[0], all_sources[2:])
    return verified


def _configured_pair_hint(paths, x, y):
    """Offer a geographically verified export without changing CAUMAX settings."""
    try:
        from .improved_storage import exported_pairs
        configured = tuple(os.path.normcase(os.path.abspath(os.fspath(p)))
                           for p in paths[:2]) if paths else ()
        for source_dem, source_d8 in exported_pairs():
            dem, d8 = (os.path.normcase(os.path.abspath(os.fspath(p)))
                       for p in (source_dem, source_d8))
            if configured == (dem, d8):
                continue
            dataset = gdal.Open(dem, gdal.GA_ReadOnly)
            if dataset is None:
                continue
            transform = dataset.GetGeoTransform()
            if (transform[1] <= 0 or transform[5] >= 0
                    or transform[2] != 0 or transform[4] != 0):
                dataset = None
                continue
            within = (transform[0] <= x < transform[0] + dataset.RasterXSize * transform[1]
                      and transform[3] + dataset.RasterYSize * transform[5] < y <= transform[3])
            dataset = None
            if not within:
                continue
            try:
                verified = verify_fine_rational_pair(dem, d8, x, y)
            except ValueError:
                continue
            if verified:
                return (' Existe una pareja MDT/D8 de HidroCAUMAX verificada para este '
                        'punto en ResolucionMejorada. Configura en Método racional '
                        f'el MDT: {dem} y las direcciones ESRI-D8: {d8}.')
    except (OSError, RuntimeError, TypeError, ValueError):
        pass
    return ''


def _matching_qgis_pair(paths, x, y):
    """Find a *verified*, managed QGIS DEM/D8 pair covering this actual outlet.

    QGIS presentation is independent of native CAUMAX's QSettings-backed
    getLayerPath(). Only same-owner terrain and ESRI-D8 result layers qualify.
    """
    try:
        from qgis.core import QgsProject, QgsRasterLayer, QgsPointXY
        from .drainage_layers import OWNER_PROPERTY, ROLE_PROPERTY
        loaded = {}
        for layer in QgsProject.instance().mapLayers().values():
            if (not isinstance(layer, QgsRasterLayer) or not layer.isValid()
                    or layer.providerType() != 'gdal'):
                continue
            owner = layer.customProperty(OWNER_PROPERTY, '')
            role = layer.customProperty(ROLE_PROPERTY, '')
            if owner and role in ('dem', 'directions'):
                loaded.setdefault(str(owner), {})[role] = layer
        configured = tuple(os.path.normcase(os.path.abspath(os.fspath(p)))
                           for p in paths[:2]) if paths else ()
        for pair in loaded.values():
            if 'dem' not in pair or 'directions' not in pair:
                continue
            dem, d8 = (os.path.normcase(os.path.abspath(
                str(pair[role].source()).split('|', 1)[0]))
                for role in ('dem', 'directions'))
            if (dem, d8) == configured:
                continue
            if (not pair['dem'].extent().contains(QgsPointXY(x, y))
                    or not os.path.isfile(dem) or not os.path.isfile(d8)):
                continue
            try:
                if verify_fine_rational_pair(dem, d8, x, y):
                    return dem, d8
            except ValueError:
                continue
    except (OSError, RuntimeError, TypeError, ValueError):
        pass
    return None


def _qgis_drainage_pair_hint(paths, x, y):
    pair = _matching_qgis_pair(paths, x, y)
    if pair:
        return (' El proyecto QGIS contiene una pareja MDT/D8 compatible '
                'con este punto, pero Método racional tiene configurados '
                'otros archivos. MDT cargado en QGIS: ' + pair[0] +
                '; D8 CAUMAX/ESRI: ' + pair[1] +
                '. Configura estos TIFF en las capas de cálculo.')
    return ''


def _offer_qgis_pair_recovery(owner, configured_paths, x, y, candidate):
    """Ask before changing the two native CAUMAX calculation sources."""
    try:
        message = ('Las capas de 25/5 m que muestra QGIS NO son los mismos '
                   'archivos que tiene configurados Método racional.\n\n'
                   'El MDT configurado no cubre el punto solicitado, pero hay '
                   'un par MDT + ESRI-D8 generado por HidroCAUMAX que sí lo cubre.\n\n'
                   '¿Guardar copias verificadas en ResolucionMejorada, '
                   'configurarlas en CAUMAX y calcular con ellas?\n\n'
                   'No se desplaza el punto de cierre, no se cambian las '
                   'capas de P₀/precipitación y se conservan los archivos anteriores.')
        answer = QMessageBox.question(
            owner, 'HidroCAUMAX · Corregir capas del Método racional', message,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes
    except (RuntimeError, TypeError, AttributeError):
        return False


def _is_owned_directions(path):
    """An encoding alone never establishes ownership of another user's data."""
    try:
        dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
        if dataset is None or dataset.RasterCount != 1:
            return False
        return (dataset.GetDriver().ShortName == 'GTiff'
                and dataset.GetMetadataItem('HIDROCAUMAX_PRODUCT') in _PRODUCTS
                and dataset.GetMetadataItem('FLOW_DIRECTION_ENCODING') == 'ESRI_D8')
    except (RuntimeError, TypeError, ValueError):
        return False


def _safe_secondary_sample(self, x, y, layer):
    """Read only existing climatic cells; never wrap negative NumPy indices.

    CAUMAX's original getValueAtCoordinate uses int() on coordinates, which
    wraps negative indices in Python. This can silently take values from the
    opposite side of a 25/5 m basin with a reduced or shifted coverage.
    Return no observation beyond a climate raster rather than invent one.
    """
    layers = getattr(self, 'secondaryLayers', None)
    transforms = getattr(self, 'secondaryTransforms', None)
    nodatas = getattr(self, 'secondaryNodata', None)
    if (not isinstance(layers, dict) or not isinstance(transforms, dict)
            or layer not in layers or layer not in transforms):
        return self.getValueAtCoordinate(x, y, layer)
    raw = np.asarray(layers[layer])
    transform = transforms[layer]
    if (raw.ndim != 2 or len(transform) != 6 or
            transform[1] == 0 or transform[5] == 0):
        return None
    col = math.floor((x - transform[0]) / transform[1])
    row = math.floor((y - transform[3]) / transform[5])
    if not (0 <= col < raw.shape[1] and 0 <= row < raw.shape[0]):
        return None
    value = raw[row, col]
    if not np.isfinite(value):
        return None
    nodata = nodatas.get(layer) if isinstance(nodatas, dict) else None
    return None if nodata is not None and value == nodata else value


def _process_cell_iterative(self, x, y, distance=0):
    """Preserve CAUMAX's preorder and arithmetic, adding bounds and cycle guards."""
    rows, cols = self.mdt.shape
    drows, dcols = self.dirs.shape
    if not (0 <= x < cols and 0 <= y < rows):
        raise ValueError('La sección de cierre está fuera del MDT de cálculo.')
    if not (0 <= x < dcols and 0 <= y < drows):
        raise FineGridError('El cierre no está cubierto por el ráster D8 seleccionado.')
    # Native calculate() creates this zero-filled array for every new run.
    # Reusing it as the visited mask avoids a large additional allocation.
    pending = [(x, y, distance)]
    while pending:
        cx, cy, travelled = pending.pop()
        if self.basinCells[cy, cx] != 0:
            continue
        coordx, coordy = gdal.ApplyGeoTransform(self.geoTransform, cx + .5, cy + .5)
        self.basinCells[cy, cx] = 1
        p0 = _safe_secondary_sample(self, coordx, coordy, 'P0')
        if p0 is not None and p0 > 0:
            self.p0Values.append(p0)
        i1id = _safe_secondary_sample(self, coordx, coordy, 'i1id')
        if i1id is not None and i1id > 0:
            self.i1idValues.append(i1id)
        for return_period in self.rainFiles:
            rain = _safe_secondary_sample(self, coordx, coordy, return_period)
            if rain is not None and rain > 0:
                self.rainValues[return_period].append(rain)
        height = self.mdt[cy, cx]
        if (travelled > self.maxDistance
                or (travelled == self.maxDistance and height < self.maxH)):
            self.maxDistance = travelled
            self.maxH = height
            self.xMaxDistance, self.yMaxDistance = coordx, coordy
        self.area += self.cellarea
        # Reversed push order exactly reproduces the recursive native DFS.
        for dx, dy, direction in reversed(self.directions):
            nx, ny = cx + dx, cy + dy
            if (0 <= nx < min(cols, dcols) and 0 <= ny < min(rows, drows)
                    and self.basinCells[ny, nx] == 0
                    and self.dirs[ny, nx] == direction):
                step = 1 if 0 in (dx, dy) else 1.414
                pending.append((nx, ny, travelled + step * self.cellsize))


def _cell(value):
    return (lambda: value).__closure__[0]


def _verified_mdt_lookup(native_reader, mdt_key, binding):
    """Private GDAL-backed MDT lookup for the exact validated rational cell.

    QGIS may retain an outdated provider for an exported GeoTIFF in a project.
    For a proven 25/5 m MDT/D8 pair, use the exact same elevation that GDAL
    checked instead of a stale QGIS identify(None). No other layer or point
    is intercepted and the original CAUMAX module is never patched.
    """
    @functools.wraps(native_reader)
    def read(key, point, *args, **kwargs):
        checked = binding.checked_sample
        if (checked is not None and key == mdt_key
                and math.isclose(float(point.x()), checked[0], rel_tol=0, abs_tol=1e-7)
                and math.isclose(float(point.y()), checked[1], rel_tol=0, abs_tol=1e-7)):
            return checked[2]
        return native_reader(key, point, *args, **kwargs)
    return read


def _clone_calculation(original, make_factory, *, make_lookup=None, require_factory=True):
    """Clone the native waitcursor closure with private calculator-factory globals."""
    owner = getattr(original, '__self__', None)
    function = getattr(original, '__func__', None)
    if owner is None or not isinstance(function, types.FunctionType):
        raise ValueError('El cálculo racional de esta versión no es compatible.')
    replacements = [0]
    memo = {}

    def clone(current):
        if current in memo:
            return memo[current]
        namespace = current.__globals__
        if (make_factory is not None and 'BasinCalculator' in current.__code__.co_names
                and callable(namespace.get('BasinCalculator'))):
            namespace = parameter_namespace(namespace, owner).copy()
            namespace['BasinCalculator'] = make_factory(namespace['BasinCalculator'])
            replacements[0] += 1
        if (make_lookup is not None and 'getValueAtPoint' in current.__code__.co_names
                and callable(namespace.get('getValueAtPoint'))):
            namespace = namespace.copy()
            namespace['getValueAtPoint'] = make_lookup(
                namespace['getValueAtPoint'], namespace.get('MDT'))
        closure = []
        for captured in current.__closure__ or ():
            try:
                value = captured.cell_contents
            except ValueError:
                closure.append(captured)
                continue
            closure.append(_cell(clone(value)) if isinstance(value, types.FunctionType) else captured)
        copied = types.FunctionType(current.__code__, namespace, current.__name__,
                                    current.__defaults__, tuple(closure) if closure else None)
        copied.__kwdefaults__ = (None if current.__kwdefaults__ is None
                                 else current.__kwdefaults__.copy())
        copied.__annotations__ = current.__annotations__.copy()
        copied.__dict__.update(current.__dict__)
        copied.__module__, copied.__qualname__ = current.__module__, current.__qualname__
        copied.__doc__ = current.__doc__
        memo[current] = copied
        return copied

    copied = clone(function)
    if require_factory and not replacements[0]:
        raise ValueError('CAUMAX no expone la creación esperada de BasinCalculator.')
    return types.MethodType(copied, owner)


def _accepted_flow_with_two_decimals(dialog, event, direct, interpolated):
    """Return the accepted Q to two decimals when it can be observed.

    Never infer a fine value from the rounded screen text alone. Only use a
    sampled native result if its integer rounding agrees with the value CAUMAX
    actually committed. A foreign implementation may use a different formula;
    in that case only format its own final accepted text to two decimals.
    """
    flow_writes = event.get('flow_writes') or ()
    period_writes = event.get('period_writes') or ()
    if (not event.get('completed') or not flow_writes or not period_writes
            or str(flow_writes[-1]) != dialog.txtResultFlow.text()
            or str(period_writes[-1]) != dialog.txtResultReturnPeriod.text()):
        return None
    try:
        reported = float(flow_writes[-1])
        period = float(period_writes[-1])
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(reported) or reported < 0 or not math.isfinite(period):
        return None
    # For a custom T the native function uses its interpolation result; its
    # preceding calls to getFlow() belong to the six supporting periods.
    candidate = (interpolated[-1] if interpolated else
                 direct[0] if len(direct) == 1 else reported)
    if (not math.isfinite(candidate) or candidate < 0
            or (not math.isclose(candidate, reported, abs_tol=.005, rel_tol=0)
                and round(candidate) != reported)):
        candidate = reported
    return f'{candidate:.2f}'


def displayed_discharge(runoff, intensity, area, uniformity, *, exact_area=False):
    """Return Q from displayed operands, or None if rounding hides a negative Q."""
    values = (runoff, intensity, area, uniformity)
    flow = math.prod(value if exact_area and i == 2 else float(f'{value:.2f}')
                     for i, value in enumerate(values)) / 3.6
    return None if flow == 0 and math.prod(values) < 0 else flow


def _discharge_with_displayed_inputs(dialog, get_flow):
    """Match the displayed operands, keeping the full cell area on the local grid."""
    @functools.wraps(get_flow)
    def discharge(runoff, intensity):
        area = float(dialog.txtArea.text())
        uniformity = float(dialog.txtUniformity.text())
        flow = displayed_discharge(runoff, intensity, area, uniformity,
                                   exact_area=terrain_for(dialog) is not None)
        if flow is None:
            # Preserve CAUMAX's rejection of a negative discharge even if
            # rounding makes a small negative runoff coefficient display zero.
            return get_flow(runoff, intensity)
        return flow

    return discharge


@dataclass
class _CalculatorBinding:
    reference: object
    previous: object
    replacement: object


@dataclass
class _DialogBinding:
    dialog: object
    previous: object
    replacement: object
    connections: list = field(default_factory=list)
    calculators: list = field(default_factory=list)
    flow_previous: object = _MISSING
    flow_replacement: object = None
    discharge_replacement: object = None
    source_identity: object = None
    checked_sample: object = None
    routed_signals: list = field(default_factory=list)


class RationalInputsBridge(QObject):
    """Watch native rational dialogs without changing any module-level binding."""
    calculation_started = pyqtSignal(object, str)
    calculation_finished = pyqtSignal(object, str, object)

    def __init__(self, iface):
        super().__init__(iface.mainWindow())
        self.iface = iface
        self._running = False
        self._bindings = {}
        self.timer = QTimer(self)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self.scan)

    def start(self):
        self._running = True
        self.scan()
        if not self.timer.isActive():
            self.timer.start()

    def stop(self):
        self._running = False
        self.timer.stop()
        for key in tuple(self._bindings):
            self._detach(key)

    def _factory(self, original, binding):
        @functools.wraps(original)
        def create(*args, **kwargs):
            terrain = terrain_for(binding.dialog)
            if terrain is not None:
                path = terrain.directions_path
                try:
                    calculator = local_calculator(original, terrain)
                except (KeyError, AttributeError, OSError, RuntimeError, TypeError) as error:
                    raise FineGridError('No se pudieron leer el MDT o las capas de CAUMAX. ' + str(error)) from error
            else:
                module = sys.modules.get(original.__module__)
                get_path = getattr(module, 'getLayerPath', None)
                path = get_path(getattr(module, 'FLOWDIRS', 'FLOWDIRS')) if callable(get_path) else None
                calculator = original(*args, **kwargs)
            owned = _is_owned_directions(path) if path else False
            fine = _fine_resolution(calculator)
            if fine is not None and self._running:
                issue = _fine_grid_issue(calculator, path)
                if issue:
                    raise FineGridError(issue)
            if (owned or fine is not None or terrain is not None) and self._running:
                previous = vars(calculator).get('_processCell', _MISSING)
                replacement = types.MethodType(_process_cell_iterative, calculator)
                calculator._processCell = replacement
                if terrain is not None:
                    calculate = calculator.calculate

                    def calculate_small(point):
                        try:
                            calculate(point)
                            validate_calculator(calculator, terrain)
                        except ValueError as error:
                            raise FineGridError(str(error)) from error

                    calculator.calculate = calculate_small
                else:
                    # The local calculator is discarded with the outlet. Do
                    # not pin a full climate and terrain array for each click.
                    binding.calculators.append(_CalculatorBinding(
                        weakref.ref(calculator), previous, replacement))
            return calculator
        return create

    def _observe(self, binding, stage, original):
        """Observe completed native writes, including an unchanged accepted Q.

        Qt's textChanged signal omits identical writes. Recording the native
        setText call distinguishes a newly accepted result from an old result
        left visible after validation or confirmation was cancelled. Every
        call still reaches the original widget method. After an accepted flow
        calculation we display the captured Q to two decimals. The instance
        uses the displayed operands for Q and the original CAUMAX fit.
        """
        @functools.wraps(original)
        def observed(owner, *args, **kwargs):
            if not self._running or self._bindings.get(id(owner)) is not binding:
                return original(*args, **kwargs)
            controller = getattr(owner, '_hidrocaumax_small_controller', None)
            if controller is not None and controller.defer(stage):
                return None
            terrain = terrain_for(owner)
            precipitation_context = nullcontext()
            if stage == 'flow':
                edits = getattr(owner, '_hidrocaumax_intermediate_edits', None)
                if edits is not None and edits.active:
                    edits.sync(force=True)
                    return None
                factory = getattr(owner, '_hidrocaumax_precipitation_context', None)
                if callable(factory):
                    try:
                        # The linked basin validates the complete CEDEX series
                        # before observing a flow. This preflight changes no
                        # native rain values; its ValueError is already shown
                        # by the owner and invalidates the previous result.
                        precipitation_context = factory()
                    except ValueError:
                        return None
            event = dict(completed=False, ready_writes=[], flow_writes=[], period_writes=[])
            restorations = []
            direct_flows, interpolated_flows, requested_periods = [], [], []

            def capture_method(name, values):
                # Capture the unrounded native calculation. This is a local,
                # reversible instance hook, not a replacement of CAUMAX's code.
                method = getattr(owner, name, None)
                if not callable(method):
                    return
                previous = vars(owner).get(name, _MISSING)

                def observing(*call_args, **call_kwargs):
                    value = method(*call_args, **call_kwargs)
                    try:
                        numeric = float(value)
                        if math.isfinite(numeric):
                            values.append(numeric)
                    except (TypeError, ValueError, OverflowError):
                        pass
                    return value

                try:
                    setattr(owner, name, observing)
                    restorations.append((owner, name, previous, observing))
                except (AttributeError, RuntimeError, TypeError):
                    pass

            def record(attribute, method_name, key):
                widget = getattr(owner, attribute, None)
                method = getattr(widget, method_name, None)
                if not callable(method):
                    return
                previous = vars(widget).get(method_name, _MISSING)

                def recording(*call_args, **call_kwargs):
                    result = method(*call_args, **call_kwargs)
                    if call_args:
                        event[key].append(call_args[0])
                    return result

                try:
                    setattr(widget, method_name, recording)
                    restorations.append((widget, method_name, previous, recording))
                except (AttributeError, RuntimeError, TypeError):
                    return

            self.calculation_started.emit(owner, stage)
            if stage == 'parameters':
                paths = _configured_rational_paths(owner)
                binding.checked_sample = None
                try:
                    verified = _fine_preflight(owner, paths)
                    if terrain is not None and (
                            not verified or verified['resolution_m'] != terrain.step
                            or (_rational_coordinate(owner.txtX.text()), _rational_coordinate(owner.txtY.text()))
                            != (terrain.x, terrain.y)):
                        raise ValueError('El MDT no corresponde al cierre seleccionado. Vuelve a marcarlo.')
                    if verified is not None:
                        binding.checked_sample = (
                            _rational_coordinate(owner.txtX.text()),
                            _rational_coordinate(owner.txtY.text()),
                            verified['elevation_m'])
                except ValueError as error:
                    message = str(error)
                    repaired = False
                    try:
                        point_x = _rational_coordinate(owner.txtX.text())
                        point_y = _rational_coordinate(owner.txtY.text())
                        candidate = (_matching_qgis_pair(paths, point_x, point_y)
                                     if paths and terrain is None else None)
                        if candidate and _offer_qgis_pair_recovery(
                                owner, paths, point_x, point_y, candidate):
                            native = next((sys.modules.get(cls.__module__.rsplit('.', 1)[0]
                                + '.layers') for cls in type(owner).__mro__
                                if cls.__module__.endswith('.rationalmethoddialog')), None)
                            from .rational_source_recovery import activate_verified_qgis_pair
                            new_paths = activate_verified_qgis_pair(
                                native, *candidate, point_x, point_y)
                            verified = _fine_preflight(owner, new_paths)
                            if verified is None:
                                raise ValueError('No se pudo verificar el par recuperado.')
                            binding.checked_sample = (
                                point_x, point_y, verified['elevation_m'])
                            repaired = True
                            QgsMessageLog.logMessage(
                                'MDT y D8 activos de QGIS guardados y configurados '
                                'para Método racional: ' + '; '.join(new_paths),
                                'HidroCAUMAX', Qgis.Info)
                        elif candidate:
                            message += (' Las capas que cubren el cierre están '
                                        'cargadas en QGIS; vuelve a pulsar '
                                        'Calcular variables intermedias para '
                                        'aceptar su configuración.')
                        elif terrain is None:
                            message += _configured_pair_hint(paths, point_x, point_y)
                    except (AttributeError, TypeError, ValueError, OSError) as recovery_error:
                        if str(recovery_error) != message:
                            message += ' No se pudo recuperar el MDT/D8: ' + str(recovery_error)
                    if not repaired:
                        event['failure_reason'] = message
                        owner.btnCalculate.setEnabled(False)
                        report = getattr(owner, 'btnReport', None)
                        if report is not None:
                            report.setEnabled(False)
                        _report_fine_failure(self.iface, message, owner)
                        self.calculation_finished.emit(owner, stage, event)
                        return None
                current_identity = _rational_source_identity(
                    _configured_rational_paths(owner, all_sources=True))
                # CAUMAX only creates BasinCalculator if basinCalc is None.
                # A changed 25/5 m TIFF pair must never reuse stale arrays
                # from the previous configuration. Do not reset it merely
                # because the user clicked elsewhere on the same raster.
                if (current_identity is not None
                        and binding.source_identity is not None
                        and current_identity != binding.source_identity
                        and getattr(owner, 'basinCalc', None) is not None):
                    owner.basinCalc = None
                if current_identity is not None:
                    binding.source_identity = current_identity
            if stage == 'parameters':
                record('btnCalculate', 'setEnabled', 'ready_writes')
            else:
                # A parameter result is bound to its exact MDT/D8 pair.
                current = _rational_source_identity(
                    _configured_rational_paths(owner, all_sources=True))
                if (binding.checked_sample is not None and current != binding.source_identity):
                    message = ('Han cambiado las capas MDT/D8 del Método racional. '
                               'Vuelve a calcular las variables intermedias antes del caudal.')
                    binding.checked_sample = None
                    report = getattr(owner, 'btnReport', None)
                    if report is not None:
                        report.setEnabled(False)
                    event['failure_reason'] = message
                    _report_fine_failure(self.iface, message, owner)
                    self.calculation_finished.emit(owner, stage, event)
                    return None
                record('txtResultFlow', 'setText', 'flow_writes')
                record('txtResultReturnPeriod', 'setText', 'period_writes')
                capture_method('getFlow', direct_flows)
                capture_method('_getInterpolatedFlow', interpolated_flows)
                capture_method('returnPeriod', requested_periods)
            try:
                try:
                    # The temporary rainfall inputs leave scope before the
                    # observer validates/captures Q and its immutable source.
                    with precipitation_context:
                        result = original(*args, **kwargs)
                    if terrain is not None:
                        if stage == 'parameters' and owner.btnCalculate.isEnabled():
                            # The native form rounds A to 0.001 km² and computes
                            # KA > 1 below 1 km². Keep the actual contributing area.
                            owner.txtArea.setText(str(owner.basinCalc.area / 1e6))
                            owner.txtArea.hasBeenEdited = False
                            correct_area(owner)
                        elif stage == 'flow':
                            owner.btnReport.setEnabled(False)
                    if (stage == 'parameters'
                            and not owner.btnCalculate.isEnabled()):
                        # An early native return (outside BASINS, restricted
                        # period, insufficient area) must not leave a verified
                        # elevation available for a later invalid Q calculation.
                        binding.checked_sample = None
                except (FineGridError, ZeroDivisionError, statistics.StatisticsError) as error:
                    if stage == 'parameters':
                        binding.checked_sample = None
                    calculator = getattr(owner, 'basinCalc', None)
                    if isinstance(error, FineGridError):
                        message = str(error)
                    elif (isinstance(error, statistics.StatisticsError)
                            and stage == 'parameters' and calculator is not None
                            and _fine_resolution(calculator) is not None):
                        message = ('La cuenca no contiene muestras válidas de P0, '
                                   'I1/Id o precipitación en las capas climáticas '
                                   'configuradas. Comprueba su cobertura y NoData; '
                                   'no se calculan medias ficticias.')
                    else:
                        message = (_fine_failure_message(calculator, error)
                                   if stage == 'parameters' and calculator is not None
                                   else None)
                    if not message:
                        raise
                    event['failure_reason'] = message
                    _report_fine_failure(self.iface, message, owner)
                    # CAUMAX has disabled Calcular while the basin is invalid.
                    # Do not publish a stale basin or an invented Tc.
                    return None
                event['completed'] = True
                return result
            finally:
                for widget, name, previous, replacement in reversed(restorations):
                    try:
                        if vars(widget).get(name) is replacement:
                            if previous is _MISSING:
                                delattr(widget, name)
                            else:
                                setattr(widget, name, previous)
                    except (AttributeError, RuntimeError, TypeError):
                        pass
                if self._running and self._bindings.get(id(owner)) is binding:
                    if stage == 'flow':
                        precise = _accepted_flow_with_two_decimals(
                            owner, event, direct_flows, interpolated_flows)
                        if precise is not None:
                            # The native result is always dot-decimal for its
                            # own readers. The Spanish overlay displays a comma.
                            # Record the new accepted write for the basin bridge.
                            try:
                                owner.txtResultFlow.setText(precise)
                                event['flow_writes'].append(precise)
                                candidate = (interpolated_flows[-1] if interpolated_flows else
                                             direct_flows[0] if len(direct_flows) == 1 else float(precise))
                                event['accepted_flow'] = (candidate if math.isclose(
                                    candidate, float(precise), abs_tol=.00501, rel_tol=0) else float(precise))
                                event['accepted_period'] = (requested_periods[-1] if requested_periods
                                                            else float(event['period_writes'][-1]))
                                event['supporting_flows'] = tuple(direct_flows) if interpolated_flows else ()
                            except RuntimeError:
                                pass
                    self.calculation_finished.emit(owner, stage, event)

        return types.MethodType(observed, binding.dialog)

    @staticmethod
    def _route_native_button(binding, method_name, original):
        """Route existing Qt connections through the instance-local observer.

        Qt stores the callable connected at dialog construction. Assigning an
        adapted method afterward does not change clicked connections, so a
        user click otherwise bypasses the fine-grid checks and event capture.
        Disconnect only matching original slots; keep all other handlers.
        """
        dialog = binding.dialog
        if not callable(original):
            return
        for button in dialog.findChildren(QAbstractButton):
            signal = button.clicked
            try:
                signal.disconnect(original)
            except (TypeError, RuntimeError):
                continue
            # Resolve the current instance attribute on every click, instead
            # of retaining an obsolete bound wrapper after an update.
            def invoke(checked=False, owner=dialog, name=method_name):
                return getattr(owner, name)()
            try:
                signal.connect(invoke)
            except Exception:
                signal.connect(original)
                raise
            # A decorated native Python method may accept no Qt checked bool.
            # After unload, restore equivalent zero-argument dispatch rather
            # than reconnecting the raw wrapper to clicked(bool).
            def restore(checked=False, slot=original):
                return slot()
            binding.routed_signals.append((signal, original, invoke, restore))

    def scan(self):
        if not self._running:
            return
        for dialog in QApplication.topLevelWidgets():
            try:
                native = any(base.__name__ == 'RationalMethodDialog'
                             and base.__module__.endswith('.rationalmethoddialog')
                             for base in type(dialog).__mro__)
                if (not native or not isinstance(dialog, QDialog) or not dialog.isVisible()
                        or id(dialog) in self._bindings or not hasattr(dialog, 'basinCalc')):
                    continue
                # Preserve a foreign instance-level adaptation rather than adopting it.
                if 'calculateParameters' in vars(dialog):
                    continue
                previous = dialog.calculateParameters
                binding = _DialogBinding(dialog, _MISSING, None)
                binding.source_identity = _rational_source_identity(
                    _configured_rational_paths(dialog, all_sources=True))
                try:
                    adapted = _clone_calculation(
                        previous, lambda cls: self._factory(cls, binding),
                        make_lookup=lambda native, mdt: _verified_mdt_lookup(
                            native, mdt, binding))
                except ValueError:
                    continue
                replacement = self._observe(binding, 'parameters', adapted)
                binding.replacement = replacement
                dialog.calculateParameters = replacement
                original_flow = getattr(dialog, 'calculate', None)
                if callable(original_flow) and 'calculate' not in vars(dialog):
                    # An unsupported native flow wrapper must not strand the
                    # parameter adaptation without an ownership binding.
                    try:
                        adapted_flow = _clone_calculation(
                            original_flow, None, require_factory=False,
                            make_lookup=lambda native, mdt: _verified_mdt_lookup(
                                native, mdt, binding))
                    except ValueError as error:
                        QgsMessageLog.logMessage(
                            'No se pudo adaptar el cálculo de caudal racional: ' +
                            str(error), 'HidroCAUMAX', Qgis.Warning)
                    else:
                        binding.flow_replacement = self._observe(binding, 'flow', adapted_flow)
                        dialog.calculate = binding.flow_replacement
                        get_flow = getattr(dialog, 'getFlow', None)
                        if (callable(get_flow) and 'getFlow' not in vars(dialog)
                                and all(callable(getattr(getattr(dialog, name, None), 'text', None))
                                        for name in ('txtArea', 'txtUniformity'))):
                            # The frequency graph may calculate additional
                            # support points after the observed click returns.
                            # Keep this adapter active for the whole dialog.
                            binding.discharge_replacement = _discharge_with_displayed_inputs(dialog, get_flow)
                            dialog.getFlow = binding.discharge_replacement
                # The native buttons were connected before the reversible
                # instance methods were installed. Rewire those exact slots.
                self._route_native_button(binding, 'calculateParameters', previous)
                if binding.flow_replacement is not None:
                    self._route_native_button(binding, 'calculate', original_flow)
                key = id(dialog)
                closed = lambda *args, current=key: self._detach(current)
                for signal in (dialog.finished, dialog.destroyed):
                    signal.connect(closed)
                    binding.connections.append((signal, closed))
                self._bindings[key] = binding
            except (AttributeError, RuntimeError, TypeError):
                continue

    def _detach(self, key):
        binding = self._bindings.pop(key, None)
        if binding is None:
            return
        for signal, original, proxy, restore in reversed(binding.routed_signals):
            try:
                signal.disconnect(proxy)
                signal.connect(restore)
            except (RuntimeError, TypeError):
                pass
        binding.routed_signals.clear()
        for signal, callback in binding.connections:
            try:
                signal.disconnect(callback)
            except (RuntimeError, TypeError):
                pass
        try:
            if vars(binding.dialog).get('calculateParameters') is binding.replacement:
                if binding.previous is _MISSING:
                    del binding.dialog.calculateParameters
                else:
                    binding.dialog.calculateParameters = binding.previous
            if (binding.flow_replacement is not None
                    and vars(binding.dialog).get('calculate') is binding.flow_replacement):
                if binding.flow_previous is _MISSING:
                    del binding.dialog.calculate
                else:
                    binding.dialog.calculate = binding.flow_previous
            if (binding.discharge_replacement is not None
                    and vars(binding.dialog).get('getFlow') is binding.discharge_replacement):
                del binding.dialog.getFlow
        except RuntimeError:
            pass
        for owned in binding.calculators:
            calculator = owned.reference()
            if calculator is not None and vars(calculator).get('_processCell') is owned.replacement:
                if owned.previous is _MISSING:
                    del calculator._processCell
                else:
                    calculator._processCell = owned.previous
