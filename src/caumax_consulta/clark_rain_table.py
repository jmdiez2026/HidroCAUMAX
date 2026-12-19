"""Spreadsheet-like rainfall entry; timestamps denote the END of each interval."""
from datetime import timedelta
import re
from qgis.PyQt.QtCore import Qt,pyqtSignal
from qgis.PyQt.QtGui import QKeySequence,QColor
from qgis.PyQt.QtWidgets import QApplication,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QStyledItemDelegate
from .clark_engine import MAX_STEPS,_number


def decimal(value, digits=3):
    return f'{value:.{digits}f}'.replace('.',',')


class RainDepthDelegate(QStyledItemDelegate):
    """Format the displayed depth, preserving the exact editable input."""
    def displayText(self,value,locale):
        try:return decimal(_number(str(value)),2)
        except (ValueError,TypeError):return super().displayText(value,locale)


class RainTable(QTableWidget):
    changed=pyqtSignal()
    def __init__(self,parent=None):
        super().__init__(0,2,parent)
        self.setHorizontalHeaderLabels(['Fecha/hora final','Precipitación (mm)'])
        self.setItemDelegateForColumn(1,RainDepthDelegate(self))
        self.horizontalHeaderItem(1).setToolTip('Precipitación del intervalo en mm. Se muestran dos decimales sin redondear los datos del cálculo.')
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height()+7)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.setMinimumHeight(155)
        self._manual=True
        self._manual_rows=[]
        self._start=None
        self._fill([],20)
        self.itemChanged.connect(lambda *_:self.changed.emit())

    def _value(self,r,c):
        item=self.item(r,c)
        return item.text().strip() if item is not None else ''

    def _rows(self):
        # Row zero is only the time origin, never an interval or a pasted value.
        return [(self._value(r,0),self._value(r,1)) for r in range(1,self.rowCount())]

    def interval_rows(self):
        """Map compact parsed intervals back to their physical table rows."""
        return tuple(r for r in range(1,self.rowCount()) if self._value(r,0) or self._value(r,1))

    def _set_input_count(self,count):
        self.setRowCount(count+1)
        for row in range(self.rowCount()):
            if self.verticalHeaderItem(row) is None:
                self.setVerticalHeaderItem(row,QTableWidgetItem(str(row)))

    def _write_start(self):
        stamp=self._start.strftime('%d/%m/%Y %H:%M:%S') if self._start else ''
        for col,value in enumerate((stamp,'')):
            item=QTableWidgetItem(value)
            item.setBackground(QColor('#e3e3e3'))
            item.setForeground(QColor('#626262'))
            item.setFlags(Qt.ItemIsEnabled)
            item.setToolTip('Inicio del episodio. No representa un intervalo ni aporta precipitación.')
            self.setItem(0,col,item)

    def set_start(self,start):
        if start==self._start:return
        self._start=start
        blocked=self.blockSignals(True)
        try:self._write_start()
        finally:self.blockSignals(blocked)

    def _fill(self,rows,count):
        blocked=self.blockSignals(True)
        try:
            self.clearContents();self._set_input_count(count);self._write_start()
            for i,row in enumerate(rows,1):
                for j,value in enumerate(row):
                    if value:
                        item=QTableWidgetItem(value)
                        if j==1:item.setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
                        self.setItem(i,j,item)
        finally:self.blockSignals(blocked)

    def set_manual(self,manual,ends=(),depths=(),start=None):
        was_manual=self._manual
        if was_manual:self._manual_rows=self._rows()
        self._manual=manual;self._start=start
        if manual:
            self._fill(self._manual_rows,max(20,len(self._manual_rows)))
        else:
            rows=[((start+timedelta(seconds=t)).strftime('%d/%m/%Y %H:%M:%S'),
                   decimal(v,6).rstrip('0').rstrip(',')) for t,v in zip(ends,depths)]
            self._fill(rows,len(rows))
        self.setEditTriggers(QAbstractItemView.AllEditTriggers if manual else QAbstractItemView.NoEditTriggers)
        if manual and (not was_manual or self.currentRow()<1):self.setCurrentCell(1,0)

    def add_rows(self):
        if self._manual:self._set_input_count(min(MAX_STEPS,self.rowCount()-1+20))

    def clear_rain(self):
        if self._manual:
            self._fill([],20);self._manual_rows=[];self.setCurrentCell(1,0);self.changed.emit()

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
        start=max(1,self.currentRow())
        if start-1+len(rows)>MAX_STEPS:raise ValueError('Demasiadas filas de lluvia.')
        self.blockSignals(True)
        try:
            self._set_input_count(max(self.rowCount()-1,start-1+len(rows)))
            for i,row in enumerate(rows,start):
                for j,value in enumerate(row):
                    item=QTableWidgetItem(value)
                    if j==1:item.setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
                    self.setItem(i,j,item)
        finally:self.blockSignals(False)
        self.changed.emit()

    def keyPressEvent(self,event):
        if event.matches(QKeySequence.Copy):
            indexes=self.selectedIndexes()
            if indexes:
                r0,r1=max(1,min(i.row() for i in indexes)),max(i.row() for i in indexes)
                if r0>r1:return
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
            for i in self.selectedIndexes():
                if i.row()>0:self.setItem(i.row(),i.column(),QTableWidgetItem(''))
            return
        super().keyPressEvent(event)

