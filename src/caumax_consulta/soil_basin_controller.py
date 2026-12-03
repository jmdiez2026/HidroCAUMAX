"""Publish soil clips for the active basin without changing its calculations."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from qgis.core import Qgis, QgsApplication, QgsPalettedRasterRenderer, QgsProject, QgsRasterLayer, QgsTask

from .basin_hydrology import basin_fingerprint
from .map_services import HYSOGS_GROUPS, HYSOGS_ORIGINAL_URL, LUCAS_TEXTURE_URL, soil_reference_path, style_hysogs
from .storage_layout import results_directory


SOIL_CROP_PROPERTY = 'HidroCAUMAX/soil_basin_clip'
SOIL_TITLES = {
    'lucas': 'LUCAS · Textura USDA',
    'sand': 'SoilGrids · Arena (0–5 cm)',
    'silt': 'SoilGrids · Limo (0–5 cm)',
    'clay': 'SoilGrids · Arcilla (0–5 cm)',
    'groups': 'HYSOGs250m · Grupos hidrológicos',
}


class SoilClipTask(QgsTask):
    def __init__(self, selection, analysis, source, destination, callback):
        super().__init__('Recorte de suelo · ' + SOIL_TITLES[selection], QgsTask.CanCancel)
        self.selection, self.analysis, self.source = selection, analysis, source
        self.destination, self.callback = destination, callback
        self.fingerprint = basin_fingerprint(analysis)
        self.summary, self.error = None, ''

    def run(self):
        from .soil_basin import clip_soil_categories

        try:
            if self.source is None:
                from .soilgrids_coverage import download_soilgrids_coverage

                with TemporaryDirectory(prefix='soilgrids_', dir=self.destination.parent) as folder:
                    source = Path(folder) / 'origen.tif'
                    download_soilgrids_coverage(self.analysis, self.selection, source,
                                                cancelled=self.isCanceled)
                    clip_soil_categories(self.analysis, source, self.destination, cancelled=self.isCanceled)
            else:
                self.summary = clip_soil_categories(self.analysis, self.source, self.destination,
                    summarize=self.selection == 'groups', cancelled=self.isCanceled)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, success)

    def discard(self):
        # This path and sidecars belong to this task's unique output.
        from .generated_cleanup import _family

        for path in _family(self.destination):
            try:
                path.unlink()
            except OSError:
                pass


class SoilBasinController:
    def __init__(self, dialog):
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget
        self.project = QgsProject.instance()
        self._fingerprint, self._task = None, None
        self._preview_ids = {}
        self.widget.soil_texture_clip_requested.connect(self.start)
        self.widget.soil_groups_clip_requested.connect(self._start_groups)
        self.widget.soil_analysis_changed.connect(self.set_analysis)

    def _start_groups(self):
        self.start('groups')

    def set_analysis(self, analysis):
        fingerprint = basin_fingerprint(analysis) if analysis is not None else None
        if fingerprint != self._fingerprint:
            self.cancel()
            self.project.removeMapLayers([layer_id for layer_id in self._preview_ids.values()
                                         if self.project.mapLayer(layer_id) is not None])
            self._preview_ids.clear()
            self.widget.set_soil_groups_summary(())
            self._fingerprint = fingerprint
        self.widget.set_soil_clip_available(analysis is not None)

    def active_analysis(self):
        dialog = self.dialog
        if (dialog._disposed or not dialog._surface_valid or dialog._surface_pending
                or dialog._resolution_pending):
            return None
        return dialog.analysis

    def start(self, selection):
        analysis = self.active_analysis()
        if analysis is None or self._task is not None:
            return
        source = soil_reference_path(self.project, selection) if selection in ('lucas', 'groups') else None
        if selection == 'lucas' and source is None:
            self._notify('Carga primero el GeoTIFF desde Complementos → HidroCAUMAX → Cargar textura LUCAS…',
                         Qgis.Warning)
            return
        if selection == 'groups' and source is None:
            self._notify('No se encuentra la cobertura HYSOGs250m. Vuelve a instalar el complemento.',
                         Qgis.Warning)
            return
        try:
            folder = results_directory('SuelosRecortes', create=True)
            destination = folder / f'{selection}_{uuid4().hex}.tif'
            task = SoilClipTask(selection, analysis, source, destination, self.finish)
            self._task = task
            self.widget.set_soil_clipping(True)
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar el recorte de suelo.')
        except (OSError, RuntimeError, ValueError) as error:
            self._task = None
            self.widget.set_soil_clipping(False)
            self._notify(str(error), Qgis.Warning)

    def finish(self, task, success):
        if task is not self._task:
            task.discard()
            return
        self._task = None
        self.widget.set_soil_clipping(False)
        analysis = self.active_analysis()
        if analysis is None or basin_fingerprint(analysis) != task.fingerprint:
            task.discard()
            return
        if not success:
            task.discard()
            if not task.isCanceled():
                self._notify(task.error or 'No se pudo completar el recorte de suelo.', Qgis.Warning)
            return
        try:
            self._show_clip(task)
        except (OSError, RuntimeError, ValueError) as error:
            task.discard()
            self._notify(str(error), Qgis.Warning)

    def _show_clip(self, task):
        from .generated_cleanup import register_dataset

        groups = task.selection == 'groups'
        kind = 'groups' if groups else 'texture'
        title = 'HidroCAUMAX · ' + SOIL_TITLES[task.selection] + ' · Recorte cuenca'
        layer = QgsRasterLayer(str(task.destination), title, 'gdal')
        if not layer.isValid():
            del layer
            raise ValueError('QGIS no puede abrir el recorte de suelo.')
        if groups:
            style_hysogs(layer)
            layer.setAttribution('Ross et al. (2018), HYSOGs250m, ORNL DAAC')
            layer.setAttributionUrl(HYSOGS_ORIGINAL_URL)
        elif task.selection == 'lucas':
            if layer.renderer().type() not in ('paletted', 'singlebandpseudocolor'):
                provider = layer.dataProvider()
                classes = QgsPalettedRasterRenderer.classDataFromRaster(provider, 1)
                if classes:
                    layer.setRenderer(QgsPalettedRasterRenderer(provider, 1, classes))
            layer.setAttribution('JRC–Comisión Europea, ESDAC / LUCAS')
            layer.setAttributionUrl(LUCAS_TEXTURE_URL)
        else:
            layer.setAttribution('ISRIC SoilGrids 2.0, CC BY 4.0')
            layer.setAttributionUrl('https://isric.org/explore/soilgrids/')
        if not groups and layer.renderer() is not None:
            layer.renderer().setOpacity(0.65)
        layer.setCustomProperty(SOIL_CROP_PROPERTY, kind)
        previous = [item.id() for item in self.project.mapLayers().values()
                    if item.customProperty(SOIL_CROP_PROPERTY) == kind]
        self.project.addMapLayer(layer, False)
        try:
            node = self.project.layerTreeRoot().insertLayer(0, layer)
            node.setExpanded(groups)
            register_dataset(task.destination, project=self.project)
        except (OSError, RuntimeError, ValueError):
            self.project.removeMapLayer(layer.id())
            raise
        self._preview_ids[kind] = layer.id()
        self.project.removeMapLayers(previous)
        if groups and task.summary is not None:
            result = task.summary
            rows = [(HYSOGS_GROUPS[item.code], item.area_m2 / 1e6, item.percent)
                    for item in result.classes if item.code in HYSOGS_GROUPS]
            remaining = max(0., result.basin_area_m2 - result.valid_area_m2)
            if remaining > result.basin_area_m2 * 1e-6:
                rows.append(('Sin datos', remaining / 1e6, 100. * remaining / result.basin_area_m2))
            self.widget.set_soil_groups_summary(rows)
        self._notify('Recorte de suelo visible en QGIS.', Qgis.Success)

    def cancel(self):
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            self.widget.set_soil_clipping(False)

    def clear(self):
        self.set_analysis(None)

    def _notify(self, text, level):
        self.dialog.iface.messageBar().pushMessage('HidroCAUMAX', text, level=level, duration=10)
