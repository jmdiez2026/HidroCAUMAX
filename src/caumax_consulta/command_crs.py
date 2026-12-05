"""Set the QGIS project and map to CAUMAX's working CRS."""

from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsMessageLog, QgsProject


WORKING_CRS = 'EPSG:25830'


def ensure_project_crs(iface):
    """Return whether a command can proceed in the required working CRS."""
    try:
        target = QgsCoordinateReferenceSystem(WORKING_CRS)
        if not target.isValid():
            raise ValueError(f'QGIS no reconoce {WORKING_CRS}.')

        project = QgsProject.instance()
        get_canvas = getattr(iface, 'mapCanvas', None)
        canvas = get_canvas() if callable(get_canvas) else None
        set_canvas_crs = getattr(canvas, 'setDestinationCrs', None)

        if project.crs() != target:
            project.setCrs(target)
        if callable(set_canvas_crs):
            # QGIS normally synchronizes its main canvas with the project.
            # For a separate canvas, its setter reprojects the visible extent.
            if canvas.mapSettings().destinationCrs() != target:
                set_canvas_crs(target)
            if canvas.mapSettings().destinationCrs() != target:
                raise RuntimeError('El mapa conserva otro sistema de coordenadas.')
        if project.crs() != target:
            raise RuntimeError('El proyecto conserva otro sistema de coordenadas.')
    except (AttributeError, RuntimeError, TypeError, ValueError) as error:
        message = f'No se pudo configurar {WORKING_CRS}. {error}'
        QgsMessageLog.logMessage(message, 'HidroCAUMAX', Qgis.Critical)
        message_bar = getattr(iface, 'messageBar', None)
        if callable(message_bar):
            try:
                message_bar().pushMessage('HidroCAUMAX', message,
                                          level=Qgis.Critical, duration=12)
            except (AttributeError, RuntimeError, TypeError):
                pass
        return False
    return True
