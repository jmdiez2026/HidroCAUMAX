"""Publish plugin layers without changing the map canvas view."""

from contextlib import contextmanager

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QTimer
from qgis.core import QgsProject, QgsRectangle


def _bridge(iface):
    return getattr(iface, 'layerTreeCanvasBridge', lambda: None)()


def _flush_bridge(bridge, automatic):
    if not sip.isdeleted(bridge):
        try:
            bridge.setCanvasLayers()
        finally:
            bridge.setAutoSetupOnFirstLayer(automatic)


def register_layer(project, layer, add_to_legend=True):
    """Keep the first layer from triggering QGIS' automatic project framing."""
    from qgis.utils import iface

    bridge = _bridge(iface) if project is QgsProject.instance() else None
    if (bridge is not None and bridge.autoSetupOnFirstLayer() and layer.isSpatial()
            and not any(node.layer() is not None and node.layer().isSpatial()
                        for node in project.layerTreeRoot().findLayers())):
        bridge.setAutoSetupOnFirstLayer(False)
        # Some callers insert the registered layer into a group after this call.
        QTimer.singleShot(0, lambda: _flush_bridge(bridge, True))
    return project.addMapLayer(layer, add_to_legend)


@contextmanager
def preserve_view(iface):
    """Publish a batch of layers, including through the native CAUMAX loader."""
    canvas = getattr(iface, 'mapCanvas', lambda: None)()
    bridge = _bridge(iface)
    project = QgsProject.instance()
    project_crs = project.crs()
    settings = canvas.mapSettings() if canvas is not None else None
    if settings is not None:
        crs = settings.destinationCrs()
        rotation = settings.rotation()
        extent = QgsRectangle(settings.extent())
    automatic = bridge.autoSetupOnFirstLayer() if bridge is not None else None
    if bridge is not None:
        bridge.setAutoSetupOnFirstLayer(False)
    try:
        yield
    finally:
        if bridge is not None:
            _flush_bridge(bridge, automatic)
        if project.crs() != project_crs:
            project.setCrs(project_crs)
        if settings is not None:
            if canvas.mapSettings().destinationCrs() != crs:
                canvas.setDestinationCrs(crs)
            if canvas.rotation() != rotation:
                canvas.setRotation(rotation)
            if canvas.mapSettings().extent() != extent:
                canvas.setExtent(extent)
