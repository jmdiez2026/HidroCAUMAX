"""One climate comparison section, linked only to the active rational basin."""
from pathlib import Path
from uuid import uuid4
import json
from osgeo import gdal

from qgis.PyQt.QtCore import QEvent, QSize, Qt, QTimer, pyqtSlot
from qgis.PyQt.QtGui import QColor, QIcon, QPainter
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QBoxLayout, QCheckBox, QDialog, QFileDialog, QGridLayout, QGroupBox,
    QHeaderView, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QProgressBar, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer, QgsTask

from .basin_hydrology import basin_fingerprint
from .climate_cedex import SCENARIOS, HORIZONS, period_anchors, resolve_sources, factor_raster, factor_statistics
from .climate_cedex import resolve_complete_sources, complete_factor_statistics, coverage_notice
from .climate_coverage import BASIS, resolve_operational_sources, operational_factor_statistics
from .climate_cedex_style import DEFAULT_RAMP, apply_ccc_style
from .po_clip import (CLIP_VIEW_FILES_PROPERTY, PoClipTask, discard_crop_output,
                      export_clipped_raster, publish_clipped_raster)
from .storage_layout import results_directory
from .working_crops import retire_working_crop, track_working_crop
from .map_canvas import register_layer

OWNER = 'HidroCAUMAX/climate_ccc'
TITLE = 'Efecto del Cambio Climático (CEDEX)'
_APPLICATION_LABELS = (('Aplicar Ccc al', 'Método Racional'), ('Restaurar Ccc', '= 0,00 %'))


class _ClimateTableHeader(QHeaderView):
    def paintSection(self, painter, rect, logical_index):
        super().paintSection(painter, rect, logical_index)
        if logical_index == 1:
            painter.fillRect(rect.right() - 2, rect.top(), 3, rect.height(), QColor('#17365D'))


class _ClimateAlternativesTable(QTableWidget):
    """Keep scenario separation visible without adding selectable data rows."""
    scenario_boundaries = ()

    def __init__(self, *args):
        super().__init__(*args)
        self.setHorizontalHeader(_ClimateTableHeader(Qt.Horizontal, self))

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        for row in self.scenario_boundaries:
            if 0 < row < self.rowCount():
                y = self.rowViewportPosition(row)
                painter.fillRect(0, y - 1, self.viewport().width(), 3, QColor('#17365D'))
        if self.columnCount() > 1:
            x = self.columnViewportPosition(1) + self.columnWidth(1) - 3
            painter.fillRect(x, 0, 3, self.viewport().height(), QColor('#17365D'))
        painter.end()


def _number(value, digits=2):
    return f'{float(value):.{digits}f}'.replace('.', ',')


def _layer_name(record, clipped=False):
    origin = 'CEDEX + estimación' if record.get('estimated_fraction', 0.) > 1e-8 else 'CEDEX'
    return (f"HidroCAUMAX · Ccc {origin} · {record['rcp']} · {record['horizon']} · "
            f"T={record['period']:g}" + (' · Recorte cuenca' if clipped else '')
            + (' · Editado' if clipped and record.get('edited') else ''))


class ClimateAlternativesTask(QgsTask):
    def __init__(self, analysis, period, alternatives, cache, output, callback):
        super().__init__('HidroCAUMAX: alternativas Ccc CEDEX', QgsTask.CanCancel)
        self.analysis, self.period, self.alternatives = analysis, period, tuple(alternatives)
        self.cache, self.output, self.callback = Path(cache), Path(output), callback
        self.fingerprint = basin_fingerprint(analysis)
        self.records = []
        self.generated = []
        self.error = ''

    def run(self):
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
            self.output.mkdir(parents=True, exist_ok=True)
            for i, (rcp, horizon) in enumerate(self.alternatives):
                if self.isCanceled():
                    return False
                record = dict(rcp=rcp, horizon=horizon, period=self.period,
                              fingerprint=self.fingerprint, edited=False)
                path = self.output / ('Ccc_' + uuid4().hex + '.tif')
                try:
                    significant_sources = resolve_sources(None, self.cache, rcp, horizon, self.period,
                                                          cancelled=self.isCanceled)
                    official_sources = resolve_complete_sources(rcp, horizon, self.period, cancelled=self.isCanceled)
                    sources, provenance = resolve_operational_sources(rcp, horizon, self.period, cancelled=self.isCanceled)
                    factor_raster(sources, path, period=self.period, rcp=rcp, horizon=horizon,
                                  cancelled=self.isCanceled, data_basis=BASIS)
                    self.generated.append(path)
                    record.update(operational_factor_statistics(self.analysis, path, significant_sources, official_sources, provenance,
                        period=self.period, rcp=rcp, horizon=horizon, cancelled=self.isCanceled))
                    record.update(path=str(path), sources=[source for source, _ in sources])
                    dataset = gdal.Open(str(path), gdal.GA_Update)
                    dataset.SetMetadataItem('HIDROCAUMAX_CCC_COVERAGE', json.dumps({
                        key: record[key] for key in ('significant_fraction', 'non_significant_fraction',
                        'estimated_fraction', 'official_fraction', 'spatial_methods',
                        'spatial_cv_rmse_percent', 'spatial_max_distance_km')}, ensure_ascii=False))
                    dataset.SetMetadataItem('HIDROCAUMAX_CCC_NOTICE', coverage_notice(record))
                    dataset = None
                except InterruptedError:
                    return False
                except Exception as error:
                    record['error'] = str(error)
                    discard_crop_output(path)
                    if path in self.generated:
                        self.generated.remove(path)
                self.records.append(record)
                self.setProgress(100.0 * (i + 1) / len(self.alternatives))
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def discard(self):
        for path in self.generated:
            discard_crop_output(path)
        self.generated.clear()

    def finished(self, success):
        self.callback(self, success)


