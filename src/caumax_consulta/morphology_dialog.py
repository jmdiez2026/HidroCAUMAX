"""Shared, read-only exploration of the currently displayed basin."""
from pathlib import Path

from qgis.core import QgsApplication, QgsTask
from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QPainter
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QDoubleSpinBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .basin_morphology import calculate
from .drainage_threshold import recommended_threshold
from .morphology_charts import draw_plot, export, fmt
from .morphology_map import BasinMap


class _Compute(QgsTask):
    def __init__(self, analysis, dem, directions, threshold, callback):
        super().__init__('Morfología de la cuenca',QgsTask.CanCancel)
        self.args = (analysis,dem,directions,threshold)
        self.callback = callback
        self.error = ''
        self.result = None

    def run(self):
        try:
            self.result = calculate(*self.args,cancelled=self.isCanceled,progress=self.setProgress)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        if self.callback:
            self.callback(self,success)


class _Chart(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.setMinimumSize(310,158)

    def paintEvent(self, event):
        d = self.dialog
        if d.data is None:
            return
        painter = QPainter(self)
        try:
            mode = d.mode.currentText()
            rect = QRectF(self.rect())
            draw_plot(painter,rect,d.data,d.analysis,mode,d.field,d.selected,d.relative.isChecked())
        finally:
            painter.end()

    def mousePressEvent(self,event):
        d = self.dialog
        if not d.data or d.mode.currentText()=='Hipsometría':
            return
        fraction = min(1.,max(0.,(event.pos().x()-52)/max(1,self.width()-73)))
        if d.mode.currentText()=='Dimensiones':
            rows=d.data.sections
            x=rows[0][0]+fraction*(rows[-1][0]-rows[0][0])
            d.highlight(min(range(len(rows)),key=lambda i:abs(rows[i][0]-x)))
        else:
            count=d.table.rowCount()
            if count:
                d.table.selectRow(min(int(count*fraction),count-1))


class MorphologyDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Morfología de la cuenca')
        self.resize(1060,730)
        self.data = self.analysis = self.task = self.field = None
        self.selected = -1
        self.basin = parent
        root = QVBoxLayout(self)
        self.title = QLabel(self)
        self.title.setStyleSheet('font-weight: bold; color:#064e64; font-size:15px;')
        root.addWidget(self.title)
        controls = QHBoxLayout()
        self.mode = QComboBox(self)
        self.mode.setMinimumWidth(146)
        self.mode.currentIndexChanged.connect(self.render_data)
        controls.addWidget(self.mode)
        self.relative = QCheckBox('Adimensional',self)
        self.relative.toggled.connect(lambda *_: self.chart.update())
        controls.addWidget(self.relative)
        controls.addStretch()
        controls.addWidget(QLabel('Inicio de cauce'))
        self.threshold = QDoubleSpinBox(self)
        self.threshold.setDecimals(2)
        self.threshold.setSuffix(' m²')
        self.threshold.setToolTip('Superficie aportante mínima para incluir un cauce en esta vista.')
        controls.addWidget(self.threshold)
        self.apply = QPushButton('Recalcular red',self)
        self.apply.clicked.connect(self.compute)
        controls.addWidget(self.apply)
        root.addLayout(controls)
        self.split = QSplitter(Qt.Horizontal,self)
        left = QWidget(self.split)
        stack = QVBoxLayout(left)
        stack.setContentsMargins(0,0,0,0)
        self.background = QComboBox(self)
        self.background.setAccessibleName('Fondo del mapa')
        for label,key in [('Sin fondo','plain'),('Google Satellite','satellite'),
                          ('Relieve MDT','relief'),('Altimetría 3D','3d')]:
            self.background.addItem(label,key)
        self.map = BasinMap(self)
        self.chart = _Chart(self)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        tools.addWidget(self.background,1)
        self.rotate = QPushButton('Girar',self)
        self.rotate.setToolTip('Girar la perspectiva 45°')
        self.rotate.setAutoDefault(False)
        self.rotate.clicked.connect(self.map.orbit)
        self.rotate.hide()
        tools.addWidget(self.rotate)
        self.background.currentIndexChanged.connect(
            lambda *_: self.rotate.setVisible(self.background.currentData()=='3d'))
        self.background.currentIndexChanged.connect(self.map.refresh)
        self.background.currentIndexChanged.connect(lambda *_: self.link and self.link.schedule())
        for label,help_text,callback in (
                ('−','Alejar',lambda: self.map.zoom_by(-1)),
                ('+','Acercar',lambda: self.map.zoom_by(1)),
                ('Encajar','Volver a la cuenca completa',self.map.fit)):
            button = QPushButton(label,self)
            button.setAccessibleName(help_text)
            button.setToolTip(help_text)
            button.setAutoDefault(False)
            button.setFixedWidth(30 if len(label)==1 else button.sizeHint().width())
            button.clicked.connect(callback)
            tools.addWidget(button)
        stack.addLayout(tools)
        self.link = None
        self.legend = QLabel(self)
        self.legend.setWordWrap(True)
        self.legend.setStyleSheet('color:#21455c; padding:3px;')
        panels = QSplitter(Qt.Vertical,left)
        panels.setChildrenCollapsible(False)
        panels.setHandleWidth(7)
        panels.setStyleSheet('QSplitter::handle:vertical {background:#ccdce0; border:2px solid #eef4f5;}')
        upper = QWidget(panels)
        group = QVBoxLayout(upper)
        group.setContentsMargins(0,0,0,0)
        group.addWidget(self.map,1)
        group.addWidget(self.legend)
        panels.addWidget(self.chart)
        panels.setSizes([340,215])
        stack.addWidget(panels)
        self.table = QTableWidget(self.split)
        self.table.setMinimumWidth(280)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.itemSelectionChanged.connect(self.row_changed)
        self.split.setSizes([590,430])
        root.addWidget(self.split,1)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(52)
        self.status.setStyleSheet('background:#e8f4f3;color:#14414a;padding:6px;')
        root.addWidget(self.status)
        actions = QHBoxLayout()
        self.reset = QPushButton('Mostrar todo',self)
        self.reset.clicked.connect(self.clear_highlight)
        actions.addWidget(self.reset)
        self.qgis = QPushButton('Ver en QGIS',self)
        self.qgis.setToolTip('Crea una capa en planta y vincula la selección. La perspectiva se muestra solo aquí.')
        self.qgis.clicked.connect(self.show_qgis)
        self.qgis.setEnabled(False)
        actions.addWidget(self.qgis)
        actions.addStretch()
        self.csv = QPushButton('Exportar CSV',self)
        self.pdf = QPushButton('Informe morfológico (PDF)',self)
        self.pdf.setStyleSheet('background:#086f62;color:white;padding:5px 10px;border-radius:3px;')
        self.csv.clicked.connect(lambda: self.save('csv'))
        self.pdf.clicked.connect(lambda: self.save('pdf'))
        close = QPushButton('Cerrar',self)
        close.clicked.connect(self.close)
        for button in (self.csv,self.pdf,close):
            actions.addWidget(button)
        root.addLayout(actions)
        self.finished.connect(self.stop)

    def show_qgis(self):
        if not self.data:
            return
        from .morphology_layer import MorphologyLayer
        try:
            if self.link is None:
                self.link = MorphologyLayer(self)
            self.link.show()
        except (RuntimeError, ValueError, OSError) as exc:
            self.link = None
            self.status.setText('No se pudo mostrar la capa. '+str(exc))

    def stop(self,*_):
        self.map.stop()
        if self.task is not None:
            self.task.callback = None
            self.task.cancel()
            self.task = None

    def sync(self):
        basin = self.basin
        ready = basin._flow_animation_available()
        if not ready:
            self.stop()
            self.analysis = None
            self._busy('Esperando a que finalice el cálculo de la divisoria activa…')
            self.apply.setEnabled(False)
            return
        if self.analysis is basin.analysis and (self.data is not None or self.task is not None):
            return
        self.link = None
        self.map.fit()
        a = self.analysis = basin.analysis
        self.title.setText(f'Morfología    ·    {fmt(a.area_m2/1e6,6)} km²    ·    MDT {fmt(a.cell_width)} m'
                           f'    ·    X {fmt(a.outlet_x)}    Y {fmt(a.outlet_y)}')
        cell=a.cell_width*a.cell_height
        self.threshold.setRange(min(cell,a.area_m2),max(cell,a.area_m2))
        self.threshold.setSingleStep(max(cell,a.area_m2*.001))
        self.threshold.setValue(min(a.area_m2,recommended_threshold(a.area_m2,cell)))
        self.compute()

    def _busy(self,message):
        self.data = None
        if not self.analysis:
            self.link = None
        self.map.mesh = self.map.base = self.map.cache = self.map.photo = None
        self.qgis.setEnabled(False)
        if not self.link:
            self.qgis.setText('Ver en QGIS')
        self.status.setText(message)
        self.table.setRowCount(0)
        for control in (self.mode,self.reset,self.csv,self.pdf,self.relative,self.apply,self.threshold):
            control.setEnabled(False)
        self.map.update()
        self.chart.update()

    def compute(self,*_):
        self.stop()
        self._busy('Analizando las cotas, las secciones y la conectividad D8…')
        query = self.basin.query
        task = self.task = _Compute(self.analysis,query.dem_path,query.directions_path,
                                    self.threshold.value(),self._completed)
        if not QgsApplication.taskManager().addTask(task):
            self.task = None
            self.status.setText('No se pudo iniciar el cálculo de morfología.')
            self.apply.setEnabled(True)

    def _completed(self,task,success):
        if task is not self.task:
            return
        self.task = None
        if self.basin._disposed or not self.isVisible():
            return
        if self.analysis is not self.basin.analysis or not self.basin._flow_animation_available():
            self.sync()
            return
        self.apply.setEnabled(True)
        self.threshold.setEnabled(True)
        if not success or task.result is None:
            self.status.setText(task.error or 'Cálculo cancelado.')
            return
        self.data = task.result
        if self.link:
            self.link.new_grid()
        self.qgis.setEnabled(True)
        for index in (2,3):
            self.background.model().item(index).setEnabled(self.data.terrain is not None)
        if self.data.terrain is None and self.background.currentIndex() in (2,3):
            self.background.setCurrentIndex(0)
        self.map.refresh()
        for control in (self.mode,self.reset,self.csv,self.pdf,self.relative):
            control.setEnabled(True)
        previous=self.mode.currentText()
        self.mode.blockSignals(True)
        self.mode.clear()
        self.mode.addItems(['Dimensiones',*[f.name for f in self.data.distributions],
                            'Hipsometría','Red D8'])
        self.mode.setCurrentText(previous)
        self.mode.blockSignals(False)
        self.render_data()

    def _rows(self,headers,rows):
        table=self.table
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,text in enumerate(row):
                item=QTableWidgetItem(str(text))
                if j:
                    item.setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
                item.setToolTip(str(text))
                table.setItem(i,j,item)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)

    def render_data(self,*_):
        data = self.data
        if data is None:
            return
        self.selected=-1
        mode=self.mode.currentText()
        self.field=next((f for f in data.distributions if f.name==mode),None)
        self.relative.setVisible(mode=='Hipsometría')
        self.table.blockSignals(True)
        self.table.clearSelection()
        if mode=='Dimensiones':
            self._rows(['Indicador','Valor','Unidad'],[(k,fmt(v,5),u) for k,u,v,_ in data.dimensions])
            for i,(_,_,_,definition) in enumerate(data.dimensions):
                self.table.item(i,0).setToolTip(definition)
            self.legend.setText('● Naranja · cierre     ▲ Cota máxima     Azul · curso principal\n'
                                'Discontinua · eje desde el mínimo     Granate · anchura máxima')
            self.status.setText(data.note+' Pulsa en el gráfico para recorrer las secciones.')
        elif mode=='Red D8':
            self._rows(['Orden','Cursos','Total (m)','Media (m)'],
                       [(i,n,fmt(v,1),fmt(v/n if n else None,1)) for i,n,v in data.orders])
            self.legend.setText('Orden de Strahler sobre el relieve. Selecciona una barra para aislar un orden.')
            self.status.setText(f'Umbral aplicado de {fmt(data.threshold)} m². '
                f'Área conectada al cierre del {fmt(100*data.connected/data.area,2)} %. '
                'Dos afluentes del mismo orden máximo elevan el orden en una unidad. '
                'La densidad depende del umbral. Esta red representa el drenaje potencial del MDT.')
        elif mode=='Hipsometría':
            curve=self.analysis.diagnostics.get('hypsometric_curve',{})
            self._rows(['Superficie superior (%)','Cota (m)'],
                [(fmt(100*x,2),fmt(h,2)) for x,h in zip(curve.get('fraction',[]),curve.get('elevation_m',[]))])
            self.legend.setText('Cotas del MDT en metros. El círculo naranja identifica la salida.')
            self.status.setText('La curva indica qué parte de la superficie válida supera cada cota. '
                'La opción adimensional normaliza tanto la superficie como el desnivel.')
        else:
            f=self.field
            self._rows(['Intervalo ('+f.unit+')','Área (ha)','% válido'],[
                (fmt(f.edges[i],2)+' – '+fmt(f.edges[i+1],2),fmt(v/1e4,5),fmt(100*v/f.valid_m2,2))
                for i,v in enumerate(f.area)])
            self.legend.setText('Pulsa una barra o una fila para localizar el intervalo sobre la cuenca.')
            definition={'TRI de Riley':'Raíz de la suma de las diferencias cuadráticas con las ocho celdas vecinas.',
                        'Pendiente D8':'Máximo descenso local entre ocho vecinos. Se excluyen depresiones sin descenso.',
                        'Altitud':'Distribución de cotas ponderada por la superficie de cada celda.'}[mode]
            self.status.setText(f'{definition} Media {fmt(f.mean)} {f.unit} · desviación típica {fmt(f.deviation)} {f.unit}'
                                f' · cobertura válida {fmt(100*f.valid_m2/data.area,2)} %.')
        self.table.blockSignals(False)
        self.map.update()
        self.chart.update()
        if self.link and self.data:
            self.link.schedule()

    def clear_highlight(self):
        self.render_data()

    def row_changed(self):
        if self.data and (self.field is not None or self.mode.currentText()=='Red D8'):
            self.highlight(self.table.currentRow())

    def highlight(self,index):
        self.selected=index
        if self.mode.currentText()=='Dimensiones' and index>=0:
            s,width,*_=self.data.sections[index]
            self.legend.setText(f'Sección a {fmt(s,2)} m del origen del eje. Anchura continua de {fmt(width,2)} m.')
        self.map.update()
        self.chart.update()
        if self.link and self.data:
            self.link.schedule()

    def save(self,suffix):
        if self.data is None:
            return
        path,_=QFileDialog.getSaveFileName(self,'Guardar morfología','Morfologia_cuenca.'+suffix,
                                           suffix.upper()+' (*.'+suffix+')')
        if not path or self.data is None:
            return
        target=Path(path if path.lower().endswith('.'+suffix) else path+'.'+suffix)
        try:
            export(target,self.data,self.analysis)
        except (ValueError,RuntimeError,OSError) as exc:
            QMessageBox.warning(self,'Morfología de la cuenca',str(exc))
