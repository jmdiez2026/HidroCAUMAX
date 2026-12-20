"""Non-blocking interpretation of a frozen satellite comparison."""
from html import escape
from pathlib import Path
import re

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QSignalBlocker, QStandardPaths, QUrl, QSaveFile, QIODevice
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QCheckBox, QFrame, QLabel, QPushButton, QMessageBox, QSizePolicy, QTextBrowser, QVBoxLayout
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsGeometry, QgsProject, QgsTask)

from .satellite_reading import guide, reading


def _location(area):
    """Reference point inside the actual outline, independent of the chosen buffer."""
    geometry = QgsGeometry()
    geometry.fromWkb(area.basin_polygon)
    point = geometry.pointOnSurface()
    if not point.isEmpty():
        transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem.fromWkt(area.wkt),
                                           QgsCoordinateReferenceSystem('EPSG:4326'), QgsProject.instance())
        try:
            p = transform.transform(point.asPoint())
            return p.y(), p.x()
        except QgsCsException:
            pass
    west, south, east, north = area.bounds
    return (south + north) / 2, (west + east) / 2


class _ContextTask(QgsTask):
    def __init__(self, kind, params, callback):
        title = 'Lluvia previa' if kind == 'rain' else 'Usos y grupos de suelo'
        super().__init__('HidroCAUMAX · Satélite · ' + title, QgsTask.CanCancel)
        self.kind, self.params, self.callback = kind, params, callback
        self.result = {}

    def run(self):
        try:
            if self.kind == 'rain':
                from .satellite_rain import rain_context
                self.result = rain_context(*self.params, cancelled=self.isCanceled)
            else:
                from .satellite_land import land_context
                area, clc = self.params
                self.result = land_context(area, cancelled=self.isCanceled, clc=clc)
            return not self.isCanceled()
        except Exception:
            # Ancillary data can fail independently of each other and the map.
            return False

    def finished(self, ok):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, ok)


