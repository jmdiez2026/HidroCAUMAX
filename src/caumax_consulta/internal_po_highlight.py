"""One transient selection across the internal, MITECO and AdrL Po tables."""
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QTimer, QEvent, QItemSelectionModel
from qgis.PyQt.QtGui import QColor, QPixmap
from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
    QgsFeature, QgsFillSymbol, QgsGeometry, QgsMapClippingRegion, QgsMapRendererParallelJob,
    QgsMapSettings, QgsPalettedRasterRenderer, QgsProject, QgsRasterLayer, QgsTask, QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas

from .delineation_cleanup import register_overlay, remove_overlay


_KIND = 'po_internal'
_FIELDS = ('group', 'code', 'description', 'slope', 'tillage')
_RESULTS = {'po_siose':'po_siose_result', _KIND: 'po_internal_result', 'po': 'p0_result', 'po500': 'po_miteco_result'}


class _SelectionTask(QgsTask):
    """Reconstruct intersections in a worker. QGIS layers stay on the GUI thread."""
    def __init__(self, analysis, result, internal, selection, callback):
        super().__init__('HidroCAUMAX · Selección en la tabla de Po', QgsTask.CanCancel)
        self.args = analysis, result, internal, selection
        self.callback = callback
        self.error = ''
        self.shapes = ()

    def run(self):
        from .po_reference_selection import selection_wkb
        try:
            self.shapes = tuple(selection_wkb(*self.args, cancelled=self.isCanceled))
            return bool(self.shapes) and not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        if self.callback:
            self.callback(self, success)


def _vector_mask(shapes, crs):
    layer = QgsVectorLayer('MultiPolygon', 'Selección de Po', 'memory')
    layer.setCrs(crs)
    features = []
    for wkb in shapes:
        geometry = QgsGeometry()
        geometry.fromWkb(wkb)
        if geometry.isEmpty():
            raise ValueError('Falta la geometría de la selección de Po.')
        geometry.convertToMultiType()
        feature = QgsFeature()
        feature.setGeometry(geometry)
        features.append(feature)
    if not layer.dataProvider().addFeatures(features)[0]:
        raise ValueError('No se puede dibujar la selección de Po.')
    layer.updateExtents()
    symbol = QgsFillSymbol.createSimple({'color': '255,0,155,190', 'outline_style': 'no'})
    layer.renderer().setSymbol(symbol)
    return layer


def _mask_layer(path, fingerprint, selection):
    """Match the class index to its actual Po product, never to its numerical Po value."""
    from .internal_po_hover import open_classes
    dataset, labels = open_classes(path, fingerprint)
    dataset = None
    ids = {index for index, label in enumerate(labels) if isinstance(label, dict) and
           not label.get('parts') and any(
               tuple(part.get(key) for key in _FIELDS[:len(selection)]) == selection
               for part in label.get('fractions') or [label])}
    if not ids:
        raise ValueError('No se encuentra esta clase en el ráster de Po actual.')
    layer = QgsRasterLayer(str(Path(path).with_suffix('.classes.tif')), 'Selección de Po', 'gdal')
    if not layer.isValid():
        raise ValueError('No se puede visualizar el ráster de clases de Po.')
    colour = QColor(255, 0, 155, 190)
    classes = [QgsPalettedRasterRenderer.Class(key, colour, str(key)) for key in ids]
    layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, classes))
    shapes = [bytes.fromhex(wkb) for row in labels[1:] for i, _, wkb in row.get('parts', ()) if i in ids]
    return [layer, _vector_mask(shapes, layer.crs())] if shapes else [layer]


def _settings(canvas, mask, analysis):
    """Let QGIS sample just the current view, reproject, and exclude the buffer."""
    settings = QgsMapSettings(canvas.mapSettings())
    settings.setBackgroundColor(QColor(Qt.transparent))
    settings.setLayers(mask)
    basin = QgsGeometry()
    basin.fromWkb(analysis.geometry_wkb)
    crs = QgsCoordinateReferenceSystem()
    if not crs.createFromWkt(analysis.crs_wkt) or basin.isEmpty():
        raise ValueError('No se puede localizar la cuenca de Po.')
    if crs != settings.destinationCrs():
        basin.transform(QgsCoordinateTransform(crs, settings.destinationCrs(), settings.transformContext()))
    region = QgsMapClippingRegion(basin)
    region.setFeatureClip(QgsMapClippingRegion.FeatureClippingType.ClipPainterOnly)
    settings.setClippingRegions([region])
    return settings


