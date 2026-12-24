"""Shared, read-only exploration of the currently displayed basin."""
from pathlib import Path

from qgis.core import QgsApplication, QgsTask
from qgis.PyQt.QtCore import QLocale, QRectF, Qt
from qgis.PyQt.QtGui import QPainter
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QDoubleSpinBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout, QWidget)

from .basin_morphology import calculate, distribution_edges, reclassify
from .contour_levels import suggest_contour_interval
from .morphology_ai import MorphologyAI
from .morphology_contours import build_contours
from .drainage_threshold import recommended_threshold
from .morphology_charts import draw_plot, export, fmt, _ramp
from .morphology_map import BasinMap


class _Compute(QgsTask):
    def __init__(self, analysis, dem, directions, threshold, callback, widths, variable=None):
        super().__init__('Morfología de la cuenca',QgsTask.CanCancel)
        self.args = (analysis,dem,directions,threshold)
        self.callback = callback
        self.widths = widths
        self.variable = variable
        self.error = ''
        self.result = None

    def run(self):
        try:
            if self.variable:
                self.result = reclassify(*self.args[:3],self.variable,self.widths[self.variable],
                                         cancelled=self.isCanceled)
            else:
                self.result = calculate(*self.args,cancelled=self.isCanceled,progress=self.setProgress,
                                        widths=self.widths)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        if self.callback:
            self.callback(self,success)


class _Interval(QDoubleSpinBox):
    def __init__(self,parent):
        super().__init__(parent)
        locale = QLocale(QLocale.Spanish,QLocale.Spain)
        locale.setNumberOptions(QLocale.OmitGroupSeparator | QLocale.RejectGroupSeparator)
        self.setLocale(locale)
        self.setDecimals(3)
        self.setRange(.001,100000)
        self.setKeyboardTracking(False)
        self.setSuffix(' m')

    def validate(self,text,pos):
        return super().validate(text.replace('.',','),pos)

    def valueFromText(self,text):
        return super().valueFromText(text.replace('.',','))

    def textFromValue(self,value):
        return fmt(value)


