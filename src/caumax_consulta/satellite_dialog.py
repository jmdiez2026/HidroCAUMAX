"""Satellite images over the selected watershed. All network and file work runs in QgsTask."""
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QDate, QLocale, QSignalBlocker, Qt, QTimer, QUrl, QSize
from qgis.PyQt.QtGui import QColor, QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QDoubleSpinBox,
    QFileDialog, QFrame, QHBoxLayout, QInputDialog, QMessageBox, QLabel, QLineEdit, QProgressBar,
    QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget, QMenu, QToolButton)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsProject,
                       QgsTask, QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsRubberBand

from . import (satellite_gibs, satellite_output, satellite_radar, satellite_rainfall,
               satellite_sentinel, satellite_ssm, satellite_stats, satellite_opera, satellite_euradclim)
from .satellite_area import boundaries, freeze_area
from .satellite_session import ARCHIVED
from .satellite_compare import SatelliteCompare
from .satellite_controls import COMPARISON_STYLE, BalanceCard, _box, _button, _label
from .satellite_interpretation import SatelliteInterpretation
from .satellite_burn_dialog import BurnReviewDialog
from .storage_layout import results_directory


_SOURCES = ((satellite_sentinel, satellite_ssm), (satellite_gibs, satellite_rainfall, satellite_radar),
            (satellite_radar, satellite_opera, satellite_euradclim))
_WEATHER = _SOURCES[1] + _SOURCES[2][1:]
_PRODUCTS = {item['id']: (provider, item) for modules in _SOURCES
             for provider in modules for item in provider.PRODUCTS}
_BASIN_PROJECT = '__hidrocaumax_basin_project__'


def _day(iso):
    text = date.fromisoformat(iso[:10]).strftime('%d/%m/%Y')
    return text if len(iso) == 10 else text + ' ' + iso[11:16] + ' UTC'


def _number(value, digits=1):
    return f'{round(value, digits) or 0.:.{digits}f}'.replace('.', ',')


def _surface(km2):
    if 0 < km2 < .01:
        return _number(km2 * 1e6, 2).rstrip('0').rstrip(',') + ' m²'
    return _number(km2, 4 if km2 < 1 else 2) + ' km²'


def _windows(first, last, radius, today):
    if last < first:
        raise ValueError('La fecha final debe ser igual o posterior a la inicial.')
    if radius is None:
        if first.daysTo(last) >= 366:
            raise ValueError('Para comparar años distintos activa «Buscar alrededor de cada fecha».')
        windows = [(first, last)]
    else:
        windows = [(d.addDays(-radius), min(today, d.addDays(radius))) for d in ((first,) if first == last else (first, last))]
    return [(lo.toString(Qt.ISODate), hi.toString(Qt.ISODate)) for lo, hi in windows]


class SatelliteTask(QgsTask):
    def __init__(self, mode, provider, params, callback, access=None):
        title = {'search': 'Fechas disponibles', 'download': 'Descargar imágenes',
                 'archive_save': 'Guardar consulta', 'archive_open': 'Abrir consulta',
                 'sequence': 'Preparar secuencia'}[mode]
        super().__init__('HidroCAUMAX · Satélite · ' + title, QgsTask.CanCancel)
        self.mode, self.provider, self.params, self.callback = mode, provider, params, callback
        self.error, self.result = '', None
        self.access = access or {}

    def run(self):
        try:
            if self.mode in ('archive_save', 'archive_open'):
                from .satellite_archive import save_archive, load_archive
                operation = save_archive if self.mode == 'archive_save' else load_archive
                self.result = operation(*self.params, cancelled=self.isCanceled, progress=self.setProgress)
            elif self.mode == 'search':
                key, bounds, windows, cloud = self.params
                groups = []
                for i, (start, end) in enumerate(windows):
                    if self.isCanceled():
                        return False
                    days = self.provider.search(key, bounds, start, end, cloud, self.isCanceled)
                    groups.append(sorted(days, key=lambda x: x['date']))
                    self.setProgress(100. * (i + 1) / len(windows))
                self.result = groups
            elif self.mode == 'sequence':
                from .satellite_sequence import download
                self.result = download(self.provider, *self.params, self.isCanceled,
                                       self.setProgress, **self.access)
            else:
                self.result = satellite_output.download(self.provider, *self.params,
                                                        self.isCanceled, self.setProgress, **self.access)
            return True
        except InterruptedError:
            self.error = 'Consulta cancelada.'
        except Exception as error:
            self.error = str(error) or 'No se pudo completar la consulta.'
        finally:
            self.access.clear()
        return False

    def finished(self, ok):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, ok)


def _combo():
    combo = QComboBox()
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(8)
    combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return combo


