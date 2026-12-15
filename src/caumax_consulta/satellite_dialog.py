"""Satellite images over the selected watershed. All network and file work runs in QgsTask."""
from datetime import date
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QDate, QLocale, QSignalBlocker, Qt, QUrl
from qgis.PyQt.QtGui import QColor, QDesktopServices
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QDoubleSpinBox,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsProject,
                       QgsTask, QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsRubberBand

from . import satellite_gibs, satellite_output, satellite_sentinel, satellite_stats
from .satellite_area import boundaries, freeze_area
from .satellite_compare import SatelliteCompare
from .storage_layout import results_directory


def _day(iso):
    return date.fromisoformat(iso).strftime('%d/%m/%Y')


def _number(value, digits=1):
    return f'{round(value, digits) or 0.:.{digits}f}'.replace('.', ',')


def _windows(first, last, radius, today):
    if last < first:
        raise ValueError('La fecha final debe ser igual o posterior a la inicial.')
    if radius is None:
        if first.daysTo(last) >= 366:
            raise ValueError('Para comparar años distintos activa «Buscar alrededor de cada fecha».')
        windows = [(first, last)]
    else:
        windows = [(d.addDays(-radius), min(today, d.addDays(radius))) for d in (first, last)]
    return [(lo.toString(Qt.ISODate), hi.toString(Qt.ISODate)) for lo, hi in windows]


class SatelliteTask(QgsTask):
    def __init__(self, mode, provider, params, callback):
        title = 'Buscar fechas' if mode == 'search' else 'Descargar imágenes'
        super().__init__('HidroCAUMAX · Satélite · ' + title, QgsTask.CanCancel)
        self.mode, self.provider, self.params, self.callback = mode, provider, params, callback
        self.error, self.result = '', None

    def run(self):
        try:
            if self.mode == 'search':
                key, bounds, windows, cloud = self.params
                groups = []
                for i, (start, end) in enumerate(windows):
                    if self.isCanceled():
                        return False
                    days = self.provider.search(key, bounds, start, end, cloud, self.isCanceled)
                    groups.append(sorted(days, key=lambda x: x['date']))
                    self.setProgress(100. * (i + 1) / len(windows))
                self.result = groups
            else:
                self.result = satellite_output.download(self.provider, *self.params,
                                                        self.isCanceled, self.setProgress)
            return True
        except InterruptedError:
            self.error = 'Consulta cancelada.'
        except Exception as error:
            self.error = str(error) or 'No se pudo completar la consulta.'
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


def _label(text=''):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return label


def _button(text, slot, kind=''):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    if kind:
        button.setObjectName(kind)
    return button


def _box():
    card = QFrame()
    card.setObjectName('satCard')
    grid = QGridLayout(card)
    grid.setContentsMargins(10, 8, 10, 8)
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(5)
    return card, grid


