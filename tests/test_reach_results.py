import csv
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow
from caumax_consulta.reach_results import ReachResults, _regime


class ReachResultsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.window = QMainWindow()
        self.addCleanup(self.window.close)
        bed = np.array([100., 99., 98.])
        profiles = [[(0., z+2), (5., z), (7., z+1.5), (10., z+.3), (15., z+2)] for z in bed]
        result = dict(times=np.array([0., 60., 120.]),
                      stage=bed+np.array([[0, 0, 0], [1, .6, .2], [.4, .9, .8]]),
                      q=np.array([[0., 0, 0], [15, 11, 5], [6, 12, 10]]),
                      velocity=np.array([[0., 0, 0], [3, 2.5, 1], [1.5, 2, 1.5]]),
                      froude=np.array([[0., 0, 0], [1.2, 1, .5], [.8, .9, .7]]),
                      volume_in=1260., volume_out=900., volume_stored=360., balance_error=0.,
                      warnings=['Ejemplo sintético con lecho seco al inicio.'])
        self.view = ReachResults(None, [0., 110., 220.], profiles, result,
                                 datetime(2026, 12, 19, 23, 59), self.window)
        self.addCleanup(self.view.close)
        self.view.show()
        self.app.processEvents()

    def test_profiles_and_table_follow_the_same_time_and_station(self):
        view = self.view
        self.assertIn('Seco', view.readout.text())
        self.assertEqual(view.model.data(view.model.index(0, 8)), 'Seco')
        view.frame.stepUp()
        self.assertEqual(view.time.value(), 1)
        self.assertIn('20/12/2026 00:00:00', view.clock.text())
        self.assertIn('Supercrítico', view.readout.text())
        QTest.mouseClick(view.longitudinal, Qt.LeftButton, pos=view.longitudinal.graph.center().toPoint())
        self.assertEqual(view.station.value(), 1)
        self.assertEqual(view.table.currentIndex().row(), 1)
        self.assertEqual(view.model.data(view.model.index(1, 5)), '11,00')
        self.assertIn('Próximo a crítico', view.readout.text())
        self.assertAlmostEqual(view.transverse.water[0], 99.6)
        self.assertFalse(view.transverse.grab().isNull())
        view.tabs.setCurrentIndex(1)
        view.table.selectRow(2)
        self.assertEqual(view.station.value(), 2)
        self.assertIn('Subcrítico', view.readout.text())
        self.assertEqual(view.longitudinal.index, 2)
        self.assertEqual(_regime(1.e-7, 0), 'Seco')

    def test_playback_stops_at_end_and_close(self):
        view = self.view
        view.play.click()
        self.assertTrue(view.timer.isActive())
        view._step()
        view.play.click()
        self.assertFalse(view.timer.isActive())
        self.assertEqual(view.time.value(), 1)
        view.play.click()
        view._step()
        self.assertEqual(view.time.value(), 2)
        self.assertEqual(view.frame.value(), 2)
        self.assertFalse(view.timer.isActive())
        view.play.click()
        self.assertEqual(view.time.value(), 0)
        view.close()
        self.assertFalse(view.timer.isActive())

    def test_csv_all_stations_and_times_including_origin(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'resultado.csv'
            self.view.export_csv(path)
            with path.open('r', encoding='utf-8-sig', newline='') as file:
                rows = list(csv.reader(file, delimiter=';'))
            self.assertEqual(len(rows), 10)
            self.assertEqual(rows[1][2], 'ST0')
            self.assertEqual(rows[1][-1], 'Seco')
            self.assertEqual(rows[5][7], '11,0')
            self.assertEqual(rows[9][0], '2026-12-20 00:01:00')
            self.assertEqual(rows[9][2], 'ST2')
            self.assertEqual(rows[9][-1], 'Subcrítico')

    def test_cancelled_csv_keeps_previous_results(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'resultado.csv'
            path.write_bytes(b'old')
            self.view.export_csv(path, cancelled=lambda i: i>0)
            self.assertEqual(path.read_bytes(), b'old')

    def test_map_updates_all_three_rasters_and_only_releases_its_own_layers(self):
        from types import SimpleNamespace
        from osgeo import gdal, osr
        from qgis.core import QgsProject, QgsVectorLayer, QgsCoordinateReferenceSystem
        from qgis.gui import QgsMapCanvas
        from caumax_consulta.reach_terrain import cross_sections

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)/'terrain.tif'
        dem = gdal.GetDriverByName('GTiff').Create(str(path), 51, 9, 1, gdal.GDT_Float32)
        dem.SetGeoTransform((499982.5, 5., 0., 4600022.5, 0., -5.))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        dem.SetProjection(crs.ExportToWkt())
        y, x = np.indices((9, 51))
        dem.GetRasterBand(1).WriteArray(100.-(x-3)/22 + .25*np.abs(y-4))
        dem = None
        sections = cross_sections([(500000., 4600000.), (500220., 4600000.)], path, 110., 30.)
        project = QgsProject.instance()
        other = QgsVectorLayer('Point?crs=EPSG:25830', 'HidroCAUMAX · Crecida', 'memory')
        project.addMapLayer(other)
        self.addCleanup(project.removeMapLayer, other.id())
        previous = set(project.mapLayers())
        canvas = QgsMapCanvas(self.window)
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.view.iface = SimpleNamespace(mapCanvas=lambda:canvas)
        self.view.attach_map(path, sections)
        self.view.animate.click()
        self.addCleanup(self.view._close_map)
        view = self.view.map_view
        self.assertIsNotNone(view, self.view.map_note.text())
        ids = list(view.ids)
        self.assertEqual(len(ids), 3)
        self.assertEqual(set(project.mapLayers())-previous, set(ids))
        def values(i):
            layer = project.mapLayer(ids[i])
            self.assertEqual(layer.renderer().type(), 'singlebandpseudocolor')
            self.assertEqual(layer.crs().authid(), 'EPSG:25830')
            return gdal.Open(layer.source()).ReadAsArray()
        self.assertTrue(np.all(values(0) == -9999))
        self.view.time.setValue(1)
        self.assertEqual(view.ids, ids)
        self.assertEqual(values(0)[4, 25], 1.)
        self.assertAlmostEqual(values(1)[4, 25], .6, places=4)
        self.assertAlmostEqual(values(2)[4, 25], 2.5, places=4)
        self.view.map_layer.setCurrentIndex(2)
        root = project.layerTreeRoot()
        self.assertEqual([root.findLayer(key).isVisible() for key in ids], [False,False,True])
        self.view.time.setValue(2)
        self.assertAlmostEqual(values(1)[4, 25], .9, places=4)
        self.assertAlmostEqual(values(2)[4, 25], 2., places=4)
        self.view.animate.click()
        self.assertEqual(set(project.mapLayers()), previous)
        self.assertFalse(Path(view.temp.name).exists())
        self.view.animate.click()
        project.removeMapLayer(self.view.map_view.ids[1])
        self.app.processEvents()
        self.assertFalse(self.view.animate.isChecked())
        self.assertEqual(set(project.mapLayers()), previous)
