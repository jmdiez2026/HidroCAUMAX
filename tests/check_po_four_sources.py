"""Run separately with QT_QPA_PLATFORM=offscreen PYTHONPATH=src in a fresh QGIS process."""
from qgis.core import QgsApplication
a=QgsApplication([],False);a.initQgis()
from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
from types import SimpleNamespace
from osgeo import osr,ogr
s=osr.SpatialReference()
s.ImportFromEPSG(25830)
geom=ogr.CreateGeometryFromWkt('POLYGON ((10 10,30 10,30 30,10 30,10 10))')
analysis=SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),crs_wkt=s.ExportToWkt(),area_m2=400,cell_width=25,cell_height=25)
w=BasinHydrologyWidget()
w.enable_internal_po()
w.set_analysis(analysis)
for n in ('adr100','internal','siose','miteco500'):
 w.po_source_checks[n].click()
 print(n,w.selected_po_source(),w.po_source_checks['siose'].text(),w._internal_panel.isHidden())
w.resize(690,2000)
w.fit_width(690)
for scale in (500,25,5,2,.5):
 analysis.cell_width=analysis.cell_height=scale
 w.set_analysis(analysis)
 w.fit_width(690)
 layout=w._po_source_layout
 for src,r,c in [('miteco500',0,0),('adr100',0,1),('internal',4,0),('siose',4,1)]:
    check=w.po_source_checks[src]
    assert layout.itemAtPosition(r,c).widget() is check,(src,r,c)
    panel={'internal':w._internal_panel,'siose':w.siose_controls,**w.po_reference_panels}[src]
    assert panel.title.text()==check.text(),(panel.title.text(),check.text())
    if r:
        v=str(scale).replace('.',',')
        assert check.text().endswith(v+' x '+v),check.text()

from caumax_consulta.siose_layers import layer_for,from_layer,split_inventory,export_layer
from caumax_consulta.siose_ar import make_cover
from caumax_consulta.internal_po import compute_internal_po
from caumax_consulta.po_clip import clip_po_to_basin
from caumax_consulta.crop_edit import read_edit_grid,_prepare_edited_clip
from caumax_consulta.basin_hydrology import basin_raster_mean,basin_fingerprint
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QEventLoop,QTimer
from osgeo import gdal
from pathlib import Path
from tempfile import TemporaryDirectory

