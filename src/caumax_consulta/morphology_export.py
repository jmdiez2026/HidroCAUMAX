"""Export the active morphology sheet and viewport."""
from bisect import bisect_right
from dataclasses import replace
from pathlib import Path

from qgis.core import QgsApplication, QgsTask
from qgis.PyQt.QtCore import QBuffer, QIODevice, QSaveFile, QSignalBlocker, QStandardPaths, Qt
from qgis.PyQt.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QFileDialog, QLabel,
                               QMessageBox, QProgressDialog, QRadioButton, QVBoxLayout)

from .basin_morphology import hypsometric_curve
from .chart_workbook import export_workbook
from .morphology_contours import build_contours
from .morphology_export_data import workbook_dataset
from .morphology_geomorphons import GEOMORPHONS
from .morphology_threshold_ui import evaluate_threshold
from .pfafstetter import MODE


def _choose_resolution(dialog, active, finer):
    prompt = QDialog(dialog)
    prompt.setWindowTitle('Resolución de la exportación')
    layout = QVBoxLayout(prompt)
    layout.addWidget(QLabel('Un MDT más fino recalcula la cuenca, la tabla, la gráfica y la figura.', prompt))
    choices = (None, *finer)
    group = QButtonGroup(prompt)
    for index, step in enumerate(choices):
        label = f'Mantener el análisis actual ({active:g} m)' if step is None else f'Recalcular con MDT {step} × {step} m'
        check = QRadioButton(label, prompt)
        group.addButton(check, index)
        check.setChecked(index == 0)
        layout.addWidget(check)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, prompt)
    buttons.button(QDialogButtonBox.Ok).setText('Aceptar')
    buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
    buttons.accepted.connect(prompt.accept)
    buttons.rejected.connect(prompt.reject)
    layout.addWidget(buttons)
    accepted = prompt.exec() == QDialog.Accepted
    result = choices[group.checkedId()] if accepted else None
    prompt.deleteLater()
    return result, accepted


def _matching_selection(source, target):
    index = source.selected
    if index < 0:
        return -1
    mode = source.mode_key
    if mode == 'Dimensiones':
        station = source.data.sections[index][0]
        return min(range(len(target.data.sections)), key=lambda row: abs(target.data.sections[row][0] - station))
    if mode == MODE:
        code = source.data.official.rows[index].code
        return next((row for row, item in enumerate(target.data.official.rows) if item.code == code), -1)
    if mode == 'Hipsometría':
        old = hypsometric_curve(source.data, source.analysis)['elevation_m']
        new = hypsometric_curve(target.data, target.analysis).get('elevation_m', ())
        return min(range(len(new)), key=lambda row: abs(new[row] - old[index]), default=-1)
    if mode == GEOMORPHONS:
        return index
    edges = target.field.edges
    value = (source.field.edges[index] + source.field.edges[index+1]) / 2
    return max(0, min(len(edges)-2, bisect_right(edges, value)-1))


