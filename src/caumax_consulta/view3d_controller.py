"""UI-thread snapshot and cancellable worker for Vista 3D."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QUrl, pyqtSignal, pyqtSlot
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QMessageBox, QProgressDialog
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsTask)

from .flow_quantiles import is_free_basin_query
from .storage_layout import results_directory


def snapshot(dialog):
    """Freeze the current, possibly smoothed, basin in metric coordinates."""
    from .view3d import Request
    from .satellite_area import SATELLITE_OWNER
    a = dialog.analysis
    project = QgsProject.instance()
    shape = QgsGeometry()
    shape.fromWkb(bytes(a.geometry_wkb))
    crs = QgsCoordinateReferenceSystem.fromWkt(a.crs_wkt)
    if not crs.isValid() or shape.isEmpty():
        raise ValueError('Comprueba la divisoria activa y su sistema de referencia.')
    projection = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem('EPSG:25830'), project)
    if shape.transform(projection) != 0:
        raise ValueError('No se pudo proyectar la divisoria a ETRS89 / UTM 30N.')
    point = projection.transform(QgsPointXY(a.outlet_x, a.outlet_y))
    variants = getattr(dialog._resolution_controller, 'variants', {})
    candidates = tuple(str(v['query'].dem_path) for v in variants.values()
                       if getattr(v.get('query'), 'dem_path', None))
    images = []
    owner = getattr(dialog._boundary_layers, 'key', None)
    for node in project.layerTreeRoot().findLayers():
        layer = node.layer()
        if not isinstance(layer, QgsRasterLayer) or layer.providerType() != 'gdal':
            continue
        path = Path(layer.source().split('|', 1)[0])
        if path.suffix.lower() not in ('.tif', '.tiff'):
            continue
        satellite_owner = layer.customProperty(SATELLITE_OWNER)
        if owner and satellite_owner and satellite_owner != owner:
            continue
        if ((owner and satellite_owner == owner) or 'pnoa' in path.stem.lower()
                or path.stem.lower().startswith(('h40b_', 's1_ssm_', 's2_nbr_', 's2_ndvi_', 's2_ndmi_'))
                or path.parent.name.lower() in ('sentinel1', 'meteosat')
                or 'sentinel2' in path.parent.name.lower()):
            images.append(str(path))
    name = getattr(dialog.query, 'river_name', None) or 'Cuenca de estudio'
    use_outlet_minimum = (is_free_basin_query(dialog.query)
                          and dialog.hypsometry_widget.use_outlet_minimum)
    return Request(str(name), bytes(shape.asWkb()), (point.x(), point.y()), float(a.cell_width),
                   str(getattr(dialog.query, 'dem_path', '') or ''), candidates,
                   deepcopy(dialog._drainage_state), tuple(images), use_outlet_minimum=use_outlet_minimum)


class ViewTask(QgsTask):
    update = pyqtSignal(int, str)

    def __init__(self, request, root, callback):
        super().__init__('HidroCAUMAX · Vista 3D', QgsTask.CanCancel)
        self.request, self.root, self.callback = request, root, callback
        self.error, self.path = '', None

    def run(self):
        try:
            from .view3d import generate
            last = None

            def changed(percent, text):
                nonlocal last
                if last != (percent, text):
                    self.setProgress(percent)
                    self.update.emit(percent, text)
                    last = percent, text
            self.path = generate(self.request, self.root, self.isCanceled, changed)
            return True
        except InterruptedError:
            self.error = 'Preparación de la vista cancelada.'
        except Exception as error:
            self.error = str(error) or 'No se pudo crear la Vista 3D.'
        return False

    def finished(self, ok):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, ok)


class ViewController(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.task = self.progress = self.analysis = None

    def available(self):
        d = self.dialog
        return (d.analysis is not None and not d._disposed and not d._delineation_cleared
                and not d._resolution_pending and not d._surface_pending and d._surface_valid
                and not d._drainage_timer.isActive()
                and not (d._drainage_controller and d._drainage_controller.busy)
                and not d._saving_project and bool(getattr(d.analysis, 'geometry_wkb', None)))

    def refresh(self):
        enabled = self.available()
        self.dialog.view3d_button.setEnabled(enabled and self.task is None)
        if self.task and (not enabled or self.dialog.analysis is not self.analysis):
            self.stop()
            self.dialog.view3d_button.setEnabled(enabled)

    def start(self, *_):
        d = self.dialog
        if self.task or not self.available():
            return
        try:
            request = snapshot(d)
            from .view3d_dem import _window
            from osgeo import ogr
            minx, maxx, miny, maxy = ogr.CreateGeometryFromWkb(request.polygon).GetEnvelope()
            bounds = (minx, miny, maxx, maxy)
            try:
                _window(bounds, step=5.)
            except ValueError:
                _window(bounds, step=25.)
                if QMessageBox.question(d, 'Resolución de Vista 3D',
                        'La cuenca supera el límite a 5 × 5 m. Hay que fijar una resolución mayor de 5 × 5 m. '
                        '¿Generar la vista con un MDT nativo de 25 × 25 m, sin cambiar el análisis hidrológico?') != QMessageBox.Yes:
                    return
                request = replace(request, view_resolution=25.)
            root = results_directory('VISTA3D', create=True)
        except Exception as error:
            QMessageBox.warning(d, 'Vista 3D', str(error))
            return
        task = self.task = ViewTask(request, root, self.finished)
        self.analysis = d.analysis
        self.refresh()
        bar = self.progress = QProgressDialog('Preparando la cuenca…', 'Cancelar', 0, 100, d)
        bar.setWindowTitle('HidroCAUMAX · Vista 3D')
        bar.setWindowModality(Qt.NonModal)
        bar.setMinimumWidth(405)
        bar.setAutoClose(False)
        bar.setAutoReset(False)
        bar.canceled.connect(task.cancel)
        task.update.connect(self.update)
        bar.show()
        if not QgsApplication.taskManager().addTask(task):
            self.stop()
            self.refresh()
            QMessageBox.warning(d, 'Vista 3D', 'No se pudo iniciar la preparación del visor.')

    @pyqtSlot(int, str)
    def update(self, percent, text):
        if self.sender() is not self.task:
            return
        if self.progress and not sip.isdeleted(self.progress) and self.task and not self.task.isCanceled():
            self.progress.setLabelText(text)
            self.progress.setValue(percent)

    def _release(self):
        progress, self.progress = self.progress, None
        self.task = self.analysis = None
        if progress is not None and not sip.isdeleted(progress):
            progress.hide()
            progress.deleteLater()

    def stop(self):
        if self.task is not None and not sip.isdeleted(self.task):
            self.task.callback = None
            self.task.cancel()
        self._release()

    def finished(self, task, ok):
        if task is not self.task:
            return
        d = self.dialog
        valid = not sip.isdeleted(d) and self.available() and d.analysis is self.analysis
        self._release()
        if sip.isdeleted(d) or d._disposed:
            return
        self.refresh()
        if not valid or task.isCanceled():
            return
        if not ok or not task.path or not task.path.is_file():
            QMessageBox.warning(d, 'Vista 3D', task.error or 'No se encontró el archivo de la vista.')
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(task.path))):
            QMessageBox.information(d, 'Vista 3D', 'Abre este archivo con el navegador:\n' + str(task.path))
