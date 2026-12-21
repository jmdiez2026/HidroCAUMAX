"""Automatic burn proposal and independent human raster review in QGIS."""
from pathlib import Path
from copy import deepcopy
from osgeo import osr, gdal
import numpy as np
from qgis.PyQt.QtCore import Qt, QPointF, QRectF, QUrl, QSignalBlocker, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage, QPixmap, QPen, QBrush, QPolygonF, QDesktopServices
from qgis.PyQt.QtWidgets import (QDialog, QGridLayout, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QCheckBox, QMessageBox, QFileDialog, QGraphicsView, QGraphicsScene, QGraphicsItem,
    QInputDialog, QButtonGroup, QSlider, QGraphicsDropShadowEffect, QSizePolicy)
from qgis.core import QgsApplication
from .satellite_firms_dialog import FirmsOptions, FirmsTask, EmsTask
from .satellite_burn_icons import review_item, set_review_icon
from .satellite_burn_classification import BASIC_CLASSES
from .satellite_burn_background import BackgroundTask,background_selection
from .satellite_burn_review import BurnReview, EXCLUDED, NO_DATA
from .polygon_drawing import polygon_mask
from .satellite_polygon_editor import PolygonClassDialog, PolygonGuides, PolygonHistory, class_button
from .satellite_burn_io import BASIC_COLORS as COLORS, EXCLUDED_COLOR, export_review, load_review, validate_reference, reopen_saved, validate_vector_reference


# Visual only. This space is not part of the georeferenced raster.
EDITOR_GREY = (103, 109, 115)
EDITOR_MARGIN = 0.20

