"""Automatic burn proposal and independent human raster review in QGIS."""
from pathlib import Path
from copy import deepcopy
from osgeo import osr, gdal
import numpy as np
from qgis.PyQt.QtCore import Qt, QPointF, QUrl
from qgis.PyQt.QtGui import QColor, QImage, QPixmap, QPen, QPolygonF, QDesktopServices
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QSpinBox, QMessageBox, QFileDialog, QGraphicsView, QGraphicsScene, QGraphicsItem, QInputDialog)
from qgis.core import QgsApplication
from .satellite_firms_dialog import FirmsOptions, FirmsTask, EmsTask
from .satellite_burn_classification import CLASSES
from .satellite_burn_review import BurnReview, EXCLUDED, NO_DATA
from .satellite_burn_io import COLORS, EXCLUDED_COLOR, export_review, load_review, validate_reference, reopen_saved, validate_vector_reference


def polygon_mask(shape, points):
    """Select raster pixel centres inside the polygon (even/odd fill)."""
    mask = np.zeros(shape, dtype=bool)
    if len(points) < 3:
        return mask
    h, w = shape
    xs, ys = zip(*points)
    x0, x1 = max(0, int(np.floor(min(xs)))), min(w, int(np.ceil(max(xs))))
    y0, y1 = max(0, int(np.floor(min(ys)))), min(h, int(np.ceil(max(ys))))
    if x0 >= x1 or y0 >= y1:
        return mask
    yy, xx = np.ogrid[y0:y1, x0:x1]
    xx, yy = xx + .5, yy + .5
    inside = mask[y0:y1, x0:x1]
    for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
        if ay != by:
            inside ^= ((ay > yy) != (by > yy)) & (xx < ax + (yy-ay)*(bx-ax)/(by-ay))
    return mask


class _RasterEditor(QGraphicsView):
    def __init__(self, review, changed, parent=None):
        super().__init__(parent)
        self.review, self.changed = review, changed
        self.class_code, self.radius = 2, 2
        self.action, self.mode, self.view_kind = 'assign', 'brush', 'reviewed'
        self._points, self._last, self._pan, self._stroke = [], None, None, None
        self.setScene(QGraphicsScene(self))
        self._image_item = self.scene().addPixmap(QPixmap())
        self._polygon = self.scene().addPolygon(QPolygonF(), QPen(QColor('#ffffff'), 0))
        self._polygon.setZValue(1)
        self.setMinimumSize(320, 220)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.refresh()

    def refresh(self):
        classes = self.review.automatic if self.view_kind == 'automatic' else self.review.reviewed
        h, w = classes.shape
        rgb = np.empty((h, w, 3), dtype=np.uint8)
        rgb[:] = (65, 72, 78)
        for code, colour in enumerate(COLORS):
            rgb[classes == code] = colour
        rgb[classes == EXCLUDED] = EXCLUDED_COLOR
        if self.view_kind == 'status':
            for code, colour in enumerate(((180,180,180), (56,150,81), (58,92,181))):
                rgb[(self.review.status == code) & (classes != NO_DATA)] = colour
        image = QImage(rgb.data, w, h, 3*w, QImage.Format_RGB888).copy()
        self._image_item.setPixmap(QPixmap.fromImage(image))
        self.setSceneRect(0, 0, w, h)
        self.changed()

    def fit(self):
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def set_view(self, kind):
        self.view_kind = kind
        self.clear_polygon()
        self.refresh()

    def clear_polygon(self):
        self._points = []
        self._polygon.setPolygon(QPolygonF())

    def _point(self, pos):
        p = self.mapToScene(pos)
        h, w = self.review.automatic.shape
        return (p.x(), p.y()) if 0 <= p.x() < w and 0 <= p.y() < h else None

    def _apply(self, mask):
        mask &= self.review.automatic != NO_DATA
        if not mask.any():
            return
        if self.action == 'assign':
            self.review.assign(mask, self.class_code)
        elif self.action == 'confirm':
            self.review.confirm(mask)
        else:
            self.review.revert(mask)
        self.refresh()

    def apply_polygon(self):
        if self.view_kind == 'automatic' or len(self._points) < 3:
            return
        mask = polygon_mask(self.review.automatic.shape, self._points)
        self.clear_polygon()
        self._apply(mask)

    def _brush_segment(self, point):
        if point is None or self._stroke is None:
            self._last = None
            return
        x, y = point
        prior = self._last or point
        steps = max(1, int(np.ceil(max(abs(x-prior[0]), abs(y-prior[1])))))
        h, w = self._stroke.shape
        for t in np.linspace(0, 1, steps+1):
            col, row = int(prior[0]+t*(x-prior[0])), int(prior[1]+t*(y-prior[1]))
            r = self.radius
            y0, y1, x0, x1 = max(0,row-r), min(h,row+r+1), max(0,col-r), min(w,col+r+1)
            yy, xx = np.ogrid[y0:y1, x0:x1]
            self._stroke[y0:y1,x0:x1] |= (yy-row)**2+(xx-col)**2 <= r*r
        self._last = point

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._pan = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.LeftButton and self.view_kind != 'automatic':
            point = self._point(event.pos())
            if point is None:
                return
            if self.mode == 'polygon':
                self._points.append(point)
                self._polygon.setPolygon(QPolygonF([QPointF(*p) for p in self._points]))
            else:
                self._stroke = np.zeros(self.review.automatic.shape, dtype=bool)
                self._last = None
                self._brush_segment(point)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            delta = event.pos() - self._pan
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())
            self._pan = event.pos()
        elif self._stroke is not None:
            self._brush_segment(self._point(event.pos()))
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
        elif event.button() == Qt.LeftButton and self._stroke is not None:
            self._brush_segment(self._point(event.pos()))
            mask, self._stroke = self._stroke, None
            self._last = None
            self._apply(mask)
        else:
            super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        factor = 1.25 if event.angleDelta().y() > 0 else .8
        scale = self.transform().m11()*factor
        if .01 <= scale <= 40:
            self.scale(factor, factor)
        event.accept()


