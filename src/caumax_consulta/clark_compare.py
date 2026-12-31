"""Compare exactly two exported hydrographs, by elapsed time from event start."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal,ROUND_HALF_UP
import csv,math
from pathlib import Path
import numpy as np
from qgis.PyQt.QtCore import Qt,QPointF,QRectF,pyqtSignal
from qgis.PyQt.QtGui import QPainter,QPainterPath,QPen,QColor
from qgis.PyQt.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QFileDialog,
    QInputDialog,QMessageBox,QTableWidget,QTableWidgetItem,QHeaderView,QSpinBox,QStyle,QToolTip)
from itertools import zip_longest
from .chart_export import ChartContextMenu
from .chart_workbook import Chart, Series
from .clark_engine import MAX_STEPS
from .clark_output import NAMES as CURRENT_NAMES

# Older exported files had a uniform reservoir K. Retain their original identity.
NAMES={**CURRENT_NAMES,'modclark':'ModClark (K uniforme)'}
COLORS = ('145EAA', '307DC3')


@dataclass
class SavedHydrograph:
    name:str
    path:str
    start:datetime
    step:float
    discharge:np.ndarray

    @property
    def times(self):return np.arange(len(self.discharge),dtype=float)*self.step


def _number(text):
    v=float(str(text).strip().replace(',','.'))
    if not math.isfinite(v) or v<0:raise ValueError('Caudal negativo o no finito.')
    return v


def read_hydrographs(path):
    """Read the exact documented HidroCAUMAX CSV; no resampling or interpolation."""
    with open(path,encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream,delimiter=';')
        columns=[m for m in NAMES if m+'_caudal_m3s' in (reader.fieldnames or ())]
        if not columns or not {'inicio_intervalo','fin_intervalo'}<=set(reader.fieldnames or ()):
            raise ValueError('Seleccione un archivo hidrogramas.csv exportado por HidroCAUMAX.')
        data={m:[] for m in columns};start=previous=step=None
        for n,row in enumerate(reader):
            if n>=MAX_STEPS:raise ValueError('El hidrograma supera el máximo de intervalos.')
            a=datetime.fromisoformat(row['inicio_intervalo']);b=datetime.fromisoformat(row['fin_intervalo'])
            if a.tzinfo or b.tzinfo:raise ValueError('Use horas locales sin huso horario.')
            dt=(b-a).total_seconds()
            if n==0:start=a;step=dt
            if dt<=0 or not math.isclose(dt,step,abs_tol=.001) or (previous is not None and a!=previous):
                raise ValueError('Los intervalos deben ser regulares, consecutivos y positivos.')
            previous=b
            for m in columns:data[m].append(_number(row[m+'_caudal_m3s']))
    if start is None:raise ValueError('El archivo no contiene intervalos.')
    return {m:SavedHydrograph(NAMES[m],str(path),start,step,np.asarray(v,dtype=float)) for m,v in data.items()}


def _fmt(v,n=3):return f'{v:.{n}f}'.replace('.',',')
def _fmt_compact(v,n=2):
    rounded=Decimal(str(float(v))).quantize(Decimal(1).scaleb(-n),rounding=ROUND_HALF_UP)
    text=format(rounded,'f').replace('.',',')
    return text.rstrip('0').rstrip(',') if ',' in text else text
def _axis_fmt(v):return _fmt_compact(v,1)
def _nice_step(target):
    if not math.isfinite(target) or target<=0:return 1.
    exponent=10.**math.floor(math.log10(target))
    scaled=target/exponent
    nice=next((v for v in (1.,1.5,2.,2.5,3.,4.,5.,6.,7.5,10.) if v>=scaled),10.)
    return nice*exponent
def _axis_ticks(maximum):
    step=_nice_step(maximum/7.)
    count=max(1,math.ceil(maximum/step))
    return [i*step for i in range(count+1)]


class ComparePlot(QWidget):
    rowHovered=pyqtSignal(int)
    def __init__(self,parent=None):
        super().__init__(parent);self.series=[];self.axis=[];self.selected=-1;self.minutes=30
        self.setMouseTracking(True);self.setMinimumHeight(190)
        self.chart_menu = ChartContextMenu(self, 'Comparación de hidrogramas',
                                           dataset=self._export_dataset, available=lambda: bool(self.series))

    def _export_dataset(self):
        x_title, y_title = 'Tiempo (h)', 'Caudal (m³/s)'
        all_columns, headers, series = [], [], []
        for i, graph in enumerate(self.series):
            name = f'{i + 1} · {graph.name}'
            headers.extend((f'{name} · {x_title}', f'{name} · {y_title}'))
            all_columns.extend((np.concatenate(([0.], graph.times / 3600)),
                                np.concatenate(([0.], graph.discharge))))
            series.append(Series(name, 2 * i, 2 * i + 1, COLORS[i]))
        if not series:
            return None
        return tuple(headers), tuple(zip_longest(*all_columns)), (
            Chart('Comparación de hidrogramas', x_title, y_title, tuple(series)),)

    def set_series(self,series,axis):
        self.series=series;self.axis=axis;self.selected=-1;self.update()

    def set_row(self,row):
        if self.selected!=row:self.selected=row;self.update()

    def set_minutes(self,v):self.minutes=v;self.update()
    def _rect(self):return QRectF(76,35,max(1,self.width()-100),max(1,self.height()-74))

    def mouseMoveEvent(self,event):
        if not self.series or not len(self.axis):return
        r=self._rect()
        if not r.contains(QPointF(event.pos())):
            self.setToolTip('')
            return
        maximum=max(len(s.discharge)*s.step for s in self.series)
        t=(event.pos().x()-r.left())/r.width()*maximum
        i=min(len(self.axis)-1,int(np.searchsorted(self.axis,t)))
        if i and abs(self.axis[i-1]-t)<abs(self.axis[i]-t):i-=1
        self.set_row(i);self.rowHovered.emit(i)
        lines=[f'Tiempo transcurrido: {_fmt(self.axis[i]/3600,3)} h']
        for s in self.series:
            j=int(round(self.axis[i]/s.step))
            if 0<=j<len(s.discharge) and math.isclose(j*s.step,self.axis[i],abs_tol=.001):
                lines.append(f'{s.name}: {_fmt_compact(s.discharge[j])} m³/s')
        self.setToolTip('\n'.join(lines))

    def mousePressEvent(self,event):
        self.mouseMoveEvent(event)
        if self.series and self.toolTip() and event.button()==Qt.LeftButton:
            QToolTip.showText(event.globalPos(),self.toolTip(),self)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.fillRect(self.rect(),QColor('white'))
        if not self.series:
            p.drawText(self.rect(),Qt.AlignCenter,'Cargue uno o dos hidrogramas.csv guardados.');return
        r=self._rect();seconds=max(len(s.discharge)*s.step for s in self.series)
        ymax=max(.01,max(float(s.discharge.max()) for s in self.series))
        ticks=_axis_ticks(ymax);ytop=max(ymax,ticks[-1])
        for value in ticks:
            y=r.bottom()-r.height()*value/ytop
            p.setPen(QPen(QColor('#e1e9ed'),1));p.drawLine(QPointF(r.left(),y),QPointF(r.right(),y))
            p.setPen(QColor('#344e61'));p.drawText(QRectF(18,y-9,50,18),Qt.AlignRight|Qt.AlignVCenter,_axis_fmt(value))
        p.save();p.translate(10,r.center().y());p.rotate(-90)
        p.setPen(QColor('#344e61'))
        p.drawText(QRectF(-r.height()/2,-9,r.height(),18),Qt.AlignCenter,'Caudal (m³/s)')
        p.restore()
        n=max(1,math.ceil(seconds/(60*self.minutes)))
        stride=max(1,math.ceil(n*62/r.width()))
        for i in range(0,n+1,stride):
            t=i*self.minutes*60
            if t>seconds:break
            x=r.left()+r.width()*t/seconds
            p.setPen(QPen(QColor('#e1e9ed'),1));p.drawLine(QPointF(x,r.top()),QPointF(x,r.bottom()))
            p.setPen(QColor('#344e61'));p.drawText(QRectF(x-24,r.bottom()+2,48,18),Qt.AlignCenter,_fmt(t/3600,2))
        legend_x=r.left()
        for k,s in enumerate(self.series):
            color=QColor('#'+COLORS[k]);style=Qt.SolidLine if k==0 else Qt.DashLine
            path=QPainterPath(QPointF(r.left(),r.bottom()))
            for t,q in zip(s.times,s.discharge):
                pt=QPointF(r.left()+r.width()*t/seconds,r.bottom()-r.height()*q/ytop)
                path.lineTo(pt)
            p.setPen(QPen(color,2.2,style));p.drawPath(path)
            p.drawLine(QPointF(legend_x,24),QPointF(legend_x+15,24))
            p.setPen(QColor('#344e61'));p.drawText(QPointF(legend_x+19,28),f'{k+1} · {s.name}')
            legend_x+=p.fontMetrics().horizontalAdvance(s.name)+45
        if 0<=self.selected<len(self.axis):
            x=r.left()+r.width()*self.axis[self.selected]/seconds
            p.setPen(QPen(QColor('#455565'),1,Qt.DashLine));p.drawLine(QPointF(x,r.top()),QPointF(x,r.bottom()))
        p.setPen(QColor('#344e61'));p.drawText(QRectF(r.left(),r.bottom()+20,r.width(),17),Qt.AlignCenter,'Tiempo desde el inicio de cada episodio (h)')


class ComparisonPanel(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);self.slots=[None,None]
        layout=QVBoxLayout(self);bar=QHBoxLayout()
        for i in range(2):
            b=QPushButton(f'Cargar hidrograma {i+1}');b.setIcon(self.style().standardIcon(QStyle.SP_DirOpenIcon));b.clicked.connect(lambda _,k=i:self.open_file(k));bar.addWidget(b)
        bar.addWidget(QLabel('Eje temporal:'))
        self.step=QSpinBox();self.step.setRange(1,1440);self.step.setValue(30);self.step.setSuffix(' min');bar.addWidget(self.step)
        clear=QPushButton('Vaciar');clear.setIcon(self.style().standardIcon(QStyle.SP_TrashIcon));clear.clicked.connect(self.clear);bar.addWidget(clear);bar.addStretch();layout.addLayout(bar)
        self.message=QLabel('Comparación por horas transcurridas. No se interpolan caudales ni se cambian las fechas originales.')
        self.message.setWordWrap(True);layout.addWidget(self.message)
        self.plot=ComparePlot();layout.addWidget(self.plot,2);self.step.valueChanged.connect(self.plot.set_minutes)
        self.table=QTableWidget(0,3);self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setHorizontalHeaderLabels(['Tiempo (h)','Caudal 1 (m³/s)','Caudal 2 (m³/s)'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setDefaultSectionSize(105)
        self.table.horizontalHeader().setMinimumSectionSize(75)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.verticalHeader().setDefaultSectionSize(self.table.fontMetrics().height()+4)
        layout.addWidget(self.table,1)
        self.plot.rowHovered.connect(self.select_row)
        self.table.currentCellChanged.connect(lambda row,*_:self.plot.set_row(row))

    def open_file(self,slot):
        path,_=QFileDialog.getOpenFileName(self,'Cargar hidrograma guardado','','Hidrogramas HidroCAUMAX (*.csv)')
        if not path:return
        try:
            candidates=read_hydrographs(path);keys=list(candidates)
            if len(keys)>1:
                name,ok=QInputDialog.getItem(self,'Método de cálculo','Hidrograma:',[NAMES[k] for k in keys],0,False)
                if not ok:return
                key=next(k for k in keys if NAMES[k]==name)
            else:key=keys[0]
            self.slots[slot]=candidates[key];self.refresh()
        except (OSError,ValueError,TypeError,KeyError) as error:QMessageBox.warning(self,'Comparación de hidrogramas',str(error))

    def clear(self,*_):self.slots=[None,None];self.refresh()

    def select_row(self,row):
        if 0<=row<self.table.rowCount():
            self.table.setCurrentCell(row,0);self.table.scrollToItem(self.table.item(row,0))

    def refresh(self):
        series=[s for s in self.slots if s is not None]
        axis=np.unique(np.concatenate([s.times for s in series])) if series else np.array([])
        self.plot.set_series(series,axis)
        self.table.clearContents();self.table.setRowCount(len(axis))
        for i,t in enumerate(axis):
            self.table.setItem(i,0,QTableWidgetItem(_fmt_compact(t/3600,4)))
            for k,s in enumerate(self.slots):
                if s is None:continue
                j=int(round(t/s.step))
                if 0<=j<len(s.discharge) and math.isclose(j*s.step,t,abs_tol=.001):
                    self.table.setItem(i,k+1,QTableWidgetItem(_fmt_compact(s.discharge[j],2)))
        for col,width in enumerate((105,112,112)):self.table.setColumnWidth(col,width)
        info=[f'{i+1} · {s.name} ({s.start:%d/%m/%Y %H:%M}; Δt={s.step:g} s) · {Path(s.path).parent.name}'
              for i,s in enumerate(self.slots) if s is not None]
        self.message.setText(' | '.join(info) if info else 'Cargue dos hidrogramas. Comparación por tiempo transcurrido, sin interpolación.')
