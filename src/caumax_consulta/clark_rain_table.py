"""Spreadsheet-like rainfall entry; timestamps denote the END of each interval."""
from datetime import timedelta
import re
from qgis.PyQt.QtCore import Qt,pyqtSignal
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt.QtWidgets import QApplication,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView
from .clark_engine import MAX_STEPS


def decimal(value, digits=3):
    return f'{value:.{digits}f}'.replace('.',',')


class RainTable(QTableWidget):
    changed=pyqtSignal()
    def __init__(self,parent=None):
        super().__init__(20,2,parent)
        self.setHorizontalHeaderLabels(['Fecha/hora final','Lluvia del intervalo (mm)'])
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height()+7)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.setMinimumHeight(155)
        self._manual=True
        self._manual_rows=[]
        self.itemChanged.connect(lambda *_:self.changed.emit())

    def _value(self,r,c):
        item=self.item(r,c)
        return item.text().strip() if item is not None else ''

    def _rows(self):
        return [(self._value(r,0),self._value(r,1)) for r in range(self.rowCount())]

    def _fill(self,rows,count):
        self.blockSignals(True)
        try:
            self.clearContents();self.setRowCount(count)
            for i,row in enumerate(rows):
                for j,value in enumerate(row):
                    if value:
                        item=QTableWidgetItem(value)
                        if j==1:item.setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
                        self.setItem(i,j,item)
        finally:self.blockSignals(False)

    def set_manual(self,manual,ends=(),depths=(),start=None):
        if self._manual:self._manual_rows=self._rows()
        self._manual=manual
        if manual:
            self._fill(self._manual_rows,max(20,len(self._manual_rows)))
        else:
            rows=[((start+timedelta(seconds=t)).strftime('%d/%m/%Y %H:%M:%S'),
                   decimal(v,6).rstrip('0').rstrip(',')) for t,v in zip(ends,depths)]
            self._fill(rows,len(rows))
        self.setEditTriggers(QAbstractItemView.AllEditTriggers if manual else QAbstractItemView.NoEditTriggers)

    def add_rows(self):
        if self._manual:self.setRowCount(min(MAX_STEPS,self.rowCount()+20))

    def clear_rain(self):
        if self._manual:
            self._fill([],20);self._manual_rows=[];self.changed.emit()

    def text_for_parse(self):
        rows=[(d,r) for d,r in self._rows() if d or r]
        if not rows:return ''
        # A blank date means an interval of the chosen computation step.
        # Mixed dated/undated rows are rejected by the parser, not guessed.
        if any(d for d,_ in rows):
            if any(not d or not r for d,r in rows):
                raise ValueError('Complete la fecha y la lluvia de cada fila o deje todas las fechas vacías.')
            return '\n'.join(d+'\t'+r for d,r in rows)
        return '\n'.join(r for _,r in rows)

    def paste_text(self,text):
        if not self._manual:return
        rows=[]
        for line in text.splitlines():
            if not line.strip():continue
            parts=[p.strip() for p in re.split(r'\t|;',line)]
            if not rows and parts[-1].casefold() in ('mm','lluvia','precipitación','precipitacion','lluvia (mm)','lluvia del intervalo (mm)','precipitación (mm)'):continue
            if len(parts)==3:parts=[' '.join(parts[:2]),parts[2]]
            if len(parts)==1:parts=['',parts[0]]
            if len(parts)!=2:raise ValueError('Pegue una columna de lluvia o dos: fecha/hora y lluvia.')
            rows.append(parts)
        start=max(0,self.currentRow())
        if start+len(rows)>MAX_STEPS:raise ValueError('Demasiadas filas de lluvia.')
        self.blockSignals(True)
        try:
            self.setRowCount(max(self.rowCount(),start+len(rows)))
            for i,row in enumerate(rows,start):
                for j,value in enumerate(row):
                    self.setItem(i,j,QTableWidgetItem(value))
        finally:self.blockSignals(False)
        self.changed.emit()

    def keyPressEvent(self,event):
        if event.matches(QKeySequence.Copy):
            indexes=self.selectedIndexes()
            if indexes:
                r0,r1=min(i.row() for i in indexes),max(i.row() for i in indexes)
                c0,c1=min(i.column() for i in indexes),max(i.column() for i in indexes)
                QApplication.clipboard().setText('\n'.join('\t'.join(self._value(r,c)
                    for c in range(c0,c1+1)) for r in range(r0,r1+1)))
            return
        if self._manual and event.matches(QKeySequence.Paste):
            try:self.paste_text(QApplication.clipboard().text())
            except ValueError as error:
                from qgis.PyQt.QtWidgets import QMessageBox
                QMessageBox.warning(self,'Pluviograma',str(error))
            return
        if self._manual and event.key() in (Qt.Key_Delete,Qt.Key_Backspace):
            for i in self.selectedIndexes():self.setItem(i.row(),i.column(),QTableWidgetItem(''))
            return
        super().keyPressEvent(event)

from qgis.PyQt.QtCore import QRectF,QPointF
from qgis.PyQt.QtGui import QPainter,QColor,QPen
from qgis.PyQt.QtWidgets import QWidget
import numpy as np


class RainPreview(QWidget):
    """Incremental depths plotted on their actual time intervals."""
    rowHovered=pyqtSignal(int)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.ends=();self.depths=();self.selected=-1
        self.setMinimumHeight(78);self.setMaximumHeight(95);self.setMouseTracking(True)

    def set_rain(self,ends,depths):
        self.ends=tuple(ends);self.depths=tuple(depths);self.selected=-1;self.update()

    def set_row(self,row):
        if self.selected!=row:self.selected=row;self.update()

    def mouseMoveEvent(self,event):
        if not self.ends:return
        x=event.pos().x()
        if 35<=x<=self.width()-12:
            t=(x-35)/max(1,self.width()-47)*self.ends[-1]
            row=min(len(self.ends)-1,int(np.searchsorted(self.ends,t)))
            self.set_row(row);self.rowHovered.emit(row)
            self.setToolTip(f'Intervalo {row+1} · {decimal(self.depths[row],3)} mm · fin {decimal(self.ends[row]/3600,2)} h')

    def mousePressEvent(self,event):self.mouseMoveEvent(event)

    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor('#ffffff'))
        p.setPen(QColor('#375465'))
        if not self.ends:
            p.drawText(self.rect(),Qt.AlignCenter,'Introduzca un pluviograma para ver su distribución.');return
        rec=QRectF(35,12,max(1,self.width()-47),max(1,self.height()-30))
        m=max(.01,max(self.depths));last=0.
        p.drawText(2,12,decimal(m,1))
        p.drawText(4,int(rec.bottom()),'0')
        p.setPen(QPen(QColor('#dce6eb'),1));p.drawRect(rec)
        for i,(end,depth) in enumerate(zip(self.ends,self.depths)):
            x=rec.left()+rec.width()*last/self.ends[-1];w=rec.width()*(end-last)/self.ends[-1]
            h=rec.height()*depth/m;p.fillRect(QRectF(x,rec.bottom()-h,max(1,w-1),h),QColor('#1e66a3' if i==self.selected else '#83b9dc'))
            last=end
        p.setPen(QColor('#375465'))
        p.drawText(QRectF(rec.left(),rec.bottom()+2,rec.width(),16),Qt.AlignRight,decimal(self.ends[-1]/3600,2)+' h')
