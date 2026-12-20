"""QGIS event animation: local losses/excess and spatially routed ModClark."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import math
import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import Qt,QTimer,pyqtSignal,QVariant,QSize
from qgis.PyQt.QtGui import QColor,QIcon,QPixmap,QPainter
from qgis.PyQt.QtWidgets import QStyle
from qgis.PyQt.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,
    QSlider,QSpinBox,QMessageBox,QFileDialog,QProgressDialog)
from qgis.core import (QgsProject,QgsRasterLayer,QgsVectorLayer,QgsCoordinateReferenceSystem,
    QgsFeature,QgsField,QgsGeometry,QgsPointXY,QgsMarkerSymbol,QgsSingleSymbolRenderer,
    QgsColorRampShader,QgsRasterShader,QgsSingleBandPseudoColorRenderer,QgsDataProvider,
    QgsPalLayerSettings,QgsVectorLayerSimpleLabeling,QgsTextFormat,QgsApplication)
from .clark_engine import excess
from .clark_routed_frames import ModClarkFrames, ROUTED_VARIABLES, UNITS
from .clark_output import NAMES
from .clark_spatial import NODATA,_write,schematic_hec_grid

VARIABLES=(('Escorrentía incremental','runoff_inc'),('Escorrentía acumulada','runoff_cum'),
           ('Pérdidas incrementales (incluyen infiltración)','loss_inc'),
           ('Pérdidas acumuladas (incluyen infiltración)','loss_cum'))


def spatial_frame(rain,cumulative,po,mask,index,variable):
    """Same P0 excess equation as solve(). No routing is applied at the cell.

    Loss = P - excess, not an independently estimated physical infiltration.
    Incremental maps are for the original computation interval, not frame stride.
    """
    p=np.asarray(po,dtype=float)
    a=float(cumulative[index]);b=float(cumulative[index]-rain[index])
    q=excess(a,p)
    if variable.endswith('_inc'):
        q=np.maximum(0.,q-excess(max(0.,b),p));amount=float(rain[index])
    else:amount=a
    v=q if variable.startswith('runoff') else np.maximum(0.,amount-q)
    return np.where(mask,v,NODATA).astype(np.float32)


def _fmt(value,dec=2):return f'{value:.{dec}f}'.replace('.',',')


class AnimationPanel(QWidget):
    frameChanged=pyqtSignal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.result=None;self.grid=None;self.context=None;self._display_grid=None
        self.project=QgsProject.instance()
        self._chart=None
        self._temp=None;self._raster_id=None;self._point_id=None;self._file=None;self._counter=0
        self._rendering=False;self._cumulative=None;self._running=False
        self._routed=None;self._variable_method=None
        layout=QVBoxLayout(self)
        row=QHBoxLayout();row.addWidget(QLabel('Método:'));self.method=QComboBox();row.addWidget(self.method,1)
        row.addWidget(QLabel('Variable:'));self.variable=QComboBox()
        for title,key in VARIABLES:self.variable.addItem(title,key)
        row.addWidget(self.variable,2);layout.addLayout(row)
        row=QHBoxLayout()
        self.open_map=QPushButton('Mostrar en QGIS')
        map_icon=QgsApplication.getThemeIcon('/mActionZoomToLayer.svg')
        if map_icon.isNull():map_icon=self.style().standardIcon(QStyle.SP_DirIcon)
        self.open_map.setIcon(map_icon);self.open_map.setIconSize(QSize(16,16))
        self.open_map.clicked.connect(self.show_map);row.addWidget(self.open_map)
        self.play=QPushButton('Reproducir')
        self.play.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay));self.play.setIconSize(QSize(16,16))
        self.play.clicked.connect(self.toggle);row.addWidget(self.play)
        self.stop=QPushButton('Detener')
        self.stop.setIcon(self.style().standardIcon(QStyle.SP_MediaStop));self.stop.setIconSize(QSize(16,16))
        self.stop.clicked.connect(self.pause);row.addWidget(self.stop)
        self.home=QPushButton('Inicio')
        self.home.setIcon(self.style().standardIcon(QStyle.SP_MediaSkipBackward))
        self.home.clicked.connect(self.rewind)
        self.loop=QPushButton('Bucle')
        self.loop.setCheckable(True)
        self.loop.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        self.record=QPushButton('Grabar MP4')
        dot=QPixmap(16,16);dot.fill(Qt.transparent)
        painter=QPainter(dot);painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor('#cc263a'));painter.setPen(Qt.NoPen)
        painter.drawEllipse(2,2,12,12);painter.end()
        self.record.setIcon(QIcon(dot))
        self.record.clicked.connect(self.record_mp4)
        for button in (self.home,self.loop,self.record):
            button.setIconSize(QSize(16,16))
            row.addWidget(button)
        row.addStretch();layout.addLayout(row)
        row=QHBoxLayout()
        row.addWidget(QLabel('Avance por cuadro:'));self.stride=QSpinBox();self.stride.setRange(1,1000);self.stride.setValue(1);self.stride.setSuffix(' intervalos');row.addWidget(self.stride)
        row.addWidget(QLabel('Cada'));self.speed=QSpinBox();self.speed.setRange(250,5000);self.speed.setSingleStep(250);self.speed.setValue(500);self.speed.setSuffix(' ms');row.addWidget(self.speed)
        row.addStretch();layout.addLayout(row)
        self.slider=QSlider(Qt.Horizontal);self.slider.setRange(0,0);layout.addWidget(self.slider)
        self.frame_summary=QLabel('Calcule primero un episodio.');self.frame_summary.setWordWrap(True);layout.addWidget(self.frame_summary)
        self.note=QLabel('Las pérdidas P₀ son precipitación no convertida en escorrentía directa (infiltración y demás abstracciones). '
            'Los rásteres muestran generación local, no lámina hidráulica propagada. El símbolo del cierre muestra el caudal enrutado.')
        self.note.setWordWrap(True);layout.addWidget(self.note)
        layout.addStretch()
        self.timer=QTimer(self);self.timer.timeout.connect(self.advance)
        self.speed.valueChanged.connect(self.timer.setInterval)
        self.slider.valueChanged.connect(self.update_frame)
        self.method.currentIndexChanged.connect(self._method_changed)
        self.variable.currentIndexChanged.connect(self.update_frame)
        self.project.layersRemoved.connect(self._layers_removed)
        self.set_result(None,None,None)

    def set_result(self,result,context,grid):
        self.close_map()
        if result is not None and 'modclark_ki' not in result['methods']:result=None
        self.result=result;self.context=context;self.grid=grid;self._display_grid=grid
        self._routed=None;self._variable_method=None
        self._cumulative=np.cumsum(result['rain']) if result is not None else None
        self.method.blockSignals(True);self.slider.blockSignals(True)
        self.method.clear()
        if result is not None:
            self.method.addItem(NAMES['modclark_ki'],'modclark_ki')
            self.slider.setRange(0,len(result['rain'])-1);self.slider.setValue(0)
        else:self.slider.setRange(0,0)
        self.method.blockSignals(False);self.slider.blockSignals(False)
        self.open_map.setEnabled(result is not None);self.slider.setEnabled(result is not None)
        self.method.setEnabled(result is not None);self.variable.setEnabled(result is not None)
        for button in (self.play,self.home,self.loop,self.record):button.setEnabled(result is not None)
        self.stop.setEnabled(False)
        if result is not None:
            self.stride.setValue(1)
            self._method_changed()
        else:self.frame_summary.setText('Calcule ModClark distribuido para activar la animación.')

    def _method_changed(self,*_):
        method=self.method.currentData()
        if method!=self._variable_method:
            self._variable_method=method
            self._routed=None
            self.variable.blockSignals(True)
            self.variable.clear()
            if method=='modclark_ki':
                for title,key in ROUTED_VARIABLES:
                    if key!='routed_q':continue
                    self.variable.addItem(title.replace('en K ','en Kᵢ '),key)
                for title,key in VARIABLES:
                    self.variable.addItem(title.replace('Escorrentía ','Escorrentía generada '),key)
            else:
                for title,key in VARIABLES:self.variable.addItem(title,key)
            self.variable.blockSignals(False)
        self.update_frame()

    def _layers_removed(self,ids):
        if self._rendering:return
        if self._raster_id in ids or self._point_id in ids:
            self.pause()
            self._remove_chart()
            self.frame_summary.setText('El usuario retiró una capa de animación. Pulse Mostrar en QGIS para crearla de nuevo.')
            # Do not recreate any layer without an explicit request.
            if self._raster_id in ids:self._raster_id=None
            if self._point_id in ids:self._point_id=None

    def _group(self):
        root=self.project.layerTreeRoot()
        return root.findGroup('HidroCAUMAX · Animación Clark-ModClark') or root.insertGroup(0,'HidroCAUMAX · Animación Clark-ModClark')

    def _add(self,layer,group,index=0):
        from .layer_order import EXPORT_OWNER_PROPERTY
        layer.setCustomProperty(EXPORT_OWNER_PROPERTY,'HidroCAUMAX')
        layer.setCustomProperty('HidroCAUMAX/clark_modclark',True)
        self.project.addMapLayer(layer,False);node=group.insertLayer(index,layer);node.setExpanded(False)
        return layer.id()

    def show_map(self,*_):
        if self.result is None:return
        try:
            self.close_map()
            self._display_grid=self.grid
            if self._display_grid is None:
                self._display_grid,_=schematic_hec_grid(self.context.analysis,self.result['tc_h'])
            # Active MDT is deliberately loaded only on explicit request.
            group=self._group()
            dem=self.context.dem_path
            if dem:
                existing=next((l for l in self.project.mapLayers().values()
                    if isinstance(l,QgsRasterLayer) and l.source().split('|',1)[0]==dem),None)
                if existing is None:
                    layer=QgsRasterLayer(dem,'HidroCAUMAX · MDT de la animación')
                    if layer.isValid():self._add(layer,group,group.children().__len__())
            self._temp=TemporaryDirectory(prefix='hidroclark-animation-')
            self._make_point(group)
            self._render_frame()
            from qgis.utils import iface
            if iface is not None:
                from .clark_hydrograph import OutletChart
                self._chart=OutletChart(iface.mapCanvas(),self)
        except Exception as error:
            self.close_map();QMessageBox.warning(self,'Animación en QGIS',str(error))

    def _make_point(self,group):
        crs=QgsCoordinateReferenceSystem();crs.createFromWkt(self.context.analysis.crs_wkt)
        layer=QgsVectorLayer('Point','HidroCAUMAX · Cierre · caudal medio del intervalo','memory');layer.setCrs(crs)
        provider=layer.dataProvider()
        provider.addAttributes([QgsField('caudal',QVariant.Double),QgsField('etiqueta',QVariant.String)])
        layer.updateFields();f=QgsFeature(layer.fields())
        a=self.context.analysis;f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(a.outlet_x,a.outlet_y)))
        f.setAttributes([0.,'Q = 0 m³/s']);provider.addFeatures([f]);layer.updateExtents()
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
            {'name':'circle','color':'#135eae','outline_color':'#ffffff','outline_width':'0.5','size':'4'})))
        settings=QgsPalLayerSettings();settings.fieldName='etiqueta'
        fmt=QgsTextFormat();fmt.setSize(10);fmt.setColor(QColor('#153f69'));settings.setFormat(fmt)
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings));layer.setLabelsEnabled(True)
        self._point_id=self._add(layer,group)

    def update_frame(self,*_):
        if self.result is None:return
        i=self.slider.value();m=self.method.currentData()
        if m not in self.result['methods']:return
        variable=self.variable.currentData() or ''
        if variable.startswith(('routed_','translated_')):
            storage='Kᵢ = C · tᵢ'
            self.note.setText(f'ModClark distribuido con P₀ por celda, retardo D8 y {storage}. '
                'Los valores enrutados se atribuyen a la celda de origen; la suma de caudales por celda reproduce Q en el cierre. '
                'La escorrentía trasladada es la entrada al almacenamiento; no es una simulación hidráulica del cauce.')
        else:
            self.note.setText('Las pérdidas P₀ son precipitación no convertida en escorrentía directa (infiltración y demás abstracciones). '
                'Los rásteres muestran generación local, no lámina hidráulica propagada. El símbolo del cierre muestra el caudal enrutado.')
        data=self.result['methods'][m];dt=self.result['event'].step_seconds
        end=self.result['event'].start+timedelta(seconds=(i+1)*dt)
        self.frame_summary.setText(f'{end:%d/%m/%Y %H:%M:%S} · intervalo {i+1}/{len(self.result["rain"])} · '
            f'Lluvia = {_fmt(self.result["rain"][i])} mm · Q = {_fmt(data["q"][i])} m³/s · '
            f'{"P₀ distribuido · D8 + Kᵢ" if m=="modclark_ki" else "P₀ medio uniforme"}')
        if variable=='routed_q':
            self.frame_summary.setText(self.frame_summary.text()+' · Σ aportaciones de las celdas = Q del cierre')
        self.frameChanged.emit(i)
        if self._raster_id and self._point_id and not self._rendering:
            if self.project.mapLayer(self._raster_id) and self.project.mapLayer(self._point_id):
                try:self._render_frame()
                except Exception as error:self.pause();self.frame_summary.setText('Error de animación: '+str(error))

    def _render_frame(self):
        if self._rendering or self._temp is None:return
        self._rendering=True
        try:
            r=self.result;grid=self._display_grid;i=self.slider.value();method=self.method.currentData()
            variable=self.variable.currentData()
            routed=method=='modclark_ki' and variable.startswith(('routed_','translated_'))
            unit=UNITS.get(variable,'mm')
            if routed:
                if self._routed is None:self._routed=ModClarkFrames(r,self.grid,method)
                data=self._routed.frame(i,variable,NODATA)
            elif method=='modclark_ki':
                if self.grid is None or self.grid.po is None:raise ValueError('Falta el ráster P₀ distribuido.')
                po=np.where(grid.mask,grid.po,0.)
            else:po=float(r['po_mean_mm'])
            if not routed:data=spatial_frame(r['rain'],self._cumulative,po,grid.mask,i,variable)
            self._counter+=1
            path=Path(self._temp.name)/f'frame-{self._counter}.tif'
            _write(path,grid,data,gdal.GDT_Float32,NODATA,self.variable.currentText(),unit)
            layer=self.project.mapLayer(self._raster_id) if self._raster_id else None
            name='HidroCAUMAX · '+self.variable.currentText()+' · '+NAMES[method]
            if layer is None:
                layer=QgsRasterLayer(str(path),name)
                if not layer.isValid():raise ValueError('No se pudo abrir el fotograma.')
                self._raster_id=self._add(layer,self._group(),1)
            else:
                layer.setDataSource(str(path),name,'gdal',QgsDataProvider.ProviderOptions())
                if not layer.isValid():raise ValueError('No se pudo actualizar el fotograma.')
            maximum=self._routed.legend_max(variable) if routed else max(.001,float(self._cumulative[-1] if variable.endswith('_cum') else r['rain'].max()))
            decimals=max(2,min(12,2-int(math.floor(math.log10(maximum))))) if routed else 2
            colors=('#e2f6e8','#39ac66','#00552c') if variable.startswith('loss') else ('#e1f3ff','#3197df','#073d96')
            ramp=QgsColorRampShader(0.,maximum)
            ramp.setColorRampType(QgsColorRampShader.Interpolated)
            ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(v,QColor(c),_fmt(v,decimals)+' '+unit)
                                       for v,c in zip((0.,maximum/2,maximum),colors)])
            shader=QgsRasterShader(0.,maximum);shader.setRasterShaderFunction(ramp)
            renderer=QgsSingleBandPseudoColorRenderer(layer.dataProvider(),1,shader);renderer.setOpacity(.72)
            layer.setRenderer(renderer);layer.triggerRepaint()
            old=self._file;self._file=path
            if old:
                try:old.unlink(missing_ok=True)
                except OSError:pass
            point=self.project.mapLayer(self._point_id)
            if point:
                q=float(r['methods'][method]['q'][i]);peak=max(.001,float(r['methods'][method]['peak_m3s']))
                f=next(point.getFeatures())
                point.dataProvider().changeAttributeValues({f.id():{0:q,1:'Q = '+_fmt(q)+' m³/s'}})
                point.renderer().symbol().setSize(3+12*math.sqrt(max(0.,q/peak)))
                point.triggerRepaint()
            if self._chart:self._chart.update()
        finally:self._rendering=False

    def advance(self):
        if self.result is None:self.pause();return
        if self.loop.isChecked() and self.slider.value()==self.slider.maximum():
            self.slider.setValue(0)
            return
        i=min(self.slider.maximum(),self.slider.value()+self.stride.value())
        self.slider.setValue(i)
        if i>=self.slider.maximum() and not self.loop.isChecked():self.pause()

    def toggle(self,*_):
        if self.timer.isActive():self.pause();return
        if self.result is None:return
        if self.slider.value()==self.slider.maximum():self.slider.setValue(0)
        self.timer.start(self.speed.value());self.play.setText('Pausa');self.stop.setEnabled(True)

    def pause(self,*_):
        self.timer.stop();self.play.setText('Reproducir');self.stop.setEnabled(False)

    def rewind(self,*_):
        self.pause()
        self.slider.setValue(0)

    def _remove_chart(self):
        if self._chart:
            self._chart.hide()
            self._chart.deleteLater()
            self._chart=None

    def record_mp4(self,*_):
        if self.result is None:return
        from .clark_video import save_mp4
        from .clark_hydrograph import video_frame
        self.pause()
        name,_=QFileDialog.getSaveFileName(self,'Grabar un ciclo de ModClark','ModClark.mp4',
            'Vídeo MP4 (*.mp4)',options=QFileDialog.DontConfirmOverwrite)
        if not name:return
        dest=Path(name if name.lower().endswith('.mp4') else name+'.mp4')
        if dest.exists() and QMessageBox.question(self,'Grabar MP4','¿Reemplazar '+dest.name+'?',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        if not self._point_id or not self._raster_id:self.show_map()
        if not self._point_id or not self._raster_id:return
        old=self.slider.value()
        last=self.slider.maximum()
        indices=list(range(0,last,self.stride.value()))+[last]
        progress=QProgressDialog('Grabando ModClark…','Cancelar',0,len(indices),self)
        progress.setWindowModality(Qt.ApplicationModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        def frames():
            for n,i in enumerate(indices):
                progress.setValue(n)
                if progress.wasCanceled():raise InterruptedError
                previous=self.slider.blockSignals(True)
                self.slider.setValue(i)
                self.slider.blockSignals(previous)
                self._rendering=True
                try:self.update_frame()
                finally:self._rendering=False
                self._render_frame()
                yield video_frame(self,i)
        try:
            save_mp4(dest,frames(),self.speed.value())
        except InterruptedError:pass
        except Exception as error:QMessageBox.warning(self,'Grabar MP4',str(error))
        finally:
            progress.close();progress.deleteLater()
            self.slider.setValue(old)
            self.update_frame()

    def close_map(self):
        self._remove_chart()
        self.pause()
        self._rendering=True
        try:
            ids=[i for i in (self._point_id,self._raster_id) if i and self.project.mapLayer(i)]
            if ids:self.project.removeMapLayers(ids)
            self._point_id=self._raster_id=None;self._file=None
            if self._temp is not None:
                try:self._temp.cleanup()
                except OSError:pass
                self._temp=None
        finally:self._rendering=False

    def dispose(self):
        self.close_map()
        try:self.project.layersRemoved.disconnect(self._layers_removed)
        except (TypeError,RuntimeError):pass