from qgis.PyQt.QtCore import QRectF,QPointF
from qgis.PyQt.QtGui import QPainter,QPen,QPainterPath
from qgis.PyQt.QtWidgets import QWidget
import numpy as np


class RainPreview(QWidget):
    """Incremental depths on actual intervals; optional cumulative rainfall."""
    rowHovered=pyqtSignal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.ends=();self.depths=();self.cumulative=();self.selected=-1
        self.show_cumulative=False
        self.setMinimumHeight(3*78);self.setMaximumHeight(3*95)
        self.setMouseTracking(True)

    def set_rain(self,ends,depths):
        self.ends=tuple(ends);self.depths=tuple(depths)
        self.cumulative=tuple(float(v) for v in np.cumsum(self.depths,dtype=float))
        self.selected=-1;self.setToolTip('');self.update()

    def set_cumulative(self,show):
        self.show_cumulative=bool(show)
        self.setToolTip('');self.update()

    def set_row(self,row):
        if self.selected!=row:self.selected=row;self.update()

    def _plot_rect(self):
        # The orange curve receives a separate right scale in millimetres.
        # Use this same rectangle for painting and mouse-based row selection.
        left=44
        right=54 if self.show_cumulative else 12
        return QRectF(left,27,max(1,self.width()-left-right),max(1,self.height()-54))

    def mouseMoveEvent(self,event):
        if not self.ends:return
        rec=self._plot_rect()
        x=event.pos().x()
        if rec.left()<=x<=rec.right():
            t=(x-rec.left())/rec.width()*self.ends[-1]
            row=min(len(self.ends)-1,int(np.searchsorted(self.ends,t)))
            self.set_row(row);self.rowHovered.emit(row)
            info=f'Intervalo {row+1} · {decimal(self.depths[row],3)} mm · fin {decimal(self.ends[row]/3600,2)} h'
            if self.show_cumulative:
                info+=f' · acumulado al final: {decimal(self.cumulative[row],3)} mm'
            self.setToolTip(info)

    def mousePressEvent(self,event):self.mouseMoveEvent(event)

    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor('#ffffff'))
        p.setRenderHint(QPainter.Antialiasing,True)
        p.setPen(QColor('#375465'))
        if not self.ends:
            p.drawText(self.rect(),Qt.AlignCenter,'Introduzca un pluviograma para ver su distribución.');return
        rec=self._plot_rect()
        maximum=max(.1,max(self.depths));total=max(.1,self.cumulative[-1])
        left_digits=2 if maximum<1. else 1
        right_digits=2 if total<1. else 1
        p.setPen(QColor('#286996'))
        p.drawText(QRectF(3,2,self.width()-6,22),Qt.AlignLeft|Qt.AlignVCenter,'Lluvia (mm/intervalo)')
        if self.show_cumulative:
            p.setPen(QColor('#a55a17'))
            p.drawText(QRectF(3,2,self.width()-6,22),Qt.AlignRight|Qt.AlignVCenter,'Acumulada (mm)')
        for i in range(5):
            f=i/4
            y=rec.bottom()-rec.height()*f
            p.setPen(QPen(QColor('#e2e9ed'),1))
            p.drawLine(QPointF(rec.left(),y),QPointF(rec.right(),y))
            p.setPen(QColor('#375465'))
            p.drawText(QRectF(0,y-8,rec.left()-5,16),Qt.AlignRight|Qt.AlignVCenter,decimal(maximum*f,left_digits))
            if self.show_cumulative:
                p.setPen(QColor('#a55a17'))
                p.drawText(QRectF(rec.right()+5,y-8,self.width()-rec.right()-7,16),
                           Qt.AlignLeft|Qt.AlignVCenter,decimal(total*f,right_digits))
        p.setPen(QPen(QColor('#dce6eb'),1));p.drawRect(rec)
        last=0.
        for i,(end,depth) in enumerate(zip(self.ends,self.depths)):
            x=rec.left()+rec.width()*last/self.ends[-1]
            w=rec.width()*(end-last)/self.ends[-1]
            h=rec.height()*depth/maximum
            p.fillRect(QRectF(x,rec.bottom()-h,max(1,w-1),h),QColor('#1e66a3' if i==self.selected else '#83b9dc'))
            last=end
        if self.show_cumulative:
            # Zero at storm start; interpolate linearly inside each interval,
            # consistent with the uniform intensity represented by each block.
            line=QPainterPath(QPointF(rec.left(),rec.bottom()))
            for end,amount in zip(self.ends,self.cumulative):
                line.lineTo(rec.left()+rec.width()*end/self.ends[-1],rec.bottom()-rec.height()*amount/total)
            orange=QColor('#b96515')
            p.setPen(QPen(orange,2.3));p.drawPath(line)
            if 0<=self.selected<len(self.ends):
                x=rec.left()+rec.width()*self.ends[self.selected]/self.ends[-1]
                y=rec.bottom()-rec.height()*self.cumulative[self.selected]/total
                p.setPen(QPen(QColor('#ffffff'),1));p.setBrush(orange)
                p.drawEllipse(QPointF(x,y),4,4)
        p.setPen(QColor('#375465'))
        p.drawText(QRectF(rec.left(),rec.bottom()+4,rec.width(),18),Qt.AlignLeft,'0 h')
        p.drawText(QRectF(rec.left(),rec.bottom()+4,rec.width(),18),Qt.AlignRight,decimal(self.ends[-1]/3600,2)+' h')
