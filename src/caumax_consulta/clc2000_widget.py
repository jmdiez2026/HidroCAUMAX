"""Controls and area summary for the CLC2000 vector crop."""
from math import ceil
from pathlib import Path

from qgis.PyQt.QtCore import QRect, QSignalBlocker, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon
from qgis.PyQt.QtWidgets import (
    QActionGroup, QCheckBox, QGridLayout, QGroupBox, QHeaderView, QLabel,
    QMenu, QPushButton, QSizePolicy, QStyle, QStyleOptionToolButton, QStylePainter,
    QTableWidget, QTableWidgetItem, QToolButton, QWidget,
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


# Change only this filename to select another of the three WMS designs.
_WMS_ICON = 'wms_globe.svg'


class _LeftAlignedWmsButton(QToolButton):
    """Keep the native split-menu behaviour and align its label at the left."""

    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        button_rect = self.style().subControlRect(
            QStyle.CC_ToolButton, option, QStyle.SC_ToolButton, self)
        text, icon, icon_size = option.text, option.icon, option.iconSize
        option.text = ''
        option.icon = QIcon()
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.CC_ToolButton, option)
        left = button_rect.left() + 5
        if not icon.isNull():
            pixmap = icon.pixmap(icon_size, QIcon.Normal if self.isEnabled() else QIcon.Disabled)
            icon_rect = QRect(left, button_rect.top(), icon_size.width(), button_rect.height())
            self.style().drawItemPixmap(painter, icon_rect, Qt.AlignCenter, pixmap)
            left += icon_size.width() + 4
        painter.setPen(QColor('#ffffff' if self.isEnabled() else '#d3dfd5'))
        text_rect = QRect(left, button_rect.top(),
                          max(0, button_rect.right() - left - 2), button_rect.height())
        painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter, text)


