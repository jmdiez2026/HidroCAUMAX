"""Automatic burn proposal and independent human raster review in QGIS."""
from pathlib import Path
from copy import deepcopy
from osgeo import osr, gdal
import numpy as np
from qgis.PyQt.QtCore import Qt, QPointF, QRectF, QUrl
from qgis.PyQt.QtGui import QColor, QImage, QPixmap, QPen, QBrush, QPolygonF, QDesktopServices
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QCheckBox, QMessageBox, QFileDialog, QGraphicsView, QGraphicsScene, QGraphicsItem, QInputDialog)
from qgis.core import QgsApplication
from .satellite_firms_dialog import FirmsOptions, FirmsTask, EmsTask
from .satellite_burn_classification import BASIC_CLASSES
from .satellite_burn_background import BackgroundTask,background_selection
from .satellite_burn_review import BurnReview, EXCLUDED, NO_DATA
from .satellite_burn_io import BASIC_COLORS as COLORS, EXCLUDED_COLOR, export_review, load_review, validate_reference, reopen_saved, validate_vector_reference


# Visual only. This space is not part of the georeferenced raster.
EDITOR_GREY = (103, 109, 115)
EDITOR_MARGIN = 0.20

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
        self.class_code = 2
        self.action, self.mode, self.view_kind = 'assign', 'class', 'reviewed'
        self._points, self._pan = [], None
        self.setScene(QGraphicsScene(self))
        self._margin_item = self.scene().addRect(QRectF(), QPen(Qt.NoPen), QBrush(QColor(*EDITOR_GREY)))
        self._margin_item.setZValue(-1)
        self._background_item = self.scene().addPixmap(QPixmap())
        self._background_item.setZValue(-.5)
        self._background_item.setTransformationMode(Qt.SmoothTransformation)
        self._background_item.hide()
        self._background_visible=False
        self._image_item = self.scene().addPixmap(QPixmap())
        self._polygon = self.scene().addPolygon(QPolygonF(), QPen(QColor('#ffffff'), 0))
        self._polygon.setZValue(1)
        self.setMinimumSize(320, 220)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.refresh()

    def refresh(self, notify=True):
        classes = self.review.automatic if self.view_kind == 'automatic' else self.review.reviewed
        h, w = classes.shape
        rgb = np.empty((h, w, 3), dtype=np.uint8)
        rgb[:] = EDITOR_GREY
        for code, colour in enumerate(COLORS):
            rgb[classes == code] = colour
        rgb[classes == EXCLUDED] = EXCLUDED_COLOR
        if self.view_kind == 'status':
            for code, colour in enumerate(((180,180,180), (56,150,81), (58,92,181))):
                rgb[(self.review.status == code) & (classes != NO_DATA)] = colour
        if self._background_visible:
            rgba=np.empty((h,w,4),dtype=np.uint8)
            rgba[:,:,:3]=rgb
            rgba[:,:,3]=np.where(classes==NO_DATA,0,180)
            image=QImage(rgba.data,w,h,4*w,QImage.Format_RGBA8888).copy()
        else:
            image = QImage(rgb.data, w, h, 3*w, QImage.Format_RGB888).copy()
        self._image_item.setPixmap(QPixmap.fromImage(image))
        # Extend only the drawing canvas; never move, resize or pad the data grid.
        # Both dimensions have 20% space on either side, with a small minimum
        # relative to the longer side for very narrow basin geometries.
        mx = max(1.0, EDITOR_MARGIN * w, 0.08 * h)
        my = max(1.0, EDITOR_MARGIN * h, 0.08 * w)
        canvas = QRectF(-mx, -my, w + 2 * mx, h + 2 * my)
        self._margin_item.setRect(canvas)
        self.setSceneRect(canvas)
        if notify:self.changed()

    def set_background(self,data,offset,factor):
        rgba=np.ascontiguousarray(data.transpose(1,2,0))
        h,w=rgba.shape[:2]
        image=QImage(rgba.data,w,h,4*w,QImage.Format_RGBA8888).copy()
        self._background_item.setPixmap(QPixmap.fromImage(image))
        self._background_item.setPos(*offset)
        self._background_item.setScale(factor)
        self.show_background(True)

    def show_background(self,visible):
        self._background_visible=bool(visible and not self._background_item.pixmap().isNull())
        self._background_item.setVisible(self._background_visible)
        self.refresh(notify=False)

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
        # Scene coordinates still use the raster origin (0, 0); vertices may
        # lie outside it, and polygon_mask clips selection to the original grid.
        return (p.x(), p.y()) if self.sceneRect().contains(p) else None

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
        if self.view_kind == 'automatic' or self.mode != 'polygon' or len(self._points) < 3:
            return
        mask = polygon_mask(self.review.automatic.shape, self._points)
        self.clear_polygon()
        self._apply(mask)

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._pan = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.LeftButton and self.view_kind != 'automatic':
            if self.mode == 'polygon':
                point = self._point(event.pos())
                if point is not None:
                    self._points.append(point)
                    self._polygon.setPolygon(QPolygonF([QPointF(*p) for p in self._points]))
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            delta = event.pos() - self._pan
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())
            self._pan = event.pos()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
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
                 score=None, provenance=None, basin_source=None):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Zonas quemadas · Clasificación y supervisión')
        self.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self._initial_fit = False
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
        self._background_task=None
        self._background_day,self._background_ids,self._background_is_b=background_selection(self.output_folder,self.dates)
        self._context_dirty = False
        self._markers = []
        self._saved_history = 0
        root = QVBoxLayout(self)
        root.addWidget(QLabel('Antes / después: ' + ' / '.join(dates)))
        info = QLabel('1. Automática: compara Sentinel-2 antes/después (NBR, NDVI, NDMI, MIRBI; excluye nubes, agua y sombras). '
                      'Los cuatro niveles básicos son evidencia inicial, no porcentajes calibrados. SWIR (infrarrojo de onda corta): resolución nativa 20 m.\n'
                      '2. Contraste: FIRMS y Copernicus EMS son opcionales; los focos y mapas gruesos son contexto, no etiquetas de píxel.\n'
                      '3. Supervisión: confirma, corrige o excluye por clase completa o por polígono. Se conserva intacta la propuesta automática. '
                      'La severidad dNBR se calcula aparte.')
        info.setWordWrap(True)
        root.addWidget(info)
        legend = QHBoxLayout()
        for code, label in BASIC_CLASSES:
            swatch = QLabel(label + (' · Cambia P₀' if code in (3, 4) else ' · Mantiene P₀'))
            swatch.setStyleSheet('background: rgb(%d,%d,%d); color: #172028; padding: 5px;' % COLORS[code])
            legend.addWidget(swatch, 1)
        legend.addWidget(QLabel('Gris: sin datos / margen · Violeta: excluido'))
        root.addLayout(legend)
        row = QHBoxLayout()
        self.view = QComboBox()
        for label, key in [('Supervisada', 'reviewed'), ('Automática (solo lectura)', 'automatic'), ('Estado de revisión', 'status')]:
            self.view.addItem(label, key)
        self.tool = QComboBox(); self.tool.addItem('Por Clase', 'class'); self.tool.addItem('Por Polígono', 'polygon')
        self.action = QComboBox()
        self.action.addItem('Asignar clase', 'assign'); self.action.addItem('Confirmar', 'confirm'); self.action.addItem('Revertir', 'revert')
        self.source_label = QLabel('Clase actual:')
        self.source_class = QComboBox()
        self.target_label = QLabel('Nueva clase:')
        self.class_choice = QComboBox()
        for combo in (self.source_class, self.class_choice):
            for i, name in BASIC_CLASSES:
                combo.addItem(name, i)
            combo.addItem('Excluir / no concluyente', EXCLUDED)
        self.source_class.setCurrentIndex(1)
        self.class_choice.setCurrentIndex(2)
        for widget in (self.view, self.tool, self.action, self.source_label, self.source_class,
                       self.target_label, self.class_choice):
            row.addWidget(widget)
        root.addLayout(row)
        row = QHBoxLayout()
        self.status = QLabel()
        self.editor = _RasterEditor(self.review, self._update_status)
        fit = QPushButton('Ajustar imagen')
        fit.setAutoDefault(False); fit.clicked.connect(self.editor.fit); row.addWidget(fit)
        self.apply_selection = QPushButton('Aplicar a clase')
        self.apply_selection.setAutoDefault(False)
        self.apply_selection.clicked.connect(self._apply_selection)
        row.addWidget(self.apply_selection)
        self.clear_selection = QPushButton('Borrar selección')
        self.clear_selection.setAutoDefault(False)
        self.clear_selection.clicked.connect(self.editor.clear_polygon); row.addWidget(self.clear_selection)
        self.mode_hint = QLabel()
        row.addWidget(self.mode_hint)
        row.addStretch()
        self.background_check=QCheckBox('Sentinel-2 · Color natural '+('B' if self._background_is_b else self._background_day))
        self.background_check.setToolTip('Imagen de '+self._background_day+' bajo la clasificación. No modifica la revisión ni el P₀.')
        self.background_check.toggled.connect(self._toggle_background)
        row.addWidget(self.background_check)
        root.addLayout(row)
        root.addWidget(self.editor, 1); root.addWidget(self.status)
        self.view.currentIndexChanged.connect(self._view_changed)
        self.tool.currentIndexChanged.connect(self._tool_changed)
        self.action.currentIndexChanged.connect(self._action_changed)
        self.source_class.currentIndexChanged.connect(self._update_edit_controls)
        self.class_choice.currentIndexChanged.connect(self._update_edit_controls)
        self._tool_changed()
        buttons = QHBoxLayout()
        for label, slot in [('Confirmar pendientes', self._confirm_all), ('Revertir todo', self._revert_all),
                            ('Abrir revisión guardada', self._open), ('Guardar nueva revisión', self._save)]:
            button = QPushButton(label); button.setAutoDefault(False); button.clicked.connect(slot); buttons.addWidget(button)
        root.addLayout(buttons)
        sources = QHBoxLayout()
        self.firms = QPushButton('Consultar NASA FIRMS')
        self.firms.setEnabled(bool(self.provenance.get('bounds')))
        self.firms.clicked.connect(self._query_firms)
        self.firms_status = QLabel('FIRMS: sin consultar')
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
        if basin_source is not None:
            from .burn_po_panel import BurnPoPanel
            self.po_panel = BurnPoPanel(self, basin_source)
            root.insertWidget(3, self.po_panel)
            self.finished.connect(self.po_panel.dispose)

    def _toggle_background(self,checked):
        if not checked:
            if self._background_task is not None:
                self._background_task.callback=None;self._background_task.cancel();self._background_task=None
            self.background_check.setText('Sentinel-2 · Color natural '+('B' if self._background_is_b else self._background_day))
            self.editor.show_background(False)
            return
        if not self.editor._background_item.pixmap().isNull():
            self.editor.show_background(True);return
        task=self._background_task=BackgroundTask(self.output_folder,self.grid,self._background_day,
                                                  self._background_ids,self._background_finished)
        self.background_check.setText('Descargando color natural B…')
        task.progressChanged.connect(lambda value:self.background_check.setText(f'Color natural · {int(value)} %')
            if self._background_task is task else None)
        if not QgsApplication.taskManager().addTask(task):
            self._background_task=None
            self.background_check.setChecked(False)
            QMessageBox.warning(self,'Fondo Sentinel-2','No se pudo iniciar la descarga.')

    def _background_finished(self,task,ok):
        if task is not self._background_task:return
        self._background_task=None
        self.background_check.setText('Sentinel-2 · Color natural '+('B' if self._background_is_b else self._background_day))
        if ok and self.background_check.isChecked():
            self.editor.set_background(*task.result)
        elif self.background_check.isChecked():
            self.background_check.setChecked(False)
            if task.error:QMessageBox.warning(self,'Fondo Sentinel-2',task.error)

    @classmethod
    def from_saved(cls, folder, parent=None, *, basin_source=None):
        data = reopen_saved(folder)
        grid, review = data['grid'], data['review']
        dialog = cls(review.automatic, grid['gt'], grid['wkt'], data['base'], data['dates'],
                     parent, score=data['score'], provenance=review.saved_provenance, basin_source=basin_source)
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
            self.firms_status.setText('FIRMS: sin consultar')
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
        if not self._initial_fit:
            self._initial_fit = True
            self.editor.fit()

    def _update_status(self):
        valid = self.review.automatic != NO_DATA
        count = int(valid.sum())
        pending = int(np.count_nonzero(valid & (self.review.status == 0)))
        self.status.setText(f'{count:,} píxeles válidos · {pending:,} pendientes · {count-pending:,} revisados')
        if hasattr(self, 'po_panel'):
            self.po_panel.schedule()

    def _view_changed(self):
        self.editor.set_view(self.view.currentData())
        self._update_edit_controls()

    def _tool_changed(self):
        self.editor.mode = self.tool.currentData()
        self.editor.clear_polygon()
        self._update_edit_controls()

    def _action_changed(self):
        self.editor.action = self.action.currentData()
        self._update_edit_controls()

    def _update_edit_controls(self):
        by_class = self.tool.currentData() == 'class'
        editable = self.view.currentData() != 'automatic'
        assign = self.action.currentData() == 'assign'
        self.editor.class_code = self.class_choice.currentData()
        self.source_label.setVisible(by_class)
        self.source_class.setVisible(by_class)
        self.source_class.setEnabled(editable)
        self.target_label.setVisible(assign)
        self.class_choice.setVisible(assign)
        self.class_choice.setEnabled(editable and assign)
        self.clear_selection.setVisible(not by_class)
        self.clear_selection.setEnabled(editable)
        self.apply_selection.setText('Aplicar a clase' if by_class else 'Aplicar polígono')
        self.apply_selection.setEnabled(editable and (not by_class or not assign or
                                        self.source_class.currentData() != self.class_choice.currentData()))
        self.mode_hint.setText(('Clase supervisada completa (incluye buffer)' if by_class else
                                'Polígono: clics y aplicar') + ' · Rueda: zoom · Botón central: desplazar')

    def _apply_selection(self):
        if self.view.currentData() == 'automatic':
            return
        if self.tool.currentData() == 'polygon':
            self.editor.apply_polygon()
            return
        source = self.source_class.currentText()
        target = self.class_choice.currentText()
        action = self.action.currentData()
        mask = self.review.class_mask(self.source_class.currentData())
        count = int(mask.sum())
        if not count:
            QMessageBox.information(self, 'Por Clase', 'No hay píxeles de la clase seleccionada.')
            return
        if action == 'assign':
            if self.source_class.currentData() == self.class_choice.currentData():
                return
            operation = f'{source} → {target}'
        elif action == 'confirm':
            operation = f'Confirmar {source}'
        else:
            operation = f'Revertir {source} a la propuesta automática'
        if QMessageBox.question(self, 'Supervisión por clase',
                f'{operation}\n\nSe actuará sobre {count:,} píxeles de la malla supervisada completa, incluido el buffer si existe. '
                '¿Continuar?', QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.editor._apply(mask)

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

    def has_unsaved_changes(self):
        return self._context_dirty or len(self.review.history) != self._saved_history

    def reject(self):
        if self.has_unsaved_changes() and QMessageBox.question(
                self, 'Cerrar revisión', '¿Cerrar sin guardar los cambios?') != QMessageBox.Yes:
            return
        self._cancel_tasks()
        super().reject()

    def shutdown(self):
        # Called only by plugin shutdown/cleanup, not by minimize or ordinary
        # rejection. Preserve the user's uncommitted changes as a new revision.
        recovery = None
        if self.has_unsaved_changes():
            try:
                recovery = export_review(self.output_folder, self.review, self.score,
                    self.grid, self.dates, provenance=self.provenance)
                self._saved_history = len(self.review.history)
                self._context_dirty = False
            except (OSError, RuntimeError, ValueError) as error:
                self._cancel_tasks()
                if hasattr(self, 'po_panel'):
                    self.po_panel.dispose()
                    self.po_panel.refresh_button.setEnabled(False)
                    self.po_panel.show_button.setEnabled(False)
                    self.po_panel.apply_button.setEnabled(False)
                QMessageBox.warning(self, 'Revisión sin guardar',
                    'No se pudo guardar una copia de recuperación. La revisión quedará abierta para que la guardes manualmente. ' + str(error))
                self.showNormal()
                return None
        self._cancel_tasks()
        self.done(QDialog.Rejected)
        return recovery

    def _cancel_tasks(self):
        if self._background_task is not None:
            self._background_task.callback=None
            self._background_task.cancel()
            self._background_task=None
        if self._firms_task is not None:
            self._firms_task.callback = None
            self._firms_task.cancel()
            self._firms_task = None
        if self._ems_task is not None:
            self._ems_task.callback = None
            self._ems_task.cancel()
            self._ems_task = None