class ClimateCedexPanel(QGroupBox):
    """Show CEDEX alternatives and, in the rational dialog, apply one explicitly."""
    def __init__(self, owner, parent=None, *, rational_application=True, show_catalogue_method=True,
                 inline_application=False):
        super().__init__(TITLE, parent)
        self.setObjectName('HidroCAUMAXClimateCedex')
        self.owner = owner
        self.rational_application = bool(rational_application)
        self._disposed = False
        self._identity = None
        self._fingerprint_analysis = None
        self._fingerprint = None
        self._period_reader = self._apply_handler = self._selection_reader = None
        self._ready_reader = None
        self._task = self._crop_task = self._edit_task = self._editor = None
        self._records = []
        self._active = None
        self._clip_path = self._clip_digest = None
        self._source_layer_id = self._clip_layer_id = None
        self._token = uuid4().hex
        self._request_key = None
        self._button_heights = {}
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.setInterval(250)
        self._auto_timer.timeout.connect(self._calculate)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.context = QLabel(self)
        self.context.setWordWrap(True)
        layout.addWidget(self.context)
        catalogue_note = 'Tasas de cambio de cuantil por Cambio Climático (Ccc) del CEDEX'
        if show_catalogue_method:
            catalogue_note += ' (SQRT, alfa=0,10)'
        self.catalogue_note = QLabel(catalogue_note, self)
        self.catalogue_note.setObjectName('HidroCAUMAXClimateCccCatalogueNote')
        self.catalogue_note.setWordWrap(True)
        layout.addWidget(self.catalogue_note)
        options = QGridLayout()
        options.setHorizontalSpacing(5)
        options.setVerticalSpacing(3)
        options.addWidget(QLabel('Escenarios RCP', self), 0, 0)
        scenario_row = QHBoxLayout()
        scenario_row.setSpacing(8)
        self.scenarios = {}
        for rcp in SCENARIOS:
            box = QCheckBox(rcp, self)
            box.setChecked(True)
            box.toggled.connect(self.refresh_context)
            scenario_row.addWidget(box)
            self.scenarios[rcp] = box
        scenario_row.addStretch()
        options.addLayout(scenario_row, 0, 1)
        options.addWidget(QLabel('Horizontes', self), 1, 0)
        horizon_row = QHBoxLayout()
        horizon_row.setSpacing(8)
        self.horizons = {}
        for horizon in HORIZONS:
            box = QCheckBox(horizon, self)
            box.setChecked(True)
            box.toggled.connect(self.refresh_context)
            horizon_row.addWidget(box)
            self.horizons[horizon] = box
        horizon_row.addStretch()
        options.addLayout(horizon_row, 1, 1)
        options.setColumnStretch(1, 1)
        layout.addLayout(options)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.table = _ClimateAlternativesTable(0, 4, self)
        self.table.setHorizontalHeaderLabels(['RCP', 'Horizonte', 'Ccc (%)', 'Área válida (%)'])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.horizontalHeader().setMinimumSectionSize(35)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.verticalHeader().setMinimumSectionSize(18)
        self.table.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._controls)
        comparison = QHBoxLayout()
        self._comparison_layout = comparison
        comparison.setSpacing(8)
        table_column = QVBoxLayout()
        table_column.setSpacing(4)
        table_column.addWidget(self.table, 0, Qt.AlignLeft | Qt.AlignTop)
        comparison.addLayout(table_column)
        self.application_controls = QWidget(self)
        choices = QVBoxLayout(self.application_controls)
        choices.setContentsMargins(0, 0, 0, 0)
        choices.setSpacing(4)
        self.application_hint = QLabel(
            'Seleccione en la tabla el escenario para aplicar al cálculo del Método Racional '
            'y pulse el botón «Aplicar Ccc al Método Racional».',
            self.application_controls)
        self.application_hint.setWordWrap(True)
        self.application_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        self.application_hint.setStyleSheet(
            'QLabel { background-color: #1F5A85; color: white; border: 1px solid #17365D; '
            'border-radius: 3px; padding: 6px; }')
        choices.addWidget(self.application_hint)
        self.apply = QPushButton(' '.join(_APPLICATION_LABELS[0]), self.application_controls)
        self.apply.clicked.connect(self._apply)
        self.reset = QPushButton(' '.join(_APPLICATION_LABELS[1]), self.application_controls)
        self.reset.clicked.connect(self._reset)
        self._application_buttons = None
        if inline_application:
            buttons = self._application_buttons = QVBoxLayout()
            buttons.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            buttons.setSpacing(4)
            buttons.addWidget(self.apply, 0, Qt.AlignLeft | Qt.AlignTop)
            buttons.addWidget(self.reset, 0, Qt.AlignLeft | Qt.AlignTop)
            choices.addLayout(buttons)
        else:
            choices.addWidget(self.apply)
            choices.addWidget(self.reset)
        choices.addStretch()
        comparison.addWidget(self.application_controls, 1)
        layout.addLayout(comparison)

        self.layer_tools = QWidget(self)
        tools = QHBoxLayout(self.layer_tools)
        tools.setObjectName('HidroCAUMAXClimateCccToolRow')
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(4)
        assets = Path(__file__).parent / 'assets'
        self.clip = QPushButton('Recortar', self.layer_tools)
        self.export = QPushButton('Exportar', self.layer_tools)
        self.edit = QPushButton('Editar ráster', self.layer_tools)
        self.clip.setObjectName('HidroCAUMAXClimateCccClipButton')
        self.export.setObjectName('HidroCAUMAXClimateCccExportButton')
        self.edit.setObjectName('HidroCAUMAXClimateCccEditButton')
        for button, asset in (
                (self.clip, 'recorte_pd_modelo2.svg'),
                (self.export, 'exportar_pd_modelo3.svg'),
                (self.edit, 'editar_raster.svg')):
            button.setIcon(QIcon(str(assets / asset)))
            button.setIconSize(QSize(16, 16))
            button.setFixedHeight(24)
            button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
            button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        tools.addWidget(self.clip, 0, Qt.AlignVCenter)
        tools.addWidget(self.export, 0, Qt.AlignVCenter)
        tools.addWidget(self.edit, 0, Qt.AlignVCenter)
        tools.addStretch()
        self.clip.clicked.connect(self._clip)
        self.export.clicked.connect(self._export)
        self.edit.clicked.connect(self._edit)
        table_column.addWidget(self.layer_tools, 0, Qt.AlignLeft)
        table_column.addStretch()
        self.tool_row = tools
        if not self.rational_application:
            self.application_controls.hide()
            self.layer_tools.hide()
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        self._timer = QTimer(self)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self.refresh_context)
        self._timer.start()
        self.refresh_context()
        QTimer.singleShot(0, self._compact_controls)

    def _compact_controls(self):
        if self._disposed:
            return
        for button in (self.apply, self.reset, self.clip, self.export, self.edit):
            button.ensurePolished()
            previous = max(button.fontMetrics().height() + 6, round(button.sizeHint().height() * .8))
            height = max(button.fontMetrics().height() + 3, round(previous * .9))
            button.setStyleSheet('QPushButton { padding: 0px 6px; '
                                f'min-height: {height - 2}px; max-height: {height - 2}px; }}')
            button.setFixedHeight(height)
            button.setFixedWidth(button.fontMetrics().horizontalAdvance(button.text()) + 16)
            self._button_heights[button] = height
        self.application_controls.setMinimumWidth(max(self.apply.width(), self.reset.width()))
        self._fit_tool_row()
        self._fit_table()

    def _fit_compact_sizes(self):
        if self._disposed:
            return
        # QGIS changes the inherited font when fitting the rainfall tab.
        # Qt stylesheet polish can then reset a button's explicit minimum.
        for button, height in self._button_heights.items():
            if self._application_buttons is not None and button in (self.apply, self.reset):
                continue
            button.setFixedHeight(max(height, round((button.fontMetrics().height() + 6) * .9)))
            button.setFixedWidth(button.fontMetrics().horizontalAdvance(button.text()) + 16)
        if self._application_buttons is None:
            self.application_controls.setMinimumWidth(max(self.apply.width(), self.reset.width()))
        self._fit_tool_row()
        self._fit_table()

    def _fit_tool_row(self):
        buttons = (self.clip, self.export, self.edit)
        height = max(24, *(button.fontMetrics().height() + 4 for button in buttons))
        for button in buttons:
            button.setFixedSize(button.fontMetrics().horizontalAdvance(button.text())
                                + button.iconSize().width() + 24, height)
        self.layer_tools.setFixedSize(sum(button.width() for button in buttons)
                                     + self.tool_row.spacing() * (len(buttons) - 1), height)
        self.tool_row.invalidate()
        self.tool_row.activate()

    def _fit_application_buttons(self, available):
        layout = self._application_buttons
        buttons = (self.apply, self.reset)
        metrics = tuple(button.fontMetrics() for button in buttons)
        full_labels = tuple(' '.join(parts) for parts in _APPLICATION_LABELS)
        full_widths = tuple(metric.horizontalAdvance(label) + 16
                            for metric, label in zip(metrics, full_labels))
        wrapped_widths = tuple(max(map(metric.horizontalAdvance, parts)) + 16
                               for metric, parts in zip(metrics, _APPLICATION_LABELS))
        full_row = sum(full_widths) + layout.spacing()
        wrapped_row = sum(wrapped_widths) + layout.spacing()
        wrap = wrapped_row <= available < full_row
        labels = tuple('\n'.join(parts) for parts in _APPLICATION_LABELS) if wrap else full_labels
        widths, row_width = (wrapped_widths, wrapped_row) if wrap else (full_widths, full_row)
        height = max(max(self._button_heights[button], round((metric.height() + 6) * .9))
                     for button, metric in zip(buttons, metrics))
        if wrap:
            height += max(metric.lineSpacing() for metric in metrics)
        for button, label, width in zip(buttons, labels, widths):
            if button.text() != label:
                button.setText(label)
            style = ('QPushButton { padding: 0px 6px; '
                     f'min-height: {height - 2}px; max-height: {height - 2}px; }}')
            if button.styleSheet() != style:
                button.setStyleSheet(style)
            button.setFixedSize(width, height)
        direction = QBoxLayout.LeftToRight if available >= row_width else QBoxLayout.TopToBottom
        if layout.direction() != direction:
            layout.setDirection(direction)
        minimum_width = max(full_widths)
        self.application_controls.setMinimumWidth(minimum_width)
        return minimum_width, row_width

    def _fit_comparison(self):
        if not hasattr(self, 'layer_tools') or self._disposed:
            return
        margins, contents = self.layout().contentsMargins(), self.contentsMargins()
        outer_width = margins.left() + margins.right() + contents.left() + contents.right()
        available = self.width() - outer_width
        left_width = max(self.table.width(), self.layer_tools.width() if self.rational_application else 0)
        right_width = self.application_controls.minimumSizeHint().width() if self.rational_application else 0
        comparison_right_width = right_width
        if self.rational_application and self._application_buttons is not None and self._button_heights:
            right_width, comparison_right_width = self._fit_application_buttons(available)
        self.setMinimumWidth(max(left_width, right_width) + outer_width)
        required = left_width + comparison_right_width + (self._comparison_layout.spacing() if right_width else 0)
        direction = (QBoxLayout.LeftToRight if available >= required
                     else QBoxLayout.TopToBottom)
        if self._comparison_layout.direction() != direction:
            self._comparison_layout.setDirection(direction)
        self.setMinimumHeight(max(self.layout().minimumSize().height(),
                                  self.layout().totalHeightForWidth(self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_comparison()

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() in (QEvent.FontChange, QEvent.StyleChange)
                and getattr(self, '_button_heights', None)):
            QTimer.singleShot(0, self._fit_compact_sizes)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._fit_compact_sizes)

    def _fit_table(self):
        height = max(18, self.table.fontMetrics().height() + 4)
        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, height)
        self.table.resizeColumnsToContents()
        for column in range(self.table.columnCount()):
            factor = 1.21 if column < 3 else 1.10
            self.table.setColumnWidth(column, round(self.table.columnWidth(column) * factor))
        self.table.setFixedSize(
            self.table.horizontalHeader().length() + 2 * self.table.frameWidth(),
            self.table.horizontalHeader().sizeHint().height()
            + max(1, self.table.rowCount()) * height + 2 * self.table.frameWidth())
        self._fit_comparison()

    def set_link(self, read_period, apply_record, read_selection, read_ready=None):
        self._period_reader = read_period
        self._apply_handler = apply_record
        self._selection_reader = read_selection
        self._ready_reader = read_ready
        self.refresh_context()

    def _calculation_ready(self):
        try:
            return self._ready_reader is None or bool(self._ready_reader())
        except (AttributeError, RuntimeError, TypeError):
            return False

    def _context(self):
        owner = self.owner
        analysis = getattr(owner, 'analysis', None)
        if (analysis is None or getattr(owner, '_disposed', False)
                or getattr(owner, '_delineation_cleared', False)
                or getattr(owner, '_resolution_pending', False)
                or getattr(owner, '_surface_pending', False)
                or getattr(owner, '_task', None) is not None
                or not getattr(owner, '_surface_valid', True)):
            return None
        try:
            period = float(self._period_reader() if self._period_reader
                           else getattr(owner.query, 'period', None))
            if period > 500:
                return None
            period_anchors(period)
            if analysis is not self._fingerprint_analysis:
                self._fingerprint = basin_fingerprint(analysis)
                self._fingerprint_analysis = analysis
            return analysis, period, self._fingerprint
        except (AttributeError, TypeError, ValueError, RuntimeError):
            return None

    def _read_selection(self):
        try:
            if self._selection_reader:
                return self._selection_reader()
            return ((getattr(self.owner.query, 'rational_context', None) or {})
                    .get('flow_result') or {}).get('climate_change')
        except (AttributeError, RuntimeError, TypeError):
            return None

    def refresh_context(self, *args):
        if self._disposed:
            return
        context = self._context()
        key = (context[1], context[2], context[0].cell_width,
               context[0].cell_height) if context else None
        if key != self._identity:
            self._identity = key
            self._cancel(clear=True)
            self._remove_active_layers()
            self._discard_unused()
            self._records = []
            self._active = self._clip_path = self._clip_digest = None
            self.table.setRowCount(0)
            self._set_status('')
        if context:
            self.context.hide()
            analysis, period, _ = context
            anchors = period_anchors(period)
            anchor_text = (' · T de origen: ' + '/'.join(str(t) for t, _ in anchors))
            self.context.setText(f'T de CAUMAX: {period:g} años · MDT activo: '
                                 f'{analysis.cell_width:g} × {analysis.cell_height:g} m' + anchor_text)
        else:
            self.context.show()
            self.context.setText('Se necesita una cuenca activa válida y T de CAUMAX entre 10 y 500 años. '
                                 'No se extrapola para T < 10 ni se aplica Ccc en modo MCO.')
        if not self._read_selection() and self._active is not None:
            self._remove_active_layers()
            self._active = self._clip_path = self._clip_digest = None
        self._controls()
        self._schedule_calculation(context)

    def _schedule_calculation(self, context):
        alternatives = tuple(self._alternatives())
        key = (self._identity, alternatives) if context and alternatives else None
        if key == self._request_key:
            return
        self._request_key = key
        self._auto_timer.stop()
        if self._task is not None:
            task, self._task = self._task, None
            task.cancel()
        self.progress.hide()
        self._discard_unused()
        self._records = []
        self.table.setRowCount(0)
        self._fit_table()
        self._controls()
        if key is not None:
            self._set_status('Actualizando las alternativas Ccc…')
            self._auto_timer.start()
        elif context:
            self._set_status('Selecciona al menos un escenario y un horizonte.')

    def _alternatives(self):
        return [(rcp, horizon) for rcp, scenario in self.scenarios.items()
                if scenario.isChecked() for horizon, box in self.horizons.items() if box.isChecked()]

    def _selected_record(self):
        rows = self.table.selectionModel().selectedRows()
        if len(rows) != 1:
            return None
        row = rows[0].row()
        return self._records[row] if 0 <= row < len(self._records) else None

    def _layer(self, layer_id):
        return QgsProject.instance().mapLayer(layer_id) if layer_id else None

    def _busy(self):
        return any(task is not None for task in (self._task, self._crop_task, self._edit_task, self._editor))

    def _controls(self, *args):
        if self._disposed:
            return
        ready = self._identity is not None and not self._busy()
        calculation_ready = ready and self._calculation_ready()
        record = self._selected_record()
        self.apply.setEnabled(calculation_ready and self._apply_handler is not None and record is not None
                              and 'factor' in record and Path(record['path']).is_file())
        self.reset.setEnabled(calculation_ready and self._apply_handler is not None and self._read_selection() is not None)
        self.apply.setToolTip('Selecciona una fila y aplica su Ccc al cálculo activo.' if self._calculation_ready() else
                             'Primero pulsa Calcular variables intermedias en Método racional para activar la consulta recuperada.')
        self.reset.setToolTip('Restaura Ccc = 0,00 % y recalcula sin corrección climática; requiere una alternativa aplicada.')
        active = ready and self._active is not None and Path(self._active['path']).is_file()
        published = self._layer(self._clip_layer_id) is not None
        clipped = active and published and self._clip_path is not None and self._clip_path.is_file()
        editing = self._editor is not None or self._edit_task is not None
        self.clip.setEnabled(active or (published and editing))
        self.export.setEnabled(bool(clipped))
        self.edit.setEnabled(bool(clipped))
        self.clip.setToolTip('Retirar el recorte de QGIS sin cambiar la Ccc aplicada.' if published else
                             'Recortar la alternativa Ccc aplicada con la cuenca activa.')
        self.export.setToolTip('Genera primero el recorte Ccc; después puedes exportarlo como GeoTIFF.')
        self.edit.setToolTip('Genera primero el recorte Ccc; después puedes editar sus celdas.')
        for box in (*self.scenarios.values(), *self.horizons.values()):
            # A change can cancel an obsolete calculation while it is running.
            box.setEnabled(not any(task is not None for task in
                                   (self._crop_task, self._edit_task, self._editor)))

    def _set_status(self, message):
        message = str(message or '')
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def _cancel(self, *args, clear=False):
        for name in ('_task', '_crop_task', '_edit_task'):
            task = getattr(self, name)
            if task is not None:
                if clear:
                    setattr(self, name, None)
                task.cancel()
        if clear:
            if self._editor is not None:
                editor, self._editor = self._editor, None
                editor.reject()
            self.progress.hide()
        self._controls()

    def _discard_unused(self):
        from .generated_cleanup import _registry
        registry = _registry(QgsProject.instance())
        for record in self._records:
            if not record.get('path'):
                continue
            path = Path(record['path'])
            if str(path.resolve()) not in registry:
                discard_crop_output(path)

    def _calculate(self, *args):
        self.refresh_context()
        self._auto_timer.stop()
        context = self._context()
        if context is None:
            return
        if self._busy():
            self._auto_timer.start()
            return
        alternatives = self._alternatives()
        if not alternatives:
            return
        self._discard_unused()
        self._records = []
        self.table.setRowCount(0)
        analysis, period, fingerprint = context
        try:
            self._task = task = ClimateAlternativesTask(
                analysis, period, alternatives, results_directory('CEDEX_Ccc', 'Fuentes'),
                results_directory('CccCapas'), self._calculated)
            # Bind to the panel itself so Qt drops queued updates when the
            # dialog is destroyed, even if the manager still owns the task.
            task.progressChanged.connect(self._progress, Qt.QueuedConnection)
            self.progress.setValue(0)
            self.progress.show()
            self._set_status('Calculando las alternativas con las capas CEDEX incluidas…')
            self._controls()
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('No se pudo iniciar el cálculo Ccc.')
        except Exception as error:
            self._task = None
            self.progress.hide()
            self._set_status(error)
            self._controls()

    @pyqtSlot(float)
    def _progress(self, value):
        if not self._disposed and self._task is not None and self.sender() is self._task:
            self.progress.setValue(round(value))

    def _calculated(self, task, success):
        context = self._context() if not self._disposed else None
        if (self._disposed or task is not self._task or context is None
                or task.alternatives != tuple(self._alternatives())
                or (task.period, task.fingerprint) != (context[1], context[2])):
            task.discard()
            if not self._disposed and task is self._task:
                self._task = None
                self.progress.hide()
                self.refresh_context()
            return
        self._task = None
        self._auto_timer.stop()
        self.progress.hide()
        if not success:
            task.discard()
            self._set_status(task.error or 'Cálculo Ccc cancelado.')
            self._controls()
            return
        self._records = task.records
        self._fill_table()
        errors = [record['error'] for record in self._records if 'error' in record]
        if errors and len(errors) == len(self._records):
            self._set_status('No se pudo calcular ninguna alternativa: ' + errors[0])
        elif errors:
            self._set_status('Alternativas no disponibles: ' + str(len(errors)))
        else:
            self._set_status('')
        self._controls()

    def _fill_table(self):
        self.table.scenario_boundaries = tuple(
            row for row in range(1, len(self._records))
            if self._records[row]['rcp'] != self._records[row - 1]['rcp'])
        self.table.setRowCount(len(self._records))
        for row, record in enumerate(self._records):
            values = [record['rcp'], record['horizon'], '—', '—']
            if 'factor' in record:
                values[2:] = [_number(record['delta_percent']), _number(100 * record['valid_fraction'])]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignCenter)
                item.setToolTip(record.get('error', '') or
                                (f"Ccc = {record['delta_percent']:.2f} %; multiplicador interno = "
                                 f"{record['factor']:.12g}\n" + coverage_notice(record)
                                 if 'factor' in record else ''))
                self.table.setItem(row, column, item)
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self._fit_table()

    def _warn(self, error):
        QMessageBox.warning(self, TITLE, str(error))

    def _remove_layer(self, layer_id):
        layer = self._layer(layer_id)
        if layer is not None and layer.customProperty(OWNER, '') == self._token:
            QgsProject.instance().removeMapLayer(layer_id)

    def _remove_active_layers(self):
        self._remove_layer(self._clip_layer_id)
        self._remove_layer(self._source_layer_id)
        self._clip_layer_id = self._source_layer_id = None

    def _apply(self, *args):
        self.refresh_context()
        record = self._selected_record()
        if not self.apply.isEnabled() or record is None:
            return
        if record['valid_fraction'] < 1 and QMessageBox.question(
                self, TITLE, 'La cobertura CEDEX es parcial. La media se calcula solo '
                'sobre el área válida, sin rellenar NoData. ¿Aplicar esta alternativa?',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        if self._active == record and self._read_selection() is not None:
            self._set_status('')
            return
        layer = crop_layer = None
        previous_clip_id = self._clip_layer_id
        try:
            if record.get('edited'):
                from .crop_edit import read_edit_grid
                read_edit_grid(record['edited_clip_path'], record['path'], 'ccc', record['fingerprint'],
                               expected_sha256=record['edited_clip_sha256'])
            layer = QgsRasterLayer(record['path'], _layer_name(record), 'gdal')
            if not layer.isValid() or not layer.crs().isValid():
                raise ValueError('No se pudo cargar el ráster Ccc seleccionado.')
            apply_ccc_style(layer, DEFAULT_RAMP)
            layer.setCustomProperty(OWNER, self._token)
            project = QgsProject.instance()
            register_layer(project, layer, False)
            node = project.layerTreeRoot().insertLayer(0, layer)
            if node is None:
                raise RuntimeError('No se pudo incorporar la capa Ccc al mapa.')
            node.setExpanded(False)
            from .generated_cleanup import register_dataset
            register_dataset(record['path'], project=project)
            if record.get('edited'):
                crop_layer = self._make_crop_layer(record['edited_clip_path'], record, self.owner.analysis,
                                                   register=False)
                node.setItemVisibilityChecked(False)
            self._apply_handler(record)
        except Exception as error:
            if crop_layer is not None and crop_layer.id() != previous_clip_id:
                self._remove_layer(crop_layer.id())
            if layer is not None:
                self._remove_layer(layer.id())
            self._warn(error)
            return
        if crop_layer is None or crop_layer.id() != previous_clip_id:
            self._remove_layer(previous_clip_id)
        self._remove_layer(self._source_layer_id)
        self._source_layer_id = layer.id()
        self._clip_layer_id = crop_layer.id() if crop_layer is not None else None
        self._active = dict(record)
        self._clip_path = Path(record['edited_clip_path']) if record.get('edited') else None
        self._clip_digest = record.get('edited_clip_sha256')
        if crop_layer is not None:
            self._track_crop(crop_layer)
        self._set_status('')
        self.refresh_context()

    def _reset(self, *args):
        try:
            self._apply_handler(None)
        except (ValueError, RuntimeError) as error:
            self._warn(error)
            return
        self._remove_active_layers()
        self._active = self._clip_path = self._clip_digest = None
        self.refresh_context()

    def _clip(self, *args):
        if self._editor is not None or self._edit_task is not None:
            self._set_status('Finaliza la edición del ráster Ccc antes de retirar el recorte.')
            return
        self.refresh_context()
        context = self._context()
        if not self.clip.isEnabled() or context is None:
            return
        layer = self._layer(self._clip_layer_id)
        if layer is not None:
            views = layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])
            expected = Path(views[0]) if views else self._clip_path
            if layer.customProperty(OWNER, '') != self._token or Path(layer.source().split('|', 1)[0]) != expected:
                self._set_status('La capa ha cambiado de origen. Se conserva en QGIS.')
                return
            if layer.isEditable() or layer.dataProvider().isEditable():
                self._set_status('Finaliza la edición del ráster Ccc antes de retirar el recorte.')
                return
            working_path = self._working_path(layer)
            self._remove_layer(self._clip_layer_id)
            self._clip_layer_id = None
            if working_path is not None:
                retire_working_crop(self.owner, working_path, QgsProject.instance())
            if not self._active.get('edited'):
                self._clip_path = self._clip_digest = None
            self._set_status('Recorte retirado. Se mantiene la Ccc aplicada.')
            self._controls()
            return
        if self._clip_path is not None and self._clip_path.is_file():
            try:
                if self._active.get('edited'):
                    from .crop_edit import read_edit_grid
                    read_edit_grid(self._clip_path, self._active['path'], 'ccc', context[2],
                                   expected_sha256=self._clip_digest)
                layer = self._publish_crop(self._clip_path, self._active, context[0], register=False)
                if self._active.get('edited'):
                    self._track_crop(layer)
                self._set_status('')
                self._controls()
            except Exception as error:
                self._warn(error)
            return
        if self._active.get('edited'):
            self._warn('Falta el archivo de la edición Ccc aplicada.')
            return
        analysis, period, fingerprint = context
        try:
            destination = results_directory('CccRecortes', create=True) / ('Ccc_' + uuid4().hex + '.tif')
            self._crop_task = task = PoClipTask(
                0, self._active['path'], analysis.geometry_wkb, analysis.crs_wkt,
                destination, self._cropped, kind='ccc',
                buffer_metres=self.owner._clip_buffer_metres(),
                buffer_all_touched=True)
            task.ccc_identity = (period, fingerprint, self._active['path'])
            self._set_status('Recortando Ccc con la divisoria activa…')
            self._controls()
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('No se pudo iniciar el recorte Ccc.')
        except Exception as error:
            self._crop_task = None
            self._warn(error)
            self._controls()

    def _working_path(self, layer):
        # The edited GeoTIFF is an input to the active calculation. Only
        # its transient VRT and mask may be retired when hiding the layer.
        if self._active.get('edited'):
            views = layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])
            return Path(views[0]) if views else None
        return self._clip_path

    def _track_crop(self, layer):
        path = self._working_path(layer)
        if path is not None:
            track_working_crop(self.owner, path, layer, QgsProject.instance())

    def _active_context(self, identity):
        context = self._context()
        return (context is not None and self._active is not None
                and identity == (context[1], context[2], self._active['path']))

    def _make_crop_layer(self, path, record, analysis, *, register=True):
        project = QgsProject.instance()
        layer = publish_clipped_raster(path, 'ccc', project=project, replace_previous=False,
                                      register_generated=register,
                                      view_geometry=(analysis.geometry_wkb, analysis.crs_wkt),
                                      show_buffer=True)
        layer.setCustomProperty(OWNER, self._token)
        layer.setName(_layer_name(record, clipped=True))
        apply_ccc_style(layer, DEFAULT_RAMP)
        return layer

    def _publish_crop(self, path, record, analysis, *, register=True):
        layer = self._make_crop_layer(path, record, analysis, register=register)
        project = QgsProject.instance()
        if self._clip_layer_id != layer.id():
            self._remove_layer(self._clip_layer_id)
        self._clip_layer_id = layer.id()
        source_node = project.layerTreeRoot().findLayer(self._source_layer_id or '')
        if source_node is not None:
            source_node.setItemVisibilityChecked(False)
        return layer

    def _cropped(self, task, success):
        if (self._disposed or task is not self._crop_task
                or not self._active_context(task.ccc_identity)):
            discard_crop_output(task.result)
            if not self._disposed and task is self._crop_task:
                self._crop_task = None
                self.refresh_context()
            return
        self._crop_task = None
        try:
            if not success or task.result is None:
                raise ValueError(task.error or 'No se ha completado el recorte.')
            layer = self._publish_crop(task.result, self._active, self.owner.analysis)
            self._clip_path = Path(task.result)
            self._clip_digest = None
            self._track_crop(layer)
            self._set_status('')
        except Exception as error:
            discard_crop_output(task.result)
            self._warn(error)
        self._controls()

    def _export(self, *args):
        self.refresh_context()
        if not self.export.isEnabled():
            return
        record = self._active
        name = f"Ccc_{record['rcp']}_{record['horizon']}_T{record['period']:g}.tif"
        try:
            filename, _ = QFileDialog.getSaveFileName(
                self, 'Exportar capa Ccc', str(results_directory('Capas_Generadas', create=True) / name),
                'GeoTIFF (*.tif *.tiff)')
            if filename:
                path = Path(filename)
                if not path.suffix:
                    path = path.with_suffix('.tif')
                export_clipped_raster(self._clip_path, path, label='Ccc CEDEX',
                                      expected_sha256=self._clip_digest)
                self._set_status('')
        except Exception as error:
            self._warn(error)

    def _edit(self, *args):
        self.refresh_context()
        if not self.edit.isEnabled():
            return
        from .crop_buffer_view import basin_cell_mask
        from .crop_edit import read_edit_grid
        from .crop_editor_dialog import CropEditorDialog
        try:
            analysis, period, fingerprint = self._context()
            grid = read_edit_grid(self._clip_path, self._active['path'], 'ccc', fingerprint,
                                  expected_sha256=self._clip_digest)
            mask = basin_cell_mask(grid, analysis.geometry_wkb, analysis.crs_wkt,
                                   all_touched=True) if grid.buffered else None
            crs = QgsCoordinateReferenceSystem.fromWkt(grid.crs_wkt)
            canvas = getattr(self.owner.iface, 'mapCanvas', lambda: None)()
            self._editor = editor = CropEditorDialog(
                grid, 'Ccc CEDEX', self.owner, canvas=canvas, native_crs=crs,
                basin_mask=mask, unit='Ccc', minimum=1e-12)
            editor.setAttribute(Qt.WA_DeleteOnClose)
            identity = (period, fingerprint, self._active['path'])
            editor.finished.connect(lambda result: self._editor_finished(editor, result, analysis, identity))
            editor.show()
            self._controls()
        except Exception as error:
            self._editor = None
            self._warn(error)

    def _editor_finished(self, editor, result, analysis, identity):
        if self._editor is not editor:
            return
        self._editor = None
        if self._disposed or result != QDialog.Accepted or not self._active_context(identity):
            self._controls()
            return
        from .crop_edit import CropEditTask
        try:
            if not editor.model.edits:
                self._controls()
                return
            path = results_directory('CccRecortes', create=True) / ('Ccc_Editado_' + uuid4().hex + '.tif')
            self._edit_task = task = CropEditTask(
                analysis, editor.model.grid, editor.model.edits, path, identity[0], self._edited)
            task.ccc_identity = identity
            self._set_status('Guardando copia editada y recalculando Ccc medio…')
            self._controls()
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('No se pudo iniciar la edición de Ccc.')
        except Exception as error:
            self._edit_task = None
            self._warn(error)
            self._controls()

    def _edited(self, task, success):
        if (self._disposed or task is not self._edit_task
                or not self._active_context(task.ccc_identity)):
            task.discard_result()
            if not self._disposed and task is self._edit_task:
                self._edit_task = None
                self.refresh_context()
            return
        self._edit_task = None
        layer = None
        applied = False
        try:
            if not success or task.result is None:
                raise ValueError(task.error or 'No se ha completado la edición Ccc.')
            record = dict(self._active)
            record.update(factor=float(task.result['mean_mm']),
                          valid_fraction=task.result['valid_fraction'], edited=True,
                          edited_clip_path=str(task.path),
                          edited_clip_sha256=task.result['edited_clip_sha256'])
            record['delta_percent'] = 100 * (record['factor'] - 1)
            # Saving an edit of the already selected alternative is explicit;
            # never select another scenario or transfer an unselected row.
            layer = self._make_crop_layer(task.path, record, self.owner.analysis)
            self._apply_handler(record)
            applied = True
            if self._clip_layer_id != layer.id():
                self._remove_layer(self._clip_layer_id)
            self._clip_layer_id = layer.id()
            self._active = record
            self._clip_path = Path(task.path)
            self._clip_digest = task.result['edited_clip_sha256']
            self._track_crop(layer)
            for row, old in enumerate(self._records):
                if old.get('path') == record['path']:
                    self._records[row] = record
            self._fill_table()
            self._set_status('')
        except Exception as error:
            # If the layer or factor could not be committed coherently,
            # restore the previous selected alternative.
            if applied:
                try:
                    self._apply_handler(self._active)
                except Exception:
                    pass
            if layer is not None and layer.id() != self._clip_layer_id:
                self._remove_layer(layer.id())
            task.discard_result()
            self._warn(error)
        self.refresh_context()

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._timer.stop()
        self._auto_timer.stop()
        self._cancel(clear=True)
        self._discard_unused()
        self._period_reader = self._apply_handler = self._selection_reader = None
        self._ready_reader = None
        # The selected QGIS layer and its registered data remain available
        # when the analysis window closes, like the other hydrology crops.
