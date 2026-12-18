"""Offscreen QGIS verification of compact P₀ cards."""
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QLabel
from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget

app=QgsApplication([],False)
app.initQgis()
w=BasinHydrologyWidget()
w.enable_internal_po()
w.resize(690,1000)
w.show()
app.processEvents()
for height in (1000,1600,2000):
    w.resize(690,height)
    app.processEvents()
    label=w.po_instruction_label
    assert label.height() <= label.fontMetrics().height()+12, label.height()
    header=w.po_edit_header
    assert header.text()=='Edición ráster recortado'
    assert header.styleSheet()==label.styleSheet()
    assert header.height() <= header.fontMetrics().height()+12
    bar=w._po_action_bars[w.selected_po_source()]
    assert header.y()+header.height() <= bar.y(), (header.geometry(),bar.geometry())
    assert header.y() >= w.po_source_checks['siose'].geometry().bottom()

for prefix in ('p0','po_miteco','po_internal','po_siose'):
    mean=getattr(w,prefix+'_label')
    stats=getattr(w,prefix+'_statistics_label')
    coverage=w.coverage_label if prefix=='p0' else getattr(w,prefix+'_coverage_label')
    w._refresh_po_statistics(None,mean,stats,coverage)
    assert 'Mediana' not in stats.text()
    record=dict(mean_mm=15.48,source_path='test',notes=[],coverage_fraction=1,valid_fraction=1,
                statistics=dict(median_mm=14,max_mm=22,min_mm=8,stddev_mm=6.11))
    w._refresh_po_statistics(record,mean,stats,coverage)
    assert stats.text()=='Máx: 22,00 mm · Mín: 8,00 mm · Desv.: 6,11 mm',stats.text()
    assert record['statistics']['median_mm']==14
    # Presentation does not read or format the median.
    record['statistics']['median_mm']=None
    w._refresh_po_statistics(record,mean,stats,coverage)
    assert 'mediana' not in stats.text().lower()
    assert stats.text()=='Máx: 22,00 mm · Mín: 8,00 mm · Desv.: 6,11 mm'
print('Cuatro tarjetas sin mediana, encabezado compacto y estadística interna conservada.')
