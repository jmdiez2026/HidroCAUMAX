"""Integration with a real QGIS BasinDialog and synthetic native P₀ rasters.

No real national source is changed; all generated files use a temporary folder.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from dataclasses import replace
import time
import numpy as np
from osgeo import gdal
from qgis.core import QgsApplication,QgsCoordinateReferenceSystem,QgsProject,QgsRectangle
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.PyQt.QtCore import QEventLoop,QTimer
from qgis.gui import QgsMapCanvas,QgsMessageBar
from caumax_consulta.caumax_bridge import NativeQuery
from caumax_consulta.terrain import analyze_basin
from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.basin_hydrology import basin_raster_mean
from caumax_consulta.po_clip import clip_layer_path,BUFFER_METRES_PROPERTY
from caumax_consulta.po_style import ramp_labels

app=QgsApplication([],False)
app.initQgis()
p=QgsProject.instance()
crs=QgsCoordinateReferenceSystem('EPSG:25830')
p.setCrs(crs)
window=QMainWindow()
canvas=QgsMapCanvas(window)
canvas.setDestinationCrs(crs)
canvas.setExtent(QgsRectangle(400000,4594000,406000,4600000))
bar=QgsMessageBar(window)
iface=SimpleNamespace(mainWindow=lambda:window,mapCanvas=lambda:canvas,messageBar=lambda:bar,
                      setActiveLayer=lambda layer:None)
def wait(predicate):
    for _ in range(160):
        if predicate(): return
        loop=QEventLoop()
        QTimer.singleShot(50,loop.quit)
        loop.exec_()
    raise AssertionError('No se completó el recorte automático: '+str(bar.currentItem().text() if bar.currentItem() else 'sin aviso'))
def crops():
    return [l for l in p.mapLayers().values()
            if l.customProperty('HidroCAUMAX/hydrology_clipped') in ('po','po500','po_internal','po_siose')]
def only(kind):
    items=crops()
    return len(items)==1 and items[0].customProperty('HidroCAUMAX/hydrology_clipped')==kind
with TemporaryDirectory() as td:
    folder=Path(td)
    code=np.zeros((12,12),np.uint8)
    for row in range(3,8):
        for col in range(3,8):
            if col<7: code[row,col]=1
            elif row<7: code[row,col]=4
    def raster(name,arr,step,dtype):
        path=folder/(name+'.tif')
        ds=gdal.GetDriverByName('GTiff').Create(str(path),arr.shape[1],arr.shape[0],1,dtype)
        ds.SetProjection(crs.toWkt())
        ds.SetGeoTransform((400000,step,0,4600000,0,-step))
        ds.GetRasterBand(1).WriteArray(arr)
        ds=None
        return path
    mdt=raster('mdt',100+np.indices((12,12))[0]*-2+np.indices((12,12))[1]*-2,500,gdal.GDT_Float32)
    d8=raster('d8',code,500,gdal.GDT_Byte)
    miteco=raster('official500',np.full((12,12),15),500,gdal.GDT_Float32)
    adr=raster('official100',np.full((60,60),20),100,gdal.GDT_Float32)
    x,y=403750,4596250
    a=analyze_basin(str(d8),str(mdt),x,y,upstream_only=False)
    assert not a.touches_boundary
    q=NativeQuery(None,None,x,y,crs,str(d8),str(mdt),'MDT500 oficial · punto libre',source_kind='free_basin')
    with patch('caumax_consulta.resolution_controller.ResolutionController.discover'), \
         patch.object(BasinDialog,'_calculate_auto_basin_hydrology'), \
         patch('caumax_consulta.boundary_layers.storage_directory',return_value=folder), \
         patch('caumax_consulta.basin_dialog.results_directory',return_value=folder):
        dlg=BasinDialog(q,iface,window,initial_analysis=a)
        w=dlg.basin_hydrology_widget
        def stats(analysis):
            w.set_result('po500',basin_raster_mean(analysis,miteco,statistics=True))
            w.set_result('p0',basin_raster_mean(analysis,adr,statistics=True))
        stats(a)
        w.set_po_source('adr100')
        assert not crops()
        dlg.analysis_tabs.setCurrentIndex(3)
        wait(lambda: only('po500'))
        assert w.selected_po_source()=='miteco500'
        assert dlg._active_resolution_key=='500'
        old=clip_layer_path(crops()[0])
        assert old.exists()
        assert crops()[0].customProperty(BUFFER_METRES_PROPERTY,0)==0
        assert not w.po_miteco_buffer_check.isChecked()
        print('Entrada pestaña: MITECO 500, sin buffer, visible.')
        # Discovery is mocked above. Deliver a 500-only catalogue to exercise
        # the fallback preview until the synthetic fine MDT arrives below.
        dlg._resolution_options([dict(key='500', resolution=500., available=True),
                                 dict(key='25', resolution=25., available=False)])
        w.po_source_checks['adr100'].click()
        wait(lambda: only('po'))
        new=clip_layer_path(crops()[0])
        assert new.exists() and new!=old
        assert not old.exists(), 'Permanece el recorte MITECO antiguo'
        assert gdal.Open(str(new)).GetGeoTransform()[1]==100
        assert w.snapshot()['p0_result']['mean_mm']==20
        assert not w.po_buffer_check.isChecked()
        assert crops()[0].customProperty(BUFFER_METRES_PROPERTY,0)==0
        print('Cambio de fuente: nuevo recorte Adr100 sin buffer; borrado MITECO.')
        # Emulate a completed fine-model delivery, keeping the very same polygon.
        fine=replace(a,basin=replace(a.basin,cell_width=25,cell_height=25))
        dlg._detach_po_views()
        dlg.analysis=fine
        w.set_analysis(fine)
        w.set_po_source('adr100')
        stats(fine)
        dlg._po_auto_preview.schedule()
        wait(lambda: only('po'))
        latest=clip_layer_path(crops()[0])
        assert latest.exists() and latest!=new and not new.exists()
        assert crops()[0].customProperty('HidroCAUMAX/po_view_mdt_metres')==25
        assert gdal.Open(str(latest)).GetGeoTransform()[1]==100
        assert crops()[0].customProperty(BUFFER_METRES_PROPERTY,0)==0
        assert w.snapshot()['p0_result']['mean_mm']==20
        assert len(ramp_labels('po'))>=11
        print('Cambio de MDT: nueva máscara 25 m, fuente 100 m, antiguo eliminado.')
        dlg.dispose()
        dlg.close()
        app.processEvents()
    assert miteco.is_file() and adr.is_file()
    p.clear()
print('Recortes automáticos · integración superada.')
