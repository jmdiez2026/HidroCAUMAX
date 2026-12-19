"""Spreadsheet-like rainfall entry; timestamps denote the END of each interval."""
from datetime import timedelta
import re
from qgis.PyQt.QtCore import Qt,pyqtSignal
from qgis.PyQt.QtGui import QKeySequence,QColor
from qgis.PyQt.QtWidgets import QApplication,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QStyledItemDelegate
from .clark_engine import MAX_STEPS,_number,parse_paste


def decimal(value, digits=3):
    return f'{value:.{digits}f}'.replace('.',',')


class RainDepthDelegate(QStyledItemDelegate):
    """Format the displayed depth, preserving the exact editable input."""
    def displayText(self,value,locale):
        try:return decimal(_number(str(value)),2)
        except (ValueError,TypeError):return super().displayText(value,locale)


class RainTable(QTableWidget):
    changed=pyqtSignal()
    datedPasted=pyqtSignal(object,object)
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
        self._manual_values=[]
        self._start=None
        self._ends=()
        self._fill(())
        self.itemChanged.connect(lambda *_:self.changed.emit())

    def _value(self,r,c):
        item=self.item(r,c)
        return item.text().strip() if item is not None else ''

    def manual_values(self):
        return [self._value(r,1) for r in range(1,self.rowCount())] if self._manual else list(self._manual_values)

    def interval_rows(self):
        return tuple(range(1,len(self._ends)+1))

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
        self.set_schedule(self._manual,self._ends,start,
                          values=self.manual_values() if self._manual else
                          [self._value(r,1) for r in range(1,self.rowCount())])

    def _fill(self,values):
        blocked=self.blockSignals(True)
        try:
            self.clearContents();self.setRowCount(len(self._ends)+1);self._write_start()
            for row in range(self.rowCount()):
                if self.verticalHeaderItem(row) is None:
                    self.setVerticalHeaderItem(row,QTableWidgetItem(str(row)))
            for row,end in enumerate(self._ends,1):
                date=QTableWidgetItem((self._start+timedelta(seconds=end)).strftime('%d/%m/%Y %H:%M:%S'))
                date.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable)
                date.setToolTip('Fecha/hora final calculada del intervalo; no editable.')
                self.setItem(row,0,date)
                amount=QTableWidgetItem(str(values[row-1]) if row<=len(values) else '')
                amount.setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
                if not self._manual:amount.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable)
                self.setItem(row,1,amount)
        finally:self.blockSignals(blocked)

    def set_schedule(self,manual,ends,start,values=None):
        """Set the schedule independently of computation step, keeping exact rainfall values."""
        if self._manual:self._manual_values[:len(self._ends)]=self.manual_values()
        self._manual=manual;self._start=start;self._ends=tuple(ends)
        if values is None:values=self._manual_values if manual else ()
        if manual:
            # Retain entered amounts by row when resizing; no interpolation or silent redistribution.
            self._manual_values=list(values)
        self._fill(values)
        self.setEditTriggers((QAbstractItemView.DoubleClicked|QAbstractItemView.EditKeyPressed|QAbstractItemView.AnyKeyPressed) if manual else QAbstractItemView.NoEditTriggers)
        if manual and self.rowCount()>1:self.setCurrentCell(1,1)

    def hidden_rain(self):
        return any(self._manual_values[len(self._ends):])

    def clear_rain(self):
        if self._manual:
            self._manual_values=[];self._fill(())
            if self.rowCount()>1:self.setCurrentCell(1,1)
            self.changed.emit()

    def rain_data(self):
        if not self._ends:raise ValueError('Fije un periodo de lluvia con duración positiva.')
        depths=[]
        for row in range(1,self.rowCount()):
            value=self._value(row,1)
            if not value:raise ValueError(f'Complete la precipitación del intervalo {row} (0 si no llueve).')
            try:depths.append(_number(value))
            except ValueError as error:raise ValueError(f'Precipitación no válida en intervalo {row}: {error}') from error
        return self._ends,tuple(depths)

    def paste_text(self,text):
        if not self._manual:return
        rows=[]
        for line in text.splitlines():
            if not line.strip():raise ValueError('Hay una fila vacía. Indique 0 si el intervalo es seco.')
            parts=[p.strip() for p in re.split(r'\t|;',line)]
            if not rows and parts[-1].casefold() in ('mm','lluvia','precipitación','precipitacion','lluvia (mm)','lluvia del intervalo (mm)','precipitación (mm)'):continue
            if len(parts)==3:parts=[' '.join(parts[:2]),parts[2]]
            if len(parts) not in (1,2):raise ValueError('Pegue una columna de precipitación o dos: fecha/hora y precipitación.')
            if rows and len(parts)!=len(rows[0]):raise ValueError('Pegue el mismo número de columnas en todas las filas.')
            _number(parts[-1]) # Validate atomically before changing the table.
            rows.append(parts)
        if not rows:return
        start=max(1,self.currentRow())
        if len(rows[0])==2:
            ends,depths=parse_paste('\n'.join('\t'.join(row) for row in rows),self._start,60.)
            expected=self._ends[start-1:start-1+len(rows)]
            if len(expected)!=len(ends) or any(abs(a-b)>1. for a,b in zip(expected,ends)):
                if start!=1:raise ValueError('Seleccione la primera fila para importar un pluviograma con fechas distintas.')
                self.datedPasted.emit(ends,tuple(row[-1] for row in rows))
                return
        if start-1+len(rows)>len(self._ends):
            raise ValueError('Hay más valores que intervalos disponibles. Ajuste el periodo o el número de intervalos.')
        blocked=self.blockSignals(True)
        try:
            for i,row in enumerate(rows,start):
                self.item(i,1).setText(row[-1])
        finally:self.blockSignals(blocked)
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
            blocked=self.blockSignals(True)
            try:
                for i in self.selectedIndexes():
                    if i.row()>0 and i.column()==1:self.item(i.row(),1).setText('')
            finally:self.blockSignals(blocked)
            self.changed.emit()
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
