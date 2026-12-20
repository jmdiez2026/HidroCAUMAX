"""Read-only, on-demand explanations of the two published Po rasters."""
from html import escape

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from qgis.core import QgsApplication, QgsTask

from .internal_po_widget import InternalPoTable, detail_button
from .po_soil_widget import po_mean_html


def _decimal(value, places=2):
    if 0 < value < 10 ** -places:
        return '<' + _decimal(10 ** -places, places)
    return f'{value:.{places}f}'.replace('.', ',')


class ReferencePoTable(InternalPoTable):
    # A reference row can cover only part of an internal class.
    REFERENCE = True
    HEADINGS = InternalPoTable.HEADINGS + ('Aporte\n(mm)',)
    COMPACT = InternalPoTable.COMPACT + ('Aporte\n(mm)',)
    SHORT = InternalPoTable.SHORT + ('Aporte\n(mm)',)

    def _fit(self):
        super()._fit()
        if self.item(0,1):
            self.item(0,1).setText('Cruce auxiliar CLC' if any(r.get('internal_po') is not None
                                                             for r in self._rows) else 'Ráster de P₀')

    def _cells(self, row):
        return super()._cells(row) + (_decimal(row['contribution_mm'], 3),)

    def _tooltip(self, row, column):
        text = (f"Po de la capa: {_decimal(row['po'])} mm\n"
                f"Superficie en la cuenca: {_decimal(row['area_km2'], 5)} km²\n"
                f"Aporte a la media: {_decimal(row['contribution_mm'], 5)} mm")
        if row.get('internal_po') is not None:
            text += (f"\nClase interna: {row['group']} · {row['code']} · {row['description']}"
                     f"\nPo interno de HidroCAUMAX: {_decimal(row['internal_po'])} mm")
        area = 'todo el grupo hidrológico' if column == 0 else 'la superficie de esta fila'
        return text + f'\nPulsa para destacar {area} en el mapa. Vuelve a pulsar para quitarlo.'


class _BreakdownTask(QgsTask):
    def __init__(self, title, context, callback):
        super().__init__('HidroCAUMAX · Desglose de Po · ' + title, QgsTask.CanCancel)
        self.context, self.callback = context, callback
        self.rows = []
        self.error = ''

    def run(self):
        try:
            from .po_reference_breakdown import reference_breakdown
            self.rows = reference_breakdown(*self.context, cancelled=self.isCanceled)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self.callback(self, success)


class PoReferencePanel(QWidget):
    """Opening a table must never select a raster for the rational method."""
    height_changed = pyqtSignal()

    def __init__(self, parent, title, *, source=None):
        super().__init__(parent)
        self._title = title
        self._source = source
        self._context = self._context_grid = self._task = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        heading = QHBoxLayout()
        self.title = QLabel(title, self)
        self.title.setWordWrap(True)
        self.title.setStyleSheet('font-weight: bold;')
        heading.addWidget(self.title, 1)
        self.details_button = detail_button(self, title)
        self.details_button.setEnabled(False)
        self.details_button.hide()
        layout.addLayout(heading)
        self._origin = ''
        self.summary = QLabel(self)
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.summary.hide()
        layout.addWidget(self.summary)
        self.table = ReferencePoTable(self)
        self.table.setAccessibleName('Desglose de Po · ' + title)
        self.table.height_changed.connect(self.height_changed)
        layout.addWidget(self.table)
        self.status = QLabel(self)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.table.hide()
        self.status.hide()
        self.details_button.toggled.connect(self._expand)

    def cancel(self):
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def set_origin(self, origin):
        self._origin = origin
        self._refresh_summary()

    def _refresh_summary(self):
        self.summary.setText(self.table.summary_text('Códigos del cruce auxiliar CLC2000 · grupos hidrológicos.'))
        self.summary.setVisible(self.details_button.isChecked() and bool(self.summary.text()))

    def set_context(self, analysis, result, internal):
        from .basin_hydrology import basin_fingerprint
        grid = ((basin_fingerprint(analysis), getattr(analysis, 'cell_width', None),
                 getattr(analysis, 'cell_height', None)) if analysis is not None else None)
        if (self._context and self._context[0] is analysis and self._context[1:] == (result, internal)
                and self._context_grid == grid):
            return False
        self.cancel()
        self._context = (analysis, result, internal)
        self._context_grid = grid
        self.table.set_rows([])
        self.summary.clear()
        self.summary.hide()
        self.table.hide()
        available = analysis is not None and (result or {}).get('mean_mm') is not None
        self.title.setText(self._title)
        self.details_button.setEnabled(available)
        if not available:
            self.details_button.setChecked(False)
        elif self.details_button.isChecked():
            self._expand(True)
        return True

    def _expand(self, opened):
        if not opened:
            self.cancel()
            self.summary.hide()
            self.status.hide()
            self.table.hide()
        elif self.table.rowCount() > 2:
            self.summary.setVisible(bool(self.summary.text()))
            self.table.show()
            self.status.show()
        elif self._task is None:
            self.status.setTextFormat(Qt.PlainText)
            self.status.setText('Calculando las superficies dentro de la cuenca…')
            self.status.show()
            self._task = _BreakdownTask(self._title, self._context, self._finished)
            if QgsApplication.taskManager().addTask(self._task) == 0:
                self._task = None
                self.status.setText('No se pudo iniciar el desglose de Po.')
        self.height_changed.emit()

    def _finished(self, task, success):
        if sip.isdeleted(self) or task is not self._task:
            return
        self._task = None
        if not success or not task.rows:
            self.status.setTextFormat(Qt.PlainText)
            self.status.setText(task.error or 'No se pudo completar el desglose. Cambia de fuente o de MDT para recalcularlo.')
        else:
            result = self._context[1]
            self.table.set_rows(task.rows)
            self._refresh_summary()
            self.table.show()
            detail = ('' if any(r.get('internal_po') is not None for r in task.rows) else
                      ' Falta la clasificación interna para identificar los usos.')
            if self._source == 'miteco500':
                detail += ('\nEl ráster de CAUMAX 3.0 aporta Po en mm. Incluye cambios de usos de '
                           '2006, 2012 y 2018.')
            self.status.setTextFormat(Qt.RichText)
            summary = (f"Superficie válida: {_decimal(result['valid_area_m2'] / 1e6)} km² "
                       f"({_decimal(result['valid_fraction'] * 100)} %).\n"
                       f"Aporte = Po × superficie de la fila / superficie válida.{detail}")
            self.status.setText(f"Po medio: {po_mean_html(_decimal(result['mean_mm']))} · "
                                + escape(summary).replace('\n', '<br/>'))
        self.height_changed.emit()