ui=w.siose_controls
analysis.cell_width=analysis.cell_height=5
w.set_analysis(analysis)
p=(316,(47,))
q=(210,(31,),(),1)
inv=({'p':(analysis.geometry_wkb,400)},{'p':[(p,.25),(q,.75)]},{p:100,q:300},400)
layer=layer_for(inv,analysis,'Prueba')
back=from_layer(layer,analysis)
print('back',back[2])
assert back[2]==inv[2]
with TemporaryDirectory() as tmp:
 d=Path(tmp)
 export_layer(layer,d/'l.gpkg',QgsProject.instance())
 for name,value in [('dem',100),('soil',3),('a',12),('b',18)]:
    ds = gdal.GetDriverByName('GTiff').Create(str(d/(name+'.tif')),8,8,1,gdal.GDT_Float32)
    ds.SetGeoTransform((0,5,0,40,0,-5))
    ds.SetProjection(analysis.crs_wkt)
    ds.GetRasterBand(1).Fill(value)
    ds=None
 target=d/'s.tif'
 cover=make_cover(inv,{p:'33400',q:'21100-cereales-R'},analysis.crs_wkt)
 parent_geom=ogr.CreateGeometryFromWkt('POLYGON ((0 0,40 0,40 40,0 40,0 0))')
 context=split_inventory(analysis,({'c':(bytes(parent_geom.ExportToWkb()),1600)},
                                  {'c':[(p,1)]},{p:1600},1600),ring=True)
 assert context[2][p]==1200
 context_cover=make_cover(context,{p:'33400'},analysis.crs_wkt)
 for item in context_cover.features:
    item.po_code='buffer_'+item.po_code
 cover.buffered_features=context_cover.features
 buffered=compute_internal_po(analysis,d/'dem.tif',d/'soil.tif',cover,d/'buffer.tif',buffer_metres=5)
 assert buffered['stats']['mean_mm']==12
 assert gdal.Open(str(d/'buffer.tif')).ReadAsArray()[0,1]==6
 result=compute_internal_po(analysis,d/'dem.tif',d/'soil.tif',cover,target)
 clip=clip_po_to_basin(str(target),analysis.geometry_wkb,analysis.crs_wkt,d/'clip.tif',kind='po_internal',buffer_all_touched=True)
 ui.parent=SimpleNamespace(analysis=analysis,iface=SimpleNamespace(setActiveLayer=lambda l:None))
 ui.accept_result(result,0,clip,'')
 ui.controller=SimpleNamespace(_disposed=False)
 ui.controller.dialog=ui.parent
 ui.connect_controller(ui.controller)
 grid=read_edit_grid(clip,str(target),'po_internal',basin_fingerprint(analysis))
 rows=[]
 edited,_=_prepare_edited_clip(analysis,grid,{(0,0):28.},d/'edit.tif',cancelled=lambda:False,progress=lambda _:None,internal_rows=rows)
 assert abs(edited['mean_mm']-13.)<.001,edited
 clc=SimpleNamespace(crs_wkt=analysis.crs_wkt,buffered_features=(),
                     features=[SimpleNamespace(geometry_wkb=analysis.geometry_wkb,po_code='31200')])
 clc_result=compute_internal_po(analysis,d/'dem.tif',d/'soil.tif',clc,d/'clc.tif')
 clc_clip=clip_po_to_basin(str(d/'clc.tif'),analysis.geometry_wkb,analysis.crs_wkt,d/'clc_clip.tif',kind='po_internal')
 w.set_internal_po_result(clc_result['stats'],dict(rows=clc_result['rows']))
 assert {row['code']:row['percent'] for row in result['rows']}=={'33400':25.,'21100':75.}

 for src,name,kind in [('adr100','a','p0'),('miteco500','b','po500')]:
    st=basin_raster_mean(analysis,str(d/(name+'.tif')),statistics=True)
    w.set_result(kind,st)
 def wait():
    loop=QEventLoop();QTimer.singleShot(280,loop.quit);loop.exec_()
 for n in ('adr100','miteco500','siose','internal','adr100','miteco500'):
    w.po_source_checks[n].click()
    wait()
    ref=w.po_reference_panels.get(n)
    heading=(ref or (ui if n=='siose' else w._internal_panel)).title
    assert heading.text()==w.po_source_checks[n].text()
    assert heading.font().bold() or 'bold' in heading.styleSheet()

    if ref:
        print(n,ref.status.text(),ref.interpretation.text())
        assert ref.table._rows and ref.interpretation.text()
        assert ref.table._rows[0]['po']==(12 if n=='adr100' else 18)
    else:
        print(n,ui.text.text() if n=='siose' else w._internal_panel.interpretation.text())
    assert sum(not v.isHidden() for v in [ui.panel,w._internal_panel,*w.po_reference_panels.values()])==1
    assert sum(not v.isHidden() for v in w._po_action_bars.values())==1
    row = w._po_action_rows[n]
    export = {'siose': ui.export, 'internal': w.po_internal_export_button,
              'adr100': w.po_export_button, 'miteco500': w.po_miteco_export_button}[n]
    clip_button = {'siose': ui.clip, 'internal': w.po_internal_clip_button,
            'adr100': w.po_clip_button, 'miteco500': w.po_miteco_clip_button}[n]
    assert clip_button.text() == 'Recortar capa Po'
    assert row.indexOf(w.po_comparison_row) == row.indexOf(export)+1
    assert w.po_comparison_row.parent() is w._po_action_bars[n]
    assert w.po_satellite_check.parent() is w.po_comparison_row
 # Keep the outline and source result fixed but change the MDT metadata:
 # the active detail task must be replaced, not reuse the previous breakdown.
 ref=w.po_reference_panels['miteco500']
 old_key=ref._context_grid
 analysis.cell_width=analysis.cell_height=2
 w.set_analysis(analysis)
 wait()
 assert ref._context_grid!=old_key and ref._context_grid[1:]==(2,2)
 assert ref.table._rows and all(row['po']==18 for row in ref.table._rows)
 assert not w._state.get('po_internal_result') and not w._state.get('po_siose_result')
 # Restore the original grid's results before testing map selection.
 analysis.cell_width=analysis.cell_height=5
 w.set_analysis(analysis)
 ui.accept_result(result,0,clip,'')
 w.set_internal_po_result(clc_result['stats'],dict(rows=clc_result['rows']))
 w.po_source_checks['siose'].click()
 from caumax_consulta.po_pick import matching_rows
 from qgis.core import QgsPointXY,QgsCoordinateReferenceSystem
 print("pick",matching_rows(analysis,w._state,"po_siose",ui.table._rows,QgsPointXY(12,12),QgsCoordinateReferenceSystem("EPSG:25830"),QgsProject.instance()))
 analysis.cell_width=analysis.cell_height=5
 w.show()
 wait()
 assert abs(w.siose_widget.width()-w.clc2000_widget.width())<=1
 from caumax_consulta.internal_po_highlight import InternalPoHighlight
 from qgis.gui import QgsMapCanvas
 from qgis.core import QgsRectangle
 from qgis.PyQt.QtWidgets import QDialog
 from qgis.PyQt.QtCore import QPoint
 from qgis.PyQt.QtTest import QTest
 from qgis.PyQt.QtCore import Qt
 from qgis.core import QgsRasterLayer
 canvas=QgsMapCanvas()
 canvas.resize(400,400)
 canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
 canvas.setExtent(QgsRectangle(10,10,30,30))
 canvas.show()
 class Fake(QDialog):
    def _active_clip_layer(self,kind):return self.layers.get(kind)
    def _po_kind(self,source):return dict(siose='po_siose',internal='po_internal',adr100='po',miteco500='po500')[source]
    def setActiveLayer(self,l):self.current=l
    def activeLayer(self):return self.current
    def mapCanvas(self):return canvas
    def messageBar(self):return self
    def pushMessage(self,*a,**kw):print('ERROR',a)
 f=Fake()
 f._disposed=False
 f.basin_hydrology_widget=w
 f.analysis=analysis
 f.iface=f
 f.layers={}
 for code,path in [('po',d/'a.tif'),('po500',d/'b.tif'),('po_internal',clc_clip)]:
    f.layers[code]=QgsProject.instance().addMapLayer(QgsRasterLayer(str(path),code,'gdal'))
 f.current=ui.layer('po')
 canvas.setLayers([f.current,*f.layers.values()])
 hi=InternalPoHighlight(f)
 for src in ['siose','internal','miteco500','adr100']:
    w.po_source_checks[src].click()
    wait()
    kind=f._po_kind(src)
    t=hi._tables[kind]
    assert t._rows
    t._clicked(2,5)
    wait()
    print('MAP',src,hi._layer_id,hi._item is not None,hi._mask is not None)
    assert hi._mask and hi._item
    QTest.mouseClick(canvas.viewport(),Qt.LeftButton,Qt.NoModifier,QPoint(180,180))
    wait()
    picks=[x.row() for x in t.selectionModel().selectedRows()]
    print('PICKS',picks)

    assert picks==([2,3] if src=='siose' else [2]),(src,picks)
 hi.dispose()
 from caumax_consulta.po_comparison import PoComparison
 project=QgsProject.instance()
 root=project.layerTreeRoot()
 compare=PoComparison(f)
 compare.sync()
 assert w.po_comparison_row.isEnabled()
 original=list(root.layerOrder())
 initial_visibility={l.id():root.findLayer(l.id()).isVisible() for l in original}
 for custom in (False,True):
    root.setHasCustomLayerOrder(custom)
    if custom:
        root.setCustomLayerOrder(original[::-1])
    order=list(root.layerOrder())
    w.po_satellite_check.click()
    assert compare.saved and compare.saved[1]
    satellite=project.mapLayer(compare.saved[0])
    assert satellite.isValid() and satellite.name()=='Google Satellite'
    for i,src in enumerate(('siose','internal','miteco500','adr100')):
        w.po_source_checks[src].click()
        wait()
        crop=compare.crop()
        layers=list(root.layerOrder())
        assert layers[layers.index(crop)+1]==satellite
        assert all(root.findLayer(l.id()).isVisible()==(l==crop) for l in original)
        assert root.findLayer(satellite.id()).isVisible()
        values={l.id():l.renderer().opacity() for l in original if l!=crop}
        for v in (0,100,23+i):
            w.po_transparency.setValue(v)
            assert abs(crop.renderer().opacity()-(1-v/100))<1e-6
            assert not hasattr(w, 'po_transparency_percent')
        assert all(abs(l.renderer().opacity()-values[l.id()])<1e-6 for l in original if l!=crop)
    w.po_satellite_check.click()
    wait()
    assert list(root.layerOrder())==order
    assert not compare.saved
    assert {l.id():root.findLayer(l.id()).isVisible() for l in original}==initial_visibility
 root.setHasCustomLayerOrder(False)
 group=root.addGroup('Fondo de prueba')
 bg=QgsRasterLayer(str(d/'b.tif'),'Satélite existente','gdal')
 bg.setCustomProperty('HidroCAUMAX/service_id','google_satellite')
 project.addMapLayer(bg,False)
 group.addLayer(bg).setItemVisibilityChecked(False)
 w.po_satellite_check.click()
 wait()
 assert compare.saved[0]==bg.id() and not compare.saved[1]
 assert root.findLayer(bg.id()).isVisible()
 w.po_satellite_check.click()
 wait()
 assert root.findLayer(bg.id()).parent()==group and not root.findLayer(bg.id()).isVisible()
 project.removeMapLayer(bg.id())
 root.removeChildNode(group)
 w.po_source_checks['siose'].click()
 wait()
 assert w.po_transparency.value()==23
 w.po_satellite_check.click()
 wait()
 hidden=f.layers.pop('po')
 w.po_source_checks['adr100'].click()
 wait()
 assert not w.po_comparison_row.isEnabled() and not compare.saved
 f.layers['po']=hidden
 compare.dispose()
 print('Controles de transparencia y orden de Google Satellite correctos.')
 canvas.close()
 for lyr in list(f.layers.values())+[ui.layer('po')]:
    QgsProject.instance().removeMapLayer(lyr.id())
 print('Comprobación de las cuatro fuentes de P₀ superada.')
