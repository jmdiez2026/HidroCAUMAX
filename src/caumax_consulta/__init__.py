"""Consulta auxiliar de celdas CAUMAX para QGIS 3."""


def classFactory(iface):
    from .storage_layout import TEST_PROFILE, is_test_profile

    if not is_test_profile():
        raise RuntimeError(f'HidroCAUMAX PRUEBA requiere el perfil de QGIS «{TEST_PROFILE}».')

    from .native_plugin import NativeCaumaxPlugin

    return NativeCaumaxPlugin(iface)
