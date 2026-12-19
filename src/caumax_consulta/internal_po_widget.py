"""Basin-scale breakdown and editable CLC assumptions for the internal Po grid."""
from itertools import groupby

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QScrollArea, QSizePolicy, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from .internal_po_rules import options_for, resolve_rule


def _number(value):
    if value is None:
        return '—'
    if 0 < value < 0.005:
        return '<0,01'
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


def _clc(row):
    return str(row.get('clc_code') or row['code'])[:3]


_ORIGINS = (('clc5', 'CLC original de 5 cifras'), ('siose', 'Estimación con SIOSE 2005'),
            ('clc3', 'CLC general de 3 cifras'))


def _source_tips(info):
    """Keep the original inputs distinct from the SNCZI rows they resolve to."""
    sources = (info.get('land_cover') or {}).get('codes', {})
    overrides = info.get('overrides') or {}
    lines = {}
    # Saved evidence is grouped by output code. Several input classes may
    # contribute to that code, so report sources at basin level only.
    for key, label in _ORIGINS:
        for code in sources.get(key, ()):
            lines.setdefault(code, []).append(label)
    tips = {code: ['Fuentes en la cuenca · ' + ' · '.join(labels)]
            for code, labels in lines.items()}
    for code in sorted(set(info.get('codes', ()))):
        rule = resolve_rule(code, overrides)
        if rule is None:
            continue
        detail = f'CLC {code} → SNCZI {rule.code}'
        if code in overrides:
            detail += ' · elección del usuario'
        elif rule.note:
            detail += ' · asignación supuesta'
        if rule.note or code in overrides:
            detail += f' ({rule.description})'
        tips.setdefault(rule.code, []).append(detail)
    return {code: '\n'.join(parts) for code, parts in tips.items()}


def _clc_origin(codes, assumptions, evidence=None):
    codes = {str(code) for code in codes}
    if not codes:
        return ''
    national = sum(len(code) == 5 for code in codes)
    general = sum(len(code) == 3 for code in codes)
    assumed = '1 asignación supuesta' if assumptions == 1 else f'{assumptions} asignaciones supuestas'
    source = ''
    if evidence:
        source = evidence.get('source') or ''
        percent = evidence['percent']
        if percent.get('siose', 0) > 0:
            parts = [f'{label} {_number(percent[key])} %' for key, label in _ORIGINS if percent.get(key)]
            if sum(percent.values()) < 99.995:
                parts.append(f'Sin cobertura {_number(100 - sum(percent.values()))} %')
            return ((source + '\n' if source else '') + 'Superficie de la cuenca · ' + ' · '.join(parts) +
                    f'. {assumed}.\nSIOSE 2005 es posterior a CLC2000. '
                    'Consulta el origen al situar el ratón sobre el código.')
        if percent.get('clc5'):
            source += (' · ' if source else '') + f"Con código original de 5 cifras en el {_number(percent['clc5'])} % de la cuenca"
    text = f'Origen CLC2000 · {national} de 5 cifras · {general} de 3 cifras (generales) · {assumed}.'
    return text + ('\n' + source if source else '')


def detail_button(parent, title, *, expanded=False):
    button = QToolButton(parent)
    button.setText('Ver tabla detallada')
    button.setAccessibleName(f'Ver tabla detallada de {title}')
    button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    button.setCheckable(True)
    button.setChecked(expanded)
    button.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
    button.toggled.connect(lambda opened: button.setArrowType(Qt.DownArrow if opened else Qt.RightArrow))
    button.hide()
    return button


def style_adjust_button(button):
    button.setStyleSheet('QToolButton {background: #d7edcf; color: #174b28; '
                         'border: 1px solid #8cb381; border-radius: 2px; padding: 0px 4px;} '
                         'QToolButton:hover {background: #bde0b0;}')
    button.setFixedHeight(button.fontMetrics().height() + 2)


