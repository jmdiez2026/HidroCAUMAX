"""Manage the working K and R previews independently of their calculation records."""
from pathlib import Path

from qgis.core import Qgis

from .po_clip import (CLIP_VIEW_FILES_PROPERTY, clip_layer_path, clipped_raster_sha256,
                      inspect_clipped_raster)


def track_factor_preview(owner, layer, generated, previous_ids):
    """Track only newly created files. An export changes _clip_path, not the map layer."""
    dialog, project = owner.dialog, owner.project
    old = owner._preview_paths
    path = owner._clip_path.absolute()
    paths = [path]
    if generated:
        dialog._track_working_crop(path, layer, project)
    views = layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])
    if views:
        view = Path(views[0]).absolute()
        paths.append(view)
        # A new VRT over a saved TIFF is disposable. A reused QGIS layer can
        # instead belong to a saved project. Generated crops already track both.
        if not generated and layer.id() not in previous_ids:
            dialog._track_working_crop(view, layer, project)
    owner._preview_paths = tuple(paths)
    # A committed edit replaces the old preview. The dialog also checks other
    # resolution variants, project saves and outstanding layer references.
    for previous in old:
        if previous not in paths:
            dialog._retire_working_crop(previous, project)


def toggle_factor_preview(owner, kind, key):
    """Return True if this click was handled without starting a fresh clip."""
    if owner._editor is not None or owner._edit_task is not None:
        owner._notify(f'Termina la edición de {kind.upper()} antes de retirar el recorte.', Qgis.Warning)
        return True
    dialog, project = owner.dialog, owner.project
    if key is None or owner.busy or dialog._saving_project:
        return True
    edited = (owner._record or {}).get('edited_clip_path')
    if owner._clip_id:
        layer = project.mapLayer(owner._clip_id)
        paths = owner._preview_paths
        if layer is not None and (layer.customProperty('HidroCAUMAX/hydrology_clipped') != kind
                                  or not paths or clip_layer_path(layer).absolute() != paths[0]
                                  or Path(layer.source().split('|', 1)[0]).absolute() != paths[-1]):
            owner._notify('La capa ha cambiado. Se conserva en QGIS.', Qgis.Warning)
            return True
        provider = layer.dataProvider() if layer is not None else None
        if layer is not None and (layer.isEditable() or (provider is not None and provider.isEditable())):
            owner._notify(f'Termina la edición de {kind.upper()} antes de retirar el recorte.', Qgis.Warning)
            return True
        edited_buffer = owner.widget.buffer_visible(kind) if edited else None
        owner._drop_clip()
        owner._edited_buffer = edited_buffer
        dialog._map_data = {}
        dialog._restored = False
        dialog._cache_variant_state()
        for path in paths:
            dialog._retire_working_crop(path, project)
        owner._refresh_dialog()
        if layer is not None:
            text = f'Recorte de {kind.upper()} retirado de QGIS.'
            if edited:
                text += ' Se conservan el ráster editado y sus estadísticas.'
            owner._notify(text)
            return True
        # A layer removed manually is already off. Recreate it on this click.
    if not edited or key != owner._key:
        return False
    # Rebuild the preview from the exact saved edit instead of overwriting
    # the user's values by cropping the official raster again.
    try:
        path = inspect_clipped_raster(edited, kind, owner._record['source_path'],
                                      fingerprint=owner._basis[0])
        if clipped_raster_sha256(path) != owner._record['edited_clip_sha256']:
            raise ValueError(f'El recorte editado de {kind.upper()} ha cambiado.')
        visible = owner._edited_buffer
        if visible is None:
            visible = dialog._clip_uses_improved_mdt()
        owner._adopt_clip(path, owner._record, visible, register_generated=False, commit=False)
        dialog._map_data = {}
        dialog._restored = False
        dialog._cache_variant_state()
        owner._notify(f'Recorte editado de {kind.upper()} visible en QGIS.')
    except (OSError, RuntimeError, ValueError) as error:
        owner._notify(f'{error} Se conservan los estadísticos de la edición.', Qgis.Warning)
    owner._refresh_dialog()
    return True
