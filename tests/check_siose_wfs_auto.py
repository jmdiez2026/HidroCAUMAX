"""Exercise the fourth P0 source from a WFS cache, with QGIS real tasks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import sys
from osgeo import gdal,ogr,osr
from qgis.core import QgsApplication,QgsProject
from qgis.PyQt.QtCore import QEventLoop,QTimer
from qgis.PyQt.QtGui import QTextDocumentFragment
from caumax_consulta import storage_layout,siose_wfs
from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
from test_siose_wfs import sample

app=QgsApplication([],False);app.initQgis()
ref=osr.SpatialReference();ref.ImportFromEPSG(25830);wkt=ref.ExportToWkt()
g=ogr.CreateGeometryFromWkt('POLYGON ((345820 4718150,345920 4718150,345920 4718250,345820 4718250,345820 4718150))')
def analysis(step): return SimpleNamespace(geometry_wkb=bytes(g.ExportToWkb()),crs_wkt=wkt,area_m2=10000,cell_width=step,cell_height=step)
def raster(path,step,value):
    n=int(300/step);ds=gdal.GetDriverByName('GTiff').Create(str(path),n,n,1,gdal.GDT_Float32)
    ds.SetGeoTransform((345725,step,0,4718375,0,-step));ds.SetProjection(wkt);ds.GetRasterBand(1).Fill(value);ds=None

def wait(ui):
    for _ in range(160):
        loop=QEventLoop();QTimer.singleShot(50,loop.quit);loop.exec_()
        if ui.auto_task is None and not ui.auto_timer.isActive(): return
    raise AssertionError('No terminó el cálculo automático.')

with TemporaryDirectory() as tmp:
    folder=Path(tmp);storage_layout.results_directory=lambda *a,**k:folder
    forestry='--forestry' in sys.argv
    water='--water' in sys.argv
    wetland='--wetland' in sys.argv
    bare='--bare' in sys.argv
    expected=2. if bare or wetland else 0. if water else 3.0 if forestry else 24.2
    data,_=siose_wfs.parse_page(sample([(352,100)] if bare else [(411,100)] if wetland else [(514,100)] if water else [(122,100)] if forestry else [(312,60),(210,40)]),lambda:False)
    data['duplicate']=dict(data['one'])
    partial='--conflict' in sys.argv
    if partial:
        hole=ogr.CreateGeometryFromWkt('POLYGON ((345831 4718161,345839 4718161,345839 4718169,345831 4718169,345831 4718161))')
        hole.Transform(osr.CoordinateTransformation(ref,siose_wfs._reference()))
        data['conflict']=dict(data['one'],parts=[[210,1.]],wkb=bytes(hole.ExportToWkb()).hex())
    native_fallback='--native-fallback' in sys.argv
    retry_503='--retry-503' in sys.argv or native_fallback
    fetch_calls=[]
    def fetch(analysis,folder,cancelled,progress,*,force_refresh=False):
        fetch_calls.append(analysis.area_m2)
        assert abs(analysis.area_m2-10000)<1e-4,analysis.area_m2
        if retry_503 and len(fetch_calls)==1:
            raise RuntimeError('WFS SIOSE AR no disponible: HTTP 503; STARTINDEX=48; COUNT=5.')
        target=folder/'SIOSE_AR_WFS_test.json'
        record={'format':siose_wfs.FORMAT,'paging_revision':siose_wfs.PAGING_REVISION,'bounds':siose_wfs.bounds_for(analysis),'features':data}
        if forestry or wetland or bare:
            from caumax_consulta.siose_wfs_auxiliary import VERSION
            record['auxiliary_revision']=1
            record['auxiliary_clc2018']=dict(status='ok',version=VERSION,epsg=25830,
                features=[dict(code='331' if bare else '324' if wetland else '211',wkb=bytes(g.Buffer(10).ExportToWkb()).hex())])
        target.write_text(json.dumps(record))
        return target
    siose_wfs.fetch=fetch
    a=analysis(25);soil=folder/'soil.tif';dem=folder/'dem.tif';raster(soil,25,3);raster(dem,25,100)
    w=BasinHydrologyWidget();w.enable_internal_po();w.set_analysis(a)
    w.set_po_soil_choice(dict(checked=['igme'],active='igme'))
    assert w.po_soil_choice()==dict(checked=['igme'],active='igme')
    assert w.po_soil_widget.checks['igme'].isChecked()
    assert not w.po_soil_widget.checks['hysogs'].isChecked()
    from caumax_consulta.igme_hydrogeology import HydrogeologyFeature,HydrogeologyResult
    from caumax_consulta.igme_hydrogeology_source import IGME_SOURCE_ID
    unavailable='--no-valid-cells' in sys.argv
    f=HydrogeologyFeature('XXX' if unavailable else 'C-B','Permeabilidad baja','',a.geometry_wkb,'BAJA')
    igme=HydrogeologyResult((),'',(f,),(),wkt,.01,0,0,IGME_SOURCE_ID)
    ui=w.siose_controls
    ui.distance.setValue(1)
    parent=SimpleNamespace(analysis=a,query=SimpleNamespace(dem_path=dem),_surface_valid=True,_resolution_pending=False,_surface_pending=False,_saving_project=False,_soil_basin_controller=SimpleNamespace(project_source=soil),iface=SimpleNamespace(setActiveLayer=lambda layer:None))
    parent._igme_hydrogeology_controller=SimpleNamespace(analysis=a,result=igme)
    controller=SimpleNamespace(dialog=parent,widget=w,project=QgsProject.instance(),_disposed=False)
    ui.connect_controller(controller);w.set_po_source('siose')
    assert 'Calculando' == w.po_soil_widget.values['igme'].text(),w.po_soil_widget.values['igme'].text()
    wait(ui)
    if retry_503:
        assert not w.snapshot().get('po_siose_result')
        assert 'HTTP 503' in ui.status.text(),ui.status.text()
        assert not ui.retry.isHidden(),ui.status.text()
        assert ui.auto_key==ui.key
        assert ui.calculation_state()=='WFS no disponible'
        assert ui.native_open_action.isEnabled() and ui.native_download_action.isEnabled()
        if native_fallback:
            from unittest.mock import patch
            from qgis.PyQt.QtWidgets import QFileDialog,QMessageBox
            from caumax_consulta import siose_ar_dialog
            package=folder/'native.gpkg'
            ds=ogr.GetDriverByName('GPKG').CreateDataSource(str(package))
            layer=ds.CreateLayer('SAR_T_POLIGONOS',ref,ogr.wkbPolygon)
            layer.CreateField(ogr.FieldDefn('ID_POLYGON',ogr.OFTString))
            f=ogr.Feature(layer.GetLayerDefn());f.SetField(0,'p');f.SetGeometry(g)
            assert layer.CreateFeature(f)==0
            f=layer=None
            layer=ds.CreateLayer('SAR_T_VALORES',None,ogr.wkbNone)
            for name,kind in [('ID_POLYGON',ogr.OFTString),('ID_COBERTURA',ogr.OFTInteger),('ID_ATRIBUTOS',ogr.OFTString),('SUPERF_POR',ogr.OFTReal)]:
                layer.CreateField(ogr.FieldDefn(name,kind))
            f=ogr.Feature(layer.GetLayerDefn())
            for i,v in enumerate(('p',231,'31',100.)):f.SetField(i,v)
            assert layer.CreateFeature(f)==0
            f=layer=ds=None
            def review(parent,inv,reasons,**kwargs):
                assert set(inv[2])=={(231,(31,))}
                reasons[(231,(31,))]='Viñedo de secano, comprobación sintética.'
                return {(231,(31,)):'22110'}
            task=SimpleNamespace(isCanceled=lambda:False,setProgress=lambda v:None)
            def sync_run(parent,title,fn):return fn(task)
            with patch.object(QFileDialog,'getOpenFileName',return_value=(str(package),'')),patch.object(
                    siose_ar_dialog,'_run',side_effect=sync_run),patch.object(siose_ar_dialog,'review',side_effect=review),patch.object(
                    QMessageBox,'warning',side_effect=lambda *a:(_ for _ in ()).throw(AssertionError(a[-1]))):
                ui.native_open_action.trigger()
            wait(ui)
            state=w.snapshot()
            assert state['po_siose_result']['valid_fraction']==1.
            assert abs(state['po_siose_result']['mean_mm']-19.)<1e-5,state['po_siose_result']
            assert ui.layer('vector').fields().indexFromName('cobertura')>=0
            assert not state['po_siose_info'].get('wfs_cache_path')
            assert len(fetch_calls)==1,fetch_calls
            print('HTTP 503: GeoPackage nativo seleccionado explícitamente, revisión y P₀=19 mm, sin otra petición WFS.')
            controller._disposed=True;ui.cancel_auto();QgsProject.instance().clear()
            sys.exit(0)
        ui.retry.click()
        wait(ui)
        assert len(fetch_calls)==2,fetch_calls
        assert ui.retry.isHidden()
        print('HTTP 503: Reintentar P₀ reanuda el mismo origen sin cambiar de cuenca.')
    state=w.snapshot();assert state.get('po_siose_result'),ui.status.text()
    if unavailable:
        stats=state['po_siose_result']
        assert stats['status']=='unavailable' and stats['valid_fraction']==0 and stats['mean_mm'] is None
        assert 'No hay celdas válidas' in ui.status.text() and 'Sin grupo hidrológico válido' in ui.status.text()
        assert not ui.layer('po') and not ui.coverage_map.isHidden() and ui.partial_approval.isHidden()
        ui.show_coverage_map()
        assert ui.layer('diagnostic').isValid()
        ds=gdal.Open(str(Path(stats['source_path']).with_suffix('.classes.tif')))
        assert (ds.GetRasterBand(2).ReadAsArray()==1).all()
        ds=None
        from caumax_consulta.session_store import _basin_hydrology
        assert _basin_hydrology(state,a)['po_siose_result']['status']=='unavailable'
        print('Cero celdas válidas: se conserva diagnóstico, no se publica ni aplica un P₀ vacío.')
        controller._disposed=True;ui.cancel_auto();ui.remove_coverage_map();QgsProject.instance().clear()
        sys.exit(0)
    assert abs(state['po_siose_result']['mean_mm']-expected)<1e-5,state['po_siose_result']
    assert QTextDocumentFragment.fromHtml(w.po_soil_widget.values['igme'].text()).toPlainText().startswith(
        f'P₀ medio: {expected:.2f} mm'.replace('.', ',')), w.po_soil_widget.values['igme'].text()
    if bare:
        record=json.loads(Path(state['po_siose_info']['log']).read_text(encoding='utf-8'))
        item,=record['rules']
        assert item['rule']=='33200' and item['status']=='provisional',item
        assert 'CLC2018 331' in item['justification'],item
    if wetland:
        record=json.loads(Path(state['po_siose_info']['log']).read_text(encoding='utf-8'))
        item,=record['rules']
        assert item['rule']=='41100' and item['status']=='provisional',item
        assert 'CLC2018 324' in item['justification'],item
    if forestry:
        log=json.loads(Path(state['po_siose_info']['log']).read_text(encoding='utf-8'))
        rule,=log['rules']
        assert rule['rule']=='12100' and rule['status']=='provisional',rule
        assert 'CLC2018 211' in rule['justification'],rule
    stats=state['po_siose_result']['statistics']
    assert all(abs(stats[k]-expected)<1e-5 for k in ('min_mm','max_mm'))
    assert stats['stddev_mm']<1e-5
    if partial:
        assert state['po_siose_result']['valid_fraction']==15/16,state['po_siose_result']
        assert 'Media parcial' in ui.status.text()
        from caumax_consulta.po_soil import applied_basin_mean
        from caumax_consulta.siose_coverage import approved
        from unittest.mock import patch
        from qgis.PyQt.QtWidgets import QMessageBox
        choice=w.po_soil_choice()
        info=state['po_siose_info'];stats=state['po_siose_result']
        assert applied_basin_mean(choice,info,stats,source='siose') is None
        from caumax_consulta.basin_dialog import BasinDialog
        from caumax_consulta.clark_context import capture_saved
        basin_display=SimpleNamespace(_disposed=False,analysis=a,_delineation_cleared=False,_task=None,
            _surface_valid=True,_surface_pending=False,_resolution_pending=False,basin_hydrology_widget=w)
        def linked():
            return BasinDialog.rational_p0_input(basin_display)[2]
        def saved_context():
            return capture_saved(SimpleNamespace(analysis=a,query=parent.query,smoothing_state={'basin_hydrology':w.snapshot()}))
        assert linked() is None and saved_context().po_mean is None
        assert ui.partial_approval.isEnabled() and not ui.partial_approval.isHidden()
        assert not ui.coverage_map.isHidden()
        ui.show_coverage_map()
        diagnostic=ui.layer('diagnostic')
        assert diagnostic and diagnostic.isValid() and diagnostic.renderer().band()==2
        index=gdal.Open(str(Path(stats['source_path']).with_suffix('.classes.tif')))
        assert index.RasterCount==2
        assert (index.GetRasterBand(2).ReadAsArray()==3).sum()==1 # overlap excluded before cell overlay
        index=None
        with patch.object(QMessageBox,'question',return_value=QMessageBox.No):
            ui.toggle_partial_approval()
        assert not approved(choice,w.snapshot()['po_siose_info'],stats)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            ui.toggle_partial_approval()
        state=w.snapshot()
        assert approved(choice,state['po_siose_info'],stats)
        assert abs(applied_basin_mean(choice,state['po_siose_info'],stats,source='siose')-expected)<1e-5
        assert abs(linked()-expected)<1e-5 and abs(saved_context().po_mean-expected)<1e-5
        ui.toggle_partial_approval()
        assert applied_basin_mean(choice,w.snapshot()['po_siose_info'],stats,source='siose') is None
        assert linked() is None and saved_context().po_mean is None
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            ui.toggle_partial_approval()
        state=w.snapshot()
        print('Cobertura parcial: diagnóstico de celdas NoData en QGIS, autorización explícita y revocable.')
    assert not hasattr(ui,'download')
    soil_widget=w.po_soil_widget
    soil_widget.layout().activate()
    for widgets in (soil_widget.checks,soil_widget.values,soil_widget.info):
        assert widgets['hysogs'].y()==widgets['igme'].y()
        assert (widgets['hysogs'].geometry().right()<widgets['igme'].x() or widgets['igme'].geometry().right()<widgets['hysogs'].x())
    assert soil_widget.note.isHidden() and not soil_widget.note.text()
    assert soil_widget.apply.isHidden()
    soil_widget.sync(dict(checked=['hysogs','igme'],active='igme'),{},None)
    assert not soil_widget.apply.isHidden() and soil_widget.apply.currentData()=='igme'
    assert soil_widget.note.isHidden() and not soil_widget.note.text()
    soil_widget.sync(w.po_soil_choice(),state['po_siose_info'],state['po_siose_result'])
    assert ui.layer('po') and ui.info_button.isEnabled()
    if water:
        assert 'Agua artificial' in state['po_siose_info']['equivalence_notice']
        assert state['po_siose_result']['valid_fraction']==1.
        # Emulate an explicit, undocumented small-channel choice saved
        # on the very same WFS snapshot. The value alone cannot detect
        # a regression to the default reservoir label (both are zero).
        logpath=Path(state['po_siose_info']['log'])
        record=json.loads(logpath.read_text(encoding='utf-8'))
        item,=record['rules']
        assert item['rule']=='51220' and item['status']=='stable'
        item.update(rule='51120',clc='51120',description='Canales artificiales',
                    justification=siose_wfs.decision_note(siose_wfs.tagged(514),'51120',manual=True))
        logpath.write_text(json.dumps(record),encoding='utf-8')
    else:
        assert 'provisionales' in ui.status.text(),ui.status.text()
    assert ui.table.item(0,1).text()=='Uso del suelo CLC equivalente'
    assert ui.title.text()==w.po_source_checks['siose'].text()
    assert ui.layer('vector').fields().indexFromName('CODIIGE')>=0
    assert not ui.buffer.isChecked()
    print(f'WFS: cuarta capa, tabla equivalente, icono, P₀ = {expected} mm y sin buffer.')
    # Round-trip the real calculation files, including its WFS mosaic, and
    # then recalculate on the portable cache with network deliberately disabled.
    from caumax_consulta.project_files import read_archive,write_archive
    archive=folder/'po.hcproj'
    write_archive(archive,dict(settings={},session=state,panels={},map={},tab=0))
    restored=read_archive(archive,folder/'restored')['session']
    assert Path(restored['po_siose_info']['log']).is_file()
    assert Path(restored['po_siose_info']['wfs_cache_path']).is_file()
    assert Path(restored['po_siose_info']['clip']).is_file()
    assert Path(restored['po_siose_result']['source_path']).with_suffix('.classes.tif').is_file()
    if partial:
        from caumax_consulta.session_store import _basin_hydrology
        assert approved(choice,restored['po_siose_info'],restored['po_siose_result'])
        validated=_basin_hydrology(restored,a)
        assert approved(choice,validated['po_siose_info'],validated['po_siose_result'])
    if bare:
        logpath=Path(restored['po_siose_info']['log'])
        record=json.loads(logpath.read_text(encoding='utf-8'))
        item,=record['rules']
        item.update(rule='33120',clc='33120',status='auxiliar',
                    justification='Auxiliar WFS · CLC2018 331')
        logpath.write_text(json.dumps(record),encoding='utf-8')
    if wetland:
        # Simulate the old family-only automatic recommendation in a portable log.
        logpath=Path(restored['po_siose_info']['log'])
        record=json.loads(logpath.read_text(encoding='utf-8'))
        item,=record['rules']
        item.update(rule='32400-empantanadas',clc='32400',status='auxiliar',
                    justification='Auxiliar WFS · CLC2018 324')
        logpath.write_text(json.dumps(record),encoding='utf-8')
    w._apply(restored)
    def offline(*args):
        raise AssertionError('No debe acceder al WFS al recuperar la cobertura incrustada.')
    siose_wfs.fetch=offline
    dem2=folder/'dem5.tif';raster(dem2,5,100);parent.query.dem_path=dem2;parent.analysis=analysis(5);parent._igme_hydrogeology_controller.analysis=parent.analysis;w.set_analysis(parent.analysis);wait(ui)
    state=w.snapshot();assert state['po_siose_info']['resolution']==[5,5],ui.status.text()
    if partial:
        assert 'partial_approval' not in state['po_siose_info']
    assert abs(state['po_siose_result']['mean_mm']-expected)<1e-5
    assert QTextDocumentFragment.fromHtml(w.po_soil_widget.values['igme'].text()).toPlainText().startswith(
        f'P₀ medio: {expected:.2f} mm'.replace('.', ',')), w.po_soil_widget.values['igme'].text()
    if bare:
        record=json.loads(Path(state['po_siose_info']['log']).read_text(encoding='utf-8'))
        item,=record['rules']
        assert item['rule']=='33200' and item['status']=='provisional',item
        assert 'CLC2018 331' in item['justification'],item
    if wetland:
        record=json.loads(Path(state['po_siose_info']['log']).read_text(encoding='utf-8'))
        item,=record['rules']
        assert item['rule']=='41100' and item['status']=='provisional',item
        print('WFS 411: 2 mm provisionales con CLC 324, también al reabrir sin red.')
    if water:
        record=json.loads(Path(state['po_siose_info']['log']).read_text(encoding='utf-8'))
        rule,=record['rules']
        assert rule['rule']=='51120' and rule['status']=='stable',rule
        print('WFS 514: canal conservado, 0 mm válidos sin certificar el subtipo.')
    print('WFS: cambio de MDT a 5 m, recorte recalculado sin red usando la copia incrustada.')
    controller._disposed=True;ui.cancel_auto();QgsProject.instance().clear()
