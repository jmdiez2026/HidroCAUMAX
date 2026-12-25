"""One active P0 source, four independent results and two land-cover panels."""
from pathlib import Path
from functools import lru_cache
from threading import Lock
from time import monotonic
from uuid import uuid4
from qgis.PyQt.QtCore import Qt, QSize, QTimer, QSignalBlocker
from qgis.PyQt.QtWidgets import (QCheckBox,QDialog,QFileDialog,QGroupBox,QHBoxLayout,QLabel,
    QMenu,QMessageBox,QPushButton,QSpinBox,QToolButton,QVBoxLayout,QWidget)
from qgis.core import QgsProject,QgsRasterLayer
from .clc2000_widget import Clc2000Widget
from .po_soil_widget import BUSY_STYLE, PoProgressLabel
from .internal_po_widget import InternalPoTable,detail_button,style_adjust_button
from .internal_po_interpretation import interpret_internal_po


@lru_cache(maxsize=2048)
def _automatic_rule(key):
    # The complete immutable key includes the evidence and its provenance.
    # Manual approvals are validated separately against the source digest.
    from .siose_wfs_auxiliary import context_info, recommend
    return recommend(key[0], context_info(key))


class _WfsProgress:
    """Worker counters read by the GUI timer, without widget access in workers."""
    def __init__(self):
        self.lock = Lock()
        self.start = self.since = monotonic()
        self.phase = 'cache'
        self.times = {}
        self.count = self.tiles = self.cached = self.percent = 0
        self.pages = self.records = self.resumed = 0

    def page_read(self, received, *, cached=False):
        # Called by concurrent readers. Raw records may repeat across tiles,
        # so they are not the unique polygon count or an area percentage.
        with self.lock:
            self.pages += 1
            self.records += received
            self.resumed += int(cached)

    def reporter(self, task, fraction=1.):
        def progress(value):
            if value <= 90:
                self.update('tiles', percent=round(value*100/90))
            elif value == 100:
                self.update('clip')
            task.setProgress(fraction*value)
        progress.details = self.update
        progress.page_read = self.page_read
        return progress

    def update(self, phase, count=None, tiles=None, cached=None, percent=None):
        with self.lock:
            if phase != self.phase:
                now = monotonic()
                self.times[self.phase] = self.times.get(self.phase, 0.) + now-self.since
                self.phase, self.since = phase, now
            if count is not None:
                self.count = count
            if tiles is not None:
                self.tiles, self.cached = tiles, cached
            if percent is not None:
                self.percent = percent

    def display(self):
        names = {'cache':'Caché', 'tiles':'Teselas WFS', 'auxiliary':'Fuentes auxiliares',
                 'clip':'Recorte', 'rules':'Equivalencias', 'raster':'Ráster P₀'}
        with self.lock:
            now = monotonic()
            times = dict(self.times)
            times[self.phase] = times.get(self.phase, 0.) + now-self.since
            label = names[self.phase]
            elapsed = int(now-self.start)
            polygons = '1 polígono' if self.count == 1 else f'{self.count} polígonos'
            if self.phase == 'tiles':
                if self.pages:
                    pages = '1 página' if self.pages == 1 else f'{self.pages} páginas'
                    label = f'WFS · {pages}'
                    if self.tiles:
                        label += f' · {self.percent} % verificado'
                    polygons = f'{self.records} registros leídos'
                elif self.tiles:
                    label += f' {self.percent} % · {self.tiles} verificadas ({self.cached} en caché)'
                else:
                    polygons = 'Solicitando la primera página'
            text = f'Calculando P₀ SIOSE · {label} · {polygons} · {elapsed//60:02d}:{elapsed%60:02d}'
            detail = ' · '.join(f'{names[k]}: {duration:.2f} s' for k,duration in times.items())
            if self.pages:
                detail += (f'\nPáginas leídas: {self.pages} ({self.resumed} recuperadas). '
                           f'Teselas verificadas: {self.tiles} ({self.cached} en caché). '
                           'Un recinto puede aparecer en varias teselas.')
            return text, f'Total: {now-self.start:.2f} s · {polygons}\n' + detail


def _coverage_status(inventory, label='SIOSE AR'):
    """Report union coverage, not polygon count or overlapping summed areas."""
    from .siose_layers import coverage_percent, WFS_MIN_COVERAGE
    pct = coverage_percent(inventory)
    count = len(inventory[0])
    if pct is None:
        return f'{label} · {count} polígonos · cobertura no verificable'
    warning = ' · cobertura parcial; compruebe el WFS/GeoPackage' if pct < WFS_MIN_COVERAGE else ''
    return f'{label} · {count} polígonos · cobertura {pct:.1f} %' + warning


def explanation(parent):
    box=QGroupBox('Interpretación Umbral de Escorrentía Po',parent)
    row=QVBoxLayout(box)
    row.setContentsMargins(6,4,6,5)
    label=QLabel(box)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    row.addWidget(label)
    parent.layout().addWidget(box)
    box.hide()
    return box,label


def install(w):
    panel=w._internal_panel
    from .po_comparison import install_row
    install_row(w)
    group=w.p0_group
    check=QCheckBox('HidroCAUMAX SIOSE-AR-5x5m · MDT ?x?m',group)
    check.setStyleSheet(w.po_source_checks['internal'].styleSheet())
    check.setToolTip('SIOSE AR 2017 · P₀ por superficie sobre el MDT activo. '
                     'Revise las equivalencias provisionales en Ajustar uso.')
    check.setObjectName('HidroCAUMAXPoSource_siose')
    w._po_source_group.addButton(check)
    w.po_source_checks['siose']=check
    check.toggled.connect(lambda yes:w._po_source_toggled('siose',yes))
    for name in ('label','statistics_label','coverage_label'):
        item=QLabel(group)
        item.setWordWrap(True)
        setattr(w,'po_siose_'+name,item)
    w.po_siose_coverage_label.hide()
    w.siose_widget=box=Clc2000Widget(w)
    box.setObjectName('HidroCAUMAXSioseAR')
    box.setTitle('Usos del suelo SIOSE-AR (1:1.000-5.000)')
    box.transparency.slider.setObjectName('HidroCAUMAXTransparencySioseAR')
    box.transparency.slider.setAccessibleName('Transparencia de SIOSE AR')
    box.clip_button.setToolTip('Consultar polígonos y porcentajes del WFS oficial SIOSE AR 2017 y recortar a la cuenca.')
    box.export_button.setToolTip('Exportar la copia vectorial de trabajo a GeoPackage.')
    box.wms_button.setDefaultAction(None)
    box.wms_button.setMenu(None)
    box.wms_button.setText('Abrir WMS')
    box.wms_button.setIcon(w.clc2000_widget.wms_button.icon())
    box.wms_button.setToolTip('WMS IGN multiescala. SIOSE AR se visualiza a escalas de detalle.')
    box.wms_button.setObjectName('HidroCAUMAXSioseWms')
    box.set_source_link('SIOSE AR · IGN', 'https://www.siose.es/')
    box.set_status('Fuente: SIOSE AR · IGN')
    layout=w.layout()
    i=layout.indexOf(w.clc2000_widget)
    layout.removeWidget(w.clc2000_widget)
    pair=QHBoxLayout()
    pair.setSpacing(6)
    pair.addWidget(w.clc2000_widget,1)
    pair.addWidget(box,1)
    layout.insertLayout(i,pair)
    w.siose_controls=SioseControls(w)
    box.use_combined_table(w.siose_controls.table)
    for ref in panel.references.values():
        w._soil_groups_layout.addWidget(ref,0,0,1,3)
        ref.interpretation_box,ref.interpretation=explanation(ref)
        ref.height_changed.connect(lambda r=ref:refresh_reference(r))
        ref.height_changed.connect(w._fit_internal_height,Qt.QueuedConnection)


def refresh_reference(ref):
    stats=ref._context[1] if ref._context else None
    rows=ref.table._rows
    message=''
    if stats and rows:
        low=min(r['po'] for r in rows)
        high=max(r['po'] for r in rows)
        first=sum(r['percent'] for r in rows if r['po']==low)
        def fmt(v):
            return f'{v:.2f}'.replace('.',',')
        message=(f"{ref._title} · P₀ medio {fmt(stats['mean_mm'])} mm sobre el "
                 f"{fmt(100*stats['valid_fraction'])} % de la cuenca. "
                 f"El umbral mínimo de {fmt(low)} mm ocupa el {fmt(first)} % de la cuenca. "
                 f"El máximo es {fmt(high)} mm.")
        if any(r.get('internal_po') is not None for r in rows):
            message+=' Los usos y grupos corresponden al cruce auxiliar con CLC2000 y HYSOGs.'
        else:
            message+=' El ráster por sí solo no identifica los usos ni los grupos hidrológicos.'
    ref.interpretation.setText(message)
    ref.interpretation_box.setVisible(bool(message))


class SioseTable(InternalPoTable):
    def _fit(self):
        super()._fit()
        if self.item(0,1):
            self.item(0,1).setText('Uso del suelo CLC equivalente')

    def _tooltip(self,row,column):
        return f"Pulse para destacar en QGIS · {row['description']} · SNCZI {row['code']} · {row['po']:.3f} mm"