class InternalPoHighlight(QObject):
    """A private raster renderer and canvas pixmap. Neither enters the project."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget
        self.table = self.widget.po_internal_table
        self._tables = {_KIND: self.table}
        self._kind = _KIND
        self._task = None
        canvas = getattr(dialog.iface, 'mapCanvas', lambda: None)()
        self.canvas = canvas if isinstance(canvas, QgsMapCanvas) else None
        self.project = QgsProject.instance()
        self._mask = self._item = self._job = self._selection = self._source = self._layer_id = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._render)
        self._connections = []
        if self.canvas is None:
            return
        self._connections = [
            (self.table.highlight_requested, self.toggle),
            (self.project.layersRemoved, self._removed),
            (self.project.layerTreeRoot().visibilityChanged, self._visibility),
            (self.widget.changed, self._state_changed),
            (self.canvas.extentsChanged, self._refresh),
            (self.canvas.destinationCrsChanged, self._refresh),
            (self.canvas.rotationChanged, self._refresh),
        ]
        for source, panel in getattr(self.widget, 'po_reference_panels', {}).items():
            kind = 'po' if source in ('adr100','external') else 'po500'
            self._tables[kind] = panel.table
            self._connections.extend([
                (panel.table.highlight_requested, lambda row, key=kind: self.toggle(row, key)),
                (panel.details_button.toggled, lambda opened, key=kind: self._collapsed(opened, key)),
            ])
        if hasattr(self.widget, '_internal_panel'):
            self._connections.append((self.widget._internal_panel.details_button.toggled,
                                      lambda opened: self._collapsed(opened, _KIND)))
        if hasattr(self.widget,'siose_controls'):
            ui=self.widget.siose_controls
            self._tables['po_siose']=ui.table
            self._connections.extend([
                (ui.table.highlight_requested,lambda row:self.toggle(row,'po_siose')),
                (ui.details.toggled,lambda opened:self._collapsed(opened,'po_siose'))])
        for signal, callback in self._connections:
            signal.connect(callback)
        self._pressed=None
        self.canvas.viewport().installEventFilter(self)

    def layer(self,kind):
        if kind=='po_siose':
            return self.widget.siose_controls.layer('po')
        return self.dialog._active_clip_layer(kind)

    def eventFilter(self,watched,event):
        if event.type() not in (QEvent.MouseButtonPress,QEvent.MouseButtonRelease):
            return False
        from qgis.gui import QgsMapToolPan
        tool=self.canvas.mapTool()
        if event.modifiers()!=Qt.NoModifier or (tool is not None and not isinstance(tool,QgsMapToolPan)):
            self._pressed=None
            return False
        if event.button()!=Qt.LeftButton or self.dialog._disposed or not self.widget.p0_group.isVisible():
            return False
        if event.type()==QEvent.MouseButtonPress:
            self._pressed=event.pos()
            return False
        start,self._pressed=self._pressed,None
        if start is None or (event.pos()-start).manhattanLength()>3:
            return False
        try:
            self.pick(event.pos())
        except (ValueError,RuntimeError,OSError,QgsCsException,TypeError,IndexError,KeyError) as error:
            self._error(error)
        return False

    def pick(self,pos):
        from .po_pick import matching_rows
        source=self.widget.selected_po_source()
        if source=='none':
            return
        kind=self.dialog._po_kind(source)
        layer=self.layer(kind)
        current=self.dialog.iface.activeLayer()
        if current is None or current.isEditable():
            return
        if current!=layer and not (kind=='po_siose' and current==self.widget.siose_controls.layer('vector')):
            return
        node=self.project.layerTreeRoot().findLayer(current.id())
        if node is None or not node.isVisible():
            return
        table=self._tables[kind]
        point=self.canvas.getCoordinateTransform().toMapCoordinates(pos.x(),pos.y())
        matches=matching_rows(self.dialog.analysis,self.widget._state,kind,table._rows,point,
                              self.canvas.mapSettings().destinationCrs(),self.project)
        self.clear()
        table.clearSelection()
        if not matches:
            return
        if kind=='po_siose':
            button=self.widget.siose_controls.details
        elif kind==_KIND:
            button=self.widget._internal_panel.details_button
        else:
            button=self.widget.po_reference_panels[source].details_button
        button.setChecked(True)
        model=table.selectionModel()
        for row in matches:
            model.select(table.model().index(row,2),QItemSelectionModel.Select|QItemSelectionModel.Rows)
        table.scrollToItem(table.item(matches[0],2),table.PositionAtCenter)


    def _collapsed(self, opened, kind):
        if not opened and kind == self._kind:
            self.clear()

    def _identity(self, state):
        def key(kind):
            entry = state.get(_RESULTS[kind]) or {}
            return entry.get('source_path'), entry.get('edited_clip_path'), entry.get('edited_clip_sha256')
        return state.get('basin_fingerprint'), key(self._kind), key(_KIND)

    def toggle(self, selection, kind=_KIND):
        repeated = (self._kind, self._selection) == (kind, selection)
        self.clear(deselect=repeated or kind != self._kind)
        if self.canvas is None or repeated or self.dialog._disposed:
            return
        state = self.widget.snapshot() or {}
        result = state.get(_RESULTS[kind]) or {}
        if not result.get('source_path'):
            return
        self._kind = kind
        self._selection = selection
        self._source = self._identity(state)
        try:
            if kind=='po_siose':
                if self.layer(kind) is None:
                    info=state['po_siose_info']
                    self.widget.siose_controls.display(info['clip'],info['buffer_metres'])
            elif self.layer(kind) is None and not self._clipping():
                if result.get('edited_clip_path'):
                    self.dialog._show_edited_crop(kind, result)
                elif kind == _KIND:
                    self.dialog._clip_po_to_basin(kind)
                else:
                    self.dialog._start_official_crop(kind, source=result['source_path'], preview_only=True)
            if kind in ('po','po500'):
                internal = state.get('po_internal_result')
                if not any(row.get('internal_po') is not None for row in self._tables[kind]._rows):
                    internal = None
                self._task = _SelectionTask(self.dialog.analysis, result, internal, selection, self._ready)
                if QgsApplication.taskManager().addTask(self._task) == 0:
                    self._task = None
                    raise RuntimeError('No se pudo iniciar la selección de Po.')
            self._render()
        except (ValueError, OSError, RuntimeError) as error:
            self._error(error)

    def _clipping(self):
        return getattr(self.dialog, '_' + self._kind + '_clip_task', None) is not None

    def _error(self, error):
        self.clear()
        self.dialog.iface.messageBar().pushMessage(
            'Selección de Po', str(error), level=Qgis.Warning, duration=6)

    def _ready(self, task, success):
        if self._task is not task or self.dialog._disposed:
            return
        self._task = None
        if not success:
            self._error(task.error or 'No se encontró la superficie de la fila en esta capa.')
            return
        try:
            crs = QgsCoordinateReferenceSystem()
            if not crs.createFromWkt(self.dialog.analysis.crs_wkt):
                raise ValueError('No se puede identificar el sistema de coordenadas de la cuenca.')
            self._mask = [_vector_mask(task.shapes, crs)]
            self._timer.stop()
            self._render()
        except (ValueError, RuntimeError) as error:
            self._error(error)

    def _state_changed(self):
        if self._source is not None:
            state = self.widget.snapshot() or {}
            if self._source != self._identity(state):
                self.clear()

    def _removed(self, ids):
        if self._layer_id in ids:
            self.clear()

    def _visibility(self, *_):
        if self._layer_id:
            node = self.project.layerTreeRoot().findLayer(self._layer_id)
            if node is None or not node.isVisible():
                self.clear()

    def _refresh(self):
        if self._selection is not None:
            self._stop_render()
            self._timer.start(80)

    def _render(self):
        if self._selection is None or self.dialog._disposed or sip.isdeleted(self.canvas):
            return
        layer = self.layer(self._kind)
        if layer is None:
            if self._clipping():
                self._timer.start(80)
            else:
                self.clear()
            return
        try:
            if self._layer_id is None:
                node = self.project.layerTreeRoot().findLayer(layer.id())
                if node is not None and not node.isVisible():
                    node.setItemVisibilityCheckedParentRecursive(True)
                self._layer_id = layer.id()
                self.dialog.iface.setActiveLayer(layer)
            if self._task is not None:
                return
            if self._mask is None:
                self._mask = _mask_layer(self._source[1][0], self._source[0], self._selection)
            settings = _settings(self.canvas, self._mask, self.dialog.analysis)
            self._job = QgsMapRendererParallelJob(settings)
            self._job.finished.connect(self._finished)
            self._job.start()
        except (ValueError, OSError, RuntimeError, QgsCsException) as error:
            self._error(error)

    def _finished(self):
        job = self._job
        if job is None or job != self.sender():
            return
        self._job = None
        image = job.renderedImage()
        job.deleteLater()
        if self._selection is None or sip.isdeleted(self.canvas) or image.isNull():
            return
        item = self.canvas.scene().addPixmap(QPixmap.fromImage(image))
        self._item = register_overlay(self.canvas, item)
        item.setPos(self.canvas.mapToScene(0, 0))
        item.setAcceptedMouseButtons(Qt.NoButton)
        item.setZValue(100)

    def _stop_render(self):
        self._timer.stop()
        remove_overlay(self._item)
        self._item = None
        if self._job is not None:
            job, self._job = self._job, None
            job.finished.disconnect(self._finished)
            job.cancel()
            job.deleteLater()

    def clear(self, *, deselect=True):
        self._stop_render()
        if self._task is not None:
            self._task.callback = None
            self._task.cancel()
            self._task = None
        active = self._tables[self._kind]
        if deselect and self._selection is not None and not sip.isdeleted(active):
            active.clearSelection()
        self._mask = self._selection = self._source = self._layer_id = None

    def dispose(self):
        if self.canvas is not None and not sip.isdeleted(self.canvas):
            self.canvas.viewport().removeEventFilter(self)
        self.clear()
        for signal, callback in self._connections:
            try:
                signal.disconnect(callback)
            except (TypeError, RuntimeError):
                pass
        self._connections = []

