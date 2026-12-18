"""Compact preference controls and source documentation for internal P0."""
from qgis.PyQt.QtCore import Qt, QSize, QSignalBlocker, pyqtSignal
from qgis.PyQt.QtWidgets import (QGridLayout, QCheckBox, QComboBox, QGroupBox, QHBoxLayout,
    QLabel, QMessageBox, QStyle, QToolButton, QVBoxLayout)
from .po_soil import METHODS, NAMES, normalise_choice, summary
from .hydrologic_groups import HYSOGS_SOURCE, IGME_SOURCE, METHOD_SOURCE

# Only new interactive analyses. Legacy sessions without provenance used HYSOGs.
NEW_SOIL_CHOICE = dict(checked=['igme'],active='igme')

INFO = {
    'hysogs': ('HYSOGs250m clasifica el potencial de infiltración del suelo (A–D) a partir de sus propiedades. '
               'Los grupos duales se asignan a D si no consta drenaje artificial.',
               HYSOGS_SOURCE,'Ficha técnica HYSOGs250m · ORNL DAAC'),
    'igme': ('El mapa de permeabilidades IGME 1:200.000 se reclasifica según SIOSE2CN: muy alta/alta → A; '
             'media → B; baja → C; muy baja → D. Es una aproximación del sustrato y no una medición directa del suelo.',
             IGME_SOURCE,'Ficha técnica del mapa de permeabilidades · IGME')
}


def info_button(parent, method):
    button = QToolButton(parent)
    button.setIcon(parent.style().standardIcon(QStyle.SP_MessageBoxInformation))
    button.setAutoRaise(True)
    size=round(.9*(parent.fontMetrics().height()+4))
    icon=round(.9*button.iconSize().height())
    button.setIconSize(QSize(icon,icon))
    button.setFixedSize(size,size)
    button.setToolTip('Información sobre '+NAMES[method])
    def show():
        description,url,label=INFO[method]
        box=QMessageBox(parent)
        box.setWindowTitle(NAMES[method])
        box.setTextFormat(Qt.RichText)
        text=description+f'<p><a href="{url}">{label}</a></p>'
        if method=='igme':
            text+=f'<p><a href="{METHOD_SOURCE}">Criterio de clasificación SIOSE2CN</a></p>'
        box.setText(text)
        box.setTextInteractionFlags(Qt.TextBrowserInteraction)
        box.setStandardButtons(QMessageBox.Close)
        for label_widget in box.findChildren(QLabel):
            label_widget.setOpenExternalLinks(True)
        box.exec_()
    button.clicked.connect(show)
    return button


class PoSoilWidget(QGroupBox):
    changed=pyqtSignal(dict)

    def __init__(self,parent):
        super().__init__('Grupos hidrológicos para calcular P₀',parent)
        self.choice=normalise_choice(NEW_SOIL_CHOICE)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(6,4,6,5);layout.setSpacing(2)
        self.checks={};self.values={};self.info={}
        grid=QGridLayout()
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(2,1)
        layout.addLayout(grid)
        for i,method in enumerate(METHODS):
            check=QCheckBox(NAMES[method],self)
            check.setObjectName('HidroCAUMAXPoSoil_'+method)
            self.checks[method]=check
            grid.addWidget(check,i,0,Qt.AlignLeft | Qt.AlignVCenter)
            self.info[method]=info_button(self,method)
            grid.addWidget(self.info[method],i,1)
            label=QLabel(self);label.setTextFormat(Qt.RichText);label.setWordWrap(True)
            self.values[method]=label;grid.addWidget(label,i,2)
            check.toggled.connect(lambda yes,m=method:self._toggle(m,yes))
        self.apply_row=QHBoxLayout();self.apply_row.setSpacing(4)
        self.apply_label=QLabel('Aplicar al cálculo:',self)
        self.apply=QComboBox(self)
        self.apply.setObjectName('HidroCAUMAXPoSoilActive')
        self.apply_row.addWidget(self.apply_label)
        self.apply_row.addWidget(self.apply)
        self.apply_row.addStretch(1)
        layout.addLayout(self.apply_row)
        self.apply.currentIndexChanged.connect(self._apply)
        self.note=QLabel(self);self.note.setWordWrap(True);layout.addWidget(self.note)
        self.sync(self.choice,{},None)

    def _toggle(self,method,yes):
        checked=set(self.choice['checked'])
        if yes: checked.add(method)
        else: checked.discard(method)
        if not checked:
            with QSignalBlocker(self.checks[method]): self.checks[method].setChecked(True)
            return
        active=self.choice['active'] if self.choice['active'] in checked else next(iter(checked))
        choice=normalise_choice(dict(checked=list(checked),active=active))
        self.changed.emit(choice)

    def _apply(self,_):
        active=self.apply.currentData()
        if active and active!=self.choice['active']:
            self.changed.emit(dict(checked=self.choice['checked'],active=active))

    def sync(self,choice,info,stats,pending="En cálculo"):
        self.choice=normalise_choice(choice)
        active=self.choice['active']
        checked=self.choice['checked']
        with QSignalBlocker(self.apply):
            self.apply.clear()
            for method in checked:self.apply.addItem(NAMES[method],method)
            self.apply.setCurrentIndex(self.apply.findData(active))
        self.apply.setEnabled(len(checked)>1)
        self.note.setText('Solo se aplica '+NAMES[active]+' al ráster, a la tabla y al método racional. '
                          'El otro resultado es únicamente comparativo.' if len(checked)>1 else
                          'Se aplica '+NAMES[active]+' al ráster, a la tabla y al método racional.')
        data=dict(info.get('soil_comparison',{}))
        if stats and info.get('soil_method','hysogs')==active:
            data[active]=summary(stats)
        for method in METHODS:
            with QSignalBlocker(self.checks[method]): self.checks[method].setChecked(method in checked)
            row=data.get(method,{})
            mean=row.get('mean_mm')
            if method not in checked:
                value=''
            elif mean is None:
                value=('Sin datos' if row else pending)
            else:
                value=f'{mean:.2f}'.replace('.',',')+' mm'
                coverage=row.get('valid_fraction')
                if coverage is not None and coverage<.99999:
                    value+=f' · cobertura {100*coverage:.1f} %'.replace('.',',')
            caption='Calculando' if value=='En cálculo' else f'P₀ medio: {value}'
            self.values[method].setText(f'<b style="color:#C00000">{caption}</b>' if value else '')
            self.values[method].setToolTip(row.get('error',''))
