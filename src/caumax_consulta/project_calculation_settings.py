"""Portable snapshot of the calculation options accepted by native CAUMAX.

Only overrides travel with an application. A missing layer key deliberately
means the default of the installation opening it, not its current preference.
The helpers never import or start the CAUMAX plugin.
"""
import math
import os
from pathlib import Path, PureWindowsPath
import sys


LAYER_KEYS = ('RAIN_2', 'RAIN_5', 'RAIN_10', 'RAIN_25', 'RAIN_100', 'RAIN_500',
              'MDT', 'FLOWDIRS', 'P0', 'I1ID')
_MINIMUM = '/caumax/basinsize'


def _native():
    modules = [sys.modules.get('caumax.layers')]
    modules.extend(module for name, module in tuple(sys.modules.items())
                   if name.endswith('.layers') and 'caumax' in name.lower())
    return next((module for module in modules
                 if isinstance(getattr(module, '_defaultLayerPaths', None), dict)
                 and isinstance(getattr(module, '_layerPaths', None), dict)
                 and callable(getattr(module, 'getLayerPath', None))
                 and hasattr(module, 'MDT') and hasattr(module, 'FLOWDIRS')), None)


def _settings():
    from qgis.PyQt.QtCore import QSettings
    return QSettings()


def _identifiers(native):
    # I1ID is actually "i1id" in CAUMAX 3.0. Persist semantic names, never
    # infer which calculation uses a file from its (possibly repeated) name.
    return {name: key for name in LAYER_KEYS
            if (key := getattr(native, name, None)) in native._defaultLayerPaths}


def _local_path(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 32767
            or any(ord(char) < 32 or char in '|?*<>"' for char in value)):
        raise ValueError('Ruta de capa de cálculo incorrecta.')
    path = PureWindowsPath(value)
    if (value.replace('\\', '/').lower().startswith(('//', '/vsi'))
            or ':' in value[len(path.drive):] or (path.drive and not path.root)
            or '..' in path.parts or not path.name):
        raise ValueError('Las capas de cálculo deben corresponder a archivos locales.')
    return value


def validate_settings(settings):
    """Validate metadata before extraction. No project paths are opened here."""
    if settings == {}:
        return {}
    if not isinstance(settings, dict) or set(settings) != {'layers', 'minimum_basin_km2'}:
        raise ValueError('Configuración de capas de cálculo de CAUMAX incorrecta.')
    area = settings['minimum_basin_km2']
    if (type(area) not in (int, float) or area < 1 or area > sys.float_info.max
            or not math.isfinite(area)):
        raise ValueError('La cuenca mínima de cálculo debe ser de al menos 1 km².')
    layers = settings['layers']
    if not isinstance(layers, dict) or set(layers).difference(LAYER_KEYS):
        raise ValueError('La selección de capas de cálculo de CAUMAX no es válida.')
    return dict(minimum_basin_km2=float(area),
                layers={key: _local_path(value) for key, value in layers.items()})


def capture_settings():
    """Capture effective layer paths, never unconfirmed drafts in an open dialog."""
    native = _native()
    if native is None:
        return {}
    selected = {}
    for name, key in _identifiers(native).items():
        value = os.fspath(native.getLayerPath(key))
        default = os.fspath(native._defaultLayerPaths[key])
        if os.path.normcase(os.path.normpath(value)) != os.path.normcase(os.path.normpath(default)):
            selected[name] = os.path.abspath(_local_path(value))
    raw = _settings().value(_MINIMUM, 10)
    try:
        minimum = float(str(raw).replace(',', '.'))
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('La cuenca mínima configurada en CAUMAX no es válida.') from error
    return validate_settings(dict(minimum_basin_km2=minimum, layers=selected))


def _sync_dialogs(native, paths, area, invalidate):
    from qgis.PyQt.QtCore import QSignalBlocker
    from qgis.PyQt.QtWidgets import QApplication

    chooser = getattr(native, 'LayersDialog', None)
    package = getattr(native, '__name__', 'caumax.layers').rsplit('.', 1)[0]
    rational = getattr(sys.modules.get(package + '.rationalmethoddialog'), 'RationalMethodDialog', None)
    if QApplication.instance() is None:
        return
    for dialog in QApplication.topLevelWidgets():
        if isinstance(chooser, type) and isinstance(dialog, chooser):
            for key, (_, combo) in dialog.layerbuttons.items():
                if key not in paths:
                    continue
                with QSignalBlocker(combo):
                    if combo.currentText() != paths[key]:
                        dialog._setCurrentLayerFromPath(combo, paths[key])
            with QSignalBlocker(dialog.txtBasinSize):
                dialog.txtBasinSize.setText(str(int(area)) if area.is_integer() else str(area))
        elif invalidate and isinstance(rational, type) and isinstance(dialog, rational):
            # BasinCalculator loads the DEM, flow directions, Po, I1/Id and
            # all six rainfall arrays once, in its constructor.
            dialog.basinCalc = None


def restore_settings(settings):
    """Apply relocated local paths to the loaded native plugin and its settings."""
    values = validate_settings(settings)
    native = _native()
    if not values or native is None:
        return False
    identifiers = _identifiers(native)
    selected = values['layers']
    if set(selected).difference(identifiers):
        raise ValueError('La versión activa de CAUMAX no reconoce todas las capas guardadas.')
    for path in selected.values():
        if not Path(path).is_absolute() or not Path(path).is_file():
            raise ValueError('No se encuentra una capa de cálculo local del proyecto.')
    paths = {key: selected.get(name, native._defaultLayerPaths[key])
             for name, key in identifiers.items()}
    invalidate = {key for name, key in identifiers.items()
                  if name in selected or native._layerPaths.get(key) != paths[key]}
    # Remove explicit defaults so a future update can use its own installation
    # folder. Native CAUMAX reads the minimum directly from QSettings.
    config = _settings()
    changes = {f'/caumax/{key}': selected.get(name) for name, key in identifiers.items()}
    changes[_MINIMUM] = values['minimum_basin_km2']
    previous = {key: config.value(key, None) for key in changes}

    def write(entries):
        for key, value in entries.items():
            if value is None:
                config.remove(key)
            else:
                config.setValue(key, value)
        config.sync()

    try:
        write(changes)
        if config.status() != config.NoError:
            raise OSError('No se ha podido guardar la configuración de cálculo de CAUMAX.')
    except Exception:
        write(previous)
        raise
    native._layerPaths.update(paths)
    cached = getattr(native, '_layers', None)
    if isinstance(cached, dict):
        for key in invalidate:
            cached.pop(key, None)
    _sync_dialogs(native, paths, values['minimum_basin_km2'], invalidate)
    return True
