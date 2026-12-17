"""Location search in the HidroCAUMAX toolbar using IGN/CNIG CartoCiudad.

Typed locality names are sent to CartoCiudad after a short pause for suggestions.
Searches and the second, ID-specific lookup run off the UI thread; they never change a layer,
map tool, closure point or the project CRS.
"""
from dataclasses import dataclass
import json
import math
import unicodedata
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request

from qgis.PyQt.QtCore import Qt, QTimer, QStringListModel, QRect
from qgis.PyQt.QtWidgets import QCompleter, QHBoxLayout, QInputDialog, QLineEdit, QSizePolicy, QWidget
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsGeometry, QgsProject, QgsRectangle, QgsTask)

BASE = 'https://www.cartociudad.es/geocoder/api/geocoder/'
# CartoCiudad supports the comma-separated no_process list; filter again locally.
EXCLUDE = ('provincia,comunidad autonoma,toponimo,ngbe,callejero,portal,carretera,'
           'carreteras,expendeduria,punto_recarga_electrica,codpost,refcatastral')
LIMIT = 40
MAX_BYTES = 8 * 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _normal(value):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', value.casefold())
                           if not unicodedata.combining(c)).split())


def _request(operation, parameters, cancelled):
    if cancelled():
        raise InterruptedError()
    req = Request(BASE + operation + '?' + urlencode(parameters),
                  headers={'Accept': 'application/json', 'User-Agent': 'HidroCAUMAX QGIS'})
    buffer = bytearray()
    try:
        with build_opener(_NoRedirect()).open(req, timeout=15) as response:
            while True:
                if cancelled():
                    raise InterruptedError()
                data = response.read(64 * 1024)
                if not data:
                    break
                buffer.extend(data)
                if len(buffer) > MAX_BYTES:
                    raise ValueError('La respuesta de CartoCiudad es demasiado grande.')
    except InterruptedError:
        raise
    except OSError:
        raise ValueError('No se pudo consultar CartoCiudad (IGN). Comprueba la conexión e inténtalo de nuevo.') from None
    try:
        return json.loads(buffer)
    except (ValueError, UnicodeError):
        raise ValueError('CartoCiudad no devolvió datos de localización válidos.') from None


@dataclass(frozen=True)
class Locality:
    identifier: str
    kind: str
    name: str
    municipality: str
    province: str
    region: str
    address: str

    @property
    def label(self):
        parts = [self.name]
        if self.municipality and _normal(self.municipality) != _normal(self.name):
            parts.append(self.municipality)
        if self.province:
            parts.append(self.province)
        if self.region and _normal(self.region) != _normal(self.province):
            parts.append(self.region)
        return ' · '.join(parts) + (' (municipio)' if self.kind == 'municipio' else ' (población)')

    def exact(self, query):
        return _normal(query) in {_normal(self.name), _normal(self.address),
                                 _normal(self.name + ', ' + self.province)}


def _field(row, name):
    v = row.get(name)
    return v.strip()[:250] if isinstance(v, str) else ''


def search_localities(query, cancel=lambda: False):
    query = query.strip()
    if not 2 <= len(query) <= 150:
        raise ValueError('Escribe un nombre de localidad de entre 2 y 150 caracteres.')
    data = _request('candidates', dict(q=query, limit=LIMIT, no_process=EXCLUDE), cancel)
    if not isinstance(data, list):
        raise ValueError('Respuesta de candidatos de CartoCiudad no válida.')
    candidates = []
    seen = set()
    for row in data[:LIMIT]:
        if not isinstance(row, dict):
            continue
        identifier, kind = _field(row, 'id'), _field(row, 'type').casefold()
        if kind not in ('poblacion', 'municipio') or not identifier or not identifier.isdigit():
            continue
        name = _field(row, 'poblacion') if kind == 'poblacion' else _field(row, 'muni')
        if not name or (kind, identifier) in seen:
            continue
        seen.add((kind, identifier))
        candidates.append(Locality(identifier, kind, name, _field(row, 'muni'), _field(row, 'province'),
                                    _field(row, 'comunidadAutonoma'), _field(row, 'address')))
    # Prefer the built-up locality to the much larger associated municipality
    # when both have the same name and administrative identity.
    populations = {(_normal(c.name), _normal(c.municipality), _normal(c.province), _normal(c.region))
                   for c in candidates if c.kind == 'poblacion'}
    candidates = [c for c in candidates if c.kind != 'municipio' or
                  (_normal(c.name), _normal(c.municipality), _normal(c.province), _normal(c.region)) not in populations]
    return sorted(candidates, key=lambda c: (not c.exact(query), c.kind != 'poblacion', _normal(c.name), _normal(c.province)))


