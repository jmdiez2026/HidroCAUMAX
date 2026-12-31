"""Spreadsheet-like rainfall entry; timestamps denote the END of each interval."""
from bisect import bisect_left
from datetime import timedelta
import math
import re
import numpy as np
from qgis.PyQt.QtCore import Qt,pyqtSignal,QRectF,QPointF
from qgis.PyQt.QtGui import QKeySequence,QColor,QPainter,QPen,QPainterPath
from qgis.PyQt.QtWidgets import QApplication,QWidget,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QStyledItemDelegate
from .chart_export import ChartContextMenu
from .chart_workbook import Chart, Series
from .clark_engine import MAX_STEPS,_number,parse_paste


def decimal(value, digits=3):
    return f'{value:.{digits}f}'.replace('.',',')


def _minute_label(instant):
    return (instant+timedelta(seconds=30)).strftime('%d/%m/%Y %H:%M')


class RainDepthDelegate(QStyledItemDelegate):
    """Format the displayed depth, preserving the exact editable input."""
    def displayText(self,value,locale):
        try:return decimal(_number(str(value)),2)
        except (ValueError,TypeError):return super().displayText(value,locale)


class RainTable(QTableWidget):
    changed=pyqtSignal()
    datedPasted=pyqtSignal(object,object)
    previewRow=pyqtSignal(int)
    def __init__(self,parent=None):
        super().__init__(0,2,parent)
        self.setHorizontalHeaderLabels(['Fecha y hora','Precipitación (mm)'])
        self.setItemDelegateForColumn(1,RainDepthDelegate(self))
        self.horizontalHeaderItem(1).setToolTip('Precipitación del intervalo en mm. Se muestran dos decimales sin redondear los datos del cálculo.')
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height()+7)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.setMouseTracking(True)
        self.cellEntered.connect(lambda row, col: self.previewRow.emit(row))
        self.viewportEntered.connect(lambda: self.previewRow.emit(self.currentRow()))
        self.setMinimumHeight(155)
        self._manual=True
        self._manual_values=[]
        self._start=None
        self._ends=()
        self._fill(())
        self.itemChanged.connect(lambda *_:self.changed.emit())

    def leaveEvent(self,event):
        super().leaveEvent(event)
        self.previewRow.emit(self.currentRow())

    def _value(self,r,c):
        # Copy the actual interval boundary so pasting cannot merge short intervals.
        if c==0 and r>0:
            instant=self._start+timedelta(seconds=self._ends[r-1])
            if instant.microsecond:return instant.isoformat(sep=' ')
            if instant.second:return instant.strftime('%d/%m/%Y %H:%M:%S')
        item=self.item(r,c)
        return item.text().strip() if item is not None else ''

    def manual_values(self):
        return [self._value(r,1) for r in range(1,self.rowCount())] if self._manual else list(self._manual_values)

    def interval_rows(self):
        return tuple(range(1,len(self._ends)+1))

    def _write_start(self):
        stamp=_minute_label(self._start) if self._start else ''
        for col,value in enumerate((stamp,'')):
            item=QTableWidgetItem(value)
            if col==1:item.setTextAlignment(Qt.AlignCenter)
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
                date=QTableWidgetItem(_minute_label(self._start+timedelta(seconds=end)))
                date.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable)
                date.setToolTip('Fin del intervalo redondeado al minuto. El cálculo utiliza la hora exacta.')
                self.setItem(row,0,date)
                amount=QTableWidgetItem(str(values[row-1]) if row<=len(values) else '')
                amount.setTextAlignment(Qt.AlignCenter)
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

    def partial_preview(self):
        """Show confirmed cells during entry without interpreting blanks as dry intervals."""
        depths=[]
        for row in self.interval_rows():
            try:
                depths.append(_number(self._value(row,1)))
            except ValueError:
                depths.append(None)
        if not any(depth is not None for depth in depths):
            return (),()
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


def _integer_step(minimum):
    """Choose a legible spacing in whole units, including for large storms."""
    if minimum <= 1:
        return 1
    base = 10 ** math.floor(math.log10(minimum))
    for factor in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        step = math.ceil(base * factor)
        if step >= minimum:
            return step


def _depth_ticks(peak, capacity):
    step = _integer_step(peak / capacity)
    count = max(1, math.ceil(peak / step))
    return tuple(i * step for i in range(count + 1))


