"""Controls and area summary for the CLC2000 vector crop."""
from pathlib import Path

from qgis.PyQt.QtCore import QRect, QSignalBlocker, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QActionGroup, QCheckBox, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QMenu, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)
from qgis.core import QgsApplication

from .clc2000_source import CLC_DATASET_URL


PALETTES = (
    ('original', 'Colores oficiales CLC'),
    ('contraste', 'Colores de alto contraste'),
    ('suave', 'Colores suaves'),
)


def _surface_text(value):
    if 0 < value < 0.005:
        return '<0,01'
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


class Clc2000Widget(QGroupBox):
    clip_requested = pyqtSignal()
    export_requested = pyqtSignal()
    edit_requested = pyqtSignal()
    buffer_changed = pyqtSignal(bool)
    palette_changed = pyqtSignal(str)
    wms_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__('Usos del suelo CLC2000', parent)
        self.setObjectName('HidroCAUMAXClc2000')
        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(6, 4, 6, 5)
        self._layout.setSpacing(4)
        self._layout.setColumnStretch(0, 1)

        self.table = QTableWidget(0, 4, self)
        self.table.setObjectName('HidroCAUMAXClc2000Table')
        self.table.setHorizontalHeaderLabels(
            ('Código\nCLC', 'Uso del suelo', 'Superficie\n(km²)', 'Superficie\n(%)'))
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(0)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for column in (0, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self._row_timer = QTimer(self)
        self._row_timer.setSingleShot(True)
        self._row_timer.timeout.connect(self._fit_rows)
        header.sectionResized.connect(lambda *_: self._row_timer.start(0))
        self._layout.addWidget(self.table, 0, 0, Qt.AlignTop)

        self._actions = QWidget(self)
        controls = QVBoxLayout(self._actions)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(3)
        assets = Path(__file__).parent / 'assets'
        self.clip_button = self._button('Recorte capa CLC', QIcon(str(assets / 'recorte_hysogs.svg')),
                                       'Mostrar el recorte CLC2000 de la divisoria activa.')
        self.wms_button = QToolButton(self._actions)
        self.wms_button.setObjectName('HidroCAUMAXClc2000WmsButton')
        self.wms_button.setIcon(QgsApplication.getThemeIcon('mActionAddWmsLayer.svg'))
        self.wms_button.setIconSize(QSize(16, 16))
        self.wms_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.wms_button.setPopupMode(QToolButton.MenuButtonPopup)
        self.wms_button.setStyleSheet('QToolButton { padding: 1px 3px; min-height: 0px; }')
        wms_menu = QMenu(self.wms_button)
        for key, title in (('LC.LandCoverSurfaces', 'Superficies de cubierta terrestre'),
                           ('corine2000', 'CORINE 2000')):
            action = wms_menu.addAction(title)
            action.triggered.connect(lambda checked=False, name=key: self.wms_requested.emit(name))
            if key == 'LC.LandCoverSurfaces':
                self.wms_button.setDefaultAction(action)
        self.wms_button.setMenu(wms_menu)
        self.wms_button.setText('Abrir WMS')
        self.wms_button.setToolTip('Mostrar la cubierta terrestre como mapa WMS de referencia. '
                                   'La tabla y la edición usan los polígonos CLC2000.')
        self.export_button = self._button('Exportar capa CLC',
                                         QIcon(str(assets / 'exportar_po_modelo2.svg')),
                                         'Guardar los polígonos del recorte CLC2000.')
        self.edit_button = self._button('Editar capa', QgsApplication.getThemeIcon('mActionToggleEditing.svg'),
                                       'Editar los polígonos y sus usos en una copia de trabajo del recorte.')
        self.palette_button = self._button('Rampa', QIcon(str(assets / 'rampa_gradiente_modelo2.svg')),
                                          'Cambiar los colores de las categorías de uso del suelo.')
        self.palette_button.setObjectName('HidroCAUMAXClc2000RampButton')
        self._palette_menu = QMenu(self.palette_button)
        self._palette_actions = QActionGroup(self._palette_menu)
        for key, label in PALETTES:
            action = self._palette_menu.addAction(label)
            action.setData(key)
            action.setCheckable(True)
            action.setChecked(key == 'original')
            self._palette_actions.addAction(action)
        self._palette_actions.triggered.connect(lambda action: self.palette_changed.emit(action.data()))
        self.palette_button.setMenu(self._palette_menu)

        self.buffer_check = QCheckBox('Buffer', self._actions)
        self.buffer_check.setToolTip('Mostrar una franja de contexto fuera de la divisoria. '
                                    'La tabla usa la superficie de la cuenca.')
        export_controls = QWidget(self._actions)
        export_layout = QHBoxLayout(export_controls)
        export_layout.setContentsMargins(0, 0, 0, 0)
        export_layout.setSpacing(3)
        export_layout.addWidget(self.export_button)
        export_layout.addWidget(self.buffer_check)

        map_controls = QHBoxLayout()
        map_controls.setSpacing(3)
        map_controls.addWidget(self.clip_button)
        map_controls.addWidget(self.wms_button)
        controls.addLayout(map_controls)
        controls.addWidget(self.palette_button)
        controls.addWidget(export_controls)
        controls.addWidget(self.edit_button)
        self._layout.addWidget(self._actions, 0, 1, Qt.AlignTop | Qt.AlignRight)
        self._side_by_side = True

        self.status_label = QLabel('Pendiente de cálculo.', self)
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setWordWrap(True)
        self._layout.addWidget(self.status_label, 2, 0, 1, 2)
        self.download_label = QLabel(
            f'<a href="{CLC_DATASET_URL}">Descargar GeoPackage oficial CLC2000 del CNIG</a>. '
            'Después, pulsa «Recorte capa CLC» y selecciona el ZIP o GeoPackage descargado.', self)
        self.download_label.setTextFormat(Qt.RichText)
        self.download_label.setOpenExternalLinks(True)
        self.download_label.setWordWrap(True)
        self.download_label.hide()
        self._layout.addWidget(self.download_label, 3, 0, 1, 2)

        self.clip_button.clicked.connect(self.clip_requested.emit)
        self.export_button.clicked.connect(self.export_requested.emit)
        self.edit_button.clicked.connect(self.edit_requested.emit)
        self.buffer_check.toggled.connect(self.buffer_changed.emit)
        self.set_rows(())
        self.set_actions_enabled(clip=False)

    def _button(self, label, icon, tooltip):
        button = QPushButton(icon, label, self._actions)
        button.setIconSize(QSize(16, 16))
        button.setToolTip(tooltip)
        button.setStyleSheet('QPushButton { padding: 1px 3px; min-height: 0px; }')
        return button

    def set_rows(self, rows):
        """Display (code, name, km², percentage) rows in the supplied order."""
        rows = list(rows or ())
        with QSignalBlocker(self.table):
            self.table.clearSelection()
            self.table.setRowCount(len(rows))
            for index, (code, name, area, percent) in enumerate(rows):
                values = ('—' if code is None else str(code), str(name),
                          _surface_text(area), _surface_text(percent))
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setTextAlignment((Qt.AlignLeft | Qt.AlignVCenter) if column == 1 else Qt.AlignCenter)
                    if column == 0 and code is not None:
                        item.setData(Qt.UserRole, str(code))
                    if column == 1:
                        item.setToolTip(value)
                    self.table.setItem(index, column, item)
        self.table.setVisible(bool(rows))
        self._fit_layout()
        self._fit_rows()

    def _fit_rows(self):
        metrics = self.table.fontMetrics()
        width = max(1, self.table.columnWidth(1) - 22)
        visible_height = 0
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 1).text()
            text = metrics.boundingRect(QRect(0, 0, width, 2048), Qt.TextWordWrap, name)
            height = max(metrics.height(), text.height()) + 6
            self.table.setRowHeight(row, height)
            if row < 7:
                visible_height += height
        header_height = self.table.horizontalHeader().sizeHint().height()
        self.table.setFixedHeight(header_height + visible_height + 2 * self.table.frameWidth())

    def set_status(self, text):
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def set_download_visible(self, visible):
        self.download_label.setVisible(visible)

    def set_actions_enabled(self, *, clip=True, export=False, edit=False, buffer=False, palette=False):
        self.clip_button.setEnabled(clip)
        self.export_button.setEnabled(export)
        self.edit_button.setEnabled(edit)
        self.buffer_check.setEnabled(buffer)
        self.palette_button.setEnabled(palette)

    def selected_palette(self):
        return self._palette_actions.checkedAction().data()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_layout()

    def _fit_layout(self):
        header = self.table.horizontalHeader()
        metrics = header.fontMetrics()
        table_width = sum(header.sectionSizeHint(i) for i in (0, 2, 3))
        table_width += metrics.horizontalAdvance('Uso del suelo') + 34 + 2 * self.table.frameWidth()
        required_width = table_width + self._actions.sizeHint().width() + self._layout.spacing()
        side_by_side = self.contentsRect().width() >= required_width + 12
        if side_by_side != self._side_by_side:
            self._side_by_side = side_by_side
            self._layout.removeWidget(self.table)
            self._layout.removeWidget(self._actions)
            self._layout.addWidget(self.table, 0, 0, 1, 1 if side_by_side else 2, Qt.AlignTop)
            row, column = (0, 1) if side_by_side else (1, 0)
            self._layout.addWidget(self._actions, row, column, 1, 1 if side_by_side else 2,
                                   Qt.AlignTop | Qt.AlignRight)