def resolve_locality(candidate, cancel=lambda: False):
    # Use the exact returned ID/type, never repeat a free-text search for a
    # homonym. The official service returns geometry in WGS84 lon/lat.
    data = _request('find', dict(id=candidate.identifier, type=candidate.kind), cancel)
    if (not isinstance(data, dict) or _field(data, 'id') != candidate.identifier
            or _field(data, 'type').casefold() != candidate.kind):
        raise ValueError('CartoCiudad no confirmó la localidad seleccionada.')
    geom = data.get('geom')
    if isinstance(geom, str) and geom.strip():
        return dict(wkt=geom)
    try:
        lat, lon = float(data['lat']), float(data['lng'])
        # 0,0 is the unresolved sentinel in CartoCiudad candidate records.
        if not (-90 < lat < 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            raise ValueError()
    except (TypeError, KeyError, ValueError):
        raise ValueError('La localidad no tiene coordenadas válidas en CartoCiudad.') from None
    return dict(lon=lon, lat=lat)


def _wgs84_extent(location):
    if location.get('wkt'):
        geometry = QgsGeometry.fromWkt(location['wkt'])
        if geometry.isNull() or geometry.isEmpty():
            raise ValueError('CartoCiudad devolvió una geometría vacía o no válida.')
        extent = geometry.boundingBox()
        w, s, e, n = extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()
    else:
        w = e = float(location['lon']); s = n = float(location['lat'])
    if not all(math.isfinite(x) for x in (w,s,e,n)) or not (-180 <= w <= e <= 180 and -90 < s <= n < 90):
        raise ValueError('La extensión de la localidad no es válida.')
    if w == e == s == n == 0:
        raise ValueError('La localidad no tiene coordenadas válidas.')
    # Add 15% margins and guarantee a useful neighbourhood for point-like
    # settlements: roughly 1.5 km across even in a geographic project CRS.
    x, y = (w+e)/2, (s+n)/2
    hx = max((e-w)*.65, .0068 / max(.1, math.cos(math.radians(y))))
    hy = max((n-s)*.65, .0068)
    return QgsRectangle(max(-180,x-hx),max(-89.999,y-hy),min(180,x+hx),min(89.999,y+hy))


def zoom_locality(canvas, location):
    source = QgsCoordinateReferenceSystem('EPSG:4326')
    target = canvas.mapSettings().destinationCrs()
    if not target.isValid():
        raise ValueError('El proyecto no tiene un sistema de coordenadas válido.')
    extent = _wgs84_extent(location)
    if source != target:
        transform = QgsCoordinateTransform(source, target, QgsProject.instance().transformContext())
        extent = transform.transformBoundingBox(extent)
    if (not all(math.isfinite(v) for v in (extent.xMinimum(),extent.yMinimum(),extent.xMaximum(),extent.yMaximum()))
            or extent.isEmpty() or extent.width() <= 0 or extent.height() <= 0):
        raise ValueError('No se pudo transformar la extensión de la localidad al mapa.')
    canvas.setExtent(extent)
    canvas.refresh()
    return extent


class _LookupTask(QgsTask):
    def __init__(self, value, resolve, callback, submit=True):
        super().__init__('HidroCAUMAX · Buscar localidad', QgsTask.CanCancel)
        self.value, self.resolve, self.callback = value, resolve, callback
        self.submit = submit
        self.result = None
        self.error = ''

    def run(self):
        try:
            self.result = (resolve_locality(self.value, self.isCanceled) if self.resolve else
                           search_localities(self.value, self.isCanceled))
            return not self.isCanceled()
        except InterruptedError:
            return False
        except (ValueError, TypeError, RuntimeError) as error:
            self.error = str(error)
            return False

    def finished(self, ok):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, ok)