class SioseControls:
    def __init__(self,w):
        self.w=w
        self.box=w.siose_widget
        self.controller=None
        self.key=self.path=self.inventory=self.ring=None
        self.ids={}
        self.project=QgsProject.instance()
        self.recheck=None
        self.raster_editor=None
        self.auto_task=None
        self.preview_task=None
        self.auto_key=None
        self.auto_status=''
        self.approved_log=None
        self.wfs_cache_path=None
        self.vector_edited=False
        self.wfs_clock=QTimer(w)
        self.wfs_clock.setInterval(1000)
        self.wfs_clock.timeout.connect(self._display_progress)
        self.auto_timer=QTimer(w)
        self.auto_timer.setSingleShot(True)
        self.auto_timer.timeout.connect(self.auto_recalculate)
        self.style=None
        bar=QWidget(w.p0_group)
        stack=QVBoxLayout(bar)
        stack.setContentsMargins(0,1,0,0)
        stack.setSpacing(2)
        row=QHBoxLayout()
        stack.addLayout(row)
        row.setSpacing(2)
        w._po_action_bars['siose']=bar
        w._po_action_rows['siose']=row
        self.buffer=QCheckBox('Buffer',bar)
        self.distance=QSpinBox(bar)
        self.distance.setRange(1,10000)
        self.distance.setValue(500)
        self.distance.setSuffix(' m')
        self.distance.setEnabled(False)
        self.buffer.toggled.connect(self.distance.setEnabled)
        for key in ('clip','edit','ramp','export'):
            other=getattr(w,'po_internal_'+key+'_button')
            button=QPushButton(other.icon(),other.text(),bar)
            button.setAutoDefault(False)
            button.setIconSize(other.iconSize())
            button.setStyleSheet(other.styleSheet())
            row.addWidget(button)
            w._po_buttons.append(button)
            setattr(self,key,button)
            if key=='clip':
                row.addWidget(self.buffer)
                row.addWidget(self.distance)
        row.addStretch()
        w._po_action_controls['siose']=(self.clip,self.buffer,self.distance,self.edit,self.ramp,self.export)
        self.clip.setToolTip('Calcular y recortar P₀ con el inventario SIOSE AR revisado.')
        self.edit.setToolTip('Editar los valores de P₀ del GeoTIFF celda a celda.')
        from .po_style import ramp_labels
        menu=QMenu(self.ramp)
        for k,title in ramp_labels('po_internal'):
            menu.addAction(title).triggered.connect(lambda _,key=k:self.call(self.recolor,key))
        menu.addSeparator()
        menu.addAction('Escala común de P₀…').triggered.connect(lambda *_: self.call(self.choose_common_scale))
        self.ramp.setMenu(menu)
        self.panel=QWidget(w.p0_group)
        layout=QVBoxLayout(self.panel)
        layout.setContentsMargins(0,0,0,0)
        heading=QHBoxLayout()
        self.title=label=QLabel('HidroCAUMAX SIOSE-AR-5x5m · MDT ?x?m',self.panel)
        label.setWordWrap(True)
        label.setStyleSheet('font-weight:bold')
        heading.addWidget(label,1)
        self.details=detail_button(self.panel,'SIOSE AR',expanded=True)
        self.details.hide()
        self.calculate=w._internal_panel.siose_button
        self.calculate.setText('Ajustar uso')
        self.calculate.setToolTip('Revisar las equivalencias de las cubiertas SIOSE AR con SNCZI.')
        style_adjust_button(self.calculate)
        self.calculate.hide()
        self.info_button=QToolButton(self.panel)
        from qgis.PyQt.QtWidgets import QStyle
        self.info_button.setIcon(self.panel.style().standardIcon(QStyle.SP_MessageBoxInformation))
        size=round(.9*(self.info_button.fontMetrics().height()+4))
        icon=round(.9*self.info_button.iconSize().height())
        self.info_button.setFixedSize(size,size)
        self.info_button.setIconSize(QSize(icon,icon))
        self.info_button.setToolTip('Consultar tabla de equivalencias CODIIGE / SIOSE AR / CLC–SNCZI')
        self.info_button.clicked.connect(lambda _:self.call(self.show_equivalences))
        heading.addWidget(self.info_button)
        layout.addLayout(heading)
        self.table=SioseTable(self.panel)
        self.table.setObjectName('HidroCAUMAXSioseTable')
        self.details.toggled.connect(self.table.setVisible)
        self.table.height_changed.connect(w._fit_internal_height,Qt.QueuedConnection)
        layout.addWidget(self.table)
        self.status=PoProgressLabel(self.panel)
        self.status.setWordWrap(True)
        note_row=QHBoxLayout()
        note_row.setContentsMargins(0,0,0,0)
        note_row.addWidget(self.status,1)
        self.retry=QPushButton('Reintentar P₀',self.panel)
        self.retry.setAutoDefault(False)
        self.retry.setToolTip('Reanudar la descarga WFS desde las páginas y teselas completas y volver a calcular P₀.')
        self.retry.clicked.connect(lambda _:self.call(self.retry_auto))
        self.retry.hide()
        note_row.addWidget(self.retry,0,Qt.AlignRight|Qt.AlignTop)
        note_row.addWidget(self.calculate,0,Qt.AlignRight|Qt.AlignTop)
        layout.addLayout(note_row)
        self.coverage_row=QWidget(self.panel)
        cr=QHBoxLayout(self.coverage_row);cr.setContentsMargins(0,0,0,0)
        self.coverage_map=QPushButton('Ver celdas sin P₀',self.coverage_row)
        self.coverage_map.setAutoDefault(False)
        self.coverage_map.setToolTip('Mostrar en QGIS la causa principal de cada celda sin P₀ de SIOSE AR.')
        self.coverage_map.clicked.connect(lambda _:self.call(self.show_coverage_map))
        cr.addWidget(self.coverage_map)
        self.partial_approval=QPushButton('Autorizar media parcial',self.coverage_row)
        self.partial_approval.setAutoDefault(False)
        self.partial_approval.clicked.connect(lambda _:self.call(self.toggle_partial_approval))
        cr.addWidget(self.partial_approval);cr.addStretch()
        layout.addWidget(self.coverage_row);self.coverage_row.hide()
        self.explain,self.text=explanation(self.panel)
        w._soil_groups_layout.addWidget(self.panel,0,0,1,3)
        self.panel.hide()
        bar.hide()

    def connect_controller(self,c):
        self.controller=c
        self.parent=c.dialog
        for button,method in ((self.box.wms_button,self.wms),(self.box.clip_button,lambda:self.load(automatic=True,recalculate=True)),
                              (self.box.edit_button,self.vector_edit),(self.box.export_button,self.vector_export),
                              (self.clip,self.recortar),(self.calculate,self.run),
                              (self.edit,self.raster_edit),(self.export,self.raster_export)):
            button.clicked.connect(lambda _,fn=method:self.call(fn))
        menu=QMenu(self.box.wms_button)
        refresh=menu.addAction('Reconsultar WFS sin caché')
        refresh.triggered.connect(lambda _:self.call(lambda:self.load(automatic=True, refresh_wfs=True, recalculate=True)))
        menu.addSeparator()
        self.native_open_action=menu.addAction('Abrir GeoPackage SIOSE AR…')
        self.native_open_action.triggered.connect(lambda _:self.call(lambda:self.use_native(False)))
        self.native_download_action=menu.addAction('Descargar GeoPackage oficial…')
        self.native_download_action.triggered.connect(lambda _:self.call(lambda:self.use_native(True)))
        self.box.wms_button.setMenu(menu)
        self.wfs_refresh_action=refresh
        self.box.buffer_changed.connect(self.show_ring)
        self.buffer.toggled.connect(self.show_buffer)
        self.distance.editingFinished.connect(self.show_buffer)
        self.w.po_source_changed.connect(self.selected)
        self.w.po_soil_changed.connect(self.soil_changed)

    def soil_changed(self, choice):
        self.cancel_auto()
        if self.recheck:
            self.recheck[1].cancel()
            self.recheck=None
        if self.preview_task:
            self.preview_task.cancel()
            self.preview_task = None
        self.remove_coverage_map()
        self.auto_key=None
        self.auto_status=''
        with QSignalBlocker(self.buffer):
            self.buffer.setChecked(False)
        if self.w.selected_po_source()=='siose':
            self.schedule_auto()

    def call(self,fn,*args):
        try:
            return fn(*args)
        except Exception as exc:
            QMessageBox.warning(self.parent,'SIOSE AR',str(exc))

    def selected(self,source):
        highlight=getattr(self.parent,'_internal_po_highlight',None)
        if highlight:
            highlight.clear()
        if source not in ('internal','siose') or self.w._busy:
            return
        prefix='po_'+source
        record=self.w._state.get(prefix+'_result')
        if not record:
            if source=='siose' and not self.schedule_auto():
                self.status.setText('Esperando MDT y grupos hidrológicos para consultar SIOSE AR 2017.')
            return
        path=Path(record['source_path'])
        if not path.is_file() or not path.with_suffix('.classes.tif').is_file():
            return  # Keep the saved, offline breakdown.
        from qgis.core import QgsApplication,QgsTask
        from qgis.PyQt import sip
        from .internal_po import internal_po_statistics
        from .po_reference_breakdown import _edit,_changes
        analysis=self.parent.analysis
        def recalculate(task):
            grid=_edit(analysis,record,'po_internal')
            changes={}
            if grid is not None:
                h,w=grid.valid.shape
                y,x=grid.origin
                changes={(r+y,c+x):v for r,c,v in _changes(grid,x,y,w,h)}
            return internal_po_statistics(analysis,path,overrides=changes,cancelled=task.isCanceled)
        def finished(error,result=None):
            if (sip.isdeleted(self.w) or self.controller._disposed or not self.recheck
                    or self.recheck[1] is not job):
                return
            self.recheck=None
            state=self.w.snapshot()
            if (not state or self.parent.analysis is not analysis or state['po_source']!=source
                    or state.get(prefix+'_result')!=record):
                return
            if error or not result:
                message='No se pudo actualizar la tabla. Se conserva el último resultado. '+str(error or '')
                if source=='siose':
                    self.status.setText(message)
                else:
                    self.w.set_internal_po_status(message)
                return
            stats=dict(record)
            for key,value in result['stats'].items():
                if key!='notes':
                    stats[key]=value
            state[prefix+'_result']=stats
            state.setdefault(prefix+'_info',{})['rows']=result['rows']
            from .basin_hydrology_widget import _normalise
            self.w._apply(_normalise(state))
        job=QgsTask.fromFunction('HidroCAUMAX · Recalcular P₀',recalculate,on_finished=finished)
        self.recheck=source,job
        if not QgsApplication.taskManager().addTask(job):
            self.recheck=None

    def refresh(self,state):
        w=self.w
        a=w._analysis
        key=(state.get('basin_fingerprint'),getattr(a,'cell_width',None),getattr(a,'cell_height',None))
        if self.key!=key:
            if self.raster_editor is not None:
                self.raster_editor.reject()
            self.cancel_auto()
            self.detach_preview()
            with QSignalBlocker(self.buffer):
                self.buffer.setChecked(False)
            self.auto_key=None
            self.auto_status=''
            self.inventory=self.ring=self.path=None
            self.key=key
            for name in ('po','vector','ring'):
                old=self.layer(name)
                if old and not old.isEditable():
                    node=self.project.layerTreeRoot().findLayer(old.id())
                    if node:
                        node.setItemVisibilityChecked(False)
                self.ids.pop(name,None)
            self.box.buffer_check.setChecked(False)
            self.box.edit_button.setText('Editar capa')
            self.box.set_status('Fuente: SIOSE AR · IGN')
        info=state.get('po_siose_info',{})
        if info.get('wfs_cache_path'):
            self.wfs_cache_path=info['wfs_cache_path']
        if info.get('log'):
            if self.approved_log != info['log']:
                try:
                    from .siose_ar_dialog import read_approved_rules
                    record,_,_=read_approved_rules(info['log'])
                    self.vector_edited=record.get('vector_edited',False) is True
                except (OSError,ValueError,TypeError,KeyError):
                    pass
            self.approved_log=info['log']
        if info and tuple(info.get('resolution',()))!=key[1:]:
            state.pop('po_siose_result',None)
            state.pop('po_siose_info',None)
            info={}
        stats=state.get('po_siose_result')
        active=w.selected_po_source()
        w._refresh_po_statistics(stats if active=='siose' else None,w.po_siose_label,w.po_siose_statistics_label,w.po_siose_coverage_label)
        w._internal_panel.setVisible(active=='internal')
        self.panel.setVisible(active=='siose')
        for name,ref in w.po_reference_panels.items():
            ref.setVisible(name==active)
        rows=info.get('rows',[])
        self.table.set_rows(rows)
        self.table.item(0,1).setText('Uso del suelo CLC equivalente')
        self.table.setVisible(bool(rows) and self.details.isChecked())
        self.text.setText(interpret_internal_po(stats,info))
        self.explain.setVisible(bool(self.text.text()))
        self.status.setText((info.get('equivalence_notice') or 'Las mezclas se desglosan por superficie. El mapa señala el polígono compartido.') if stats else
                            self.auto_status or 'Consultando el WFS oficial SIOSE AR 2017…')
        from .siose_coverage import issue,approved
        coverage_issue=issue(w.po_soil_choice(),info,stats) if active=='siose' else ''
        if coverage_issue:
            disposition='Media parcial autorizada por el usuario.' if approved(w.po_soil_choice(),info,stats) else 'Media parcial no aplicada al Método Racional ni a Clark hasta autorización expresa.'
            self.status.setText(self.status.text()+' · '+coverage_issue+' · '+disposition)
        if active!='siose' or not stats:
            self.remove_coverage_map()
        elif self.layer('diagnostic') and Path(self.layer('diagnostic').source().split('|',1)[0]).resolve() != Path(stats['source_path']).with_suffix('.classes.tif').resolve():
            self.remove_coverage_map()
        self.actions(state)
        if self.recheck and self.recheck[0]!=active:
            self.recheck[1].cancel()
            self.recheck=None
        if active!='siose':
            if self.raster_editor is not None:
                self.raster_editor.reject()
            self.cancel_auto()
            self.auto_key=None
        elif not stats:
            self.schedule_auto()
            self.actions(state)

    def _display_progress(self, *_):
        if self.auto_task is not None and self.wfs_clock.isActive():
            self.auto_status, detail = self.wfs_progress.display()
            self.status.setText(self.auto_status)
            self.status.setToolTip(detail)

    def cancel_auto(self):
        self.wfs_clock.stop()
        self.auto_timer.stop()
        if self.auto_task is not None:
            self.auto_task.cancel()
            self.auto_task=None

    def retry_auto(self):
        if (self.auto_task is not None or not self.controller or self.controller._disposed
                or self.w.selected_po_source()!='siose' or (self.w._state or {}).get('po_siose_result')):
            return
        if self.inventory and self.path and not self.wfs_cache_path:
            self.run()
            return
        self.auto_key=None
        self.auto_status='Reanudando consulta SIOSE AR y cálculo P₀…'
        self.status.setText(self.auto_status)
        self.schedule_auto()
        self.actions(self.w._state or {})

    def schedule_auto(self):
        if not self.controller or not self.w._analysis:
            return False
        if self.auto_task is None and self.auto_key!=self.key:
            self.auto_timer.start(0)
        return True

    def auto_recalculate(self):
        # A previous supervised calculation supplies the provenance. Never
        # silently choose a new SNCZI class or discard a modified cover.
        if (not self.controller or self.controller._disposed or
                self.w.selected_po_source()!='siose' or
                (self.w._state or {}).get('po_siose_result') or self.auto_key==self.key):
            return
        parent=self.parent
        if (self.w._busy or getattr(parent,'_resolution_pending',False) or
                getattr(parent,'_surface_pending',False) or getattr(parent,'_saving_project',False)):
            self.auto_timer.start(250)
            return
        analysis=parent.analysis
        if analysis is None or not getattr(parent,'_surface_valid',False):
            return
        if not self.approved_log:
            if self.inventory and self.path and not self.wfs_cache_path:
                self.auto_key=self.key
                self.auto_status='GeoPackage cargado: las equivalencias requieren supervisión. Pulse Ajustar uso.'
                self.status.setText(self.auto_status)
                self.actions(self.w._state or {})
                return
            self.auto_wfs()
            return
        try:
            from .siose_ar_dialog import read_approved_rules
            record,_,_=read_approved_rules(self.approved_log)
            if record.get('nomenclature','').startswith('CODIIGE'):
                self.auto_wfs()
                return
        except (OSError,ValueError,TypeError,KeyError):
            self.auto_wfs()
            return
        from qgis.PyQt import sip
        from qgis.core import QgsApplication,QgsTask
        from .siose_ar_dialog import read_approved_rules,write_approved_po
        from .siose_layers import load_pair,layer_for
        from .po_soil import inputs as soil_inputs
        from .storage_layout import results_directory
        self.auto_key=self.key
        key=self.key
        target=None
        try:
            record,approved,reasons=read_approved_rules(self.approved_log)
            # Old logs cannot attest that a vector working copy was unedited.
            if record.get('vector_edited') is not False or self.vector_edited:
                raise ValueError('Revise una vez el recorte SIOSE AR anterior antes de recalcular automáticamente.')
            path=Path(record['source'])
            dem=Path(str(parent.query.dem_path).split('|',1)[0])
            choice=self.w.po_soil_choice()
            soil=soil_inputs(parent,self.project,choice)
            if not path.is_file() or not dem.is_file() or (choice['active']=='hysogs' and
                    (not soil.get('hysogs') or not Path(soil['hysogs']).is_file())):
                raise ValueError('Se necesita el GeoPackage previamente revisado, el MDT y el criterio seleccionado.')
            source_stat=path.stat()
            if record.get('source_identity') != [source_stat.st_size,source_stat.st_mtime_ns]:
                raise ValueError('El GeoPackage ha cambiado o carece de identificación previa. Revise las equivalencias.')
            metres=self.distance.value() if self.buffer.isChecked() else 0
            context_metres=max(self.distance.value(),1)
            folder=results_directory('PoRecortes',create=True)
            folder.mkdir(parents=True,exist_ok=True)
            target=folder / f'Po_SIOSE_AR_{uuid4().hex}.tif'
            clip=target.with_suffix('.recorte.tif')
            log=target.with_suffix('.siose.json')
        except (OSError,ValueError,TypeError,KeyError) as error:
            self.auto_status=str(error)
            self.status.setText(self.auto_status)
            self.actions(self.w._state or {})
            return
        def discard():
            from .po_clip import discard_crop_output
            for file in (target,target.with_suffix('.classes.tif'),clip):
                discard_crop_output(file)
            log.unlink(missing_ok=True)
        def work(task):
            from .siose_layers import covers_request
            pair=load_pair(str(path),analysis,context_metres,task.isCanceled)
            coverage = _coverage_status(pair[0])
            if not covers_request(pair,metres):
                return pair,None,0,coverage
            ring=pair[1] if metres else None
            keys=set(pair[0][2]) | (set(ring[2]) if ring else set())
            from .siose_wfs import has_user_evidence, needs_justification
            from .siose_ar import native_review_required
            missing=keys-approved.keys()
            missing.update(k for k in keys if (k[0] in (105,423) or native_review_required(k) or needs_justification(k[0],approved.get(k)))
                           and not has_user_evidence(reasons.get(k,'')))
            if missing:
                return pair,None,len(missing),coverage
            result=write_approved_po(analysis,dem,soil,str(path),pair[0],ring,
                {k:approved[k] for k in keys},{k:reasons[k] for k in keys},target,metres,task.isCanceled,soil_choice=choice)
            return pair,result,0,coverage
        def finished(error,result=None):
            if (sip.isdeleted(self.w) or self.controller._disposed or self.auto_task is not job or
                    self.key!=key or self.parent.analysis is not analysis or self.w.selected_po_source()!='siose'):
                discard()
                return
            self.auto_task=None
            if error or not result:
                discard()
                self.auto_status='No se pudo recalcular el P₀ SIOSE AR: '+str(error or 'cancelado')
            else:
                pair,stats,missing,coverage=result
                try:
                    self.path,self.metres=str(path),context_metres
                    self.inventory,self.ring=pair
                    self.publish('vector',layer_for(pair[0],analysis,'HidroCAUMAX · SIOSE AR · Cuenca'))
                    self.box.set_status(coverage)
                    self.box.buffer_check.setToolTip(f'Franja exterior de {context_metres} m. Se excluye de la media.')
                    if missing:
                        self.auto_status=f'{missing} combinaciones SIOSE AR requieren supervisión. Pulse Calcular / ajustar uso.'
                    elif stats is None:
                        discard()
                        self.auto_status='Cobertura del GeoPackage insuficiente o no verificable (<99 %). Revise el recorte y las provincias.'
                    else:
                        self.auto_status=''
                        self.accept_result(stats,metres,clip,log)
                        return
                except (ValueError,RuntimeError,OSError) as exc:
                    discard()
                    self.auto_status=str(exc)
            self.status.setText(self.auto_status)
            self.actions(self.w._state or {})
        job=QgsTask.fromFunction('HidroCAUMAX · Recalcular P₀ SIOSE AR',work,on_finished=finished)
        self.auto_task=job
        self.auto_status='Recalculando P₀ SIOSE AR con las equivalencias supervisadas…'
        self.status.setText(self.auto_status)
        self.actions(self.w._state or {})
        if not QgsApplication.taskManager().addTask(job):
            self.auto_task=None
            self.auto_status='No se pudo iniciar el recálculo de P₀ SIOSE AR.'
            self.status.setText(self.auto_status)
            self.actions(self.w._state or {})

    def auto_wfs(self):
        """Fetch local WFS mosaics and run the same MDT-native P₀ engine as CLC."""
        from qgis.core import QgsApplication,QgsTask
        from qgis.PyQt import sip
        from .siose_wfs import candidate_rules,AUTO_PREFIXES,has_user_evidence
        from .siose_layers import wfs_pair,covers_request,layer_for
        from .siose_ar_dialog import read_approved_rules,write_approved_po,same_source
        from .po_soil import inputs as soil_inputs
        from .storage_layout import results_directory
        parent=self.parent
        analysis=parent.analysis
        if self.vector_edited:
            self.auto_status='Revise la cobertura editada antes de recalcular.'
            self.status.setText(self.auto_status)
            self.auto_key=self.key
            self.actions(self.w._state or {})
            return
        self.auto_key=self.key
        key=self.key
        dem=Path(str(parent.query.dem_path).split('|',1)[0])
        choice=self.w.po_soil_choice()
        soil=soil_inputs(parent,self.project,choice)
        if not dem.is_file() or (choice['active']=='hysogs' and
                (not soil.get('hysogs') or not Path(soil['hysogs']).is_file())):
            self.auto_status='Se necesita el MDT activo y los grupos hidrológicos seleccionados para calcular P₀ SIOSE AR.'
            self.status.setText(self.auto_status)
            self.actions(self.w._state or {})
            return
        previous,choices,reasons={}, {}, {}
        if self.approved_log:
            try:
                previous,choices,reasons=read_approved_rules(self.approved_log)
            except (OSError,ValueError,KeyError,TypeError): pass
        if not previous.get('nomenclature','').startswith('CODIIGE'):
            choices,reasons={},{}
        metres=self.distance.value() if self.buffer.isChecked() else 0
        context=metres
        folder=results_directory('PoRecortes',create=True)
        cache=results_directory('SioseWFS',create=True)
        previous_cache=self.wfs_cache_path
        target=folder/f'Po_SIOSE_AR_{uuid4().hex}.tif'
        clip=target.with_suffix('.recorte.tif')
        log=target.with_suffix('.siose.json')
        def discard():
            from .po_clip import discard_crop_output
            for file in (target,target.with_suffix('.classes.tif'),clip): discard_crop_output(file)
            log.unlink(missing_ok=True)
        tracker = _WfsProgress()
        def work(task):
            path,pair=wfs_pair(analysis,context,cache,task.isCanceled,
                               tracker.reporter(task,.85),previous_cache,upgrade=True)
            count = len(pair[0][0].keys() | pair[1][0].keys())
            tracker.update('rules', count)
            task.setProgress(90)
            # Compute the label before publishing to avoid any GEOS work in Qt.
            coverage = _coverage_status(pair[0], 'SIOSE AR 2017 WFS')
            if not covers_request(pair,metres):
                return path,pair,None,0,coverage
            ring=pair[1] if metres else None
            keys=set(pair[0][2]) | (set(ring[2]) if ring else set())
            from .siose_wfs import needs_justification
            compatible=same_source(previous,path,task.isCanceled)
            selected={}; why={}; missing=[]
            for k in keys:
                # Recompute automatic evidence for the current mask. Reuse an
                # explicit choice only on the exact same portable WFS snapshot.
                prior=reasons.get(k,'') if compatible else ''
                saved=choices.get(k) if compatible else None
                if prior.startswith(AUTO_PREFIXES) or not prior.strip():
                    saved=None
                elif saved and saved not in candidate_rules(k[0]) and not has_user_evidence(prior):
                    missing.append(k);continue
                if saved and needs_justification(k[0],saved) and not has_user_evidence(prior):
                    # An explicit but undocumented choice of a specific subtype must
                    # be reviewed, not replaced by a different default.
                    missing.append(k);continue
                if saved:
                    value,note=saved,prior
                else:
                    value,note=_automatic_rule(k)
                if not value:
                    missing.append(k);continue
                selected[k]=value
                why[k]=note
            if missing: return path,pair,None,len(missing),coverage
            tracker.update('raster')
            task.setProgress(95)
            result=write_approved_po(analysis,dem,soil,path,pair[0],ring,selected,why,target,metres,task.isCanceled,soil_choice=choice)
            return path,pair,result,0,coverage
        def finished(error,result=None):
            if not sip.isdeleted(self.w) and self.auto_task is job:
                self.wfs_clock.stop()
                self.status.setToolTip(tracker.display()[1])
            if (sip.isdeleted(self.w) or self.controller._disposed or self.auto_task is not job or
                    self.key!=key or self.parent.analysis is not analysis or self.w.selected_po_source()!='siose'):
                discard();return
            self.auto_task=None
            if error or not result:
                discard()
                self.auto_status='No se pudo calcular P₀ vía WFS SIOSE AR: '+str(error or 'cancelado')+' · También puede abrir o descargar el GeoPackage oficial desde el menú Abrir WMS.'
            else:
                path,pair,stats,missing,coverage=result
                try:
                    self.path,self.metres=str(path),context
                    self.wfs_cache_path=str(path)
                    self.inventory,self.ring=pair
                    self.publish('vector',layer_for(pair[0],analysis,'HidroCAUMAX · SIOSE AR 2017 · WFS'))
                    self.box.set_status(coverage)
                    self.box.buffer_check.setToolTip(f'Franja exterior de {context} m. Se excluye de la media.' if context else 'Sin franja descargada. Pulse Recortar en Usos del suelo SIOSE-AR para obtenerla.')
                    if missing:
                        self.auto_status=(f'{missing} coberturas CODIIGE requieren supervisión. '
                                          'Pulsa Ajustar uso para generar el ráster P₀ a partir del inventario.')
                    elif stats is None:
                        discard()
                        self.auto_status='Cobertura WFS insuficiente o no verificable (<99 % de la cuenca o del buffer solicitado). No se aplica P₀ automáticamente. Reconsulte WFS sin caché o use el GeoPackage oficial.'
                    else:
                        self.auto_status='';self.accept_result(stats,metres,clip,log);return
                except (ValueError,RuntimeError,OSError) as exc:
                    discard();self.auto_status=str(exc)
            self.status.setText(self.auto_status)
            self.actions(self.w._state or {})
        job=QgsTask.fromFunction('HidroCAUMAX · SIOSE AR WFS y P₀',work,on_finished=finished)
        self.auto_task=job
        self.auto_status='Descargando cubiertas SIOSE AR 2017 (WFS) y calculando P₀…'
        self.status.setText(self.auto_status)
        self.wfs_progress=tracker
        self.wfs_clock.start()
        self.status.setToolTip('')
        job.progressChanged.connect(lambda *_: self._display_progress()
                                    if not sip.isdeleted(self.w) and self.auto_task is job else None)
        self.actions(self.w._state or {})
        if not QgsApplication.taskManager().addTask(job):
            self.auto_task=None
            self.wfs_clock.stop()
            self.auto_status='No se pudo iniciar el cálculo WFS.'
            self.status.setText(self.auto_status)
            self.actions(self.w._state or {})

    def show_equivalences(self):
        from .siose_ar_dialog import read_approved_rules
        from .siose_ar import RULES,NAMES,candidate_keys
        from .siose_wfs import is_wfs_code,name,OFFSET
        from .siose_wfs_crosswalk import NATIVE, rows as crosswalk_rows
        from qgis.PyQt.QtWidgets import QTableWidget,QTableWidgetItem,QDialogButtonBox,QTabWidget
        info=(self.w._state or {}).get('po_siose_info',{})
        dlg=QDialog(self.parent)
        dlg.setWindowTitle('Equivalencias SIOSE AR · CLC–SNCZI')
        layout=QVBoxLayout(dlg)
        label=QLabel('P₀ básico en mm. Las propuestas son correspondencias técnicas, no una homologación oficial. '
                     'Los códigos nativos posibles no reconstruyen los atributos omitidos por CODIIGE.',dlg)
        label.setWordWrap(True);layout.addWidget(label)
        tabs=QTabWidget(dlg);layout.addWidget(tabs)
        def add_tab(title, headers, rows):
            table=QTableWidget(len(rows),len(headers),tabs)
            table.setHorizontalHeaderLabels(headers)
            table.setEditTriggers(table.NoEditTriggers)
            for i,record in enumerate(rows):
                for j,value in enumerate(record):
                    text='—' if value is None else str(value)
                    item=QTableWidgetItem(text);item.setToolTip(text);table.setItem(i,j,item)
            table.resizeColumnsToContents()
            for column in range(table.columnCount()):
                if table.columnWidth(column)>360: table.setColumnWidth(column,360)
            tabs.addTab(table,title)
        if info.get('log') and Path(info['log']).is_file():
            record,choices,reasons=read_approved_rules(info['log'])
            applied=[]
            for k,value in choices.items():
                r=RULES[value]
                source=name(k[0]) if is_wfs_code(k[0]) else f'{k[0]} · '+NAMES.get(str(k[0]),'Sin identificar')+f' · {k[1]}'
                if is_wfs_code(k[0]):
                    from .siose_wfs_auxiliary import context_info
                    ctx=context_info(k)
                    if ctx:source+=' · '+ctx['detail']
                native=NATIVE.get(k[0]-OFFSET,'—') if is_wfs_code(k[0]) else str(k[0])
                applied.append((source,native,r.code,r.label,' / '.join(map(str,r.flat.values)),
                                ' / '.join(map(str,r.steep.values)),', '.join(candidate_keys(k))+' · '+reasons.get(k,'')))
            add_tab('Equivalencias de la cuenca',('Cobertura de origen','SIOSE AR nativo posible','CLC SNCZI',
                'Denominación / laboreo','P₀ <3 % · A/B/C/D','P₀ ≥3 % · A/B/C/D','Alternativas / justificación'),applied)
        summary,detail,native=crosswalk_rows()
        abcd=tuple(f'{s} {g}' for s in ('<3%','≥3%') for g in 'ABCD')
        add_tab('Catálogo WFS CODIIGE',('Código','Cubierta WFS','SIOSE nativo posible','CLC SNCZI',
            'Denominación','Estado',*abcd,'Alternativas SNCZI','Contexto necesario'),summary)
        add_tab('Variantes SNCZI',('Código','Cubierta WFS','Regla','CLC SNCZI','Denominación','Estado',
            *abcd,'Laboreo'),detail)
        from .siose_wfs_validation import rows as audit_rows
        add_tab('Validación hidrológica',('Código','Cubierta WFS','Familias CLC','Regla propuesta','Estado',
            *abcd,'Justificación','Información para confirmar'),audit_rows())
        add_tab('Catálogo SIOSE nativo',('Código','Cubierta','CODIIGE posibles','CLC SNCZI posibles',
            'Reglas','Contexto necesario'),native)
        button=QDialogButtonBox(QDialogButtonBox.Close,dlg)
        button.rejected.connect(dlg.reject);layout.addWidget(button)
        dlg.resize(1100,500);dlg.exec_();dlg.deleteLater()

    def calculation_state(self):
        if self.auto_task is not None or self.auto_timer.isActive():
            return 'En cálculo'
        if 'requieren supervisión' in self.auto_status:
            return 'Revisar uso'
        if 'Cobertura' in self.auto_status and 'insuficiente' in self.auto_status:
            return 'Cobertura insuficiente'
        if 'WFS' in self.auto_status and ('HTTP ' in self.auto_status or 'no disponible' in self.auto_status or 'Límite WFS' in self.auto_status):
            return 'WFS no disponible'
        return 'Sin resultado' if self.auto_status else 'En espera'

    def actions(self,state):
        w=self.w
        stats=state.get('po_siose_result')
        info=state.get('po_siose_info',{})
        ready=bool(state and w._analysis and not w._busy and self.auto_task is None and self.raster_editor is None)
        self.clip.setEnabled(ready)
        self.calculate.setEnabled(ready)
        pending = ('requieren supervisión' in self.auto_status or
                   'provisionales' in (info.get('equivalence_notice') or ''))
        self.calculate.setText('Ajustar uso' if pending else 'Calcular P₀')
        self.calculate.setVisible(bool(ready and (pending or self.inventory and (not stats or stats.get('mean_mm') is None))))
        self.retry.setVisible(bool(ready and w.selected_po_source()=='siose' and not stats
                                   and self.auto_status and not pending and not self.auto_timer.isActive()))
        if not stats and w.selected_po_source()=='siose':
            text=self.calculation_state()
            value = f'<span style="{BUSY_STYLE}">{text}</span>' if text == 'En cálculo' else text
            for label, prefix in ((w.po_siose_label, 'P₀ medio en la cuenca: '),
                                  (w.po_siose_statistics_label, 'Máx., mín. y desv.: ')):
                label.setTextFormat(Qt.RichText)
                label.setText(prefix + value)
            w.po_soil_widget.sync(w.po_soil_choice(),{},None,text)
        from .siose_coverage import issue,signature,approved
        active=w.selected_po_source()=='siose'
        choice=w.po_soil_choice()
        can_diagnose=bool(stats and stats.get('valid_fraction',1)<1-1e-8 and stats.get('source_path'))
        token=signature(choice,info,stats) if active and stats else None
        self.coverage_row.setVisible(bool(ready and active and (can_diagnose or token)))
        self.coverage_map.setVisible(can_diagnose)
        self.partial_approval.setVisible(bool(token))
        self.partial_approval.setText('Retirar autorización' if approved(choice,info,stats) else 'Autorizar media parcial')
        self.info_button.setEnabled(True)
        if hasattr(self,'wfs_refresh_action'):
            self.wfs_refresh_action.setEnabled(ready)
            self.native_open_action.setEnabled(ready and w.selected_po_source()=='siose')
            self.native_download_action.setEnabled(ready and w.selected_po_source()=='siose')
        self.box.set_actions_enabled(clip=ready,edit=ready and bool(self.inventory),
            export=ready and bool(self.inventory),buffer=bool(self.ring and self.ring[0]))
        for btn in (self.edit,self.export,self.ramp):
            btn.setEnabled(bool(ready and stats and stats.get('mean_mm') is not None and info.get('clip')))

    def layer(self,kind):
        return self.project.mapLayer(self.ids.get(kind,''))

    def publish(self,kind,layer):
        previous=self.layer(kind)
        if not layer.isValid():
            raise ValueError('QGIS no pudo abrir '+layer.name())
        if previous and previous.isEditable():
            raise ValueError('Guarde antes los cambios de la capa anterior.')
        if previous and kind=='po':
            from .po_clip import removable_clip
            if removable_clip(previous):
                previous=None
        from .po_layer_group import add
        add(self.project, layer)
        self.ids[kind]=layer.id()
        if previous:
            self.project.removeMapLayer(previous.id())
        if kind!='po':
            self.box.transparency.bind(kind,self.project,layer)
        if kind!='ring':
            self.parent.iface.setActiveLayer(layer)
        node=self.project.layerTreeRoot().findLayer(layer.id())
        if node is not None:
            node.setExpanded(False)

    def remove_coverage_map(self):
        identifier=self.ids.pop('diagnostic',None)
        if identifier and self.project.mapLayer(identifier):
            self.project.removeMapLayer(identifier)

    def show_coverage_map(self):
        from osgeo import gdal
        from qgis.core import QgsPalettedRasterRenderer
        from qgis.PyQt.QtGui import QColor
        from .siose_coverage import CAUSES
        stats=(self.w.snapshot() or {}).get('po_siose_result') or {}
        if not stats.get('source_path'):
            return
        source=Path(stats['source_path'])
        index=source.with_suffix('.classes.tif')
        data=gdal.Open(str(index)) if index.is_file() else None
        po=gdal.Open(str(source)) if source.is_file() else None
        if (data is None or po is None or data.RasterCount<2 or
                not data.GetMetadataItem('HIDROCAUMAX_SIOSE_COVERAGE_AUDIT') or
                not po.GetMetadataItem('HIDROCAUMAX_PO_ID') or
                po.GetMetadataItem('HIDROCAUMAX_PO_ID')!=data.GetMetadataItem('HIDROCAUMAX_PO_ID') or
                po.GetGeoTransform()!=data.GetGeoTransform() or
                (po.RasterXSize,po.RasterYSize)!=(data.RasterXSize,data.RasterYSize) or
                po.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT')!=data.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT')):
            raise ValueError('Recalcule P₀ SIOSE AR para generar el diagnóstico detallado en esta versión.')
        data=po=None
        layer=QgsRasterLayer(str(index),'HidroCAUMAX · SIOSE AR · Celdas sin P₀','gdal')
        if not layer.isValid():
            raise ValueError('No se pudo abrir la malla de diagnóstico.')
        colors=[QgsPalettedRasterRenderer.Class(k,QColor(color),label) for k,(label,color) in CAUSES.items()]
        renderer=QgsPalettedRasterRenderer(layer.dataProvider(),2,colors)
        layer.setRenderer(renderer)
        layer.setCustomProperty('HidroCAUMAX/siose_coverage_audit',True)
        self.remove_coverage_map()
        from .po_layer_group import add
        add(self.project,layer)
        self.ids['diagnostic']=layer.id()
        node=self.project.layerTreeRoot().findLayer(layer.id())
        if node:node.setExpanded(True)
        self.parent.iface.setActiveLayer(layer)

    def toggle_partial_approval(self):
        from .siose_coverage import issue,signature,approved
        state=self.w.snapshot() or {}
        if self.w.selected_po_source()!='siose':return
        stats=state.get('po_siose_result')
        info=state.get('po_siose_info',{})
        choice=self.w.po_soil_choice()
        token=signature(choice,info,stats)
        if not token:return
        if approved(choice,info,stats):
            info.pop('partial_approval',None)
        else:
            message=(issue(choice,info,stats)+'. La media representa solo la superficie válida, no toda la cuenca. '
                     'Autorizar su uso como P₀ medio para el Método Racional y Clark no rellena los huecos del ráster de ModClark. ¿Autorizar esta media parcial concreta?')
            if QMessageBox.question(self.parent,'Aplicación de P₀ parcial',message,
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                return
            info['partial_approval']=token
        from .basin_hydrology_widget import _normalise
        self.w._apply(_normalise(state))

    def wms(self):
        from .clc2000_wms import _uri
        # Separate layer so that transparency never propagates to the CLC card.
        layer=QgsRasterLayer(_uri(False),'SIOSE AR · IGN · Coberturas multiescala','wms')
        layer.setCustomProperty('HidroCAUMAX/siose_wms',True)
        self.publish('wms',layer)

    def use_native(self, provincial=False):
        """Explicit alternative if WFS is unavailable; never substitute sources silently."""
        if self.w.selected_po_source()!='siose':
            return False
        self.cancel_auto()
        # Prevent a pending WFS recalculation from replacing native inventory
        # while the user is loading/reviewing the official package.
        self.auto_key=self.key
        if not self.load(provincial=provincial):
            self.actions(self.w._state or {})
            return False
        self.cancel_auto()
        self.wfs_cache_path=None
        self.auto_key=self.key
        self.auto_status='GeoPackage oficial cargado. Revise las equivalencias de uso para calcular P₀.'
        self.status.setText(self.auto_status)
        self.actions(self.w._state or {})
        self.run()
        return True

    def load(self, automatic=False, provincial=False, preserve_result=False, refresh_wfs=False, recalculate=False):
        from .siose_ar_dialog import _run
        from .siose_layers import load_pair,layer_for
        analysis=self.parent.analysis
        if not analysis or self.parent._resolution_pending:
            raise ValueError('Seleccione una cuenca con MDT.')
        if self.layer('vector') and self.layer('vector').isEditable():
            raise ValueError('Guarde la edición antes de cambiar de recorte.')
        metres=self.distance.value()
        pair=None
        retained_log=None
        if provincial:
            from .siose_download_dialog import acquire
            path=acquire(self.parent,analysis,metres)
        elif automatic:
            from .storage_layout import results_directory
            from .siose_layers import wfs_pair
            from .siose_ar_dialog import read_approved_rules,same_source
            cache=self.wfs_cache_path
            tracker=_WfsProgress()
            def prepare(task):
                return wfs_pair(analysis,metres,results_directory('SioseWFS',create=True),
                                task.isCanceled,tracker.reporter(task),cache,force_refresh=refresh_wfs)
            outcome=_run(self.parent,'Consultando SIOSE AR 2017 · WFS…',prepare,tracker=tracker)
            if not outcome:
                return False
            path,pair=outcome
            self.wfs_cache_path=str(path)
            if self.approved_log:
                try:
                    record,_,_=read_approved_rules(self.approved_log)
                    if record.get('nomenclature','').startswith('CODIIGE') and same_source(record,path):
                        retained_log=self.approved_log
                except (OSError,ValueError,TypeError,KeyError):
                    pass
        else:
            path,_=QFileDialog.getOpenFileName(self.parent,'SIOSE AR · GeoPackage provincial','','GeoPackage (*.gpkg)')
        if not path:
            return False
        path=str(path)
        if pair is None:
            pair=_run(self.parent,'Recortando SIOSE AR…',
                      lambda task:load_pair(path,analysis,metres,task.isCanceled))
        if not pair or self.parent.analysis is not analysis:
            return False
        layer=layer_for(pair[0],analysis,'HidroCAUMAX · SIOSE AR · Cuenca')
        self.publish('vector',layer)
        if self.layer('ring'):
            self.project.removeMapLayer(self.ids.pop('ring'))
        self.path,self.metres=path,metres
        self.approved_log=retained_log
        self.vector_edited=False
        self.inventory,self.ring=pair
        self.box.buffer_check.setChecked(False)
        self.box.buffer_check.setToolTip(f'Franja exterior de {metres} m. Se excluye de la media.')
        self.box.set_status(_coverage_status(self.inventory))
        if (refresh_wfs or (automatic and retained_log is None) or not preserve_result) and not (automatic and retained_log and
                (self.w._state or {}).get('po_siose_result')):
            if recalculate and self.w.selected_po_source()=='siose':
                # A previous failed attempt must not suppress a fresh
                # explicitly requested vector recut of the same basin.
                self.cancel_auto()
                self.auto_key=None
                self.auto_status=''
            self.invalidate()
        return True

    def invalidate(self):
        self.detach_preview()
        state=self.w.snapshot()
        for key in ('po_siose_result','po_siose_info'):
            state.pop(key,None)
        self.w._apply(state)

    def show_ring(self,checked):
        if checked and not self.layer('ring') and self.ring and self.ring[0]:
            from .siose_layers import layer_for
            layer=layer_for(self.ring,self.parent.analysis,f'SIOSE AR · Buffer {self.metres} m')
            layer.setReadOnly(True)
            self.publish('ring',layer)
        layer=self.layer('ring')
        if layer:
            node=self.project.layerTreeRoot().findLayer(layer.id())
            if node:
                node.setItemVisibilityChecked(checked)

    def vector_edit(self):
        from .siose_layers import from_layer
        layer=self.layer('vector')
        if not layer:
            raise ValueError('Vuelva a recortar la capa SIOSE AR.')
        if not layer.isEditable():
            self.parent.iface.setActiveLayer(layer)
            if not layer.startEditing():
                raise ValueError('No se pudo iniciar la edición.')
            self.box.edit_button.setText('Guardar edición')
            self.parent.iface.showAttributeTable(layer)
            return
        inventory=from_layer(layer,self.parent.analysis)
        if not layer.commitChanges():
            raise ValueError(' '.join(layer.commitErrors()))
        self.inventory=inventory
        self.vector_edited=True
        self.box.edit_button.setText('Editar capa')
        self.invalidate()
        if self.w.selected_po_source()=='siose':
            self.run()

    def vector_export(self):
        from .siose_layers import export_layer
        layer=self.layer('vector')
        if not layer or layer.isEditable():
            raise ValueError('Recorte la capa y guarde primero las ediciones.')
        target,_=QFileDialog.getSaveFileName(self.parent,'Exportar recorte SIOSE AR','SIOSE_AR.gpkg','GeoPackage (*.gpkg)')
        if target:
            path=Path(target).with_suffix('.gpkg')
            if path.exists() or path.is_symlink():
                raise ValueError('Elija un GeoPackage nuevo.')
            export_layer(layer,path,self.project)

    def detach_preview(self):
        self.remove_coverage_map()
        from .po_clip import clip_layer_path, removable_clip
        if self.preview_task:
            self.preview_task.cancel()
            self.preview_task=None
        layer=self.layer('po')
        if not layer or removable_clip(layer):
            return
        path=clip_layer_path(layer)
        self.project.removeMapLayer(self.ids.pop('po'))
        if hasattr(getattr(self,'parent',None),'_retire_working_crop'):
            self.parent._retire_working_crop(path,self.project)

    def ensure_preview(self):
        if not self.controller or self.w.selected_po_source()!='siose':
            return
        auto = getattr(self.parent, '_po_auto_preview', None)
        if auto is not None and auto.removed_by_user('siose'):
            return
        state=self.w.snapshot() or {}
        info=state.get('po_siose_info',{})
        stats=state.get('po_siose_result') or {}
        if not stats or not info:
            self.schedule_auto()
            return
        if stats.get('mean_mm') is None:
            return  # keep diagnosis, not a purportedly usable P₀ raster
        wanted=self.distance.value() if self.buffer.isChecked() else 0
        current=Path(info.get('clip',''))
        layer=self.layer('po')
        if current.is_file() and (wanted==info.get('buffer_metres') or stats.get('edited_clip_path')):
            from .po_clip import clip_layer_path
            if not layer or clip_layer_path(layer) != current:
                self.display(current,info.get('buffer_metres',0))
                self._commit_preview()
            self.show_buffer()
            return
        if wanted and wanted!=info.get('buffer_metres'):
            self.status.setText('Pulse Calcular / ajustar uso para preparar la franja solicitada.')
            return
        if self.preview_task:
            return
        from qgis.core import QgsTask,QgsApplication
        from qgis.PyQt import sip
        from .po_clip import clip_po_to_basin,discard_crop_output
        from .storage_layout import results_directory
        a=self.parent.analysis
        source=stats.get('source_path')
        if not source or not Path(source).is_file() or stats.get('edited_clip_path'):
            self.status.setText('No se encuentra el recorte SIOSE AR guardado.')
            return
        target=results_directory('PoRecortes',create=True)/('Po_SIOSE_vista_'+uuid4().hex+'.tif')
        def work(task):
            return clip_po_to_basin(str(source),a.geometry_wkb,a.crs_wkt,target,
                kind='po_internal',buffer_metres=wanted,buffer_all_touched=True,cancelled=task.isCanceled)
        def done(error,result=None):
            if (sip.isdeleted(self.w) or self.controller._disposed or self.preview_task is not job
                or self.parent.analysis is not a or self.w.selected_po_source()!='siose'):
                discard_crop_output(target)
                return
            self.preview_task=None
            if error or not result:
                discard_crop_output(target)
                self.status.setText('No se pudo recortar SIOSE AR: '+str(error or 'cancelado'))
                return
            updated=self.w.snapshot()
            updated['po_siose_info'].update(clip=str(target),buffer_metres=wanted)
            try:
                self.display(target,wanted,generated=True)
                self.w._apply(updated)
                self._commit_preview()
            except (OSError,ValueError,RuntimeError) as exc:
                discard_crop_output(target)
                self.status.setText(str(exc))
        job=QgsTask.fromFunction('HidroCAUMAX · Recortar P₀ SIOSE AR',work,on_finished=done)
        self.preview_task=job
        if not QgsApplication.taskManager().addTask(job):
            self.preview_task=None

    def recortar(self):
        if self.w.selected_po_source()!='siose':
            return
        auto = getattr(self.parent, '_po_auto_preview', None)
        if auto is not None:
            auto.resume('siose')
        info=(self.w._state or {}).get('po_siose_info',{})
        wanted=self.distance.value() if self.buffer.isChecked() else 0
        stats=(self.w._state or {}).get('po_siose_result') or {}
        if info and stats.get('mean_mm') is not None and (not wanted or wanted==info.get('buffer_metres')):
            self.ensure_preview()
        else:
            self.run()

    def run(self):
        self.cancel_auto()
        self.auto_key=self.key
        self.auto_status=''
        from .siose_ar_dialog import calculate
        from .siose_layers import from_layer,load_pair
        if not self.inventory and not self.load(automatic=True,preserve_result=True):
            return
        layer=self.layer('vector')
        if layer:
            if layer.isEditable():
                raise ValueError('Guarde la edición antes de calcular.')
            self.inventory=from_layer(layer,self.parent.analysis)
        metres=self.distance.value() if self.buffer.isChecked() else 0
        if metres and metres!=self.metres:
            from .siose_ar_dialog import _run
            a=self.parent.analysis
            tracker=_WfsProgress() if 'SIOSE_AR_WFS_' in Path(self.path).name else None
            def load_context(t):
                from .siose_wfs import fetch
                from .siose_layers import expanded
                from .storage_layout import results_directory
                path=self.path
                if tracker is not None:
                    path=str(fetch(expanded(a,metres),results_directory('SioseWFS',create=True),t.isCanceled,tracker.reporter(t)))
                return path,load_pair(path,a,metres,t.isCanceled)
            response=_run(self.parent,'Recalculando la franja…',load_context,tracker=tracker)
            if not response: return
            self.path,pair=response
            if not pair or self.parent.analysis is not a:
                return
            self.ring=pair[1]
            self.metres=metres
            self.box.buffer_check.setChecked(False)
            if self.layer('ring'):
                self.project.removeMapLayer(self.ids.pop('ring'))
            self.box.set_status(_coverage_status(self.inventory))
        from .siose_layers import coverage_percent,WFS_MIN_COVERAGE
        if self.inventory[2]:
            pct=coverage_percent(self.inventory)
            ring_pct=coverage_percent(self.ring) if metres and self.ring else None
            if pct is None or pct<WFS_MIN_COVERAGE or (metres and (ring_pct is None or ring_pct<WFS_MIN_COVERAGE)):
                coverage='no verificable' if pct is None else f'{pct:.1f} %'
                buffer_note=(' · Buffer: '+('no verificable' if ring_pct is None else f'{ring_pct:.1f} %')) if metres else ''
                if QMessageBox.question(self.parent,'Cobertura SIOSE AR incompleta',
                    f'Cobertura de la cuenca: {coverage}{buffer_note}. El P₀ sería representativo únicamente de la superficie válida. ¿Continuar con la revisión de equivalencias y el cálculo parcial?',
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                    return
        calculate(self.controller)

    def accept_result(self,result,metres,clip,log):
        from .basin_hydrology_widget import _normalise
        a=self.parent.analysis
        self.remove_coverage_map()
        state=self.w.snapshot()
        state['po_siose_result']=result['stats']
        notice=''
        wfs_cache=None
        try:
            from .siose_ar_dialog import read_approved_rules
            record,choices,reasons=read_approved_rules(log)
            if record.get('nomenclature','').startswith('CODIIGE'):
                source=Path(record['source'])
                if source.is_file() and source.name.lower().startswith('siose_ar_wfs_') and source.suffix.lower()=='.json':
                    wfs_cache=str(source)
                from .siose_wfs import decision_status, WATER_GUIDANCE
                pending=[]; supported=[]; water=set()
                for rule in record.get('rules',()):
                    status=decision_status(int(rule['coverage']),rule['rule'],rule.get('justification',''))
                    if status=='provisional': pending.append(rule)
                    elif status=='auxiliar': supported.append(rule)
                    elif status=='stable' and rule['area_m2']>0 and rule['coverage'] in WATER_GUIDANCE:
                        water.add(rule['coverage'])
                notice='SIOSE AR 2017 · CODIIGE · mosaicos ponderados por superficie.'
                for code in sorted(water):
                    notice+=' '+WATER_GUIDANCE[code]
                if supported:
                    proportion=100*sum(r['area_m2'] for r in supported)/a.area_m2
                    notice+=f' {len(supported)} equivalencias asistidas por fuentes auxiliares ({proportion:.1f} % de la cuenca).'
                if pending:
                    proportion=100*sum(r['area_m2'] for r in pending)/a.area_m2
                    notice+=f' {len(pending)} equivalencias provisionales ({proportion:.1f} % de la cuenca): revise Ajustar uso.'
                else:
                    notice+=' Sin alternativas P₀ pendientes en el catálogo aplicado; no certifica el uso exacto.'
        except (OSError,ValueError,KeyError,TypeError): pass
        if result['stats'].get('status')=='partial':
            valid=result['stats']['valid_fraction']
            notice+=f' Media parcial sobre el {100*valid:.2f} % válido. Se excluyen celdas incompletas, incluidos solapes incompatibles.'
        elif result['stats'].get('status')=='unavailable':
            notice+=' No hay celdas válidas para P₀. Se conserva el diagnóstico; no se aplica ningún valor.'
        for note in result['stats'].get('notes',()):
            if note.startswith('Diagnóstico SIOSE ·'):
                notice+=' '+note
        previous=state.get('po_siose_info',{})
        method=result.get('soil_method',previous.get('soil_method','hysogs'))
        comparison=dict(result.get('soil_comparison',previous.get('soil_comparison',{})))
        from .po_soil import summary
        comparison[method]=summary(result['stats'])
        state['po_siose_info']=dict(rows=result['rows'],clip=str(clip),log=str(log),
            buffer_metres=metres,resolution=[a.cell_width,a.cell_height],equivalence_notice=notice,
            soil_method=method,soil_comparison=comparison)
        if wfs_cache:
            state['po_siose_info']['wfs_cache_path']=wfs_cache
        state=_normalise(state)
        generated=not result['stats'].get('edited_clip_path')
        if result['stats'].get('mean_mm') is not None:
            self.display(clip,metres,generated=generated,soil_method=method)
        if generated and hasattr(self.parent,'_track_working_crop'):
            from .generated_cleanup import register_dataset
            source=Path(result['stats']['source_path'])
            for path in (source,source.with_suffix('.classes.tif'),Path(clip)):
                register_dataset(path,project=self.project)
                self.parent._track_working_crop(path,None,self.project)
        self.w._apply(state)
        if result['stats'].get('mean_mm') is not None:
            self._commit_preview()

    def _commit_preview(self):
        if self.layer('po') and hasattr(self.parent, '_prune_po_previews'):
            self.parent._prune_po_previews('po_siose')

    def display(self,clip,metres,*,generated=False,soil_method=None):
        auto = getattr(self.parent, '_po_auto_preview', None)
        if auto is not None and auto.removed_by_user('siose'):
            # Preserve the calculated pixels and statistics, without undoing
            # the user's decision to remove the view from the map.
            if generated:
                from .generated_cleanup import register_dataset
                register_dataset(clip, project=self.project)
            return
        from osgeo import gdal
        from .po_clip import CLIP_PATH_PROPERTY, CLIP_VIEW_FILES_PROPERTY, BUFFER_METRES_PROPERTY
        from .po_clip import clip_layer_path, internal_po_layer_name, SOIL_METHOD_METADATA, SOIL_METHOD_PROPERTY
        dataset = gdal.Open(str(clip), gdal.GA_ReadOnly)
        if dataset is None:
            raise ValueError('No se pudo abrir el recorte P₀ de SIOSE.')
        current_method = dataset.GetMetadataItem(SOIL_METHOD_METADATA)
        dataset = None
        cached_method = ((self.w.snapshot() or {}).get('po_siose_info') or {}).get('soil_method')
        method = current_method or soil_method or cached_method
        previous=self.layer('po')
        previous_path=clip_layer_path(previous) if previous else None
        path=clip
        if metres:
            from .crop_buffer_view import build_buffer_view
            a=self.parent.analysis
            path,mask=build_buffer_view(clip,a.geometry_wkb,a.crs_wkt,all_touched=True)
        layer=QgsRasterLayer(str(path),internal_po_layer_name('SIOSE',method),'gdal')
        if method:
            layer.setCustomProperty(SOIL_METHOD_PROPERTY,method)
        if not layer.isValid():
            raise ValueError('No se pudo abrir el recorte P₀.')
        layer.setCustomProperty('HidroCAUMAX/hydrology_clipped','po_siose')
        layer.setCustomProperty(CLIP_PATH_PROPERTY,str(clip))
        layer.setCustomProperty(BUFFER_METRES_PROPERTY,metres)
        if metres:
            layer.setCustomProperty(CLIP_VIEW_FILES_PROPERTY,[str(path),str(mask)])
        self.style_raster(layer)
        self.publish('po',layer)
        for kind in ('vector', 'ring'):
            inventory = self.layer(kind)
            if inventory is not None and not inventory.isEditable():
                node = self.project.layerTreeRoot().findLayer(inventory.id())
                if node is not None:
                    node.setItemVisibilityChecked(False)
        if metres:
            from .generated_cleanup import register_dataset
            for view in (path,mask):
                register_dataset(view, project=self.project)
        if generated and hasattr(self.parent,'_track_working_crop'):
            from .generated_cleanup import register_dataset
            register_dataset(clip,project=self.project)
            self.parent._track_working_crop(clip,layer,self.project)
        if previous_path and previous_path!=Path(clip) and hasattr(self.parent,'_retire_working_crop'):
            self.parent._retire_working_crop(previous_path,self.project)
        node=self.project.layerTreeRoot().findLayer(layer.id())
        if node:
            node.setItemVisibilityChecked(True)

    def style_raster(self, layer):
        from .po_clip import BUFFER_METRES_PROPERTY
        from .po_style import apply_raster_style

        shared = getattr(self.parent, '_clip_styles', {}).get('po_internal', {})
        apply_raster_style(layer, key=self.style or shared.get('key'), kind='po_internal',
                           limits=shared.get('fixed_range'))
        if layer.customProperty(BUFFER_METRES_PROPERTY, 0):
            layer.renderer().setAlphaBand(-1 if self.buffer.isChecked() else 2)
            layer.triggerRepaint()

    def choose_common_scale(self):
        from .basin_hydrology_widget import choose_fixed_clip_scale
        from .po_style import RAMP_DEFAULTS

        layer = self.layer('po')
        if layer is None:
            return
        layer_id = layer.id()
        limits = choose_fixed_clip_scale(self.parent, 'po', layer.customProperty('HidroCAUMAX/ramp_display_range_mm'))
        current = self.layer('po')
        if limits is None or current is None or current.id() != layer_id:
            return
        key = current.customProperty('HidroCAUMAX/ramp_key', RAMP_DEFAULTS['po'])
        self.parent.set_common_po_scale(key, limits)
        self.style = None
        self.style_raster(current)

    def recolor(self,key):
        info=self.w._state['po_siose_info']
        self.style=key
        layer=self.layer('po')
        if not layer:
            self.display(info['clip'],info['buffer_metres'])
        else:
            self.style_raster(layer)

    def show_buffer(self,*args):
        info=(self.w._state or {}).get('po_siose_info',{})
        metres=info.get('buffer_metres')
        if self.buffer.isChecked() and info and metres!=self.distance.value():
            self.status.setText('Pulse Recortar para calcular la nueva franja.')
        if self.layer('po') and metres:
            layer=self.layer('po')
            layer.renderer().setAlphaBand(-1 if self.buffer.isChecked() else 2)
            layer.triggerRepaint()

    def raster_export(self):
        from .po_clip import export_po_clip
        state=self.w._state
        name,_=QFileDialog.getSaveFileName(self.parent,'Exportar P₀ SIOSE AR','Po_SIOSE_AR.tif','GeoTIFF (*.tif)')
        if name:
            export_po_clip(state['po_siose_info']['clip'],Path(name).with_suffix('.tif'),
                           expected_sha256=state['po_siose_result'].get('edited_clip_sha256'))

    def raster_edit(self):
        from .crop_edit import read_edit_grid
        from .crop_editor_dialog import CropEditorDialog
        from .crop_buffer_view import basin_cell_mask
        from qgis.core import QgsCoordinateReferenceSystem
        if self.raster_editor is not None:
            self.raster_editor.raise_()
            return
        a=self.parent.analysis
        state=self.w._state
        info=dict(state['po_siose_info'])
        stats=state['po_siose_result']
        grid=read_edit_grid(info['clip'],stats['source_path'],'po_internal',state['basin_fingerprint'],
                            expected_sha256=stats.get('edited_clip_sha256'))
        mask=basin_cell_mask(grid,a.geometry_wkb,a.crs_wkt,all_touched=True) if grid.buffered else None
        dlg=CropEditorDialog(grid,'P₀ SIOSE AR',self.parent,canvas=self.parent.iface.mapCanvas(),
            native_crs=QgsCoordinateReferenceSystem.fromWkt(grid.crs_wkt),basin_mask=mask)
        # A modal exec blocks clicks in the QGIS canvas, even when its map
        # tool has been activated. Run this editor like the CLC/Pd editors.
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        self.raster_editor=dlg
        dlg.finished.connect(lambda result:self.call(self._raster_editor_finished,dlg,result,a,info))
        self.actions(state)
        dlg.show()

    def _raster_editor_finished(self,dlg,result,a,info):
        if self.raster_editor is not dlg:
            return
        self.raster_editor=None
        if self.controller._disposed or getattr(self.parent,'_disposed',False):
            return
        state=self.w._state or {}
        self.actions(state)
        def same_context():
            current=(self.w._state or {}).get('po_siose_info',{})
            return (not getattr(self.parent,'_disposed',False)
                    and self.parent.analysis is a and self.w.selected_po_source()=='siose'
                    and current.get('clip')==info['clip'])
        if result!=QDialog.Accepted or not dlg.model.edits or not same_context():
            return
        from .crop_edit import _prepare_edited_clip
        from .siose_ar_dialog import _run
        target=Path(info['clip']).with_name('P0_SIOSE_edit_'+uuid4().hex[:12]+'.tif')
        grid=dlg.model.grid
        edits=dict(dlg.model.edits)
        rows=[]
        data=_run(self.parent,'Recalculando P₀ SIOSE AR…',lambda task:_prepare_edited_clip(
            a,grid,edits,target,cancelled=task.isCanceled,progress=task.setProgress,internal_rows=rows))
        if data and same_context():
            self.accept_result(dict(stats=data[0],rows=rows),info['buffer_metres'],target,info['log'])
