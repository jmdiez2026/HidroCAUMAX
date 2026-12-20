"""Compute internal P₀ in the background, on the grid of the active basin."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from qgis.core import QgsApplication, QgsProject, QgsTask
from qgis.PyQt.QtCore import QObject, QTimer

from .basin_hydrology import basin_fingerprint
from .clc2000_controller import CLC_BUFFER_METRES
from .generated_cleanup import register_dataset
from .internal_po_rules import validate_overrides
from .po_soil import calculate, inputs, choice_key, summary
from .po_clip import clip_po_to_basin, discard_crop_output, retain_latest_clip
from .storage_layout import results_directory

_KIND = 'po_internal'


def _clc_digest(clc):
    digest = sha256()
    for features in (clc.features, clc.buffered_features):
        digest.update(str(len(features)).encode())
        for feature in features:
            digest.update((feature.po_code + ('S' if feature.inferred_code else '')).encode())
            digest.update(feature.geometry_wkb)
    return digest.hexdigest()


def _file_id(path):
    stat = path.stat()
    return str(path), stat.st_size, stat.st_mtime_ns


class _InternalPoTask(QgsTask):
    def __init__(self, callback, analysis, dem, soil, clc, local_source, info, folder,
                 *, replace_view, previous, context=None, cnig_archive=False, soil_choice=None):
        super().__init__('HidroCAUMAX · Umbral de escorrentía interno', QgsTask.CanCancel)
        self.callback = callback
        self.analysis, self.dem, self.soil = analysis, dem, soil
        self.clc, self.local_source, self.info = clc, local_source, info
        self.previous, self.replace_view = previous, replace_view
        self.soil_choice = soil_choice
        self.context = context
        self.cnig_archive = cnig_archive
        self.fingerprint = basin_fingerprint(analysis)
        self.path = folder / f'Po_Interno_{uuid4().hex}.tif'
        self.clip = self.stats = None
        self.error = ''

    def _context(self):
        # CLC already includes the first 500 m. Never replace the strict
        # features, which may have been edited in the current QGIS session.
        from .clc2000 import clip_basin
        metres = self.info['buffer_metres']
        if metres <= CLC_BUFFER_METRES:
            return self.clc
        if self.context and metres <= self.context[0]:
            return replace(self.clc, buffered_features=self.context[1])
        extra = clip_basin(self.analysis.geometry_wkb, self.analysis.crs_wkt,
                           source_path=self.local_source, buffer_m=metres, cancelled=self.isCanceled, refine=True,
                           cnig_archive=self.cnig_archive)
        self.context = metres, extra.buffered_features
        return replace(self.clc, buffered_features=extra.buffered_features)

    def run(self):
        try:
            try:
                clc = self._context()
            except (OSError, RuntimeError, ValueError):
                if self.replace_view or self.isCanceled():
                    raise
                # A failed request for context must not suppress a valid basin.
                self.info['buffer_metres'] = CLC_BUFFER_METRES
                self.info['notes'].append('CLC2000 solo está disponible hasta 500 m de la divisoria.')
                clc = self.clc
            original_clc = clc
            scenario = self.info.get('burn_scenario')
            if scenario:
                from .burn_po import overlay_crop
                clc = overlay_crop(clc, scenario, self.analysis,
                                   buffer_metres=self.info['buffer_metres'], cancelled=self.isCanceled)
                self.info['notes'].append(
                    f"Incendio supervisado: {scenario['burned_km2']:.3f} km²; "
                    f"cobertura evaluada {scenario['observed_pct']:.1f} %. "
                    "33400 · 5.2-IC: A=15, B=8, C=6, D=4 mm. "
                    "La superficie no evaluable conserva su uso original.")
            result = calculate(
                self.analysis, self.dem, self.soil, clc, self.path, self.soil_choice,
                buffer_metres=self.info['buffer_metres'], overrides=self.info['overrides'],
                cancelled=self.isCanceled, progress=lambda value: self.setProgress(value * .9))
            self.stats = result['stats']
            self.info.update(soil_method=result['soil_method'], soil_comparison=result['soil_comparison'])
            from .clc2000_refinement import provenance
            self.info['land_cover'] = provenance(original_clc, self.info['overrides'])
            self.info['rows'] = result['rows']
            self.info['notes'].extend(result['notes'])
            if self.replace_view or self.previous:
                self._make_clip()
            self.setProgress(100)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def _make_clip(self):
        from .crop_edit import read_edit_grid, transplant_internal_po_edits
        self.clip = self.path.with_name(f'Po_Cuenca_{uuid4().hex}.tif')
        clip_po_to_basin(self.path, self.analysis.geometry_wkb, self.analysis.crs_wkt, self.clip,
                         kind=_KIND, buffer_metres=self.info['buffer_metres'],
                         buffer_all_touched=True, cancelled=self.isCanceled)
        if not self.previous:
            return
        old = read_edit_grid(self.previous['edited_clip_path'], self.previous['source_path'],
                             _KIND, self.fingerprint, expected_sha256=self.previous['edited_clip_sha256'])
        new = read_edit_grid(self.clip, str(self.path), _KIND, self.fingerprint)
        edited = self.path.with_name(f'Po_Editado_{uuid4().hex}.tif')
        result = transplant_internal_po_edits(self.analysis, old, new, edited, cancelled=self.isCanceled)
        if result is not None:
            self.stats, self.info['rows'] = result
            self.info['soil_comparison'][self.info['soil_method']] = summary(self.stats)
            discard_crop_output(self.clip)
            self.clip = edited

    def discard(self):
        for path in (self.clip, self.path, self.path.with_suffix('.classes.tif')):
            discard_crop_output(path)

    def finished(self, success):
        self.callback(self, success)


class InternalPoController(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget
        self.project = QgsProject.instance()
        self.clc = dialog._clc2000_controller
        self._task = self._analysis = self._cached_clc = None
        self._distance = self._overrides = self._failed = None
        self._disposed = False
        self._grid = None
        self._restored_grid = None
        self._burn = None
        self._burn_context = None
        self._burn_reset_bound = False
        self.expanded_clc = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._calculate)
        self.widget.siose_controls.connect_controller(self)
        self.clc.crop_changed.connect(self._inputs_changed)
        self.widget.soil_analysis_changed.connect(self.set_analysis)
        self.widget.po_soil_changed.connect(self._soil_changed)
        self.widget.internal_po_overrides_changed.connect(self._change_rules)
        self.widget.internal_po_buffer_metres_changed.connect(self._change_distance)
        self.project.layersAdded.connect(self.schedule)
        self.project.layersRemoved.connect(self.schedule)

    @property
    def metres(self):
        return self.widget.po_internal_buffer_metres.value()

    @property
    def expanded_clc(self):
        # Editing the strict polygon keeps its original context. Loading
        # another CLC source must invalidate any wider band already acquired.
        if self.clc.result is not None and self.clc.result.buffered_features is self._clc_band:
            return self._expanded_clc
        return None

    @expanded_clc.setter
    def expanded_clc(self, context):
        self._expanded_clc = context
        self._clc_band = self.clc.result.buffered_features if context and self.clc.result else None

    def schedule(self, *args):
        if not self._disposed and self._analysis is not None and self.widget.selected_po_source()=='internal':
            self.timer.start(0)

    @property
    def busy(self):
        return self._task is not None

    def _inputs_changed(self):
        self._restored_grid = None
        self._cancel()
        self._failed = None
        self.schedule()

    def _soil_changed(self, choice):
        self._inputs_changed()
        dialog = self.dialog
        if hasattr(dialog,'_cancel_po_preview_task'):
            dialog._cancel_po_preview_task(_KIND)
        # The current map is replaced only once the next crop is ready.

    def use_project_result(self):
        """Relocating files in an offline project must not request CLC again."""
        self._cancel()
        self.timer.stop()
        self._restored_grid = self._grid

    def _cancel(self):
        if self._task is not None:
            self._task.cancel()
            self._task = None
            self.widget.set_po_clipping(False, kind=_KIND)

    def _bind_burn_reset(self):
        panel = getattr(self.widget, '_internal_panel', None)
        if getattr(panel, 'burn_reset_requested', None) is not None and not self._burn_reset_bound:
            panel.burn_reset_requested.connect(self.clear_burn)
            self._burn_reset_bound = True

    def _set_burn(self, scenario):
        """Apply only a user-approved, matching scenario; never edit CLC."""
        d = self.dialog
        if d.analysis is None or d._disposed or d._saving_project or d._resolution_pending or d._surface_pending:
            raise ValueError('Espere a que la cuenca y el MDT estén preparados.')
        if d._clip_editor is not None or d._clip_edit_task is not None:
            raise ValueError('Cierre la edición del ráster P₀ antes de cambiar el escenario.')
        state = self.widget.snapshot() or {}
        stats = state.get('po_internal_result') or {}
        if stats.get('edited_clip_path'):
            raise ValueError('El P₀ actual contiene una edición manual. Consérvela antes de cambiar de escenario en otra consulta.')
        if scenario is not None:
            from .burn_po import scenario_geometry
            if scenario.get('approved') is not True:
                raise ValueError('Confirme primero la supervisión del incendio.')
            scenario_geometry(scenario, d.analysis)
        current = state.get('po_internal_info') or {}
        info = {k: current[k] for k in ('overrides', 'buffer_metres') if k in current}
        if scenario:
            info['burn_scenario'] = scenario
        self._inputs_changed()
        self._burn = scenario
        self._burn_context = basin_fingerprint(d.analysis)
        d._cancel_po_preview_task(_KIND)
        self.widget.set_internal_po_result(None, info)
        if scenario:
            # Use the normal source switch, retaining the previous mean as a
            # reference while the supervised result becomes the applied P₀.
            self.widget.set_po_source('internal', user=True)
        auto = getattr(d, '_po_auto_preview', None)
        if auto is not None:
            auto.request_basin_view()
        self.widget.set_internal_po_status('Calculando escenario P₀ posincendio…' if scenario
                                          else 'Restaurando P₀ de la cartografía original…')
        self.schedule()

    def apply_burn(self, scenario):
        self._set_burn(scenario)

    def clear_burn(self):
        try:
            self._set_burn(None)
        except (ValueError, RuntimeError, OSError) as error:
            self.widget.set_internal_po_status(str(error))

    def set_analysis(self, analysis):
        if self._analysis is not analysis:
            self._cancel()
            self._restored_grid = None
            self.expanded_clc = None
            self._analysis = analysis
            self._distance = self._cached_clc = self._failed = None
            if analysis is None and not self.dialog._surface_pending:
                self._overrides = self._grid = None
        self._bind_burn_reset()
        if analysis is None and not self.dialog._surface_pending:
            self._burn = None
            self._burn_context = None
        if analysis is not None:
            fingerprint = basin_fingerprint(analysis)
            restore_burn = self._burn_context != fingerprint
            if restore_burn:
                self._burn = None
                self._burn_context = fingerprint
            grid = (analysis.cell_width, analysis.cell_height, str(self.dialog.query.dem_path))
            snapshot = self.widget.snapshot() or {}
            info = snapshot.get('po_internal_info')
            if info is not None:
                saved_burn = info.get('burn_scenario')
                if restore_burn and saved_burn and saved_burn.get('approved') is True:
                    from .burn_po import scenario_geometry
                    try:
                        scenario_geometry(saved_burn, analysis)
                        self._burn = saved_burn
                    except (ValueError, TypeError, KeyError, RuntimeError):
                        self._burn = None
                        self.widget.set_internal_po_result(None, dict(overrides=info.get('overrides', {})))
                self._overrides = validate_overrides(info.get('overrides'))
                if not restore_burn and saved_burn != self._burn:
                    reset = {k: info[k] for k in ('overrides', 'buffer_metres') if k in info}
                    if self._burn:
                        reset['burn_scenario'] = self._burn
                    self.widget.set_internal_po_result(None, reset)
                if self._grid is not None and grid != self._grid:
                    # An identical polygon on a different MDT can retain the
                    # hydrology snapshot. Only the choices survive a grid change.
                    reset = dict(overrides=self._overrides)
                    if self._burn:
                        reset['burn_scenario'] = self._burn
                    self.widget.set_internal_po_result(None, reset)
                elif info.get('buffer_metres'):
                    self.widget.set_internal_po_buffer_metres(info['buffer_metres'])
            self._grid = grid
        self.schedule()

    def _change_rules(self, overrides):
        self._overrides = validate_overrides(overrides)
        self._inputs_changed()

    def _change_distance(self, metres):
        self._distance = metres
        self._inputs_changed()

    def _calculate(self):
        dialog = self.dialog
        analysis = dialog.analysis
        if (self._disposed or dialog._disposed or analysis is None or dialog._resolution_pending
                or self.widget.selected_po_source()!='internal' or dialog._surface_pending or not dialog._surface_valid or dialog._delineation_cleared):
            return
        if (dialog._saving_project or dialog._clip_editor is not None
                or dialog._clip_edit_task is not None or dialog._po_internal_clip_task is not None):
            self.timer.start(300)
            return
        state = self.widget.snapshot()
        if not state or self.clc.key != (state['basin_fingerprint'], analysis.cell_width, analysis.cell_height):
            return
        info = state.get('po_internal_info', {})
        stats = state.get('po_internal_result')
        if stats and self._restored_grid is not None and self._restored_grid == self._grid:
            return
        try:
            metres = self._distance or int(info.get('buffer_metres', self.metres))
            if not 1 <= metres <= 10000:
                raise ValueError('El buffer debe estar entre 1 y 10 000 m.')
            self.widget.set_internal_po_buffer_metres(metres)
            overrides = self._overrides or {}
            clc = self.clc.result
            if not clc or not clc.features:
                if not stats:
                    self.widget.set_internal_po_status('Se necesita cobertura CLC2000 en la cuenca.')
                return
            choice = self.widget.po_soil_choice()
            soil = inputs(dialog, self.project, choice)
            dem = Path(str(dialog.query.dem_path).split('|', 1)[0])
            hysogs = soil.get('hysogs')
            if not dem.is_file() or (choice['active']=='hysogs' and (not hysogs or not Path(hysogs).is_file())):
                if not stats:
                    self.widget.set_internal_po_status('Se necesita el MDT y la fuente de grupos hidrológicos seleccionada.')
                return
            if self._cached_clc is not clc:
                self._digest = _clc_digest(clc)
                self._cached_clc = clc
            basis = (4, state['basin_fingerprint'], self._grid, _file_id(dem),
                     _file_id(Path(hysogs)) if hysogs and Path(hysogs).is_file() else None, choice_key(choice),
                     self._digest, sorted(overrides.items()))
            if self._burn:
                from .burn_po import scenario_key
                basis += ('burn_33400', scenario_key(self._burn))
            key = sha256(repr(basis).encode()).hexdigest()
            request = key, metres
            if self._task:
                if (self._task.info['basis'], self._task.info['buffer_metres']) == request:
                    return
                self._cancel()
            if self._failed == request:
                return
            same = info.get('basis') == key and stats
            if (same and info.get('buffer_metres') == metres
                    and Path(stats['source_path']).is_file()
                    and Path(stats['source_path']).with_suffix('.classes.tif').is_file()):
                self.widget.set_internal_po_status('')
                return
            folder = results_directory('PoRecortes', create=True)
            codes = sorted({f.po_code for f in clc.features})
            updated = dict(basis=key, overrides=overrides, buffer_metres=metres, codes=codes,
                           rows=[], notes=[])
            if self._burn:
                updated['burn_scenario'] = self._burn
                updated['codes'] = sorted(set(codes) | {'33400'})
            visible = (dialog._active_clip_layer(_KIND) is not None and
                       not (getattr(dialog,'_po_auto_preview',None) and dialog._po_auto_preview.started))
            previous = stats if stats and stats.get('edited_clip_path') else None
            task = _InternalPoTask(self._finished, analysis, dem, soil, clc,
                                   self.clc._source_path, updated, folder,
                                   replace_view=visible, previous=previous, context=self.expanded_clc,
                                   cnig_archive=self.clc.uses_cnig_archive, soil_choice=choice)
            self._task = task
            self.widget.set_po_clipping(True, kind=_KIND)
            self.widget.set_internal_po_status('Calculando Po por celdas del MDT…')
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('No se pudo iniciar el cálculo del umbral de escorrentía.')
        except (ValueError, TypeError, RuntimeError, OSError) as error:
            self._cancel()
            self.widget.set_internal_po_status(str(error))

    def edited(self, stats, rows):
        info = self.widget.snapshot()['po_internal_info']
        self.widget.set_internal_po_result(stats, dict(info, rows=rows))

    def _finished(self, task, success):
        dialog = self.dialog
        if self._disposed or dialog._disposed or task is not self._task:
            task.discard()
            return
        self._task = None
        self.widget.set_po_clipping(False, kind=_KIND)
        if (dialog.analysis is not task.analysis or dialog._resolution_pending or dialog._saving_project
                or self.widget.selected_po_source()!='internal' or dialog._surface_pending or not dialog._surface_valid or dialog._delineation_cleared
                or task.clc is not self.clc.result):
            task.discard()
            self.schedule()
            return
        try:
            if not success or task.isCanceled():
                raise RuntimeError(task.error or 'Cálculo cancelado.')
            self._commit(task)
            self.expanded_clc = task.context
            self._distance = self._failed = None
        except (ValueError, RuntimeError, OSError) as error:
            self._distance = None
            old = self.widget.snapshot().get('po_internal_info', {})
            self._failed = task.info['basis'], old.get('buffer_metres', task.info['buffer_metres'])
            self._overrides = old.get('overrides')
            self.widget.set_internal_po_buffer_metres(old.get('buffer_metres', self.metres))
            self.widget.set_internal_po_status(f'No se pudo actualizar el Po interno. {error}')
            task.discard()

    def _commit(self, task):
        from .basin_hydrology_widget import _normalise
        dialog = self.dialog
        snapshot = self.widget.snapshot()
        _normalise(dict(snapshot, po_internal_result=task.stats, po_internal_info=task.info))
        previous = dialog._po_internal_visible_path
        layer = None
        if task.replace_view:
            layer = dialog._publish_clip_view(task.clip, _KIND, register_generated=False,
                                              replace_previous=False)
            try:
                dialog._apply_clip_style(layer, _KIND)
            except (ValueError, RuntimeError, OSError):
                discard_crop_output(task.clip, layer, self.project)
                raise
            dialog._po_internal_clip_path = dialog._po_internal_visible_path = task.clip
            dialog._po_internal_clip_source = str(task.path)
            dialog._po_internal_clip_fingerprint = task.fingerprint
        elif previous is None or not (getattr(dialog,'_po_auto_preview',None) and dialog._po_auto_preview.started):
            dialog._po_internal_clip_path = dialog._po_internal_visible_path = None
            dialog._po_internal_clip_source = dialog._po_internal_clip_fingerprint = None
            self.widget.set_clip_buffer_available(_KIND, False)
        self.widget.set_internal_po_buffer_metres(task.info['buffer_metres'])
        dialog._map_data = {}
        dialog._restored = False
        self.widget.set_internal_po_result(task.stats, task.info)
        dialog._restore_crop_actions(_KIND, None)
        for path in (task.path, task.path.with_suffix('.classes.tif'), task.clip):
            if path:
                register_dataset(path, project=self.project)
                dialog._track_working_crop(path,None,self.project)
        if layer:
            dialog._track_working_crop(task.clip, layer, self.project)
            retain_latest_clip(self.project, _KIND, layer.id())
            dialog._retire_working_crop(previous, self.project)
            if hasattr(dialog, '_prune_po_previews'):
                dialog._prune_po_previews(_KIND)

    def dispose(self):
        self._disposed = True
        editor=self.widget.siose_controls.raster_editor
        if editor is not None:
            editor.reject()
        self.widget.siose_controls.cancel_auto()
        task=self.widget.siose_controls.preview_task
        if task:
            task.cancel()
            self.widget.siose_controls.preview_task=None
        if self.widget.siose_controls.recheck:
            self.widget.siose_controls.recheck[1].cancel()
            self.widget.siose_controls.recheck=None
        self.timer.stop()
        self._cancel()
        self._cached_clc = self._analysis = None
        self.project.layersAdded.disconnect(self.schedule)
        self.project.layersRemoved.disconnect(self.schedule)
