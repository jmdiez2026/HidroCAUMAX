"""Install the bundled CAUMAX once and let QGIS own its independent lifecycle."""
import hashlib
import importlib
import importlib.util
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys
import tempfile
import zipfile


_ROOT = Path(__file__).parent
_BUNDLE = _ROOT / 'vendor' / 'caumax_v30.zip'
_SHA256 = '1a0347da7647dbe72ae40e11e7aa6d73d36a082354f2ee3a0de957b27808b5cf'


class OfficialCaumaxError(RuntimeError):
    """A nonfatal installation or activation problem for the QGIS message bar."""


def _install(plugins):
    """Publish a complete folder on the same volume, never merge existing files."""
    target = plugins / 'caumax'
    if os.path.lexists(target):
        return
    with _BUNDLE.open('rb') as source:
        digest = hashlib.sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
        if digest.hexdigest() != _SHA256:
            raise OfficialCaumaxError('El ZIP de CAUMAX 3.0 no coincide con el original. '
                                      'Vuelve a instalar HidroCAUMAX.')
        with tempfile.TemporaryDirectory(prefix='.hidro-', dir=plugins) as folder, \
                zipfile.ZipFile(source) as archive:
            stage = Path(folder)
            for entry in archive.infolist():
                name = entry.filename
                parts = PurePosixPath(name).parts
                if (len(parts) < 2 or parts[0] != 'caumax' or '..' in parts
                        or '/'.join(parts) != name or '\\' in name or ':' in name
                        or entry.is_dir() or stat.S_ISLNK(entry.external_attr >> 16)):
                    raise OfficialCaumaxError('Ruta inesperada en el ZIP de CAUMAX.')
                path = stage.joinpath(*parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as src, path.open('xb') as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
            if not os.path.lexists(target):
                (stage / 'caumax').rename(target)


def _refresh_manager():
    # installFromZipFile reads the local inventory *before* starting HidroCAUMAX.
    # Refresh the open manager's cache without initiating a repository download.
    installer = sys.modules.get('pyplugin_installer.installer')
    manager = getattr(installer, 'pluginInstaller', None)
    if manager is not None:
        installer.plugins.getAllInstalled()
        installer.plugins.rebuild()
        manager.exportPluginsToManager()


def _activate(plugins, utils, settings):
    refresh = False
    if not utils.isPluginLoaded('caumax'):
        # Respect QGIS search order, including a system-wide CAUMAX installation.
        existing = next((Path(p) / 'caumax' for p in utils.plugin_paths
                         if os.path.lexists(Path(p) / 'caumax')), None)
        if existing is None:
            _install(plugins)
            existing = plugins / 'caumax'
        importlib.invalidate_caches()
        refresh = 'caumax' not in utils.available_plugins
        if refresh:
            utils.updateAvailablePlugins()
        spec = importlib.util.find_spec('caumax')
        major = utils.pluginMetadata('caumax', 'version').strip().split('.')[0]
        # Do not execute an unrelated Python package shadowing the QGIS plugin.
        if ('caumax' not in utils.available_plugins
                or 'caumax' not in utils.pluginMetadata('caumax', 'name').casefold()
                or not major.isdecimal() or int(major) < 3
                or not all((existing / name).is_file()
                           for name in ('__init__.py', 'layers.py', 'rationalmethoddialog.py'))
                or not spec or not spec.origin
                or Path(spec.origin).resolve() != (existing / '__init__.py').resolve()):
            raise OfficialCaumaxError('QGIS no reconoce CAUMAX en ' + str(existing)
                                      + '. Revisa la instalación existente. Se ha conservado intacta.')
        if not utils.loadPlugin('caumax') or not utils.startPlugin('caumax'):
            raise OfficialCaumaxError('No se pudo iniciar CAUMAX. Consulta el registro de QGIS.')

    changed = False
    for plugin in ('caumax', 'caumax_consulta'):
        key = '/PythonPlugins/' + plugin
        if not settings.value(key, False, type=bool):
            settings.setValue(key, True)
            changed = True
    if changed:
        settings.sync()
    toolbar = getattr(utils.plugins['caumax'], 'toolbar', None)
    if toolbar is not None:
        toolbar.show()
    if refresh:
        _refresh_manager()


def _profile_plugins():
    from qgis import utils
    from qgis.core import QgsApplication

    home = getattr(utils, 'HOME_PLUGIN_PATH', None)
    if not home:
        return None
    plugins = Path(home).resolve()
    profile = Path(QgsApplication.qgisSettingsDirPath())
    if (plugins == (profile / 'python' / 'plugins').resolve()
            and _ROOT.resolve() == plugins / 'caumax_consulta'):
        return plugins
    return None


def prepare_zip_activation():
    """Request activation once per newly extracted copy in the desktop manager."""
    installer = sys.modules.get('pyplugin_installer.installer')
    if getattr(installer, 'pluginInstaller', None) is None:
        return
    from qgis.core import QgsSettings

    if _profile_plugins() is None:
        return
    settings = QgsSettings()
    key = '/PythonPlugins/caumax_consulta'
    stamp_key = '/HidroCAUMAX/installationStamp'
    stamp = str((_ROOT / 'metadata.txt').stat().st_mtime_ns)
    if settings.value(stamp_key, '', type=str) == stamp:
        return
    settings.setValue(stamp_key, stamp)
    # For a fresh install QGIS sets this flag itself after a successful start.
    # Preserve subsequent user choices on the next import of the same copy.
    if settings.contains(key) and not settings.value(key, False, type=bool):
        settings.setValue(key, True)


def ensure_official_caumax():
    """Enable both plugins only in the active desktop profile hosting this copy."""
    from qgis import utils
    from qgis.core import QgsSettings

    try:
        plugins = _profile_plugins()
        if plugins is None:
            return False
        _activate(plugins, utils, QgsSettings())
        return True
    except OfficialCaumaxError:
        raise
    except Exception as error:
        raise OfficialCaumaxError('No se pudo preparar CAUMAX en el perfil activo. '
                                  + str(error)) from error
