"""Enter an observed design event and evaluate its SCS runoff by interval."""

from dataclasses import dataclass
from itertools import accumulate
import math
import re
from sys import float_info

from qgis.PyQt.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QKeySequence
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QGridLayout, QHeaderView, QLabel,
    QLineEdit, QMenu, QSizePolicy, QSpinBox, QTableView, QVBoxLayout, QWidget,
)

from .native_decimal import canonical_numeric, decimal_display, format_decimal
from .runoff_comparison import MOISTURE_OPTIONS, antecedent_threshold_mm, storm_runoff
from .storm_blocks import StormBlock
from .storm_blocks_state import (
    USER_RAINFALL_MAX_INTERVALS, USER_RAINFALL_MIN_INTERVAL_MINUTES, normalise_user_rainfall,
)
from .storm_blocks_widget import StormBlocksPlot, _HorizontalControlArea, _PlotControls
from .storm_runoff_interpretation import StormRunoffInterpretation


_DURATION, _RAIN = 2, 3
_ENTRY_FIELDS = (_DURATION, _RAIN)
_HEADERS = ('N.º', 'Intervalo\n(min)', 'Δt\n(min)', 'P\n(mm)', 'I\n(mm/h)',
            'ΣP\n(mm)', 'ΣEi\n(mm)', 'Ei\n(mm)', 'Ci\n(adim.)')
_HEADER_TIPS = (
    'Número de intervalo', 'Inicio y fin desde el principio de la lluvia',
    'Duración del intervalo en minutos. Se puede editar cada fila.',
    'Precipitación incremental. Introduce 0 para un intervalo seco.',
    'Intensidad de precipitación del intervalo', 'Precipitación acumulada',
    'Escorrentía SCS-MOPU acumulada', 'Escorrentía SCS-MOPU del intervalo',
    'Coeficiente del intervalo: Ei/Pi. Cero si no hay escorrentía.',
)


def _decimal(text, *, duration=False):
    text = text.strip()
    if not text and not duration:
        return None
    try:
        value = float(canonical_numeric(text)) if '_' not in text else math.nan
    except ValueError:
        value = math.nan
    if duration and (not math.isfinite(value) or value < USER_RAINFALL_MIN_INTERVAL_MINUTES):
        raise ValueError('Cada intervalo debe durar al menos un segundo (0,01666667 min).')
    if not math.isfinite(value) or value < 0:
        raise ValueError('Introduce una precipitación finita y no negativa, o deja la celda vacía.')
    return value


def _editable_text(value):
    return '' if value is None else decimal_display(repr(value).removesuffix('.0'))


def _shown(value):
    return '' if value is None else format_decimal(value, '.6g')


def _cell_text(value):
    if value is None:
        return ''
    if value == 0 or .01 <= value < 1000:
        return format_decimal(value, '.2f').rstrip('0').rstrip(',')
    return format_decimal(value, '.3g')


@dataclass(frozen=True)
class _RainPlotData:
    blocks: tuple[StormBlock, ...]
    duration_minutes: float


