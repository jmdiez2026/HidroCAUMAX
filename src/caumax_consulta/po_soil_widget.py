"""Compact preference controls and source documentation for internal P0."""
from html import escape

from qgis.PyQt.QtCore import Qt, QSize, QSignalBlocker, pyqtSignal
from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtWidgets import (QGridLayout, QCheckBox, QComboBox, QHBoxLayout,
    QLabel, QMessageBox, QStyle, QToolButton, QVBoxLayout, QWidget, QSizePolicy)
from .po_soil import METHODS, NAMES, AGGREGATES, normalise_choice, summary, applied_basin_mean
from .hydrologic_groups import HYSOGS_SOURCE, IGME_SOURCE, METHOD_SOURCE

PO_EMPHASIS_STYLE = 'color: #c00000; font-weight: bold;'
BUSY_STYLE = PO_EMPHASIS_STYLE


def po_mean_html(value):
    """Emphasize the mean and its unit, preserving the reference panel's '<0,01'."""
    number = value if isinstance(value, str) else f'{value:.2f}'.replace('.', ',')
    return f'<span style="{PO_EMPHASIS_STYLE}">{escape(number)} mm</span>'


class PoProgressLabel(QLabel):
    """Keep transient progress distinct from final values and diagnostics."""
    def setText(self, text):
        active = (text or '').startswith(('Calculando', 'Recalculando', 'Descargando ',
                                           'Cubiertas descargadas ·', 'Reanudando consulta'))
        style = BUSY_STYLE if active else ''
        if self.styleSheet() != style:
            self.setStyleSheet(style)
        super().setText(text)


# Only new interactive analyses. Legacy sessions without provenance used HYSOGs.
NEW_SOIL_CHOICE = dict(checked=['igme','hysogs'],active='igme')
DISPLAY_METHODS = ('igme','hysogs')
CHECK_LABELS = {'igme':'IGME-Permeabilidad 50x50m', 'hysogs':'HYSOGs - 250x250m'}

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