class Clc2000Widget(QGroupBox):
    clip_requested = pyqtSignal()
    export_requested = pyqtSignal()
    edit_requested = pyqtSignal()
    buffer_changed = pyqtSignal(bool)
    palette_changed = pyqtSignal(str)
    wms_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__('Usos del suelo CLC2000 (1:100.000)', parent)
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
        self.table.verticalHeader().setMinimumSectionSize(0)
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
        controls = QGridLayout(self._actions)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(2)
        assets = Path(__file__).parent / 'assets'
        self.clip_button = self._button('Recortar', QIcon(str(assets / 'recorte_hysogs.svg')),
                                       'Mostrar el recorte CLC2000 de la divisoria activa. Vuelve a pulsar '
                                       'para retirarlo y borrar la copia de trabajo si no está guardada ni en uso.')
        self.wms_button = _LeftAlignedWmsButton(self._actions)
        self.wms_button.setObjectName('HidroCAUMAXClc2000WmsButton')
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
        self.wms_button.setIcon(QgsApplication.getThemeIcon('mActionAddWmsLayer.svg'))
        self.wms_button.ensurePolished()
        original_width = self.wms_button.sizeHint().width()
        self.wms_button.setIcon(QIcon(str(assets / _WMS_ICON)))
        arrow_path = (assets / 'wms_arrow.svg').as_posix()
        self.wms_button.setStyleSheet(
            'QToolButton { background-color: #16532b; color: white; '
            'border: 1px solid #0e3c1f; border-radius: 3px; padding: 1px 3px; min-height: 0px; } '
            'QToolButton:hover { background-color: #206b39; } '
            'QToolButton:pressed { background-color: #0e3c1f; } '
            'QToolButton::menu-button { border-left: 1px solid #43805a; width: 15px; } '
            f'QToolButton::menu-arrow {{ image: url("{arrow_path}"); width: 8px; height: 6px; }}')
        self.wms_button.setMinimumWidth(max(ceil(original_width * 1.10),
                                            self.wms_button.sizeHint().width()))
        self.wms_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.wms_button.setToolTip('Mostrar la cubierta terrestre como mapa WMS de referencia. '
                                   'La tabla y la edición usan los polígonos CLC2000.')
        self.export_button = self._button('Exportar',
                                         QIcon(str(assets / 'exportar_po_modelo2.svg')),
                                         'Guardar los polígonos del recorte CLC2000.')
        self.edit_button = self._button('Editar capa', QgsApplication.getThemeIcon('mActionToggleEditing.svg'),
                                       'Editar los polígonos y sus usos en una copia de trabajo del recorte.')
        self._palette_menu = QMenu(self)
        self._palette_actions = QActionGroup(self._palette_menu)
        for key, label in PALETTES:
            action = self._palette_menu.addAction(label)
            action.setData(key)
            action.setCheckable(True)
            action.setChecked(key == 'original')
            self._palette_actions.addAction(action)
        self._palette_actions.triggered.connect(lambda action: self.palette_changed.emit(action.data()))

        self.buffer_check = QCheckBox('Buffer', self._actions)
        self.buffer_check.setToolTip('Mostrar una franja de contexto fuera de la divisoria. '
                                    'La tabla usa la superficie de la cuenca.')
        # A single narrow column leaves the remaining horizontal space to the
        # land-use names. Buffer belongs to the crop, not to the export.
        self._buttons = (self.wms_button, self.clip_button, self.buffer_check,
                         self.export_button, self.edit_button)
        self._action_columns = None
        self._place_buttons(1)
        self._layout.addWidget(self._actions, 0, 1, Qt.AlignTop | Qt.AlignRight)
        self._side_by_side = True

        self.status_label = QLabel('Pendiente de cálculo.', self)
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setWordWrap(True)
        from .layer_transparency import LayerTransparency
        self.transparency = LayerTransparency(self, "CLC2000", 37)
        self._layout.addWidget(self.transparency, 2, 0, 1, 2)
        self._layout.addWidget(self.status_label, 3, 0, 1, 2)
        self.source_label = QLabel(self)
        self.source_label.setTextFormat(Qt.RichText)
        self.source_label.setOpenExternalLinks(True)
        self.source_label.setWordWrap(True)
        self.source_label.hide()
        self._layout.addWidget(self.source_label, 5, 0, 1, 2)
        self.set_source_link('CLC2000 España · IGN v2 · MiraMon', CLC_DATASET_URL)
        self.download_label = QLabel(
            f'<a href="{CLC_DATASET_URL}">Descargar GeoPackage oficial CLC2000 del CNIG</a>. '
            'Después, pulsa «Recortar» y selecciona el ZIP o GeoPackage descargado.', self)
        self.download_label.setTextFormat(Qt.RichText)
        self.download_label.setOpenExternalLinks(True)
        self.download_label.setWordWrap(True)
        self.download_label.hide()
        self._layout.addWidget(self.download_label, 4, 0, 1, 2)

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
        button.setStyleSheet('QPushButton { text-align: left; padding: 1px 3px; min-height: 0px; }')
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
        self.table.setVisible(bool(rows) and not hasattr(self.table, "linked_view"))
        self._fit_layout()
        self._fit_rows()

    def _fit_rows(self):
        metrics = self.table.fontMetrics()
        # Account for the delegate's text margins instead of discarding a
        # fixed 22 px from the expanding land-use column.
        margin = self.table.style().pixelMetric(QStyle.PM_FocusFrameHMargin, None, self.table)
        width = max(1, self.table.columnWidth(1) - 2 * (margin + 1) - 1)
        visible_height = 0
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 1).text()
            text = metrics.boundingRect(QRect(0, 0, width, 2048), Qt.TextWordWrap, name)
            height = max(metrics.height(), text.height()) + 3
            self.table.setRowHeight(row, height)
            if row < 7:
                visible_height += height
        header_height = self.table.horizontalHeader().sizeHint().height()
        self.table.setFixedHeight(header_height + visible_height + 2 * self.table.frameWidth())

    def set_source_link(self, label, url):
        from html import escape
        self._source_url = url
        self.source_label.setText(f'Fuente: <a href="{escape(url, quote=True)}">{escape(label)}</a>')

    def set_status(self, text):
        self.status_label.setText(text)
        if text.startswith('Fuente:') and hasattr(self, '_source_url'):
            self.set_source_link(text.partition(':')[2].strip(), self._source_url)
        self.status_label.setVisible(bool(text) and not (
            hasattr(self.table, 'linked_view') and text.startswith('Fuente:')))

    def set_download_visible(self, visible):
        self.download_label.setVisible(visible)

    def set_actions_enabled(self, *, clip=True, export=False, edit=False, buffer=False, palette=False):
        self.clip_button.setEnabled(clip)
        self.export_button.setEnabled(export)
        self.edit_button.setEnabled(edit)
        self.buffer_check.setEnabled(buffer)
        self._palette_menu.setEnabled(palette)

    def selected_palette(self):
        return self._palette_actions.checkedAction().data()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_layout()

    def _place_buttons(self, columns):
        if self._action_columns == columns:
            return
        self._action_columns = columns
        grid = self._actions.layout()
        while grid.count():
            grid.takeAt(0)
        for index, control in enumerate(self._buttons):
            align = Qt.AlignLeft if control in (self.wms_button, self.buffer_check) else Qt.Alignment()
            grid.addWidget(control, index // columns, index % columns, align)

    def use_combined_table(self, table):
        """Keep CLC keys and selection signals available behind the combined Po table."""
        self.table.linked_view = table
        self._layout.setSpacing(2)
        self.transparency.layout().setSpacing(2)
        self.transparency.slider.setMinimumWidth(38)
        self.wms_button.setIconSize(QSize(14, 14))
        self.wms_button.setMinimumWidth(self.wms_button.sizeHint().width())
        for button in (self.clip_button, self.edit_button, self.export_button):
            button.setStyleSheet('QPushButton {padding: 1px 2px; min-height: 0px;}')
            button.setIconSize(QSize(14,14))
        self.clip_button.ensurePolished()
        self.wms_button.setFixedHeight(self.clip_button.sizeHint().height())
        # The compact land-cover cards are reference/clip controls only.
        # Keep the existing export/edit signals available to legacy views.
        self._buttons = (self.wms_button, self.clip_button, self.buffer_check)
        self._action_columns = None
        self.export_button.hide()
        self.edit_button.hide()
        self.source_label.show()
        self.set_status(self.status_label.text())
        self.table.hide()
        self._layout.removeWidget(self._actions)
        self._layout.addWidget(self._actions, 0, 0, 1, 2, Qt.AlignLeft)
        self._fit_layout()

    def fit_combined_controls(self, width):
        widths = [button.sizeHint().width() for button in self._buttons]
        for columns in (3, 2, 1):
            required = sum(max(widths[c::columns]) for c in range(columns))
            if required + (columns - 1) * 2 + 12 <= width:
                break
        self._place_buttons(columns)

    def _fit_layout(self):
        if hasattr(self.table, 'linked_view'):
            self.fit_combined_controls(self.contentsRect().width())
            return
        header = self.table.horizontalHeader()
        metrics = header.fontMetrics()
        table_width = sum(header.sectionSizeHint(i) for i in (0, 2, 3))
        table_width += metrics.horizontalAdvance('Uso del suelo') + 18 + 2 * self.table.frameWidth()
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
