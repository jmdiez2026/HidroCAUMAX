"""Resolve the two designated P₀ rasters for a basin cutout."""
from pathlib import Path

from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QLabel, QRadioButton, QVBoxLayout
from qgis.core import QgsCoordinateReferenceSystem, QgsRasterLayer

from .basin_hydrology import source_paths
from .map_services import LAYER_PROPERTY, PO_CAUMAX_SERVICE, PO_SERVICE, PO_TITLE, SERVICE_PROPERTY


CAUMAX_PO_TITLE = 'P0 · 500 × 500 m (CAUMAX)'


def _validate_layer(layer, cell_size):
    if (not isinstance(layer, QgsRasterLayer) or not layer.isValid()
            or layer.providerType() != 'gdal'
            or layer.crs() != QgsCoordinateReferenceSystem('EPSG:25830')
            or abs(layer.rasterUnitsPerPixelX() - cell_size) > 1e-6
            or abs(layer.rasterUnitsPerPixelY() - cell_size) > 1e-6):
        return None
    path = Path(layer.source().split('|', 1)[0])
    return str(path.resolve()) if path.is_file() else None


def _validate_path(path, cell_size):
    if not path or not Path(path).is_file():
        return None
    return _validate_layer(QgsRasterLayer(str(path), '', 'gdal'), cell_size)


def _official_source(project, query):
    group = project.layerTreeRoot().findGroup('CAUMAX_CAPAS')
    if group is not None:
        designated = [node.layer() for node in group.findLayers()
                      if node.name().strip().casefold() == 'p0']
        paths = {_validate_layer(layer, 500) for layer in designated} - {None}
        if len(paths) == 1:
            return next(iter(paths))
    reference = _reference_source(project, PO_CAUMAX_SERVICE, 500)
    if reference:
        return reference
    # Use the official CAUMAX defaults, including the verified Q(T) sibling
    # lookup. Do not look beside a user-configured rational or improved MDT.
    original_query = {'source_kind': 'caumax_raster',
                      'flow_layer_path': getattr(query, 'flow_layer_path', '')}
    fallback = Path(source_paths(original_query)['p0'])
    return _validate_path(fallback, 500) if fallback.is_absolute() else None


def _reference_source(project, service, cell_size):
    for layer in project.mapLayers().values():
        if (layer.customProperty(SERVICE_PROPERTY, '') == service.service_id
                and layer.customProperty(LAYER_PROPERTY, '') == service.layers[0].layer_id):
            path = _validate_layer(layer, cell_size)
            if path:
                return path
    return _validate_path(service.path, cell_size)


def choose_po_crop_source(parent, project, query):
    """Return the chosen file, or None without changing the map or the query."""
    options = ((CAUMAX_PO_TITLE, _official_source(project, query)),
               (PO_TITLE, _reference_source(project, PO_SERVICE, 100)))
    dialog = QDialog(parent)
    dialog.setObjectName('HidroCAUMAXPoCropSource')
    dialog.setWindowTitle('Recorte capa Po')
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel('Selecciona el ráster P₀ de origen para el recorte.', dialog))
    sources = []
    for name, path in options:
        choice = QRadioButton(name if path else name + ' · No disponible', dialog)
        choice.setEnabled(path is not None)
        if path:
            choice.setToolTip(path)
        layout.addWidget(choice)
        sources.append((choice, path))
    sources[1][0].setChecked(True)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
    apply = buttons.button(QDialogButtonBox.Ok)
    apply.setText('Recortar')
    buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
    apply.setDefault(True)

    def selected_path():
        return next((path for choice, path in sources if choice.isChecked()), None)

    def update_button():
        apply.setEnabled(bool(selected_path()))

    for choice, _ in sources:
        choice.toggled.connect(update_button)
    update_button()
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    try:
        return selected_path() if dialog.exec_() == QDialog.Accepted else None
    finally:
        dialog.deleteLater()