class MorphologyExport:
    def __init__(self, dialog):
        self.dialog = dialog
        self._task = self._progress = None

    def save(self, suffix):
        d = self.dialog
        if d.data is None or self._task is not None:
            return
        active = min(d.analysis.cell_width,d.analysis.cell_height)
        # A raster view uses the product calculated on the active analysis grid.
        finer = [] if d.raster_mode else [step for step in (25, 5) if step < active]
        resolution = None
        if finer:
            resolution, ok = _choose_resolution(d, active, finer)
            if not ok:
                return
        title, pattern = ('Exportar a Excel', 'Libro de Excel (*.xlsx)') if suffix == 'xlsx' else (
            'Guardar imagen', 'Imagen PNG (*.png)')
        folder = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home())
        path, _ = QFileDialog.getSaveFileName(d, title, str(Path(folder)/f'Morfologia_cuenca.{suffix}'), pattern)
        if not path or d.data is None:
            return
        destination = Path(path if path.lower().endswith('.'+suffix) else path+'.'+suffix)
        if resolution is None:
            self._write(destination, suffix)
            return
        self._prepare(destination, suffix, resolution)

    def _prepare(self, destination, suffix, resolution):
        d = self.dialog
        analysis, query, distance = d.analysis, d.basin.query, d.buffer_distance
        mode, metric = d.mode_key, d.plot_metric.currentText()
        widths, drainage_threshold = d.widths.copy(), d.data.threshold
        if d.linked_chart_mode == 'Altitud':
            widths['Altitud'] = d.interval.value()
        outlet_adjusted = d.use_outlet_minimum
        wide = d.background.currentData() == 'area' and not distance
        threshold = ((d.threshold_filter.spin.value(), d.threshold_filter.spin.suffix().strip())
                     if d.threshold_filter.active else None)
        interval = d.contours.interval if d.contours is not None else None
        labels = d.contours.show_labels if d.contours is not None else None
        controller = getattr(d.basin, '_resolution_controller', None)
        existing = controller.variants.get(str(resolution)) if controller is not None else None
        progress = QProgressDialog(f'Recalculando la cuenca y la morfología con MDT de {resolution} m…',
                                   'Cancelar', 0, 100, d)
        progress.setWindowTitle('HidroCAUMAX · Exportar morfología')
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        self._progress = progress

        def prepare(task):
            from .morphology_export_refinement import refine_export
            result = refine_export(analysis, query, resolution, mode, widths, drainage_threshold,
                                   distance, task.isCanceled, lambda _, percent: task.setProgress(percent),
                                   existing=existing, wide=wide, outlet_adjusted=outlet_adjusted)
            contours = (build_contours(result.terrain, interval, show_labels=labels)
                        if interval and result.terrain else None)
            overlay = None
            if threshold:
                field = (result.data.geomorphons if mode == GEOMORPHONS else
                         next((item for item in result.data.distributions if item.name == mode), None))
                overlay, _ = evaluate_threshold(result.data, field, mode, metric, *threshold)
            return result, contours, overlay

        def finished(error, result=None):
            if self._task is not task:
                return
            self._task = None
            self._close_progress()
            if d.analysis is not analysis or d.basin.analysis is not analysis or task.isCanceled():
                return
            if error or result is None:
                self._error(str(error) if error else 'No se pudo recalcular la cuenca con el MDT solicitado.')
                return
            self._write(destination, suffix, refined=result)

        task = self._task = QgsTask.fromFunction('Preparar el relieve de exportación', prepare,
                                                 on_finished=finished)
        progress.canceled.connect(self.cancel)
        def set_progress(value):
            if self._progress is progress:
                progress.setValue(round(value))
        task.progressChanged.connect(set_progress)
        progress.setValue(0)
        progress.show()
        if not QgsApplication.taskManager().addTask(task):
            self.cancel()
            self._error('No se pudo iniciar la preparación del MDT de exportación.')

    def _close_progress(self):
        progress, self._progress = self._progress, None
        if progress is not None:
            progress.hide()
            progress.deleteLater()

    def cancel(self):
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        self._close_progress()

    def _refined_view(self, owner, result, contours, overlay):
        from .morphology_dialog import MorphologyDialog

        source = self.dialog
        owner.query = source.basin.query
        owner.analysis = result.analysis
        view = MorphologyDialog(owner)
        view.analysis, view.data = result.analysis, result.data
        view.official = view.data.official
        if view.official is not None:
            original = source.data.official
            if original is not None and original.picture is not None:
                view.official.bounds, view.official.picture = original.bounds, original.picture
            view.official.prepare()
        view.contours = contours
        mode = source.mode_key
        view.metrics[mode] = source.plot_metric.currentText()
        for control, source_control in ((view.view, source.view), (view.background, source.background)):
            with QSignalBlocker(control):
                control.setCurrentIndex(control.findData(source_control.currentData()))
        with QSignalBlocker(view.relative):
            view.relative.setChecked(source.relative.isChecked())
        with QSignalBlocker(view.highlight_transparency):
            view.highlight_transparency.setValue(source.highlight_transparency.value())
        with QSignalBlocker(view.mode):
            view.mode.addItem(source.mode.currentText(), mode)
        if mode not in ('Dimensiones', MODE, GEOMORPHONS, 'Hipsometría') and not any(
                field.name == mode for field in view.data.distributions):
            raise ValueError(f'No hay datos válidos para {mode} con el MDT elegido.')
        view.render_data()
        if overlay is None:
            view.selected = _matching_selection(source, view)
        else:
            view.threshold_filter.overlay = overlay
        return view

    def _write(self, destination, suffix, *, refined=None):
        d = self.dialog
        if d.data is None:
            return
        owner = None
        try:
            view = d
            if refined is None:
                image = d.map.capture_image()
            else:
                result, contours, overlay = refined
                owner = QDialog(d)
                view = self._refined_view(owner, result, contours, overlay)
                image = d.map.capture_image(result.terrain, recalculated=view)
            if suffix == 'xlsx':
                data = workbook_dataset(view)
                if data is None:
                    raise ValueError('La vista activa no contiene una tabla para exportar.')
                headers, rows, charts = data
                charts = tuple(replace(chart, title=f'{chart.title} · MDT {view.analysis.cell_width:g} m')
                               for chart in charts)
                decimals = {}
                for index, label in enumerate(headers):
                    if label == '% válido' or label.endswith('(%)'):
                        decimals[index] = 2
                    elif label.startswith('Área ') and label.endswith(('(ha)', '(m²)', '(km²)')):
                        decimals[index] = 3
                payload = QBuffer()
                if not payload.open(QIODevice.WriteOnly) or not image.save(payload, 'PNG'):
                    raise OSError('No se pudo codificar la imagen de la cuenca.')
                export_workbook(destination, headers, rows, charts,
                                image=(bytes(payload.data()), image.width(), image.height()),
                                column_decimals=decimals)
            else:
                output = QSaveFile(str(destination))
                if not output.open(QIODevice.WriteOnly):
                    raise OSError(output.errorString())
                if not image.save(output, 'PNG'):
                    output.cancelWriting()
                    raise OSError('No se pudo guardar la imagen de la cuenca.')
                if not output.commit():
                    raise OSError(output.errorString())
        except (OSError, ValueError, RuntimeError) as error:
            self._error(str(error))
        finally:
            if owner is not None:
                owner.deleteLater()

    def _error(self, message):
        QMessageBox.warning(self.dialog, 'Exportar morfología', message)
