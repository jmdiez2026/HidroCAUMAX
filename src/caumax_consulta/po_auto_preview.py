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
        # A new consultation waits for a deliberate source selection.
        self.initial_pending = False
        self.failed = None
        self.project = QgsProject.instance()
        # A user-removed map view is not a missing calculation. Keep this
        # veto per source for the lifetime of the consultation, including
        # changes to the basin, buffer, soil method and unrelated map layers.
        self._removed_sources = set()
        self._pending_removals = {}
        self._source_clicks = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.sync)
        self.widget.changed.connect(self.schedule)
        self.widget.soil_analysis_changed.connect(self.schedule)
        self.widget.po_source_changed.connect(self.schedule)
        self.project.layersWillBeRemoved.connect(self._will_remove)
        self.project.layersRemoved.connect(self.schedule)
        for source, check in getattr(self.widget, 'po_source_checks', {}).items():
            callback = lambda checked, value=source: self._source_clicked(value, checked)
            check.clicked.connect(callback)
            self._source_clicks.append((check, callback))

    def schedule(self, *_):
        if self.started and not self.dialog._disposed:
            self.timer.start(0)

    def _preview(self, source):
        if source == 'none':
            return None, None, None
        kind = self.dialog._po_kind(source)
        if kind == 'po_siose':
            controls = self.widget.siose_controls
            return kind, controls.layer('po'), controls.ids.get('po')
        prefix = '_' + kind
        path = (getattr(self.dialog, prefix + '_visible_path', None)
                or getattr(self.dialog, prefix + '_clip_path', None))
        return kind, self.dialog._active_clip_layer(kind), path

    def _will_remove(self, layer_ids):
        if self.dialog._disposed:
            return
        source = self.widget.selected_po_source()
        kind, layer, marker = self._preview(source)
        if layer is not None and marker is not None and layer.id() in layer_ids:
            self._pending_removals[source] = (kind, marker)

    def _recognise_removals(self):
        # QGIS emits the same signals for a deliberate user deletion and for
        # our own replacement/detachment. Decide after the operation finishes:
        # internal detachment clears the marker, and replacement sets a new
        # marker or leaves a new active layer. A manually deleted view leaves
        # its calculation marker intact, but no registered map layer.
        pending, self._pending_removals = self._pending_removals, {}
        for source, (kind, marker) in pending.items():
            _, layer, current = self._preview(source)
            if layer is not None or current != marker:
                continue
            self._removed_sources.add(source)
            self.initial_pending = False
            if kind == 'po_siose':
                controls = self.widget.siose_controls
                if controls.preview_task is not None:
                    controls.preview_task.cancel()
                    controls.preview_task = None
            else:
                self.dialog._cancel_po_preview_task(kind)

    def removed_by_user(self, source):
        self._recognise_removals()
        return source in self._removed_sources

    def _source_clicked(self, source, checked):
        if checked and source == self.widget.selected_po_source() and self.removed_by_user(source):
            self.force()

    def enter(self):
        self.started = True
        self.schedule()

    def request_basin_view(self):
        """Explicitly request a fresh internal clip, even before visiting Umbral Po."""
        if self.widget.selected_po_source() != 'internal':
            return
        self.started = True
        self.initial_pending = False
        self.reset_buffer('po_internal')
        # A previous manual removal only vetoes automatic refreshes. Applying
        # or restoring a fire scenario requests a new map once, not forever.
        self.force()

    def context_key(self):
        d = self.dialog
        if d.analysis is None or not self.widget.snapshot():
            return None
        a = d.analysis
        source=self.widget.selected_po_source()
        if source == 'none':
            return None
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

    def resume(self, source):
        self._recognise_removals()
        self._removed_sources.discard(source)

    def force(self):
        source = self.widget.selected_po_source()
        if source == 'none':
            return
        self.resume(source)
        self.failed=None
        kind=self.dialog._po_kind(source)
        if kind != 'po_siose':
            self.dialog._cancel_po_preview_task(kind)
            if not self.dialog._crop_record(kind).get('edited_clip_path'):
                # Invalidate the match, not the previously working layer.
                setattr(self.dialog, '_' + kind + '_clip_fingerprint', None)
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
        return (request is not None
                and not self.removed_by_user(self.widget.selected_po_source())
                and request == self.request_key())

    def fail(self, request, message):
        self.failed = request
        self.dialog.iface.messageBar().pushMessage(
            'P₀', str(message), level=Qgis.Warning, duration=7)

    def sync(self):
        d, w = self.dialog, self.widget
        if d._disposed:
            return
        self._recognise_removals()
        if not self.started:
            return
        if (d._saving_project or d._resolution_pending or d._surface_pending or not d._surface_valid
                or getattr(d, '_po_mdt_pending', False)):
            if d.analysis is not None:
                self.timer.start(250)
            return
        if getattr(d, '_delineation_cleared', False):
            return
        key = self.context_key()
        if key is None:
            if w.selected_po_source() == 'none' and self.context is not None:
                self.context = None
                self.failed = None
                d._prune_po_previews(None)
            return
        kind = d._po_kind(key[0])
        changed = key != self.context
        if changed:
            self.context = key
            self.failed = None
            self.reset_buffer(kind)
            # Stop superseded jobs, but keep the last successful raster until
            # the replacement can be drawn. A failed download is not a result.
            for other in ('po', 'po500', 'po_internal'):
                if other != kind:
                    d._cancel_po_preview_task(other)
        if key[0] in self._removed_sources:
            return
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
                if changed:
                    d._prune_po_previews(kind)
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
                       self.widget.po_source_changed, self.project.layersRemoved):
            try:
                signal.disconnect(self.schedule)
            except (TypeError, RuntimeError):
                pass
        try:
            self.project.layersWillBeRemoved.disconnect(self._will_remove)
        except (TypeError, RuntimeError):
            pass
        for check, callback in self._source_clicks:
            try:
                check.clicked.disconnect(callback)
            except (TypeError, RuntimeError):
                pass
        self._source_clicks.clear()