class _RasterEditor(QGraphicsView):
    polygon_finished = pyqtSignal()

    def __init__(self, review, changed, parent=None):
        super().__init__(parent)
        self.review, self.changed = review, changed
        self.class_code = 2
        self.action, self.mode, self.view_kind = 'assign', 'class', 'automatic'
        self._pan = None
        self.setScene(QGraphicsScene(self))
        self._margin_item = self.scene().addRect(QRectF(), QPen(Qt.NoPen), QBrush(QColor(*EDITOR_GREY)))
        self._margin_item.setZValue(-1)
        self._background_item = self.scene().addPixmap(QPixmap())
        self._background_item.setZValue(-.5)
        self._background_item.setTransformationMode(Qt.SmoothTransformation)
        self._background_item.hide()
        self._background_visible=False
        self.class_transparency=29
        self._image_item = self.scene().addPixmap(QPixmap())
        self._polygon = self.scene().addPolygon(QPolygonF(), QPen(QColor('#ffffff'), 0))
        self._polygon.setZValue(4)
        self.guides = PolygonGuides(self)
        self._drag = None
        self.setMinimumSize(320, 220)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.refresh(notify=False)

    @property
    def _points(self):
        return self.guides.points

    @_points.setter
    def _points(self, points):
        self.guides.points = points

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
        # Class opacity only; excluded pixels and review-status colours remain
        # legible. NoData is always transparent to the actual visual context.
        alpha=np.where(classes==NO_DATA,0,180 if self._background_visible else 255).astype(np.uint8)
        if self.view_kind!='status':
            alpha[(classes>=0)&(classes<len(COLORS))]=round(255*(100-self.class_transparency)/100)
        rgba=np.empty((h,w,4),dtype=np.uint8)
        rgba[:,:,:3]=rgb
        rgba[:,:,3]=alpha
        image=QImage(rgba.data,w,h,4*w,QImage.Format_RGBA8888).copy()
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

    def set_class_transparency(self,value):
        self.class_transparency=int(value)
        self.refresh(notify=False)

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
        self.refresh(notify=False)

    def clear_polygon(self):
        self._drag = None
        self.guides.clear()
        self._polygon.setPolygon(QPolygonF())

    def _point(self, pos):
        p = self.mapToScene(pos)
        # Scene coordinates still use the raster origin (0, 0); vertices may
        # lie outside it, and polygon_mask clips selection to the original grid.
        return (p.x(), p.y()) if self.sceneRect().contains(p) else None

    def _apply(self, mask, *, keep_classes=False, vertices=None):
        if self.view_kind != 'reviewed':
            return False
        mask &= self.review.automatic != NO_DATA
        if not mask.any():
            return False
        if vertices is not None:
            self.review.apply_polygon(mask, vertices, self.action, self.class_code)
        elif not keep_classes:
            if self.action == 'assign':
                self.review.assign(mask, self.class_code)
            elif self.action == 'confirm':
                self.review.confirm(mask)
            elif self.action == 'revert':
                self.review.revert(mask)
            else:
                return False
        # Commit both operations before the single redraw / P₀ update. Reverting
        # restores the original classes and accepts them for the selected pixels.
        self.review.confirm_pending()
        self.refresh()
        return True

    def apply_polygon(self):
        if self.view_kind != 'reviewed' or self.mode != 'polygon' or len(self._points) < 3:
            return False
        mask = polygon_mask(self.review.automatic.shape, self._points)
        if not self._apply(mask, vertices=self._points):
            return False
        self.clear_polygon()
        return True

    def finish_polygon(self):
        if self.view_kind == 'reviewed' and self.mode == 'polygon' and len(self._points) >= 3:
            self._drag = None
            self.guides.preview.hide()
            self.guides.marker.hide()
            self.polygon_finished.emit()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.mode == 'polygon' and self.view_kind == 'reviewed':
            point = self._point(event.pos())
            if point and not self.guides.closed and (not self._points or self._points[-1] != point):
                self.guides.append(point)
            self.finish_polygon()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if self.mode == 'polygon' and self.view_kind == 'reviewed':
            if event.key() == Qt.Key_Escape:
                self.clear_polygon()
                return
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.finish_polygon()
                return
            if event.key() == Qt.Key_Backspace and self._points:
                self.undo_point()
                return
        super().keyPressEvent(event)

    def undo_point(self):
        self.guides.undo()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton and self.mode == 'polygon' and self.view_kind == 'reviewed':
            self.undo_point()
            return
        if event.button() == Qt.MiddleButton:
            self._pan = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.LeftButton and self.view_kind == 'reviewed':
            if self.mode == 'polygon':
                point = self._point(event.pos())
                if point is not None:
                    if len(self._points) >= 3:
                        start = self.mapFromScene(QPointF(*self._points[0]))
                        if (event.pos() - start).manhattanLength() <= 6:
                            self.finish_polygon()
                            return
                    self._drag = event.pos()
                    self.guides.append(point)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            delta = event.pos() - self._pan
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())
            self._pan = event.pos()
        elif self.mode == 'polygon' and self.view_kind == 'reviewed':
            point = self._point(event.pos())
            self.guides.hover(point)
            if (point and self._drag is not None and event.buttons() & Qt.LeftButton
                    and (event.pos() - self._drag).manhattanLength() >= 5):
                self.guides.append(point, freehand=True)
                self._drag = event.pos()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
        elif event.button() == Qt.LeftButton and self._drag is not None:
            point = self._point(event.pos())
            if point and (event.pos()-self._drag).manhattanLength() >= 3:
                self.guides.append(point)
            self._drag = None
            if self.guides.closed:
                self.finish_polygon()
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
        self._background_slot=None
        self._review_dir = self.output_folder
        self._source_name = self.output_folder.name
        self._background_options={slot:background_selection(self.output_folder,self.dates,slot)
                                  for slot in ('A','B')}
        self._background_loaded=None
        self._context_dirty = False
        self._markers = []
        self._saved_history = 0
        root = QVBoxLayout(self)
        from .burn_po import BURN_CLASSES
        classes = self.review.automatic
        valid = int(np.count_nonzero(classes >= 0))
        proposed = int(np.count_nonzero(np.isin(classes, BURN_CLASSES)))
        summary = QLabel('Antes / después: ' + ' / '.join(dates) +
                         f'   ·   Clasificación automática: {valid:,} píxeles válidos · '
                         f'{proposed:,} con indicios de incendio (incluido el margen).'.replace(',', '.'))
        summary.setWordWrap(True)
        root.addWidget(summary)
        info = QLabel('1. Automática: compara Sentinel-2 antes/después (NBR, NDVI, NDMI, MIRBI; excluye nubes, agua y sombras). '
                      'Los cuatro niveles básicos son evidencia inicial, no porcentajes calibrados. SWIR (infrarrojo de onda corta): resolución nativa 20 m.\n'
                      '2. En Supervisada puedes reasignar clases, confirmar polígonos y revertir cambios. '
                      'Al aplicar se confirman también los píxeles pendientes. La propuesta automática se conserva y la severidad dNBR se calcula aparte.')
        info.setWordWrap(True)
        root.addWidget(info)
        legend = QHBoxLayout()
        self.class_buttons = {}
        for code, label in BASIC_CLASSES:
            text = label + (' · Cambia P₀' if code in (3, 4) else ' · Mantiene P₀')
            swatch = self.class_buttons[code] = class_button(code, text)
            swatch.setToolTip('Elegir para el polígono en dibujo · ' + label)
            swatch.clicked.connect(lambda _, c=code: self._choose_polygon_class(c))
            legend.addWidget(swatch, 1)
        legend.addWidget(QLabel('Gris: sin datos / margen · Violeta: excluido'))
        root.addLayout(legend)
        row = QHBoxLayout()
        row.setSpacing(5)
        self.view = QComboBox()
        for label, key, icon in [('Supervisada', 'reviewed', 'review'),
                                 ('Automática', 'automatic', 'automatic'),
                                 ('Estado de revisión', 'status', 'status')]:
            review_item(self.view, label, key, icon)
        self.view.setCurrentIndex(self.view.findData('automatic'))
        self.view.setItemData(self.view.currentIndex(), 'Propuesta original de solo lectura', Qt.ToolTipRole)
        self.tool = QComboBox()
        review_item(self.tool, 'Por clase', 'class', 'classes')
        review_item(self.tool, 'Por polígono', 'polygon', 'polygon')
        self.action = QComboBox()
        self.source_label = QLabel('Clase actual:')
        self.source_class = QComboBox()
        self.target_label = QLabel('Nueva clase:')
        self.class_choice = QComboBox()
        for combo, role in ((self.source_class, 'old'), (self.class_choice, 'new')):
            for i, name in BASIC_CLASSES:
                review_item(combo, name, i, f'{role}_{i}')
            review_item(combo, 'Excluir', EXCLUDED, role + '_excluded')
            combo.setItemData(combo.count() - 1, 'Excluir / no concluyente', Qt.ToolTipRole)
        self.source_class.setCurrentIndex(1)
        self.class_choice.setCurrentIndex(2)
        for widget in (self.view, self.tool, self.action, self.source_label, self.source_class,
                       self.target_label, self.class_choice):
            if isinstance(widget, QComboBox):
                widget.setSizeAdjustPolicy(QComboBox.AdjustToContents)
                widget.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            row.addWidget(widget)
        self.status = QLabel()
        self.editor = _RasterEditor(self.review, self._update_status)
        self.polygon_prompt = PolygonClassDialog(self)
        self.editor.polygon_finished.connect(self._finish_polygon)
        self.polygon_prompt.accepted.connect(self._assign_finished_polygon)
        self.polygon_prompt.rejected.connect(self.editor.guides.resume)
        self.follow_edge = QPushButton('Seguir borde')
        self.follow_edge.setCheckable(True)
        self.follow_edge.setAutoDefault(False)
        self.follow_edge.setStyleSheet('QPushButton:checked {background:#056962; color:white; font-weight:bold;}')
        self.follow_edge.setToolTip(
            'Pulsa dos puntos del mismo borde para copiar el tramo. También puedes empezar dentro, '
            'salir y volver a entrar para cerrar por el borde. Desactiva para seguir a mano alzada o por puntos.')
        self.follow_edge.toggled.connect(self.editor.guides.toggle)
        row.addWidget(self.follow_edge)
        self.clear_selection = QPushButton('Borrar selección')
        set_review_icon(self.clear_selection, 'clear')
        self.clear_selection.setAutoDefault(False)
        self.clear_selection.clicked.connect(self.editor.clear_polygon)
        row.addWidget(self.clear_selection)
        row.addStretch(1)
        self.apply_selection = QPushButton('Aplicar Re-clasificación')
        self.apply_selection.setAutoDefault(False)
        self.apply_selection.setToolTip(
            'Aplica la operación, confirma todos los píxeles pendientes y actualiza la alternativa de P₀. '
            'Para aceptar la propuesta sin cambios, selecciona la misma clase actual y nueva.')
        self.apply_selection.setStyleSheet(
            'QPushButton{background:#087550;color:white;border:1px solid #04583c;'
            'border-radius:4px;padding:0 10px;font-weight:bold;}'
            'QPushButton:hover{background:#09875d;} QPushButton:pressed{background:#055538;}'
            'QPushButton:disabled{background:#e2eee8;color:#50675c;border-color:#acc7b9;}')
        shadow = QGraphicsDropShadowEffect(self.apply_selection)
        shadow.setOffset(0, 1)
        shadow.setBlurRadius(6)
        shadow.setColor(QColor(12, 57, 39, 110))
        self.apply_selection.setGraphicsEffect(shadow)
        self.apply_selection.clicked.connect(self._apply_selection)
        self.apply_selection.setFixedHeight(self.view.sizeHint().height())
        row.addWidget(self.apply_selection)
        root.addLayout(row)
        background_row = QHBoxLayout()
        self.fit_button = QPushButton('Ajustar imagen')
        set_review_icon(self.fit_button, 'fit')
        self.fit_button.setAutoDefault(False)
        self.fit_button.clicked.connect(self.editor.fit)
        background_row.addWidget(self.fit_button)
        background_row.addWidget(QLabel('Sentinel-2 · Color natural'))
        self.background_group=QButtonGroup(self)
        self.background_group.setExclusive(True)
        self.background_checks={}
        for slot in ('A','B'):
            day,_,manifest=self._background_options[slot]
            check=QCheckBox('Escenario '+slot)
            check.setToolTip(day + ('' if manifest else ' · fecha cronológica de la revisión (sin manifiesto A/B)'))
            self.background_group.addButton(check)
            self.background_checks[slot]=check
            background_row.addWidget(check)
            check.clicked.connect(lambda checked,key=slot:self._select_background(key) if checked else None)
        self.background_checks['B'].setChecked(True)
        self.background_status=QLabel('')
        self.background_status.setMinimumWidth(80)
        background_row.addWidget(self.background_status,1)
        background_row.addWidget(QLabel('Transparencia'))
        self.class_transparency_slider=QSlider(Qt.Horizontal)
        self.class_transparency_slider.setRange(0,100)
        self.class_transparency_slider.setValue(self.editor.class_transparency)
        self.class_transparency_slider.setMinimumWidth(100)
        self.class_transparency_slider.setMaximumWidth(185)
        self.class_transparency_slider.setToolTip('0 %: colores opacos · 100 %: solo fondo. No cambia la clasificación ni el P₀.')
        self.class_transparency_slider.setAccessibleName('Transparencia de las clases de probabilidad')
        self.class_transparency_slider.valueChanged.connect(self.editor.set_class_transparency)
        background_row.addWidget(self.class_transparency_slider)
        root.addLayout(background_row)
        canvas = QGridLayout()
        canvas.addWidget(self.editor, 0, 0)
        self.polygon_history = PolygonHistory(self)
        self.polygon_table = self.polygon_history.table
        self.polygon_modify = self.polygon_history.modify
        self.polygon_class = self.polygon_history.target
        self.polygon_toggle = self.polygon_history.toggle
        canvas.addWidget(self.polygon_history, 0, 1)
        canvas.setColumnStretch(0, 1)
        root.addLayout(canvas, 1)
        self.view.currentIndexChanged.connect(self._view_changed)
        self.tool.currentIndexChanged.connect(self._tool_changed)
        self.action.currentIndexChanged.connect(self._action_changed)
        self.source_class.currentIndexChanged.connect(self._update_edit_controls)
        self.class_choice.currentIndexChanged.connect(self._update_edit_controls)
        # Anchor actions to the viewer, outside the scrolling scene.
        buttons = QVBoxLayout()
        buttons.setSpacing(4)
        buttons.setContentsMargins(0, 0, self.editor.verticalScrollBar().sizeHint().width() + 6,
                                   self.editor.horizontalScrollBar().sizeHint().height() + 6)
        self.review_buttons = []
        for label, slot, icon in (
                ('Revertir todo', self._revert_all, 'reset'),
                ('Abrir revisión guardada', self._open, 'open'),
                ('Guardar nueva revisión', self._save, 'save')):
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.setStyleSheet('QPushButton {text-align:left; padding:2px 6px;}')
            set_review_icon(button, icon)
            button.clicked.connect(slot)
            buttons.addWidget(button)
            self.review_buttons.append(button)
        self.revert_all_button = self.review_buttons[0]
        canvas.addLayout(buttons, 0, 0, Qt.AlignBottom | Qt.AlignRight)
        self._tool_changed()
        self._update_status()
        # The external reference and FIRMS/EMS controls have been removed
        # from this dialog. Keep legacy provenance readable on saved reviews.
        if basin_source is not None:
            from .burn_po_panel import BurnPoPanel
            self.po_panel = BurnPoPanel(self, basin_source)
            root.insertWidget(3, self.po_panel)
            background_row.addWidget(self.po_panel.show_button)
            self.finished.connect(self.po_panel.dispose)

    def _select_background(self,slot):
        if self._background_slot==slot:
            if self._background_task is not None or self._background_loaded==slot:
                return
        if self._background_task is not None:
            self._background_task.callback=None
            self._background_task.cancel()
            self._background_task=None
        self._background_slot=slot
        self._background_loaded=None
        # Do not show the other acquisition while the selected one downloads.
        self.editor.show_background(False)
        day,ids,_=self._background_options[slot]
        task=self._background_task=BackgroundTask(self.output_folder,self.grid,day,ids,self._background_finished)
        self.background_status.setText(f'{slot} · {day} · descargando…')
        self.background_status.setToolTip('')
        task.progressChanged.connect(lambda value:self.background_status.setText(
            f'{slot} · {day} · {int(value)} %') if self._background_task is task else None)
        if QgsApplication.taskManager().addTask(task)==0:
            self._background_task=None
            self.background_status.setText(f'{slot} · no disponible · pulse para reintentar')
            self.background_status.setToolTip('No se pudo iniciar la descarga.')

    def _background_finished(self,task,ok):
        if task is not self._background_task:return
        self._background_task=None
        slot=self._background_slot
        if ok and task.result:
            self.editor.set_background(*task.result)
            self._background_loaded=slot
            self.background_status.setText(f'{slot} · {task.day}')
            self.background_status.setToolTip('Color natural de la fecha exacta seleccionada.')
        else:
            self.background_status.setText(f'{slot} · no disponible · pulse para reintentar')
            self.background_status.setToolTip(task.error or 'Descarga cancelada.')
            # The editor remains usable, with no silent substitution of a date.

    @classmethod
    def from_saved(cls, folder, parent=None, *, basin_source=None):
        data = reopen_saved(folder)
        grid, review = data['grid'], data['review']
        dialog = cls(review.automatic, grid['gt'], grid['wkt'], data['base'], data['dates'],
                     parent, score=data['score'], provenance=review.saved_provenance, basin_source=basin_source)
        dialog._source_name = data['source_name']
        dialog._review_dir = Path(folder).parent
        dialog.review = review
        dialog._show_saved_review()
        return dialog

    def _show_saved_review(self):
        # Show the same classification used to compute the loaded P₀ alternative.
        self.editor.review = self.review
        self.follow_edge.setChecked(False)
        if self.review.polygons():
            self.tool.setCurrentIndex(self.tool.findData('polygon'))
        with QSignalBlocker(self.view):
            self.view.setCurrentIndex(self.view.findData('reviewed'))
        self._view_changed()
        self._update_status()
        self._render_firms()
        self._saved_history = len(self.review.history)
        self._context_dirty = False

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
        if not QgsApplication.taskManager().addTask(task):
            self._ems_task = None

    def _ems_finished(self, task, ok):
        if task is not self._ems_task:
            return
        self._ems_task = None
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
        if not QgsApplication.taskManager().addTask(task):
            self._firms_task = None
            QMessageBox.warning(self, 'NASA FIRMS', 'QGIS no pudo iniciar la consulta.')

    def _firms_finished(self, task, ok):
        if task is not self._firms_task:
            return
        self._firms_task = None
        if not ok:
            QMessageBox.warning(self, 'NASA FIRMS', task.error or 'Consulta cancelada.')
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
            return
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

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_fit:
            self._initial_fit = True
            self.editor.fit()
            self._select_background('B')

    def _update_status(self):
        valid = self.review.automatic != NO_DATA
        count = int(valid.sum())
        pending = int(np.count_nonzero(valid & (self.review.status == 0)))
        self.status.setText(f'{count:,} píxeles válidos · {pending:,} pendientes · {count-pending:,} revisados')
        self.view.setToolTip(self.status.text())
        self.polygon_history.update_history()
        if hasattr(self, 'po_panel'):
            self.po_panel.schedule()

    def _view_changed(self):
        self.editor.set_view(self.view.currentData())
        self.class_transparency_slider.setEnabled(self.view.currentData()!='status')
        self._update_edit_controls()

    def _tool_changed(self):
        self.editor.mode = self.tool.currentData()
        self.editor.clear_polygon()
        action = ('Asignar clase', 'assign') if self.editor.mode == 'class' else ('Confirmar', 'confirm')
        with QSignalBlocker(self.action):
            self.action.clear()
            for title, key in (action, ('Revertir', 'revert')):
                review_item(self.action, title, key, key)
            if self.editor.mode == 'polygon':
                review_item(self.action, 'Asignar clase', 'assign', 'assign')
            self.action.setCurrentIndex(0)
        self._action_changed()

    def _action_changed(self):
        self.editor.action = self.action.currentData()
        self._update_edit_controls()

    def _choose_polygon_class(self, code):
        self.action.setCurrentIndex(self.action.findData('assign'))
        self.class_choice.setCurrentIndex(self.class_choice.findData(code))
        self._update_edit_controls()

    def _finish_polygon(self):
        if self.polygon_prompt.isVisible():
            return
        mask = polygon_mask(self.review.automatic.shape, self.editor._points)
        if not (mask & (self.review.automatic != NO_DATA)).any():
            self.editor.guides.resume()
            QMessageBox.information(self, 'Polígono', 'El polígono no incluye píxeles válidos. Revisa el contorno.')
            return
        self.polygon_prompt.open()

    def _assign_finished_polygon(self):
        self._choose_polygon_class(self.polygon_prompt.code)
        self._apply_selection()

    def _update_edit_controls(self):
        by_class = self.tool.currentData() == 'class'
        editable = self.view.currentData() == 'reviewed'
        assign = self.action.currentData() == 'assign'
        self.editor.class_code = self.class_choice.currentData()
        for code, button in self.class_buttons.items():
            button.setEnabled(editable and not by_class)
            button.setChecked(button.isEnabled() and assign and code == self.editor.class_code)
        self.tool.setEnabled(editable)
        self.action.setEnabled(editable)
        self.revert_all_button.setEnabled(editable)
        self.follow_edge.setVisible(editable and not by_class)
        self.polygon_history.update_history()
        for widget in (self.source_label, self.source_class):
            widget.setVisible(by_class)
            widget.setEnabled(by_class and editable)
        self.target_label.setVisible(by_class and assign)
        self.target_label.setEnabled(editable)
        self.class_choice.setVisible(assign)
        self.class_choice.setEnabled(assign and editable)
        self.clear_selection.setVisible(not by_class)
        self.clear_selection.setEnabled(editable and not by_class)
        set_review_icon(self.apply_selection, 'apply' if by_class else 'applypolygon')
        self.apply_selection.setEnabled(editable)
        if not editable:
            hint = 'Para editar selecciona Supervisada'
        elif not by_class:
            hint = 'Doble clic o Intro para elegir clase · Clic derecho para quitar un punto · Esc para borrar el dibujo'
        elif assign and self.source_class.currentData() == self.class_choice.currentData():
            hint = 'Confirmar pendientes sin cambiar clases'
        else:
            hint = 'Clase completa, incluido el margen de la cuenca'
        self.editor.setToolTip(hint + ' · Rueda para zoom · Botón central para desplazar')

    def _apply_selection(self):
        if self.view.currentData() != 'reviewed':
            return
        if self.tool.currentData() == 'polygon':
            try:
                if not self.editor.apply_polygon():
                    self.editor.setToolTip('Dibuja un polígono con tres o más vértices que incluya píxeles válidos.')
            except ValueError as error:
                QMessageBox.warning(self, 'No se pudo aplicar el polígono', str(error))
            return
        source = self.source_class.currentText()
        target = self.class_choice.currentText()
        assign = self.action.currentData() == 'assign'
        keep = assign and self.source_class.currentData() == self.class_choice.currentData()
        if keep:
            mask = (self.review.automatic >= 0) & (self.review.status == 0)
            operation = 'Mantener las clases actuales'
        else:
            mask = self.review.class_mask(self.source_class.currentData())
            operation = f'{source} → {target}' if assign else f'Revertir {source} a la propuesta automática'
        count = int(mask.sum())
        if not count:
            message = 'No quedan píxeles pendientes.' if keep else 'No hay píxeles de la clase seleccionada.'
            QMessageBox.information(self, 'Por clase', message)
            return
        if QMessageBox.question(self, 'Supervisión por clase',
                f'{operation} ({count:,} píxeles).\nSe confirmarán todos los pendientes, incluido el margen de la cuenca. '
                '¿Continuar?', QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.editor._apply(mask, keep_classes=keep)

    def _revert_all(self):
        if self.view.currentData() != 'reviewed':
            return
        mask = self.review.status != 0
        if mask.any() and QMessageBox.question(self, 'Revertir', '¿Descartar todas las correcciones actuales?') == QMessageBox.Yes:
            self.review.reset_polygons(mask)
            self.editor.clear_polygon()
            self.editor.refresh()

    @staticmethod
    def choose_review(parent, directory):
        path, _ = QFileDialog.getOpenFileName(
            parent, 'Abrir revisión guardada', str(directory),
            'Revisión de incendio (*.zip revision.json)')
        if path and Path(path).name.lower() == 'revision.json':
            return str(Path(path).parent)
        return path

    def _open(self):
        owner = getattr(self, '_satellite_owner', None)
        if owner is not None:
            owner._open_satellite()
            return
        path = self.choose_review(self, self._review_dir)
        if not path:
            return
        if (self._context_dirty or len(self.review.history) != self._saved_history) and QMessageBox.question(
                self, 'Abrir revisión', '¿Descartar los cambios aún no guardados?') != QMessageBox.Yes:
            return
        try:
            self.review = load_review(path, self.review.automatic, self.grid, self.dates, self.output_folder,
                                      source_name=self._source_name)
            self._review_dir = Path(path).parent
            self.provenance = deepcopy(self.review.saved_provenance)
            self._show_saved_review()
        except (ValueError, OSError, RuntimeError) as error:
            QMessageBox.warning(self, 'No se pudo abrir la revisión', str(error))

    def bind_satellite(self, owner):
        self._satellite_owner = owner
        self.review_buttons[1].setText('Abrir')
        button = self.review_buttons[2]
        button.setText('Guardar satélite')
        button.setToolTip('Guarda imágenes, consulta y revisión en el mismo archivo .hidrosatelite.')

    def _save(self):
        owner = getattr(self, '_satellite_owner', None)
        if owner is not None:
            return owner._save_satellite(review=self)
        default = self._review_dir / ('Revision_incendio_' + '_'.join(self.dates) + '.zip')
        selected, _ = QFileDialog.getSaveFileName(
            self, 'Guardar nueva revisión', str(default), 'Revisión de incendio (*.zip)')
        if not selected:
            return
        path = Path(selected)
        if path.suffix.lower() != '.zip':
            path = Path(selected + '.zip')
            if path.exists() and QMessageBox.question(
                    self, 'Guardar revisión', f'¿Reemplazar {path.name}?',
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        try:
            export_review(self.output_folder, self.review, self.score, self.grid, self.dates,
                          provenance=self.provenance, archive=path, source_name=self._source_name)
            self._review_dir = path.parent
            self._saved_history = len(self.review.history)
            self._context_dirty = False
        except (ValueError, OSError, RuntimeError) as error:
            QMessageBox.critical(self, 'Error al guardar', str(error)); return
        QMessageBox.information(self, 'Guardada', 'Clasificaciones y estado de revisión guardados en:\n' + str(path))

    def has_unsaved_changes(self):
        return self._context_dirty or len(self.review.history) != self._saved_history

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.editor.mode == 'polygon' and self.editor._points:
            self.editor.clear_polygon()
            return
        super().keyPressEvent(event)

    def reject(self):
        if getattr(self, '_satellite_owner', None) is not None and self.has_unsaved_changes():
            answer = QMessageBox.question(self, 'Cerrar revisión',
                '¿Guardar la reclasificación junto con las imágenes antes de cerrar?',
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
            if answer == QMessageBox.Save:
                job = self._save()
                if job is not None:
                    job.close_editor = True
                return
            if answer != QMessageBox.Discard:
                return
        elif self.has_unsaved_changes() and QMessageBox.question(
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
                    self.apply_selection.setEnabled(False)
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
