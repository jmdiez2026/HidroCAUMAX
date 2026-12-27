"""Supervised D8 picker: no tiny basins or jumps between branches."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsPointXY
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QPoint, QSize
from qgis.PyQt.QtGui import QPalette
from qgis.PyQt.QtWidgets import QDialog, QMainWindow, QProgressBar

from caumax_consulta.basin_dialog import BLUE_BUTTON_STYLE
from caumax_consulta.native_dialog_resize import _visible_frame
from caumax_consulta.supervised_outlet import Network, PreviewOutlet, initial_outlet, network_at, validate_basin
from caumax_consulta.supervised_outlet_dialog import OutletReviewDialog


class SupervisedOutletTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.wkt = QgsCoordinateReferenceSystem('EPSG:25830').toWkt()

    def setUp(self):
        self.counts = np.zeros((10, 10), np.uint32)
        self.codes = np.zeros_like(self.counts)
        self.counts[3, 3:6] = 60, 130, 55
        self.codes[3, 3:6] = 1, 4, 16
        self.counts[4:7, 4] = 131, 135, 140
        self.codes[4:6, 4] = 4
        self.click = (400112.5, 4600000-3.5*25)

    def network(self, previous=0):
        return network_at(self.counts, self.codes, (400000, 4600000), 25,
                          self.click, previous, self.wkt)

    def test_four_cells_and_collapsed_refinement_never_open(self):
        with self.assertRaisesRegex(ValueError, '4 celdas'):
            validate_basin(SimpleNamespace(cell_count=4, area_m2=2500))
        with self.assertRaisesRegex(ValueError, 'área'):
            validate_basin(SimpleNamespace(cell_count=100, area_m2=2500), 100000)
        self.counts[:] = 4
        with self.assertRaisesRegex(ValueError, 'tramo D8'):
            self.network()

    def test_choose_branch_and_return_to_junction(self):
        net = self.network()
        self.assertEqual(net.proposed, self.click)
        self.assertEqual(len(net.upstream(net.proposed)), 2)
        window = QMainWindow()
        window.canvas = QgsMapCanvas(window)
        window.setCentralWidget(window.canvas)
        window.setStyleSheet(BLUE_BUTTON_STYLE)
        window.resize(750, 520)
        window.move(0, 0)
        progress = QProgressBar(window.canvas)
        progress.setGeometry(565, 50, 165, 20)
        progress.setValue(67)
        window.show()
        self.app.processEvents()
        self.addCleanup(window.close)
        dialog = OutletReviewDialog(net, window, progress_bar=progress)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        frame = _visible_frame(dialog)
        right = min(window.screen().availableGeometry().right(), _visible_frame(window).right())
        self.assertEqual(frame.size(), QSize(615, 376))
        self.assertEqual(frame.right(), right)
        self.assertEqual(frame.top(), progress.mapToGlobal(QPoint(0, progress.height())).y())
        row = dialog.layout().itemAt(dialog.layout().count()-1).layout()
        buttons = [row.itemAt(index).widget() for index in range(row.count())]
        self.assertEqual({button.height() for button in buttons}, {dialog.confirm.sizeHint().height()})
        self.assertEqual(len({button.y() for button in buttons}), 1)
        edges = dialog._hidrocaumax_edge_resize.handles
        self.assertEqual(len(edges), 8)
        self.assertTrue(all(handle.isVisible() for handle in edges.values()))
        self.assertTrue(dialog.branch.isVisible())
        dialog.branch.setCurrentIndex(1)
        dialog.up.click()
        self.assertEqual(dialog.point, (self.click[0]+25, self.click[1]))
        self.assertFalse(dialog.up.isEnabled())
        dialog.down.click()
        self.assertEqual(dialog.point, self.click)
        dialog.down.click()
        self.assertEqual(dialog.point[1], self.click[1]-25)
        dialog.reset.click()
        self.assertEqual(dialog.point, self.click)
        self.assertTrue(dialog.confirm.isEnabled())

    def test_parallel_stream_cannot_capture_the_proposal_by_distance_alone(self):
        self.counts[3:5, 6] = 800, 801
        self.codes[3, 6] = 4
        net = self.network(800*625)
        self.assertEqual(net.proposed[0], self.click[0]+50)
        self.assertFalse(net.valid(self.click))
        self.assertTrue(net.valid(net.proposed))

    def test_coarse_preview_keeps_the_nearby_reach_with_the_known_contribution(self):
        adjacent = (self.click[0], self.click[1] + 200)
        downstream = (self.click[0], self.click[1] + 400)
        network = Network(self.click, self.click, 200,
                          {self.click: 80000., adjacent: 2890000000., downstream: 2900000000.},
                          {adjacent: downstream}, 2150000000., self.wkt)
        with patch('caumax_consulta.supervised_outlet.review_network', return_value=network):
            outlet = PreviewOutlet(2150000000.)
            self.assertEqual(outlet.select('d8.tif', None, self.click, lambda: False, lambda *_: None), adjacent)

    def test_initial_snap_uses_the_connected_reach_and_ignores_a_nearer_unrelated_stream(self):
        counts = np.zeros((8, 8), np.uint32)
        codes = np.zeros_like(counts)
        counts[3, 3], counts[3, 2] = 10, 17
        codes[3, 3], codes[3, 2] = 16, 8  # west and south-west to the main reach
        counts[4, 1:4] = 300, 260, 250
        codes[4, 2:4] = 16
        counts[2, 3] = 6000  # adjacent but disconnected
        origin = (400000., 4600000.)
        click = (400350., 4599650.)
        self.assertEqual(initial_outlet(counts, codes, (3, 3), origin, 100., click), (400350., 4599550.))
        codes[3, 3] = 0
        self.assertEqual(initial_outlet(counts, codes, (3, 3), origin, 100., click), click)

    def test_project_review_updates_and_removes_the_displacement(self):
        crs = QgsCoordinateReferenceSystem('EPSG:25830')
        window = QMainWindow()
        canvas = QgsMapCanvas(window)
        canvas.setDestinationCrs(crs)
        self.addCleanup(window.close)
        network = replace(self.network(80000), previous_step=100)
        dialog = OutletReviewDialog(network, window, project_map=canvas)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        self.assertFalse(dialog.displacement.isVisible())
        self.assertIn('Área MDT100 0,0800 km²', dialog.info.text())
        self.assertIn('0,0375 km²', dialog.branch.itemText(0))
        self.assertEqual(dialog.confirm.palette().color(QPalette.Button).name(), '#d7efdb')

        dialog.down.click()
        self.assertIn('25,0 m', dialog.info.text())
        self.assertIn('Área MDT25 0,0819 km²', dialog.info.text())
        self.assertTrue(dialog.displacement.isVisible())
        self.assertEqual(dialog.displacement.asGeometry().asPolyline(),
                         [QgsPointXY(*self.click), QgsPointXY(*dialog.point)])
        dialog.reset.click()
        self.assertFalse(dialog.displacement.isVisible())
        dialog.down.click()

        layout = dialog.layout()
        row = layout.itemAt(layout.count()-1).layout()
        buttons = [row.itemAt(index).widget() for index in range(row.count())]
        self.assertEqual([button.text() for button in buttons],
                         ['Aguas arriba', 'Aguas abajo', 'Volver a la propuesta', 'Aceptar cierre', 'Cancelar'])
        self.assertTrue(all(not button.icon().isNull() for button in buttons))
        self.assertEqual({button.height() for button in buttons}, {dialog.confirm.sizeHint().height()})
        buttons[-1].click()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertIsNone(dialog.displacement.scene())

    def test_refined_outlet_labels_follow_the_two_grid_sizes(self):
        window = QMainWindow()
        window.canvas = QgsMapCanvas(window)
        window.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.addCleanup(window.close)
        network = replace(self.network(80000), step=.5, previous_step=2)
        dialog = OutletReviewDialog(network, window, project_map=window.canvas)
        self.addCleanup(dialog.reject)
        self.assertIn('Área MDT0,5 0,0813 km²', dialog.info.text())
        self.assertIn('Área MDT2 0,0800 km²', dialog.info.text())

    def test_equal_areas_on_different_branches_are_rejected(self):
        from osgeo import ogr
        def basin(x):
            square = ogr.CreateGeometryFromWkt(
                f'POLYGON (({x} 0,{x+100} 0,{x+100} 100,{x} 100,{x} 0))')
            return SimpleNamespace(geometry_wkb=square.ExportToWkb(), cell_width=25,
                                   cell_count=16, area_m2=10000)
        validate_basin(basin(40), 10000, basin(0))
        with self.assertRaisesRegex(ValueError, 'comparte'):
            validate_basin(basin(60), 10000, basin(0))

    def test_preliminary_grid_uses_complete_blocks_only(self):
        from osgeo import gdal
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from caumax_consulta.supervised_outlet import preliminary_grid
        from caumax_consulta.dem_provider import NODATA
        with TemporaryDirectory() as root:
            out = Path(root)/'preview.tif'
            native = Path(root)/'origin.tif'
            with gdal.GetDriverByName('GTiff').Create(str(native), 8, 4, 1, gdal.GDT_Float32) as ds:
                ds.SetProjection(self.wkt)
                data = np.arange(32, dtype=np.float32).reshape(4,8)
                data[1,6] = NODATA
                ds.GetRasterBand(1).WriteArray(data)
            with patch('caumax_consulta.dem_provider.download_dem', return_value=native):
                preliminary_grid(None, (0,0,200,100), self.wkt, out, lambda: False, lambda n: None, None)
            with gdal.Open(str(out)) as ds:
                self.assertEqual(ds.GetGeoTransform()[1], 100.)
                self.assertEqual(ds.ReadAsArray().tolist(), [[13.5, NODATA]])