class LocalitySearch(QWidget):
    """Compact autocomplete field; only explicit selection or Enter moves the map."""
    TIP = ('Escribe una población o municipio de España para ver sugerencias de CartoCiudad (IGN). '
           'Selecciona una localidad o pulsa Intro para localizarla.')

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self._task = None
        self._disposed = False
        self._suggestions = {}
        self._suggestions_query = None
        self.setObjectName('HidroCAUMAXLocalitySearch')
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        layout = QHBoxLayout(self); layout.setContentsMargins(5,0,5,0)
        self.field = QLineEdit(self)
        self.field.setObjectName('HidroCAUMAXLocalityName')
        self.field.setPlaceholderText('Buscar localidad…')
        self.field.setAccessibleName('Buscar localidad en España')
        self.field.setToolTip(self.TIP)
        self.field.setClearButtonEnabled(True)
        self.field.setMaxLength(150)
        self.field.setFixedWidth(128)
        layout.addWidget(self.field)
        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setMaxVisibleItems(8)
        self.field.setCompleter(self._completer)
        self._completer.activated[str].connect(self._choose)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self._suggest)
        self.field.returnPressed.connect(self.search)
        self.field.textEdited.connect(self._edited)

    def _notify(self, message, level=Qgis.Info):
        self.iface.messageBar().pushMessage('HidroCAUMAX · Localidades', message, level=level, duration=6)

    def _cancel(self):
        if self._task is not None:
            self._task.callback = None
            self._task.cancel()
            self._task = None
        self.field.setToolTip(self.TIP)

    def _clear_suggestions(self):
        self._completer.popup().hide()
        self._model.setStringList([])
        self._suggestions = {}
        self._suggestions_query = None

    def _edited(self, *_):
        # A late reply must not suggest or fly to the old place after editing.
        self._cancel()
        self._clear_suggestions()
        self._timer.stop()
        if len(self.field.text().strip()) >= 2:
            self._timer.start()

    def dispose(self):
        self._disposed = True
        self._timer.stop()
        self._clear_suggestions()
        self._cancel()

    def _suggest(self):
        query = self.field.text().strip()
        if not self._disposed and len(query) >= 2:
            self._start(query, False, submit=False)

    def search(self, *_):
        if self._disposed:
            return
        self._timer.stop()
        query = self.field.text().strip()
        # Qt can emit returnPressed before the completer's activated signal.
        # Resolve the selected label/current row directly, without a second
        # free-text request or a duplicate resolution.
        selected = self._suggestions.get(query)
        popup = self._completer.popup()
        if selected is None and popup.isVisible() and popup.currentIndex().isValid():
            selected = self._suggestions.get(popup.currentIndex().data())
        if selected is not None:
            self._select(selected)
            return
        if self._task is not None:
            if self._task.resolve and query in (self._task.value.name, self._task.value.label):
                return
            if not self._task.resolve and query == self._task.value:
                self._task.submit = True
                return
        self._cancel()
        if len(query) < 2:
            self._notify('Escribe el nombre de una localidad.', Qgis.Warning)
            self.field.setFocus()
            return
        if query == self._suggestions_query:
            self._submit_candidates(query, list(self._suggestions.values()))
            return
        self._clear_suggestions()
        self._start(query, False)

    def _start(self, value, resolve, submit=True):
        if self._disposed:
            return
        task = self._task = _LookupTask(value, resolve, self._finished, submit)
        self.field.setToolTip('Consultando CartoCiudad…')
        if not QgsApplication.taskManager().addTask(task):
            self._cancel()
            if submit:
                self._notify('No se pudo iniciar la búsqueda.', Qgis.Warning)

    def _display_suggestions(self, query, candidates):
        self._suggestions_query = query
        labels = [x.label for x in candidates]
        unique = [label if labels.count(label) == 1 else label+' · '+x.identifier
                  for label,x in zip(labels,candidates)]
        self._suggestions = dict(zip(unique, candidates))
        self._model.setStringList(unique)
        if unique and self.field.hasFocus() and self.field.isVisible():
            self._completer.setCompletionPrefix('')
            popup_width = max(340, min(600, self._completer.popup().sizeHintForColumn(0) + 35))
            self._completer.complete(QRect(0, 0, popup_width, self.field.height()))

    def _choose(self, label):
        selected = self._suggestions.get(label)
        if selected is not None:
            self._select(selected)

    def _select(self, selected):
        if self._disposed:
            return
        self._timer.stop()
        self._cancel()
        self._clear_suggestions()
        self.field.setText(selected.name)
        self._start(selected, True)

    def _submit_candidates(self, query, candidates):
        if not candidates:
            self._notify('No se ha encontrado ninguna localidad. Prueba con el nombre y la provincia.', Qgis.Warning)
            return
        exact = [x for x in candidates if x.exact(query)]
        if len(exact) == 1:
            selected = exact[0]
        elif len(candidates) == 1:
            selected = candidates[0]
        else:
            # Explicit Enter on an ambiguous name must not silently choose a homonym.
            self._completer.popup().hide()
            labels = [x.label for x in candidates]
            unique = [label if labels.count(label) == 1 else label+' · '+x.identifier
                      for label,x in zip(labels,candidates)]
            label, accepted = QInputDialog.getItem(self, 'Localizar población', 'Selecciona la localidad (municipio y provincia):',
                                                   unique, 0, False)
            if not accepted or self._disposed:
                return
            selected = candidates[unique.index(label)]
        self._select(selected)

    def _finished(self, task, ok):
        if self._disposed or task is not self._task:
            return
        self._task = None
        self.field.setToolTip(self.TIP)
        if not ok:
            if task.error and task.submit:
                self._notify(task.error, Qgis.Warning)
            return
        if task.resolve:
            try:
                zoom_locality(self.iface.mapCanvas(), task.result)
                self._notify(task.value.label + ' · CartoCiudad (IGN)')
            except (ValueError, RuntimeError, TypeError, AttributeError, QgsCsException) as error:
                self._notify(str(error) or 'No se pudo ampliar el mapa.', Qgis.Warning)
            return
        if task.submit:
            self._submit_candidates(task.value, task.result)
        elif self.field.text().strip() == task.value:
            self._display_suggestions(task.value, task.result)
