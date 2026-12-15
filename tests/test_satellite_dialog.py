"""Toolbar, calendar windows, changing the watershed, and offline task completion."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QDate, Qt
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapCanvas

from caumax_consulta import satellite_dialog as ui
from caumax_consulta.satellite_area import OWNER_PROPERTY
from caumax_consulta.layer_hover_raster import raster_lines


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.window = QMainWindow()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.freeze(True)
        self.project = QgsProject.instance()
        self.previous = set(self.project.mapLayers())
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.iface = SimpleNamespace(mainWindow=lambda: self.window, mapCanvas=lambda: self.canvas)
        self.layer = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Divisoria de ensayo', 'memory')
        self.canvas.setDestinationCrs(self.layer.crs())
        self.layer.setCustomProperty(OWNER_PROPERTY, 'test')
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromWkt(
            'POLYGON((400000 4500000,400200 4500000,400200 4500200,400000 4500200,400000 4500000))'))
        self.layer.dataProvider().addFeature(f)
        self.layer.updateExtents()
        self.project.addMapLayer(self.layer)
        self.tasks = []
        def submit(task):
            self.tasks.append(task)
            return len(self.tasks)
        self.enterContext(patch.object(QgsApplication, 'taskManager',
                                        return_value=SimpleNamespace(addTask=submit)))
        self.d = d = ui.SatelliteDialog(self.iface)
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.show()
        d.folder.setText(self.temp.name)
        d.first.setDate(QDate(2023, 5, 1))
        d.last.setDate(QDate(2023, 5, 10))
        self.app.processEvents()

    def tearDown(self):
        self.d.dispose()
        self.d.close()
        self.project.removeMapLayers(list(set(self.project.mapLayers()) - self.previous))
        self.window.close()
        sip.delete(self.window)

    def complete(self):
        task = self.tasks[-1]
        task.finished(task.run())
        self.app.processEvents()
        return task

    def test_calendar_independent_windows_and_centred_dates(self):
        d = self.d
        self.assertEqual(d.buffer.value(), 1)
        self.assertEqual(d._area.buffer_m, 1000)
        self.assertTrue(d.search.isEnabled())
        d.last.setDate(QDate(2025, 5, 1))
        d.search.click()
        self.assertFalse(self.tasks)
        d.near.setChecked(True)
        d.radius.setValue(5)
        dates = [[{'date': f'{year}-05-04'}, {'date': f'{year}-04-30'}] for year in (2023, 2025)]
        with patch.object(ui.satellite_sentinel, 'search', side_effect=dates) as search:
            d.search.click()
            self.assertFalse(d.save.isEnabled())
            self.complete()
            self.assertEqual(search.call_args_list[0].args[2:5], ('2023-04-26','2023-05-06',40))
            self.assertEqual(search.call_args_list[1].args[2:4], ('2025-04-26','2025-05-06'))
        self.assertEqual(d.date_a.currentData(), '2023-04-30')
        self.assertEqual(d.date_b.currentData(), '2025-04-30')
        self.assertIn('−1 d', d.date_a.currentText())
        self.assertIn('+3 d', d.date_a.itemText(1))
        self.assertIn('01/05/2023', d.date_a.toolTip())
        d.swap.click()
        self.assertEqual(d.date_b.currentData(), '2023-04-30')
        self.assertIn('01/05/2023', d.date_b.toolTip())
        d.buffer.setValue(.5)
        self.assertFalse(d.save.isEnabled())
        self.assertEqual(d._area.buffer_m, 500)
        self.assertIsNone(d.date_a.currentData())

    def test_comparison_outputs_and_hover(self):
        d = self.d
        d.product.setCurrentIndex(d.product.findData('s2_ndvi'))
        d.buffer.setValue(0)
        days = [{'date':'2023-05-02'}, {'date':'2023-05-06'}]
        with patch.object(ui.satellite_sentinel, 'search', return_value=days):
            d.search.click()
            self.complete()
        d.date_b.setCurrentIndex(0)
        self.assertFalse(d.save.isEnabled())
        d.date_b.setCurrentIndex(1)
        self.assertTrue(d.save.isEnabled())
        def read(product, scene, grid, exclude, cancel, progress):
            self.assertTrue(exclude)
            return np.full((grid['height'], grid['width']), .2 if scene == days[0] else .6, np.float32)
        with patch.object(ui.satellite_sentinel, 'fetch', side_effect=read):
            d.save.click()
            task = self.complete()
            self.assertFalse(task.error, task.error)
        self.assertEqual(len(list(d._output.glob('*.tif'))), 3)
        self.assertIn('0,4000', d.status.text())
        self.assertTrue(d.compare._buttons['diff'].isEnabled())
        delta = next(l for l in self.project.mapLayers().values() if l.name().startswith('B − A'))
        self.assertEqual(raster_lines(delta, QgsPointXY(400050,4500050)), ['B - A NDVI = 0,4'])
        self.assertTrue(d.open_folder.isEnabled())

    def test_zone_summary_csv_and_tolerance_are_local(self):
        d = self.d
        d.product.setCurrentIndex(d.product.findData('s2_ndvi'))
        d.buffer.setValue(.1)
        d.load_map.setChecked(False)
        d._show_dates([[{'date':'2023-05-02'}, {'date':'2023-05-06'}]])
        # 200 x 200 m in a 400 x 400 m grid. Exclude one pixel inside the basin.
        a = np.full((40, 40), .5, np.float32)
        b = a - .3
        b[10:30, 10:30] = .6
        b[10, 10] = np.nan
        with patch.object(ui.satellite_sentinel, 'fetch', side_effect=[a, b]) as fetch:
            d.save.click()
            task = self.complete()
            self.assertFalse(task.error, task.error)
            self.assertTrue(d.balance.isVisible())
            self.assertEqual(d.zone.currentText(), 'Cuenca')
            self.assertEqual(d._zones['Cuenca']['valid_cells'], 399)
            self.assertAlmostEqual(d._zones['Cuenca']['gain_ha'], 3.99)
            self.assertIn('3,99', d.balance_labels['gain'].text())
            self.assertTrue(d.emphasize.isVisible())
            d.compare._buttons['diff'].click()
            self.app.processEvents()
            viewer = d.compare._viewer
            self.assertIsNotNone(viewer.emphasis)
            self.assertEqual(viewer.emphasis.pixelColor(20, 20).red(), 255)
            self.assertLess(viewer.emphasis.pixelColor(20, 2).red(), 100)
            d.zone.setCurrentText('Solo buffer')
            self.assertEqual(viewer.emphasis.pixelColor(20, 2).red(), 255)
            self.assertLess(viewer.emphasis.pixelColor(20, 20).red(), 100)
            self.assertIn('-0,3000', d.status.text())
            self.assertEqual(d._zones['Solo buffer']['loss_pct'], 100.)
            d.emphasize.setChecked(False)
            self.assertIsNone(viewer.emphasis)
            d.tolerance.setValue(.1)
            self.assertIn('100,0', d.balance_labels['loss'].text())
            d.zone.setCurrentText('Cuenca')
            self.assertIn('100,0', d.balance_labels['stable'].text())
            d.zone.setCurrentText('Cuenca y buffer')
            self.assertFalse(d.emphasize.isEnabled())
            self.assertEqual(d._zones['Cuenca y buffer']['valid_cells'], task.result['stats']['valid_cells'])
            self.assertEqual(task.result['stats']['zones']['Cuenca']['threshold'], .05)
            d.expand_view.setChecked(True)
            self.assertTrue(d.settings.isHidden())
            self.assertTrue(d.compare.isVisible())
            self.assertEqual(len(self.tasks), 1)
            self.assertEqual(fetch.call_count, 2)
        path = Path(self.temp.name) / 'comparación.csv'
        with patch.object(ui.QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
            d.export.click()
        lines = path.read_text(encoding='utf-8-sig').splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[1].startswith('Cuenca;NDVI;2023-05-02;2023-05-06;0,100000;'))
        self.assertTrue(lines[2].startswith('Solo buffer;'))
        self.assertTrue(lines[3].startswith('Cuenca y buffer;'))
        d.source.setCurrentIndex(1)
        self.assertTrue(d.settings.isVisible())
        self.assertTrue(d.balance.isHidden())
        self.assertFalse(d._values or d._zones or d._emphasis)
        self.assertIsNone(viewer.emphasis)

    def test_one_date_weather_and_no_map(self):
        d = self.d
        d.source.setCurrentIndex(1)
        self.assertTrue(d.mask.isHidden())
        self.assertFalse(d.legend.isHidden())
        d.load_map.setChecked(False)
        with patch.object(ui.satellite_gibs, 'search', return_value=[{'date':'2023-05-02'}]):
            d.search.click()
            self.complete()
        self.assertFalse(d.pair.isChecked())
        self.assertFalse(d.swap.isEnabled())
        self.assertTrue(d.save.isEnabled())
        count = len(self.project.mapLayers())
        grid = d._grid
        data = np.full((4,grid['height'],grid['width']), 255, np.uint8)
        with patch.object(ui.satellite_gibs, 'fetch', return_value=data):
            d.save.click()
            self.complete()
        self.assertEqual(len(self.project.mapLayers()), count)
        self.assertEqual(len(list(d._output.glob('*.tif'))), 1)
        self.assertFalse(d.compare._buttons['diff'].isEnabled())
        self.assertTrue(d.balance.isHidden())

    def test_forest_dnbr_and_smap_use_the_same_date_picker(self):
        d = self.d
        self.assertEqual(d.product.findData('gibs_smap_observed'), -1)
        d.source.setCurrentIndex(2)
        self.assertEqual(d.product.count(), 3)
        self.assertEqual(d.resolution.currentData(), 9000)
        self.assertTrue(d.mask.isHidden())
        self.assertIn('9 km', d.note.text())
        d.source.setCurrentIndex(0)
        d.product.setCurrentIndex(d.product.findData('s2_nbr'))
        d.buffer.setValue(0)
        d.load_map.setChecked(False)
        d._show_dates([[{'date':'2023-05-02'}, {'date':'2023-05-06'}]])
        shape = (d._grid['height'], d._grid['width'])
        with patch.object(ui.satellite_sentinel, 'fetch',
                          side_effect=[np.full(shape, .75), np.full(shape, .25)]):
            d.save.click()
            task = self.complete()
        self.assertFalse(task.error, task.error)
        self.assertTrue(d.compare._buttons['burn'].isVisible())
        d.compare._buttons['burn'].click()
        self.assertIn('02/05/2023 − 06/05/2023', d.compare._viewer.accessibleDescription())
        self.assertIn('no confirma incendio', d.status.text())

    def test_removal_cancels_and_cannot_repopulate_the_study(self):
        d = self.d
        d.show_area.setChecked(True)
        self.assertIsNotNone(d._rubber)
        d.search.click()
        task = self.tasks[-1]
        self.project.removeMapLayer(self.layer.id())
        self.assertTrue(task.isCanceled())
        self.assertIsNone(d._rubber)
        self.assertIsNone(task.callback)
        self.assertFalse(d.search.isEnabled())
        task.finished(False)
        self.assertIsNone(d._area)

    def test_error_cancel_and_disposal(self):
        d = self.d
        with patch.object(ui.satellite_sentinel, 'search', side_effect=ValueError('Sin servicio')):
            d.search.click()
            self.complete()
        self.assertIn('Sin servicio',d.status.text())
        self.assertTrue(d.search.isEnabled())
        d.search.click()
        d.cancel.click()
        task = self.complete()
        self.assertTrue(task.isCanceled())
        self.assertFalse(d.save.isEnabled())
        d.search.click()
        d.dispose()
        self.assertTrue(self.tasks[-1].isCanceled())
        self.assertFalse(list(Path(self.temp.name).iterdir()))
