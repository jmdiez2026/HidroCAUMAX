"""One home for persistent HidroCAUMAX results; never relocate installed code.

Windows normally stores application results in a common folder. The isolated
soil preview profile keeps its results inside that profile. Non-Windows QGIS
installations retain the historic profile-local directory. The plugin's
bundled resources (including the P0 reference) remain under python/plugins.
"""
import os
from pathlib import Path


WINDOWS_RESULTS_ROOT = 'C:/HidroCAUMAX'
SOILS_PREVIEW_PROFILE = 'HidroCAUMAX-Suelos'


def is_soils_preview_profile(profile_root=None):
    if profile_root is None:
        try:
            from qgis.core import QgsApplication
        except ImportError:
            return False
        profile_root = QgsApplication.qgisSettingsDirPath()
    return Path(profile_root).name.casefold() == SOILS_PREVIEW_PROFILE.casefold()


def temporary_namespace(name):
    return name + '_suelos' if is_soils_preview_profile() else name


def legacy_profile_root(profile_root=None):
    if profile_root is None:
        from qgis.core import QgsApplication
        profile_root = QgsApplication.qgisSettingsDirPath()
    return Path(profile_root) / 'HidroCAUMAX'


def results_root(profile_root=None):
    """Return the results root; never infer it from the plugin location."""
    if os.name == 'nt' and not is_soils_preview_profile(profile_root):
        return Path(WINDOWS_RESULTS_ROOT)
    return legacy_profile_root(profile_root)


def results_directory(*components, create=False):
    """Return a child in the only output root, rejecting traversal/drive paths."""
    folder = results_root()
    for component in components:
        text = str(component)
        part = Path(text)
        if (not text or text in ('.', '..') or part.is_absolute()
                or part.drive or '/' in text or '\\' in text or ':' in text):
            raise ValueError('Ruta relativa de resultados no válida: ' + text)
        folder /= part
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder
