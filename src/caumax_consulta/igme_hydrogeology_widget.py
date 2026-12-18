"""Basin permeability table and qualitative interpretation."""

from html import escape
from math import isfinite
from pathlib import Path

from qgis.PyQt.QtCore import QRect, QSize, Qt, QSignalBlocker, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QCheckBox, QGridLayout, QGroupBox, QHeaderView, QLabel, QPushButton, QSizePolicy,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)


def _surface(value):
    if value is None or not isfinite(value):
        return '—'
    if 0 < value < .005:
        return '<0,01'
    return (f'{value:,.2f}'.rstrip('0').rstrip('.')
            .replace(',', '\N{NARROW NO-BREAK SPACE}').replace('.', ','))


class IgmeHydrogeologyWidget(QGroupBox):
    clip_requested = pyqtSignal()
    export_requested = pyqtSignal()
    buffer_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__('Permeabilidad de la cuenca · IGME 1:200.000', parent)
        self.setObjectName('HidroCAUMAXHidrogeologiaIGME')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 5)
        layout.setSpacing(4)

        self.table = QTableWidget(0, 5, self)
        self.table.setObjectName('HidroCAUMAXHidrogeologiaTabla')
        self.table.setHorizontalHeaderLabels(
            ('Código', 'Denominación', 'Descripción', 'Superficie\n(km²)', 'Superficie\n(%)'))
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideRight)
        self.table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(0)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self._row_timer = QTimer(self)
        self._row_timer.setSingleShot(True)
        self._row_timer.timeout.connect(self._fit_rows)
        header.sectionResized.connect(lambda *_: self._row_timer.start(0))
        layout.addWidget(self.table)

        self.status_label = QLabel(self)
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        toolbar = QWidget(self)
        toolbar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._actions = QGridLayout(toolbar)
        self._actions.setContentsMargins(0, 0, 0, 0)
        self._actions.setSpacing(4)
        self._actions_columns = None
        layout.addWidget(toolbar)
        self.clip_button = self._button('Recorte capa IGME', 'recorte_hysogs.svg',
                                       'Mostrar el recorte de permeabilidad de la divisoria activa. Vuelve a pulsar '
                                       'para retirarlo y borrar la copia de trabajo si no está guardada ni en uso.')
        self.export_button = self._button('Exportar capa IGME', 'exportar_po_modelo2.svg',
                                         'Guardar el recorte estricto de la divisoria como GeoPackage.')
        self.buffer_check = QCheckBox('Buffer', self)
        self.buffer_check.setToolTip('Mostrar 500 m de contexto fuera de la divisoria. '
                                    'La tabla y la exportación usan el recorte estricto.')
        self.clip_button.clicked.connect(lambda: self.clip_requested.emit())
        self.export_button.clicked.connect(lambda: self.export_requested.emit())
        self.buffer_check.toggled.connect(self.buffer_changed.emit)

        self._summary_box = QGroupBox('Interpretación hidrogeológica de la permeabilidad', self)
        summary_layout = QVBoxLayout(self._summary_box)
        summary_layout.setContentsMargins(6, 4, 6, 5)
        self.summary_label = QLabel(self._summary_box)
        self.summary_label.setTextFormat(Qt.PlainText)
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        summary_layout.addWidget(self.summary_label)
        layout.addWidget(self._summary_box)

        self.set_rows(())
        self.set_summary('')
        self.set_status('Pendiente de cálculo.')
        self.set_actions_enabled(clip=False)

    def _button(self, label, asset, tooltip):
        icon = QIcon(str(Path(__file__).parent / 'assets' / asset))
        button = QPushButton(icon, label, self)
        button.setIconSize(QSize(16, 16))
        button.setToolTip(tooltip)
        button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
        return button

    def set_rows(self, rows):
        """Display (code, name, description, area in km², percentage) rows."""
        rows = list(rows)
        with QSignalBlocker(self.table):
            self.table.clearSelection()
            self.table.setRowCount(len(rows))
            for index, (code, name, description, area, percent) in enumerate(rows):
                values = tuple('—' if val is None or val == '' else str(val)
                               for val in (code, name, description)) + (_surface(area), _surface(percent))
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(value)
                    cell.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter if column in (1, 2) else Qt.AlignCenter)
                    if column == 0 and code:
                        cell.setData(Qt.UserRole, str(code))
                    if column in (0, 1, 2):
                        cell.setToolTip(f'<qt>{escape(value).replace(chr(10), "<br/>")}</qt>')
                    self.table.setItem(index, column, cell)
        self.table.setVisible(bool(rows))
        self._fit_columns()

    def set_summary(self, text):
        compact = '\n'.join(line for line in (text or '').splitlines() if line.strip())
        self.summary_label.setText(compact)
        self._summary_box.setVisible(bool(compact))

    def set_status(self, text):
        self.status_label.setText(text or '')
        self.status_label.setVisible(bool(text))

    def set_actions_enabled(self, *, clip=True, export=False, buffer=False):
        self.clip_button.setEnabled(clip)
        self.export_button.setEnabled(export)
        self.buffer_check.setEnabled(buffer)

    def set_buffer(self, checked):
        with QSignalBlocker(self.buffer_check):
            self.buffer_check.setChecked(checked)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_columns()

    def _fit_columns(self):
        header = self.table.horizontalHeader()
        metrics = header.fontMetrics()
        code = metrics.horizontalAdvance('Código') + 12
        header.resizeSection(0, code)
        width = self.contentsRect().width() - 12
        header.resizeSection(1, max(metrics.horizontalAdvance('Denominación') + 8, min(225, round(width * .26))))
        self._fit_actions(width)
        self._row_timer.start(0)

    def _fit_actions(self, width):
        controls = (self.clip_button, self.export_button, self.buffer_check)
        sizes = tuple(control.sizeHint().width() for control in controls)
        for columns in (3, 2, 1):
            needed = sum(max(sizes[i::columns]) for i in range(columns)) + (columns - 1) * 4
            if width >= needed:
                break
        if columns == self._actions_columns:
            return
        self._actions_columns = columns
        self._actions.setColumnStretch(0, 1)
        for control in controls:
            self._actions.removeWidget(control)
        for index, control in enumerate(controls):
            row, column = divmod(index, columns)
            self._actions.addWidget(control, row, column + 1, Qt.AlignRight)

    def _fit_rows(self):
        metrics = self.table.fontMetrics()
        visible_height = 0
        for row in range(self.table.rowCount()):
            height = metrics.height()
            for column in (1, 2):
                width = max(1, self.table.columnWidth(column) - 16)
                text = self.table.item(row, column).text()
                bounds = metrics.boundingRect(QRect(0, 0, width, 2048), Qt.TextWordWrap, text)
                height = max(height, min(bounds.height(), metrics.lineSpacing() * 3))
            self.table.setRowHeight(row, height + 6)
            if row < 7:
                visible_height += height + 6
        header_height = self.table.horizontalHeader().sizeHint().height()
        self.table.setFixedHeight(header_height + visible_height + 2 * self.table.frameWidth())
