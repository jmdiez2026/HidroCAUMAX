"""One automatic P₀ preview, keyed by source, exact basin and active DEM."""
from pathlib import Path
from qgis.PyQt.QtCore import QObject, QSignalBlocker, QTimer
from qgis.core import Qgis, QgsProject
from .basin_hydrology import basin_fingerprint
from .po_clip import BUFFER_METRES_PROPERTY, set_buffer_visible


class AutoPoPreview(QObject):
    def __init__(self, dialog, *, preserve_initial=False):
        super().__init__(dialog)
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget
        self.context = None
        self.started = False
        self.initial_pending = not preserve_initial
        self.failed = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.sync)
        self.widget.changed.connect(self.schedule)
        self.widget.soil_analysis_changed.connect(self.schedule)
        self.widget.po_source_changed.connect(self.schedule)
        QgsProject.instance().layersRemoved.connect(self.schedule)

    def schedule(self, *_):
        if self.started and not self.dialog._disposed:
            self.timer.start(0)

    def enter(self):
        self.started = True
        self.schedule()

    def context_key(self):
        d = self.dialog
        if d.analysis is None or not self.widget.snapshot():
            return None
        a = d.analysis
        source=self.widget.selected_po_source()
        key=(source, basin_fingerprint(a),float(a.cell_width),float(a.cell_height),str(d.query.dem_path))
        if source in ('internal','siose'):
            from .po_soil import choice_key
            key+=(choice_key(self.widget.po_soil_choice()),)
        return key

    def reset_buffer(self, kind):
        w = self.widget
        if kind == 'po_siose':
            check = w.siose_controls.buffer
        else:
            check = {'po': w.po_buffer_check, 'po500': w.po_miteco_buffer_check,
                     'po_internal': w.po_internal_buffer_check}[kind]
        with QSignalBlocker(check):
            check.setChecked(False)

    def force(self):
        self.failed=None
        kind=self.dialog._po_kind(self.widget.selected_po_source())
        if kind != 'po_siose':
            self.dialog._cancel_po_preview_task(kind)
            if not self.dialog._crop_record(kind).get('edited_clip_path'):
                self.dialog._detach_po_views((kind,))
        self.schedule()

    def request_key(self):
        key = self.context_key()
        if key is None:
            return None
        kind = self.dialog._po_kind(key[0])
        if kind == 'po_siose':
            return key
        record = self.dialog._crop_record(kind)
        width = self.buffer_metres(kind)
        return key, str(record.get('source_path') or ''), record.get('edited_clip_sha256'), width

    def buffer_metres(self, kind):
        if not self.widget.buffer_visible(kind):
            return 0
        if kind == 'po_internal':
            return self.dialog._internal_po_controller.metres
        return self.dialog._clip_buffer_metres(kind)

    def is_current(self, request):
        return request is not None and request == self.request_key()

    def fail(self, request, message):
        self.failed = request
        self.dialog.iface.messageBar().pushMessage(
            'P₀', str(message), level=Qgis.Warning, duration=7)

    def sync(self):
        d, w = self.dialog, self.widget
        if not self.started or d._disposed:
            return
        if (d._saving_project or d._resolution_pending or d._surface_pending or not d._surface_valid
                or getattr(d, '_clc_mdt25_pending', False)):
            if d.analysis is not None:
                self.timer.start(250)
            return
        if getattr(d, '_delineation_cleared', False):
            return
        if self.initial_pending:
            if d._resolution_controller is None or w.snapshot() is None:
                self.timer.start(250)
                return
            self.initial_pending = False
            w.set_po_source('miteco500')
            choice = d.resolution_checkboxes.get('500')
            if choice is not None and choice.isEnabled() and d._active_resolution_key != '500':
                choice.setChecked(True)
                d._select_resolution('500')
                if d._resolution_pending:
                    self.timer.start(250)
                    return
        key = self.context_key()
        if key is None:
            return
        kind = d._po_kind(key[0])
        changed = key != self.context
        if changed:
            self.context = key
            self.failed = None
            self.reset_buffer(kind)
            # Old sources are no longer the active calculation. Release before
            # launching another worker, including a queued worker of another kind.
            d._prune_po_previews(kind)
        if d._basin_hydrology_busy():
            self.timer.start(250)
            return
        if kind == 'po_siose':
            try:
                w.siose_controls.ensure_preview()
            except (OSError,ValueError,RuntimeError) as error:
                w.siose_controls.status.setText('No se pudo mostrar el recorte SIOSE AR: '+str(error))
            return
        record = d._crop_record(kind)
        if record.get('mean_mm') is None or record.get('status') not in ('ok', 'partial'):
            return
        if kind == 'po_internal' and d._internal_po_controller.busy:
            self.timer.start(250)
            return
        request = self.request_key()
        if self.failed == request:
            return
        task = getattr(d, '_' + kind + '_clip_task')
        if task is not None:
            if getattr(task, 'auto_request', None) != request:
                d._cancel_po_preview_task(kind)
            else:
                return
        source = str(record.get('source_path') or '').split('|', 1)[0]
        layer = d._active_clip_layer(kind)
        wanted = self.buffer_metres(kind)
        if layer is not None:
            prefix = '_' + kind
            actual = int(layer.customProperty(BUFFER_METRES_PROPERTY, 0) or 0)
            edited = bool(record.get('edited_clip_path'))
            matched = (getattr(d, prefix+'_clip_fingerprint') == key[1]
                       and getattr(d, prefix+'_clip_source') == source
                       and (kind == 'po_internal' or
                            layer.customProperty('HidroCAUMAX/po_view_mdt_metres') == max(key[2:4])))
            if matched and (actual == wanted or edited or not Path(source).is_file()):
                set_buffer_visible(layer, bool(wanted))
                node=QgsProject.instance().layerTreeRoot().findLayer(layer.id())
                if node is not None:
                    node.setItemVisibilityChecked(True)
                return
        if record.get('edited_clip_path'):
            try:
                # The edit is part of the mean: never silently replace it by
                # an unedited native source. Its exported TIFF remains protected.
                d._show_edited_crop(kind, record)
                d._prune_po_previews(kind)
            except (OSError, ValueError, RuntimeError) as error:
                self.fail(request, error)
            return
        if not source or not Path(source).is_file():
            if layer is None:
                self.fail(request, 'No se encuentra el ráster P₀ de la alternativa seleccionada.')
            return
        if not d._can_start_official_crop(kind):
            return
        d._start_official_crop(kind, source=source, automatic=True,
                               buffer_override=wanted, request_key=request)

    def dispose(self):
        self.timer.stop()
        for signal in (self.widget.changed, self.widget.soil_analysis_changed,
                       self.widget.po_source_changed, QgsProject.instance().layersRemoved):
            try:
                signal.disconnect(self.schedule)
            except (TypeError, RuntimeError):
                pass
