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
assert panel.checks['hysogs'].isChecked()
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