class SatelliteInterpretation(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName('satCard')
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setMinimumWidth(166)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 5, 6)
        layout.setSpacing(4)
        self.title = QLabel('Interpretación')
        self.title.setStyleSheet('font-weight: bold; color: #115b50;')
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.text = QTextBrowser()
        self.text.setAccessibleName('Interpretación de las imágenes de satélite')
        self.text.setFrameShape(QFrame.NoFrame)
        self.text.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.text.setStyleSheet('QTextBrowser { background: white; color: #193745; border: 0; }')
        self.text.setOpenLinks(False)
        self.text.document().setDocumentMargin(0)
        layout.addWidget(self.text, 1)
        self.weather = QCheckBox('Lluvia previa · NASA POWER')
        self.weather.setChecked(True)
        self.weather.setToolTip(
            'Consulta la precipitación regional de los 7 y 30 días UTC anteriores. '
            'Se envían a NASA POWER coordenadas redondeadas y el intervalo de fechas. '
            'Puedes desmarcar esta opción antes de descargar.')
        self.weather.toggled.connect(self._toggle_weather)
        layout.addWidget(self.weather)
        self.details = QPushButton('Explicación detallada')
        self.details.setAutoDefault(False)
        self.details.setToolTip('Abrir la guía del producto y la interpretación actual en el navegador.')
        self.details.clicked.connect(self._details)
        layout.addWidget(self.details)
        self._key = None
        self._tasks = {}
        self._rows = ()
        self._stats = None

    def _cancel(self, kind):
        task = self._tasks.pop(kind, None)
        if task is not None and not sip.isdeleted(task):
            task.callback = None
            task.cancel()

    def clear(self, product=None):
        for kind in tuple(self._tasks):
            self._cancel(kind)
        self._rows = ()
        self._stats = None
        self._land, self._rain, self._saved_rain = {}, None, None
        self._offline = False
        if product is not None:
            self._key = product
            self.title.setText('Interpretación')
            self.text.setPlainText(guide(product) + '\n\nElige una fecha o compara dos para interpretar la zona visible.')

    def load(self, result, area, masked, clc=None, *, archived=None):
        self.clear()
        self._key = result['product']['id']
        self._masked = masked
        self._rows = tuple(row for row in result['rows'] if row['label'] in ('A', 'B'))
        self.title.setText('Interpretación · Cuenca' if 'basin' in self._rows[0] else 'Interpretación')
        self._latitude, self._longitude = _location(area)
        if archived is not None:
            # Offline comparison. Rebuild the explanation from numeric data, never stored HTML.
            from .satellite_view_state import saved_context
            enabled, self._land, self._saved_rain = saved_context(archived)
            self._offline = True
            with QSignalBlocker(self.weather):
                self.weather.setChecked(enabled)
            self._rain = self._saved_rain if enabled else None
            return
        self._launch('land', (area, clc))
        self._toggle_weather(self.weather.isChecked())

    def _toggle_weather(self, enabled):
        self._cancel('rain')
        self._rain = None
        if self._rows and enabled and self._offline:
            self._rain = self._saved_rain
        elif self._rows and enabled:
            days = tuple(sorted({row['day'][:10] for row in self._rows}))
            self._launch('rain', (round(self._latitude, 3), round(self._longitude, 3), days))
        self._render()

    def _launch(self, kind, params):
        task = self._tasks[kind] = _ContextTask(kind, params, self._finished)
        if QgsApplication.taskManager().addTask(task) == 0:
            self._finished(task, False)

    def _finished(self, task, ok):
        if sip.isdeleted(self) or task is not self._tasks.get(task.kind):
            return
        self._tasks.pop(task.kind)
        result = task.result if ok and not task.isCanceled() else {}
        if task.kind == 'land':
            self._land = result
        else:
            self._rain = result
            if ok and not task.isCanceled():
                self._saved_rain = result
        self._render()

    def set_zone(self, stats, zone):
        if not self._rows:
            return
        if self._stats is stats and self._zone == zone:
            return
        self._stats, self._zone = stats, zone
        self._render(reset=True)

    def _sections(self):
        sections = reading(self._key, self._rows, self._stats, self._zone,
                           self._latitude, self._longitude, self._land, self._rain, self._masked)
        if 'land' in self._tasks:
            sections = [(title, 'Consultando el uso del suelo y el grupo hidrológico…'
                         if title == 'Contexto de la cuenca' else content)
                        for title, content in sections]
        if 'rain' in self._tasks:
            sections = [(title, content) for title, content in sections
                        if not title.startswith('Lluvia previa')]
            sections.append(('Lluvia previa · NASA POWER', 'Consultando NASA POWER…'))
        return sections

    def _details(self):
        from .satellite_dialog import _PRODUCTS
        from .satellite_report import render
        if self._key not in _PRODUCTS:
            return
        try:
            product = _PRODUCTS[self._key][1]
            html = render(product, self._rows, self._stats, getattr(self, '_zone', ''),
                          self._sections() if self._stats is not None else ())
            base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
            if not base:
                raise OSError('No hay una carpeta local de caché disponible.')
            path = Path(base) / 'HidroCAUMAX' / 'Satelite' / (self._key + '.html')
            path.parent.mkdir(parents=True, exist_ok=True)
            data = html.encode('utf-8')
            output = QSaveFile(str(path))
            if not output.open(QIODevice.WriteOnly) or output.write(data) != len(data) or not output.commit():
                raise OSError(output.errorString())
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                QMessageBox.information(self, 'Explicación detallada',
                                        'Puedes abrir la guía directamente en\n' + str(path))
        except (OSError, RuntimeError, TypeError, KeyError, ValueError) as error:
            QMessageBox.warning(self, 'Explicación detallada', 'No se pudo abrir la guía. ' + str(error))

    def _render(self, *, reset=False):
        if self._stats is None:
            return
        sections = self._sections()
        colors = {'A': '#08776d', 'B': '#295fa0', 'Cambio B − A': '#65528b'}
        html = []
        for title, text in sections:
            color = '#65528b' if title.startswith('dNBR') else colors.get(title.split(' · ')[0], '#115b50')
            if title == self._zone and self._stats['valid_pct'] < 50:
                color = '#99470f'
            body = escape(text).replace('\n', '<br>')
            body = re.sub(r'(?<=\d) (?=%|mm\b|ha\b|días\b|K\b|dBZ\b|NDSI\b)', '&nbsp;', body)
            if 'basin' in self._rows[0]:
                body = re.sub(r'\b(Media|Máximo|Mínimo) (?=[0-9+≥≤-])', r'\1&nbsp;', body)
            html.append(f'<p style="margin:0 2px 6px 0"><b style="color:{color}">'
                        f'{escape(title)}</b><br>{body}</p>')
        scroll = self.text.verticalScrollBar()
        old = scroll.value()
        self.text.setHtml(''.join(html))
        scroll.setValue(0 if reset else old)
