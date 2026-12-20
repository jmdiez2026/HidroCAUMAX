"""Supervised P₀ on the basin MDT, using the same viewer as the satellite scenes."""
from html import escape
import math
from pathlib import Path

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QImage
from qgis.PyQt.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QMessageBox,
                                QTextBrowser, QVBoxLayout)
from qgis.core import QgsApplication, QgsTask

from .burn_po_export import save_csv, save_tif
from .burn_po_stats import build_comparison
from .po_soil import NAMES
from .po_style import _BURNED
from .satellite_area import image_outline
from .satellite_compare import SatelliteCompare
from .satellite_controls import COMPARISON_STYLE, BalanceCard, _button, _label
from .satellite_output import _image_buffer, _preview


def _number(value, decimals=2):
    if value is None:
        return '—'
    return f'{round(value, decimals) or 0.:.{decimals}f}'.replace('.', ',').replace('-', '−')


def _prepare(rasters, analysis, scenario, cancelled):
    """Render in the worker. Statistics and exported files always use the full grid."""
    data = build_comparison(rasters, analysis, scenario, cancelled=cancelled)
    a, b, delta = (data.pop(key) for key in ('initial', 'supervised', 'difference'))
    if not data['zones']['Cuenca'].stats(0.)['valid_ha']:
        raise ValueError('Los dos rásteres no tienen superficie válida en común.')
    # The same limits and palette make equal P₀ values identical on both sides.
    upper = max(float(np.nanmax(a)), float(np.nanmax(b)))
    top = max(5, math.ceil(upper / 5) * 5)
    # Match the supervised QGIS layer, including the 4, 6, 8 and 15 mm thresholds.
    ramp = []
    for stop in _BURNED:
        ramp.append(stop)
        if stop[0] >= top:
            break
    if top > ramp[-1][0]:
        ramp.append((top, ramp[-1][1]))
    span = max(1, math.ceil(max(abs(float(np.nanmin(delta))), abs(float(np.nanmax(delta))))))
    mid = round(span / 3, 2)
    changes = [(-span, '#9d281b'), (-mid, '#ed9864'), (0, '#f7f7f2'),
               (mid, '#66c3ac'), (span, '#006558')]
    images = []
    for values, palette in ((a, ramp), (b, ramp), (delta, changes)):
        if cancelled():
            raise InterruptedError()
        images.append(_preview(values, palette))
    data.update(images=images, ramp=ramp, changes=changes)
    return data


