"""Automatic SIOSE AR refresh with previously approved equivalences in QGIS.

A new signature must stop calculation and ask for review, never guess.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sqlite3

from osgeo import gdal, ogr, osr
from qgis.core import QgsApplication, QgsProject
from qgis.PyQt.QtCore import QEventLoop, QTimer
from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
from caumax_consulta.siose_layers import load_pair
from caumax_consulta.siose_ar_dialog import read_approved_rules, write_approved_po
from caumax_consulta import storage_layout

app=QgsApplication([],False)
app.initQgis()
srs=osr.SpatialReference()
srs.ImportFromEPSG(25830)
wkt=srs.ExportToWkt()

def geometry(x0,x1):
    return ogr.CreateGeometryFromWkt(f'POLYGON (({x0} 10,{x1} 10,{x1} 30,{x0} 30,{x0} 10))')

def analysis(x1,step):
    geom=geometry(10,x1)
    return SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),crs_wkt=wkt,
                           area_m2=geom.GetArea(),cell_width=step,cell_height=step)

def raster(path,step,value):
    n=int(100/step)
    ds=gdal.GetDriverByName('GTiff').Create(str(path),n,n,1,gdal.GDT_Float32)
    ds.SetGeoTransform((0,step,0,100,0,-step))
    ds.SetProjection(wkt)
    ds.GetRasterBand(1).Fill(value)
    ds=None

def wait(ui):
    for _ in range(100):
        loop=QEventLoop()
        QTimer.singleShot(50,loop.quit)
        loop.exec_()
        if ui.auto_task is None and not ui.auto_timer.isActive():
            return
    raise AssertionError('El cálculo automático no terminó')

with TemporaryDirectory() as tmp:
    folder=Path(tmp)
    storage_layout.results_directory=lambda *a,**k:folder
    path=folder/'siose.gpkg'
    ds=ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
    layer=ds.CreateLayer('T_POLIGONOS',srs=srs,geom_type=ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn('ID_POLYGON',ogr.OFTString))
    for ident,x0,x1 in [('1',10,30),('2',30,50)]:
        feature=ogr.Feature(layer.GetLayerDefn())
        feature.SetField('ID_POLYGON',ident)
        feature.SetGeometry(geometry(x0,x1))
        assert layer.CreateFeature(feature)==0
    feature=layer=ds=None
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE T_VALORES (ID_POLYGON TEXT, ID_COBERTURA INTEGER, ID_ATRIBUTOS TEXT, SUPERF_POR REAL, DA_CPROD_GRUPO INTEGER)')
        db.executemany('INSERT INTO T_VALORES VALUES (?,?,?,?,?)',
           [('1',210,'31',100,1),('2',316,'47',100,None)])
    db.close()  # The sqlite3 context commits but does not close the file on Windows.
    soil=folder/'soil.tif'
    raster(soil,5,3)
    dem=folder/'dem10.tif'
    raster(dem,10,100)
    a=analysis(30,10)
    inventory,ring=load_pair(str(path),a,10,lambda:False)
    key=(210,(31,),(),1)
    selected={key:'21100-cereales-R'}
    target=folder/'approved.tif'
    result=write_approved_po(a,dem,soil,str(path),inventory,None,selected,{key:''},target,0,lambda:False)
    log=target.with_suffix('.siose.json')
    assert read_approved_rules(log)[1]==selected

    w=BasinHydrologyWidget()
    w.enable_internal_po()
    w.set_analysis(a)
    w.set_po_soil_choice(dict(checked=['hysogs'],active='hysogs'))
    w.set_po_source('siose')
    ui=w.siose_controls
    parent=SimpleNamespace(analysis=a,query=SimpleNamespace(dem_path=dem),
         _surface_valid=True,_resolution_pending=False,_surface_pending=False,
         _saving_project=False,_soil_basin_controller=SimpleNamespace(project_source=soil),
         iface=SimpleNamespace(setActiveLayer=lambda layer:None))
    controller=SimpleNamespace(dialog=parent,widget=w,project=QgsProject.instance(),_disposed=False)
    ui.connect_controller(controller)
    ui.accept_result(result,0,target.with_suffix('.recorte.tif'),log)
    # A different MDT with the same outline generates a new raster, retaining
    # precisely the confirmed SIOSE signature, without any modal dialog.
    new_dem=folder/'dem5.tif'
    raster(new_dem,5,100)
    parent.query.dem_path=new_dem
    parent.analysis=analysis(30,5)
    w.set_analysis(parent.analysis)
    wait(ui)
    state=w.snapshot()
    assert state['po_siose_info']['resolution']==[5,5],ui.status.text()
    out=gdal.Open(state['po_siose_result']['source_path'])
    assert out.GetGeoTransform()[1]==5 and state['po_siose_result']['mean_mm']==14
    assert read_approved_rules(state['po_siose_info']['log'])[1]==selected
    out=None
    print('SIOSE AR: MDT nuevo, equivalencias conservadas, tabla actualizada.')
    parent.analysis=analysis(50,5)
    # Simulate the dialog preserving the user's source across a newly
    # delineated basin.
    w.set_analysis(parent.analysis)
    w.set_po_source('siose')
    wait(ui)
    assert 'po_siose_result' not in w.snapshot(),w.snapshot()
    assert 'requieren supervisión' in ui.status.text(),ui.status.text()
    print('SIOSE AR: nueva cobertura pendiente de supervisión; sin resultado obsoleto.')
    ui.cancel_auto()
    QgsProject.instance().clear()
print('Recálculo automático supervisado de SIOSE AR superado.')