class _Chart(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.setMinimumSize(310,158)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.hit = None

    def paintEvent(self, event):
        d = self.dialog
        if d.data is None:
            return
        painter = QPainter(self)
        try:
            mode = d.mode.currentText()
            rect = QRectF(self.rect())
            self.hit = draw_plot(painter,rect,d.data,d.analysis,mode,d.field,d.selected,d.relative.isChecked(),
                      d.plot_metric.currentText())
        finally:
            painter.end()

    def row_at(self,pos):
        d = self.dialog
        if d.data and self.hit:
            index = self.hit.index(pos)
            if index is not None:
                return index+(len(d.data.dimensions) if d.mode.currentText()=='Dimensiones' else 0)

    def mouseMoveEvent(self,event):
        row = self.row_at(event.pos())
        self.setCursor(Qt.PointingHandCursor if row is not None else Qt.ArrowCursor)
        self.dialog.hint(self,event.globalPos(),row)

    def mousePressEvent(self,event):
        row = self.row_at(event.pos())
        if row is not None and event.button()==Qt.LeftButton:
            self.dialog.table.selectRow(row)


class MorphologyDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('HidroCAUMAX · Morfología de la cuenca')
        self.resize(1060,730)
        self.data = self.analysis = self.task = self.field = None
        self.selected = self.dimension_row = -1
        self.contours = None
        self.widths = {}
        self.description = ''
        self.metrics = {}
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
        self.relative.toggled.connect(self.metric_changed)
        self.plot_metric = QComboBox(self)
        self.plot_metric.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.plot_metric.setAccessibleName('Magnitud del gráfico')
        self.plot_metric.currentIndexChanged.connect(self.metric_changed)
        controls.addWidget(self.plot_metric)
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
        settings = QHBoxLayout()
        self.interval_label = QLabel('Amplitud',self)
        self.interval = _Interval(self)
        self.interval.setMinimum(0)
        self.interval.setSpecialValueText('Automática')
        self.interval.setAccessibleName('Amplitud de los intervalos')
        self.interval.setToolTip('Escribe la amplitud y pulsa Intro. El valor cero restablece las clases automáticas.')
        self.interval.valueChanged.connect(self.change_interval)
        self.automatic = QPushButton('Auto',self)
        self.automatic.setToolTip('Recuperar los 12 intervalos automáticos de esta variable')
        self.automatic.clicked.connect(lambda: self.interval.setValue(0))
        for control in (self.interval_label,self.interval,self.automatic):
            settings.addWidget(control)
        settings.addStretch()
        self.show_contours = QCheckBox('Curvas de nivel',self)
        self.show_contours.setToolTip('Curvas interpoladas en el MDT de la vista. Se rotula cada quinta cota.')
        self.contour_interval = _Interval(self)
        self.contour_interval.setAccessibleName('Equidistancia de curvas de nivel')
        self.contour_interval.setValue(5.)
        self.contour_interval.valueChanged.connect(self.update_contours)
        self.show_contours.toggled.connect(self.update_contours)
        settings.addWidget(self.show_contours)
        settings.addWidget(QLabel('cada',self))
        settings.addWidget(self.contour_interval)
        root.addLayout(settings)
        self.split = QSplitter(Qt.Horizontal,self)
        left = QWidget(self.split)
        stack = QVBoxLayout(left)
        stack.setContentsMargins(0,0,0,0)
        self.background = QComboBox(self)
        self.background.setAccessibleName('Fondo del mapa')
        for label,key in [('2D · Sin fondo','plain'),('2D · Google Satellite','satellite'),
                          ('2D · Relieve MDT','relief'),('Altimetría 3D','3d')]:
            self.background.addItem(label,key)
        self.background.setCurrentIndex(3)
        self.map = BasinMap(self)
        self.chart = _Chart(self)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        tools.addWidget(self.background,1)
        self.rotate = QPushButton('Girar',self)
        self.rotate.setToolTip('Girar la perspectiva 45°')
        self.rotate.setAutoDefault(False)
        self.rotate.clicked.connect(self.map.orbit)
        self.rotate.setVisible(True)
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
        self.table.setStyleSheet('QTableWidget {selection-background-color:#be1746; selection-color:white;}')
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
        self.ai = QPushButton('Análisis IA',self)
        self.ai.setToolTip('Revisa el resumen de la selección antes de decidir si lo envías a la IA.')
        self.interpretation = MorphologyAI(self)
        self.ai.clicked.connect(self.interpretation.show)
        actions.addWidget(self.ai)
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
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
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
        self.interpretation.stop()
        if self.task is not None:
            self.task.callback = None
            self.task.cancel()
            self.task = None
            if self.data:
                self.interval_controls(True)
                self.render_data()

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
        self.stop()
        self.link = self.contours = None
        self.widths = {}
        self.show_contours.setChecked(False)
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
        self.data = self.field = self.contours = None
        self.interpretation.reset()
        self.show_contours.setEnabled(False)
        self.contour_interval.setEnabled(False)
        self.interval_controls(False)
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
                                    self.threshold.value(),self._completed,self.widths.copy())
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
        if task.variable:
            self.interval_controls(True)
            if success and task.result is not None:
                fields = self.data.distributions
                index = next(i for i,f in enumerate(fields) if f.name==task.variable)
                fields[index] = task.result
                self.widths[task.variable] = task.result.width
                self.map.cache = None
                if self.link:
                    self.link.new_grid()
                self.render_data()
            else:
                self.set_interval(self.field.width)
                self.interpretation.reset()
                self.status.setText(task.error or 'Reclasificación cancelada.')
            return
        self.apply.setEnabled(True)
        self.threshold.setEnabled(True)
        if not success or task.result is None:
            self.status.setText(task.error or 'Cálculo cancelado.')
            return
        self.data = task.result
        if not self.mode.count():
            west,south,east,north = self.data.extent
            self.map.angle = -67 if north-south > east-west else -22
        if self.link:
            self.link.new_grid()
        self.interval_controls(True)
        self.show_contours.setEnabled(self.data.terrain is not None)
        self.contour_interval.setEnabled(self.data.terrain is not None)
        if not self.show_contours.isChecked():
            height = self.data.distributions[0]
            self.contour_interval.setValue(suggest_contour_interval(height.minimum,height.maximum))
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
        self.mode.setCurrentText(previous or "Altitud")
        self.mode.blockSignals(False)
        self.render_data()
        self.update_contours()

    def interval_controls(self,enabled):
        for widget in (self.mode,self.interval,self.automatic,self.apply,self.ai,self.qgis,self.pdf,self.csv):
            widget.setEnabled(enabled)

    def set_interval(self,width):
        self.interval.blockSignals(True)
        self.interval.setValue(width)
        self.interval.setSingleStep(.1 if 0 < width < 1 else 1.)
        self.interval.blockSignals(False)

    def change_interval(self,width):
        field = self.field
        if not self.data or not field or width == field.width or self.task:
            return
        try:
            distribution_edges(field.minimum,field.maximum,width)
        except ValueError as exc:
            self.set_interval(field.width)
            self.status.setText(str(exc))
            return
        query = self.basin.query
        self.interval_controls(False)
        self.interpretation.reset()
        self.status.setText('Recalculando los intervalos sobre la malla original…')
        task = self.task = _Compute(self.analysis,query.dem_path,query.directions_path,
                                    self.data.threshold,self._completed,{field.name:width},field.name)
        if not QgsApplication.taskManager().addTask(task):
            self._completed(task,False)

    def update_contours(self,*_):
        if not self.data:
            return
        interval = self.contour_interval.value()
        self.contour_interval.setSingleStep(.1 if interval < 1 else 1.)
        if self.show_contours.isChecked():
            try:
                self.contours = build_contours(self.data.terrain,interval)
            except ValueError as exc:
                if self.contours:
                    self.contour_interval.blockSignals(True)
                    self.contour_interval.setValue(self.contours.interval)
                    self.contour_interval.blockSignals(False)
                else:
                    self.show_contours.setChecked(False)
                self.status.setText(str(exc))
                return
        else:
            self.contours = None
        self.interpretation.reset()
        self.status.setText(self.description)
        self.map.update()
        if self.link:
            self.link.schedule()

    def metric_changed(self,*_):
        self.metrics[self.mode.currentText()] = self.plot_metric.currentText()
        self.interpretation.reset()
        self.chart.update()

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
        self.selected = self.dimension_row = -1
        self.chart.hit = None
        mode=self.mode.currentText()
        self.field=next((f for f in data.distributions if f.name==mode),None)
        self.relative.setVisible(mode=='Hipsometría')
        self.plot_metric.setVisible(mode!='Hipsometría')
        self.plot_metric.blockSignals(True)
        self.plot_metric.clear()
        self.plot_metric.addItems({'Dimensiones':['Anchura (m)','Anchura (km)'],
                                   'Red D8':['Longitud (km)','Cursos','Media (m)']}.get(
                                       mode,['% válido','Área (ha)','Área (m²)']))
        self.plot_metric.setCurrentText(self.metrics.get(mode,''))
        self.plot_metric.blockSignals(False)
        for control in (self.interval_label,self.interval,self.automatic):
            control.setVisible(self.field is not None)
        if self.field:
            self.interval.setSuffix(' '+self.field.unit)
            self.set_interval(self.field.width)
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.scrollToTop()
        if mode=='Dimensiones':
            rows = [(k,fmt(v,5),u) for k,u,v,_ in data.dimensions]
            rows.extend(('Anchura a '+fmt(x,2)+' m',fmt(w,3),'m') for x,w,*_ in data.sections)
            self._rows(['Indicador','Valor','Unidad'],rows)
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
            self.legend.setText('Pulsa el mapa, una fila o la curva para marcar el terreno desde esa cota hacia arriba.')
            self.status.setText('La curva indica qué parte de la superficie válida supera cada cota. '
                'La opción adimensional normaliza tanto la superficie como el desnivel.')
        else:
            f=self.field
            self._rows(['Intervalo ('+f.unit+')','Área (ha)','% válido'],[
                (fmt(f.edges[i],3 if f.width else 5)+' – '+fmt(f.edges[i+1],3 if f.width else 5),
                 fmt(v/1e4,5),fmt(100*v/f.valid_m2,2))
                for i,v in enumerate(f.area)])
            colors = _ramp(len(f.area),False)
            for i,color in enumerate(colors):
                self.table.item(i,0).setData(Qt.DecorationRole,color)
            count = str(len(f.area))+' intervalos' if len(f.area)>1 else '1 intervalo'
            self.legend.setText(count+' · Pulsa el mapa, una barra o una fila para resaltar la zona.')
            definition={'TRI de Riley':'Raíz de la suma de las diferencias cuadráticas con las ocho celdas vecinas.',
                        'Pendiente D8':'Máximo descenso local entre ocho vecinos. Se excluyen depresiones sin descenso.',
                        'Altitud':'Distribución de cotas ponderada por la superficie de cada celda.'}[mode]
            self.status.setText(f'{definition} Media {fmt(f.mean)} {f.unit} · desviación típica {fmt(f.deviation)} {f.unit}'
                                f' · cobertura válida {fmt(100*f.valid_m2/data.area,2)} %.')
        self.table.blockSignals(False)
        self.description = self.status.text()
        self.interpretation.reset()
        self.map.update()
        self.chart.update()
        if self.link and self.data:
            self.link.schedule()

    def clear_highlight(self):
        self.render_data()

    def hint(self,widget,pos,row):
        table = self.table
        if row is None or not 0 <= row < table.rowCount():
            QToolTip.hideText()
            return
        text = '\n'.join(table.horizontalHeaderItem(i).text()+'  '+table.item(row,i).text()
                         for i in range(table.columnCount()))
        if self.field:
            text += '\nÁrea  '+fmt(self.field.area[row],5)+' m²'
        QToolTip.showText(pos,text,widget)

    def section_row(self,station):
        rows = self.data.sections
        i = min(range(len(rows)),key=lambda j:abs(rows[j][0]-station))
        return len(self.data.dimensions)+i

    def row_changed(self):
        if not self.data:
            return
        row = self.table.currentRow()
        if self.mode.currentText()=='Dimensiones':
            count = len(self.data.dimensions)
            self.dimension_row = row if row < count else -1
            row = row-count if row>=count else -1
        self.highlight(row)

    def highlight(self,index):
        self.selected=index
        self.interpretation.reset()
        if self.mode.currentText()=='Dimensiones' and index>=0:
            s,width,*_=self.data.sections[index]
            self.legend.setText(f'Sección a {fmt(s,2)} m del origen del eje. Anchura continua de {fmt(width,2)} m.')
        elif self.dimension_row>=0:
            self.legend.setText(self.data.dimensions[self.dimension_row][3])
        elif index>=0 and self.field:
            f = self.field
            label = self.table.item(index,0).text()+' '+f.unit
            if f.area[index]<=0:
                self.legend.setText(label+' · Sin superficie en este intervalo.')
            elif not (f.image==index+1).any():
                self.legend.setText(label+' · La muestra del mapa no contiene estas celdas.')
            else:
                self.legend.setText('● '+label+' · '+fmt(f.area[index],2)+' m² · '+
                                    fmt(100*f.area[index]/f.valid_m2,2)+' % válido')
        elif index>=0 and self.mode.currentText()=='Hipsometría':
            self.legend.setText('Terreno ≥ '+self.table.item(index,1).text()+' m · '+
                                self.table.item(index,0).text()+' % de superficie por encima')
        elif index>=0:
            self.legend.setText('Orden '+self.table.item(index,0).text()+' · '+
                                self.table.item(index,1).text()+' cursos · '+
                                self.table.item(index,2).text()+' m')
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
            export(target,self.data,self.analysis,self.contours)
        except (ValueError,RuntimeError,OSError) as exc:
            QMessageBox.warning(self,'Morfología de la cuenca',str(exc))
