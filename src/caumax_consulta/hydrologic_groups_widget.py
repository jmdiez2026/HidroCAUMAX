"""Two independent map controls, one exclusive soil group interpretation."""
from pathlib import Path

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget)

from .hydrologic_groups import (DESCRIPTIONS, HYSOGS_SOURCE, IGME_SOURCE,
    interpretation, summarize_hysogs, igme_balance, COLORS)
from .layer_transparency import LayerTransparency


def source_link(parent, label, url):
    link = QLabel(f'Fuente: <a href="{url}">{label}</a>', parent)
    link.setTextFormat(Qt.RichText)
    link.setOpenExternalLinks(True)
    link.setWordWrap(True)
    return link


class HydrologicGroupsWidget(QWidget):
    igme_clip_requested = pyqtSignal()

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.models = {'hysogs': (), 'igme': ()}
        self.status = {'hysogs': 'Pendiente de cálculo.', 'igme': 'Pendiente de cálculo.'}
        self.igme_exclusions = ''
        self.dual = ()
        self.checks = {}
        self.heading_widgets = {}
        self.heading_labels = {}
        self.heading_info = {}
        self.buttons = QButtonGroup(self)
        self.buttons.setExclusive(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        pair = QHBoxLayout()
        pair.setSpacing(6)
        outer.addLayout(pair)
        for key, title, source, url in (
                ('igme', 'Grupos hidrológicos IGME-Permeabilidad (1:200.000)', 'IGME · Mapa de permeabilidades 1:200.000', IGME_SOURCE),
                ('hysogs', 'Grupos hidrológicos HYSOGs (250x250m)', 'HYSOGs250m · ORNL DAAC', HYSOGS_SOURCE)):
            card = QWidget(self)
            col = QVBoxLayout(card)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            heading_widget = QWidget(card)
            self.heading_widgets[key] = heading_widget
            heading = QHBoxLayout(heading_widget)
            heading.setContentsMargins(0, 0, 0, 0)
            heading.setSpacing(3)
            check = QCheckBox(card)
            check.setAccessibleName(title)
            check.setToolTip('Seleccionar este método para la tabla e interpretación.')
            check.setObjectName('HidroCAUMAXSoilMethod_' + key)
            self.buttons.addButton(check)
            self.checks[key] = check
            label = QLabel(title, heading_widget)
            self.heading_labels[key] = label
            label.setWordWrap(True)
            label.setStyleSheet('font-weight: bold;')
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            heading.addWidget(check, 0, Qt.AlignVCenter)
            heading.addWidget(label, 1)
            from .po_soil_widget import info_button
            self.heading_info[key] = info_button(heading_widget,key)
            heading.addWidget(self.heading_info[key], 0, Qt.AlignVCenter)
            col.addWidget(heading_widget,0)
            box = QGroupBox(card)
            controls = QVBoxLayout(box)
            controls.setContentsMargins(6, 4, 6, 5)
            controls.setSpacing(3)
            if key == 'hysogs':
                owner.soil_groups_export_button.hide()
                controls.addWidget(owner._soil_groups_actions, 0, Qt.AlignLeft)
                owner.soil_transparency = LayerTransparency(box, 'HYSOGs', 38)
                controls.addWidget(owner.soil_transparency)
            else:
                self.igme_clip = QPushButton(QIcon(str(Path(__file__).parent / 'assets' /
                    'recorte_hysogs.svg')), 'Recortar', box)
                self.igme_clip.setEnabled(False)
                self.igme_clip.setToolTip('Mostrar los grupos A–D IGME de la divisoria activa. Vuelve a pulsar para retirarlos.')
                self.igme_clip.clicked.connect(self.igme_clip_requested.emit)
                controls.addWidget(self.igme_clip, 0, Qt.AlignLeft)
                self.igme_transparency = LayerTransparency(box, 'IGMEGroups', 38)
                controls.addWidget(self.igme_transparency)
            controls.addWidget(source_link(box, source, url))
            controls.addStretch(1)
            col.addWidget(box,1)
            pair.addWidget(card, 1)
        self.result = QGroupBox('Grupos hidrológicos del suelo', self)
        res = QVBoxLayout(self.result)
        res.setContentsMargins(6, 4, 6, 5)
        res.setSpacing(3)
        self.table = QTableWidget(0, 4, self.result)
        self.table.setHorizontalHeaderLabels(('Grupo', 'Comportamiento hidrológico',
                                               'Superficie (km²)', 'Superficie (%)'))
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for i in (0, 2, 3):
            header.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        res.addWidget(self.table)
        self.message = QLabel(self.result)
        self.message.setWordWrap(True)
        res.addWidget(self.message)
        title = QLabel('Interpretación Grupos hidrológicos del suelo', self.result)
        title.setStyleSheet('font-weight: bold;')
        res.addWidget(title)
        self.text = QLabel(self.result)
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.PlainText)
        res.addWidget(self.text)
        outer.addWidget(self.result)
        for check in self.checks.values():
            check.toggled.connect(lambda checked: self.refresh() if checked else None)
        self.checks['igme'].setChecked(True)
        self.fit_headings()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit_headings()

    def fit_headings(self):
        # Both maps keep aligned controls, even when the longer IGME title
        # or its source link wraps at narrower dialogue widths.
        if len(self.heading_widgets)!=2:
            return
        available=max(1,(self.width()-6)//2)
        height=0
        for key,label in self.heading_labels.items():
            check=self.checks[key]
            info=self.heading_info[key]
            text_width=max(1,available-check.sizeHint().width()-info.width()-6)
            height=max(height,label.heightForWidth(text_width),check.sizeHint().height(),info.height())
        for heading in self.heading_widgets.values():
            if heading.minimumHeight()!=height or heading.maximumHeight()!=height:
                heading.setFixedHeight(height)

    def set_method(self, method):
        if method in self.checks and not self.checks[method].isChecked():
            self.checks[method].setChecked(True)

    def sync_choice(self, previous, choice):
        # Both maps can be compared above, but this lower table shows exactly
        # one. Follow a newly checked method, an explicit switch of the applied
        # layer, or the restored preference. Retain manual inspection otherwise.
        if previous is None:
            self.set_method(choice['active'])
            return
        added=set(choice['checked'])-set(previous['checked'])
        if choice['active']!=previous['active']:
            self.set_method(choice['active'])
        elif len(added)==1:
            self.set_method(next(iter(added)))
        elif not any(self.checks[m].isChecked() for m in choice['checked']):
            self.set_method(choice['active'])

    def fit_clip_buttons(self):
        reference=self.owner.clc2000_widget.clip_button
        size=reference.sizeHint()
        for button in (self.igme_clip,self.owner.soil_groups_clip_button):
            if button.styleSheet()!=reference.styleSheet():
                button.setStyleSheet(reference.styleSheet())
            if button.iconSize()!=reference.iconSize():
                button.setIconSize(reference.iconSize())
            if button.font()!=reference.font():
                button.setFont(reference.font())
            if button.minimumSize()!=size or button.maximumSize()!=size:
                button.setFixedSize(size)

    def set_hysogs_rows(self, rows):
        self.models['hysogs'], self.dual = summarize_hysogs(rows) if rows else ((), ())
        self.refresh()

    def set_igme_result(self, result):
        balance = igme_balance(result) if result is not None else ()
        self.models['igme'] = tuple(row for row in balance if row[0] in COLORS)
        excluded = [f'{group} {area:.4f} km² ({pct:.2f} %)'.replace('.', ',')
                    for group, area, pct in balance if group not in COLORS and area > 0]
        self.igme_exclusions = ('Fuera de A–D · ' + ' · '.join(excluded)
                                + '. Porcentajes sobre la cuenca completa.') if excluded else ''
        self.refresh()

    def set_status(self, key, text):
        self.status[key] = text
        self.refresh()

    def refresh(self):
        method = 'igme' if self.checks['igme'].isChecked() else 'hysogs'
        self.result.setTitle('Grupos hidrológicos del suelo · ' +
                             ('IGME-Permeabilidad' if method == 'igme' else 'HYSOGs'))
        balance = self.models[method]
        rows = tuple(row for row in balance if row[0] in COLORS)
        message = self.status[method]
        if method == 'igme' and self.igme_exclusions:
            message = '\n'.join(filter(None, (message, self.igme_exclusions)))
        self.message.setText(message)
        self.message.setVisible(bool(message))
        self.table.setRowCount(len(rows))
        for i, (group, area, percent) in enumerate(rows):
            description = DESCRIPTIONS[group][0]
            text = (group, description, f'{area:.3f}'.replace('.', ','),
                    f'{percent:.2f}'.replace('.', ','))
            for j, value in enumerate(text):
                item = QTableWidgetItem(value)
                if j != 1:
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(i, j, item)
        row_height = self.table.fontMetrics().height() + 5
        self.table.verticalHeader().setMinimumSectionSize(row_height)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(row_height)
        for i in range(len(rows)):
            self.table.setRowHeight(i, row_height)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height() +
            sum(self.table.rowHeight(i) for i in range(len(rows))) + 2*self.table.frameWidth())
        self.table.setVisible(bool(rows))
        self.text.setText(interpretation(method, balance, self.dual if method == 'hysogs' else ()))
        self.updateGeometry()