class _RainModel(QAbstractTableModel):
    edited = pyqtSignal()
    edit_rejected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.durations, self.depths = [], []
        self.ends, self.intensities, self.cumulative = (), [], []
        self.runoff = None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.depths)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(_HEADERS)

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
        return flags | Qt.ItemIsEditable if index.column() in _ENTRY_FIELDS else flags

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal:
            if role == Qt.DisplayRole:
                return _HEADERS[section]
            if role == Qt.ToolTipRole:
                return _HEADER_TIPS[section]
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row, column = index.row(), index.column()
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignCenter)
        if role == Qt.BackgroundRole and column in _ENTRY_FIELDS:
            return QColor('#fff8e4')
        if role == Qt.ForegroundRole and column in (6, 7):
            return QColor('#c62828')
        if role not in (Qt.DisplayRole, Qt.EditRole, Qt.ToolTipRole, Qt.UserRole):
            return None
        if column == 1:
            value = (self.ends[row - 1] if row else 0., self.ends[row])
            text = '–'.join(_shown(t) for t in value)
        elif column >= 6:
            runoff = self.runoff
            data = () if runoff is None else (
                runoff.cumulative_mm, runoff.incremental_mm, runoff.interval_coefficients)
            value = data[column - 6][row] if data else None
            text = _cell_text(value)
        else:
            value = (row + 1, None, self.durations[row], self.depths[row],
                     self.intensities[row], self.cumulative[row])[column]
            text = _cell_text(value)
        if role == Qt.UserRole:
            return value
        if role == Qt.EditRole and column in _ENTRY_FIELDS:
            return _editable_text(value)
        if role == Qt.ToolTipRole and column in _ENTRY_FIELDS:
            return _editable_text(value) or _HEADER_TIPS[column]
        if role == Qt.ToolTipRole and column == 1:
            return '–'.join(_editable_text(t) for t in value)
        if role == Qt.ToolTipRole:
            return _editable_text(value)
        return text

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid() or index.column() not in _ENTRY_FIELDS:
            return False
        try:
            changes = [(index.row(), index.column(), _decimal(str(value), duration=index.column() == _DURATION))]
            self.apply(changes)
        except ValueError as error:
            self.edit_rejected.emit(str(error))
            return False
        return True

    def _derive(self):
        self.ends = tuple(accumulate(self.durations))
        self.intensities, self.cumulative = [], []
        known, total = True, 0.
        for duration, depth in zip(self.durations, self.depths):
            rate = None if depth is None else depth / (duration / 60.)
            if rate is not None and not math.isfinite(rate):
                rate = None
            self.intensities.append(rate)
            known = known and depth is not None
            if known:
                total += depth
                known = math.isfinite(total)
            self.cumulative.append(total if known else None)

    def replace(self, durations, depths):
        checked = self._checked_series(durations, depths)
        self.beginResetModel()
        self.durations, self.depths = checked['durations_minutes'], checked['depths_mm']
        self.runoff = None
        self._derive()
        self.endResetModel()

    def apply(self, changes):
        durations, depths = list(self.durations), list(self.depths)
        changed = False
        for row, column, value in changes:
            values = durations if column == _DURATION else depths
            if values[row] != value:
                values[row] = value
                changed = True
        if changed:
            checked = self._checked_series(durations, depths)
            self.durations, self.depths = checked['durations_minutes'], checked['depths_mm']
            self._derive()
            self.edited.emit()

    @staticmethod
    def _checked_series(durations, depths):
        return normalise_user_rainfall(dict(mode='manual', durations_minutes=durations, depths_mm=depths,
                                           antecedent_moisture='normal'))

    def publish(self, runoff):
        self.runoff = runoff
        if self.depths:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.depths) - 1, len(_HEADERS) - 1))


class _RainTable(QTableView):
    """Spreadsheet operations on the editable duration and precipitation values."""

    def __init__(self, model, parent):
        super().__init__(parent)
        self.setModel(model)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalHeader().hide()
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 6)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.horizontalHeader().setMinimumSectionSize(24)
        self.horizontalHeader().setSectionsClickable(True)
        self._rain_header_paste = False
        self.horizontalHeader().sectionClicked.connect(self._select_rain_header)
        self.clicked.connect(self._clear_header_paste)
        self.selectionModel().currentChanged.connect(self._clear_header_paste)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def _clear_header_paste(self):
        self._rain_header_paste = False

    def _select_rain_header(self, column):
        self._clear_header_paste()
        if column == _RAIN and self.model().rowCount():
            self.setCurrentIndex(self.model().index(0, _RAIN))
            self.setFocus()
            self._rain_header_paste = True

    @staticmethod
    def _text_header(line):
        if not line or line[0] in '+-.,0123456789' or '\t' in line or ';' in line:
            return False
        try:
            float(canonical_numeric(line))
        except ValueError:
            return any(char.isalpha() for char in line)
        return False

    def paste_text(self, text):
        index = self.currentIndex()
        start = index.row() if index.isValid() else 0
        anchor = _DURATION if index.column() == _DURATION else _RAIN
        changes = []
        rows = text.splitlines()
        if rows:
            rows[0] = rows[0].lstrip('\ufeff')
            first = rows[0].strip()
            known_header = first.casefold() in ('p', 'p (mm)', 'precipitación', 'precipitación (mm)')
            if known_header or (self._rain_header_paste and self._text_header(first)):
                rows = rows[1:]
        if start + len(rows) > self.model().rowCount():
            raise ValueError('Hay más filas que intervalos disponibles. Ajusta el número de intervalos.')
        for row, line in enumerate(rows, start):
            fields = re.split(r'\t|;', line)
            if len(fields) > 2:
                raise ValueError('Pega una columna de lluvia, o dos columnas con Δt y lluvia.')
            columns = _ENTRY_FIELDS if len(fields) == 2 else (anchor,)
            for column, field in zip(columns, fields):
                changes.append((row, column, _decimal(field, duration=column == _DURATION)))
        self.model().apply(changes)

    def _paste(self):
        try:
            self.paste_text(QApplication.clipboard().text())
        except ValueError as error:
            self.model().edit_rejected.emit(str(error))

    def _copy(self):
        selection = self.selectedIndexes()
        if not selection:
            return
        rows = range(min(idx.row() for idx in selection), max(idx.row() for idx in selection) + 1)
        columns = range(min(idx.column() for idx in selection), max(idx.column() for idx in selection) + 1)
        model = self.model()
        QApplication.clipboard().setText('\n'.join('\t'.join(
            model.data(model.index(row, col), Qt.EditRole) or '' for col in columns) for row in rows))

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            self._copy()
        elif event.matches(QKeySequence.Paste):
            self._paste()
        elif event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.model().apply((index.row(), _RAIN, None)
                               for index in self.selectedIndexes() if index.column() == _RAIN)
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        copy = menu.addAction('Copiar')
        paste = menu.addAction('Pegar')
        copy.setEnabled(bool(self.selectedIndexes()))
        chosen = menu.exec_(event.globalPos())
        if chosen is copy:
            self._copy()
        elif chosen is paste:
            self._paste()


