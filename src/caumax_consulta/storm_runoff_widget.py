"""Shared SCS-CN runoff table and linked interval plots."""
from bisect import bisect_left
import math

from qgis.PyQt.QtCore import QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from .storm_runoff import calculate_runoff, cumulative_runoff, normalise_snczi_correction

RAIN = '#2877B5'
RUNOFF = '#16846C'
THRESHOLD = '#B45D17'
INK = '#17365D'
FORMULA = ("SCS-CN clásico: Ia = P0' = 0,2 S. "
           "E(P) = 0 si P ≤ P0'; E(P) = (P − P0')² / (P + 4P0') si P > P0'. "
           "Se aplica a P acumulada, no de forma independiente a cada bloque.")


def _number(value, digits=2):
    if value is None:
        return '—'
    return f'{value:.{digits}f}'.replace('.', ',')


def _finite(value, *, positive=False):
    if isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(',', '.'))
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        return None
    return number


class RunoffPlot(QWidget):
    interval_selected = pyqtSignal(int)

    def __init__(self, accumulated=False, parent=None):
        super().__init__(parent)
        self.accumulated = accumulated
        self.result = None
        self.selected = None
        self.setMinimumSize(0, 205)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setToolTip('Pulsa en un intervalo para seleccionarlo también en la tabla y en la otra gráfica.')

    def plot_rect(self):
        left = max(55, self.fontMetrics().horizontalAdvance('000,00') + 18)
        return QRectF(left, 19, max(1, self.width() - left - 25),
                      max(1, self.height() - 65))

    def set_result(self, result):
        self.result = result
        self.selected = None
        self.update()

    def select_interval(self, row):
        self.selected = row
        self.update()

    def mousePressEvent(self, event):
        rect = self.plot_rect()
        if (self.result is not None and event.button() == Qt.LeftButton
                and rect.contains(QPointF(event.pos()))):
            time = (event.pos().x() - rect.left()) / rect.width() * self.result.duration_minutes
            ends = [row.end_minutes for row in self.result.blocks]
            row = min(len(ends) - 1, bisect_left(ends, time))
            self.interval_selected.emit(max(0, row))
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), Qt.white)
        p.setFont(self.font())
        if self.result is None:
            p.setPen(QColor('#60717e'))
            p.drawText(self.rect().adjusted(12, 12, -12, -12),
                       Qt.AlignCenter | Qt.TextWordWrap, 'Sin datos válidos de escorrentía.')
            p.end()
            return
        result, rows, rect = self.result, self.result.blocks, self.plot_rect()
        duration = result.duration_minutes
        if self.accumulated:
            maximum = max(1., result.precipitation_total_mm, result.runoff_total_mm)
            if result.p0_corrected_mm <= maximum * 1.25:
                maximum = max(maximum, result.p0_corrected_mm)
        else:
            maximum = max(1., *(row.precipitation_mm for row in rows),
                          *(row.runoff_mm for row in rows))
        maximum *= 1.08
        x = lambda t: rect.left() + t / duration * rect.width()
        y = lambda v: rect.bottom() - v / maximum * rect.height()
        h = self.fontMetrics().height()
        for i in range(5):
            value = maximum * i / 4
            yy = y(value)
            p.setPen(QPen(QColor('#E3E9EE'), 1))
            p.drawLine(QPointF(rect.left(), yy), QPointF(rect.right(), yy))
            p.setPen(QColor('#405768'))
            p.drawText(QRectF(1, yy - h / 2, rect.left() - 7, h),
                       Qt.AlignRight | Qt.AlignVCenter, _number(value, 1))
        for i in range(5):
            time = duration * i / 4
            xx = x(time)
            p.setPen(QPen(QColor('#E3E9EE'), 1))
            p.drawLine(QPointF(xx, rect.top()), QPointF(xx, rect.bottom()))
            p.setPen(QColor('#405768'))
            p.drawText(QRectF(xx - 26, rect.bottom() + 4, 52, h),
                       Qt.AlignCenter, _number(time, 1))
        p.setPen(QColor('#405768'))
        p.drawText(QRectF(rect.left(), rect.bottom() + h + 8, rect.width(), h),
                   Qt.AlignCenter, 'Tiempo (min)')
        p.drawText(QRectF(2, 1, rect.left() - 6, h), Qt.AlignRight, 'mm')
        p.save()
        p.setClipRect(rect)
        if self.selected is not None and 0 <= self.selected < len(rows):
            selected = rows[self.selected]
            p.fillRect(QRectF(x(selected.start_minutes), rect.top(),
                              x(selected.end_minutes) - x(selected.start_minutes), rect.height()),
                       QColor('#FFF0BF'))
        if self.accumulated:
            rainfall = QPainterPath(QPointF(x(0), y(0)))
            runoff = QPainterPath(QPointF(x(0), y(0)))
            previous = 0.0
            for row in rows:
                rainfall.lineTo(QPointF(x(row.end_minutes), y(row.precipitation_cumulative_mm)))
                # Draw the nonlinear SCS response within each constant-intensity block.
                fractions = [i / 6 for i in range(1, 7)]
                threshold = result.threshold_time_minutes
                if threshold is not None and row.start_minutes < threshold < row.end_minutes:
                    fractions.append((threshold - row.start_minutes)
                                     / (row.end_minutes - row.start_minutes))
                for fraction in sorted(fractions):
                    time = row.start_minutes + fraction * (row.end_minutes - row.start_minutes)
                    rain = previous + fraction * (row.precipitation_cumulative_mm - previous)
                    runoff.lineTo(QPointF(x(time), y(cumulative_runoff(rain, result.p0_corrected_mm))))
                previous = row.precipitation_cumulative_mm
            for path, color in ((rainfall, RAIN), (runoff, RUNOFF)):
                p.setPen(QPen(QColor(color), 2.2))
                p.drawPath(path)
            if result.p0_corrected_mm <= maximum:
                p.setPen(QPen(QColor(THRESHOLD), 1.5, Qt.DashLine))
                yy = y(result.p0_corrected_mm)
                p.drawLine(QPointF(rect.left(), yy), QPointF(rect.right(), yy))
            if self.selected is not None and 0 <= self.selected < len(rows):
                row = rows[self.selected]
                for value, color in ((row.precipitation_cumulative_mm, RAIN),
                                     (row.runoff_cumulative_mm, RUNOFF)):
                    p.setPen(QPen(QColor(INK), 1))
                    p.setBrush(QColor(color))
                    p.drawEllipse(QPointF(x(row.end_minutes), y(value)), 4.5, 4.5)
        else:
            for row in rows:
                left, width = x(row.start_minutes), x(row.end_minutes) - x(row.start_minutes)
                p.fillRect(QRectF(left + width * .06, y(row.precipitation_mm),
                                  max(.3, width * .88), rect.bottom() - y(row.precipitation_mm)),
                           QColor(RAIN))
                p.fillRect(QRectF(left + width * .26, y(row.runoff_mm),
                                  max(.3, width * .48), rect.bottom() - y(row.runoff_mm)),
                           QColor(RUNOFF))
        if result.threshold_time_minutes is not None:
            xx = x(result.threshold_time_minutes)
            p.setPen(QPen(QColor(THRESHOLD), 1.8, Qt.DashLine))
            p.drawLine(QPointF(xx, rect.top()), QPointF(xx, rect.bottom()))
            if self.accumulated:
                p.setPen(QPen(QColor(THRESHOLD), 1.3))
                p.setBrush(QColor('#FFD685'))
                p.drawEllipse(QPointF(xx, y(result.p0_corrected_mm)), 5, 5)
        p.restore()
        p.setPen(QPen(QColor('#8298A7'), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(rect)
        p.end()


class StormRunoffWidget(QWidget):
    """Read-only derived storm for IC-5.2; explicit correction in SNCZI."""
    correction_changed = pyqtSignal()

    def __init__(self, rational, parent=None):
        super().__init__(parent)
        self.setObjectName('HidroCAUMAXStormRunoff')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.rational = rational
        self.result = None
        self._storm = None
        self._native_p0 = None
        self._basis = None
        self._factor_basis = None
        self._raw_p0 = None
        self._coverage = None
        self._factor = None
        self._restore_correction = None
        self._message = ''
        self._last_key = None
        self._selecting = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(5)
        title = QLabel('Aguacero Escorrentía · SCS-CN', self)
        title.setStyleSheet('font-weight: bold; color: #17365D;')
        title.setToolTip(FORMULA)
        layout.addWidget(title)
        self.source = QLabel(self)
        self.source.setWordWrap(True)
        self.source.setToolTip(FORMULA)
        layout.addWidget(self.source)
        correction = QWidget(self)
        row = QHBoxLayout(correction)
        row.setContentsMargins(0, 0, 0, 0)
        label = QLabel('Factor corrector total β (βm × FT):', correction)
        label.setWordWrap(True)
        self.factor_edit = QLineEdit(correction)
        self.factor_edit.setPlaceholderText('Introducir')
        self.factor_edit.setMaximumWidth(105)
        self.factor_edit.setToolTip("SNCZI no calcula P0' en un formulario racional. "
                                    "Introduce el factor total justificado para esta cuenca y período.")
        row.addWidget(label, 1)
        row.addWidget(self.factor_edit)
        self.factor_edit.textChanged.connect(self._factor_edited)
        correction.setVisible(not rational)
        layout.addWidget(correction)
        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet('background: #E6F2F7; color: #17365D; padding: 5px;')
        layout.addWidget(self.summary)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 7, self)
        self.table.setHorizontalHeaderLabels([
            'Intervalo\n(min)', 'ΔP\n(mm)', 'P acum.\n(mm)', 'ΔE\n(mm)',
            'E acum.\n(mm)', 'C intervalo', 'C acum.'])
        tips = ('Número de bloque y tiempo inicial-final', 'Precipitación incremental',
                'Precipitación acumulada', 'Escorrentía incremental', 'Escorrentía acumulada',
                'ΔE/ΔP; indefinido si ΔP=0', 'E acumulada/P acumulada hasta ese intervalo')
        for column, tip in enumerate(tips):
            self.table.horizontalHeaderItem(column).setToolTip(tip)
        self.table.setMinimumWidth(0)
        self.table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.table.setFixedHeight(225)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setStyleSheet('QHeaderView::section { background-color: #e6f2f7; }')
        self.table.currentCellChanged.connect(self._table_selected)
        layout.addWidget(self.table)
        self.incremental_plot = RunoffPlot(False, self)
        self.accumulated_plot = RunoffPlot(True, self)
        for plot, caption in (
                (self.incremental_plot, 'Precipitación y escorrentía incrementales por intervalo'),
                (self.accumulated_plot, 'Precipitación y escorrentía acumuladas')):
            heading = QLabel(caption, self)
            heading.setStyleSheet('font-weight: bold; color: #17365D;')
            heading.setWordWrap(True)
            layout.addWidget(heading)
            plot.interval_selected.connect(self.select_interval)
            layout.addWidget(plot)
        legend = QLabel(
            '<span style="color:#2877B5">■ Precipitación</span> &nbsp; '
            '<span style="color:#16846C">■ Escorrentía</span> &nbsp; '
            '<span style="color:#B45D17">┄ Umbral P0′</span>', self)
        legend.setWordWrap(True)
        layout.addWidget(legend)
        note = QLabel('C acum. al final = coeficiente global del aguacero. '
                      'El cruce de P0′ supone intensidad constante dentro del bloque. '
                      'La escorrentía es una lámina efectiva, no un hidrograma de caudales.', self)
        note.setWordWrap(True)
        note.setToolTip(FORMULA)
        layout.addWidget(note)
        self._refresh()

    def _set_factor_text(self, text):
        blocked = self.factor_edit.blockSignals(True)
        try:
            self.factor_edit.setText(text)
        finally:
            self.factor_edit.blockSignals(blocked)

    def _factor_edited(self, text):
        self._factor = _finite(text, positive=True)
        self._factor_basis = self._basis
        self._refresh()
        self.correction_changed.emit()

    def restore_correction(self, state):
        if self.rational:
            return
        self._restore_correction = None if state is None else normalise_snczi_correction(state)
        self._factor = self._factor_basis = None
        self._set_factor_text('')
        self._last_key = None
        self._refresh()

    def correction_snapshot(self):
        if (self.rational or self._basis is None or self._basis != self._factor_basis
                or self._factor is None):
            return None
        fingerprint, period = self._basis
        return dict(version=1, fingerprint=fingerprint, period=period, factor=self._factor)

    def set_rational(self, storm, p0, message=''):
        self._storm, self._native_p0 = storm, _finite(p0)
        self._message = str(message)
        self._refresh()

    def set_snczi(self, storm, raw_p0, coverage, basis, message=''):
        self._storm, self._raw_p0 = storm, _finite(raw_p0)
        self._coverage, self._basis, self._message = coverage, basis, str(message)
        self.factor_edit.setEnabled(basis is not None)
        if basis is not None:
            if self._restore_correction is not None:
                saved = self._restore_correction
                self._restore_correction = None
                if (saved['fingerprint'], saved['period']) == basis:
                    self._factor, self._factor_basis = saved['factor'], basis
                    self._set_factor_text(format(self._factor, '.15g').replace('.', ','))
            if self._factor_basis != basis:
                self._factor = None
                self._factor_basis = basis
                self._set_factor_text('')
        self._refresh()

    def _refresh(self):
        if self.rational:
            p0 = self._native_p0
            self.source.setText("P0′ corregido (Método Racional de CAUMAX): "
                                + (_number(p0) + ' mm' if p0 is not None else 'pendiente'))
            problem = 'Falta P0′ corregido válido del Método Racional.'
        else:
            factor = self._factor if self._basis is not None and self._factor_basis == self._basis else None
            p0 = None if factor is None or self._raw_p0 is None else _finite(self._raw_p0 * factor)
            coverage = '' if self._coverage is None else f' · Área válida: {_number(100*self._coverage)} %'
            self.source.setText("SNCZI · P0 medio: " + _number(self._raw_p0) + " mm" + coverage
                                + " · P0′ = P0 × β: " + _number(p0) + " mm")
            problem = ('Falta P0 medio válido de la cuenca activa.' if self._raw_p0 is None else
                       'Indica el factor corrector total para esta cuenca y período de retorno.')
        key = (self._storm, p0, self._message, problem)
        if key == self._last_key:
            return
        self._last_key = key
        old_selected = self.table.currentRow()
        self.result = None
        if self._message:
            self.status.setText(self._message)
        elif self._storm is None:
            self.status.setText('Esperando un aguacero válido en Aguacero Bloques.')
        elif p0 is None:
            self.status.setText(problem)
        else:
            try:
                self.result = calculate_runoff(self._storm, p0)
                self.status.clear()
            except (TypeError, ValueError, ArithmeticError) as error:
                self.status.setText(str(error))
        self._fill_table()
        for plot in (self.incremental_plot, self.accumulated_plot):
            plot.set_result(self.result)
        if self.result is None:
            self.summary.clear()
            return
        r = self.result
        threshold = ("P0′ no alcanzado" if r.threshold_time_minutes is None else
                     f"Umbral alcanzado en t = {_number(r.threshold_time_minutes)} min "
                     f"(bloque {r.threshold_block_index})")
        self.summary.setText(
            f"S = {_number(r.retention_mm)} mm · CN equivalente = {_number(r.curve_number)}\n"
            f"P total = {_number(r.precipitation_total_mm)} mm · E total = {_number(r.runoff_total_mm)} mm"
            f" · C global = {_number(r.global_coefficient, 3)}\n{threshold}")
        if 0 <= old_selected < len(r.blocks):
            self.select_interval(old_selected)

    def _fill_table(self):
        self._selecting = True
        blocked = self.table.blockSignals(True)
        try:
            self.table.clearContents()
            self.table.setRowCount(0 if self.result is None else len(self.result.blocks))
            if self.result is None:
                return
            for index, row in enumerate(self.result.blocks):
                values = ((row.index, row.start_minutes, row.end_minutes), row.precipitation_mm,
                          row.precipitation_cumulative_mm, row.runoff_mm, row.runoff_cumulative_mm,
                          row.incremental_coefficient, row.cumulative_coefficient)
                texts = [f'{row.index}: {_number(row.start_minutes, 1)}–{_number(row.end_minutes, 1)}',
                         *(_number(value) for value in values[1:5]),
                         *(_number(value, 3) for value in values[5:])]
                for column, (text, value) in enumerate(zip(texts, values)):
                    item = QTableWidgetItem(text)
                    item.setData(Qt.UserRole, value)
                    item.setTextAlignment(Qt.AlignCenter)
                    if row.index == self.result.threshold_block_index:
                        item.setBackground(QColor('#FFF0CC'))
                    self.table.setItem(index, column, item)
        finally:
            self.table.blockSignals(blocked)
            self._selecting = False

    def _table_selected(self, row, *_):
        if not self._selecting:
            self.select_interval(row, from_table=True)

    def select_interval(self, row, from_table=False):
        if self._selecting or self.result is None:
            return
        if not 0 <= row < len(self.result.blocks):
            row = None
        self._selecting = True
        try:
            if row is not None and not from_table:
                self.table.setCurrentCell(row, 0)
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, 0))
            for plot in (self.incremental_plot, self.accumulated_plot):
                plot.select_interval(row)
        finally:
            self._selecting = False
