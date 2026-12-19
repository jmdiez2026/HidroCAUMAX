"""Nonmodal event-hydrology dialogue integrated with current basin analyses."""
from datetime import datetime,timedelta
from pathlib import Path
from dataclasses import dataclass
import math
import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt,QDateTime,QDate,QTime,QAbstractTableModel,QModelIndex
from qgis.PyQt.QtGui import QColor,QIcon
from qgis.PyQt.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QGroupBox,
    QLabel,QComboBox,QCheckBox,QPushButton,QDoubleSpinBox,QSpinBox,QDateTimeEdit,
    QPlainTextEdit,QTabWidget,QTableView,QHeaderView,QProgressBar,QFileDialog,QMessageBox,QAbstractSpinBox,
    QWidget,QSplitter,QScrollArea)
from qgis.core import QgsApplication,QgsTask,QgsProject,QgsVectorLayer,QgsRasterLayer
from .clark_context import capture,capture_saved
from .session_store import load_session
from .clark_engine import Event,parse_paste,solve,equivalent_cn
from .clark_output import NAMES,export_run
from .clark_plot import HydrographPlot,TimeAreaPlot


def _datetime(widget):
    d=widget.dateTime().date();t=widget.dateTime().time()
    return datetime(d.year(),d.month(),d.day(),t.hour(),t.minute(),t.second())


def _qt_datetime(value):
    return QDateTime(QDate(value.year,value.month,value.day),QTime(value.hour,value.minute,value.second))


def _fmt(value,dec=2):
    if value is None:return '—'
    return f'{value:,.{dec}f}'.replace(',',' ').replace('.',',')


class ResultModel(QAbstractTableModel):
    def __init__(self,parent=None):
        super().__init__(parent);self.columns=[];self.rows=0;self.cell=lambda r,c:None

    def fill(self,columns,rows,cell):
        self.beginResetModel();self.columns=columns;self.rows=rows;self.cell=cell;self.endResetModel()

    def rowCount(self,parent=QModelIndex()):return self.rows if not parent.isValid() else 0
    def columnCount(self,parent=QModelIndex()):return len(self.columns) if not parent.isValid() else 0
    def headerData(self,index,orientation,role=Qt.DisplayRole):
        if role!=Qt.DisplayRole:return None
        return self.columns[index] if orientation==Qt.Horizontal and 0<=index<len(self.columns) else index+1
    def data(self,index,role=Qt.DisplayRole):
        if not index.isValid():return None
        value=self.cell(index.row(),index.column())
        if role==Qt.DisplayRole:
            if isinstance(value,(float,np.floating)):return _fmt(float(value),3)
            return str(value) if value is not None else '—'
        if role==Qt.TextAlignmentRole:return int(Qt.AlignCenter if isinstance(value,(float,int,np.number)) else Qt.AlignLeft|Qt.AlignVCenter)
        return None


def _table(model):
    table=QTableView()
    table.setModel(model)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableView.SelectRows)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    table.horizontalHeader().setDefaultSectionSize(125)
    table.verticalHeader().setDefaultSectionSize(table.fontMetrics().height()+5)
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

    @property
    def analysis(self):
        return self.saved.analysis


def _capture_source(source):
    return capture_saved(source.saved) if isinstance(source,_SavedSource) else capture(source)