class InternalPoTable(QTableWidget):
    """Two-level heading and one merged cell per hydrological group."""

    height_changed = pyqtSignal()
    highlight_requested = pyqtSignal(tuple)
    REFERENCE = False
    HEADINGS = ('Grupo\nhidrológico', 'Código', 'Descripción', 'Pendiente\n(%)',
                'Laboreo\nR/N', 'Umbral\nPo (mm)', 'Superficie\n(km²)', 'Superficie\n(%)')
    COMPACT = HEADINGS[:5] + ('Po\n(mm)', 'Sup.\n(km²)', 'Sup.\n(%)')
    SHORT = ('Grupo\nhidrol.', 'Código', 'Descripción', 'Pend.\n(%)',
             'Lab.\nR/N', 'Po\n(mm)', 'Sup.\n(km²)', 'Sup.\n(%)')

    def __init__(self, parent):
        super().__init__(2, len(self.HEADINGS), parent)
        self.setObjectName('HidroCAUMAXPoReferenceTable' if self.REFERENCE else 'HidroCAUMAXPoInternalTable')
        self.setEditTriggers(self.NoEditTriggers)
        self.setSelectionBehavior(self.SelectRows)
        self.setSelectionMode(self.SingleSelection)
        self.setTextElideMode(Qt.ElideNone)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for header in (self.horizontalHeader(), self.verticalHeader()):
            header.hide()
            header.setMinimumSectionSize(0)
            header.setSectionResizeMode(QHeaderView.Fixed)
        self._rows = ()
        self.cellClicked.connect(self._clicked)
        self.set_rows([])

    def _clicked(self, index, column):
        if not 2 <= index < len(self._rows) + 2:
            return
        row = self._rows[index - 2]
        fields = ('group', 'code', 'description', 'slope', 'tillage')
        if self.REFERENCE:
            fields += ('po', 'internal_po')
        count = 1 if column == 0 else 3 if column <= 2 and not self.REFERENCE else len(fields)
        self.highlight_requested.emit(tuple(row[key] for key in fields[:count]))

    def select_key(self, key, *, group=False):
        for index, row in enumerate(self._rows, 2):
            if (str(row['group']) if group else _clc(row)) == str(key):
                self.selectRow(index)
                self.scrollToItem(self.item(index, 1))
                break

    def _heading(self, row, col, text):
        item = QTableWidgetItem(text)
        item.setFlags(Qt.ItemIsEnabled)
        item.setBackground(QColor('#e8f2f8'))
        item.setForeground(QColor('#103e5a'))
        item.setTextAlignment(Qt.AlignCenter)
        item.setToolTip(text.replace('\n', ' '))
        self.setItem(row, col, item)

    def set_source_tips(self, tips):
        self._sources = tips
        for index, row in enumerate(self._rows, 2):
            self._source_tip(index, row)

    def _source_tip(self, index, row):
        item = self.item(index, 1)
        if item is not None:
            origin = getattr(self, '_sources', {}).get(str(row['code']))
            text = self._tooltip(row, 1)
            item.setToolTip(f'{origin}\n{text}' if origin else text)

    def set_rows(self, rows):
        rows = sorted(rows, key=lambda row: (str(row['group']), str(row['code'])))
        if self._rows == rows:
            return
        self._rows = rows
        self.clearSpans()
        self.clearContents()
        self.setRowCount(len(rows) + 2)
        self._heading(0, 1, 'Uso del suelo Corine Land Cover')
        self.setSpan(0, 1, 1, 2)
        for column, heading in enumerate(self.HEADINGS):
            row = int(column in (1, 2))
            self._heading(row, column, heading)
            if not row:
                self.setSpan(0, column, 2, 1)
        for index, row in enumerate(rows, 2):
            cells = self._cells(row)
            for column, value in enumerate(cells):
                item = QTableWidgetItem(str(value))
                item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft if column == 2 else Qt.AlignCenter)
                item.setToolTip(self._tooltip(row, column))
                self.setItem(index, column, item)
            self._source_tip(index, row)
        start = 2
        for group, items in groupby(rows, key=lambda row: row['group']):
            count = sum(1 for _ in items)
            if count > 1:
                self.setSpan(start, 0, count, 1)
            start += count
        self._fit()

    def _cells(self, row):
        return (row['group'], row['code'], row['description'], row['slope'], row['tillage'],
                _number(row['po']), _number(row['area_km2']), _number(row['percent']))

    def summary_text(self, origin):
        # A polygon can miss all cell centres. Count the codes that actually
        # appear in this table, independently of the source inventory.
        count = len({str(row['code']) for row in self._rows if str(row['code']).isdigit()})
        if not count:
            return ''
        codes = '1 código SNCZI' if count == 1 else f'{count} códigos SNCZI distintos'
        text = f'{codes} en {len(self._rows)} {"fila" if len(self._rows) == 1 else "filas"}'
        if self.REFERENCE:
            text += ' al cruzar las clases internas con el Po del ráster'
        return text + '.' + ('\n' + origin if origin else '')

    def _tooltip(self, row, column):
        area = ('todo el grupo hidrológico' if column == 0 else
                'este uso dentro del grupo' if column <= 2 else
                'este uso, pendiente y laboreo dentro del grupo')
        return (f"CLC2000 {_clc(row)} · SNCZI {row['code']} · {row['description']}\n"
                f'Pulsa para destacar {area} en el mapa. Vuelve a pulsar para quitarlo.')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        if not self.item(0, 0):
            return
        metrics = self.fontMetrics()
        available = self.viewport().width()
        step = metrics.height() + 5
        for labels in (self.HEADINGS, self.COMPACT, self.SHORT):
            widths = [max(metrics.horizontalAdvance(line) for line in text.splitlines()) + 8
                      for text in labels]
            for col in (0, 1, *range(3, self.columnCount())):
                for i in range(2, self.rowCount()):
                    widths[col] = max(widths[col], metrics.horizontalAdvance(self.item(i, col).text()) + 9)
            widths[2] += available - sum(widths)
            if widths[2] >= metrics.horizontalAdvance('Uso del suelo Corine Land Cover') + 12 - widths[1]:
                break
        # Fold slope and tillage into the description before clipping any values.
        fold = widths[2] < metrics.horizontalAdvance('Descripción') + 18
        for col in (3, 4):
            self.setColumnHidden(col, fold)
            if fold:
                widths[2] += widths[col]
        title = 'Uso del suelo Corine Land Cover'
        if widths[2] + widths[1] < metrics.horizontalAdvance(title) + 8:
            title = 'Uso del suelo CLC'
        self.item(0, 1).setText(title)
        for col, width in enumerate(widths):
            self.setColumnWidth(col, max(1, width))
            self.item(int(col in (1, 2)), col).setText(labels[col])
        self.setRowHeight(0, step)
        self.setRowHeight(1, step)
        for index, row in enumerate(self._rows, 2):
            text = row['description']
            if fold and row['slope'] != '—':
                text += f"\nPend. {row['slope']} · {row['tillage']}"
            if self.item(index, 2).text() != text:
                self.item(index, 2).setText(text)
            rect = metrics.boundingRect(0, 0, max(1, widths[2] - 10), 10000, Qt.TextWordWrap, text)
            self.setRowHeight(index, max(step, rect.height() + 7))
        height = min(self.verticalHeader().length(), 14 * step) + self.frameWidth() * 2
        if self.minimumHeight() != height:
            self.setFixedHeight(height)
            self.height_changed.emit()


