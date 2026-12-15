"""Keep a per-dialog record of disposable crops in automatic and manual views."""
from pathlib import Path

from qgis.PyQt.QtCore import QObject, QSignalBlocker


class _ManualCrops(QObject):
    """The manual circle has no basin variants or analysis-project clip paths."""

    def __init__(self, dialog, project):
        super().__init__(dialog)
        self.files = {}
        project.writeProject.connect(self._preserve)

    def _preserve(self, *_):
        self.files.clear()


def track_working_crop(dialog, path, layer, project):
    """Track only newly generated files, after register_dataset has succeeded."""
    from .po_clip import tracked_crop_files

    if hasattr(dialog, '_track_working_crop'):
        dialog._track_working_crop(path, layer, project)
        return
    files = tracked_crop_files(path, layer, project)
    if files:
        if not hasattr(dialog, '_manual_working_crops'):
            dialog._manual_working_crops = _ManualCrops(dialog, project)
        dialog._manual_working_crops.files[Path(path).absolute()] = files


def retire_working_crop(dialog, path, project):
    """Retire an unsaved crop after unloading its QGIS layers."""
    from .po_clip import retire_crop_files

    if path is None:
        return
    if hasattr(dialog, '_retire_working_crop'):
        dialog._retire_working_crop(path, project)
        return
    tracker = getattr(dialog, '_manual_working_crops', None)
    if tracker is not None:
        files = tracker.files.pop(Path(path).absolute(), None)
        if files:
            retire_crop_files(files, project)


def remove_vector_crop(controller, owner):
    """Toggle the strict CLC/IGME crop and its optional context band together."""
    project = controller.project
    active = []
    for kind, layer_id in controller._layers.items():
        layer = project.mapLayer(layer_id)
        if layer is None:
            continue
        if (layer.customProperty(owner, '') != kind
                or Path(layer.source().split('|', 1)[0]) != controller._paths.get(kind)):
            controller._notify('La capa ha cambiado de origen. Se conserva en QGIS.')
            return
        if layer.isEditable() and layer.isModified():
            controller._notify('Guarda o descarta la edición pendiente antes de retirar el recorte.')
            return
        active.append(layer_id)
    controller._map_link.clear()
    controller._show_on_map = False
    with QSignalBlocker(controller.widget.buffer_check):
        controller.widget.buffer_check.setChecked(False)
    # OGR caches readers after getFeatures(). Release these connections before
    # detaching the providers or Windows can keep their GeoPackages locked.
    for layer_id in active:
        layer = project.mapLayer(layer_id)
        if layer is not None and layer.isValid():
            layer.dataProvider().reloadData()
    project.removeMapLayers(active)
    controller._layers.clear()
    for path in controller._paths.values():
        retire_working_crop(controller.dialog, path, project)
    controller._paths.clear()