class ClarkDialog(QDialog):
    def __init__(self,iface,basin_provider,parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface=iface;self.provider=basin_provider
        self.setWindowTitle('HidroCAUMAX · Clark y ModClark')
        self.setObjectName('HidroCAUMAXClarkModClark')
        self.setWindowFlags(self.windowFlags()|Qt.WindowMinimizeButtonHint|Qt.WindowMaximizeButtonHint)
        self.setModal(False);self.resize(1020,760)
        self._disposed=False;self._task=None;self._dialogs=[];self._context=None;self._saved_source=None
        self._result=None;self._grid=None;self._folder=None;self._updating=False
        self._storm_label=''
        layout=QVBoxLayout(self);layout.setContentsMargins(8,7,8,7)
        header=QHBoxLayout()
        label=QLabel('Cuenca de Análisis Cuenca');label.setStyleSheet('font-weight:bold;')
        self.basin=QComboBox();self.basin.setMinimumWidth(280)
        refresh=QPushButton('Actualizar datos');refresh.clicked.connect(self.refresh_context)
        self.open_project_button=QPushButton('Abrir proyecto')
        self.open_project_button.setIcon(QIcon(str(Path(__file__).parent/'assets'/'abrir_consulta_modelo2.svg')))
        self.open_project_button.setToolTip('Recuperar una consulta guardada sin abrir Análisis Cuenca.')
        self.open_project_button.clicked.connect(self.open_saved_project)
        header.addWidget(label);header.addWidget(self.basin,1);header.addWidget(self.open_project_button);header.addWidget(refresh)
        layout.addLayout(header)
        self.source_summary=QLabel();self.source_summary.setWordWrap(True)
        self.source_summary.setStyleSheet('QLabel {background:#e8f4fa;color:#183d53;padding:5px;border:1px solid #c5dbe5;}')
        layout.addWidget(self.source_summary)
        self.inputs=QWidget();inputs=QHBoxLayout(self.inputs);inputs.setContentsMargins(0,0,0,0)
        box=QGroupBox('Transformación y periodo de simulación');form=QGridLayout(box)
        self.clark=QCheckBox('Clark estándar HEC');self.clark.setChecked(True)
        self.clark_d8=QCheckBox('Clark · isocronas D8');self.clark_d8.setChecked(False)
        self.modclark=QCheckBox('ModClark · P₀ distribuido');self.modclark.setChecked(True)
        form.addWidget(self.clark,0,0,1,2);form.addWidget(self.clark_d8,1,0,1,2);form.addWidget(self.modclark,2,0,1,2)
        self.tc=QDoubleSpinBox();self.tc.setDecimals(4);self.tc.setRange(0,10000);self.tc.setSuffix(' h')
        self.c=QDoubleSpinBox();self.c.setObjectName('HidroCAUMAXClarkStorageCoefficient')
        self.c.setDecimals(2);self.c.setRange(.01,100.);self.c.setSingleStep(.05);self.c.setValue(.50)
        self.c.setToolTip('Coeficiente adimensional C de R = C · Tc. 0,50 es una hipótesis inicial, no una calibración HEC.')
        self.r=QDoubleSpinBox();self.r.setDecimals(6);self.r.setRange(0.,1000000.);self.r.setSuffix(' h')
        self.r.setReadOnly(True);self.r.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.r.setToolTip('R = C · Tc. Se recalcula automáticamente al cambiar Tc o C.')
        self.start=QDateTimeEdit();self.end=QDateTimeEdit()
        for control in (self.start,self.end):
            control.setDisplayFormat('dd/MM/yyyy HH:mm:ss');control.setCalendarPopup(True)
        now=datetime.combine(datetime.now().date(),datetime.min.time())
        self.start.setDateTime(_qt_datetime(now));self.end.setDateTime(_qt_datetime(now+timedelta(days=1)))
        self.dt=QSpinBox();self.dt.setRange(1,86400);self.dt.setValue(300);self.dt.setSuffix(' s')
        self.iso=QSpinBox();self.iso.setRange(2,50);self.iso.setValue(10)
        values=(('Tc (Análisis Cuenca, editable)',self.tc),('Coeficiente C',self.c),('R = C · Tc',self.r),
                ('Inicio',self.start),('Final',self.end),('Intervalo de cómputo',self.dt),('Clases de isocronas',self.iso))
        for i,(name,control) in enumerate(values,3):
            form.addWidget(QLabel(name),i,0);form.addWidget(control,i,1)
        self.suggest=QPushButton('Ajustar final a tormenta + recesión');self.suggest.clicked.connect(self.suggest_end)
        form.addWidget(self.suggest,3+len(values),0,1,2)
        self.fill_missing=QCheckBox('Completar huecos con el P₀ medio (opcional)')
        self.fill_missing.setToolTip('Sólo para ModClark, y sólo si hay P₀ espacial válido. Se informa el porcentaje rellenado; no se modifica la capa de origen.')
        form.addWidget(self.fill_missing,4+len(values),0,1,2)
        inputs.addWidget(box,1)
        storm=QGroupBox('Pluviograma de entrada');s=QVBoxLayout(storm)
        self.storm_mode=QComboBox();self.storm_mode.addItem('Sintético · Pluviograma Bloques','synthetic')
        self.storm_mode.addItem('Real/manual · copiar y pegar','manual')
        s.addWidget(self.storm_mode)
        self.storm_summary=QLabel();self.storm_summary.setWordWrap(True);s.addWidget(self.storm_summary)
        self.paste=QPlainTextEdit()
        self.paste.setPlaceholderText('Pegue desde Excel:\nfecha/hora FINAL [TAB] lluvia del intervalo (mm)\n19/12/2026 10:05\t3,2\n19/12/2026 10:10\t4,8\n\nO una columna de mm por intervalo de cómputo.')
        self.paste.setMaximumHeight(160);s.addWidget(self.paste)
        instructions=QLabel('Hora local fija. Cada fila es lluvia incremental; indique explícitamente los intervalos secos. Si hay fechas, se conserva su duración y se integra al paso de cómputo.')
        instructions.setWordWrap(True);s.addWidget(instructions)
        inputs.addWidget(storm,1)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(self.inputs)
        scroll.setMinimumHeight(190);scroll.setMaximumHeight(300)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.NoFrame)
        layout.addWidget(scroll)
        row=QHBoxLayout();self.run=QPushButton('Calcular hidrogramas')
        self.run.setStyleSheet('QPushButton {background:#13745f;color:white;font-weight:bold;padding:6px 12px;border-radius:4px;} QPushButton:disabled {background:#a9b5b4;}')
        self.cancel=QPushButton('Cancelar');self.cancel.setEnabled(False)
        self.export=QPushButton('Exportar CSV / GeoTIFF / GPKG');self.export.setEnabled(False)
        self.map_button=QPushButton('Cargar isocronas en QGIS');self.map_button.setEnabled(False)
        row.addWidget(self.run);row.addWidget(self.cancel);row.addStretch();row.addWidget(self.export);row.addWidget(self.map_button)
        layout.addLayout(row)
        self.progress=QProgressBar();self.progress.setRange(0,100);self.progress.hide();layout.addWidget(self.progress)
        self.status=QLabel('Seleccione una consulta de cuenca.');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.tabs=QTabWidget()
        self.plot=HydrographPlot();self.tabs.addTab(self.plot,'Hidrogramas')
        self.model=ResultModel(self);self.table=_table(self.model);self.tabs.addTab(self.table,'Series temporales')
        self.balance_model=ResultModel(self);self.balance_table=_table(self.balance_model)
        self.balance_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tabs.addTab(self.balance_table,'Balance y máximos')
        self.area_model=ResultModel(self);self.area_table=_table(self.area_model)
        self.time_area_plot=TimeAreaPlot()
        area_panel=QSplitter(Qt.Vertical);area_panel.addWidget(self.time_area_plot);area_panel.addWidget(self.area_table)
        area_panel.setStretchFactor(0,1);area_panel.setStretchFactor(1,1)
        self.tabs.addTab(area_panel,'Tiempo–área')
        layout.addWidget(self.tabs,1)
        foot=QHBoxLayout()
        text=QLabel('Escorrentía directa · Ia = P₀, S = 5P₀ · modelo de evento · R requiere calibración. No incluye caudal base.')
        text.setWordWrap(True);foot.addWidget(text,1)
        close=QPushButton('Cerrar');close.clicked.connect(self.reject);foot.addWidget(close);layout.addLayout(foot)
        self.run.clicked.connect(self.calculate);self.cancel.clicked.connect(self.cancel_task)
        self.export.clicked.connect(lambda:self.export_results(False))
        self.map_button.clicked.connect(self.load_isochrones)
        self.basin.currentIndexChanged.connect(self._select_basin)
        self.storm_mode.currentIndexChanged.connect(self._storm_mode_changed)
        for control in (self.tc,self.c):
            control.valueChanged.connect(self._update_storage)
        for control in (self.dt,self.iso):
            control.valueChanged.connect(self.invalidate)
        for control in (self.start,self.end):control.dateTimeChanged.connect(self.invalidate)
        for control in (self.clark,self.clark_d8,self.modclark,self.fill_missing):control.toggled.connect(self.invalidate)
        self.paste.textChanged.connect(self.invalidate)
        self.refresh_context()

    def open_saved_project(self,*_):
        if self._task is not None or self._disposed:return
        from .storage_layout import results_root
        path,_=QFileDialog.getOpenFileName(self,'Abrir proyecto HidroCAUMAX',str(results_root()),
            'Proyectos HidroCAUMAX (*.json *.hidrocuenca);;Consultas (*.json);;Cuenca completa (*.hidrocuenca)')
        if not path:return
        try:self.load_saved_project(path)
        except Exception as error:
            QMessageBox.warning(self,'Abrir proyecto',str(error))

    def load_saved_project(self,path):
        if self._task is not None or self._disposed:
            raise ValueError('Espere a que finalice el cálculo.')
        if Path(path).suffix.lower()=='.hidrocuenca':
            from .project_files import is_portable
            if not is_portable(path):
                raise ValueError('Este archivo contiene capas de mapa, no un proyecto de cálculo con cuenca.')
        saved=load_session(path,allow_manual=False)
        capture_saved(saved)  # Validate the new source before discarding a result.
        source=_SavedSource(str(path),saved)
        self._saved_source=source
        self.refresh_context(preferred=source)

    def refresh_context(self,*_,preferred=None):
        if self._task is not None:return
        old=self._dialogs[self.basin.currentIndex()] if 0<=self.basin.currentIndex()<len(self._dialogs) else None
        candidates=[]
        for d in self.provider():
            try:
                if d is not None and not sip.isdeleted(d) and not d._disposed and d.analysis is not None and d not in candidates:
                    candidates.append(d)
            except RuntimeError:continue
        self.open_project_button.setVisible(not candidates or self._saved_source is not None)
        if self._saved_source is not None:candidates.append(self._saved_source)
        self._dialogs=candidates
        self.basin.blockSignals(True);self.basin.clear()
        for d in candidates:
            a=d.analysis
            prefix=f'Proyecto · {Path(d.path).stem} · ' if isinstance(d,_SavedSource) else ''
            self.basin.addItem(prefix+f'{a.area_m2/1e6:.3f} km² · MDT {a.cell_width:g} m · X {a.outlet_x:.1f}, Y {a.outlet_y:.1f}')
        selected=preferred if preferred is not None else old
        if selected in candidates:self.basin.setCurrentIndex(candidates.index(selected))
        self.basin.blockSignals(False)
        self._select_basin()

    def _select_basin(self,*_):
        if self._task is not None:return
        self._context=None;self.invalidate()
        i=self.basin.currentIndex()
        if not 0<=i<len(self._dialogs):
            self.source_summary.setText('Abra un proyecto guardado o una consulta de cuenca en Análisis Cuenca y pulse Actualizar datos.')
            self.run.setEnabled(False);return
        try:c=_capture_source(self._dialogs[i])
        except (ValueError,RuntimeError,KeyError,AttributeError) as error:
            self.source_summary.setText(str(error));self.run.setEnabled(False);return
        self._updating=True;self._context=c
        self.tc.setValue(c.tc or 0.)
        self._update_storage()
        raster='Ráster disponible para ModClark' if c.po_path else 'Ráster P₀ no disponible'
        coverage='—' if c.po_coverage is None else _fmt(100*c.po_coverage,2)+' %'
        cn='—' if c.po_mean is None else _fmt(float(equivalent_cn(c.po_mean)),2)
        direction_note='' if c.directions else ' · D8 no disponible'
        self.source_summary.setText(f'A = {_fmt(c.area/1e6,3)} km² · P₀ inicial = {_fmt(c.po_mean)} mm · NC equivalente = {cn} · {c.po_label} · cobertura {coverage}.\n{raster}{direction_note}. {c.raster_note}')
        self.storm_summary.setText(c.storm_label)
        self.run.setEnabled(c.po_mean is not None)
        self.fill_missing.setChecked(False)
        self.modclark.setChecked(bool(c.po_path and c.directions))
        self.modclark.setEnabled(bool(c.po_path and c.directions))
        self.clark_d8.setEnabled(bool(c.directions))
        if not c.directions:self.clark_d8.setChecked(False)
        if c.storm_ends:
            self.storm_mode.setCurrentIndex(0)
            default=round(min(300,c.storm_ends[0],max(1,(c.tc or 1)*360)),0)
            self.dt.setValue(max(1,int(default)))
        else:self.storm_mode.setCurrentIndex(1)
        self._updating=False
        self._storm_mode_changed()
        self.suggest_end()
        if c.po_mean is None:self.status.setText('P₀ pendiente o no calculable. Calcule y guarde el P₀ en Análisis Cuenca, o actualice los datos.')
        elif not c.tc:self.status.setText('Tc no disponible: introduzca un Tc justificado antes de calcular.')
        else:self.status.setText('Revise C, fechas y paso de cómputo. R=C·Tc; C=0,50 por defecto es una hipótesis inicial.')

    def _storm_mode_changed(self,*_):
        manual=self.storm_mode.currentData()=='manual'
        self.paste.setEnabled(manual)
        self.storm_summary.setText('Lluvia incremental pegada por el usuario.' if manual else
                                   self._context.storm_label if self._context else 'Sin aguacero sintético disponible.')
        self.invalidate()

    def _storage_hours(self):
        return self.c.value()*self.tc.value()

    def _update_storage(self,*_):
        self.r.setValue(self._storage_hours())
        self.invalidate()

    def invalidate(self,*_):
        if self._updating or self._task is not None:return
        self._result=None;self._grid=None;self._folder=None
        self.export.setEnabled(False);self.map_button.setEnabled(False)
        self.plot.set_result(None);self.time_area_plot.set_result(None)
        for m in (self.model,self.balance_model,self.area_model):m.fill([],0,lambda *_:None)

    def storm_data(self):
        if self.storm_mode.currentData()=='synthetic':
            if not self._context or not self._context.storm_ends:
                raise ValueError('Calcule primero el aguacero de bloques y pulse Actualizar datos.')
            return self._context.storm_ends,self._context.storm_depths,self._context.storm_label
        ends,depths=parse_paste(self.paste.toPlainText(),_datetime(self.start),self.dt.value())
        return ends,depths,'Pluviograma real/manual · '+str(len(depths))+' intervalos'

    def suggest_end(self,*_):
        try:
            ends,_,_=self.storm_data()
            duration=ends[-1]+3600*(self.tc.value()+10*self._storage_hours())
            dt=self.dt.value()
            self.end.setDateTime(_qt_datetime(_datetime(self.start)+timedelta(seconds=math.ceil(duration/dt)*dt)))
        except (ValueError,OverflowError):pass

    def _busy(self,task,label):
        self._task=task
        self.inputs.setEnabled(False);self.basin.setEnabled(False);self.run.setEnabled(False);self.open_project_button.setEnabled(False)
        self.export.setEnabled(False);self.map_button.setEnabled(False)
        self.cancel.setEnabled(True);self.progress.setValue(0);self.progress.show()
        self.status.setText(label)
        task.progressChanged.connect(lambda value:self.progress.setValue(int(value)) if not self._disposed else None)
        if not QgsApplication.taskManager().addTask(task):
            self._task=None;self._ready();self.status.setText('No se pudo iniciar la tarea.')

    def _ready(self):
        self.inputs.setEnabled(True);self.basin.setEnabled(True);self.open_project_button.setEnabled(True)
        self.run.setEnabled(self._context is not None and self._context.po_mean is not None)
        self.cancel.setEnabled(False);self.progress.hide()
        self.export.setEnabled(self._result is not None)
        self.map_button.setEnabled(self._result is not None and self._grid is not None)

    def cancel_task(self,*_):
        if self._task is not None:self._task.cancel();self.status.setText('Cancelando…')

    def calculate(self,*_):
        if self._task is not None:return
        try:
            if not self._context:raise ValueError('Seleccione una consulta de cuenca.')
            c=_capture_source(self._dialogs[self.basin.currentIndex()])
            if (c.fingerprint!=self._context.fingerprint or c.po_mean!=self._context.po_mean
                    or c.po_path!=self._context.po_path or c.directions!=self._context.directions
                    or (self.storm_mode.currentData()=='synthetic' and
                        (c.storm_ends!=self._context.storm_ends or c.storm_depths!=self._context.storm_depths))):
                raise ValueError('La cuenca, P₀ o aguacero han cambiado. Pulse Actualizar datos.')
            if c.po_mean is None:raise ValueError('P₀ medio no disponible.')
            selected=[m for m,ch in (('clark',self.clark),('clark_d8',self.clark_d8),('modclark',self.modclark)) if ch.isChecked()]
            if not selected:raise ValueError('Seleccione un método.')
            if 'modclark' in selected and not c.po_path:raise ValueError('Falta el ráster P₀ de la consulta.')
            tc,r=self.tc.value(),self._storage_hours()
            if tc<=0 or r<=0:raise ValueError('Indique Tc y R positivos.')
            ends,depths,label=self.storm_data()
            event=Event(_datetime(self.start),_datetime(self.end),self.dt.value(),ends,depths)
            event.compute_rain()
            if event.step_seconds>7200*r:
                raise ValueError('Δt debe ser ≤ 2R. Reduzca el intervalo de cómputo.')
            self.invalidate()
            use_d8=bool(set(selected)&{'clark_d8','modclark'})
            fallback=c.po_mean if self.fill_missing.isChecked() else None
            def work(task):
                grid=None
                options={}
                if use_d8:
                    from .clark_spatial import read_travel_grid,read_po_grid
                    grid=read_travel_grid(c.directions,c.analysis,cancelled=task.isCanceled,progress=lambda v:task.setProgress(v*.35))
                    options.update(distances=grid.cells,cell_areas=grid.areas)
                    if 'modclark' in selected:
                        read_po_grid(grid,c.po_path,cancelled=task.isCanceled,fallback_po=fallback)
                        options['po_cells']=grid.po[grid.mask]
                result=solve(event,c.area,tc,r,c.po_mean,selected,**options,
                             cancelled=task.isCanceled,progress=lambda v:task.setProgress(45+v*.55))
                return result,grid,c,label
            def done(error,out=None):
                if self._disposed or sip.isdeleted(self) or self._task is not job:return
                self._task=None
                if error or out is None or job.isCanceled():
                    self.status.setText('Cálculo cancelado.' if job.isCanceled() else 'No se pudo calcular: '+str(error or 'sin resultado'))
                else:
                    self._result,self._grid,self._context,self._storm_label=out
                    self.render()
                self._ready()
            job=_Job('HidroCAUMAX · Hidrogramas Clark / ModClark',work,done)
            self._busy(job,'Preparando isocronas y calculando escorrentía directa…')
        except (ValueError,RuntimeError,TypeError,KeyError,OverflowError) as error:
            self.status.setText(str(error))

    def render(self):
        r=self._result
        self.plot.set_result(r);self.time_area_plot.set_result(r)
        event=r['event'];dt=event.step_seconds;methods=r['methods']
        columns=['Fin de intervalo','Lluvia (mm)']
        for method in methods:columns.extend([NAMES[method]+' · Pe (mm)',NAMES[method]+' · Q (m³/s)'])
        data=list(methods.values())
        def cell(i,j):
            if j==0:return (event.start+timedelta(seconds=(i+1)*dt)).strftime('%d/%m/%Y %H:%M:%S')
            if j==1:return float(r['rain'][i])
            m,idx=divmod(j-2,2)
            return float(data[m]['excess_mm' if idx==0 else 'q'][i])
        self.model.fill(columns,len(r['rain']),cell)
        rows=[]
        for m,v in methods.items():
            peak=v['peak_seconds']
            rows.append((NAMES[m],v['po_mean_mm'],float(v['excess_mm'].sum()),v['peak_m3s'],
                         (event.start+timedelta(seconds=peak)).strftime('%d/%m %H:%M:%S') if peak is not None else '—',
                         v['generated_m3'],v['volume_m3'],v['storage_m3']+v['transit_m3'],v['error_m3']))
        self.balance_model.fill(['Método','P₀ (mm)','Pe (mm)','Qp (m³/s)','Fecha Qp','Generado (m³)','Salida (m³)','Pendiente (m³)','Error (m³)'],len(rows),lambda i,j:rows[i][j])
        hrows=[]
        for method,value in methods.items():
            a=0.
            for i,f in enumerate(value['time_area']):
                a+=f;hrows.append((NAMES[method],i*dt/3600,float(f*r['area_m2']/1e6),float(a*100)))
        self.area_model.fill(['Método','Retardo (h)','Área parcial (km²)','Área acumulada (%)'],len(hrows),lambda i,j:hrows[i][j])
        summary=' · '.join(f'{NAMES[m]} Qp={_fmt(v["peak_m3s"])} m³/s' for m,v in methods.items())
        warnings=[]
        if any(v['generated_m3']>0 and (v['storage_m3']+v['transit_m3'])/v['generated_m3']>.005 for v in methods.values()):
            warnings.append('Recesión incompleta: queda volumen en almacenamiento/tránsito. Amplíe la fecha final.')
        if dt>r['tc_h']*360: warnings.append('Paso > Tc/10: compruebe sensibilidad temporal.')
        if self._grid is not None and self._grid.po_sampling:warnings.append(self._grid.po_sampling+'.')
        if self._context.po_coverage is not None and self._context.po_coverage<.999:warnings.append('El P₀ medio procede de cobertura parcial.')
        self.status.setText(f"Lluvia {_fmt(float(r['rain'].sum()))} mm · {summary}." + ('\n'+' '.join(warnings) if warnings else ' · Balance de masas comprobado.'))
        self.tabs.setCurrentIndex(0)

    def export_results(self,load=False):
        if self._result is None or self._task is not None:return
        from .storage_layout import results_directory
        try:default=str(results_directory('Hidrogramas',create=True))
        except (ValueError,OSError):default=''
        parent=QFileDialog.getExistingDirectory(self,'Carpeta de resultados de hidrogramas',default)
        if not parent:return
        r,c,g,label,count=self._result,self._context,self._grid,self._storm_label,self.iso.value()
        def work(task):
            return export_run(parent,r,c,g,label,count,cancelled=task.isCanceled)
        def done(error,out=None):
            if self._disposed or sip.isdeleted(self) or self._task is not job:return
            self._task=None;self._ready()
            if error or out is None or job.isCanceled():
                self.status.setText('Exportación cancelada o fallida: '+str(error or ''))
                return
            self._folder=Path(out)
            self.plot.grab().save(str(self._folder/'hidrogramas.png'))
            self.status.setText('Resultados guardados en '+str(out))
            if load:self._load_map()
        job=_Job('HidroCAUMAX · Exportar hidrogramas e isocronas',work,done)
        self._busy(job,'Exportando series, balances e isocronas…')

    def load_isochrones(self,*_):
        if self._grid is None:return
        if self._folder and (self._folder/'isocronas.gpkg').is_file():self._load_map()
        else:self.export_results(True)

    def _load_map(self):
        from qgis.core import QgsFillSymbol,QgsRendererCategory,QgsCategorizedSymbolRenderer
        project=QgsProject.instance()
        vector=QgsVectorLayer(str(self._folder/'isocronas.gpkg')+'|layername=isocronas','HidroCAUMAX · Isocronas Clark-ModClark','ogr')
        if not vector.isValid():
            self.status.setText('No se pudo abrir la capa de isocronas.');return
        n=self.iso.value()
        categories=[]
        for i in range(1,n+1):
            hue=(.61-(i-1)/max(1,n-1)*.58)
            color=QColor.fromHsvF(hue,.7,.87)
            sym=QgsFillSymbol.createSimple({'color':color.name(),'outline_color':color.name(),'outline_width':'0.08'})
            tc=self._result['tc_h']
            categories.append(QgsRendererCategory(i,sym,f'{(i-1)*tc/n:.2f} – {i*tc/n:.2f} h'))
        vector.setRenderer(QgsCategorizedSymbolRenderer('clase',categories))
        root=project.layerTreeRoot()
        group=root.findGroup('HidroCAUMAX · Hidrogramas') or root.insertGroup(0,'HidroCAUMAX · Hidrogramas')
        for layer,visible in ((vector,True),(QgsRasterLayer(str(self._folder/'tiempo_viaje_h.tif'),'HidroCAUMAX · Tiempo de viaje (h)'),False)):
            if not layer.isValid():continue
            layer.setCustomProperty('HidroCAUMAX/clark_modclark',True)
            from .layer_order import EXPORT_OWNER_PROPERTY
            layer.setCustomProperty(EXPORT_OWNER_PROPERTY,'HidroCAUMAX')
            project.addMapLayer(layer,False)
            node=group.insertLayer(0,layer);node.setExpanded(False);node.setItemVisibilityChecked(visible)
        self.status.setText('Isocronas cargadas en QGIS. Las capas y archivos son independientes del análisis de origen.')

    def dispose(self):
        self._disposed=True
        if self._task is not None:
            self._task.cancel();self._task=None
        self.provider=lambda:()
        self._dialogs.clear();self._saved_source=None

    def closeEvent(self,event):
        self.dispose();super().closeEvent(event)