class InternalPoPanel(QWidget):
    """Show the assumptions used for each land cover and the resulting areas."""

    overrides_changed = pyqtSignal(dict)
    burn_reset_requested = pyqtSignal()
    height_changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._choices = {}
        self._overrides = {}
        self._last = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        heading = QHBoxLayout()
        self.title = label = QLabel('HidroCAUMAX CLC · Capa MDT', self)
        label.setWordWrap(True)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        heading.addWidget(label, 1)
        self.details_button = detail_button(self, 'HidroCAUMAX', expanded=True)
        self.details_button.hide()
        self.rules_button = QToolButton(self)
        self.rules_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.rules_button.setText('Ajustar uso')
        style_adjust_button(self.rules_button)
        self.rules_button.setToolTip('Elegir el uso y laboreo de la tabla SNCZI para cada código CLC2000 con varias opciones.')
        self.rules_button.setEnabled(False)
        self.rules_button.clicked.connect(self._adjust)
        self.rules_button.hide()
        layout.addLayout(heading)
        self.burn_row = QWidget(self)
        fire = QHBoxLayout(self.burn_row)
        fire.setContentsMargins(0, 0, 0, 0)
        self.burn_label = self._text(self.burn_row)
        self.burn_label.setStyleSheet('font-weight: bold; color: #a13e12')
        fire.addWidget(self.burn_label, 1)
        self.burn_reset = QToolButton(self.burn_row)
        self.burn_reset.setText('Restaurar P₀ original')
        self.burn_reset.clicked.connect(lambda checked=False: self.burn_reset_requested.emit())
        fire.addWidget(self.burn_reset)
        layout.addWidget(self.burn_row)
        self.burn_row.hide()
        self.siose_button = QToolButton(self)
        self.siose_button.setText('Calcular P₀ con SIOSE AR…')
        self.siose_button.setToolTip('Seleccionar GeoPackage, revisar equivalencias y generar otro ráster sin cambiar el caudal activo.')
        layout.addWidget(self.siose_button, 0, Qt.AlignLeft)
        self.summary = self._text(self)
        self.summary.hide()
        layout.addWidget(self.summary)
        self.table = InternalPoTable(self)
        self.table.height_changed.connect(self.height_changed)
        layout.addWidget(self.table)
        self.status = self._text(self)
        self.set_status('Pendiente de cálculo.')
        layout.addWidget(self.status)
        self.notes = self._text(self)
        notes_row = QHBoxLayout()
        notes_row.setContentsMargins(0, 0, 0, 0)
        notes_row.addWidget(self.notes, 1)
        notes_row.addWidget(self.rules_button, 0, Qt.AlignRight | Qt.AlignTop)
        layout.addLayout(notes_row)
        self.interpretation_box = QGroupBox('Interpretación Umbral de Escorrentía Po', self)
        interpretation_layout = QVBoxLayout(self.interpretation_box)
        interpretation_layout.setContentsMargins(6, 4, 6, 5)
        self.interpretation = self._text(self.interpretation_box)
        interpretation_layout.addWidget(self.interpretation)
        self.interpretation_box.hide()
        layout.addWidget(self.interpretation_box)
        self.details_button.toggled.connect(self._expand)
        # Keep the optional breakdowns available to the map-link API, outside
        # the visible layout. Only the internal classification has a dropdown.
        from .po_reference_panel import PoReferencePanel
        self.references = {}
        for source, title in (('miteco500', 'MITECO · 500 × 500 m'),
                              ('adr100', 'AdrLBallesteros · 100 × 100 m')):
            section = PoReferencePanel(self, title, source=source)
            section.hide()
            self.references[source] = section

    def _expand(self, expanded):
        self.summary.setVisible(expanded and bool(self.summary.text()))
        self.table.setVisible(expanded)
        self.notes.setVisible(expanded and bool(self.notes.text()))
        self.height_changed.emit()

    @staticmethod
    def _text(parent):
        label = QLabel(parent)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return label

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.height_changed.emit()

    def set_status(self, text):
        self.status.setText(text or '')
        self.status.setVisible(bool(text))
        self.height_changed.emit()

    def refresh(self, stats, info):
        if (stats, info) == self._last:
            return
        self._last = stats, info
        scenario = info.get('burn_scenario')
        self.burn_row.setVisible(bool(scenario))
        if scenario:
            self.burn_label.setText('P₀ posincendio supervisado · ' +
                _number(scenario.get('burned_km2')) + ' km² · ' +
                ' / '.join(scenario.get('dates', ())))
        self.table.set_rows(info.get('rows', []))
        self._choices = {str(code): opts for code in info.get('codes', [])
                         if len(opts := options_for(code)) > 1}
        self._overrides = info.get('overrides', {})
        evidence = info.get('land_cover')
        origin = _clc_origin(info.get('codes', []), len(self._choices.keys() - self._overrides.keys()), evidence)
        tips = _source_tips(info)
        self.table.set_source_tips(tips)
        self.summary.setText(self.table.summary_text(''))
        self.summary.setToolTip(origin)
        self.summary.setVisible(self.details_button.isChecked() and bool(self.summary.text()))
        for section in self.references.values():
            section.table.set_source_tips(tips)
            section.set_origin(origin)
        self.rules_button.setEnabled(bool(self._choices))
        self.rules_button.setVisible(bool(self._choices.keys() - self._overrides.keys()))
        notes = '\n'.join(info.get('notes', []))
        if self._choices.keys() - self._overrides.keys() and not notes:
            notes = 'Hay equivalencias CLC–SNCZI supuestas pendientes de revisión.'
        self.notes.setText(notes)
        self.notes.setVisible(self.details_button.isChecked() and bool(self.notes.text()))
        interpretation = ''
        if stats and info:
            from .internal_po_interpretation import interpret_internal_po
            interpretation = interpret_internal_po(stats, info)
        self.interpretation.setText(interpretation or '')
        self.interpretation_box.setVisible(bool(interpretation))
        self.height_changed.emit()

    def _adjust(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Correspondencia CLC2000 y SNCZI')
        layout = QVBoxLayout(dialog)
        instructions = self._text(dialog)
        instructions.setText('Selecciona el uso y laboreo de cada código CLC2000. '
                             'R indica laboreo según la máxima pendiente y N según las curvas de nivel.')
        layout.addWidget(instructions)
        scroll = QScrollArea(dialog)
        scroll.setWidgetResizable(True)
        body = QWidget(scroll)
        form = QFormLayout(body)
        controls = {}
        for code, options in self._choices.items():
            combo = QComboBox(body)
            for option in options:
                combo.addItem(option.label, option.key)
            combo.setCurrentIndex(max(0, combo.findData(self._overrides.get(code, ''))))
            combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            form.addRow('CLC ' + code, combo)
            controls[code] = combo
        scroll.setWidget(body)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(640, min(520, form.sizeHint().height() + 120))
        if dialog.exec_() == QDialog.Accepted:
            overrides = dict(self._overrides)
            for code, combo in controls.items():
                if combo.currentIndex() == 0:
                    overrides.pop(code, None)
                else:
                    overrides[code] = combo.currentData()
            if overrides != self._overrides:
                self.overrides_changed.emit(overrides)
        dialog.deleteLater()