class BurnReviewDialog(QDialog):
    def __init__(self, automatic, geotransform, projection, output_folder, dates, parent=None,
                 score=None, provenance=None):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Zonas quemadas · Clasificación y supervisión')
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.resize(1100, 750)
        self.review = BurnReview(automatic)
        self.score = None if score is None else np.asarray(score, dtype=np.float32)
        if self.score is not None and self.score.shape != self.review.automatic.shape:
            raise ValueError('La puntuación debe compartir la malla de clasificación.')
        h, w = self.review.automatic.shape
        self.grid = dict(width=w, height=h, gt=geotransform, wkt=projection)
        self.output_folder, self.dates = Path(output_folder), list(dates)
        self.provenance = deepcopy(provenance or {})
        self._firms_task = None
        self._ems_task = None
        self._context_dirty = False
        self._markers = []
        self._saved_history = 0
        root = QVBoxLayout(self)
        root.addWidget(QLabel('Antes / después: ' + ' / '.join(dates)))
        info = QLabel('Propuesta automática Sentinel-2: NBR, NDVI, NDMI y MIRBI. '
                      'SWIR nativo: 20 m. Los cinco niveles expresan evidencia heurística, no probabilidades calibradas. '
                      'La severidad dNBR es un resultado distinto.')
        info.setWordWrap(True)
        root.addWidget(info)
        legend = QHBoxLayout()
        for code, label in enumerate(CLASSES):
            swatch = QLabel(label.replace('Probabilidad ', '').capitalize())
            swatch.setStyleSheet('background: rgb(%d,%d,%d); color: #172028; padding: 5px;' % COLORS[code])
            legend.addWidget(swatch)
        legend.addWidget(QLabel('Gris oscuro: sin datos · Violeta: excluido'))
        root.addLayout(legend)
        row = QHBoxLayout()
        self.view = QComboBox()
        for label, key in [('Supervisada', 'reviewed'), ('Automática (solo lectura)', 'automatic'), ('Estado de revisión', 'status')]:
            self.view.addItem(label, key)
        self.tool = QComboBox(); self.tool.addItem('Pincel', 'brush'); self.tool.addItem('Polígono', 'polygon')
        self.action = QComboBox()
        self.action.addItem('Asignar clase', 'assign'); self.action.addItem('Confirmar', 'confirm'); self.action.addItem('Revertir', 'revert')
        self.class_choice = QComboBox()
        for i, name in enumerate(CLASSES): self.class_choice.addItem(name, i)
        self.class_choice.addItem('Excluir / no concluyente', EXCLUDED)
        self.class_choice.setCurrentIndex(2)
        self.brush = QSpinBox(); self.brush.setRange(0, 30); self.brush.setValue(2); self.brush.setSuffix(' px')
        for widget in (self.view, self.tool, self.action, self.class_choice, self.brush): row.addWidget(widget)
        root.addLayout(row)
        row = QHBoxLayout()
        self.status = QLabel()
        self.editor = _RasterEditor(self.review, self._update_status)
        for label, slot in [('Ajustar imagen', self.editor.fit), ('Aplicar polígono', self.editor.apply_polygon),
                            ('Borrar selección', self.editor.clear_polygon)]:
            button = QPushButton(label); button.setAutoDefault(False); button.clicked.connect(slot); row.addWidget(button)
        row.addWidget(QLabel('Rueda: zoom · Botón central: desplazar · Polígono: clics y aplicar'))
        row.addStretch()
        root.addLayout(row)
        root.addWidget(self.editor, 1); root.addWidget(self.status)
        self.view.currentIndexChanged.connect(lambda: self.editor.set_view(self.view.currentData()))
        self.tool.currentIndexChanged.connect(self._tool_changed)
        self.action.currentIndexChanged.connect(self._action_changed)
        self.class_choice.currentIndexChanged.connect(lambda: setattr(self.editor, 'class_code', self.class_choice.currentData()))
        self.brush.valueChanged.connect(lambda value: setattr(self.editor, 'radius', value))
        buttons = QHBoxLayout()
        for label, slot in [('Confirmar pendientes', self._confirm_all), ('Revertir todo', self._revert_all),
                            ('Abrir revisión guardada', self._open), ('Guardar nueva revisión', self._save)]:
            button = QPushButton(label); button.setAutoDefault(False); button.clicked.connect(slot); buttons.addWidget(button)
        root.addLayout(buttons)
        sources = QHBoxLayout()
        self.firms = QPushButton('Consultar NASA FIRMS')
        self.firms.setEnabled(bool(self.provenance.get('bounds')))
        self.firms.clicked.connect(self._query_firms)
        self.firms_status = QLabel('FIRMS: sin consultar · demás fuentes externas: pendientes de conexión')
        self.firms_status.setWordWrap(True)
        reference = QPushButton('Evaluar referencia GeoTIFF')
        reference.clicked.connect(self._reference)
        vector = QPushButton('Referencia vectorial')
        vector.clicked.connect(self._vector_reference)
        self.ems = QPushButton('Consultar Copernicus EMS')
        self.ems.setEnabled(bool(self.provenance.get('bounds')))
        self.ems.clicked.connect(self._query_ems)
        sources.addWidget(self.firms); sources.addWidget(reference); sources.addWidget(vector)
        sources.addWidget(self.ems)
        root.addWidget(self.firms_status)
        root.addLayout(sources)

    @classmethod
    def from_saved(cls, folder, parent=None):
        data = reopen_saved(folder)
        grid, review = data['grid'], data['review']
        dialog = cls(review.automatic, grid['gt'], grid['wkt'], data['base'], data['dates'],
                     parent, score=data['score'], provenance=review.saved_provenance)
        dialog.review = review
        dialog.editor.review = review
        dialog.editor.refresh()
        dialog._saved_history = len(review.history)
        dialog._render_firms()
        return dialog

    def _reference(self):
        if QMessageBox.question(self, 'Referencia independiente',
                'Selecciona un GeoTIFF binario en la misma malla: 0 = no quemado, 1 = quemado, '
                'NoData = sin evaluar. No uses como referencia el resultado del propio clasificador. '
                '¿Continuar?') != QMessageBox.Yes:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Referencia histórica independiente', '', 'GeoTIFF (*.tif *.tiff)')
        if not path:
            return
        try:
            report = validate_reference(path, self.review, self.grid)
            self.provenance.setdefault('validation', []).append(report)
            self._context_dirty = True
            metrics = report['automatic']['thresholds']['3']
            f1 = metrics['f1']
            iou = metrics['iou']
            message = 'Clase alta o superior (ejemplo, no umbral calibrado): F1=' + (
                f'{f1:.3f}' if f1 is not None else 'no definido') + ', IoU=' + (
                f'{iou:.3f}' if iou is not None else 'no definido')
            QMessageBox.information(self, 'Evaluación', message + '\nSe guardarán las métricas de todos los umbrales con la revisión.')
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, 'No se pudo evaluar la referencia', str(error))

    def _vector_reference(self):
        source, ok = QInputDialog.getItem(self, 'Fuente de referencia', 'Organismo / inventario independiente',
            ['Copernicus EMS', 'EFFIS', 'MITECO / EGIF', 'Inventario autonómico', 'Otra referencia independiente'], 0, False)
        if not ok:
            return
        QMessageBox.information(self, 'Referencia vectorial', 'Selecciona primero los polígonos quemados y después '
            'la superficie realmente evaluada (no toda la cuenca por defecto). Se admiten GPKG de una capa, SHP y GeoJSON.')
        filters = 'Polígonos (*.gpkg *.shp *.geojson *.json)'
        burned, _ = QFileDialog.getOpenFileName(self, 'Perímetro quemado', '', filters)
        if not burned:
            return
        surveyed, _ = QFileDialog.getOpenFileName(self, 'Cobertura efectivamente evaluada', '', filters)
        if not surveyed:
            return
        try:
            report = validate_vector_reference(burned, surveyed, self.review, self.grid, source)
            self.provenance.setdefault('validation', []).append(report)
            self._context_dirty = True
            QMessageBox.information(self, 'Referencia evaluada', f"{report['automatic']['evaluated_cells']} píxeles evaluados. "
                'Se conservan métricas de los cuatro umbrales con la revisión.')
        except (ValueError, OSError, RuntimeError) as error:
            QMessageBox.warning(self, 'Referencia no válida', str(error))

    def _query_ems(self):
        if self._ems_task is not None:
            return
        code, ok = QInputDialog.getText(self, 'Copernicus EMS', 'Código de activación (ej. EMSR580)')
        if not ok or not code.strip():
            return
        task = self._ems_task = EmsTask(code, self.dates, self.provenance['bounds'], self._ems_finished)
        self.ems.setEnabled(False)
        if not QgsApplication.taskManager().addTask(task):
            self._ems_task = None; self.ems.setEnabled(True)

    def _ems_finished(self, task, ok):
        if task is not self._ems_task:
            return
        self._ems_task = None; self.ems.setEnabled(True)
        if not ok:
            QMessageBox.warning(self, 'Copernicus EMS', task.error or 'Consulta cancelada.'); return
        self.provenance.setdefault('ems_queries', []).append(dict(code=task.code, products=task.rows))
        self._context_dirty = True
        if not task.rows:
            QMessageBox.information(self, 'Copernicus EMS', 'No se encontró un producto final compatible con la zona y fechas.')
            return
        choices = [f"{i+1}. {row['aoi']} · {row['product']} · {row['delivery']}" for i, row in enumerate(task.rows)]
        selection, accepted = QInputDialog.getItem(self, 'Copernicus EMS', 'Producto oficial para descargar y contrastar', choices, 0, False)
        if accepted:
            row = task.rows[choices.index(selection)]
            QDesktopServices.openUrl(QUrl(row['download_url']))

    def _query_firms(self):
        if self._firms_task is not None:
            return
        options = FirmsOptions(self.dates, self)
        if options.exec_() != QDialog.Accepted:
            return
        day, sensor, key = options.day.date().toString('yyyy-MM-dd'), options.sensor.currentText(), options.key.text()
        options.key.clear()
        task = self._firms_task = FirmsTask(self.provenance['bounds'], day, sensor, key, self._firms_finished)
        self.firms.setEnabled(False); self.firms_status.setText('Consultando NASA FIRMS…')
        if not QgsApplication.taskManager().addTask(task):
            self._firms_task = None
            self.firms.setEnabled(True); self.firms_status.setText('QGIS no pudo iniciar la consulta.')

    def _firms_finished(self, task, ok):
        if task is not self._firms_task:
            return
        self._firms_task = None; self.firms.setEnabled(True)
        if not ok:
            self.firms_status.setText(task.error or 'Consulta cancelada.')
            return
        record = dict(day=task.day, sensor=task.sensor, points=task.rows)
        queries = self.provenance.setdefault('firms', [])
        queries[:] = [q for q in queries if (q['day'], q['sensor']) != (task.day, task.sensor)]
        queries.append(record)
        self._context_dirty = True
        self._render_firms()

    def _render_firms(self):
        for marker in self._markers:
            self.editor.scene().removeItem(marker)
        self._markers = []
        source, target = osr.SpatialReference(), osr.SpatialReference()
        source.ImportFromEPSG(4326); target.ImportFromWkt(self.grid['wkt'])
        source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        transform = osr.CoordinateTransformation(source, target)
        inverse = gdal.InvGeoTransform(self.grid['gt'])
        queries = self.provenance.get('firms', [])
        if not queries:
            self.firms_status.setText('FIRMS: sin consultar · otras fuentes externas pendientes')
            return
        count = sum(len(q['points']) for q in queries)
        for query in queries:
            for point in query['points']:
                x, y, _ = transform.TransformPoint(point['longitude'], point['latitude'])
                col, row = gdal.ApplyGeoTransform(inverse, x, y)
                if not (0 <= col < self.grid['width'] and 0 <= row < self.grid['height']):
                    continue
                marker = self.editor.scene().addEllipse(-4, -4, 8, 8, QPen(QColor('#ff00c8'), 2))
                marker.setPos(col, row); marker.setZValue(3)
                marker.setFlag(QGraphicsItem.ItemIgnoresTransformations)
                marker.setToolTip(f"{query['sensor']} · {query['day']} · foco contextual")
                self._markers.append(marker)
        self.firms_status.setText(f'FIRMS: {count} focos en {len(queries)} consultas; círculos magenta = detecciones aproximadas. No modifican la puntuación.')

    def showEvent(self, event):
        super().showEvent(event)
        self.editor.fit()

    def _update_status(self):
        valid = self.review.automatic != NO_DATA
        count = int(valid.sum())
        pending = int(np.count_nonzero(valid & (self.review.status == 0)))
        self.status.setText(f'{count:,} píxeles válidos · {pending:,} pendientes · {count-pending:,} revisados')

    def _tool_changed(self):
        self.editor.mode = self.tool.currentData()
        self.editor.clear_polygon()

    def _action_changed(self):
        self.editor.action = self.action.currentData()
        self.class_choice.setEnabled(self.editor.action == 'assign')

    def _confirm_all(self):
        mask = (self.review.automatic >= 0) & (self.review.status == 0)
        if mask.any() and QMessageBox.question(self, 'Confirmar', '¿Confirmar todos los píxeles aún pendientes?') == QMessageBox.Yes:
            self.review.confirm(mask); self.editor.refresh()

    def _revert_all(self):
        mask = self.review.status != 0
        if mask.any() and QMessageBox.question(self, 'Revertir', '¿Descartar todas las correcciones actuales?') == QMessageBox.Yes:
            self.review.revert(mask); self.editor.refresh()

    def _open(self):
        path = QFileDialog.getExistingDirectory(self, 'Abrir carpeta de revisión',
                                                str(self.output_folder / 'revision_incendios'))
        if not path:
            return
        if (self._context_dirty or len(self.review.history) != self._saved_history) and QMessageBox.question(
                self, 'Abrir revisión', '¿Descartar los cambios aún no guardados?') != QMessageBox.Yes:
            return
        try:
            self.review = load_review(path, self.review.automatic, self.grid, self.dates, self.output_folder)
            self.provenance = deepcopy(self.review.saved_provenance)
            self._context_dirty = False
            self.editor.review = self.review
            self.editor.clear_polygon()
            self.editor.refresh()
            self._render_firms()
            self._saved_history = len(self.review.history)
            self._context_dirty = False
        except (ValueError, OSError, RuntimeError) as error:
            QMessageBox.warning(self, 'No se pudo abrir la revisión', str(error))

    def _save(self):
        try:
            folder = export_review(self.output_folder, self.review, self.score, self.grid,
                                   self.dates, provenance=self.provenance)
            self._saved_history = len(self.review.history)
            self._context_dirty = False
        except (ValueError, OSError, RuntimeError) as error:
            QMessageBox.critical(self, 'Error al guardar', str(error)); return
        QMessageBox.information(self, 'Guardada', 'Clasificaciones y estado de revisión guardados en:\n' + str(folder))

    def reject(self):
        if (self._context_dirty or len(self.review.history) != self._saved_history) and QMessageBox.question(
                self, 'Cerrar revisión', '¿Cerrar sin guardar los cambios?') != QMessageBox.Yes:
            return
        if self._firms_task is not None:
            self._firms_task.callback = None
            self._firms_task.cancel()
            self._firms_task = None
        if self._ems_task is not None:
            self._ems_task.callback = None
            self._ems_task.cancel()
            self._ems_task = None
        super().reject()
