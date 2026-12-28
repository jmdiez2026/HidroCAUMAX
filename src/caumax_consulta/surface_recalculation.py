"""One cancellable transaction for all data attached to a watershed surface."""
import traceback
import time
from dataclasses import replace

from qgis.PyQt.QtCore import pyqtSignal
from qgis.core import QgsTask


class SurfaceTask(QgsTask):
    update = pyqtSignal(int, str, float)

    def __init__(self, generation, base, query, surface_wkb, degree, sources,
                 flow_query, flow_sources, callback, drainage_source=None):
        super().__init__('HidroCAUMAX: recalcular toda la cuenca', QgsTask.CanCancel)
        self.generation = generation
        self.base, self.query, self.surface_wkb = base, query, surface_wkb
        self.degree, self.sources = degree, sources
        self.flow_query, self.flow_sources, self.callback = flow_query, flow_sources, callback
        self.result = None
        self.drainage_source = drainage_source
        self.error = self.trace = ''
        self._last_update = 0.
        self._last_text = ''

    def publish(self, text, percent):
        if self.isCanceled():
            raise InterruptedError('Recálculo cancelado.')
        now = time.monotonic()
        if text != self._last_text or percent in (0, 100) or now-self._last_update >= .1:
            self._last_update, self._last_text = now, text
            self.setProgress(percent)
            self.update.emit(self.generation, text, float(percent))

    def _publish_terrain_progress(self, value):
        """Convert the terrain callback's units into the first work phase.

        Native delineation reports visited CELL COUNTS. When returning from
        a smoothed surface, its recorded original count is the denominator,
        not the number of cells intersecting that smaller/larger polygon.
        A supplied surface instead reports its row scan on a 0--40 scale
        (terrain_surface.surface_window). Both scans occupy 0--20% here;
        the remaining morphology/hipsometry work completes the phase at 30%.
        """
        if self.surface_wkb is None:
            original = self.base.diagnostics.get('analysis_surface') or {}
            total = original.get('original_cell_count', self.base.cell_count)
            fraction = float(value) / max(1, total)
        else:
            fraction = float(value) / 40.0
        self.publish('Recalculando morfología e hipsometría…',
                     20.0 * max(0.0, min(1.0, fraction)))

    def run(self):
        try:
            from .terrain import analyze_basin
            from .basin_hydrology import basin_raster_mean, po_source_statistics
            from .flow_quantiles import sample_quantiles
            from .outlet_hypsometry import OUTLET_HYPSOMETRY
            self.publish('Recalculando morfología e hipsometría…', 0)
            source_kind = getattr(self.query, 'source_kind', '')
            manual_density = (self.base.diagnostics.get('drainage_density_manual_m2')
                              if source_kind == 'free_basin' else None)
            analysis = analyze_basin(self.query.directions_path, self.query.dem_path,
                self.base.outlet_x, self.base.outlet_y, surface_wkb=self.surface_wkb,
                cancelled=self.isCanceled,
                allow_different_extents=source_kind == 'rational',
                manual_density_threshold=manual_density,
                follow_d8_course=source_kind == 'free_basin',
                progress=self._publish_terrain_progress)
            diagnostics = dict(self.base.diagnostics)
            for key in ('analysis_surface', 'terrain_valid_area_m2', 'terrain_weighting',
                        'drainage_density_source', OUTLET_HYPSOMETRY):
                diagnostics.pop(key, None)
            diagnostics.update(analysis.diagnostics)
            if self.surface_wkb is not None:
                previous = self.base.diagnostics.get('analysis_surface') or {}
                diagnostics['analysis_surface'] = dict(kind='smoothed', degree=int(self.degree),
                    original_area_m2=previous.get('original_area_m2', self.base.area_m2),
                    original_perimeter_m=previous.get('original_perimeter_m', self.base.perimeter_m),
                    original_cell_count=previous.get('original_cell_count', self.base.cell_count))
            review = diagnostics.get('outlet_review_pending')
            notes = tuple(dict.fromkeys((*analysis.notes,review))) if review else analysis.notes
            analysis = replace(analysis, selected_x=self.base.selected_x, selected_y=self.base.selected_y,
                               diagnostics=diagnostics, notes=notes)
            self.publish('Recalculando morfología e hipsometría…', 30)
            po_results = None
            p0 = None
            # Dialogs explicitly select exactly one reference (or no
            # reference for internal/SIOSE). Legacy standalone callers retain
            # their original joint-calculation API.
            if 'po_selection' in self.sources:
                selected=self.sources['po_selection']
                if selected in ('adr100','miteco500','external'):
                    path = (self.sources.get('external_path', '') if selected == 'external'
                            else self.sources.get('po_sources', {}).get(selected, ''))
                    result=basin_raster_mean(analysis,path,
                        statistics=True,cancelled=self.isCanceled,
                        progress=lambda p:self.publish('Recalculando P₀ seleccionado…',30+p*.1))
                    po_results={'p0':result if selected in ('adr100','external') else None,
                                'po_miteco':result if selected=='miteco500' else None}
                    p0=po_results['p0']
            elif 'po_sources' in self.sources:
                po_results = po_source_statistics(analysis, self.sources['po_sources'],
                    cancelled=self.isCanceled,
                    progress=lambda p: self.publish('Recalculando Po de 100 m y 500 m…', 30+p*.1))
                p0 = po_results['p0']
            else:
                p0 = basin_raster_mean(analysis, self.sources.get('p0', ''), statistics=True,
                    cancelled=self.isCanceled, progress=lambda p: self.publish('Recalculando P₀…', 30+p*.1))
            rainfall = {}
            periods = (2, 5, 10, 25, 100, 500)
            for index, period in enumerate(periods):
                rainfall[str(period)] = basin_raster_mean(analysis,
                    self.sources.get('rainfall', {}).get(str(period), ''), statistics=True, profile=True,
                    cancelled=self.isCanceled,
                    progress=lambda p, i=index, t=period: self.publish(
                        f'Recalculando Pd · T = {t} años…', 40+(i+p/100)*9.5))
            if getattr(self.query, 'source_kind', 'caumax_raster') in ('rational', 'free_basin'):
                self.publish('Conservando el contexto del método racional…', 98)
                quantiles = None
            else:
                self.publish('Actualizando cuantiles CAUMAX…', 98)
                quantiles = sample_quantiles(self.flow_query, self.flow_sources)
            from .surface_drainage import clip_network
            drainage = clip_network(self.drainage_source, analysis, self.isCanceled)
            self.result = dict(analysis=analysis, p0=p0, rainfall=rainfall, quantiles=quantiles,
                               drainage=drainage)
            if po_results is not None:
                self.result['po_miteco'] = po_results['po_miteco']
            self.publish('Recálculo completo.', 100)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error, self.trace = str(error), traceback.format_exc()
            return False

    def finished(self, success):
        self.callback(self, success)
