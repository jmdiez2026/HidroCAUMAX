"""Numerical and live QGIS checks of spatial frames and exported comparison."""
import unittest
from datetime import datetime,timedelta
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
import tempfile
import numpy as np
from osgeo import gdal
from qgis.core import QgsApplication,QgsProject
from qgis.PyQt.QtWidgets import QMessageBox
from caumax_consulta.clark_engine import Event,solve
from caumax_consulta.clark_animation import spatial_frame,AnimationPanel
from caumax_consulta.clark_spatial import read_travel_grid,read_po_grid,NODATA
from caumax_consulta.clark_compare import read_hydrographs,ComparisonPanel
from test_clark_spatial import SpatialTests


class AnimationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QgsApplication.instance() or QgsApplication([],False)
        cls.app.initQgis()

    def test_loss_and_runoff_mass_conservation(self):
        rain=np.array([20.,50.,0.,15.]);cumulative=np.cumsum(rain)
        po=np.array([[5.,20.],[30.,0.]])
        mask=np.array([[True,True],[True,False]])
        for i in range(len(rain)):
            for mode,total in [('inc',rain[i]),('cum',cumulative[i])]:
                pe=spatial_frame(rain,cumulative,po,mask,i,'runoff_'+mode)
                loss=spatial_frame(rain,cumulative,po,mask,i,'loss_'+mode)
                np.testing.assert_allclose((pe+loss)[mask],total,rtol=1e-6)
                self.assertEqual(pe[1,1],NODATA)
            if rain[i]==0:self.assertTrue(np.all(pe[mask]>=0))

    def test_qgis_frames_and_user_removal(self):
        fixture=SpatialTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        grid=read_travel_grid(fixture.raster('d8.tif',[[2,4],[1,0]]),fixture.a)
        read_po_grid(grid,fixture.raster('po.tif',[[10,20],[30,40]]))
        start=datetime(2026,12,19)
        e=Event(start,start+timedelta(hours=4),300,(300,600),(30,70))
        result=solve(e,1600,1,.5,25,['clark','modclark'],
            distances=grid.cells,cell_areas=grid.areas,po_cells=grid.po[grid.mask])
        panel=AnimationPanel();self.addCleanup(panel.dispose)
        panel.set_result(result,SimpleNamespace(analysis=fixture.a,dem_path=''),grid)
        with patch.object(QMessageBox,'warning') as warning:panel.show_map();warning.assert_not_called()
        project=QgsProject.instance()
        layer=project.mapLayer(panel._raster_id)
        self.assertTrue(layer.isValid())
        self.assertEqual(panel.method.currentData(),'modclark')
        panel.slider.setValue(1)
        self.assertEqual(panel._raster_id,layer.id())
        ds=gdal.Open(str(panel._file))
        frame=ds.ReadAsArray();ds=None
        np.testing.assert_allclose(frame[grid.mask].mean(),result['methods']['modclark']['excess_mm'][1],rtol=1e-6)
        panel.variable.setCurrentIndex(3)
        ds=gdal.Open(str(panel._file));loss=ds.ReadAsArray();ds=None
        self.assertAlmostEqual(float(np.mean(loss[grid.mask])),
                               float(result['rain'][:2].sum()-result['methods']['modclark']['excess_mm'][:2].sum()),places=5)
        point=project.mapLayer(panel._point_id)
        f=next(point.getFeatures())
        self.assertAlmostEqual(f['caudal'],result['methods']['modclark']['q'][1])
        old_id=panel._raster_id
        project.removeMapLayer(old_id)
        self.assertIsNone(panel._raster_id)
        panel.slider.setValue(2)
        self.assertIsNone(panel._raster_id)
        panel.dispose()

    def test_compare_two_saved_hydrographs(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'hidrogramas.csv'
            p.write_text('inicio_intervalo;fin_intervalo;clark_caudal_m3s;modclark_caudal_m3s\n'
              '2026-12-19 00:00:00;2026-12-19 00:05:00;4,2;5,3\n'
              '2026-12-19 00:05:00;2026-12-19 00:10:00;7,5;9,2\n',encoding='utf-8-sig')
            values=read_hydrographs(p)
            panel=ComparisonPanel();panel.slots=[values['clark'],values['modclark']];panel.refresh()
            self.assertEqual(panel.table.rowCount(),2)
            self.assertEqual(panel.table.item(1,2).text(),'9,200')
            panel.plot.rowHovered.emit(1)
            self.assertEqual(panel.table.currentRow(),1)
            self.assertFalse(panel.plot.grab().isNull())