class PoSoilWidget(QWidget):
    changed=pyqtSignal(dict)

    def __init__(self,parent):
        super().__init__(parent)
        self.choice=normalise_choice(NEW_SOIL_CHOICE)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,2);layout.setSpacing(2)
        self.heading=QLabel('Capa de Grupos Hidrológicos',self)
        font=self.heading.font();font.setBold(True);self.heading.setFont(font)
        self.heading.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Maximum)
        layout.addWidget(self.heading)
        self.checks={};self.values={};self.info={}
        grid=QGridLayout()
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0,0)
        grid.setColumnStretch(1,1)
        grid.setColumnStretch(2,1)
        layout.addLayout(grid)
        for i,method in enumerate(DISPLAY_METHODS,1):
            check=QCheckBox(CHECK_LABELS[method],self)
            check.setObjectName('HidroCAUMAXPoSoil_'+method)
            self.checks[method]=check
            heading=QHBoxLayout()
            heading.setSpacing(3)
            heading.addWidget(check)
            grid.addLayout(heading,0,i)
            self.info[method]=info_button(self,method)
            heading.addWidget(self.info[method])
            heading.addStretch(1)
            label=PoProgressLabel(self);label.setTextFormat(Qt.RichText);label.setWordWrap(True)
            self.values[method]=label;grid.addWidget(label,1,i)
            check.toggled.connect(lambda yes,m=method:self._toggle(m,yes))
        self.apply_row=QHBoxLayout();self.apply_row.setSpacing(4)
        self.apply_label=QLabel('Aplicar:',self)
        self.apply=QComboBox(self)
        self.apply.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.apply.setObjectName('HidroCAUMAXPoSoilActive')
        self.apply_row.addWidget(self.apply_label)
        self.apply_row.addWidget(self.apply)
        self.apply_row.addStretch(1)
        grid.addLayout(self.apply_row,0,0)
        self.apply.currentIndexChanged.connect(self._apply)
        self.applied_value=QLabel(self);self.applied_value.setWordWrap(True)
        self.applied_value.setTextFormat(Qt.RichText)
        grid.addWidget(self.applied_value,1,0)
        self.note=QLabel(self);self.note.setWordWrap(True);layout.addWidget(self.note)
        self._fit_key=None
        self.sync(self.choice,{},None)

    def fit_controls(self,width):
        # Keep the full resolution labels and the applied criterion on one row.
        # Compact only the controls when the available viewport requires it.
        base=QFont(self.font())
        key=(width,base.toString(),len(self.choice['checked']))
        if self._fit_key==key:
            return
        self._fit_key=key
        font=QFont(base)
        controls=(self.apply_label,self.apply,*self.checks.values())
        while True:
            for control in controls:
                if control.font()!=font:
                    control.setFont(font)
            self.apply.setFixedWidth(self.apply.sizeHint().width())
            self.layout().invalidate()
            # Size hints are available even while this tab is hidden; the
            # layout's minimumSizeHint may still describe its previous state.
            needed=sum(c.sizeHint().width()+self.info[m].width()+3
                       for m,c in self.checks.items())+6
            if len(self.choice['checked'])>1:
                needed+=self.apply_label.sizeHint().width()+self.apply.width()+4
            if needed<=width:
                break
            if font.pointSizeF()>8:
                font.setPointSizeF(max(8.,font.pointSizeF()-.25))
            elif font.pixelSize()>11:
                font.setPixelSize(font.pixelSize()-1)
            else:
                break

    def _toggle(self,method,yes):
        checked=set(self.choice['checked'])
        if yes: checked.add(method)
        else: checked.discard(method)
        if not checked:
            with QSignalBlocker(self.checks[method]): self.checks[method].setChecked(True)
            return
        # The Aplicar selector reappears when the second source is checked.
        # Start it on IGME, leaving subsequent manual choices to _apply.
        if len(checked)==len(METHODS):
            choice=normalise_choice(NEW_SOIL_CHOICE)
        else:
            choice=normalise_choice(dict(checked=list(checked),active=next(iter(checked))))
        self.changed.emit(choice)

    def _apply(self,_):
        selected=self.apply.currentData()
        if selected is None:
            return
        choice=dict(checked=self.choice['checked'],active=self.choice['active'])
        if selected in AGGREGATES:
            choice['aggregate']=selected
        elif selected in METHODS:
            choice['active']=selected
        else:
            return
        if choice!=self.choice:
            self.changed.emit(choice)

    def sync(self,choice,info,stats,pending="En cálculo"):
        self.choice=normalise_choice(choice)
        active=self.choice['active']
        checked=self.choice['checked']
        with QSignalBlocker(self.apply):
            self.apply.clear()
            for method in DISPLAY_METHODS:
                if method in checked:self.apply.addItem(NAMES[method],method)
            if len(checked)==len(METHODS):
                self.apply.insertSeparator(self.apply.count())
                for key,label in AGGREGATES.items():
                    self.apply.addItem(label,key)
                    self.apply.setItemData(self.apply.count()-1,'Operación con los dos P₀ medios de la cuenca, solo para el Método Racional.',Qt.ToolTipRole)
            self.apply.setCurrentIndex(self.apply.findData(self.choice.get('aggregate',active)))
        self.apply.setEnabled(len(checked)>1)
        self.apply.setVisible(len(checked)>1)
        self.apply_label.setVisible(len(checked)>1)
        mode=self.choice.get('aggregate')
        self.applied_value.setVisible(mode is not None)
        if mode:
            value=applied_basin_mean(self.choice,info,stats)
            if value is None:
                rows=info.get('soil_comparison',{})
                failed=any(row.get('error') or ('mean_mm' in row and row['mean_mm'] is None) for row in rows.values())
                from .siose_coverage import is_siose_info,issue
                if is_siose_info(info) and issue(self.choice,info,stats):
                    caption='P₀ no aplicado: cobertura insuficiente'
                else:
                    caption='P₀ aplicado: sin datos' if failed else 'Pendiente de ambas medias'
            else:
                caption=f'P₀ aplicado: {po_mean_html(value)}'
            self.applied_value.setText(caption)
            self.applied_value.setToolTip('Valor para el Método Racional. El ráster y la tabla siguen correspondiendo a '+NAMES[active]+'.')
        self.apply.setToolTip('Ráster y tabla: '+NAMES[active]+'. Las operaciones mayor, menor y media combinan únicamente los P₀ medios de la cuenca.' if mode else 'Criterio de grupos hidrológicos aplicado al cálculo de P₀.')
        self.note.clear()
        self.note.hide()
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
                value=('Sin datos' if row else escape(pending))
            else:
                value=po_mean_html(mean)
                coverage=row.get('valid_fraction')
                if coverage is not None and coverage<.99999:
                    value+=f' · cobertura {100*coverage:.1f} %'.replace('.',',')
            caption='Calculando' if value=='En cálculo' else f'P₀ medio: {value}'
            self.values[method].setText(caption if value else '')
            self.values[method].setToolTip(row.get('error',''))