class SatelliteDialog(QDialog):
    def __init__(self, iface):
        super().__init__(iface.mainWindow())
        self.iface = iface
        self.project = QgsProject.instance()
        self._task = self._area = self._rubber = self._output = self._grid = None
        self._dates = ([], [])
        self._anchors = (None, None)
        self._disposed = False
        self.setWindowTitle('HidroCAUMAX · Satélite')
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setObjectName('satelliteDialog')
        self.setStyleSheet("""
            QDialog#satelliteDialog, QWidget#satBody { background: #f3f6f7; }
            QWidget#satBody QLabel {color: #193745;}
            QFrame#satCard {background: white; border: 1px solid #cbd9df; border-radius: 5px;}
            QLabel#satTitle {font-size: 15px; font-weight: bold; color: #115b50;}
            QLabel#satInfo {background: #e8f4f2; color: #104f49; border-left: 3px solid #178578; padding: 5px;}
            QPushButton {padding: 4px 8px; border: 1px solid #a9c2ce; border-radius: 4px;
                         background: #f3f9fc; color: #154e69;}
            QPushButton:hover {background: #e0f0f8;}
            QPushButton#satFind {background: #155878; color: white; border-color: #155878;}
            QPushButton#satSave {background: #106d51; color: white; font-weight: bold; border-color: #106d51;}
            QPushButton#satSave:hover, QPushButton#satFind:hover {background: #22816f;}
            QPushButton:disabled, QPushButton#satSave:disabled, QPushButton#satFind:disabled
                {color: #77868d; background: #eaf0f3; border-color: #d3dee3;}
            QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QLineEdit {min-height: 23px;}
        """)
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
        label = QLabel('Imágenes de la cuenca')
        label.setObjectName('satTitle')
        header.addWidget(label)
        header.addStretch()
        self.show_area = QCheckBox('Ver buffer en el mapa')
        header.addWidget(self.show_area)
        form.addLayout(header)

        self.settings, g = _box()
        form.addWidget(self.settings)
        self.boundary = _combo()
        self.refresh = _button('↻', self.refresh_boundaries)
        self.refresh.setToolTip('Actualizar las divisorias disponibles en QGIS')
        self.refresh.setAccessibleName(self.refresh.toolTip())
        self.buffer = QDoubleSpinBox()
        self.buffer.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        self.buffer.setDecimals(3)
        self.buffer.setRange(0, 50)
        self.buffer.setSingleStep(.25)
        self.buffer.setSuffix(' km')
        self.buffer.setValue(1.)
        self.buffer.setKeyboardTracking(False)
        self.buffer.setToolTip('Franja exterior de la divisoria. Usa 0 km para recortar solo la cuenca.')
        self.area_info = _label()
        self.area_info.setToolTip('El recorte cubre la cuenca y el buffer. Con dos índices puedes consultar cada zona por separado.')
        g.addWidget(QLabel('Divisoria'), 0, 0)
        g.addWidget(self.boundary, 0, 1, 1, 4)
        g.addWidget(self.refresh, 0, 5)
        g.addWidget(QLabel('Buffer'), 0, 6)
        g.addWidget(self.buffer, 0, 7)
        g.addWidget(self.area_info, 1, 0, 1, 8)
        self.source = QComboBox()
        self.source.addItems(['Forestal', 'Meteorología', 'Humedad del suelo'])
        self.product = _combo()
        self.resolution = QComboBox()
        self.resolution.setToolTip('Tamaño del píxel de salida. Aumentarlo reduce el tamaño del archivo.')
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
        self.first = QDateEdit(today.addMonths(-2))
        self.last = QDateEdit(today)
        for editor in (self.first, self.last):
            editor.setCalendarPopup(True)
            editor.setDisplayFormat('dd/MM/yyyy')
            editor.setDateRange(QDate(2000, 1, 1), today)
        self.cloud = QSpinBox()
        self.cloud.setRange(0, 100)
        self.cloud.setValue(40)
        self.cloud.setSuffix(' %')
        self.cloud.setToolTip('Nubosidad máxima de toda la tesela Sentinel-2.')
        self.cloud_label = QLabel('Nubes máx.')
        self.search = _button('Buscar fechas', self._search, 'satFind')
        self.search.setToolTip('Consulta el catálogo público con las fechas y la extensión de la zona.')
        for col, widget in enumerate((QLabel('Desde'), self.first, QLabel('Hasta'), self.last,
                                      self.cloud_label, self.cloud, self.search)):
            g.addWidget(widget, 0, col)
        self.near = QCheckBox('Buscar alrededor de cada fecha')
        self.near.setToolTip('Para comparar estaciones o años diferentes, busca dos ventanas independientes.')
        self.radius = QSpinBox()
        self.radius.setRange(0, 90)
        self.radius.setValue(15)
        self.radius.setPrefix('± ')
        self.radius.setSuffix(' días')
        self.radius.setEnabled(False)
        self.mask = QCheckBox('Excluir nubes y sombras')
        self.mask.setChecked(True)
        self.mask.setToolTip('Máscara de clasificación de escena de Sentinel-2 (SCL).')
        options = QHBoxLayout()
        options.setSpacing(7)
        options.addWidget(self.near)
        options.addWidget(self.radius)
        options.addStretch()
        options.addWidget(self.mask)
        g.addLayout(options, 1, 0, 1, 7)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)

        self.pair_box, g = _box()
        form.addWidget(self.pair_box)
        self.date_a, self.date_b = _combo(), _combo()
        self.pair = QCheckBox('Comparar')
        self.pair.setChecked(True)
        self.pair.setToolTip('Desmarca para obtener una sola imagen.')
        self.swap = _button('⇄', self._swap)
        self.swap.setToolTip('Intercambiar las fechas A y B')
        self.swap.setAccessibleName(self.swap.toolTip())
        for col, widget in enumerate((QLabel('A'), self.date_a, self.swap, QLabel('B'), self.date_b, self.pair)):
            g.addWidget(widget, 0, col)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(4, 1)
        self.folder = QLineEdit(str(results_directory('Satélite')))
        self.browse = _button('Elegir…', self._browse)
        self.load_map = QCheckBox('Cargar en QGIS')
        self.load_map.setChecked(True)
        path_layout = QHBoxLayout()
        path_layout.setSpacing(7)
        path_layout.addWidget(QLabel('Carpeta'))
        path_layout.addWidget(self.folder, 1)
        path_layout.addWidget(self.browse)
        path_layout.addWidget(self.load_map)
        g.addLayout(path_layout, 1, 0, 1, 6)

        controls = QHBoxLayout()
        self.save = _button('Descargar y comparar', self._download, 'satSave')
        self.open_folder = _button('Abrir carpeta', self._open_output)
        self.open_folder.setEnabled(False)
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
        controls.addWidget(self.save)
        controls.addWidget(self.open_folder)
        controls.addWidget(self.expand_view)
        controls.addStretch()
        controls.addWidget(self.progress)
        controls.addWidget(self.cancel)
        controls.addWidget(_button('Cerrar', self.reject))
        form.addLayout(controls)
        self.status = _label()
        self.status.setObjectName('satInfo')
        self.status.setToolTip('Cobertura calculada sobre los píxeles de salida utilizables en la zona elegida.')
        form.addWidget(self.status)
        self.balance, g = _box()
        self.zone = QComboBox()
        self.zone.setAccessibleName('Zona de cálculo de las estadísticas')
        self.zone.setToolTip('La tabla y el visor se ajustan a la zona seleccionada. Los GeoTIFF conservan el recorte completo.')
        self.emphasize = QCheckBox('Resaltar zona')
        self.emphasize.setChecked(True)
        self.emphasize.setToolTip('Atenúa el resto de la imagen solo en el visor.')
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        self.tolerance.setDecimals(3)
        self.tolerance.setRange(0., 2.)
        self.tolerance.setValue(satellite_output.DEFAULT_TOLERANCE)
        self.tolerance.setSingleStep(.01)
        self.tolerance.setKeyboardTracking(False)
        self.tolerance.setAccessibleName('Tolerancia de cambio del índice')
        self.tolerance.setToolTip('Se considera estable si |B − A| es menor o igual a la tolerancia. '
                                  'Solo cambia la clasificación del resumen y del CSV.')
        self.export = _button('Exportar CSV', self._export)
        self.export.setToolTip('Guardar las estadísticas de todas las zonas con la tolerancia actual.')
        fields = QHBoxLayout()
        fields.setSpacing(7)
        for widget in (QLabel('Zona'), self.zone, QLabel('Tolerancia ±'), self.tolerance):
            fields.addWidget(widget)
        fields.addWidget(self.emphasize)
        fields.addStretch()
        fields.addWidget(self.export)
        g.addLayout(fields, 0, 0, 1, 3)
        self.balance_labels = {}
        for col, (name, color, background) in enumerate((
                ('loss', '#873b26', '#fceee4'), ('stable', '#36546a', '#eef3f6'),
                ('gain', '#006358', '#e3f5ef'))):
            label = self.balance_labels[name] = _label()
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet(f'color:{color}; background:{background}; padding:3px; border-radius:3px;')
            label.setToolTip('Superficie estimada a partir de los píxeles válidos en ambas fechas.')
            g.setColumnStretch(col, 1)
            g.addWidget(label, 1, col)
        self._zones, self._values, self._emphasis = {}, {}, {}
        self.zone.currentIndexChanged.connect(self._display_zone)
        self.emphasize.toggled.connect(self._display_zone)
        self.tolerance.valueChanged.connect(self._classify)
        form.addWidget(self.balance)
        self.balance.hide()
        self.compare = SatelliteCompare()
        form.addWidget(self.compare, 1)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.product.currentIndexChanged.connect(self._product_changed)
        self.boundary.currentIndexChanged.connect(self._area_changed)
        self.buffer.valueChanged.connect(self._area_changed)
        self.resolution.currentIndexChanged.connect(self._update_grid)
        self.show_area.toggled.connect(self._draw_area)
        self.near.toggled.connect(self.radius.setEnabled)
        for signal in (self.first.dateChanged, self.last.dateChanged, self.cloud.valueChanged,
                       self.radius.valueChanged, self.near.toggled):
            signal.connect(self._reset_dates)
        for signal in (self.pair.toggled, self.date_a.currentIndexChanged, self.date_b.currentIndexChanged,
                       self.mask.toggled):
            signal.connect(self._selection)
        self._source_changed()
        self.refresh_boundaries()
        self.project.layersWillBeRemoved.connect(self._removed)
        self.project.cleared.connect(self._cleared)
        screen = self.screen() if hasattr(self, 'screen') else QgsApplication.primaryScreen()
        rect = screen.availableGeometry()
        self.resize(min(825, rect.width() - 24), min(805, rect.height() - 60))

    def _provider(self):
        return satellite_sentinel if self.source.currentIndex() == 0 else satellite_gibs

    def _product(self):
        return next(item for item in self._provider().PRODUCTS if item['id'] == self.product.currentData())

    def _source_changed(self, *_):
        provider = self._provider()
        with QSignalBlocker(self.product):
            self.product.clear()
            category = 'soil' if self.source.currentIndex() == 2 else 'weather'
            for item in provider.PRODUCTS:
                if provider is satellite_sentinel or item['category'] == category:
                    self.product.addItem(item['label'], item['id'])
        for widget in (self.cloud_label, self.cloud, self.mask):
            widget.setVisible(provider is satellite_sentinel)
        self._product_changed()

    def _product_changed(self, *_):
        product = self._product()
        self.note.setText(product['note'])
        self.product.setToolTip(product['label'])
        self.legend.setVisible(bool(product.get('legend')))
        self.resolution.setToolTip(
            'Malla de salida. Los datos SMAP son regionales (malla original de 9 km); '
            'el remuestreo no aumenta su resolución.' if product.get('category') == 'soil'
            else 'Tamaño del píxel de salida. Aumentarlo reduce el tamaño del archivo.')
        with QSignalBlocker(self.resolution):
            self.resolution.clear()
            for multiple in (1, 2, 4, 8, 16):
                size = product['resolution'] * multiple
                self.resolution.addItem(f'{size} m', size)
        self._reset_dates()
        self._update_grid()

    def _legend(self, *_):
        link = self._product().get('legend')
        if link:
            QDesktopServices.openUrl(QUrl(link))

    def refresh_boundaries(self, *_):
        if self._task is not None or self._disposed:
            return
        old_id = self.boundary.currentData()
        getter = getattr(self.iface, 'activeLayer', None)
        layers = boundaries(self.project, getter() if callable(getter) else None)
        with QSignalBlocker(self.boundary):
            self.boundary.clear()
            for layer in layers:
                self.boundary.addItem(layer.name(), layer.id())
            if not layers:
                self.boundary.addItem('No hay divisorias cargadas', None)
            elif old_id and self.boundary.findData(old_id) >= 0:
                self.boundary.setCurrentIndex(self.boundary.findData(old_id))
        self._area_changed()

    def _area_changed(self, *_):
        area, message = None, ''
        if self.boundary.currentData():
            try:
                area = self._read_area()
            except (ValueError, RuntimeError) as error:
                message = str(error)
        if self._area != area or area is None:
            self._area = area
            self._reset_dates()
            self._update_grid()
            self._draw_area()
        if message:
            self.status.setText(message)

    def _read_area(self):
        return freeze_area(self.project.mapLayer(self.boundary.currentData()),
                           round(1000 * self.buffer.value()), self.project)

    def _update_grid(self, *_):
        self._grid = None
        if self._area is None:
            self.area_info.setText('Delimita la cuenca en IC-5.2 o SNCZI y pulsa ↻ para actualizar.')
        else:
            area = self._area
            try:
                self._grid = area.grid(self.resolution.currentData())
                self.area_info.setText(
                    f'Cuenca {_number(area.basin_km2, 2)} km²   ·   Con buffer {_number(area.total_km2, 2)} km²'
                    f"   ·   Malla {self._grid['width']} × {self._grid['height']} píxeles")
            except ValueError as error:
                self.area_info.setText(str(error))
        self.search.setEnabled(self._grid is not None)
        self.show_area.setEnabled(self._area is not None)
        self._selection()

    def _clear_rubber(self):
        rubber, self._rubber = self._rubber, None
        if rubber is not None and not sip.isdeleted(rubber):
            rubber.hide()
            if rubber.scene():
                rubber.scene().removeItem(rubber)
            sip.delete(rubber)

    def _draw_area(self, *_):
        self._clear_rubber()
        if not self.show_area.isChecked() or self._area is None:
            return
        canvas = self.iface.mapCanvas()
        if not isinstance(canvas, QgsMapCanvas):
            return
        geom = QgsGeometry()
        geom.fromWkb(self._area.polygon)
        rubber = self._rubber = QgsRubberBand(canvas, QgsWkbTypes.PolygonGeometry)
        rubber.setStrokeColor(QColor('#067c70'))
        rubber.setFillColor(QColor(0, 139, 119, 20))
        rubber.setWidth(2)
        rubber.setLineStyle(Qt.DashLine)
        rubber.setToGeometry(geom, QgsCoordinateReferenceSystem.fromWkt(self._area.wkt))
        rubber.show()

    def _clear_view(self):
        self.compare.clear()
        self.expand_view.setChecked(False)
        self.expand_view.hide()
        self.balance.hide()
        self._zones, self._values, self._emphasis = {}, {}, {}
        self.zone.clear()
        self._output = None
        self.open_folder.setEnabled(False)

    def _reset_dates(self, *_):
        self._dates = ([], [])
        self._anchors = (None, None)
        for combo in (self.date_a, self.date_b):
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem('Sin fechas', None)
        self._selection()
        self.status.setText('Pulsa «Buscar fechas» para consultar el catálogo sobre la zona seleccionada.'
                            if self._area else 'Selecciona la divisoria de una cuenca para comenzar.')

    def _selection(self, *_):
        self._clear_view()
        has_a, has_b = (bool(days) for days in self._dates)
        pair = self.pair.isChecked()
        self.date_a.setEnabled(has_a)
        self.date_b.setEnabled(has_b and pair)
        self.pair.setEnabled(has_a and has_b)
        self.swap.setEnabled(has_a and has_b and pair)
        self.save.setText('Descargar y comparar' if pair else 'Descargar imagen')
        distinct = self.date_a.currentData() != self.date_b.currentData()
        self.save.setEnabled(self._grid is not None and has_a and (not pair or (has_b and distinct)))
        for combo in (self.date_a, self.date_b):
            combo.setToolTip(combo.currentData(Qt.ToolTipRole) or combo.currentText())
        if has_a:
            if pair and not distinct:
                self.status.setText('Elige dos fechas diferentes o desmarca «Comparar».')
            else:
                counts = (str(len(self._dates[0])) if self._dates[0] is self._dates[1] else
                          f'{len(self._dates[0])} para A y {len(self._dates[1])} para B')
                text = 'Fechas disponibles en el catálogo · ' + counts + '. '
                if self._provider() is satellite_gibs:
                    text += 'La cobertura local de cada día se comprueba al descargar.'
                else:
                    text += 'La nubosidad indicada corresponde a la tesela completa.'
                self.status.setText(text)

    def _swap(self, *_):
        a, b = self.date_a.currentIndex(), self.date_b.currentIndex()
        self._dates = self._dates[::-1]
        self._anchors = self._anchors[::-1]
        self._fill_dates(b, a)

    def _fill_dates(self, a, b):
        for combo, days, index, anchor in zip((self.date_a, self.date_b), self._dates, (a, b), self._anchors):
            with QSignalBlocker(combo):
                combo.clear()
                for scene in days:
                    info = scene.get('detail', '') if self._provider() is satellite_sentinel else ''
                    day = _day(scene['date'])
                    short = info.split(' · ')[0] if info else ''
                    distance = anchor.daysTo(QDate.fromString(scene['date'], Qt.ISODate)) if anchor else None
                    offset = (' · fecha exacta' if distance == 0 else
                              f' · {distance:+d} d'.replace('-', '−') if distance is not None else '')
                    combo.addItem(day + offset + (' · ' + short if short else ''), scene['date'])
                    hint = '' if distance is None else (
                        f' · Referencia {_day(anchor.toString(Qt.ISODate))}{offset}')
                    combo.setItemData(combo.count() - 1, day + hint + ' · ' + scene.get('detail', ''), Qt.ToolTipRole)
                if not days:
                    combo.addItem('Sin fechas', None)
                combo.setCurrentIndex(index if days else 0)
        self._selection()

    def _search(self, *_):
        if self._task is not None:
            return
        self._area_changed()
        if not self._grid:
            return
        self._reset_dates()
        try:
            windows = _windows(self.first.date(), self.last.date(),
                               self.radius.value() if self.near.isChecked() else None, QDate.currentDate())
        except ValueError as error:
            self.status.setText(str(error))
            return
        self._start('search', (self._product()['id'], self._area.bounds, windows, self.cloud.value()))

    def _show_dates(self, groups):
        if not groups[0] and not groups[-1]:
            self.status.setText('No se encontraron imágenes. Amplía el intervalo o revisa los filtros.')
            return
        first, second = groups[0], groups[-1]
        anchors = (self.first.date(), self.last.date()) if len(groups) == 2 else (None, None)
        if not first:
            first, second = second, []
            anchors = (anchors[1], None)
        self._dates = first, second
        self._anchors = anchors
        pair = bool(second and first[0]['date'] != second[-1]['date'])
        with QSignalBlocker(self.pair):
            self.pair.setChecked(pair)
        a, b = 0, len(second) - 1
        if len(groups) == 2 and pair:
            # Choose the closest actual acquisition in each independent window.
            def closest(days, target, exclude=''):
                candidates = [i for i, d in enumerate(days) if d['date'] != exclude]
                return min(candidates, key=lambda i: abs(target.daysTo(
                    QDate.fromString(days[i]['date'], Qt.ISODate)))) if candidates else None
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

    def _open_output(self, *_):
        if self._output:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._output)))

    def _download(self, *_):
        if self._task is not None or not self.save.isEnabled():
            return
        old = self._area
        self._area_changed()
        if old != self._area or not self._grid:
            self.status.setText('La divisoria ha cambiado. Vuelve a buscar las fechas.')
            return
        folder = Path(self.folder.text().strip()).expanduser()
        if not folder.is_absolute() or (folder.exists() and not folder.is_dir()):
            self.status.setText('Elige una carpeta de salida válida.')
            return
        scenes = [self._dates[0][self.date_a.currentIndex()]]
        if self.pair.isChecked():
            scenes.append(self._dates[1][self.date_b.currentIndex()])
        self._start('download', (self._product(), scenes, self._area, self._grid, folder,
                                 self.mask.isChecked() and self._provider() is satellite_sentinel))

    def _busy(self, busy):
        for card in (self.settings, self.search_box, self.pair_box):
            card.setEnabled(not busy)
        self.save.setEnabled(not busy and bool(self._dates[0]) and self._grid is not None)
        self.cancel.setVisible(busy)
        self.cancel.setEnabled(busy)
        self.progress.setVisible(busy)

    def _start(self, mode, params):
        self._clear_view()
        self._busy(True)
        self.progress.setRange(0, 0 if mode == 'search' else 100)
        self.progress.setValue(0)
        self.status.setText('Buscando fechas disponibles…' if mode == 'search' else
                            'Descargando y recortando las imágenes en la misma malla…')
        task = self._task = SatelliteTask(mode, self._provider(), params, self._finished)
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
            self.status.setText('Consulta cancelada.' if task.isCanceled() else task.error[:450])
            return
        try:
            if self._area != self._read_area():
                self._area_changed()
                self.status.setText('La divisoria cambió durante la consulta. Vuelve a buscar las fechas.')
                if task.mode == 'download':
                    self._offer_folder(task.result['folder'])
                return
            if task.mode == 'search':
                self._show_dates(task.result)
            else:
                self._show_images(task.result)
        except (ValueError, RuntimeError, OSError, TypeError, KeyError) as error:
            self.status.setText('No se pudo mostrar el resultado. ' + str(error))

    def _offer_folder(self, path):
        self._output = path
        self.open_folder.setEnabled(True)
        self.open_folder.setToolTip(str(path))

    def _show_images(self, result):
        self._offer_folder(result['folder'])
        previews = result['previews']
        days = [_day(row['day']) for row in result['rows'] if row['label'] in ('A', 'B')]
        self.expand_view.show()
        scale = {}
        if result['product']['kind'] == 'index':
            key = result['product']['id']
            scale = dict(ramp=satellite_output.palette(key), difference_ramp=satellite_output.palette(key, True),
                         units=key.split('_')[-1].upper())
            for i, row in enumerate(result['rows']):
                if row['label'] == 'dNBR':
                    scale.update(burn=previews[i], burn_ramp=satellite_output.BURN_DELTA,
                                 burn_label=f"dNBR · {_day(row['pre_date'])} − {_day(row['post_date'])}")
        self.compare.set_images(previews[0], previews[1] if len(days) > 1 else None,
                                days[0], days[1] if len(days) > 1 else '',
                                previews[2] if len(previews) > 2 else None, **scale)
        stats = result['stats']
        pair = len(days) == 2
        parts = [f"{len(result['rows'])} GeoTIFF" if pair else 'GeoTIFF guardado']
        if self.load_map.isChecked():
            try:
                satellite_output.publish(result, self.project)
                parts.append('En QGIS')
            except Exception as error:
                parts.append('QGIS no pudo cargar las capas. ' + str(error))
        if result['product'].get('category') == 'soil':
            parts.append('Comparación visual SMAP; no se calculan diferencias numéricas de colores.')
        if any(row['label'] == 'dNBR' for row in result['rows']):
            parts.append('dNBR anterior − posterior disponible; no confirma incendio por sí solo.')
        self._outcome = '  ·  '.join(parts)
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

    def _summary(self, stats, pair):
        prefix = 'Cobertura común' if pair else 'Cobertura'
        coverage = stats['valid_pct']
        percent = ('>99,9' if 99.95 <= coverage < 100 else
                   '<0,1' if 0 < coverage < .05 else _number(coverage))
        parts = [f'{prefix} {percent} %']
        for key, label in (('mean_a', 'Media A'), ('mean_b', 'Media B'), ('change', 'Cambio B − A')):
            if stats.get(key) is not None:
                parts.append(label + ' ' + _number(stats[key], 4))
        if not stats['valid_cells']:
            parts.append('Sin píxeles comunes para calcular cambios')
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
        for key, label in (('loss', 'Descenso'), ('stable', 'Estable'), ('gain', 'Aumento')):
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
        self._detach_task()
        self._clear_rubber()
        self._area = None
        with QSignalBlocker(self.boundary):
            self.boundary.clear()
            self.boundary.addItem('Actualiza las divisorias con ↻', None)
        self._reset_dates()
        self._update_grid()

    def _detach_task(self):
        if self._task is not None:
            task, self._task = self._task, None
            if not sip.isdeleted(task):
                task.callback = None
                task.cancel()
            self._busy(False)

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._detach_task()
        self._clear_rubber()
        for signal, slot in ((self.project.layersWillBeRemoved, self._removed),
                             (self.project.cleared, self._cleared)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
