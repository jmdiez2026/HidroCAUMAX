from types import SimpleNamespace
from qgis.core import QgsApplication
from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
app=QgsApplication([],False);app.initQgis()
w=BasinHydrologyWidget();w.enable_internal_po();w.resize(690,1600);w.show();app.processEvents()
for card in [w.clc2000_widget,w.siose_widget]:
    assert card.edit_button.isHidden() and card.export_button.isHidden()
    assert card.source_label.openExternalLinks()
    assert card.wms_button.height()==card.clip_button.height()
assert w.soil_groups_export_button.isHidden()
assert w._internal_panel.details_button.isHidden()
assert w.siose_controls.details.isHidden()
assert all(p.details_button.isHidden() for p in w.po_reference_panels.values())
panel=w.group_comparison
assert panel.checks['igme'].isChecked()
panel.checks['hysogs'].click()
w.set_soil_groups_summary([('B/D',.3,30),('A',.6,60),('Sin datos',.1,10)])
assert [panel.table.item(i,0).text() for i in range(panel.table.rowCount())]==list('ABCD')
assert 'Sin datos' in panel.text.text()
assert w.soil_groups_table.rowCount()==4
w.set_soil_groups_summary([('B/D',.3,30),('A',.7,70)])
assert 'B/D' in panel.text.text()
panel.set_igme_result(SimpleNamespace(rows=[SimpleNamespace(code='I-MB',family='MUY BAJA',area_km2=1.,percent=100.)]))
panel.checks['igme'].click()
assert not panel.checks['hysogs'].isChecked()
assert 'grupo D (100,0 %' in panel.text.text()
panel.checks['igme'].click()
assert panel.checks['igme'].isChecked()
panel.checks['hysogs'].click()
assert 'grupo A (70,0 %' in panel.text.text()
assert not panel.checks['igme'].isChecked()
print('Tarjetas compactas; fuentes enlazadas; tablas desplegadas; selector exclusivo e interpretación por fuente.')

# Check the actual QGIS renderer and features, not just the colour dictionary.
from unittest.mock import Mock
from qgis.core import QgsProject, QgsCoordinateReferenceSystem, QgsGeometry, QgsRectangle
from caumax_consulta.igme_hydrogeology_controller import IgmeHydrogeologyController
from caumax_consulta.igme_hydrogeology import HydrogeologyFeature, HydrogeologyRow
features, rows = [], []
for i,code in enumerate(('C-MA','Q-A','I-M','D-B','V-MB','AGUA*','X-A')):
    family = 'AGUA' if code == 'AGUA*' else ''
    shape = QgsGeometry.fromRect(QgsRectangle(i,0,i+1,1))
    features.append(HydrogeologyFeature(code,code,'',bytes(shape.asWkb()),family))
    rows.append(HydrogeologyRow(code,code,'',.000001,100/7,family))
result = SimpleNamespace(features=features, rows=rows,
    crs_wkt=QgsCoordinateReferenceSystem('EPSG:25830').toWkt())
panel.set_igme_result(result)
panel.checks['igme'].click()
assert panel.table.rowCount()==4
assert [panel.table.item(i,0).text() for i in range(4)]==list('ABCD')
assert 'Agua' in panel.message.text() and 'Sin datos' in panel.message.text()
assert panel.table.item(0,3).text()=='28,57'
project=QgsProject.instance()
ctrl=SimpleNamespace(group_panel=Mock(),project=project,result=result,_remove_group_clip=Mock())
IgmeHydrogeologyController._show_group_clip(ctrl)
layer=project.mapLayer(ctrl._group_layer_id)
assert [c.label() for c in layer.renderer().categories()]==list('ABCD')
assert sorted(f['GRUPO'] for f in layer.getFeatures())==list('AABCD')
assert len(result.features)==7
project.removeMapLayer(layer.id())
print('IGME: cuatro grupos en leyenda, atributos y tabla. Agua y huecos separados.')
