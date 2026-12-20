"""Nonmodal event-hydrology dialogue integrated with current basin analyses."""
from datetime import datetime,timedelta
from pathlib import Path
from dataclasses import dataclass,replace
import math
import os
import shutil
import tempfile
import zipfile
import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt,QSignalBlocker,QEvent,QTimer,QDateTime,QDate,QTime,QSize,QAbstractTableModel,QModelIndex,QLocale,QItemSelection,QItemSelectionModel,pyqtSignal
from qgis.PyQt.QtGui import QColor,QIcon,QFont,QKeySequence,QPainter,QPen
from qgis.PyQt.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QGroupBox,
    QLabel,QLineEdit,QComboBox,QCheckBox,QPushButton,QDoubleSpinBox,QSpinBox,QDateTimeEdit,QDateEdit,
    QTabWidget,QTableView,QHeaderView,QProgressBar,QFileDialog,QMessageBox,QAbstractSpinBox,
    QWidget,QToolButton,QMenu,QSplitter,QSplitterHandle,QScrollArea,QApplication,QStyle)
from qgis.core import QgsApplication,QgsTask,QgsProject,QgsVectorLayer,QgsRasterLayer
from .clark_context import capture,capture_saved
from .session_store import load_session
from .clark_engine import Event,MAX_STEPS,solve
from .clark_output import NAMES,export_run
from .clark_plot import HydrographPlot,TimeAreaPlot,magnitude
from .clark_rain_table import RainTable,RainPreview
from .clark_time_area import group_area
from .clark_compare import ComparisonPanel
from .clark_animation import AnimationPanel


def _datetime(widget):
    d=widget.dateTime().date();t=widget.dateTime().time()
    return datetime(d.year(),d.month(),d.day(),t.hour(),t.minute(),t.second())


def _qt_datetime(value):
    return QDateTime(QDate(value.year,value.month,value.day),QTime(value.hour,value.minute,value.second))


def _fmt(value,dec=2):
    if value is None:return '—'
    if 0 < abs(value) < 10**(-dec):return magnitude(value)
    return f'{value:,.{dec}f}'.replace(',',' ').replace('.',',')


def _fmt_table(value):
    if value is None:return '—'
    if 0 < abs(value) < .01:return magnitude(value)
    text=_fmt(float(value),2)
    return text.rstrip('0').rstrip(',') if ',' in text else text


def _event_summary(result):
    methods=result['methods']
    parts=[f"Precipitación = {_fmt(float(np.sum(result['rain'])))} mm"]
    for key,values in methods.items():
        runoff=f"Escorrentía = {_fmt(float(np.sum(values['excess_mm'])))} mm"
        peak=f"Qp = {_fmt(values['peak_m3s'])} m³/s"
        prefix=NAMES[key]+' · ' if len(methods)>1 else ''
        parts.append(prefix+runoff+' · '+peak)
    return ('\n' if len(methods)>1 else ' · ').join(parts)


class _MessageLabel(QLabel):
    """Leave no empty strip between the calculation controls and the plots."""
    def setText(self,text):
        super().setText(text)
        self.setVisible(bool(text))

    def clear(self):
        self.setText('')


class _InputHandle(QSplitterHandle):
    """Keep Qt's native splitter drag behaviour along the entire divider."""
    def __init__(self,splitter):
        super().__init__(Qt.Vertical,splitter)
        self._hovered=False
        self._dragging=False
        self.setCursor(Qt.SplitVCursor)
        self.setAccessibleName('Separador entre datos y resultados')
        self.setToolTip('Arrastre hacia arriba o hacia abajo para ajustar la altura de los paneles.')

    def event(self,event):
        kind=event.type()
        if kind in (QEvent.Enter,QEvent.Leave):
            self._hovered=kind==QEvent.Enter
            self.update()
        elif kind in (QEvent.MouseButtonPress,QEvent.MouseButtonRelease) and event.button()==Qt.LeftButton:
            self._dragging=kind==QEvent.MouseButtonPress
            self.update()
        elif kind in (QEvent.UngrabMouse,QEvent.Hide):
            self._dragging=False
            self.update()
        return super().event(event)

    def paintEvent(self,event):
        painter=QPainter(self)
        try:
            active=self._hovered or self._dragging
            color=QColor('#104b70' if self._dragging else '#0077b6' if active else '#397897')
            if active:
                painter.fillRect(self.rect(),QColor(42,160,222,42))
            x,y=self.width()//2,self.height()//2
            painter.setPen(QPen(color if active else QColor('#85acbe'),2 if active else 1))
            painter.drawLine(0,y,self.width(),y)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(x-42,y-7,84,14,7,7)
            painter.setPen(QPen(Qt.white,2,Qt.SolidLine,Qt.RoundCap))
            for offset,direction in ((-29,-1),(29,1)):
                center=x+offset
                painter.drawLine(center-4,y-2*direction,center,y+2*direction)
                painter.drawLine(center,y+2*direction,center+4,y-2*direction)
            for dx in range(-15,16,6):
                painter.drawPoint(x+dx,y-2)
                painter.drawPoint(x+dx,y+2)
        finally:
            painter.end()


class _InputSplitter(QSplitter):
    def __init__(self):
        super().__init__(Qt.Vertical)
        self.setHandleWidth(16)
        self.setChildrenCollapsible(False)

    def createHandle(self):
        return _InputHandle(self)


class MinuteStep(QDoubleSpinBox):
    def textFromValue(self,value):
        text=super().textFromValue(value)
        return text.rstrip('0').rstrip(',.') if self.decimals() else text


class ResultModel(QAbstractTableModel):
    def __init__(self,parent=None):
        super().__init__(parent);self.columns=[];self.rows=0;self.cell=lambda r,c:None

    def fill(self,columns,rows,cell):
        self.beginResetModel();self.columns=columns;self.rows=rows;self.cell=cell;self.endResetModel()

    def rowCount(self,parent=QModelIndex()):return self.rows if not parent.isValid() else 0
    def columnCount(self,parent=QModelIndex()):return len(self.columns) if not parent.isValid() else 0
    def headerData(self,index,orientation,role=Qt.DisplayRole):
        if role==Qt.FontRole:
            font=QFont();font.setBold(False);return font
        if role!=Qt.DisplayRole:return None
        return self.columns[index] if orientation==Qt.Horizontal and 0<=index<len(self.columns) else index+1
    def data(self,index,role=Qt.DisplayRole):
        if not index.isValid():return None
        value=self.cell(index.row(),index.column())
        if role==Qt.DisplayRole:
            if isinstance(value,(float,int,np.number)):return _fmt_table(value)
            return str(value) if value is not None else '—'
        if role==Qt.TextAlignmentRole:return int(Qt.AlignCenter if isinstance(value,(float,int,np.number)) else Qt.AlignLeft|Qt.AlignVCenter)
        if role==Qt.FontRole:
            font=QFont();font.setBold(False);return font
        return None


class _SeriesModel(ResultModel):
    """Row zero is a boundary condition, rows 1..n are interval means."""
    def headerData(self,index,orientation,role=Qt.DisplayRole):
        if orientation==Qt.Vertical and role==Qt.DisplayRole:
            return 'Origen' if index==0 else index
        if orientation==Qt.Horizontal and role==Qt.ToolTipRole and index==0:
            return 'Inicio de cada intervalo. El origen representa el caudal inicial antes de la lluvia.'
        return super().headerData(index,orientation,role)


class _SelectableHeader(QHeaderView):
    rangeRequested=pyqtSignal(int,int,bool,bool)
    def __init__(self,orientation,parent=None):
        super().__init__(orientation,parent);self._drag_start=-1;self._additive=False
        self.setSectionsClickable(True);self.setMouseTracking(True)
    def mousePressEvent(self,event):
        section=self.logicalIndexAt(event.pos())
        self._drag_start=section if event.button()==Qt.LeftButton else -1
        self._additive=bool(event.modifiers() & Qt.AltModifier)
        # Record the previous selection before Qt replaces it on mouse press.
        if self._drag_start>=0:self.rangeRequested.emit(section,section,self._additive,True)
        if not self._additive:super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if not self._additive:super().mouseMoveEvent(event)
        if self._drag_start>=0 and event.buttons() & Qt.LeftButton:
            section=self.logicalIndexAt(event.pos())
            if section>=0:self.rangeRequested.emit(self._drag_start,section,self._additive,False)
    def mouseReleaseEvent(self,event):
        if not self._additive:super().mouseReleaseEvent(event)
        self._drag_start=-1;self._additive=False


class _CopyableTableView(QTableView):
    def __init__(self,parent=None):
        super().__init__(parent);self._header_base=[]
        self._hheader=_SelectableHeader(Qt.Horizontal,self);self._vheader=_SelectableHeader(Qt.Vertical,self)
        self.setHorizontalHeader(self._hheader);self.setVerticalHeader(self._vheader)
        self._hheader.rangeRequested.connect(lambda a,b,add,start:self._select_header_range(Qt.Horizontal,a,b,add,start))
        self._vheader.rangeRequested.connect(lambda a,b,add,start:self._select_header_range(Qt.Vertical,a,b,add,start))
    def _select_header_range(self,orientation,first,last,additive,started):
        model=self.model()
        if model is None or not model.rowCount() or not model.columnCount():return
        if started:self._header_base=list(self.selectionModel().selectedIndexes()) if additive else []
        selection_model=self.selectionModel();selection_model.clearSelection()
        for index in self._header_base:selection_model.select(index,QItemSelectionModel.Select)
        lo,hi=sorted((first,last))
        if orientation==Qt.Horizontal:
            selection=QItemSelection(model.index(0,lo),model.index(model.rowCount()-1,hi))
            flags=QItemSelectionModel.Select|QItemSelectionModel.Columns
        else:
            selection=QItemSelection(model.index(lo,0),model.index(hi,model.columnCount()-1))
            flags=QItemSelectionModel.Select|QItemSelectionModel.Rows
        selection_model.select(selection,flags)
    def keyPressEvent(self,event):
        if event.matches(QKeySequence.Copy):
            indexes=self.selectionModel().selectedIndexes()
            if indexes:
                selected={(i.row(),i.column()) for i in indexes}
                rows=range(min(r for r,c in selected),max(r for r,c in selected)+1)
                cols=range(min(c for r,c in selected),max(c for r,c in selected)+1)
                selected_cols={c for r,c in selected}
                full_columns=all(all((r,c) in selected for r in range(self.model().rowCount())) for c in selected_cols)
                output=[]
                if full_columns:
                    output.append('\t'.join(str(self.model().headerData(c,Qt.Horizontal,Qt.DisplayRole) or '') if c in selected_cols else '' for c in cols))
                for row in rows:
                    output.append('\t'.join(str(self.model().data(self.model().index(row,col),Qt.DisplayRole) or '') if (row,col) in selected else '' for col in cols))
                QApplication.clipboard().setText('\n'.join(output))
            return
        super().keyPressEvent(event)


def _table(model,copyable=False):
    table=_CopyableTableView() if copyable else QTableView()
    table.setModel(model);table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableView.SelectItems if copyable else QTableView.SelectRows)
    table.setSelectionMode(QTableView.ExtendedSelection if copyable else QTableView.SingleSelection)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    table.horizontalHeader().setDefaultSectionSize(105 if copyable else 125)
    table.horizontalHeader().setMinimumSectionSize(62 if copyable else 80)
    table.horizontalHeader().setStretchLastSection(False)
    table.verticalHeader().setDefaultSectionSize(table.fontMetrics().height()+5)
    font=table.font();font.setBold(False);table.setFont(font)
    table.horizontalHeader().setFont(font);table.verticalHeader().setFont(font)
    table.setWordWrap(False)
    return table