class RainPreview(QWidget):
    """Elapsed hours and actual interval widths, including partial final blocks."""
    rowHovered=pyqtSignal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.ends=();self.depths=();self.cumulative=();self.selected=-1
        self.show_cumulative=False
        self._peak=0.
        self.setMinimumHeight(211);self.setMaximumHeight(257)
        self.setMouseTracking(True)
        self.chart_menu = ChartContextMenu(self, 'Pluviograma del episodio',
                                           dataset=self._export_dataset, available=lambda: bool(self.ends))

    def _export_dataset(self):
        if not self.ends:
            return None
        x_title, y_title = 'Tiempo (h)', 'Lluvia (mm/intervalo)'
        times = tuple(end / 3600 for end in self.ends)
        starts = (0., *times[:-1])
        rows = list(zip(starts, times, self.depths))
        headers = ('Inicio (h)', x_title, y_title)
        accumulated = bool(self.show_cumulative and self.cumulative)
        charts = (Chart('Pluviograma del episodio', x_title, y_title,
                        (Series('Lluvia', 1, 2, '83B9DC', first_row=int(accumulated)),), kind='bar'),)
        if accumulated:
            headers += ('Acumulada (mm)',)
            rows = [(None, 0., None, 0.)] + [(*row, value) for row, value in zip(rows, self.cumulative)]
            charts += (Chart('Lluvia acumulada', x_title, headers[-1],
                             (Series('Acumulada', 1, 3, 'AA5312'),)),)
        return headers, rows, charts

    def set_rain(self,ends,depths):
        self.ends=tuple(ends);self.depths=tuple(depths)
        self._peak=max((v for v in self.depths if v is not None),default=0.)
        # A partial series has no known total. Never draw a false accumulation.
        self.cumulative=() if None in self.depths else tuple(float(v) for v in np.cumsum(self.depths,dtype=float))
        self.selected=-1;self.setToolTip('');self.update()

    def set_cumulative(self,show):
        self.show_cumulative=bool(show)
        self.setToolTip('');self.update()

    def set_row(self,row):
        if self.selected!=row:
            self.selected=row
            self.update()

    def _axes(self):
        metrics=self.fontMetrics()
        line=metrics.height()
        top=line+9
        height=max(1,self.height()-top-2*line-14)
        digit_height=metrics.tightBoundingRect('0123456789').height()
        capacity=max(2,min(14,int(height/max(13,digit_height+3))))
        left_ticks=_depth_ticks(self._peak,capacity)
        right_ticks=(_depth_ticks(self.cumulative[-1],capacity)
                     if self.show_cumulative and self.cumulative else ())
        hours=self.ends[-1]/3600 if self.ends else 0.
        label_width=metrics.horizontalAdvance(str(int(hours)))
        left=max(26,metrics.horizontalAdvance(str(left_ticks[-1]))+12,label_width//2+4)
        right=max(12,label_width//2+4)
        if right_ticks:
            right=max(right,metrics.horizontalAdvance(str(right_ticks[-1]))+12)
        rect=QRectF(left,top,max(1,self.width()-left-right),height)
        slots=max(1,int(rect.width()/max(30,label_width+14)))
        step=_integer_step(hours/slots)
        time_ticks=tuple(range(0,math.floor(hours)+1,step))
        return rect,time_ticks,left_ticks,right_ticks

    def _plot_rect(self):
        return self._axes()[0]

    def mouseMoveEvent(self,event):
        self._point_at(event.pos())

    def _point_at(self,pos,click=False):
        if not self.ends:return
        rec=self._plot_rect()
        if not rec.contains(QPointF(pos)):
            self.setToolTip('')
            return
        t=(pos.x()-rec.left())/rec.width()*self.ends[-1]
        row=min(len(self.ends)-1,bisect_left(self.ends,t))
        if click or self.selected!=row:
            self.set_row(row)
            self.rowHovered.emit(row)
        value=self.depths[row]
        amount='sin dato' if value is None else decimal(value,3)+' mm'
        start=self.ends[row-1] if row else 0.
        info=f'Intervalo {row+1} · {amount} · {decimal(start/3600,2)}–{decimal(self.ends[row]/3600,2)} h'
        if self.show_cumulative and self.cumulative:
            info+=f' · acumulado al final: {decimal(self.cumulative[row],3)} mm'
        self.setToolTip(info)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self._point_at(event.pos(),click=True)
        else:
            super().mousePressEvent(event)

    def paintEvent(self,event):
        p=QPainter(self)
        try:
            self._draw(p)
        finally:
            p.end()

    def _draw(self,p):
        p.fillRect(self.rect(),QColor('#ffffff'))
        ink=QColor('#375465')
        orange=QColor('#aa5312')
        grid=QPen(QColor('#e1eaf0'),1)
        p.setPen(ink)
        if not self.ends:
            p.drawText(self.rect(),Qt.AlignCenter|Qt.TextWordWrap,'Introduzca un pluviograma para ver su distribución.')
            return
        rec,times,left,right=self._axes()
        line=self.fontMetrics().height()
        hours=self.ends[-1]/3600
        p.setPen(QColor('#286996'))
        p.drawText(QRectF(5,2,self.width()-10,line),Qt.AlignLeft|Qt.AlignVCenter,'Lluvia (mm/intervalo)')
        if right:
            toggle=getattr(self,'accumulation_toggle',None)
            edge=toggle.x()-8 if toggle else self.width()-5
            start=self.fontMetrics().horizontalAdvance('Lluvia (mm/intervalo)')+16
            if edge-start>=self.fontMetrics().horizontalAdvance('Acumulada (mm)'):
                p.setPen(orange)
                p.drawText(QRectF(start,2,edge-start,line),Qt.AlignRight|Qt.AlignVCenter,'Acumulada (mm)')

        # Use the exact storm end for every time transform. No invented dry
        # interval between the last observation and the next whole hour.
        p.setPen(ink)
        p.drawText(QRectF(rec.left(),rec.bottom()+line+9,rec.width(),line),Qt.AlignCenter,'Tiempo (h)')
        for hour in times:
            x=rec.left()+rec.width()*hour/hours
            p.setPen(grid)
            p.drawLine(QPointF(x,rec.top()),QPointF(x,rec.bottom()))
            p.setPen(ink)
            p.drawLine(QPointF(x,rec.bottom()),QPointF(x,rec.bottom()+5))
            w=self.fontMetrics().horizontalAdvance(str(hour))+4
            p.drawText(QRectF(x-w/2,rec.bottom()+6,w,line),Qt.AlignCenter,str(hour))
        # Unlabelled subdivisions keep sub-hour storms readable.
        if len(times)>1:
            spacing=rec.width()*times[1]/hours
            divisions=4 if spacing>=40 else 2
            minor=times[1]/divisions
        else:
            divisions=max(2,min(12,int(rec.width()/22)))
            minor=hours/divisions
        for i in range(1,math.ceil(hours/minor)):
            if i%divisions:
                x=rec.left()+rec.width()*i*minor/hours
                p.drawLine(QPointF(x,rec.bottom()),QPointF(x,rec.bottom()+2))

        for value in left:
            y=rec.bottom()-rec.height()*value/left[-1]
            p.setPen(grid)
            p.drawLine(QPointF(rec.left(),y),QPointF(rec.right(),y))
            p.setPen(ink)
            p.drawLine(QPointF(rec.left()-4,y),QPointF(rec.left(),y))
            p.drawText(QRectF(0,y-line/2,rec.left()-7,line),Qt.AlignRight|Qt.AlignVCenter,str(value))
        for value in right:
            y=rec.bottom()-rec.height()*value/right[-1]
            p.setPen(orange)
            p.drawLine(QPointF(rec.right(),y),QPointF(rec.right()+4,y))
            p.drawText(QRectF(rec.right()+7,y-line/2,self.width()-rec.right()-7,line),
                       Qt.AlignLeft|Qt.AlignVCenter,str(value))
        p.setPen(QPen(QColor('#afc3cf'),1))
        p.drawRect(rec)
        p.setClipRect(rec)
        last=0.
        for i,(end,depth) in enumerate(zip(self.ends,self.depths)):
            x=rec.left()+rec.width()*last/self.ends[-1]
            width=rec.width()*(end-last)/self.ends[-1]
            last=end
            selected=i==self.selected
            if selected:
                p.fillRect(QRectF(x,rec.top(),max(1,width),rec.height()),QColor(36,119,178,35))
            if depth is None:
                p.fillRect(QRectF(x,rec.bottom()-3,max(1,width-1),3),QColor('#9aadb8'))
                continue
            h=rec.height()*depth/left[-1]
            if selected and depth==0:
                h=2
            p.fillRect(QRectF(x,rec.bottom()-h,max(1,width-1),h),QColor('#1e66a3' if selected else '#83b9dc'))
        if right:
            p.setRenderHint(QPainter.Antialiasing,True)
            path=QPainterPath(QPointF(rec.left(),rec.bottom()))
            for end,amount in zip(self.ends,self.cumulative):
                path.lineTo(rec.left()+rec.width()*end/self.ends[-1],rec.bottom()-rec.height()*amount/right[-1])
            p.setPen(QPen(orange,2.3));p.drawPath(path)
            if 0<=self.selected<len(self.ends):
                x=rec.left()+rec.width()*self.ends[self.selected]/self.ends[-1]
                y=rec.bottom()-rec.height()*self.cumulative[self.selected]/right[-1]
                p.setClipping(False)
                p.setPen(QPen(QColor('#ffffff'),1));p.setBrush(orange)
                p.drawEllipse(QPointF(x,y),4,4)
