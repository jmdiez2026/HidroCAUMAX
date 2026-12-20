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
from caumax_consulta.clark_animation import spatial_frame,AnimationPanel,_contribution_stops,BLUES,REDS,GREENS
from caumax_consulta.clark_routed_frames import ModClarkFrames,ROUTED_VARIABLES
from caumax_consulta.clark_spatial import read_travel_grid,read_po_grid,NODATA,TravelGrid
from caumax_consulta.clark_compare import read_hydrographs,ComparisonPanel
import test_clark_spatial as spatial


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

    def test_relative_flow_ramp_and_motion_against_travel_time(self):
        for cells in ([0.,0.],[.004,.004],[1.e-9,1.e-8,.003,.5]):
            data=np.array([NODATA,*cells],dtype=np.float32)
            before=data.copy()
            stops=_contribution_stops(data)
            np.testing.assert_array_equal(data,before)
            self.assertEqual(stops[0],(0.,BLUES[0]))
            if max(cells)==0:
                self.assertEqual(len(stops),1)
            else:
                self.assertEqual(stops[-1],(float(data.max()),BLUES[-1]))
                self.assertTrue(all(a[0]<b[0] for a,b in zip(stops,stops[1:])))

        # A pulse travels from cells with delays of 0, 6 and 12 steps.
        grid=TravelGrid(np.array([[0.,100.,200.]]),np.ones((1,3),bool),
                        (0.,25.,0.,0.,0.,-25.),'',625.,np.zeros((1,3)))
        start=datetime(2026,12,20)
        event=Event(start,start+timedelta(hours=2),300,(300,),(30.,))
        result=solve(event,1875.,1.,.16,0.,['modclark_ki'],distances=grid.cells,
                     cell_areas=grid.areas,po_cells=grid.po[grid.mask])
        frames=ModClarkFrames(result,grid)
        for i,peak_cell in [(0,0),(6,1),(12,2),(6,1),(0,0)]:
            data=frames.frame(i,'routed_q',NODATA)
            self.assertEqual(int(data.argmax()),peak_cell)
            self.assertEqual(_contribution_stops(data)[-1][0],float(data.max()))
            self.assertAlmostEqual(float(data.sum()),result['methods']['modclark_ki']['q'][i],places=7)

    def test_rain_and_discharge_chart_labels(self):
        from unittest.mock import MagicMock
        from caumax_consulta.clark_hydrograph import draw_chart,draw_rain
        from qgis.PyQt.QtGui import QPainter
        panel=SimpleNamespace(result={'event':SimpleNamespace(step_seconds=60),
            'rain':np.array([.125,1.25,0.]),
            'methods':{'modclark_ki':{'q':[0.,1.234,2.567],'peak_m3s':2.567}}},
            _cumulative=np.array([.125,1.375,1.375]))
        def texts(draw,frame):
            painter=MagicMock(spec=QPainter)
            draw(painter,panel,frame)
            return [call.args[-1] for call in painter.drawText.call_args_list]
        self.assertEqual(texts(draw_chart,1),['ModClark (distribuido)','Q = 1,23 m³/s','Qp = 2,57 m³/s','Tiempo 0,02 / 0,05 h'])
        self.assertEqual(texts(draw_rain,1),['Lluvia','P = 1,25 mm','Acumulada = 1,38 mm','Tiempo 0,02 / 0,05 h'])
        self.assertIn('P = 0,00 mm',texts(draw_rain,2))

    def test_icons_and_playback_states(self):
        panel=AnimationPanel()
        self.addCleanup(panel.dispose)
        panel.resize(900,280)
        panel.show()
        self.app.processEvents()
        self.assertLess(panel.variable.x(),panel.method.x())
        self.assertEqual(panel.variable.iconSize().width(),16)
        def colors(icon):
            image=icon.pixmap(16,16).toImage()
            return {image.pixelColor(x,y).name() for x in range(16) for y in range(16)
                    if image.pixelColor(x,y).alpha()>200}
        for i,color in enumerate(('#d22d32','#118148','#0756af','#d22d32','#118148')):
            palette=colors(panel.variable.itemIcon(i))
            self.assertIn(color,palette)
            self.assertEqual('#1b364d' in palette,i>=3)
        panel.set_result(dict(methods={'modclark_ki':{'q':[0.,1.]}},rain=[0.,2.],
            event=SimpleNamespace(start=datetime(2026,12,20),step_seconds=300)),None,None)
        panel.play.click()
        self.assertTrue(panel.timer.isActive())
        self.assertIn('#07873e',colors(panel.play.icon()))
        panel.play.click()
        self.assertFalse(panel.timer.isActive())
        self.assertIn('#d32231',colors(panel.play.icon()))
        panel.play.click()
        panel.home.click()
        self.assertEqual(panel.play.text(),'Reproducir')
        self.assertFalse(panel.timer.isActive())
        panel.close()

    def test_qgis_frames_and_user_removal(self):
        fixture=spatial.SpatialTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        grid=read_travel_grid(fixture.raster('d8.tif',[[2,4],[1,0]]),fixture.a)
        read_po_grid(grid,fixture.raster('po.tif',[[10,20],[30,40]]))
        start=datetime(2026,12,19)
        e=Event(start,start+timedelta(hours=4),300,(300,600),(30,70))
        result=solve(e,1600,1,.5,25,['clark','modclark_ki'],
            distances=grid.cells,cell_areas=grid.areas,po_cells=grid.po[grid.mask])
        panel=AnimationPanel();self.addCleanup(panel.dispose)
        self.assertFalse(panel.open_map.icon().isNull())
        self.assertFalse(panel.play.icon().isNull())
        self.assertFalse(panel.stop.icon().isNull())
        self.assertEqual(panel.open_map.iconSize().width(),16)
        self.assertEqual(panel.play.iconSize().width(),16)
        self.assertEqual(panel.stop.iconSize().width(),16)
        panel.set_result(result,SimpleNamespace(analysis=fixture.a,dem_path=''),grid)
        with patch.object(QMessageBox,'warning') as warning:panel.show_map();warning.assert_not_called()
        from qgis.gui import QgsMapCanvas
        from caumax_consulta.clark_hydrograph import OutletChart
        project=QgsProject.instance()
        canvas=QgsMapCanvas()
        canvas.resize(900,600)
        canvas.show()
        self.app.processEvents()
        self.addCleanup(canvas.close)
        canvas.setDestinationCrs(project.mapLayer(panel._point_id).crs())
        extent=project.mapLayer(panel._raster_id).extent()
        extent.scale(3.)
        canvas.setExtent(extent)
        panel._chart=OutletChart(canvas,panel)
        chart=panel._chart
        self.assertFalse(chart.grab().isNull())
        self.assertFalse(chart.rain_chart.grab().isNull())
        self.assertTrue(chart.rain_chart.isVisible())
        self.assertFalse(chart.geometry().intersects(chart.rain_chart.geometry()))
        rain_start=chart.rain_chart.grab().toImage()
        canvas.setRotation(15.)
        chart.reposition()
        self.assertFalse(chart.geometry().intersects(chart.rain_chart.geometry()))
        from qgis.core import QgsCoordinateReferenceSystem
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        canvas.setExtent(canvas.mapSettings().layerExtentToOutputExtent(project.mapLayer(panel._raster_id),extent))
        chart.reposition()
        self.assertTrue(chart.rain_chart.isVisible())
        self.assertTrue(canvas.viewport().rect().contains(chart.rain_chart.geometry()))
        layer=project.mapLayer(panel._raster_id)
        self.assertTrue(layer.isValid())
        self.assertEqual(panel.method.currentData(),'modclark_ki')
        self.assertEqual(panel.method.currentText(),'ModClark (distribuido)')
        self.assertEqual(panel.variable.currentData(),'routed_q')
        self.assertEqual(layer.renderer().legendSymbologyItems()[0][0],'Sin aporte')
        panel.slider.setValue(10)
        self.assertNotEqual(chart.rain_chart.grab().toImage(),rain_start)
        self.assertEqual(layer.renderer().legendSymbologyItems()[-1][1].name(),BLUES[-1])
        ds=gdal.Open(str(panel._file))
        frame=ds.ReadAsArray()
        self.assertEqual(ds.GetRasterBand(1).GetUnitType(),'m³/s por celda')
        ds=None
        np.testing.assert_allclose(frame[grid.mask].sum(),result['methods']['modclark_ki']['q'][10],rtol=1e-6)
        self.assertGreater(frame[grid.mask].sum(),0)
        panel.variable.setCurrentIndex(panel.variable.findData('runoff_inc'))
        panel.slider.setValue(1)
        self.assertEqual(layer.renderer().legendSymbologyItems()[-1][1].name(),REDS[-1])
        self.assertEqual(panel._raster_id,layer.id())
        ds=gdal.Open(str(panel._file))
        frame=ds.ReadAsArray();ds=None
        np.testing.assert_allclose(frame[grid.mask].mean(),result['methods']['modclark_ki']['excess_mm'][1],rtol=1e-6)
        panel.variable.setCurrentIndex(panel.variable.findData('loss_cum'))
        self.assertEqual(layer.renderer().legendSymbologyItems()[-1][1].name(),GREENS[-1])
        ds=gdal.Open(str(panel._file));loss=ds.ReadAsArray();ds=None
        self.assertAlmostEqual(float(np.mean(loss[grid.mask])),
                               float(result['rain'][:2].sum()-result['methods']['modclark_ki']['excess_mm'][:2].sum()),places=5)
        point=project.mapLayer(panel._point_id)
        f=next(point.getFeatures())
        self.assertAlmostEqual(f['caudal'],result['methods']['modclark_ki']['q'][1])
        self.assertEqual(panel.method.count(),1)
        self.assertEqual(panel.method.findData('clark'),-1)
        self.assertEqual([panel.variable.itemData(i) for i in range(panel.variable.count())],
                         ['runoff_inc','loss_inc','routed_q','runoff_cum','loss_cum'])
        self.assertEqual((panel.stride.value(),panel.speed.value()),(1,500))
        for button in (panel.home,panel.loop,panel.record):
            self.assertFalse(button.icon().isNull())
            self.assertEqual(button.iconSize().width(),16)
        panel.loop.click()
        panel.slider.setValue(panel.slider.maximum())
        panel.advance()
        self.assertEqual(panel.slider.value(),0)
        panel.advance()
        panel.home.click()
        self.assertEqual(panel.slider.value(),0)
        from qgis.PyQt.QtWidgets import QFileDialog
        from qgis.PyQt.QtGui import QImage
        with tempfile.TemporaryDirectory() as folder:
            dest=Path(folder)/'episode.mp4'
            panel.stride.setValue(panel.slider.maximum())
            with patch.object(QFileDialog,'getSaveFileName',return_value=(str(dest),'')), patch.object(QMessageBox,'warning') as warning:
                panel.record_mp4()
                warning.assert_not_called()
            video=dest.read_bytes()
            self.assertIn(b'moov',video)
            self.assertEqual(video.count(b'\xff\xd8\xff'),2)
            start=video.index(b'\xff\xd8\xff')
            self.assertEqual(QImage.fromData(video[start:],'JPEG').width(),1280)
            self.assertEqual(panel.slider.value(),0)
        self.assertEqual(chart.rain_chart.grab().toImage(),rain_start)
        old_id=panel._raster_id
        project.removeMapLayer(old_id)
        self.assertIsNone(panel._chart)
        self.assertTrue(chart.isHidden())
        self.assertTrue(chart.rain_chart.isHidden())
        self.assertIsNone(panel._raster_id)
        panel.slider.setValue(2)
        self.assertIsNone(panel._raster_id)
        panel.set_result(dict(result,methods={'clark':result['methods']['clark']}),None,None)
        self.assertFalse(panel.play.isEnabled())
        self.assertFalse(panel.record.isEnabled())
        panel.dispose()

    def test_distributed_routing_conserves_each_interval_and_random_seek(self):
        grid=TravelGrid(np.array([[0.,125.,350.],[700.,999.,-1.]]),
                        np.array([[True,True,True],[True,True,False]]),
                        (0.,25.,0.,0.,0.,-25.),'',625.,
                        np.array([[5.,5.,35.],[20.,0.,NODATA]]))
        start=datetime(2026,12,19)
        for rain,r in [((30.,0.,75.,15.),.8),((30.,0.,75.,15.),300/7200),((0.,0.,0.,0.),.8)]:
            event=Event(start,start+timedelta(hours=12),300,(300,600,900,1200),rain)
            result=solve(event,3125,1.37,r,13.,['modclark_ki'],
                distances=grid.cells,cell_areas=grid.areas,po_cells=grid.po[grid.mask])
            frames=ModClarkFrames(result,grid);m=result['methods']['modclark_ki']
            order=list(range(len(result['rain'])))+[0,17,5,100,10,1,143]
            for i in order:
                for name,expected,factor in [
                    ('routed_q',m['q'][i],1.),
                    ('routed_inc',m['q'][i]*300,625/1000),
                    ('routed_cum',m['q'][:i+1].sum()*300,625/1000),
                    ('routed_volume',m['q'][:i+1].sum()*300,1.),
                    ('translated_inc',m['arrival'][i]*300,625/1000),
                    ('translated_cum',m['arrival'][:i+1].sum()*300,625/1000),
                    ('routed_storage',(m['arrival'][:i+1]-m['q'][:i+1]).sum()*300,1.)]:
                    actual=frames.values(i,name)
                    self.assertTrue((actual>=-1e-12).all())
                    self.assertLessEqual(actual.max(),frames.legend_max(name)+1e-10)
                    np.testing.assert_allclose(actual.sum()*factor,expected,rtol=1e-9,atol=1e-8)
                self.assertEqual(frames.frame(i,'routed_q',NODATA)[1,2],NODATA)
            if rain[0]>0:
                q0=frames.values(0,'routed_q')
                self.assertGreater(q0[0],0.)
                self.assertEqual(q0[1],0.) # same P₀, different travel time
                self.assertGreater(frames.values(19,'routed_q').sum(),0.)
                self.assertAlmostEqual(frames.values(143,'routed_storage').sum(),m['storage_m3'],places=9)

    def test_compare_two_saved_hydrographs(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'hidrogramas.csv'
            p.write_text('inicio_intervalo;fin_intervalo;clark_caudal_m3s;modclark_caudal_m3s\n'
              '2026-12-19 00:00:00;2026-12-19 00:05:00;4,2;5,3\n'
              '2026-12-19 00:05:00;2026-12-19 00:10:00;7,5;9,2\n',encoding='utf-8-sig')
            values=read_hydrographs(p)
            panel=ComparisonPanel();panel.slots=[values['clark'],values['modclark']];panel.refresh()
            self.assertEqual(panel.table.rowCount(),2)
            self.assertEqual(panel.table.item(0,0).text(),'0')
            self.assertEqual(list(values['clark'].times),[0.,300.])
            self.assertEqual(panel.table.item(1,2).text(),'9,2')
            panel.plot.rowHovered.emit(1)
            self.assertEqual(panel.table.currentRow(),1)
            self.assertFalse(panel.plot.grab().isNull())