class _Job(QgsTask):
    """A plugin-owned task, recognised by the updater and cleanup controls."""
    def __init__(self,title,worker,callback):
        super().__init__(title,QgsTask.CanCancel)
        self.worker,self.callback=worker,callback
        self.error,self.result=None,None
    def run(self):
        try:
            self.result=self.worker(self)
            return not self.isCanceled()
        except Exception as error:
            self.error=error
            return False
    def finished(self,success):
        self.callback(self.error,self.result if success else None)


@dataclass(eq=False)
class _SavedSource:
    path: str
    saved: object
    file_stamp: tuple | None = None

    @property
    def analysis(self):
        return self.saved.analysis


@dataclass(eq=False)
class _EpisodeSource:
    path: str
    context: object
    grid: object
    file_stamp: tuple

    @property
    def analysis(self):
        return self.context.analysis


def _capture_source(source):
    if isinstance(source,_EpisodeSource):return source.context
    return capture_saved(source.saved) if isinstance(source,_SavedSource) else capture(source)


def _episode_grid(context, saved, factor, task):
    """Use the original aligned thresholds for each run, even after reopening a dry/wet scenario."""
    if saved is not None:
        grid=replace(saved)
        base=saved.po_ii
    else:
        from .clark_spatial import read_travel_grid,read_po_grid
        grid=read_travel_grid(context.directions,context.analysis,cancelled=task.isCanceled,
                              progress=lambda value:task.setProgress(value*.35))
        read_po_grid(grid,context.po_path,cancelled=task.isCanceled)
        base=grid.po
    grid.po_ii=base
    grid.po=base
    if factor!=1.:
        grid.po=base.copy()
        grid.po[grid.mask]*=factor
    return grid