class BurnPoComparison(QDialog):
    def __init__(self, panel, analysis, proposal, folder):
        super().__init__(panel.review_dialog)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('HidroCAUMAX · Comparación del P₀ inicial y supervisado')
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setObjectName('satelliteDialog')
        self.setStyleSheet(COMPARISON_STYLE)
        self.resize(1020, 660)
        self._panel = panel
        self._analysis = analysis
        self._proposal = proposal
        self._folder = Path(folder)
        self._method = proposal['choice']['active']
        self._dates = proposal['scenario']['dates']
        self._task = None
        self._closed = False
        self._saved = {}
        self.zones = {}
        self.finished.connect(self._stop)

        layout = QVBoxLayout(self)
        layout.setSpacing(7)
        bar = QHBoxLayout()
        self.save_initial = _button('Guardar P₀ inicial (.tif)', lambda: self._save('initial'),
                                    'satSave', 'download')
        self.save_supervised = _button('Guardar P₀ supervisado (.tif)', lambda: self._save('supervised'),
                                       'satSave', 'download')
        self.open_folder = _button('Abrir carpeta', self._open_folder, icon='folder')
        self.expand_view = QCheckBox('Ampliar visor')
        self.expand_view.setToolTip('Ocultar la interpretación para ampliar el área del mapa.')
        for control in (self.save_initial, self.save_supervised, self.open_folder, self.expand_view):
            bar.addWidget(control)
        bar.addStretch()
        bar.addWidget(_button('Cerrar', self.reject))
        layout.addLayout(bar)

        self.status = _label('Preparando la comparación sobre la malla del MDT…')
        self.status.setObjectName('satInfo')
        layout.addWidget(self.status)
        self.balance = BalanceCard(self, lambda: self._save('csv'), default=.05, maximum=1000., unit='mm')
        self.zone = self.balance.zone
        self.tolerance = self.balance.tolerance
        self.emphasize = self.balance.emphasize
        self.balance_labels = self.balance.balance_labels
        self.export = self.balance.export
        layout.addWidget(self.balance)
        self.interpretation = QTextBrowser()
        self.interpretation.setStyleSheet('QTextBrowser{background:white;color:#193745;'
                                         'border:1px solid #cbd9df;border-radius:4px;padding:7px;}')
        self.interpretation.setAccessibleName('Interpretación del cambio de P₀')
        self.expand_view.toggled.connect(self.interpretation.setHidden)
        self.compare = SatelliteCompare(self, sidebar=self.interpretation)
        layout.addWidget(self.compare, 1)
        self.saved_note = _label()
        self.saved_note.hide()
        layout.addWidget(self.saved_note)
        for control in (self.balance, self.compare, self.expand_view, self.save_initial, self.save_supervised):
            control.setEnabled(False)
        self.balance.hide()
        self.compare.hide()

    def prepare(self):
        proposal = self._proposal
        analysis = self._analysis

        def work(task):
            return _prepare(proposal['rasters'], analysis, proposal['scenario'], task.isCanceled)

        def done(error, result=None):
            if self._closed or sip.isdeleted(self) or self._task is not job:
                return
            self._task = None
            if error or result is None:
                self.status.setText('No se pudo preparar la comparación. ' + str(error or 'Tarea cancelada.'))
                return
            try:
                if self._current():
                    self._display(result)
            except (ValueError, RuntimeError, OSError, MemoryError) as exc:
                if not self._closed:
                    self.status.setText('No se pudo mostrar la comparación. ' + str(exc))

        job = QgsTask.fromFunction('HidroCAUMAX · Comparar rásteres de P₀', work, on_finished=done)
        self._task = job
        if not QgsApplication.taskManager().addTask(job):
            self._task = None
            self.status.setText('No se pudo iniciar la comparación de P₀.')

    def _stop(self, *_):
        self._closed = True
        if self._task is not None:
            job, self._task = self._task, None
            job.cancel()
        self._proposal = None
        self.zones = {}

    def _current(self):
        if self._closed or self._panel.disposed:
            return False
        self._panel._current()
        if self._panel.result is not self._proposal or self._panel.pending():
            self.reject()
            return False
        return True

    def _display(self, data):
        self.zones = data['zones']
        self.zone.addItems(list(self.zones))
        a, b, difference = data['images']
        grid = dict(gt=data['gt'], width=a.width(), height=a.height())
        self.compare.set_images(a, b, 'P₀ inicial', 'P₀ supervisado', difference,
                                ramp=data['ramp'], difference_ramp=data['changes'], units='P₀ (mm)',
                                outline=image_outline(bytes(self._analysis.geometry_wkb), grid))
        self.compare.set_mode_text('pair', 'Lado a lado', 'Comparar los dos rásteres a la misma escala.')
        self.compare.set_mode_text('a', 'P₀ inicial', 'Escenario A · Umbral anterior al incendio.')
        self.compare.set_mode_text('b', 'P₀ supervisado', 'Escenario B · Umbral después de la supervisión.')
        self.compare.set_mode_text('diff', 'Diferencia', 'P₀ supervisado menos P₀ inicial, en milímetros.')
        self.zone.currentIndexChanged.connect(self._zone_changed)
        self.emphasize.toggled.connect(self._highlight)
        self.tolerance.valueChanged.connect(self._summary)
        self._zone_changed()
        for control in (self.balance, self.compare, self.expand_view, self.save_initial, self.save_supervised):
            control.setEnabled(True)
        self.balance.show()
        self.compare.show()

    def _zone_changed(self, *_):
        self.emphasize.setEnabled(self.zone.currentText() != 'Cuenca')
        self._highlight()
        self._summary()

    def _highlight(self, *_):
        name = self.zone.currentText()
        image = None
        if name != 'Cuenca' and self.emphasize.isChecked():
            mask = self.zones[name].mask
            h, w = mask.shape
            image, alpha = _image_buffer(w, h, QImage.Format_Grayscale8)
            alpha.fill(54)
            alpha[:, :w][mask] = 255
        self.compare.emphasize(image)

    def _summary(self, *_):
        name = self.zone.currentText()
        s = self.zones[name].stats(self.tolerance.value())
        a, b, delta = (_number(s[k + '_mm']) for k in ('initial', 'supervised', 'difference'))
        if s['difference_mm'] is not None and round(s['difference_mm'], 2) > 0:
            delta = '+' + delta
        self.status.setText(f"Cobertura común {_number(s['coverage_pct'], 1)} %   ·   "
                            f"P₀ inicial {a} mm   ·   P₀ supervisado {b} mm   ·   Diferencia (B − A) {delta} mm")
        for key, title in (('loss', 'Descenso'), ('stable', 'Estable'), ('gain', 'Aumento')):
            amount = _number(s[key + '_ha'])
            percent = _number(s[key + '_pct'], 1)
            label = self.balance_labels[key]
            label.setText(f'{title}  {amount} ha · {percent} %' if s['valid_ha'] else title + '  —')
            label.setToolTip('Superficie común válida de la zona seleccionada, ponderada por área.')
        if not s['valid_ha']:
            reading = 'Sin superficie común válida en la zona seleccionada.'
        elif abs(s['difference_mm']) <= self.tolerance.value():
            reading = 'El cambio medio está dentro de la tolerancia seleccionada.'
        elif s['difference_mm'] < 0:
            reading = 'En promedio, hace falta menos lluvia para que comience la escorrentía.'
        else:
            reading = 'En promedio, hace falta más lluvia para que comience la escorrentía.'
        method = NAMES[self._method]
        extra = (' La combinación de medias de la cuenca solo afecta al valor escalar.'
                 if self._proposal['choice'].get('aggregate') else '')
        detail = self._proposal['scenario']
        dates = ' / '.join(escape(str(day)) for day in self._dates)
        self.interpretation.setHtml(
            '<h3 style="color:#115b50">Interpretación</h3>'
            f'<b>{escape(name)}</b> · {_number(s["area_ha"])} ha<br>'
            f'Superficie común válida · {_number(s["valid_ha"])} ha'
            f'<p><b style="color:#08776d">A · P₀ inicial</b> &nbsp; {a} mm<br>'
            f'<b style="color:#295fa0">B · P₀ supervisado</b> &nbsp; {b} mm</p>'
            f'<p><b style="color:#65528b">Cambio medio (B − A) &nbsp; {delta} mm</b><br>{reading}</p>'
            f'<p><b>Grupos hidrológicos</b><br>{method} · MDT '
            f'{_number(self._analysis.cell_width, 1)} × {_number(self._analysis.cell_height, 1)} m.{extra}</p>'
            f'<p><b>Incendio supervisado</b><br>{dates}<br>'
            f'{_number(detail["burned_pct"])} % de la cuenca clasificada como quemada. '
            f'Cobertura de la clasificación · {_number(detail["observed_pct"], 1)} %.</p>'
            f'<p>La clase estable incluye cambios de hasta ±{_number(self.tolerance.value(), 3)} mm. '
            'Los GeoTIFF conservan la cuenca completa y la resolución original del MDT.</p>')

    def _open_folder(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._folder))):
            QMessageBox.warning(self, 'Abrir carpeta', 'No se pudo abrir la carpeta de resultados.')

    def _save(self, kind):
        csv = kind == 'csv'
        title, stem = {'initial': ('Guardar P₀ inicial', 'Po_inicial'),
                       'supervised': ('Guardar P₀ supervisado', 'Po_supervisado'),
                       'csv': ('Exportar estadísticas de todas las zonas', 'Comparacion_Po')}[kind]
        suffix = '.csv' if csv else '.tif'
        dates = '_'.join(str(day)[:10] for day in self._dates)
        name = f'{stem}_{self._method}_{dates}{suffix}'
        file_filter = 'CSV para Excel (*.csv)' if csv else 'GeoTIFF (*.tif *.tiff)'
        path, _ = QFileDialog.getSaveFileName(self, title, str(self._folder / name), file_filter,
                                              options=QFileDialog.DontConfirmOverwrite)
        if not path or self._closed:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(suffix)
        try:
            if any(target.resolve() == old for other, old in self._saved.items() if other != kind):
                raise ValueError('Elige un nombre distinto para conservar los dos rásteres.')
            replace = target.exists() or target.is_symlink()
            if replace and QMessageBox.question(
                    self, title, f'¿Reemplazar el archivo existente?\n{target}',
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            # The basin and the review can change during the native file chooser.
            if not self._current():
                return
            if csv:
                save_csv(target, self.zones, self.tolerance.value(), NAMES[self._method],
                         self._dates, overwrite=replace)
            else:
                pair = self._proposal['rasters']
                save_tif(getattr(pair, kind), target, overwrite=replace)
            self._saved[kind] = target.resolve()
            self._folder = target.parent
            self.saved_note.setText('Guardado en ' + str(target))
            self.saved_note.show()
        except (OSError, ValueError, RuntimeError) as error:
            if not self._closed:
                QMessageBox.warning(self, title, str(error))