class UserRainfallWidget(QWidget):
    """Draft rainfall, calibrated basin threshold and interactive SCS chart."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('HidroCAUMAXUserRainfall')
        self.setMinimumWidth(0)
        self._basin_po = None
        self._common_duration = 10.
        self._plot_input = None
        self._rainfall = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.setAlignment(Qt.AlignTop)
        control_row = QWidget(self)
        controls = QGridLayout(control_row)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setHorizontalSpacing(5)
        controls.setVerticalSpacing(3)
        controls.setColumnStretch(3, 1)

        self.interval_count = QSpinBox(self)
        self.interval_count.setRange(1, USER_RAINFALL_MAX_INTERVALS)
        self.interval_count.setKeyboardTracking(False)
        self.common_duration = QLineEdit(self)
        self.common_duration.setMaximumWidth(110)
        self.common_duration.setPlaceholderText('Variable')
        self.common_duration.setToolTip('Al editar este valor se aplica la misma duración a todos los intervalos.')
        self.moisture_combo = QComboBox(self)
        for key, label, factor in MOISTURE_OPTIONS:
            self.moisture_combo.addItem(label, key)
            self.moisture_combo.setItemData(self.moisture_combo.count() - 1,
                                           f'Po de cálculo = Po básico × {_shown(factor)}.', Qt.ToolTipRole)
        self._interval_controls = []
        for column, (text, widget) in enumerate((('N.º intervalos', self.interval_count),
                                                 ('Δt común (min)', self.common_duration),
                                                 ('Humedad antecedente', self.moisture_combo))):
            label = QLabel(text, control_row)
            label.setBuddy(widget)
            controls.addWidget(label, 0, column, Qt.AlignLeft)
            controls.addWidget(widget, 1, column, Qt.AlignLeft | Qt.AlignVCenter)
            self._interval_controls.extend((label, widget))
        self._interval_scroll = _HorizontalControlArea(control_row, self)
        layout.addWidget(self._interval_scroll)
        self.po_label = QLabel(self)
        self.po_label.setWordWrap(True)
        layout.addWidget(self.po_label)

        self.model = _RainModel(self)
        self.table = _RainTable(self.model, self)
        layout.addWidget(self.table)
        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status_label)

        self.plot = StormBlocksPlot(self)
        self.plot.compact_axes = True
        self.plot.show_scs_runoff = True
        self.plot.setAccessibleName('Pluviograma definido por el usuario')
        self.plot.empty_message = 'Introduce todas las precipitaciones para ver el pluviograma.'
        chart_controls = _PlotControls(self)
        self.ordinate = QComboBox(chart_controls)
        self.ordinate.addItem('Pluviograma (mm)', 'precipitation')
        self.ordinate.addItem('Hietograma (mm/h)', 'intensity')
        self.accumulated = QCheckBox('Acumulada', chart_controls)
        self.accumulated.setChecked(True)
        summary = QLabel(chart_controls)
        summary.setStyleSheet('background: #eaf3fa; border: 1px solid #6f91ad; padding: 1px 3px;')
        chart_controls.set_controls(QLabel('Tipo de gráfico', chart_controls), self.ordinate,
                                    self.accumulated, summary)
        self.chart_controls = chart_controls
        layout.addWidget(chart_controls)
        layout.addWidget(self.plot)
        self.interpretation = StormRunoffInterpretation(self)
        layout.addWidget(self.interpretation)

        self.interval_count.valueChanged.connect(self._resize_draft)
        self.common_duration.editingFinished.connect(self._apply_common_duration)
        self.moisture_combo.currentIndexChanged.connect(self._draft_changed)
        self.model.edited.connect(self._draft_changed)
        self.model.edit_rejected.connect(self._show_status)
        self.ordinate.currentIndexChanged.connect(self._presentation_changed)
        self.accumulated.toggled.connect(self._accumulated_changed)
        self.plot.legend_toggled.connect(self._toggle_legend)
        self.plot.interval_selected.connect(self._select_interval)
        self.table.selectionModel().currentRowChanged.connect(self._preview_table_row)
        self.restore(None)

    def snapshot(self):
        return dict(durations_minutes=list(self.model.durations), depths_mm=list(self.model.depths),
                    antecedent_moisture=self.moisture_combo.currentData())

    def restore(self, state):
        if state is None:
            state = dict(durations_minutes=[10.] * 6, depths_mm=[None] * 6, antecedent_moisture='normal')
        checked = normalise_user_rainfall(dict(state, mode='manual'))
        durations = checked['durations_minutes']
        self._common_duration = durations[0]
        self.common_duration.setText(_editable_text(self._common_duration))
        with QSignalBlocker(self.interval_count), QSignalBlocker(self.moisture_combo):
            self.interval_count.setValue(len(durations))
            self.moisture_combo.setCurrentIndex(self.moisture_combo.findData(checked['antecedent_moisture']))
        self.model.replace(durations, checked['depths_mm'])
        self._refresh()

    def rainfall(self):
        """Return exact cumulative interval ends (min) and incremental depths (mm)."""
        return self._rainfall

    def runoff_snapshot(self):
        return self.model.runoff

    def set_runoff_context(self, context):
        threshold = context.get('threshold_mm') if isinstance(context, dict) else None
        try:
            threshold = antecedent_threshold_mm(threshold, 'normal')
        except ValueError:
            threshold = None
        if threshold != self._basin_po:
            self._basin_po = threshold
            self._refresh()

    def _resize_draft(self, count):
        durations, depths = self.model.durations, self.model.depths
        growth = max(0, count - len(depths))
        try:
            self.model.replace(durations[:count] + [self._common_duration] * growth,
                               depths[:count] + [None] * growth)
        except ValueError as error:
            with QSignalBlocker(self.interval_count):
                self.interval_count.setValue(len(depths))
            self._show_status(str(error))
            return
        self._draft_changed()

    def _apply_common_duration(self):
        text = self.common_duration.text().strip()
        if not self.common_duration.isModified() and text in ('', _editable_text(self._common_duration)):
            return
        try:
            duration = _decimal(text, duration=True)
            self.model.apply((row, _DURATION, duration) for row in range(self.model.rowCount()))
        except ValueError as error:
            self._show_common_duration()
            self._show_status(str(error))
            return
        self._common_duration = duration
        self.common_duration.setText(_editable_text(duration))

    def _draft_changed(self):
        self._refresh()
        self.changed.emit()

    def _show_status(self, text):
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _show_common_duration(self):
        durations = self.model.durations
        common = durations[0] if all(value == durations[0] for value in durations) else None
        if common is not None:
            self._common_duration = common
        self.common_duration.setText(_editable_text(common))

    def _refresh(self):
        model = self.model
        if not self.common_duration.isModified():
            self._show_common_duration()
        threshold = None
        if self._basin_po is not None:
            try:
                threshold = antecedent_threshold_mm(self._basin_po, self.moisture_combo.currentData())
            except ValueError:
                pass
        basic_text = '—' if self._basin_po is None else f'{_shown(self._basin_po)} mm'
        effective_text = '—' if threshold is None else f'{_shown(threshold)} mm'
        self.po_label.setText(f'Po básico: {basic_text} · Po de cálculo: {effective_text}')

        status = ''
        runoff = None
        if any(depth is None for depth in model.depths):
            first = model.depths.index(None) + 1
            status = f'Introduce la precipitación del intervalo {first}. Para un intervalo seco, escribe 0.'
        elif (not math.isfinite(model.ends[-1] * 60) or
              any(end <= start for start, end in zip((0., *model.ends), model.ends)) or
              model.cumulative[-1] is None or any(rate is None for rate in model.intensities)):
            status = 'Las duraciones o precipitaciones exceden el rango numérico del cálculo.'
        elif max(model.cumulative[-1], max(model.intensities)) > float_info.max / 2:
            # The plot adds headroom and rounds its axis maximum upwards.
            status = 'La precipitación o su intensidad excede el rango numérico del gráfico.'

        rainfall = None if status else (model.ends, tuple(model.depths))
        if rainfall != self._rainfall:
            self._rainfall = rainfall
            self._plot_input = None
            if rainfall is not None:
                blocks = tuple(StormBlock(index + 1, start, end, depth, rate, cumulative, None, duration)
                               for index, (start, end, depth, rate, cumulative, duration) in enumerate(zip(
                                   (0., *model.ends), model.ends, model.depths, model.intensities,
                                   model.cumulative, model.durations)))
                self._plot_input = _RainPlotData(blocks, model.ends[-1])
            self.plot.set_result(self._plot_input)

        if self._plot_input is not None:
            if threshold is None:
                status = 'Selecciona un Po válido en Umbral Po para calcular la escorrentía SCS.'
            else:
                try:
                    runoff = storm_runoff(self._plot_input.blocks, threshold)
                except (ValueError, ArithmeticError) as error:
                    status = str(error)
        model.publish(runoff)
        self.plot.set_runoff(runoff)
        self._show_status(status)
        self._update_summary(runoff)
        self.interpretation.refresh(runoff, self.moisture_combo.currentText())
        self._fit_table()

    def _update_summary(self, runoff):
        if runoff is None:
            self.chart_controls.set_summary()
            return
        onset = ('sin escorrentía' if runoff.onset_minutes is None
                 else f'Inicio: t = {_shown(runoff.onset_minutes)} min')
        self.chart_controls.set_summary(f'P = {_shown(runoff.rainfall_mm)} mm',
                                        f'Po = {_shown(runoff.threshold_mm)} mm',
                                        f'E = {_shown(runoff.total_mm)} mm', onset,
                                        f'C = {_shown(runoff.event_coefficient)}')

    def _presentation_changed(self):
        self.plot.ordinate = self.ordinate.currentData()
        self.plot.show_accumulated = self.accumulated.isChecked()
        self.plot.update()

    def _accumulated_changed(self, checked):
        if checked:
            self.plot.show_runoff_coefficient = False
        self._presentation_changed()

    def _toggle_legend(self, key):
        attr = {'precipitation': 'show_precipitation', 'runoff': 'show_scs_runoff',
                'threshold': 'show_threshold', 'coefficient': 'show_runoff_coefficient'}[key]
        setattr(self.plot, attr, not getattr(self.plot, attr))
        if self.plot.show_runoff_coefficient:
            self.accumulated.setChecked(False)
        self._presentation_changed()

    def _select_interval(self, index):
        self.table.setCurrentIndex(self.model.index(index, _RAIN))
        self.table.scrollTo(self.table.currentIndex())

    def _preview_table_row(self, index, _previous):
        self.plot.select_interval(index.row())

    def _fit_table(self):
        table = self.table
        metrics = table.fontMetrics()
        widths = []
        for column, label in enumerate(_HEADERS):
            width = max(metrics.horizontalAdvance(line) for line in label.splitlines()) + 5
            if column == 1:
                width = max(width, metrics.horizontalAdvance('000–000') + 4)
            widths.append(max(24, width))
        visible = min(7, self.model.rowCount())
        available = self.width() - 2 * table.frameWidth()
        if self.model.rowCount() > visible:
            available -= table.verticalScrollBar().sizeHint().width()
        required = sum(widths)
        if available > required:
            extra, spare = divmod(available - required, len(widths))
            widths = [width + extra + (column < spare) for column, width in enumerate(widths)]
        for column, width in enumerate(widths):
            table.setColumnWidth(column, width)
        scrollbar = (table.horizontalScrollBar().sizeHint().height()
                     if required > available else 0)
        table.verticalHeader().setDefaultSectionSize(metrics.height() + 6)
        height = table.horizontalHeader().sizeHint().height() + table.verticalHeader().defaultSectionSize() * visible
        table.setFixedHeight(height + scrollbar + 2 * table.frameWidth() + 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        font = QFont(self.font())
        if self.width() <= 460 and font.pointSizeF() > 10:
            font.setPointSizeF(10)
        for control in self._interval_controls:
            if control.font() != font:
                control.setFont(font)
        editors = self.interval_count, self.common_duration, self.moisture_combo
        control_height = max(control.sizeHint().height() for control in editors)
        for control in editors:
            control.setFixedHeight(control_height)
        for control in (self.table, self.table.horizontalHeader()):
            if control.font() != font:
                control.setFont(font)
        self._interval_scroll.fit_contents()
        self._fit_table()
        QTimer.singleShot(0, self._fit_table)