class ClarkDialog(QDialog):
    def __init__(self,iface,basin_provider,parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface=iface;self.provider=basin_provider
        self.setWindowTitle('HidroCAUMAX · Clark y ModClark')
        self.setObjectName('HidroCAUMAXClarkModClark')
        self.setWindowFlags(self.windowFlags()|Qt.WindowMinimizeButtonHint|Qt.WindowMaximizeButtonHint)
        self.setModal(False);self.resize(1020,900)
        self._disposed=False;self._task=None;self._dialogs=[];self._context=None;self._saved_source=None
        self._result=None;self._grid=None;self._folder=None;self._travel_cache_dir=None;self._iso_cache_dir=None;self._updating=False
        self._storm_label=''
        layout=QVBoxLayout(self);layout.setContentsMargins(8,7,8,7)
        header=QHBoxLayout()
        label=QLabel('Cuenca de Análisis');label.setStyleSheet('font-weight:bold;')
        self.basin=QComboBox();self.basin.setMinimumWidth(200)
        self.basin.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.basin.currentTextChanged.connect(self.basin.setToolTip)
        self.refresh_button=QPushButton('Actualizar')
        refresh_icon=QgsApplication.getThemeIcon('/mActionRefresh.svg')
        if refresh_icon.isNull():refresh_icon=self.style().standardIcon(QStyle.SP_BrowserReload)
        self.refresh_button.setIcon(refresh_icon);self.refresh_button.setIconSize(QSize(16,16))
        self.refresh_button.setToolTip('Actualizar la información de la cuenca, el P₀ y el pluviograma de entrada.')
        self.refresh_button.clicked.connect(self.refresh_context)
        self.open_project_button=QPushButton('Abrir')
        self.open_project_button.setIcon(QIcon(str(Path(__file__).parent/'assets'/'abrir_consulta_modelo2.svg')))
        self.open_project_button.setToolTip('Abrir un episodio completo (.zip) o un proyecto de cuenca.')
        self.open_project_button.clicked.connect(self.open_saved_project)
        self.save_project_button=QToolButton()
        self.save_project_button.setText('Guardar')
        self.save_project_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.save_project_button.setPopupMode(QToolButton.MenuButtonPopup)
        project_menu=QMenu(self.save_project_button)
        self.basin_only_action=project_menu.addAction('Guardar solo la cuenca…',self.save_basin_project)
        self.save_project_button.setMenu(project_menu)
        self.save_project_button.setIcon(QIcon(str(Path(__file__).parent/'assets'/'guardar_consulta_modelo3.svg')))
        self.save_project_button.setIconSize(QSize(16,16))
        self.save_project_button.setToolTip('Guardar el episodio completo, incluso antes de calcular. La flecha permite guardar solo la cuenca.')
        self.save_project_button.clicked.connect(self.save_calculation)
        self.close_button=QPushButton('Cerrar')
        self.close_button.clicked.connect(self.reject)
        self.close_button.setIcon(self.style().standardIcon(QStyle.SP_DialogCloseButton))
        header.addWidget(label);header.addWidget(self.basin,1)
        for button in (self.refresh_button,self.open_project_button,self.save_project_button,self.close_button):
            header.addWidget(button)
        layout.addLayout(header)
        self.inputs=QWidget();inputs=QVBoxLayout(self.inputs);inputs.setContentsMargins(0,0,0,0);inputs.setSpacing(5)
        self.model_box=QGroupBox('Configuración del modelo');self.model_box.setObjectName('HidroCAUMAXClarkModelConfiguration')
        form=QGridLayout(self.model_box);form.setContentsMargins(7,5,7,5);form.setHorizontalSpacing(8);form.setVerticalSpacing(3)
        self.clark=QCheckBox(NAMES['clark']);self.clark.setChecked(True)
        self.modclark=QCheckBox(NAMES['modclark_ki']);self.modclark.setChecked(True)
        self.modclark.setToolTip('P₀ distribuido por celda, traslado D8 y almacenamiento espacial Kᵢ = C · tᵢ, con tᵢ = Tc · Dᵢ/Dmáx.')
        form.addWidget(self.clark,0,0);form.addWidget(self.modclark,0,1)
        self.restore_po=QPushButton('Restaurar P₀')
        self.restore_po.setToolTip('Recuperar el valor original de la cuenca sin redondearlo para el cálculo.')
        self.restore_po.setEnabled(False)
        self.restore_po.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        self.restore_po.clicked.connect(self._restore_po)
        form.addWidget(self.restore_po,0,2,1,2)
        self._po_edited=False
        self.tc=QDoubleSpinBox();self.tc.setDecimals(3);self.tc.setRange(0,10000);self.tc.setSuffix(' h')
        self.c=QDoubleSpinBox();self.c.setObjectName('HidroCAUMAXClarkStorageCoefficient')
        self.c.setDecimals(3);self.c.setRange(.01,100.);self.c.setSingleStep(.05);self.c.setValue(.213)
        self.c.setToolTip('Coeficiente adimensional C de K = C · Tc. 0,213 es una hipótesis inicial, no una calibración HEC.')
        self.r=QDoubleSpinBox();self.r.setDecimals(3);self.r.setRange(0.,1000000.);self.r.setSuffix(' h')
        self.po_threshold=QDoubleSpinBox();self.po_threshold.setObjectName('HidroCAUMAXClarkRunoffThreshold')
        self.po_threshold.setDecimals(2);self.po_threshold.setRange(0.,10000.);self.po_threshold.setSingleStep(.5)
        self.po_threshold.setSuffix(' mm');self.po_threshold.setKeyboardTracking(False)
        self.po_threshold.setToolTip('Valor inicial de la fuente de la cuenca. Al editarlo se modifica únicamente el umbral uniforme de Clark (discreto). ModClark aplica la humedad al P₀ original de cada celda.')
        for spin in (self.tc,self.c,self.r,self.po_threshold):spin.setLocale(QLocale(QLocale.Spanish,QLocale.Spain))
        self.r.setReadOnly(True);self.r.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.r.setToolTip('K es el parámetro de almacenamiento de Clark (h). A mayor K, más lenta es la recesión. K = C · Tc.')
        self._sync=False
        self._manual_period=None
        self._imported=None
        self._rain_step=None
        self._error=''
        self.start=QDateEdit();self.end=QDateEdit()
        self.start_time=QComboBox();self.end_time=QComboBox()
        self.dt=MinuteStep();self.dt.setDecimals(2);self.dt.setRange(.016666,60000000)
        self.dt.setLocale(self.tc.locale());self.dt.setSuffix(' min');self.dt.setValue(1)
        self.dt.setKeyboardTracking(False)
        self.dt.setToolTip('Paso de cálculo independiente de la duración de los intervalos de lluvia.')
        self.iso=QSpinBox();self.iso.setRange(1,MAX_STEPS)
        self._iso_default=None
        self.iso.setToolTip('Por defecto se genera una isocrona por cada intervalo de lluvia. Puede cambiar este número.')
        parameters=QGridLayout();parameters.setVerticalSpacing(1);parameters.setHorizontalSpacing(8)
        self.tc.setToolTip('Tiempo de concentración de Análisis Cuenca, editable en horas.')
        for control in (self.tc,self.c,self.r,self.po_threshold):control.setMinimumWidth(100)
        self.po_threshold.setStyleSheet('QDoubleSpinBox {background:#fff8df;}')
        self.moisture=QComboBox()
        self.moisture.setStyleSheet('QComboBox {background-color:#ffbf78; color:#482500; padding:1px 5px;}')
        for label,factor in (('Seco Po-I',2.4191),('Normal Po-II',1.),('Húmedo Po-III',.4417)):
            self.moisture.addItem(label,factor)
        self.moisture.setCurrentIndex(1)
        self.moisture.setToolTip('Factores sobre P₀-II · Seco × 2,4191 · Normal × 1 · Húmedo × 0,4417. '
                                 'ModClark ajusta cada celda sin modificar el ráster de origen.')
        self.applied_po=QLineEdit()
        self.applied_po.setReadOnly(True)
        self.applied_po.setMinimumWidth(105)
        self.applied_po.setStyleSheet('QLineEdit {background:#fff0dd; color:#753300; font-weight:bold;}')
        self.applied_po.setToolTip('Media aplicada en Clark. ModClark utiliza los umbrales distribuidos ajustados.')
        self.applied_caption=QLabel()
        parameter_fields=(('Tc (h)',self.tc),('Coeficiente C',self.c),('Parámetro de Almacenamiento K = C · Tc',self.r),
                          ('Umbral P₀-II',self.po_threshold),('Humedad Antecedente',self.moisture),('',self.applied_po))
        for col,(name,control) in enumerate(parameter_fields):
            caption=self.applied_caption if control is self.applied_po else QLabel(name)
            caption.setBuddy(control)
            if control is self.r:
                caption.setWordWrap(True)
            parameters.addWidget(caption,0,col);parameters.addWidget(control,1,col)
            parameters.setColumnMinimumWidth(col,105);parameters.setColumnStretch(col,(2,2,4,2,3,2)[col])
        form.addLayout(parameters,1,0,1,4)
        for date in (self.start,self.end):
            date.setDisplayFormat('dd/MM/yyyy');date.setCalendarPopup(True);date.setDate(QDate.currentDate());date.setKeyboardTracking(False)
        for hour in (self.start_time,self.end_time):
            hour.addItems([f'{i//60:02d}:{i%60:02d}' for i in range(1440)])
            hour.setMaxVisibleItems(12);hour.setStyleSheet('QComboBox {combobox-popup: 0;}')
        form.addWidget(QLabel('Fecha Inicio'),2,0);form.addWidget(self.start,2,1)
        form.addWidget(QLabel('Fecha Final'),2,2);form.addWidget(self.end,2,3)
        form.addWidget(QLabel('Hora Inicio'),3,0);form.addWidget(self.start_time,3,1)
        form.addWidget(QLabel('Hora Final'),3,2);form.addWidget(self.end_time,3,3)
        self.manual_box=QWidget();m=QGridLayout(self.manual_box);m.setContentsMargins(0,0,0,0);m.setVerticalSpacing(1)
        self.count=QComboBox();self.minutes=QComboBox()
        for col,(label,field,items) in enumerate((('N.º de intervalos',self.count,[1,2,3,4,5,6,8,10,12,15,20,24,30,48,60,96,120,144,288]),
                ('Duración (min)',self.minutes,[1,2,5,10,15,20,30,45,60,90,120,180,360,720,1440]))):
            field.setEditable(True);field.setInsertPolicy(QComboBox.NoInsert);field.addItems(list(map(str,items)))
            field.setStyleSheet('QComboBox, QLineEdit {background-color:#dcf6e1; color:#163c26;}')
            field.setToolTip('El número de intervalos y su duración determinan la columna «Fecha y hora».')
            m.addWidget(QLabel(label),0,col);m.addWidget(field,1,col)
            field.activated.connect(lambda _,f=field:self._choose_interval(f,True))
            field.lineEdit().editingFinished.connect(lambda f=field:self._choose_interval(f))
        self.count.setEditText('12');self.minutes.setEditText('5');self._by_count=False
        form.addWidget(self.manual_box,4,0,1,4)
        self.period_note=QLabel();self.period_note.setWordWrap(True);form.addWidget(self.period_note,5,0,1,4)
        form.addWidget(QLabel('Intervalo de cómputo (Δt)'),6,0);form.addWidget(self.dt,6,1)
        form.addWidget(QLabel('Número de isocronas'),6,2);form.addWidget(self.iso,6,3)
        recession_row=QHBoxLayout()
        self.recession_mode=QComboBox();self.recession_mode.addItem('Tc + n · K',True);self.recession_mode.addItem('Fin manual',False)
        self.recession=QSpinBox();self.recession.setRange(0,9999);self.recession.setSingleStep(1);self.recession.setValue(5)
        self.recession.setToolTip('Multiplicador n de K. Tras la lluvia se añaden Tc + n · K y se completa el último paso.')
        recession_row.addWidget(self.recession_mode,1);recession_row.addWidget(self.recession)
        form.addWidget(QLabel('Recesión'),7,0);form.addLayout(recession_row,7,1,1,3)
        self.sim_end=QDateTimeEdit();self.sim_end.setCalendarPopup(True);self.sim_end.setDisplayFormat('dd/MM/yyyy HH:mm:ss');self.sim_end.setEnabled(False)
        self.sim_end.setToolTip('El fin manual se ajusta hacia arriba a un paso de cómputo completo.')
        form.addWidget(QLabel('Fin de simulación'),8,0);form.addWidget(self.sim_end,8,1,1,3)
        self.modclark.setToolTip(self.modclark.toolTip()+' Los huecos de P₀ se completan por rondas con la media de las vecinas D8 válidas de la cuenca.')
        for col in (1,3):form.setColumnStretch(col,1)
        inputs.addWidget(self.model_box)

        self.storm_box=QGroupBox('Pluviograma de cálculo');self.storm_box.setObjectName('HidroCAUMAXClarkRainfallPanel')
        self.storm_layout=QHBoxLayout(self.storm_box);self.storm_layout.setContentsMargins(7,5,7,5);self.storm_layout.setSpacing(8)
        left_panel=QWidget();left_layout=QVBoxLayout(left_panel);left_layout.setContentsMargins(0,0,0,0);left_layout.setSpacing(2)
        self.storm_mode=QComboBox();self.storm_mode.addItem('Sintético · bloques alternos','synthetic')
        self.storm_mode.addItem('Entrada manual · copiar/pegar','manual')
        self.storm_mode.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.storm_mode.setMinimumContentsLength(8)
        self.storm_mode.currentTextChanged.connect(self.storm_mode.setToolTip)
        self.storm_mode.setToolTip(self.storm_mode.currentText())
        storm_row=QHBoxLayout()
        storm_row.setSpacing(3)
        storm_row.addWidget(self.storm_mode,1)
        self.open_rain=QPushButton('Abrir pluviograma')
        self.open_rain.setIcon(QIcon(str(Path(__file__).parent/'assets'/'abrir_pluviograma.svg')))
        self.open_rain.setToolTip('Recuperar en la tabla las fechas y la lluvia de un pluviograma XLS guardado.')
        self.open_rain.clicked.connect(self._open_rain)
        storm_row.addWidget(self.open_rain)
        self.save_rain=QPushButton('Guardar pluviograma')
        self.save_rain.setIcon(QIcon(str(Path(__file__).parent/'assets'/'guardar_pluviograma.svg')))
        self.save_rain.setToolTip('Guardar las fechas y la precipitación por intervalo en XLS, sin calcular el hidrograma.')
        self.save_rain.clicked.connect(self._save_rain)
        storm_row.addWidget(self.save_rain)
        left_layout.addLayout(storm_row)
        self.storm_summary=QLabel();self.storm_summary.setWordWrap(True);left_layout.addWidget(self.storm_summary)
        self.rain_cumulative=QCheckBox('Pluviograma acumulado')
        self.rain_cumulative.setObjectName('HidroCAUMAXClarkCumulativeRain')
        self.rain_cumulative.setToolTip('Superpone la lluvia acumulada (mm) en el eje derecho, sin cambiar las barras ni el cálculo.')
        left_layout.addWidget(self.rain_cumulative)
        self.rain_preview=RainPreview();left_layout.addWidget(self.rain_preview,1)
        self.rain_cumulative.toggled.connect(self.rain_preview.set_cumulative)
        right_panel=QWidget();right_layout=QVBoxLayout(right_panel);right_layout.setContentsMargins(0,0,0,0);right_layout.setSpacing(2)
        self.rain_table=RainTable();right_layout.addWidget(self.rain_table,1)
        self._rain_plot_rows=();self._rain_row_index={}
        self.rain_preview.rowHovered.connect(self._link_rain_plot_row)
        self.rain_table.currentCellChanged.connect(self._link_rain_table_row)
        self.rain_table.previewRow.connect(self._link_rain_table_row)
        rain_actions=QHBoxLayout()
        self.rain_clear=QPushButton('Vaciar precipitación');self.rain_clear.clicked.connect(self.rain_table.clear_rain)
        self.instructions=QLabel('Ctrl+V para pegar los mm. Indique 0 en intervalos secos.')
        self.instructions.setWordWrap(True)
        rain_actions.addWidget(self.instructions,1);rain_actions.addWidget(self.rain_clear)
        right_layout.addLayout(rain_actions)
        self.storm_layout.addWidget(left_panel,53);self.storm_layout.addWidget(right_panel,47)
        inputs.addWidget(self.storm_box,1)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(self.inputs)
        scroll.setMinimumHeight(215)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.NoFrame)
        # Resizable boundary between episode inputs and results: the larger
        # rainfall preview must not be cut off by the old upper-pane cap.
        self.input_splitter=_InputSplitter()
        self.input_splitter.addWidget(scroll)
        results_panel=QWidget();results_layout=QVBoxLayout(results_panel)
        results_layout.setContentsMargins(0,0,0,0)
        self.input_splitter.addWidget(results_panel)
        layout.addWidget(self.input_splitter,1)
        row=QHBoxLayout();self.run=QPushButton('Calcular')
        self.run.setStyleSheet('QPushButton {background:#13745f;color:white;font-weight:bold;padding:5px 12px;border-radius:4px;} QPushButton:disabled {background:#a9b5b4;}')
        self.save=QPushButton('Guardar');self.save.setEnabled(False)
        self.save.setToolTip('Guardar el episodio completo con sus datos y resultados. Recupéralo con Abrir.')
        self.save.setStyleSheet('QPushButton {background:#286b9b;color:white;font-weight:bold;padding:5px 12px;border-radius:4px;} QPushButton:disabled {background:#d5dfe6;color:#78858c;}')
        self.run.setIcon(QIcon(str(Path(__file__).parent/'assets'/'calcular_q_vs_t_modelo2.svg')))
        self.save.setIcon(self.style().standardIcon(QStyle.SP_DialogSaveButton))
        self.run.ensurePolished()
        previous_height=round(self.run.sizeHint().height()*.95)
        button_height=max(1,round(previous_height*.90))
        self.run.setFixedHeight(button_height);self.save.setFixedHeight(button_height)
        self.export=QPushButton('Exportar XLS');self.export.setEnabled(False)
        self.export.setToolTip('Guardar Pluviograma, Escorrentía e Hidrogramas con sus gráficos vinculados en un libro de Excel 97-2003.')
        self.export.setStyleSheet('QPushButton {background:#218c45;color:white;font-weight:bold;padding:5px 10px;border:1px solid #176c34;border-radius:3px;} QPushButton:disabled {background:#d5ded8;color:#78857c;}')
        self.map_button=QPushButton('Cargar isocronas en QGIS');self.map_button.setEnabled(False);self.map_button.setVisible(False)
        self.auto_recalculate=QCheckBox('Recálculo automático')
        self.auto_recalculate.setToolTip('Tras pulsar Calcular por primera vez, actualizar los hidrogramas al cambiar datos o parámetros.')
        self._calculated_once=False
        self._recalc_timer=QTimer(self)
        self._recalc_timer.setSingleShot(True)
        self._recalc_timer.setInterval(250)
        self._recalc_timer.timeout.connect(self._recalculate)
        self.auto_recalculate.toggled.connect(self._auto_changed)
        self.finished.connect(lambda *_:self._recalc_timer.stop())
        for field in (self.tc,self.c,self.recession,self.iso,self.sim_end):
            field.setKeyboardTracking(False)
        self.event_summary=_MessageLabel()
        self.event_summary.setWordWrap(True)
        self.event_summary.setAlignment(Qt.AlignCenter)
        self.event_summary.setMinimumHeight(button_height)
        self.event_summary.setStyleSheet('QLabel {background:#e2f4ff; color:#103e5d; border:1px solid #89c4e7; border-radius:4px; padding:3px 7px;}')
        policy=self.event_summary.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.event_summary.setSizePolicy(policy)
        self.event_summary.hide()
        row.addWidget(self.run);row.addWidget(self.event_summary,1)
        row.addWidget(self.save);row.addWidget(self.auto_recalculate)
        results_layout.addLayout(row)
        self.progress=QProgressBar();self.progress.setRange(0,100);self.progress.hide();results_layout.addWidget(self.progress)
        self.status=_MessageLabel('Seleccione una consulta de cuenca.');self.status.setWordWrap(True);results_layout.addWidget(self.status)
        self.tabs=QTabWidget();self.tabs.setMinimumHeight(190)
        self.plot=HydrographPlot()
        hydro_panel=QWidget();hydro_layout=QVBoxLayout(hydro_panel);hydro_layout.setContentsMargins(2,2,2,2)
        hydro_controls=QHBoxLayout();hydro_controls.addWidget(QLabel('Eje temporal · intervalo'))
        self.axis_minutes=QSpinBox();self.axis_minutes.setRange(1,1440);self.axis_minutes.setValue(30);self.axis_minutes.setSuffix(' min')
        self.axis_minutes.setToolTip('Separación de las marcas secundarias. Las horas en punto se mantienen siempre.')
        self.axis_minutes.valueChanged.connect(self.plot.set_axis_minutes)
        hydro_controls.addWidget(self.axis_minutes)
        self.runoff_area=_MessageLabel()
        self.runoff_area.setStyleSheet('QLabel {color:#135944; background:#e9f6f1; padding:3px 8px; border-radius:3px;}')
        self.runoff_area.setToolTip('Superficie de las celdas que generan escorrentía en algún momento del episodio. Cada celda se cuenta una sola vez.')
        self.runoff_area.hide()
        hydro_controls.addStretch()
        hydro_controls.addWidget(self.runoff_area)
        hydro_controls.addStretch()
        hydro_controls.addWidget(self.export)
        hydro_scroll=QScrollArea();hydro_scroll.setFrameShape(QScrollArea.NoFrame)
        hydro_scroll.setWidgetResizable(True);hydro_scroll.setWidget(self.plot)
        hydro_layout.addLayout(hydro_controls);hydro_layout.addWidget(hydro_scroll,1)
        self.tabs.addTab(hydro_panel,'Hidrogramas')
        self.model=_SeriesModel(self);self.table=_table(self.model,copyable=True);self.tabs.addTab(self.table,'Series temporales')
        self.balance_model=ResultModel(self);self.balance_table=_table(self.balance_model)
        self.balance_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tabs.addTab(self.balance_table,'Resumen')
        self.area_model=ResultModel(self);self.area_table=_table(self.area_model)
        self.time_area_plot=TimeAreaPlot()
        area_panel=QSplitter(Qt.Vertical);area_panel.addWidget(self.time_area_plot);area_panel.addWidget(self.area_table)
        area_panel.setStretchFactor(0,1);area_panel.setStretchFactor(1,1)
        area_page=QWidget();self.area_page=area_page;area_layout=QVBoxLayout(area_page);area_layout.setContentsMargins(2,2,2,2)
        area_controls=QHBoxLayout()
        self.area_mode=QComboBox();self.area_mode.addItem('Área acumulada (curva)',False);self.area_mode.addItem('Área por intervalo (columnas)',True)
        self.area_amplitude=MinuteStep();self.area_amplitude.setDecimals(0)
        self.area_amplitude.setLocale(self.tc.locale());self.area_amplitude.setRange(1,60000000);self.area_amplitude.setSingleStep(1)
        self.area_amplitude.setValue(5);self.area_amplitude.setSuffix(' min')
        self.area_amplitude.setKeyboardTracking(False)
        self.area_amplitude.setToolTip('Amplitud inicial del pluviograma. En Clark (discreto), Aᵢ es la diferencia de áreas acumuladas entre dos isocronas.')
        self.area_mode.setCurrentIndex(1);self.time_area_plot.set_histogram(True)
        area_controls.addWidget(self.area_mode);area_controls.addWidget(QLabel('Amplitud:'));area_controls.addWidget(self.area_amplitude);area_controls.addStretch()
        self.travel_button=QPushButton('Tiempo de viaje D8 en QGIS')
        self.travel_button.setToolTip('Generar y cargar directamente en QGIS el tiempo de viaje D8 y, si procede, Kᵢ. Use Identificar objetos espaciales para consultar cada celda.')
        self.travel_button.setStyleSheet('QPushButton {background:#218c45;color:white;font-weight:bold;padding:5px 9px;border:1px solid #176c34;border-radius:3px;} QPushButton:disabled {background:#d5ded8;color:#78857c;}')
        self.travel_button.clicked.connect(self.load_travel)
        self.travel_button.setEnabled(False);self.travel_button.setVisible(False)
        area_controls.addWidget(self.map_button)
        area_controls.addWidget(self.travel_button)
        self.travel_note=QLabel();self.travel_note.setWordWrap(True);self.travel_note.hide()
        area_layout.addLayout(area_controls);area_layout.addWidget(self.travel_note);area_layout.addWidget(area_panel,1)
        self.tabs.addTab(area_page,'Tiempo–área')
        self.comparison=ComparisonPanel(self)
        self.tabs.addTab(self.comparison,'Comparar hidrogramas')
        self.animation=AnimationPanel(self)
        self.tabs.addTab(self.animation,'Animación QGIS')
        self.animation.frameChanged.connect(lambda row:self._link_plot_row(self.table,row+1))
        self.area_amplitude.valueChanged.connect(self._render_area)
        self.area_mode.currentIndexChanged.connect(lambda *_:self.time_area_plot.set_histogram(bool(self.area_mode.currentData())))
        self.plot.rowHovered.connect(lambda row:self._link_plot_row(self.table,row))
        self.time_area_plot.rowHovered.connect(lambda row:self._link_plot_row(self.area_table,row))
        self.table.selectionModel().currentRowChanged.connect(lambda current,_:self.plot.set_row(current.row()))
        self.area_table.selectionModel().currentRowChanged.connect(lambda current,_:self.time_area_plot.set_row(current.row()))
        results_layout.addWidget(self.tabs,1)
        self.input_splitter.setStretchFactor(0,2);self.input_splitter.setStretchFactor(1,1)
        self.input_splitter.setSizes([600,260])
        self.export.setIcon(QIcon(str(Path(__file__).parent/'assets'/'exportar_pd_modelo1.svg')))
        self.map_button.setIcon(QIcon(str(Path(__file__).parent/'assets'/'wms_map.svg')))
        self.travel_button.setIcon(QIcon(str(Path(__file__).parent/'assets'/'flujo_d8.svg')))
        self.rain_clear.setIcon(self.style().standardIcon(QStyle.SP_TrashIcon))
        for button in (self.open_project_button,self.run,self.save,self.export,self.map_button,
                       self.travel_button,self.rain_clear,self.close_button):
            button.setIconSize(QSize(16,16))
        self.run.clicked.connect(self.calculate);self.save.clicked.connect(self.save_calculation)
        self.export.clicked.connect(self.export_results)
        self.map_button.clicked.connect(self.load_isochrones)
        self.basin.currentIndexChanged.connect(self._select_basin)
        self.storm_mode.currentIndexChanged.connect(self._storm_mode_changed)
        for control in (self.tc,self.c):
            control.valueChanged.connect(self._update_storage)
        self.po_threshold.valueChanged.connect(self._edit_po)
        self.moisture.currentIndexChanged.connect(self._update_moisture)
        for control in (self.dt,self.iso):
            control.valueChanged.connect(self.invalidate)
        for control in (self.start,self.end):control.dateChanged.connect(self._period_changed)
        for control in (self.start_time,self.end_time):control.currentIndexChanged.connect(self._period_changed)
        for control in (self.clark,self.modclark):control.toggled.connect(self.invalidate)
        self.rain_table.changed.connect(self.invalidate)
        self.rain_table.changed.connect(self._refresh_rain_preview)
        self.rain_clear.clicked.connect(lambda:self._schedule())
        self.rain_table.datedPasted.connect(self._dated)
        self.dt.valueChanged.connect(self.suggest_end)
        self.sim_end.dateTimeChanged.connect(self.invalidate)
        self.recession_mode.currentIndexChanged.connect(self._recession_changed)
        self.recession.valueChanged.connect(self.suggest_end)
        self._storm_mode_changed()
        self.refresh_context()

    def open_saved_project(self,*_):
        if self._task is not None or self._disposed:return
        from .storage_layout import results_root
        path,_=QFileDialog.getOpenFileName(self,'Abrir proyecto HidroCAUMAX',str(results_root()),
            'Episodios y cuencas (*.zip *.hidrocuenca *.json);;Episodio Clark y ModClark (*.zip);;Cuenca completa (*.hidrocuenca);;Consultas (*.json)')
        if not path:return
        try:self.load_saved_project(path)
        except Exception as error:
            QMessageBox.warning(self,'Abrir proyecto',str(error))

    def load_saved_project(self,path):
        if self._task is not None or self._disposed:
            raise ValueError('Espere a que finalice el cálculo.')
        if Path(path).suffix.lower()=='.zip':
            self._open_episode(path)
            return
        if Path(path).suffix.lower()=='.hidrocuenca':
            from .project_files import is_portable
            if not is_portable(path):
                raise ValueError('Este archivo contiene capas de mapa, no un proyecto de cálculo con cuenca.')
        saved=load_session(path,allow_manual=False)
        capture_saved(saved)  # Validate the new source before discarding a result.
        source=_SavedSource(str(path),saved,self._file_stamp(path) if Path(path).suffix.lower()=='.hidrocuenca' else None)
        self._saved_source=source
        self.refresh_context(preferred=source)

    def _open_episode(self,path):
        from .clark_episode_archive import read_episode
        from .clark_episode_controls import validate_controls,restore_controls,restore_view
        def work(task):
            stamp=self._file_stamp(path)
            context,grid,result,state=read_episode(path,task.isCanceled)
            if self._file_stamp(path)!=stamp:
                raise ValueError('El episodio cambió en disco al abrirlo.')
            validate_controls(state,context,result)
            factor=state['po_factor']
            if grid is not None and grid.po is None:
                raise ValueError('Falta el umbral de las celdas del episodio.')
            if grid is not None and not hasattr(grid,'po_ii'):
                grid.po_ii=grid.po.copy()
                grid.po_ii[grid.mask]/=factor
            return _EpisodeSource(str(path),context,grid,stamp),result,state

        def done(error,out=None):
            if self._disposed or sip.isdeleted(self) or self._task is not job:return
            self._task=None
            try:
                if job.isCanceled():
                    self.status.setText('Apertura cancelada.')
                    return
                if error or out is None:
                    self.status.setText('No se pudo abrir el episodio. '+str(error or 'Archivo no válido.'))
                    return
                source,result,state=out
                self._saved_source=source
                self.refresh_context(preferred=source)
                restore_controls(self,state)
                self._result=result
                if result is not None:
                    self._grid=source.grid if 'modclark_ki' in result['methods'] else None
                    self.render()
                else:
                    self.status.setText('Borrador recuperado. Complete los datos y pulse Calcular.')
                restore_view(self,state)
            except (TypeError,AttributeError,KeyError,ValueError,RuntimeError,IndexError,OverflowError) as exc:
                self.status.setText('No se pudo mostrar el episodio. '+str(exc))
            finally:
                self._ready()

        job=_Job('HidroCAUMAX · Abrir episodio',work,done)
        self._busy(job,'Leyendo la configuración y las series del episodio…')

    @staticmethod
    def _file_stamp(path):
        st=Path(path).stat()
        return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)

    def _can_save_basin(self):
        i=self.basin.currentIndex()
        if self._task is not None or not 0<=i<len(self._dialogs):return False
        source=self._dialogs[i]
        if isinstance(source,_EpisodeSource):return False
        if isinstance(source,_SavedSource):return True
        from .flow_quantiles import is_free_basin_query
        return (not sip.isdeleted(source) and not getattr(source,'_disposed',False)
                and not is_free_basin_query(source.query) and hasattr(source,'save_project_button'))

    def save_basin_project(self,*_):
        if self._disposed or not self._can_save_basin():return
        source=self._dialogs[self.basin.currentIndex()]
        try:
            if not isinstance(source,_SavedSource):
                # Use the basin's native preparation, validation and export sequence.
                if not source.save_project_button.isEnabled():
                    self.status.setText('Espere a que se habilite Guardar en Análisis Cuenca.')
                    return
                source.save_project_button.click()
                return
            original=Path(source.path)
            portable=original.suffix.lower()=='.hidrocuenca'
            kind='Proyecto de cuenca (*.hidrocuenca)' if portable else 'Consulta HidroCAUMAX (*.json)'
            suggested=original.with_name(original.stem+'_copia'+original.suffix)
            selected,_=QFileDialog.getSaveFileName(self,'Guardar proyecto de cuenca como',str(suggested),kind,
                                                   options=QFileDialog.DontConfirmOverwrite)
            if not selected:return
            dest=Path(selected)
            if dest.suffix.lower()!=original.suffix.lower():dest=Path(str(dest)+original.suffix)
            if dest.resolve()==original.resolve() or dest.is_symlink():
                raise ValueError('Elija un nombre nuevo para la copia del proyecto.')
            if dest.exists() and QMessageBox.question(self,'Guardar proyecto',
                    f'¿Desea reemplazar «{dest.name}»?',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            if portable:
                # Preserve every resolution, original raster, map and panel in the archive.
                if self._file_stamp(original)!=source.file_stamp:
                    raise ValueError('El proyecto ha cambiado en disco. Vuelva a abrirlo antes de guardar una copia.')
                with tempfile.TemporaryDirectory(dir=str(dest.parent)) as tmp:
                    copy=Path(tmp)/dest.name
                    shutil.copyfile(original,copy)
                    if self._file_stamp(original)!=source.file_stamp:
                        raise ValueError('El proyecto cambió durante la copia. Vuelva a abrirlo.')
                    os.replace(copy,dest)
            else:
                from .session_store import save_session
                saved=source.saved
                save_session(dest,saved.analysis,saved.query,saved.smoothing_state,saved.resolution_state)
            self.status.setText(f'Proyecto de cuenca guardado en {dest}')
        except (OSError,ValueError,RuntimeError) as error:
            self.status.setText('No se pudo guardar el proyecto de cuenca. '+str(error))

    @staticmethod
    def _basin_item_text(source):
        a=source.analysis
        base=f'{_fmt(a.area_m2/1e6,3)} km² · MDT {a.cell_width:g}x{a.cell_height:g}m'
        try:
            context=_capture_source(source)
            if context.po_mean is None:
                return base+' · P₀ no disponible'
            from .clark_engine import equivalent_cn
            p0=float(context.po_mean);cn=float(equivalent_cn(p0))
            label=context.po_label or 'origen no identificado'
            if label.startswith('HidroCAUMAX CLC'):
                origin='interno HidroCAUMAX'
            elif label.startswith('HidroCAUMAX SIOSE-AR'):
                origin='SIOSE-AR · HidroCAUMAX'
            elif label.startswith('MITECO'):
                origin='MITECO 500 m'
            elif label.startswith('AdrlBallesteros'):
                origin='AdrlBallesteros'
            else:
                origin=label
            return base+f' · P₀ = {_fmt(p0,2)} mm {origin} (NC={_fmt(cn,2)})'
        except (ValueError,RuntimeError,KeyError,AttributeError,TypeError,ArithmeticError):
            return base+' · P₀ no disponible'

    def refresh_context(self,*_,preferred=None):
        if self._task is not None:return
        old=self._dialogs[self.basin.currentIndex()] if 0<=self.basin.currentIndex()<len(self._dialogs) else None
        candidates=[]
        for d in self.provider():
            try:
                if d is not None and not sip.isdeleted(d) and not d._disposed and d.analysis is not None and d not in candidates:
                    candidates.append(d)
            except RuntimeError:continue
        self.open_project_button.setVisible(True)
        if self._saved_source is not None:candidates.append(self._saved_source)
        self._dialogs=candidates
        self.basin.blockSignals(True);self.basin.clear()
        for d in candidates:
            prefix=f'Proyecto · {Path(d.path).stem} · ' if isinstance(d,(_SavedSource,_EpisodeSource)) else ''
            self.basin.addItem(prefix+self._basin_item_text(d))
        selected=preferred if preferred is not None else old
        if selected in candidates:self.basin.setCurrentIndex(candidates.index(selected))
        self.basin.blockSignals(False)
        self.basin.setToolTip(self.basin.currentText())
        if isinstance(selected,_EpisodeSource) and old is selected and preferred is None:
            return
        self._select_basin()

    def _stored_grid(self):
        index=self.basin.currentIndex()
        if 0<=index<len(self._dialogs):
            source=self._dialogs[index]
            if isinstance(source,_EpisodeSource):return source.grid
        return None

    def _select_basin(self,*_):
        if self._task is not None:return
        self._context=None;self.invalidate()
        self.basin_only_action.setEnabled(self._can_save_basin())
        self.save_project_button.setEnabled(False)
        i=self.basin.currentIndex()
        try:
            if not 0<=i<len(self._dialogs):
                raise ValueError('Seleccione una cuenca o abra un proyecto guardado.')
            c=_capture_source(self._dialogs[i])
        except (ValueError,RuntimeError,KeyError,AttributeError) as error:
            self._restore_po()
            self.modclark.setChecked(False);self.modclark.setEnabled(False)
            if self.storm_mode.currentData()=='synthetic':
                self.storm_summary.clear()
                self._schedule(force=True)
            self.run.setEnabled(False);self.status.setText(str(error))
            return
        self.save_project_button.setEnabled(True)
        self._updating=True;self._context=c
        # Antecedent moisture is an explicit event choice, independent of land cover.
        self.moisture.setCurrentIndex(1)
        self.tc.setValue(c.tc or 0.)
        self._restore_po()
        self._update_storage()
        self.run.setEnabled(c.po_mean is not None)
        spatial=bool(c.po_path and c.directions) or self._stored_grid() is not None
        self.modclark.setChecked(spatial)
        self.modclark.setEnabled(spatial)
        self.storm_mode.setCurrentIndex(0 if c.storm_ends else 1)
        self._updating=False
        self._storm_mode_changed()
        if c.po_mean is None:self.status.setText('P₀ pendiente o no calculable. Calcule y guarde el P₀ en Análisis Cuenca, o actualice los datos.')
        elif not c.tc:self.status.setText('Tc no disponible: introduzca un Tc justificado antes de calcular.')
        else:self.status.setText('Revise C, fechas y paso de cómputo. K=C·Tc; C=0,213 por defecto es una hipótesis inicial.')

    def _instant(self,final=False):
        date,hour=(self.end,self.end_time) if final else (self.start,self.start_time)
        return datetime.combine(date.date().toPyDate(),datetime.min.time())+timedelta(minutes=hour.currentIndex())

    def _set_final(self,instant):
        self.end.setDate(QDate(instant.year,instant.month,instant.day))
        self.end_time.setCurrentIndex(instant.hour*60+instant.minute)

    def _storm_mode_changed(self,*_,imported=None):
        if self._updating:return
        manual=self.storm_mode.currentData()=='manual'
        for field in (self.manual_box,self.instructions,self.rain_clear):field.setVisible(manual)
        for field in (self.end,self.end_time):
            field.setEnabled(manual)
            field.setToolTip('' if manual else 'Fin determinado por los bloques importados. El cálculo conserva los tiempos exactos.')
        self._sync=True
        if imported is not None:
            start,ends,depths=imported
            self.start.setDate(start.date())
            self.start_time.setCurrentIndex(start.hour*60+start.minute)
            self._imported=ends
            self._set_final(start+timedelta(seconds=ends[-1]+30))
        elif manual:
            if self._manual_period:
                start,end=self._manual_period
                self.start.setDate(start.date());self.start_time.setCurrentIndex(start.hour*60+start.minute)
                self._set_final(end)
            else:self._set_final(self._instant()+timedelta(hours=1))
        self._sync=False
        values=[repr(v).replace('.',',') for v in depths] if imported is not None else None
        self._schedule(values=values,force=True)

    def _period_changed(self,*_):
        if self._sync:return
        if self.storm_mode.currentData()=='manual':self._imported=None
        self._schedule()

    def _choose_interval(self,field,activated=False):
        if self._sync or (not activated and not self._error and field.currentText()==field.property('shown')):return
        self._by_count=field is self.count
        self._imported=None
        self._schedule()

    def _dated(self,ends,values):
        self._imported=ends
        self._sync=True
        self._set_final(self._instant()+timedelta(seconds=ends[-1]))
        self._sync=False
        self._schedule(values=values,force=True)

    def _schedule(self,values=None,force=False):
        manual=self.storm_mode.currentData()=='manual'
        start=self._instant()
        self._sync=True
        self._error=''
        try:
            if not manual:
                c=self._context
                ends=c.storm_ends if c else ()
                values=[str(v).replace('.',',') for v in c.storm_depths] if c else []
                self._set_final(start+timedelta(seconds=ends[-1]) if ends else start)
                if not ends:raise ValueError('Calcule el aguacero de bloques o seleccione el modo manual.')
                step=ends[0]
            else:
                final=self._instant(True)
                duration=(final-start).total_seconds()
                if self._imported:
                    ends=self._imported
                    step=ends[0]
                else:
                    if duration<=0:raise ValueError('El final de la lluvia debe ser posterior al inicio.')
                    if self._by_count:
                        count=int(self.count.currentText())
                        if not 1<=count<=MAX_STEPS:raise ValueError('Indique entre 1 y 30 000 intervalos.')
                        step=duration/count
                    else:
                        step=float(self.minutes.currentText().replace(',','.'))*60
                        if not math.isfinite(step) or step<1:raise ValueError('Duración mínima de lluvia de un segundo.')
                        count=math.ceil(duration/step-1e-10)
                    if step<1 or not 1<=count<=MAX_STEPS:raise ValueError('Revise la duración y el número de intervalos (máximo 30 000).')
                    ends=tuple(i*step for i in range(1,count))+(duration,)
                self._manual_period=(start,final)
                self.count.setEditText(str(len(ends)))
                self.minutes.setEditText(f'{step/60:.8f}'.rstrip('0').rstrip('.').replace('.',','))
                for field in (self.count,self.minutes):field.setProperty('shown',field.currentText())
            self.rain_table.set_schedule(manual,ends,start,values)
            if force or step!=self._rain_step:
                self._rain_step=step
                self.area_amplitude.setValue(step/60)
            # Follow the number of rainfall blocks until the user overrides it.
            if self._iso_default is None or self.iso.value()==self._iso_default:
                self.iso.setValue(len(ends))
            self._iso_default=len(ends)
            notes=[]
            if manual and self._imported:
                notes.append('Fechas importadas')
            elif len(ends)>1 and abs(ends[-1]-ends[-2]-step)>.001:
                notes.append(f'Último intervalo de {_fmt((ends[-1]-ends[-2])/60,3)} min')
            if manual and self.rain_table.hidden_rain():
                notes.append('Hay valores fuera del periodo. Amplíe los intervalos para recuperarlos.')
            self.period_note.setText(' · '.join(notes))
        except (ValueError,OverflowError) as error:
            self._error=str(error) if not isinstance(error,OverflowError) else 'Periodo demasiado largo.'
            self.period_note.setText('Revise el periodo y los intervalos.')
            self.rain_table.setEnabled(False)
        finally:self._sync=False
        self.period_note.setVisible(bool(self.period_note.text()))
        self.rain_table.setEnabled(not self._error)
        self._refresh_rain_preview()
        self.suggest_end()
        self.invalidate()

    def _step_seconds(self):
        return self.dt.value()*60

    def _refresh_rain_preview(self,*_):
        try:
            ends,depths,label=self.storm_data()
            duration=np.diff(np.r_[0.,ends])/3600
            intensity=np.asarray(depths)/duration
            if self.storm_mode.currentData()=='manual':
                label=f'{len(depths)} intervalos · {_fmt(sum(depths))} mm · {_fmt(ends[-1]/3600)} h'
            self.storm_summary.setText(f'{label}\nI máx. {_fmt(float(intensity.max()))} mm/h')
        except (ValueError,TypeError,ArithmeticError) as error:
            ends,depths=(),()
            if not self._error and self.storm_mode.currentData()=='manual':
                ends,depths=self.rain_table.partial_preview()
            self.storm_summary.setText(str(error))
        self._rain_plot_rows=self.rain_table.interval_rows() if ends else ()
        self._rain_row_index={row:i for i,row in enumerate(self._rain_plot_rows)}
        self.rain_preview.set_rain(ends,depths)
        self._link_rain_table_row(self.rain_table.currentRow())

    def _link_rain_plot_row(self,row):
        if 0<=row<len(self._rain_plot_rows):
            target=self._rain_plot_rows[row]
            table=self.rain_table
            if table.currentRow()!=target or not table.item(target,1).isSelected():
                table.setCurrentCell(target,1,QItemSelectionModel.ClearAndSelect|QItemSelectionModel.Rows)
            table.scrollToItem(table.item(target,1),QTableView.EnsureVisible)

    def _link_rain_table_row(self,row,*_):
        self.rain_preview.set_row(self._rain_row_index.get(row,-1))

    @staticmethod
    def _link_plot_row(table,row):
        if 0<=row<table.model().rowCount():
            table.setCurrentIndex(table.model().index(row,0))
            table.scrollTo(table.model().index(row,0),QTableView.PositionAtCenter)

    def _storage_hours(self):
        return self.c.value()*self.tc.value()

    def _update_storage(self,*_):
        self.r.setValue(self._storage_hours())
        self.suggest_end()
        self.invalidate()

    def _edit_po(self,*_):
        self._po_edited=True
        self.restore_po.setEnabled(True)
        self._update_moisture()

    def _restore_po(self,*_):
        mean=self._context.po_mean if self._context is not None else None
        previous=self.po_threshold.blockSignals(True)
        try:
            self.po_threshold.setValue(mean if mean is not None else 0.)
        finally:
            self.po_threshold.blockSignals(previous)
        self.po_threshold.setEnabled(mean is not None)
        self.restore_po.setEnabled(False)
        self._po_edited=False
        self.moisture.setEnabled(mean is not None)
        self._update_moisture()

    def _update_moisture(self,*_):
        condition=('I','II','III')[self.moisture.currentIndex()]
        self.applied_caption.setText('P₀-'+condition+' medio')
        value=self._effective_po()
        self.applied_po.setText('—' if value is None else _fmt(value,2)+' mm')
        self.invalidate()

    def _effective_po(self):
        value=self._base_po()
        return None if value is None else value*self.moisture.currentData()

    def _base_po(self):
        if self._context is None:return None
        # The two-decimal display must not quantize the basin mean.
        return self.po_threshold.value() if self._po_edited else self._context.po_mean

    def _auto_changed(self,enabled):
        if not enabled:
            self._recalc_timer.stop()
        elif self._calculated_once and self._result is None and self._task is None:
            self._recalc_timer.start()

    def _recalculate(self):
        if (self._disposed or not self._calculated_once or not self.auto_recalculate.isChecked()
                or self._task is not None or not self.run.isEnabled() or self._result is not None):
            return
        self.calculate()

    def invalidate(self,*_,recalculate=True):
        if self._disposed or self._updating or self._task is not None:return
        # A single edit can also change K, the simulation end and the isochrones.
        if recalculate and not self._sync and self._calculated_once and self.auto_recalculate.isChecked():
            self._recalc_timer.start()
        if self._result is not None:
            self.status.clear()
            self.event_summary.clear()
            self._set_balance_warnings([])
        self._result=None;self._grid=None;self._folder=None;self._travel_cache_dir=None;self._iso_cache_dir=None
        self.travel_button.setEnabled(False)
        self.export.setEnabled(False);self.save.setEnabled(False);self._update_spatial_buttons()
        self.travel_note.hide()
        self.runoff_area.clear()
        self.plot.set_result(None);self.time_area_plot.set_result(None)
        self.animation.set_result(None,None,None)
        for m in (self.model,self.balance_model,self.area_model):m.fill([],0,lambda *_:None)

    def storm_data(self):
        if self._error:raise ValueError(self._error)
        if self.storm_mode.currentData()=='synthetic':
            if not self._context or not self._context.storm_ends:
                raise ValueError('Calcule primero el aguacero de bloques y pulse Actualizar.')
            return self._context.storm_ends,self._context.storm_depths,self._context.storm_label
        ends,depths=self.rain_table.rain_data()
        return ends,depths,'Pluviograma real/manual'

    def _recession_changed(self,*_):
        automatic=self.recession_mode.currentData()
        self.sim_end.setEnabled(not automatic)
        self.recession.setEnabled(automatic)
        self.suggest_end()
        self.invalidate()

    def _simulation_end(self):
        start=self._instant()
        target=(self.rain_table._ends[-1]+3600*(self.tc.value()+self.recession.value()*self._storage_hours())
                if self.recession_mode.currentData() else (_datetime(self.sim_end)-start).total_seconds())
        dt=self._step_seconds()
        return start+timedelta(seconds=math.ceil(target/dt-1e-10)*dt)

    def suggest_end(self,*_):
        if self._sync or self._error or not self.rain_table._ends:return
        if self.recession_mode.currentData():
            try:self.sim_end.setDateTime(_qt_datetime(self._simulation_end()))
            except OverflowError:self.status.setText('Periodo de simulación demasiado largo.')
        self.invalidate()

    def _busy(self,task,label):
        self._task=task
        self.inputs.setEnabled(False);self.basin.setEnabled(False);self.run.setEnabled(False);self.save.setEnabled(False);self.open_project_button.setEnabled(False)
        self.travel_button.setEnabled(False)
        self.export.setEnabled(False);self.map_button.setEnabled(False)
        self.save_project_button.setEnabled(False);self.refresh_button.setEnabled(False)
        self.progress.setValue(0);self.progress.show()
        self.status.setText(label)
        task.progressChanged.connect(lambda value:self.progress.setValue(int(value)) if not self._disposed else None)
        if not QgsApplication.taskManager().addTask(task):
            self._task=None;self._ready();self.status.setText('No se pudo iniciar la tarea.')

    def _ready(self):
        self.inputs.setEnabled(True);self.basin.setEnabled(True);self.open_project_button.setEnabled(True)
        self.run.setEnabled(self._context is not None and self._context.po_mean is not None)
        self.progress.hide()
        self.save_project_button.setEnabled(self._context is not None);self.refresh_button.setEnabled(True)
        self.basin_only_action.setEnabled(self._can_save_basin())
        self.save.setEnabled(self._result is not None and self._task is None)
        self.export.setEnabled(self._result is not None)
        self._update_spatial_buttons()

    def _update_spatial_buttons(self):
        methods=set(self._result['methods']) if self._result is not None else set()
        has_clark='clark' in methods
        has_modclark='modclark_ki' in methods
        # The two actions share the top-right position in Tiempo–área.
        # If both methods were calculated, keep both available.
        self.map_button.setVisible(has_clark)
        self.map_button.setEnabled(has_clark and self._task is None)
        self.travel_button.setVisible(has_modclark)
        self.travel_button.setEnabled(has_modclark and self._grid is not None and self._task is None)

    def cancel_task(self,*_):
        if self._task is not None:self._task.cancel();self.status.setText('Cancelando…')

    def calculate(self,*_):
        if self._disposed or self._task is not None:return
        self._recalc_timer.stop()
        try:
            if not self._context:raise ValueError('Seleccione una consulta de cuenca.')
            c=_capture_source(self._dialogs[self.basin.currentIndex()])
            if (c.fingerprint!=self._context.fingerprint or c.po_mean!=self._context.po_mean
                    or c.po_path!=self._context.po_path or c.directions!=self._context.directions
                    or (self.storm_mode.currentData()=='synthetic' and
                        (c.storm_ends!=self._context.storm_ends or c.storm_depths!=self._context.storm_depths))):
                raise ValueError('La cuenca, P₀ o aguacero han cambiado. Pulse Actualizar.')
            if c.po_mean is None:raise ValueError('P₀ medio no disponible.')
            selected=[m for m,ch in (('clark',self.clark),('modclark_ki',self.modclark)) if ch.isChecked()]
            if not selected:raise ValueError('Seleccione un método.')
            saved_grid=self._stored_grid()
            if 'modclark_ki' in selected and not c.po_path and saved_grid is None:raise ValueError('Falta el ráster P₀ de la consulta.')
            tc,r=self.tc.value(),self._storage_hours()
            po_value=self._effective_po()
            factor=self.moisture.currentData()
            condition=('I','II','III')[self.moisture.currentIndex()]
            base_po=self._base_po()
            if not math.isfinite(po_value) or po_value<0:raise ValueError('El umbral P₀ debe ser finito y no negativo.')
            if tc<=0 or r<=0:raise ValueError('Indique Tc y K positivos.')
            ends,depths,label=self.storm_data()
            event=Event(self._instant(),self._simulation_end(),self._step_seconds(),ends,depths)
            event.compute_rain()
            if not self.recession_mode.currentData():self.sim_end.setDateTime(_qt_datetime(event.end))
            if event.step_seconds>7200*r and set(selected)-{'modclark_ki'}:
                raise ValueError('Δt debe ser ≤ 2K. Reduzca el intervalo de cómputo.')
            self.invalidate(recalculate=False)
            use_d8='modclark_ki' in selected
            def work(task):
                grid=None
                options={}
                if use_d8:
                    grid=_episode_grid(c,saved_grid,factor,task)
                    options.update(distances=grid.cells,cell_areas=grid.areas,po_cells=grid.po[grid.mask])
                result=solve(event,c.area,tc,r,po_value,selected,**options,
                             cancelled=task.isCanceled,progress=lambda v:task.setProgress(45+v*.55))
                result.update(antecedent_moisture=condition,po_factor=factor,po_ii_mm=base_po)
                return result,grid,c,label
            def done(error,out=None):
                if self._disposed or sip.isdeleted(self) or self._task is not job:return
                self._task=None
                if error or out is None or job.isCanceled():
                    self.status.setText('Cálculo cancelado.' if job.isCanceled() else 'No se pudo calcular: '+str(error or 'sin resultado'))
                else:
                    self._result,self._grid,self._context,self._storm_label=out
                    self._calculated_once=True
                    self.render()
                self._ready()
            job=_Job('HidroCAUMAX · Hidrogramas Clark / ModClark',work,done)
            self._busy(job,'Preparando isocronas y calculando escorrentía directa…')
        except (ValueError,RuntimeError,TypeError,KeyError,OverflowError) as error:
            self.status.setText(str(error))
        finally:
            # Snapping the manual simulation end can emit dateTimeChanged.
            self._recalc_timer.stop()

    def render(self):
        r=self._result
        # Make the hydrograph visible when the input panels have taken most of the height.
        top,bottom=self.input_splitter.sizes()
        needed=self.plot.minimumHeight()+165
        if bottom<needed:self.input_splitter.setSizes([max(215,top+bottom-needed),needed])
        self.plot.set_result(r)
        self.runoff_area.clear()
        distributed=r['methods'].get('modclark_ki',{})
        if 'contributing_area_m2' in distributed:
            km2=distributed['contributing_area_m2']/1e6
            pct=distributed['contributing_area_pct']
            self.runoff_area.setText(f'ModClark · Superficie aportante  {_fmt(km2,3)} km²  ·  {_fmt(pct)} %')
        if self._grid is not None:
            length=float(self._grid.cells.max())
            speed=length/(3600*r['tc_h'])
            detail=f'tᵢ = Tc · Dᵢ / Dmáx   ·   Dmáx = {_fmt(length,1)} m   ·   V media = {_fmt(speed,3)} m/s'
            if not length:detail='Malla de una celda · Tiempo de viaje al cierre = 0 h'
            if 'modclark_ki' in r['methods']:detail+=f"   ·   Kᵢ = {_fmt(r['r_h']/r['tc_h'],3)} · tᵢ"
            self.travel_note.setText(detail);self.travel_note.show()
        event=r['event'];dt=event.step_seconds;methods=r['methods']
        display_methods=[]
        if 'clark' in methods:display_methods.append('clark')
        if 'modclark_ki' in methods:display_methods.append('modclark_ki')
        for method in methods:
            if method not in display_methods:display_methods.append(method)
        columns=['Intervalo','Precipitación (mm)']
        labels={'clark':('Clark-Escorrentía (mm)','Clark-Caudal (m³/s)'),
                'modclark_ki':('ModClark-Escorrentía (mm)','ModClark-Caudal (m³/s)')}
        for method in display_methods:columns.extend(labels.get(method,(NAMES[method]+'-Escorrentía (mm)',NAMES[method]+'-Caudal (m³/s)')))
        data=[methods[method] for method in display_methods]
        def cell(row,j):
            i=row-1
            if j==0:return (event.start+timedelta(seconds=max(i,0)*dt)).strftime('%d/%m/%Y %H:%M')
            if j==1:return float(r['rain'][i]) if row else None
            method_index,idx=divmod(j-2,2)
            if row==0:return 0. if idx==1 else None
            return float(data[method_index]['excess_mm' if idx==0 else 'q'][i])
        self.model.fill(columns,len(r['rain'])+1,cell)
        metrics=self.table.horizontalHeader().fontMetrics()
        for column,title in enumerate(columns):
            width=metrics.horizontalAdvance(title)+18
            if column==0:width=max(width,self.table.fontMetrics().horizontalAdvance('00/00/0000 00:00')+16)
            self.table.setColumnWidth(column,width)
        rows=[]
        for m,v in methods.items():
            peak=v['peak_seconds']
            rows.append((NAMES[m],v['po_mean_mm'],float(v['excess_mm'].sum()),v['peak_m3s'],
                         (event.start+timedelta(seconds=peak)).strftime('%d/%m %H:%M') if peak is not None else '—',
                         v['generated_m3'],v['volume_m3'],v['storage_m3']+v['transit_m3'],v['error_m3'],
                         v['contributing_area_m2']/1e6 if 'contributing_area_m2' in v else None,
                         v.get('contributing_area_pct')))
        self.balance_model.fill(['Método','P₀ (mm)','Escorrentía (mm)','Qp (m³/s)','Qp · inicio del intervalo','Generado (m³)','Salida (m³)','Pendiente (m³)','Error (m³)','Aportante (km²)','Aportante (%)'],len(rows),lambda i,j:rows[i][j])
        self._render_area()
        self.animation.set_result(r,self._context,self._grid)
        self._link_plot_row(self.table,0)
        self.status.clear()
        # Wrap between measurements, keeping each value together with its unit.
        summary=_event_summary(r).replace(' ','\u00a0').replace('\u00a0·\u00a0',' · ')
        self.event_summary.setText(summary)
        warnings=[]
        if any(v['generated_m3']>0 and (v['storage_m3']+v['transit_m3'])/v['generated_m3']>.005 for v in methods.values()):
            warnings.append('Recesión incompleta: queda volumen en almacenamiento/tránsito. Aumente la recesión o amplíe el fin de simulación.')
        if dt>r['tc_h']*360: warnings.append('Paso > Tc/10: compruebe sensibilidad temporal.')
        if self._grid is not None and self._grid.po_sampling:
            note=self._grid.po_sampling.removeprefix('Malla P₀ coincidente con D8').lstrip(' ·')
            if note:warnings.append(note+'.')
        if self._context.po_coverage is not None and self._context.po_coverage<.999:warnings.append('El P₀ medio procede de cobertura parcial.')
        self._set_balance_warnings(warnings)
        self.tabs.setCurrentIndex(0)

    def _set_balance_warnings(self,warnings):
        index=self.tabs.indexOf(self.balance_table)
        self.tabs.setTabToolTip(index,'\n'.join(warnings))
        self.tabs.setTabIcon(index,self.style().standardIcon(QStyle.SP_MessageBoxWarning) if warnings else QIcon())

    def _area_minutes(self):
        minutes=self.area_amplitude.value()
        if self._rain_step and abs(minutes-self._rain_step/60)<5.1e-9:return self._rain_step/60
        return minutes

    def _render_area(self,*_):
        if self._result is None:return
        r=self._result
        try:edges,grouped=group_area(r,self._area_minutes())
        except ValueError as error:
            self.status.setText(str(error));return
        rows=[];area=r['area_m2']/1e6
        for method,values in grouped.items():
            accum=0.
            for i,f in enumerate(values):
                accum+=f
                rows.append((NAMES[method],float(edges[i]),float(edges[i+1]),float(f*area),float(accum*area),float(accum*100)))
        self.area_model.fill(['Método','Desde (h)','Hasta (h)','Aᵢ parcial (km²)','Aₜ acumulada (km²)','Área acumulada (%)'],
                             len(rows),lambda i,j:rows[i][j])
        self.time_area_plot.set_result(r,edges,grouped)
        self._folder=None  # exported grouping must correspond to current amplitude

    def save_calculation(self,*_):
        if self._context is None or self._task is not None or self._disposed:return
        from .storage_layout import results_directory
        from .clark_episode_archive import write_episode,copy_basin_project
        from .clark_episode_controls import capture_controls,validate_controls
        try:
            default_dir=results_directory('Hidrogramas',create=True)
            stamp=self._instant().strftime('%Y%m%d_%H%M%S')
            default_path=str(default_dir/f'HidroCAUMAX_{stamp}.zip')
        except (ValueError,OSError) as error:
            self.status.setText('No se pudo preparar la ruta de resultados: '+str(error))
            return
        filename,_=QFileDialog.getSaveFileName(self,'Guardar episodio Clark y ModClark',default_path,
            'Episodio completo de HidroCAUMAX (*.zip)',options=QFileDialog.DontConfirmOverwrite)
        if not filename:return
        destination=Path(filename)
        if destination.suffix.lower()!='.zip':
            destination=destination.with_name(destination.name+'.zip')
        if destination.exists() and QMessageBox.question(self,'Guardar cálculo',
                f'El archivo «{destination.name}» ya existe. ¿Desea reemplazarlo?',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        if self._disposed or self._task is not None or self._context is None:return
        result,context,grid,label=self._result,self._context,self._grid,self._storm_label
        saved_grid=self._stored_grid()
        source=self._dialogs[self.basin.currentIndex()]
        original=Path(source.path) if isinstance(source,(_SavedSource,_EpisodeSource)) and source.file_stamp else None
        original_stamp=source.file_stamp if original else None
        try:
            state=capture_controls(self)
            state['grid_factor']=state['po_factor']
            validate_controls(state,context,result)
        except (ValueError,TypeError,OverflowError) as error:
            self.status.setText('No se pudo guardar el episodio. '+str(error))
            return
        count=self.iso.value();group_minutes=self._area_minutes()
        def work(task):
            temporary=None;archive_temp=None
            try:
                temporary=tempfile.TemporaryDirectory(prefix='.HidroCAUMAX_calculo_',dir=str(destination.parent))
                episode_grid=grid
                notes=[]
                if grid is None and (saved_grid is not None or (context.directions and context.po_path)):
                    # Optional spatial inputs must not prevent saving an aggregate Clark run.
                    try:
                        episode_grid=_episode_grid(context,saved_grid,state['grid_factor'],task)
                    except (ValueError,RuntimeError,OSError) as exc:
                        if task.isCanceled() or state['modclark']:raise
                        notes.append('Malla opcional de ModClark no disponible. '+str(exc))
                folder=temporary.name
                if result is not None:
                    folder=export_run(temporary.name,result,context,grid,label,count,
                        cancelled=task.isCanceled,group_minutes=group_minutes)
                fd,name=tempfile.mkstemp(prefix='.'+destination.stem+'_',suffix='.tmp',dir=str(destination.parent))
                os.close(fd);archive_temp=Path(name)
                with zipfile.ZipFile(archive_temp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
                    write_episode(archive,context,episode_grid,result,state,task.isCanceled)
                    if original:
                        if original.is_file() and self._file_stamp(original)==original_stamp:
                            copy_basin_project(archive,original,task.isCanceled)
                            if self._file_stamp(original)!=original_stamp:
                                raise ValueError('El archivo original cambió durante el guardado.')
                        else:
                            notes.append('No se ha adjuntado el proyecto de origen porque ha cambiado o ya no está disponible.')
                    files=sorted(p for p in Path(folder).rglob('*') if p.is_file())
                    for index,path in enumerate(files):
                        if task.isCanceled():raise InterruptedError('Guardado cancelado.')
                        archive.write(path,path.relative_to(folder).as_posix())
                        task.setProgress((index+1)*100/max(1,len(files)))
                if task.isCanceled():raise InterruptedError('Guardado cancelado.')
                os.replace(archive_temp,destination);archive_temp=None
                return ' '.join([str(destination),*notes])
            finally:
                if archive_temp is not None:
                    try:archive_temp.unlink(missing_ok=True)
                    except OSError:pass
                if temporary is not None:temporary.cleanup()
        def done(error,out=None):
            if self._disposed or sip.isdeleted(self) or self._task is not job:return
            self._task=None;self._ready()
            if error or out is None or job.isCanceled():
                self.status.setText('Guardado cancelado o fallido: '+str(error or ''))
                return
            self.status.setText('Episodio guardado en '+str(out))
        job=_Job('HidroCAUMAX · Guardar cálculo',work,done)
        self._busy(job,'Preparando el archivo del cálculo y del aguacero…')

    def export_results(self,*_):
        if self._result is None or self._task is not None or self._disposed:return
        from .clark_xls import export_xls
        self._save_workbook(self._result,export_xls,self._result['event'].start,False)

    def _open_rain(self,*_):
        if self._disposed or self._task is not None:return
        from .clark_rain_import import read_rain_xls
        from .storage_layout import results_directory
        try:folder=results_directory('Hidrogramas')
        except (ValueError,OSError):folder=Path.home()
        filename,_=QFileDialog.getOpenFileName(self,'Abrir pluviograma',str(folder),
                                                'Pluviograma de Excel 97-2003 (*.xls)')
        if not filename or self._disposed or self._task is not None:return

        def done(error,out=None):
            if self._disposed or sip.isdeleted(self) or self._task is not job:return
            self._task=None
            self._ready()
            if job.isCanceled():
                self.status.setText('Apertura del pluviograma cancelada.')
                return
            if error or out is None:
                self.status.setText('No se pudo abrir el pluviograma. '+str(error or 'Revise el archivo XLS.'))
                return
            start,ends,_=out
            try:
                final=start+timedelta(seconds=ends[-1]+30)
                for field,dt in ((self.start,start),(self.end,final)):
                    if not field.minimumDate().toPyDate()<=dt.date()<=field.maximumDate().toPyDate():
                        raise ValueError
            except (ValueError,OverflowError):
                self.status.setText('Las fechas del pluviograma quedan fuera del calendario del modelo.')
                return
            # A saved series is editable rainfall, never a change to the basin's synthetic storm.
            with QSignalBlocker(self.storm_mode):
                self.storm_mode.setCurrentIndex(self.storm_mode.findData('manual'))
            self.storm_mode.setToolTip(self.storm_mode.currentText())
            self._storm_mode_changed(imported=out)
            self.status.setText('Pluviograma abierto · '+Path(filename).name)

        job=_Job('HidroCAUMAX · Abrir pluviograma',lambda task:read_rain_xls(filename),done)
        self._busy(job,'Leyendo el pluviograma XLS…')

    def _save_rain(self,*_):
        if self._disposed or self._task is not None:return
        from .clark_xls import export_rain_xls
        try:
            ends,depths,_=self.storm_data()
            start=self._instant()
        except (ValueError,OverflowError) as error:
            QMessageBox.warning(self,'Guardar pluviograma',str(error))
            return
        self._save_workbook((start,tuple(ends),tuple(depths)),export_rain_xls,start,True)

    def _save_workbook(self,result,writer,start,rain_only):
        from .storage_layout import results_directory
        title='Guardar pluviograma' if rain_only else 'Exportar XLS'
        prefix='Pluviograma' if rain_only else 'Hidrogramas'
        try:folder=results_directory('Hidrogramas',create=True)
        except (ValueError,OSError):folder=Path.home()
        stamp=start.strftime('%Y%m%d_%H%M%S')
        filename,_=QFileDialog.getSaveFileName(self,title,
            str(folder/f'{prefix}_{stamp}.xls'),'Libro de Excel 97-2003 (*.xls)',
            options=QFileDialog.DontConfirmOverwrite)
        if not filename or self._disposed or (not rain_only and self._result is not result):return
        destination=Path(filename)
        if destination.suffix.lower()!='.xls':
            destination=destination.with_name(destination.name+'.xls')
        if destination.exists() and QMessageBox.question(self,title,
                f'El archivo «{destination.name}» ya existe. ¿Desea reemplazarlo?',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        def work(task):
            return writer(destination,result,cancelled=task.isCanceled,progress=task.setProgress)
        def done(error,out=None):
            if self._disposed or sip.isdeleted(self) or self._task is not job:return
            self._task=None;self._ready()
            if job.isCanceled():
                self.status.setText('Exportación XLS cancelada.')
            elif error or out is None:
                self.status.setText('No se pudo exportar el XLS. '+str(error or 'Revise la ruta seleccionada.'))
            else:
                self.status.setText('Libro XLS guardado en '+str(out))
        job=_Job('HidroCAUMAX · Exportar XLS',work,done)
        self._busy(job,'Guardando pluviograma…' if rain_only else 'Preparando las tres hojas de Excel y sus gráficos…')

    def load_travel(self,*_):
        if self._task is not None or self._grid is None or self._result is None:return
        required=['distancia_flujo_m.tif','tiempo_viaje_h.tif']
        if 'modclark_ki' in self._result['methods']:required.append('ki_modclark_h.tif')
        folder=self._folder if self._folder and all((self._folder/name).is_file() for name in required) else None
        if folder is None and self._travel_cache_dir and all((self._travel_cache_dir/name).is_file() for name in required):
            folder=self._travel_cache_dir
        if folder is not None:
            self._load_travel_layers(Path(folder))
            return
        try:
            from .storage_layout import results_directory
            cache_root=results_directory('Hidrogramas','Capas_QGIS',create=True)
            folder=Path(tempfile.mkdtemp(prefix='TiempoViaje_',dir=str(cache_root)))
        except (OSError,ValueError) as error:
            self.status.setText('No se pudo preparar la carpeta gestionada de capas QGIS: '+str(error))
            return
        grid=self._grid;result=self._result
        def work(task):
            from .clark_spatial import export_travel_layers
            return export_travel_layers(folder,grid,result,cancelled=task.isCanceled)
        def done(error,out=None):
            if self._disposed or sip.isdeleted(self) or self._task is not job:return
            self._task=None;self._ready()
            if error or out is None or job.isCanceled():
                self.status.setText('No se pudieron generar los rásteres de tiempo de viaje: '+str(error or 'operación cancelada'))
                return
            self._travel_cache_dir=Path(out)
            self._load_travel_layers(self._travel_cache_dir)
        job=_Job('HidroCAUMAX · Tiempo de viaje D8',work,done)
        self._busy(job,'Generando y cargando los rásteres de tiempo de viaje…')

    def _load_travel_layers(self,folder):
        from qgis.core import QgsColorRampShader,QgsRasterShader,QgsSingleBandPseudoColorRenderer
        from .layer_order import EXPORT_OWNER_PROPERTY
        project=QgsProject.instance()
        root=project.layerTreeRoot()
        group=root.findGroup('HidroCAUMAX · Hidrogramas') or root.insertGroup(0,'HidroCAUMAX · Hidrogramas')
        fields=[('distancia_flujo_m.tif','Distancia D8 al cierre','m',float(self._grid.cells.max()))]
        if 'modclark_ki' in self._result['methods']:
            fields.append(('ki_modclark_h.tif','ModClark (distribuido) · Kᵢ','h',self._result['r_h']))
        fields.append(('tiempo_viaje_h.tif','Tiempo de viaje D8 al cierre','h',self._result['tc_h']))
        for filename,title,unit,maximum in fields:
            path=str(folder/filename)
            layer=next((v for v in project.mapLayers().values() if v.source()==path),None)
            if layer is None:
                layer=QgsRasterLayer(path,f'HidroCAUMAX · {title} ({unit})')
                if not layer.isValid():
                    self.status.setText('No se pudo abrir '+path)
                    return
                layer.setCustomProperty('HidroCAUMAX/clark_modclark',True)
                layer.setCustomProperty(EXPORT_OWNER_PROPERTY,'HidroCAUMAX')
                project.addMapLayer(layer,False)
                group.insertLayer(0,layer)
            maximum=max(1e-9,maximum)
            ramp=QgsColorRampShader(0.,maximum)
            ramp.setColorRampType(QgsColorRampShader.Interpolated)
            colors=('#28358a','#1689b7','#32b998','#f4de69','#ec853b','#9d2238')
            ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(v,QColor(c),_fmt(v,3)+' '+unit)
                                       for v,c in zip(np.linspace(0,maximum,len(colors)),colors)])
            shader=QgsRasterShader(0.,maximum);shader.setRasterShaderFunction(ramp)
            renderer=QgsSingleBandPseudoColorRenderer(layer.dataProvider(),1,shader)
            renderer.setOpacity(.8);layer.setRenderer(renderer);layer.triggerRepaint()
            node=root.findLayer(layer.id())
            visible=filename=='tiempo_viaje_h.tif'
            if node:
                node.setItemVisibilityChecked(visible);node.setExpanded(visible)
                if visible:node.setItemVisibilityCheckedParentRecursive(True)
            if visible and hasattr(self.iface,'setActiveLayer'):self.iface.setActiveLayer(layer)
        self.status.setText('Tiempo D8 cargado directamente en QGIS. Azul junto al cierre y rojo en cabecera. Use Identificar para consultar cada celda.')

    def load_isochrones(self,*_):
        if self._result is None or self._task is not None:return
        methods=set(self._result['methods'])
        use_d8=self._grid is not None and 'modclark_ki' in methods
        use_hec='clark' in methods
        if not use_d8 and not use_hec:
            self.status.setText('Calcule primero el hidrograma para generar las isocronas.')
            return
        expected=[]
        if use_d8:expected.append('isocronas.gpkg')
        if use_hec:expected.append('clark_hec_isocronas_orientativas.gpkg')
        folder=None
        if self._folder and all((self._folder/name).is_file() for name in expected):folder=self._folder
        elif self._iso_cache_dir and all((self._iso_cache_dir/name).is_file() for name in expected):folder=self._iso_cache_dir
        if folder is not None:
            self._load_map(Path(folder))
            return
        try:
            from .storage_layout import results_directory
            cache_root=results_directory('Hidrogramas','Capas_QGIS',create=True)
            folder=Path(tempfile.mkdtemp(prefix='Isocronas_',dir=str(cache_root)))
        except (OSError,ValueError) as error:
            self.status.setText('No se pudo preparar la carpeta persistente de isocronas: '+str(error))
            return
        result,context,grid,count=self._result,self._context,self._grid,self.iso.value()
        def work(task):
            from .clark_spatial import export_spatial,export_hec_schematic
            if use_d8:export_spatial(folder,grid,result['tc_h'],count,cancelled=task.isCanceled)
            if use_hec:export_hec_schematic(folder,context.analysis,result['tc_h'],count,cancelled=task.isCanceled)
            return folder
        def done(error,out=None):
            if self._disposed or sip.isdeleted(self) or self._task is not job:return
            self._task=None;self._ready()
            if error or out is None or job.isCanceled():
                self.status.setText('No se pudieron generar las isocronas: '+str(error or 'operación cancelada'))
                return
            self._iso_cache_dir=Path(out)
            self._load_map(self._iso_cache_dir)
        job=_Job('HidroCAUMAX · Isocronas Clark',work,done)
        self._busy(job,'Generando y cargando las isocronas en QGIS…')

    def _load_map(self,folder=None):
        from qgis.core import QgsFillSymbol,QgsRendererCategory,QgsCategorizedSymbolRenderer
        folder=Path(folder or self._iso_cache_dir or self._folder or '')
        if not folder.is_dir():
            self.status.setText('No existe la carpeta de isocronas generadas.')
            return
        project=QgsProject.instance()
        root=project.layerTreeRoot()
        group=root.findGroup('HidroCAUMAX · Hidrogramas') or root.insertGroup(0,'HidroCAUMAX · Hidrogramas')
        n=self.iso.value()
        tc=self._result['tc_h']
        kinds=(('isocronas.gpkg','tiempo_viaje_h.tif','Isocronas D8 Clark-ModClark'),
               ('clark_hec_isocronas_orientativas.gpkg','clark_hec_tiempo_orientativo_h.tif','Clark (discreto) · Isocronas orientativas'))
        loaded=False;active_layer=None
        for vectorfile,rasterfile,title in kinds:
            if not (folder/vectorfile).is_file():continue
            source=str(folder/vectorfile)
            existing=next((layer for layer in project.mapLayers().values() if layer.source().startswith(source)),None)
            if existing is not None:
                was_loaded=loaded;loaded=True
                if active_layer is None:
                    active_layer=existing
                    node=root.findLayer(existing.id())
                    if node and not was_loaded:node.setItemVisibilityChecked(True)
                continue
            vector=QgsVectorLayer(source+'|layername=isocronas','HidroCAUMAX · '+title,'ogr')
            if not vector.isValid():continue
            categories=[]
            for i in range(1,n+1):
                hue=(.61-(i-1)/max(1,n-1)*.58)
                color=QColor.fromHsvF(hue,.7,.87)
                sym=QgsFillSymbol.createSimple({'color':color.name(),'outline_color':color.name(),'outline_width':'0.08'})
                sym.setOpacity(.63)
                categories.append(QgsRendererCategory(i,sym,f'{_fmt((i-1)*tc/n)} – {_fmt(i*tc/n)} h'))
            vector.setRenderer(QgsCategorizedSymbolRenderer('clase',categories))
            # Make the D8 overlay visible by default if both are exported.
            visible=not loaded
            loaded=True
            if visible:active_layer=vector
            for layer,checked in ((vector,visible),(QgsRasterLayer(str(folder/rasterfile),'HidroCAUMAX · '+title+' · Tiempo (h)'),False)):
                if not layer.isValid():continue
                layer.setCustomProperty('HidroCAUMAX/clark_modclark',True)
                from .layer_order import EXPORT_OWNER_PROPERTY
                layer.setCustomProperty(EXPORT_OWNER_PROPERTY,'HidroCAUMAX')
                project.addMapLayer(layer,False)
                node=group.insertLayer(0,layer);node.setExpanded(False);node.setItemVisibilityChecked(checked)
        if (folder/'ki_modclark_h.tif').is_file():
            layer=QgsRasterLayer(str(folder/'ki_modclark_h.tif'),'HidroCAUMAX · ModClark (distribuido) · Kᵢ (h)')
            if layer.isValid():
                layer.setCustomProperty('HidroCAUMAX/clark_modclark',True)
                from .layer_order import EXPORT_OWNER_PROPERTY
                layer.setCustomProperty(EXPORT_OWNER_PROPERTY,'HidroCAUMAX')
                project.addMapLayer(layer,False)
                group.insertLayer(0,layer).setItemVisibilityChecked(False)
        if loaded:
            group.setItemVisibilityChecked(True)
            if active_layer is not None and hasattr(self.iface,'setActiveLayer'):
                self.iface.setActiveLayer(active_layer)
            if active_layer is not None and hasattr(self.iface,'mapCanvas'):
                self.iface.mapCanvas().setExtent(active_layer.extent())
                self.iface.mapCanvas().refresh()
        self.status.setText('Isocronas cargadas directamente en QGIS. Las de Clark (discreto) son orientativas, no tiempos físicos.' if loaded else 'No se pudo cargar ninguna capa de isocronas.')

    def dispose(self):
        if self._disposed:return
        self._disposed=True
        self._recalc_timer.stop()
        self.animation.dispose()
        if self._task is not None:
            self._task.cancel();self._task=None
        self.provider=lambda:()
        self._dialogs.clear();self._saved_source=None

    def closeEvent(self,event):
        self.dispose();super().closeEvent(event)