class SatelliteDialog(QDialog):
    def __init__(self, iface, *, preferred_id=None, cover_source=None, basin_source=None, area_source=None,
                 pick_boundary=None, cancel_boundary=None):
        super().__init__(iface.mainWindow())
        self.iface = iface
        self._cover_source = cover_source
        self._basin_source = basin_source
        self._area_source = area_source
        self._cancel_boundary = cancel_boundary
        self._basin_project = self._basin_layer = None
        self.project = QgsProject.instance()
        self._task = self._area = self._rubber = self._output = self._grid = None
        self._map_outline = None
        self._query_result = self._archive_layer = self._archive_area = None
        self._restoring = False
        self._dates = ([], [])
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(self._search)
        self._disposed = False
        self._burn_review = None
        self._satellite_path = None
        self.setWindowTitle('HidroCAUMAX · Satélite')
        self.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self.setObjectName('satelliteDialog')
        self.setStyleSheet(COMPARISON_STYLE)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName('satBody')
        scroll.setWidget(body)
        root.addWidget(scroll)
        form = QVBoxLayout(body)
        form.setSpacing(7)
        header = QHBoxLayout()
        label = QLabel('Satélite')
        label.setObjectName('satTitle')
        header.addWidget(label)
        self.pick_boundary = _button('Indicar con ratón (500x500m)', pick_boundary or (lambda: None))
        self.pick_boundary.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'seleccionar_mapa_mira.svg')))
        self.pick_boundary.setToolTip('Indica el punto de cierre en el mapa para delimitar una cuenca.')
        self.pick_boundary.setVisible(pick_boundary is not None)
        header.addWidget(self.pick_boundary)
        self.open_satellite = _button('Abrir proyecto', self._open_satellite, icon='folder')
        self.open_satellite.setToolTip('Abrir una cuenca (.hidrocuenca), imágenes (.hidrosatelite o .hidrosat) o una revisión.')
        header.addWidget(self.open_satellite)
        header.addStretch()
        self.show_area = QCheckBox('Ver buffer en el mapa')
        header.addWidget(self.show_area)
        form.addLayout(header)

        self.settings, g = _box()
        form.addWidget(self.settings)
        self.boundary = _combo()
        self.refresh = _button('', self.refresh_boundaries)
        self.refresh.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'satellite_products' /
                                       'refresh_basin_b.svg')))
        self.refresh.setIconSize(QSize(22, 22))
        self.refresh.setFixedWidth(34)
        self.refresh.setToolTip('Actualizar las divisorias de QGIS y las fechas disponibles')
        self.refresh.setAccessibleName(self.refresh.toolTip())
        self.buffer = QDoubleSpinBox()
        self.buffer.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        self.buffer.setDecimals(3)
        self.buffer.setRange(0, 50)
        self.buffer.setSingleStep(.1)
        self.buffer.setSuffix(' km')
        self.buffer.setValue(1.)
        self.buffer.setToolTip('Franja exterior de la divisoria. Usa 0 km para recortar solo la cuenca.')
        self.area_info = _label()
        self.area_info.setToolTip('La línea roja delimita la cuenca en el visor. El recorte incluye el buffer. '
                                  'Las estadísticas meteorológicas se calculan dentro de la divisoria.')
        g.addWidget(QLabel('Divisoria'), 0, 0)
        g.addWidget(self.boundary, 0, 1, 1, 4)
        g.addWidget(self.refresh, 0, 5)
        g.addWidget(QLabel('Buffer'), 0, 6)
        g.addWidget(self.buffer, 0, 7)
        g.addWidget(self.area_info, 1, 0, 1, 8)
        self.source = QComboBox()
        self.source.addItems(['Forestal', 'Meteorología', 'Lluvia radar'])
        self.product = _combo()
        self.product.setIconSize(QSize(18,18))
        self.resolution = QComboBox()
        self.resolution.setToolTip('El primer valor conserva el máximo detalle disponible. La malla de salida '
                                   'no aumenta la resolución real del sensor.')
        g.addWidget(QLabel('Ámbito'), 2, 0)
        g.addWidget(self.source, 2, 1)
        g.addWidget(self.product, 2, 2, 1, 4)
        g.addWidget(QLabel('Píxel'), 2, 6)
        g.addWidget(self.resolution, 2, 7)
        self.note = _label()
        self.legend = _button('Leyenda NASA ↗', self._legend)
        g.addWidget(self.note, 3, 0, 1, 7)
        g.addWidget(self.legend, 3, 7)
        g.setColumnStretch(3, 1)

        self.search_box, g = _box()
        form.addWidget(self.search_box)
        today = QDate.currentDate()
        self.first = QDateEdit(today)
        self.last = QDateEdit(today)
        for editor in (self.first, self.last):
            editor.setCalendarPopup(True)
            editor.setDisplayFormat('dd/MM/yyyy')
            editor.setDateRange(QDate(2000, 1, 1), today)
        self.cloud = QSpinBox()
        self.cloud.setRange(0, 100)
        self.cloud.setValue(40)
        self.cloud.setSuffix(' %')
        self.cloud.setToolTip('Filtra por el porcentaje de nubes en la tesela completa de Sentinel-2. '
                              'La nubosidad sobre la cuenca puede ser distinta.')
        self.cloud_label = QLabel('Nubes máx.')
        for col, widget in enumerate((QLabel('Desde (A)'), self.first, QLabel('Hasta (B)'), self.last,
                                      self.cloud_label, self.cloud)):
            g.addWidget(widget, 0, col)
        self.near = QCheckBox('Buscar alrededor de cada fecha')
        self.near.setChecked(True)
        self.near.setToolTip('Para comparar estaciones o años diferentes, busca dos ventanas independientes.')
        self.radius = QSpinBox()
        self.radius.setRange(0, 90)
        self.radius.setValue(10)
        self.radius.setPrefix('± ')
        self.radius.setSuffix(' días')
        self.radius.setEnabled(True)
        self.mask = QCheckBox('Excluir nubes y sombras')
        self.mask.setChecked(True)
        self.mask.setToolTip('Descarta los píxeles de nubes, cirros y sombras de nube según Sentinel-2. '
                             'La clasificación de incendios usa siempre su propia máscara.')
        options = QHBoxLayout()
        options.setSpacing(7)
        options.addWidget(self.near)
        options.addWidget(self.radius)
        options.addStretch()
        options.addWidget(self.mask)
        g.addLayout(options, 1, 0, 1, 6)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        # Size only the search fields, using the current QGIS theme and font.
        g.setContentsMargins(10, 7, 10, 7)
        g.setVerticalSpacing(4)
        for field in (self.first, self.last, self.cloud, self.radius):
            field.ensurePolished()
            height = max(field.minimumHeight(), field.sizeHint().height())
            # Keep the compact field height out of the popup's child widgets.
            field.setStyleSheet('QDateEdit {min-height: 0px;}' if isinstance(field, QDateEdit)
                                else 'QSpinBox {min-height: 0px;}')
            field.setFixedHeight(max(field.fontMetrics().height() + 4, int(height * .9 + .5)))
        for editor in (self.first, self.last):
            calendar = editor.calendarWidget()
            calendar.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
            calendar.setNavigationBarVisible(True)
            calendar.ensurePolished()
            # Reserve space for Qt's native month and year controls even when
            # the QGIS theme gives the navigation bar a zero minimum height.
            bar = calendar.findChild(QWidget, 'qt_calendar_navigationbar')
            if bar is not None:
                bar.setMinimumHeight(max(bar.sizeHint().height(), bar.fontMetrics().height() + 8))

        self.pair_box, g = _box()
        form.addWidget(self.pair_box)
        self.date_a, self.date_b = _combo(), _combo()
        self.pair = QCheckBox('Comparar')
        self.pair.setChecked(False)
        self.pair.setToolTip('Selecciona fechas Desde (A) y Hasta (B) distintas para comparar; desmarca para una sola imagen.')
        self.swap = _button('⇄', self._swap)
        self.swap.setToolTip('Intercambiar las fechas A y B')
        self.swap.setAccessibleName(self.swap.toolTip())
        for col, widget in enumerate((QLabel('Escenario A'), self.date_a, self.swap, QLabel('Escenario B'), self.date_b, self.pair)):
            g.addWidget(widget, 0, col)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(4, 1)
        self.folder = QLineEdit(str(results_directory('Satélite')))
        self.browse = _button('Elegir…', self._browse)
        self.load_map = QCheckBox('Cargar en QGIS')
        self.load_map.setChecked(False)
        self.load_map.setToolTip(
            'Al cargar las nuevas fechas se retiran de QGIS los grupos anteriores del mismo producto '
            'y se borran sus archivos de descarga. Se conservan las exportaciones y los archivos en uso.')
        path_layout = QHBoxLayout()
        path_layout.setSpacing(7)
        path_layout.addWidget(QLabel('Carpeta'))
        path_layout.addWidget(self.folder, 1)
        path_layout.addWidget(self.browse)
        path_layout.addWidget(self.load_map)
        g.addLayout(path_layout, 1, 0, 1, 6)

        controls = QHBoxLayout()
        self.save = _button('Descargar y comparar', self._download, 'satSave', 'download')
        self.save_satellite = _button('Guardar satélite', self._save_satellite)
        self.save_satellite.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'guardar_consulta_modelo3.svg')))
        self.save_satellite.setToolTip('Guardar imágenes, fechas, resultados y reclasificación en un único .hidrosatelite.')
        self.save_satellite.setEnabled(False)
        self.burn_review = _button('Clasificar imágenes', self._review_burn, icon='fire')
        self.burn_review.hide()
        self.expand_view = QCheckBox('Ampliar visor')
        self.expand_view.setToolTip('Ocultar los controles de búsqueda para dar más espacio al mapa.')
        self.expand_view.hide()
        for card in (self.settings, self.search_box, self.pair_box):
            self.expand_view.toggled.connect(card.setHidden)
        self.cancel = _button('Cancelar', self._cancel)
        self.progress = QProgressBar()
        self.progress.setMaximumHeight(17)
        self.progress.setVisible(False)
        self.cancel.hide()
        controls.setSpacing(5)
        for action in (self.save, self.save_satellite, self.open_satellite):
            action.setIconSize(QSize(16, 16))
        controls.addWidget(self.save)
        controls.addWidget(self.save_satellite)
        controls.addWidget(self.burn_review)
        controls.addWidget(self.expand_view)
        self.radar_timeline = _button('Línea temporal', lambda: self._sequence(radar_timeline=True))
        self.radar_timeline.setToolTip('Consulta los intervalos con lluvia, sin detección y sin datos sobre la cuenca.')
        controls.addWidget(self.radar_timeline)
        self.sequence = QToolButton(self)
        self.sequence.setText('Secuencia')
        self.sequence.setPopupMode(QToolButton.InstantPopup)
        sequence_menu = QMenu(self.sequence)
        self.make_sequence = sequence_menu.addAction('Preparar con las fechas disponibles', self._sequence)
        sequence_menu.addAction('Abrir secuencia guardada…', self._open_sequence)
        self.sequence.setMenu(sequence_menu)
        controls.addWidget(self.sequence)
        controls.addStretch()
        form.addLayout(controls)
        details = QHBoxLayout()
        details.addWidget(self.progress, 1)
        details.addWidget(self.cancel)
        details.addStretch()
        form.addLayout(details)
        self.status = _label()
        self.status.setObjectName('satInfo')
        self.status.setToolTip('Cobertura calculada sobre los píxeles de salida utilizables en la zona elegida.')
        form.addWidget(self.status)
        self.balance = BalanceCard(body, self._export, default=satellite_output.DEFAULT_TOLERANCE, maximum=2.)
        self.zone, self.tolerance = self.balance.zone, self.balance.tolerance
        self.emphasize, self.export = self.balance.emphasize, self.balance.export
        self.balance_labels = self.balance.balance_labels
        self._zones, self._values, self._emphasis = {}, {}, {}
        self.zone.currentIndexChanged.connect(self._display_zone)
        self.emphasize.toggled.connect(self._display_zone)
        self.tolerance.valueChanged.connect(self._classify)
        form.addWidget(self.balance)
        self.balance.hide()
        self.interpretation = SatelliteInterpretation()
        self.compare = SatelliteCompare(sidebar=self.interpretation)
        form.addWidget(self.compare, 1)
        self.credit = _label()
        self.credit.setAlignment(Qt.AlignLeft)
        self.credit.setTextFormat(Qt.RichText)
        self.credit.hide()
        form.addWidget(self.credit)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.product.currentIndexChanged.connect(self._product_changed)
        self.boundary.currentIndexChanged.connect(self._area_changed)
        self.buffer.valueChanged.connect(self._area_changed)
        self.resolution.currentIndexChanged.connect(self._update_grid)
        self.show_area.toggled.connect(self._draw_area)
        self.near.toggled.connect(self.radius.setEnabled)
        for signal in (self.first.dateChanged, self.last.dateChanged, self.cloud.valueChanged,
                       self.radius.valueChanged, self.near.toggled, self.mask.toggled):
            signal.connect(self._reset_dates)
        for signal in (self.pair.toggled, self.date_a.currentIndexChanged, self.date_b.currentIndexChanged):
            signal.connect(self._selection)
        self._source_changed()
        self.refresh_boundaries(preferred_id=preferred_id)
        self.project.layersWillBeRemoved.connect(self._removed)
        self.project.cleared.connect(self._cleared)
        screen = self.screen() if hasattr(self, 'screen') else QgsApplication.primaryScreen()
        rect = screen.availableGeometry()
        self.resize(min(890, rect.width() - 24), min(805, rect.height() - 60))

    def _provider(self):
        return _PRODUCTS[self.product.currentData()][0]

    def _product(self):
        return _PRODUCTS[self.product.currentData()][1]

    def _source_changed(self, *_):
        with QSignalBlocker(self.product):
            self.product.clear()
            source_index = self.source.currentIndex()
            self.radar_timeline.setVisible(source_index == 2)
            model = 'a' if source_index == 0 else 'c'
            self.product.setIconSize(QSize(130, 23) if source_index == 2 else QSize(18, 18))
            for provider in _SOURCES[source_index]:
                for item in provider.PRODUCTS:
                    icon = Path(__file__).parent / 'assets' / 'satellite_products' / f"{item['id']}_{model}.svg"
                    metres = item['resolution']
                    label = f"{item['label']} · {metres}×{metres}m"
                    if source_index == 2:
                        from .satellite_radar_icons import product_icon
                        if provider is satellite_radar:
                            unit, cadence = {'aemet_ppi': ('dBZ', 'cada 10 min'),
                                             'aemet_rn1': ('mm', 'acumulado 1 h'),
                                             'aemet_rnn': ('mm', 'acumulado 6 h')}[item['id']]
                            logo, mesh = 'aemet', '0,005°'
                        else:
                            unit, cadence = item['unit'], item['cadence']
                            logo, mesh = item['radar_institution'], '2×2 km'
                        self.product.addItem(product_icon(logo, unit),
                                             f"{item['label'].removesuffix(' · ' + unit)} · {mesh} · {cadence} · {unit}",
                                             item['id'])
                    else:
                        self.product.addItem(QIcon(str(icon)) if icon.is_file() else QIcon(), label, item['id'])
            # Keep the suffix visible in a narrow dialog without widening the form.
            popup = self.product.view()
            popup.setMinimumWidth(popup.sizeHintForColumn(0) + 2 * popup.frameWidth())
        self._product_changed()

    def _product_changed(self, *_):
        product = self._product()
        self.note.setText(product['note'])
        self.product.setToolTip(self.product.currentText() + '\nTamaño de píxel de partida. '
                                'El detalle real depende del sensor y del producto.')
        provider = self._provider()
        for widget in (self.cloud_label, self.cloud, self.mask):
            widget.setVisible(provider is satellite_sentinel)
        self.legend.setText({satellite_rainfall: 'H40B ↗', satellite_radar: 'AEMET ↗',
                             satellite_ssm: 'Acceso ↗', satellite_opera: 'OPERA ↗',
                             satellite_euradclim: 'Descargar en CDS ↗'}.get(provider, 'Leyenda NASA ↗'))
        self.legend.setVisible(bool(product.get('legend')) or provider is satellite_ssm)
        with QSignalBlocker(self.resolution):
            self.resolution.clear()
            for multiple in (1, 2, 4, 8, 16):
                size = product['resolution'] * multiple
                self.resolution.addItem(f'{size} m', size)
        self._update_grid()

    def _legend(self, *_):
        link = satellite_ssm.TOKEN_URL if self._provider() is satellite_ssm else self._product().get('legend')
        if link:
            QDesktopServices.openUrl(QUrl(link))

    def refresh_boundaries(self, *clicked, preferred_id=None):
        if self._disposed or (self._task is not None and self._task.mode != 'search'):
            return
        if getattr(self._burn_review, '_satellite_owner', None) is self:
            return
        selected_id = preferred_id or self.boundary.currentData()
        getter = getattr(self.iface, 'activeLayer', None)
        layers = [layer for layer in boundaries(self.project, getter() if callable(getter) else None)
                  if layer.featureCount() != 0]
        archived = self.boundary.findData(ARCHIVED)
        with QSignalBlocker(self.boundary):
            name = self.boundary.itemText(archived) if archived >= 0 else ''
            self.boundary.clear()
            if self._archive_area is not None and name:
                self.boundary.addItem(name, ARCHIVED)
            if self._basin_project is not None:
                self.boundary.addItem(self._basin_layer.name(), _BASIN_PROJECT)
            for layer in layers:
                self.boundary.addItem(layer.name(), layer.id())
            if not self.boundary.count():
                self.boundary.addItem('No hay divisorias cargadas', None)
            elif selected_id and self.boundary.findData(selected_id) >= 0:
                self.boundary.setCurrentIndex(self.boundary.findData(selected_id))
        previous = self._area
        self._area_changed()
        if self.boundary.currentData() == ARCHIVED and self._query_result is not None:
            return
        if self._area is not None and previous == self._area and (not self._dates[0] or clicked):
            self._reset_dates()

    def _area_changed(self, *_):
        area, message = None, ''
        if self.boundary.currentData():
            try:
                area = self._read_area()
            except (ValueError, RuntimeError) as error:
                message = str(error)
        if self._area != area or area is None:
            self._area = area
            self._update_grid()
            self._draw_area()
        if message:
            self.status.setText(message)

    def _read_area(self):
        if self.boundary.currentData() == _BASIN_PROJECT:
            return freeze_area(self._basin_layer, round(1000 * self.buffer.value()), self.project)
        if self.boundary.currentData() == ARCHIVED:
            distance = round(1000 * self.buffer.value())
            if distance == self._archive_area.buffer_m:
                return self._archive_area
            return freeze_area(self._archive_layer, distance, self.project)
        return freeze_area(self.project.mapLayer(self.boundary.currentData()),
                           round(1000 * self.buffer.value()), self.project)

    def _update_grid(self, *_):
        self._grid = None
        if self._area is None:
            self.area_info.setText('Pica un punto de cierre en el mapa o abre un proyecto de cuenca o de satélite.')
        else:
            area = self._area
            try:
                self._grid = area.grid(self.resolution.currentData())
                self.area_info.setText(
                    f'Cuenca {_surface(area.basin_km2)}   ·   Con buffer {_surface(area.total_km2)}'
                    f"   ·   Malla {self._grid['width']} × {self._grid['height']} píxeles")
            except ValueError as error:
                self.area_info.setText(str(error))
        self.show_area.setEnabled(self._area is not None)
        self._reset_dates()

    @staticmethod
    def _remove_band(rubber):
        if rubber is not None and not sip.isdeleted(rubber):
            rubber.hide()
            if rubber.scene():
                rubber.scene().removeItem(rubber)
            sip.delete(rubber)

    def _map_band(self, polygon, *, buffer=False):
        canvas = self.iface.mapCanvas()
        if not isinstance(canvas, QgsMapCanvas):
            return
        geom = QgsGeometry()
        geom.fromWkb(polygon)
        rubber = QgsRubberBand(canvas, QgsWkbTypes.PolygonGeometry)
        rubber.setStrokeColor(QColor('#067c70' if buffer else '#bd1535'))
        rubber.setFillColor(QColor(0, 139, 119, 20) if buffer else QColor(Qt.transparent))
        rubber.setWidth(2)
        if buffer:
            rubber.setLineStyle(Qt.DashLine)
        rubber.setToGeometry(geom, QgsCoordinateReferenceSystem.fromWkt(self._area.wkt))
        rubber.show()
        return rubber

    def _draw_area(self, *_):
        self._remove_band(self._rubber)
        self._rubber = None
        if self.show_area.isChecked() and self._area is not None:
            self._rubber = self._map_band(self._area.polygon, buffer=True)

    def _clear_view(self):
        self._remove_band(self._map_outline)
        self._map_outline = None
        self.compare.clear()
        self.credit.hide()
        self.interpretation.clear(self.product.currentData())
        self.expand_view.setChecked(False)
        self.expand_view.hide()
        self.balance.hide()
        self._zones, self._values, self._emphasis = {}, {}, {}
        self.zone.clear()
        self._output = None
        self._satellite_path = None
        self._query_result = self._saved_review_state = None
        self.save_satellite.setEnabled(False)
        self.burn_review.hide()
        self._burn_result = None

    def _reset_dates(self, *_):
        if self._restoring:
            return
        # Drop the old callback immediately, including when a network request
        # is still finishing. Only the last settled combination can fill A/B.
        self._search_timer.stop()
        if self._disposed:
            return
        if self._task is not None and self._task.mode == 'search':
            self._detach_task()
        self._dates = ([], [])
        for combo in (self.date_a, self.date_b):
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem('Sin fechas', None)
        self._selection()
        if not self._grid:
            self.status.setText(self.area_info.text() if self._area else
                                'Selecciona la divisoria de una cuenca para comenzar.')
            return
        self.status.setText('Actualizando las fechas disponibles…')
        self._search_timer.start()

    def _selection(self, *_):
        self._clear_view()
        has_a, has_b = (bool(days) for days in self._dates)
        same_day = self.first.date() == self.last.date()
        if same_day and self.pair.isChecked():
            with QSignalBlocker(self.pair):
                self.pair.setChecked(False)
        pair = self.pair.isChecked()
        self.date_a.setEnabled(has_a)
        self.date_b.setEnabled(has_b and pair)
        self.pair.setEnabled(has_a and has_b and not same_day)
        self.swap.setEnabled(has_a and has_b and pair)
        self.make_sequence.setEnabled(len({s['date'] for group in self._dates for s in group}) >= 3)
        self.radar_timeline.setEnabled(self._grid is not None and (has_a or has_b))
        if self._provider() is satellite_euradclim:
            self.save.setText('Importar y comparar' if pair else 'Importar ráster CDS')
        else:
            self.save.setText('Descargar y comparar' if pair else 'Descargar imagen')
        distinct = self.date_a.currentData() != self.date_b.currentData()
        self.save.setEnabled(self._grid is not None and has_a and (not pair or (has_b and distinct)))
        for combo in (self.date_a, self.date_b):
            combo.setToolTip(combo.currentData(Qt.ToolTipRole) or combo.currentText())
        if has_a:
            if pair and not distinct:
                self.status.setText('Elige dos fechas diferentes o desmarca «Comparar».')
            else:
                counts = (f'{len(self._dates[0])} para Escenario A' if not has_b else
                          str(len(self._dates[0])) if self._dates[0] is self._dates[1] else
                          f'{len(self._dates[0])} para Escenario A y {len(self._dates[1])} para Escenario B')
                text = 'Fechas disponibles en el catálogo · ' + counts + '. '
                if self._provider() is satellite_euradclim:
                    text = 'Horas UTC del catálogo CDS. Selecciona la fecha del archivo que vas a importar.'
                elif self._provider() in (satellite_radar, satellite_rainfall, satellite_opera):
                    latest = max(days[-1]['date'] for days in self._dates if days)
                    text += 'Última disponible en la consulta · ' + _day(latest)
                    if self._provider() is satellite_radar:
                        text += ' · ' + self._dates[0][0]['detail']
                elif self._provider() in (satellite_gibs, satellite_ssm):
                    text += 'La cobertura local de cada día se comprueba al descargar.'
                else:
                    text += 'La nubosidad indicada corresponde a la tesela completa.'
                self.status.setText(text)

    def _swap(self, *_):
        a, b = self.date_a.currentIndex(), self.date_b.currentIndex()
        self._dates = self._dates[::-1]
        self._fill_dates(b, a)

    def _fill_dates(self, a, b):
        for combo, days, index in zip((self.date_a, self.date_b), self._dates, (a, b)):
            with QSignalBlocker(combo):
                combo.clear()
                for scene in days:
                    info = scene.get('detail', '') if self._provider() is satellite_sentinel else ''
                    day = _day(scene['date'])
                    short = info.split(' · ')[0] if info else ''
                    combo.addItem(day + (' · ' + short if short else ''), scene['date'])
                    combo.setItemData(combo.count() - 1, day + ' · ' + scene.get('detail', ''), Qt.ToolTipRole)
                if not days:
                    combo.addItem('Sin fechas', None)
                combo.setCurrentIndex(index if days else 0)
        self._selection()

    def _search(self):
        if self._disposed or self._task is not None:
            return
        self._area_changed()
        self._search_timer.stop()
        if not self._grid:
            return
        try:
            windows = _windows(self.first.date(), self.last.date(),
                               self.radius.value() if self.near.isChecked() else None, QDate.currentDate())
        except ValueError as error:
            self.status.setText(str(error))
            return
        self._start('search', (self._product()['id'], self._area.bounds, windows, self.cloud.value()))

    def _show_dates(self, groups):
        self._search_timer.stop()
        if not groups[0] and not groups[-1]:
            self.status.setText('No se encontraron imágenes. Amplía el intervalo o revisa los filtros.')
            return
        first, second = groups[0], groups[-1]
        if self.first.date() == self.last.date():
            # A single requested day is a single scenario even if search finds many scenes.
            self._dates = first, []
            with QSignalBlocker(self.pair):
                self.pair.setChecked(False)
            target = self.first.date()
            a = min(range(len(first)), key=lambda i: (abs(target.daysTo(
                QDate.fromString(first[i]['date'][:10], Qt.ISODate))), -i))
            self._fill_dates(a, 0)
            return
        if not first:
            first, second = second, []
        self._dates = first, second
        pair = bool(second and first[0]['date'] != second[-1]['date'])
        with QSignalBlocker(self.pair):
            self.pair.setChecked(pair)
        a, b = 0, len(second) - 1
        if len(groups) == 1 and self._provider() in (satellite_radar, satellite_rainfall, satellite_opera):
            a = max(0, b - 1)
        if len(groups) == 2 and pair:
            # Choose the closest actual acquisition in each independent window.
            def closest(days, target, exclude=''):
                candidates = [i for i, d in enumerate(days) if d['date'] != exclude]
                return min(candidates, key=lambda i: abs(target.daysTo(
                    QDate.fromString(days[i]['date'][:10], Qt.ISODate)))) if candidates else None
            a = closest(first, self.first.date())
            b = closest(second, self.last.date(), first[a]['date'])
            if b is None:
                a, b = 0, len(second) - 1
        self._fill_dates(a, b)
        if not pair:
            self.status.setText('Solo hay imágenes para una fecha o ventana. Puedes descargar una imagen o ampliar la búsqueda.')

    def _browse(self, *_):
        selected = QFileDialog.getExistingDirectory(self, 'Guardar las imágenes de satélite', self.folder.text())
        if selected:
            self.folder.setText(selected)

    def _save_satellite(self, *_, review=None):
        # A separate review window can be active while the main form is disabled.
        # Only the query and its own archive task determine whether it can be saved.
        if self._disposed:
            return
        parent = review if review is not None else self
        result = self._query_result
        if self._task is not None:
            QMessageBox.information(parent, 'Guardar satélite',
                                    'Espera a que termine la operación de Satélite en curso.')
            return
        if result is None or (review is not None and review is not self._burn_review):
            QMessageBox.warning(parent, 'Guardar satélite',
                                'No hay una consulta de Satélite activa para esta revisión.')
            return
        from .satellite_session import capture
        suggested = Path(self.folder.text()) / ('Satelite_' + self.product.currentData() +
                    '_' + self.first.date().toString('yyyyMMdd') + '.hidrosatelite')
        if getattr(self, '_satellite_path', None):
            suggested = self._satellite_path.with_suffix('.hidrosatelite')
        path, _ = QFileDialog.getSaveFileName(parent, 'Guardar satélite', str(suggested),
                                               'Satélite y reclasificación (*.hidrosatelite)',
                                               options=QFileDialog.DontConfirmOverwrite)
        if not path or self._disposed or (review is not None and sip.isdeleted(review)):
            return
        target = Path(path if path.lower().endswith(('.hidrosatelite', '.hidrosat')) else path + '.hidrosatelite')
        if target.exists() and QMessageBox.question(parent, 'Guardar satélite',
                f'¿Reemplazar «{target.name}»?', QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        # Native file and overwrite dialogs run a nested event loop.
        if (self._disposed or self._task is not None or result is not self._query_result
                or (review is not None and (sip.isdeleted(review) or review is not self._burn_review))):
            if not self._disposed:
                QMessageBox.warning(self, 'Guardar satélite',
                                    'La consulta cambió al elegir el archivo. No se ha sobrescrito.')
            return
        try:
            state = capture(self)
        except (ValueError, RuntimeError, OSError) as exc:
            QMessageBox.warning(parent, 'Guardar satélite', str(exc))
            return
        self._start('archive_save', (target, result, state))
        return self._task

    def _open_satellite(self, *_):
        if self._disposed or (self._task is not None and self._task.mode != 'search'):
            return
        if self._cancel_boundary:
            self._cancel_boundary()
        pending = self._search_timer.isActive()
        self._search_timer.stop()
        path, _ = QFileDialog.getOpenFileName(
            self, 'Abrir proyecto de Satélite o de cuenca', self.folder.text(),
            'Proyectos HidroCAUMAX (*.hidrocuenca *.hidrosatelite *.hidrosatélite *.hidrosat);;'
            'Cuenca (*.hidrocuenca);;Satélite (*.hidrosatelite *.hidrosatélite *.hidrosat);;'
            'Revisión anterior (*.zip revision.json)')
        if not path or self._disposed:
            if pending and not self._disposed:
                self._search_timer.start()
            return
        if self._burn_review is not None and not sip.isdeleted(self._burn_review):
            self._burn_review.reject()
            if self._burn_review is not None:
                if self._task is not None and getattr(self._task, 'close_editor', False):
                    self._task.open_after_save = path
                elif pending and self._task is None:
                    self._search_timer.start()
                return
        self._open_selected(path, pending)

    def _open_selected(self, path, pending=False):
        if Path(path).suffix.lower() == '.hidrocuenca':
            self._open_basin_project(Path(path), pending)
            return
        if Path(path).suffix.lower() in ('.zip', '.json'):
            self._open_burn_review(path)
            if pending:
                self._search_timer.start()
            return
        self._search_timer.stop()
        self._detach_task()
        parent = Path(self.folder.text().strip()).expanduser()
        if not parent.is_absolute() or not parent.is_dir():
            parent = results_directory('Satélite')
        self._start('archive_open', (Path(path), parent))

    def _open_basin_project(self, path, pending):
        """Validate a private copy before replacing the current satellite query."""
        from .basin_hydrology import basin_fingerprint
        from .satellite_basin_link import read_basin_project
        from .satellite_session import frozen_layer
        QgsApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            project = read_basin_project(path)
            analysis = project.analysis
            layer = frozen_layer(SimpleNamespace(
                basin_polygon=analysis.geometry_wkb, wkt=analysis.crs_wkt,
                boundary=getattr(project, 'free_key', None) or basin_fingerprint(analysis)))
            layer.setName(f'{path.stem} · MDT {analysis.cell_width:g} m')
            area = freeze_area(layer, round(1000 * self.buffer.value()), self.project)
        except (ValueError, RuntimeError, OSError, TypeError, KeyError) as error:
            self.status.setText('No se pudo abrir la cuenca. ' + str(error))
            if pending:
                self._search_timer.start()
            return
        finally:
            QgsApplication.restoreOverrideCursor()
        self._detach_task()
        self._basin_project, self._basin_layer = project, layer
        with QSignalBlocker(self.boundary):
            old = self.boundary.findData(_BASIN_PROJECT)
            if old >= 0:
                self.boundary.removeItem(old)
            if self.boundary.count() == 1 and self.boundary.currentData() is None:
                self.boundary.clear()
            self.boundary.insertItem(0, layer.name(), _BASIN_PROJECT)
            self.boundary.setCurrentIndex(0)
        self._area = area
        self._update_grid()
        self._draw_area()

    def _download(self, *_):
        if self._task is not None or not self.save.isEnabled():
            return
        old = self._area
        self._area_changed()
        if old != self._area or not self._grid:
            self.status.setText('La divisoria ha cambiado. Actualizando las fechas disponibles…')
            return
        folder = Path(self.folder.text().strip()).expanduser()
        if not folder.is_absolute() or (folder.exists() and not folder.is_dir()):
            self.status.setText('Elige una carpeta de salida válida.')
            return
        scenes = [self._dates[0][self.date_a.currentIndex()]]
        if self.pair.isChecked():
            scenes.append(self._dates[1][self.date_b.currentIndex()])
        self._start_images('download', scenes, folder, old)

    def _start_images(self, mode, scenes, folder, area, *, radar_timeline=False):
        access = {}
        if self._provider() is satellite_euradclim:
            paths = []
            for scene in scenes:
                path, _ = QFileDialog.getOpenFileName(self, 'EURADCLIM · Archivo para ' + scene['date'],
                                                       '', 'Lluvia (*.h5 *.hdf5 *.tif *.tiff)')
                if not path or self._disposed or self._task is not None or self._area != area:
                    return
                paths.append(path)
            access = {'local_files': paths}
        elif self._provider() is satellite_ssm and not satellite_ssm.available_credentials():
            access = self._choose_ssm_access(scenes)
            if not access or self._disposed or self._task is not None or self._area != area:
                return
        if radar_timeline:
            access['radar_timeline'] = True
        self._start(mode, (self._product(), scenes, area, self._grid, folder,
                           self.mask.isChecked() and self._provider() is satellite_sentinel), access)

    def _sequence(self, *, radar_timeline=False):
        if self._task is not None or not self._grid:
            return
        from .satellite_sequence import choose
        area = self._area
        self._area_changed()
        if area != self._area or not self._grid:
            return
        folder = Path(self.folder.text().strip()).expanduser()
        if not folder.is_absolute() or (folder.exists() and not folder.is_dir()):
            self.status.setText('Elige una carpeta de salida válida.')
            return
        dates = {s['date']: s for group in self._dates for s in group}
        product = self.product.currentData()
        scenes = choose(self, [dates[day] for day in sorted(dates)], radar_timeline=radar_timeline)
        if scenes and not self._disposed and self._task is None and self._area == area and product == self.product.currentData():
            self._start_images('sequence', scenes, folder, area, radar_timeline=radar_timeline)

    def _open_sequence(self):
        file, _ = QFileDialog.getOpenFileName(self, 'Abrir secuencia de Satélite', self.folder.text(),
                                             'Secuencia (secuencia.json)')
        if file:
            try:
                self._show_sequence(file)
            except (ValueError, KeyError, TypeError, OSError) as error:
                self.status.setText(str(error))

    def _show_sequence(self, file, outline=()):
        from .satellite_sequence import SequenceDialog
        player = SequenceDialog(file, self, outline)
        player.show()

    def _choose_ssm_access(self, scenes):
        box = QMessageBox(self)
        box.setWindowTitle('Humedad superficial del suelo · Copernicus')
        box.setText('Usa un token temporal de Copernicus Data Space o selecciona los GeoTIFF originales.')
        box.setInformativeText('La cuenta es gratuita. El token solo se usa para esta descarga.\n\n' +
                               '\n'.join(scene['filename'] for scene in scenes))
        token = box.addButton('Token temporal', QMessageBox.AcceptRole)
        files = box.addButton('GeoTIFF locales', QMessageBox.ActionRole)
        portal = box.addButton('Portal Copernicus', QMessageBox.HelpRole)
        box.addButton(QMessageBox.Cancel)
        box.exec_()
        if box.clickedButton() is token:
            value, ok = QInputDialog.getText(self, 'Copernicus Data Space', 'Token de acceso temporal',
                                              QLineEdit.Password)
            if ok and value.strip():
                return dict(token=value.strip())
        elif box.clickedButton() is files:
            paths = []
            for scene in scenes:
                path, _ = QFileDialog.getOpenFileName(self, 'Selecciona ' + scene['filename'],
                                                      '', 'SSM (*.tif *.tiff)')
                if not path:
                    return
                paths.append(path)
            return dict(local_files=paths)
        elif box.clickedButton() is portal:
            QDesktopServices.openUrl(QUrl(satellite_ssm.BROWSER_URL))

    def _busy(self, busy, *, searching=False):
        view = self._burn_review
        editing = view is not None and not sip.isdeleted(view) and getattr(view, '_satellite_owner', None) is self
        if editing:
            for button in view.review_buttons[1:]:
                button.setEnabled(not busy)
        for card in (self.settings, self.search_box):
            card.setEnabled(not editing and (not busy or searching))
        self.pair_box.setEnabled(not editing and not busy)
        self.sequence.setEnabled(not editing and not busy)
        self.radar_timeline.setEnabled(not editing and not busy and self._grid is not None and any(self._dates))
        self.save.setEnabled(not editing and not busy and bool(self._dates[0]) and self._grid is not None and
                             (not self.pair.isChecked() or (bool(self._dates[1]) and
                              self.date_a.currentData() != self.date_b.currentData())))
        self.open_satellite.setEnabled(not busy or searching)
        self.pick_boundary.setEnabled(not editing and (not busy or searching))
        self.save_satellite.setEnabled(not busy and self._query_result is not None)
        self.cancel.setVisible(busy)
        self.cancel.setEnabled(busy)
        self.progress.setVisible(busy)

    def _start(self, mode, params, access=None):
        if mode in ('search', 'download', 'sequence'):
            self._clear_view()
        self._busy(True, searching=mode == 'search')
        self.progress.setRange(0, 0 if mode == 'search' else 100)
        self.progress.setValue(0)
        self.status.setText({'search': 'Buscando fechas disponibles…',
                             'download': 'Descargando y recortando las imágenes en la misma malla…',
                             'sequence': ('Preparando la línea temporal del radar…' if (access or {}).get('radar_timeline')
                                          else 'Preparando las imágenes y las medias de la cuenca…'),
                             'archive_open': 'Abriendo consulta de satélite…',
                             'archive_save': 'Guardando consulta de satélite…'}[mode])
        task = self._task = SatelliteTask(mode, self._provider(), params, self._finished, access)
        task.progressChanged.connect(self._progress)
        if not QgsApplication.taskManager().addTask(task):
            self._task = None
            self._busy(False)
            self.status.setText('QGIS no pudo iniciar la tarea. Inténtalo de nuevo.')

    def _progress(self, value):
        if self._task is not None and self.sender() is self._task and self.progress.maximum():
            self.progress.setValue(int(value))

    def _cancel(self, *_):
        if self._task is not None and not sip.isdeleted(self._task):
            self._task.cancel()
            self.cancel.setEnabled(False)
            self.status.setText('Cancelando la consulta…')

    def _finished(self, task, ok):
        if self._disposed or sip.isdeleted(self) or task is not self._task:
            return
        self._task = None
        self._busy(False)
        if not ok or task.isCanceled():
            message = 'Consulta cancelada.' if task.isCanceled() else task.error[:450]
            if task.mode == 'search':
                message += ' Pulsa Actualizar divisoria para reintentar.'
            self.status.setText(message)
            if task.mode == 'archive_save' and self._burn_review is not None:
                self._burn_review.setWindowTitle('Reclasificación · No se pudo guardar · ' + message)
            return
        try:
            if task.mode == 'archive_save':
                from .satellite_review_state import archive_saved
                self._satellite_path = Path(task.result)
                archive_saved(self, task.params[1], task.params[2].get('review'))
                self.status.setText('Satélite guardado en ' + str(task.result))
                view = self._burn_review
                if view is not None and getattr(task, 'close_editor', False) and not view.has_unsaved_changes():
                    view.reject()
                    if self._burn_review is None and getattr(task, 'open_after_save', None):
                        self._open_selected(task.open_after_save)
                return
            if task.mode == 'archive_open':
                from .satellite_session import restore
                result, state = task.result
                restore(self, result, state, _PRODUCTS, _SOURCES)
                self._satellite_path = Path(task.params[0])
                if self._burn_review is not None:
                    self._burn_review.setWindowTitle('HidroCAUMAX · Reclasificación · ' + self._satellite_path.name)
                if state.get('review'):
                    self.status.setText('Reclasificación recuperada · ' + self._satellite_path.name)
                return
            if task.mode == 'sequence':
                _, _, area, grid, *_ = task.params
                self._show_sequence(task.result, area.outline(grid))
                self._offer_folder(Path(task.result).parent)
                self.status.setText('Secuencia guardada. Consulta las observaciones en Medias_cuenca.csv.')
                return
            if self._area != self._read_area():
                self._area_changed()
                self.status.setText('La divisoria cambió durante la consulta. Actualizando las fechas…')
                if task.mode == 'download':
                    self._offer_folder(task.result['folder'])
                return
            if task.mode == 'search':
                self._show_dates(task.result)
            else:
                self._show_images(task.result)
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as error:
            self.status.setText('No se pudo mostrar el resultado. ' + str(error))

    def _offer_folder(self, path):
        self._output = path
        self.folder.setToolTip('Archivos de esta consulta · ' + str(path))

    def _show_images(self, result, *, saved_view=None):
        self._saved_review_state = None
        self._offer_folder(result['folder'])
        fire_ready = result.get('fire_classification') is not None
        fire_info = result.get('fire')
        self.burn_review.setVisible(fire_info is not None)
        self.burn_review.setEnabled(fire_ready)
        self._burn_result = result if fire_ready else None
        self.burn_review.setToolTip("Propuesta automática lista para revisar" if fire_ready else
                                    "; ".join(e["reason"] for e in (fire_info or {}).get("errors", [])))
        previews = result['previews']
        days = [_day(row['day']) for row in result['rows'] if row['label'] in ('A', 'B')]
        self.expand_view.show()
        scale = {}
        product = result['product']
        key = product['id']
        from html import escape
        credit = escape(product.get('credit', ''))
        if key.startswith('aemet_'):
            from .satellite_palettes import RADAR_PPI, RADAR_RAIN
            classes = RADAR_PPI if key == 'aemet_ppi' else RADAR_RAIN
            unit = 'dBZ' if key == 'aemet_ppi' else 'mm'
            credit += ' · ' + escape(result['rows'][0].get('scene', '').split(' · ')[0])
            credit += f' · Umbrales en {unit} · Gris claro sin señal representada<br>'
            credit += ' &nbsp; '.join(f'<span style="color:#{color}">■</span>&nbsp;' +
                                     str(limit).replace('.', ',') for limit, color in classes)
        self.credit.setText(credit)
        self.credit.setVisible(bool(credit))
        if product['kind'] in ('index', 'rate', 'soil'):
            scale = dict(ramp=satellite_output.palette(key), difference_ramp=satellite_output.palette(key, True),
                         units=product.get('unit') or {'s1_ssm': 'SSM (%)', 'h40b': 'mm/h'}.get(key, key.split('_')[-1].upper()))
        from .satellite_difference import label as difference_label
        scale['difference_label'] = difference_label(result['stats'], 'B − A')
        self.compare.set_images(previews[0], previews[1] if len(days) > 1 else None,
                                days[0], days[1] if len(days) > 1 else '',
                                previews[2] if len(previews) > 2 else None,
                                outline=self._area.outline(result['grid']), **scale)
        stats = result['stats']
        pair = len(days) == 2
        parts = [f"{len(result['rows'])} GeoTIFF" if pair else 'GeoTIFF guardado']
        if result.get('fire') is not None:
            parts.append('Clasificación de incendio disponible' if fire_ready else
                         'Clasificación de incendio no disponible (consulta el motivo en el botón)')
        if self.load_map.isChecked():
            try:
                if saved_view is None:
                    satellite_output.publish(result, self.project)
                else:
                    satellite_output.publish(result, self.project, replace_previous=False)
                parts.append('En QGIS')
                # Imported or hidden outlines may lie below the raster group.
                # Keep the project layers and their visibility untouched.
                self._map_outline = self._map_band(self._area.basin_polygon)
                if result.get('replaced'):
                    parts.append('Fechas anteriores sustituidas')
                if result.get('cleanup_warning'):
                    parts.append('Limpieza incompleta. ' + result['cleanup_warning'])
            except Exception as error:
                parts.append('QGIS no pudo cargar las capas. ' + str(error))
        self._outcome = '  ·  '.join(parts)
        cover = None
        if saved_view is None:
            if self.boundary.currentData() == _BASIN_PROJECT:
                cover = self._basin_project.clc
            elif self._cover_source:
                cover = self._cover_source(self._area.boundary)
        self.interpretation.load(result, self._area, self.mask.isChecked(), cover, archived=saved_view)
        if 'zones' in stats:
            self._zones = stats['zones']
            self._values = result['zone_values']
            self._emphasis = result['emphasis']
            self.emphasize.setVisible(bool(self._emphasis))
            self._variable = scale['units']
            self._days = tuple(row['day'] for row in result['rows'][:2])
            with QSignalBlocker(self.zone):
                self.zone.clear()
                self.zone.addItems(list(self._zones))
            self.zone.setEnabled(self.zone.count() > 1)
            self.balance.show()
            self._classify()
        else:
            self._summary(stats, pair)
            zone = 'Cuenca y buffer' if self._area.buffer_m and 'basin' not in result['rows'][0] else 'Cuenca'
            self.interpretation.set_zone(stats, zone)
        if saved_view is not None:
            from .satellite_view_state import restore_view
            restore_view(self, saved_view)
        self._query_result = result
        self.save_satellite.setEnabled(True)


    def _burn_basin_provider(self, key):
        # Freeze the unbuffered outline used for this pair of dates. Never
        # switch a review to a different basin if the selector changes later.
        area = self._area if self._area and self._area.boundary == key else None
        from .satellite_basin_link import matches_area

        def resolve():
            saved = getattr(resolve, 'project_basin', None)
            if saved is not None:
                # The file stays read-only. Only a live analysis of this exact
                # free outlet and grid can receive the post-fire P₀ scenario.
                if not getattr(saved, 'free_key', None) or self._area_source is None:
                    return None
                live = self._area_source(saved.free_key, area)
                if (getattr(getattr(live, '_boundary_layers', None), 'key', None) == saved.free_key
                        and matches_area(area, live.analysis)):
                    return live
                return None
            if self._area_source is not None:
                return self._area_source(key, area)
            return self._basin_source(key) if self._basin_source else None
        resolve.area = area
        if self._basin_project is not None and area is not None:
            free_key = getattr(self._basin_project, 'free_key', None)
            if (self.boundary.currentData() == _BASIN_PROJECT or
                    (self.boundary.currentData() == ARCHIVED and (not free_key or free_key == key)
                     and matches_area(area, self._basin_project.analysis))):
                resolve.project_basin = self._basin_project
        return resolve

    def _restore_burn_review(self):
        review = self._burn_review
        if review is None or sip.isdeleted(review):
            self._burn_review = None
            return False
        if review.isMinimized():
            review.showNormal()
        else:
            review.show()
        review.raise_()
        review.activateWindow()
        return True

    def _show_burn_review(self, review):
        from .satellite_review_state import _matches
        if self._query_result is not None and _matches(self._query_result, review):
            self._search_timer.stop()
            review.bind_satellite(self)
            if self._satellite_path:
                review.setWindowTitle('HidroCAUMAX · Reclasificación · ' + self._satellite_path.name)
        self._burn_review = review
        if getattr(review, '_satellite_owner', None) is self:
            self._busy(False)
        if hasattr(review, 'po_panel'):
            # Retain the matching pair before the panel releases its temporary GeoTIFFs.
            review.finished.disconnect(review.po_panel.dispose)
        def closed(*_):
            if self._burn_review is review:
                from .satellite_review_state import remember_review
                remember_review(self, review)
                self._burn_review = None
                if not self._disposed and self._task is None:
                    self._busy(False)
            review.deleteLater()
        review.finished.connect(closed)
        if hasattr(review, 'po_panel'):
            review.finished.connect(review.po_panel.dispose)
        self._restore_burn_review()

    def _open_burn_review(self, path=None):
        if self._restore_burn_review():
            return
        if not path:
            path = BurnReviewDialog.choose_review(self, self.folder.text())
        if path and Path(path).name.lower() == 'revision.json':
            path = Path(path).parent
        if path:
            try:
                try:
                    area = self._read_area()
                    source = self._burn_basin_provider(area.boundary)
                except (ValueError, RuntimeError, TypeError):
                    source = None
                self._show_burn_review(BurnReviewDialog.from_saved(path, self.iface.mainWindow(), basin_source=source))
            except (OSError, RuntimeError, ValueError, TypeError) as error:
                QMessageBox.warning(self, 'No se pudo abrir la revisión de incendio', str(error))

    def _review_burn(self, *_):
        if self._restore_burn_review():
            return
        result = getattr(self, "_burn_result", None)
        if not result or self._disposed:
            return
        try:
            from .satellite_review_state import reopen_review
            if reopen_review(self):
                return
            classification = result.get("fire_classification")
            if classification is None:
                raise ValueError("No hay clasificación automática válida para estas fechas.")
            grid = result["grid"]
            dialog = BurnReviewDialog(classification["classes"], grid["gt"], grid["wkt"],
                                      result["folder"], classification["days"], self.iface.mainWindow(),
                                      score=classification["score"], provenance=result.get("fire"),
                                      basin_source=self._burn_basin_provider(result["boundary"]))
            self._show_burn_review(dialog)
        except (OSError, RuntimeError, ValueError, TypeError) as error:
            QMessageBox.warning(self, "Clasificación de zonas quemadas", str(error))

    def _summary(self, stats, pair):
        prefix = 'Cobertura común' if pair else 'Cobertura'
        coverage = stats['valid_pct']
        percent = ('>99,9' if 99.95 <= coverage < 100 else
                   '<0,1' if 0 < coverage < .05 else _number(coverage))
        if self._provider() in _WEATHER:
            prefix += ' en la cuenca'
        parts = [f'{prefix} {percent} %']
        from .satellite_difference import label as difference_label
        for key, label in (('mean_a', 'Media A'), ('mean_b', 'Media B'), ('change', difference_label(stats))):
            if stats.get(key) is not None:
                units = {'s1_ssm': ' p. p.' if key == 'change' else ' %', 'h40b': ' mm/h'}
                unit = (' ' + self._product()['unit'] if self._product().get('unit') else
                        units.get(self.product.currentData(), ''))
                tiny = self.product.currentData() == 'h40b' and 0 < abs(stats[key]) < .1
                parts.append(label + ' ' + _number(stats[key], 2 if unit and not tiny else 4) + unit)
        if not stats['valid_cells']:
            parts.append('Sin píxeles comunes para calcular cambios' if pair else 'Sin datos en la zona')
        if stats.get('coarse'):
            parts.append('Zona menor que la malla. Se muestran píxeles que la tocan')
        if self._zones and 'Cuenca' not in self._zones:
            parts.append('La cuenca sola no contiene centros de píxel. Reduce el tamaño del píxel.')
        parts.append(self._outcome)
        self.status.setText('  ·  '.join(parts))

    def _classify(self, *_):
        tolerance = self.tolerance.value()
        self._zones = {zone: satellite_stats.reclassify(stats, self._values[zone], tolerance)
                       if tolerance != stats['threshold'] else stats for zone, stats in self._zones.items()}
        self._display_zone()

    def _display_zone(self, *_):
        stats = self._zones.get(self.zone.currentText())
        if stats is None:
            return
        alpha = self._emphasis.get(self.zone.currentText())
        self.emphasize.setEnabled(alpha is not None)
        self.compare.emphasize(alpha if self.emphasize.isChecked() else None)
        self._summary(stats, True)
        self.interpretation.set_zone(stats, self.zone.currentText())
        from .satellite_difference import classes
        is_dnbr = stats.get('difference_kind') == 'dnbr'
        for key, label in classes(stats):
            warm = (key == 'gain' if is_dnbr else key == 'loss')
            color, background = (('#36546a', '#eef3f6') if key == 'stable' else
                                 ('#873b26', '#fceee4') if warm else ('#006358', '#e3f5ef'))
            self.balance_labels[key].setStyleSheet(f'color:{color}; background:{background}; padding:3px; border-radius:3px;')
            text = '—'
            if stats['valid_cells']:
                text = _number(stats[key + '_ha'], 2) + '\u00a0ha · ' + _number(stats[key + '_pct']) + '\u00a0%'
            self.balance_labels[key].setText(label + '  ' + text)

    def _export(self, *_):
        if not self._zones or not self._output:
            return
        name = f'{self._variable}_{self._days[0]}_{self._days[1]}_cambios.csv'
        path, _ = QFileDialog.getSaveFileName(self, 'Exportar todas las zonas', str(self._output / name),
                                              'CSV para Excel (*.csv)')
        if not path or not self._zones:
            return
        if not path.lower().endswith('.csv'):
            self.status.setText('Elige un nombre de archivo terminado en .csv.')
            return
        try:
            satellite_stats.write_csv(path, self._zones, self._variable, *self._days)
            self.status.setText('Resumen guardado en ' + path)
        except OSError as error:
            self.status.setText('No se pudo guardar el resumen. ' + str(error))

    def _removed(self, ids):
        if self.boundary.currentData() in ids:
            self._cleared()

    def _cleared(self, *_):
        if self.boundary.currentData() in (ARCHIVED, _BASIN_PROJECT):
            return
        # A change of MDT can replace the source layer even before the user
        # opens the review. Keep completed images tied to their original outline.
        if not self._disposed and self._query_result is not None and self._area is not None:
            from .satellite_session import frozen_layer
            self._search_timer.stop()
            name = self.boundary.currentText()
            self._archive_area = self._area
            try:
                self._archive_layer = frozen_layer(self._area)
            except (ValueError, RuntimeError) as error:
                self.status.setText(str(error))
                return
            with QSignalBlocker(self.boundary):
                self.boundary.clear()
                self.boundary.addItem(name, ARCHIVED)
            return
        self._detach_task()
        self._remove_band(self._rubber)
        self._rubber = None
        self._area = None
        with QSignalBlocker(self.boundary):
            self.boundary.clear()
            self.boundary.addItem('Actualiza las divisorias con ↻', None)
        self._update_grid()

    def _detach_task(self):
        if self._task is not None:
            task, self._task = self._task, None
            if not sip.isdeleted(task):
                task.callback = None
                task.cancel()
            self._busy(False)

    def reject(self):
        if self._burn_review is not None and not sip.isdeleted(self._burn_review):
            self._burn_review.reject()
            if self._burn_review is not None:
                return
        super().reject()

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        if self._cancel_boundary:
            self._cancel_boundary()
        self._cancel_boundary = None
        self._basin_project = self._basin_layer = None
        review = self._burn_review
        if review is not None and not sip.isdeleted(review):
            recovery = review.shutdown()
            if recovery:
                from qgis.core import QgsMessageLog, Qgis
                QgsMessageLog.logMessage('Revisión de incendio conservada antes de cerrar: ' + str(recovery),
                                        'HidroCAUMAX', Qgis.Info)
            self._burn_review = None
        self._search_timer.stop()
        self._cover_source = None
        self._basin_source = None
        self._area_source = None
        self.interpretation.clear()
        self._detach_task()
        self._remove_band(self._rubber)
        self._remove_band(self._map_outline)
        self._rubber = self._map_outline = None
        for signal, slot in ((self.project.layersWillBeRemoved, self._removed),
                             (self.project.cleared, self._cleared)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
