"""State of a completed satellite query, separate from a watershed project."""
from contextlib import ExitStack
from dataclasses import asdict
from datetime import date
from pathlib import Path
import math

from qgis.PyQt.QtCore import QDate, QSignalBlocker, Qt
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsVectorLayer, QgsWkbTypes
from .satellite_area import StudyArea, OWNER_PROPERTY
from .satellite_view_state import snapshot_view, saved_context

ARCHIVED = '__hidrocaumax_satellite_archive__'


def capture(dialog):
    from .satellite_review_state import snapshot_review
    return dict(area=asdict(dialog._area), name=dialog.boundary.currentText(),
                source=dialog.source.currentIndex(), product=dialog.product.currentData(),
                pixel=dialog.resolution.currentData(), show_area=dialog.show_area.isChecked(),
                first=dialog.first.date().toString(Qt.ISODate), last=dialog.last.date().toString(Qt.ISODate),
                near=dialog.near.isChecked(), radius=dialog.radius.value(), cloud=dialog.cloud.value(),
                mask=dialog.mask.isChecked(), pair=dialog.pair.isChecked(), dates=dialog._dates,
                a=dialog.date_a.currentIndex(), b=dialog.date_b.currentIndex(),
                folder=dialog.folder.text(), load_map=dialog.load_map.isChecked(),
                view=snapshot_view(dialog), review=snapshot_review(dialog))


def _validate(state, result, products):
    key = state['product']
    source = state['source']
    if source not in (0, 1, 2) or key not in products or result['product']['id'] != key:
        raise ValueError('Producto de satélite desconocido.')
    product = products[key][1]
    if state['pixel'] not in [product['resolution'] * n for n in (1, 2, 4, 8, 16)]:
        raise ValueError('Tamaño de píxel incompatible con el producto.')
    area = StudyArea(**state['area'])
    if (not 0 <= area.buffer_m <= 50000 or area.boundary != result['boundary']
            or not all(math.isfinite(x) for x in (*area.bounds, *area.extent, area.basin_km2, area.total_km2))
            or len(area.bounds) != 4 or len(area.extent) != 4 or not isinstance(state['name'], str)
            or not isinstance(state['folder'], str) or not 0 <= state['radius'] <= 90
            or not 0 <= state['cloud'] <= 100):
        raise ValueError('Datos de la cuenca o de la búsqueda no válidos.')
    grid = area.grid(state['pixel'])
    if any(grid[k] != result['grid'][k] for k in ('width', 'height', 'wkt')) or tuple(result['grid']['gt']) != grid['gt']:
        raise ValueError('La malla de las imágenes no corresponde a la divisoria.')
    for shape in (area.basin_polygon, area.polygon):
        geom = QgsGeometry()
        if not isinstance(shape, bytes):
            raise ValueError('Geometría de la cuenca no válida.')
        geom.fromWkb(shape)
        if geom.isEmpty() or geom.type() != QgsWkbTypes.PolygonGeometry or geom.area() <= 0:
            raise ValueError('Divisoria no válida.')
    if not QgsCoordinateReferenceSystem.fromWkt(area.wkt).isValid():
        raise ValueError('Sistema de referencia no válido.')
    if not date(2000, 1, 1) <= date.fromisoformat(state['first']) <= date.fromisoformat(state['last']):
        raise ValueError('Fechas de consulta no válidas.')
    first, second = state['dates']
    for group, index in ((first, state['a']), (second, state['b'])):
        if group and not 0 <= index < len(group):
            raise ValueError('Selección de fechas no válida.')
        for record in group:
            date.fromisoformat(record['date'][:10])
            if not isinstance(record.get('detail', ''), str):
                raise ValueError('Descripción de la toma no válida.')
    selected = [first[state['a']]['date']]
    if state['pair']:
        selected.append(second[state['b']]['date'])
    if selected != [row['day'] for row in result['rows'] if row['label'] in ('A', 'B')]:
        raise ValueError('Las fechas guardadas no coinciden con las imágenes.')
    saved_context(state['view'])
    return area


def frozen_layer(area):
    """Private memory layer to recompute a buffer without the source QGIS project."""
    geom = QgsGeometry()
    geom.fromWkb(area.basin_polygon)
    layer = QgsVectorLayer(QgsWkbTypes.displayString(geom.wkbType()), 'Divisoria archivada', 'memory')
    layer.setCrs(QgsCoordinateReferenceSystem.fromWkt(area.wkt))
    layer.setCustomProperty(OWNER_PROPERTY, area.boundary)
    feature = QgsFeature()
    feature.setGeometry(geom)
    if not layer.isValid() or not layer.dataProvider().addFeature(feature):
        raise ValueError('No se pudo reconstruir la divisoria archivada.')
    layer.updateExtents()
    return layer


def restore(dialog, result, state, products, sources):
    from .satellite_review_state import restore_review
    area = _validate(state, result, products)
    if products[state['product']][0] not in sources[state['source']]:
        raise ValueError('Ámbito de la imagen no válido.')
    layer = frozen_layer(area)
    result['product'] = products[state['product']][1]
    dialog._search_timer.stop()
    dialog._restoring = True
    try:
        dialog._clear_view()
        with ExitStack() as stack:
            for field in (dialog.source, dialog.product, dialog.resolution, dialog.boundary,
                          dialog.buffer, dialog.first, dialog.last, dialog.cloud, dialog.mask,
                          dialog.radius, dialog.near, dialog.show_area, dialog.pair):
                stack.enter_context(QSignalBlocker(field))
            dialog._archive_layer = layer
            dialog._archive_area = dialog._area = area
            old = dialog.boundary.findData(ARCHIVED)
            if old >= 0:
                dialog.boundary.removeItem(old)
            if dialog.boundary.count() == 1 and dialog.boundary.itemData(0) is None:
                dialog.boundary.clear()
            dialog.boundary.insertItem(0, state['name'], ARCHIVED)
            dialog.boundary.setCurrentIndex(0)
            dialog.buffer.setValue(area.buffer_m / 1000)
            dialog.show_area.setChecked(state['show_area'])
            dialog.source.setCurrentIndex(state['source'])
            dialog._source_changed()
            dialog.product.setCurrentIndex(dialog.product.findData(state['product']))
            dialog._product_changed()
            dialog.resolution.setCurrentIndex(dialog.resolution.findData(state['pixel']))
            dialog._update_grid()
            for field, key in ((dialog.first, 'first'), (dialog.last, 'last')):
                value = QDate.fromString(state[key], Qt.ISODate)
                field.setMaximumDate(max(value, QDate.currentDate()))
                field.setDate(value)
            dialog.near.setChecked(state['near'])
            dialog.radius.setEnabled(state['near'])
            dialog.radius.setValue(state['radius'])
            dialog.cloud.setValue(state['cloud'])
            dialog.mask.setChecked(state['mask'])
            dialog.pair.setChecked(state['pair'])
            dialog.load_map.setChecked(state['load_map'])
            output = Path(state['folder'])
            if not output.is_absolute() or str(output).startswith(('//', chr(92)*2)) or not output.is_dir():
                output = Path(result['folder']).parent
            dialog.folder.setText(str(output))
            dialog._dates = state['dates']
            dialog._fill_dates(state['a'], state['b'])
        dialog._draw_area()
        dialog._show_images(result, saved_view=state['view'])
        if state.get('review'):
            restore_review(dialog, state['review'])
    finally:
        dialog._restoring = False
        dialog._search_timer.stop()
