"""HidroCAUMAX entry point for QGIS 3."""
import sys


# The ZIP manager imports the new package *before* reading its previous
# enabled flag. Waiting for classFactory would skip a disabled installation.
if __name__ == 'caumax_consulta' and 'pyplugin_installer.installer' in sys.modules:
    from .official_caumax import prepare_zip_activation

    prepare_zip_activation()


def classFactory(iface):
    from .native_plugin import NativeCaumaxPlugin

    return NativeCaumaxPlugin(iface)
