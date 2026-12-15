"""Verify the manual MAPA page without network calls or basin delineation."""
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsApplication, QgsGeometry, QgsPointXY

from caumax_consulta.agroclimate_source import AgroSource
from caumax_consulta.rational_manual_agro import ManualAgroWidget
from caumax_consulta.rational_manual_point import study_polygon


class ManualAgroTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.tasks = []
        manager = SimpleNamespace(addTask=lambda task: self.tasks.append(task) or 1)
        self.enterContext(patch('caumax_consulta.agroclimate_controller.QgsApplication.taskManager',
                                return_value=manager))
        self.page = ManualAgroWidget()
        self.controller = self.page.controller
        self.table = self.page.widget
        self.point = SimpleNamespace(x=335452.85, y=4661651.76)
        self.page.show()
        self.app.processEvents()

    def tearDown(self):
        self.page.dispose()
        sip.delete(self.page)
        self.app.processEvents()

    def test_only_a_change_of_position_restarts_queries_and_stale_tasks_are_ignored(self):
        page = self.page
        page.enter()
        self.app.processEvents()
        self.assertIn('Seleccionar en mapa', page.notice.text())
        self.assertFalse(self.table.isEnabled())
        self.assertFalse(self.tasks)
        page.update_result(None, self.point)
        self.app.processEvents()
        task, = self.tasks
        self.assertTrue(self.table.isEnabled())
        self.assertIn('500 m', page.notice.text())
        self.assertEqual(task.geometry, bytes(study_polygon(QgsPointXY(self.point.x, self.point.y)).asWkb()))
        polygon = QgsGeometry()
        polygon.fromWkb(task.geometry)
        self.assertAlmostEqual(polygon.area(), math.pi * 500**2, delta=11)
        self.assertIn('25830', task.crs_wkt)
        page.update_result(SimpleNamespace(values={'area': 7.5}), self.point)
        page.enter()
        self.app.processEvents()
        self.assertEqual(self.tasks, [task])
        page.update_result(None, SimpleNamespace(x=self.point.x + 250, y=self.point.y))
        self.app.processEvents()
        self.assertTrue(task.isCanceled())
        task.item_ready.emit('temperature_mean', None, 'Stale package')
        task.finished(False)
        self.assertFalse(self.controller._errors)
        self.assertEqual(len(self.tasks), 2)
        self.assertIs(self.controller._task, self.tasks[-1])
        page.update_result(None, None)
        self.assertTrue(self.tasks[-1].isCanceled())
        self.assertFalse(self.table.isEnabled())
        self.assertIsNone(self.controller.analysis)
        page.update_result(None, self.point)
        self.app.processEvents()
        page.dispose()
        self.assertTrue(self.tasks[-1].isCanceled())
        self.assertIsNone(self.tasks[-1].callback)

    def test_geotiff_map_and_export_keep_the_strict_circle_without_inventing_a_dem(self):
        self.page.update_result(None, self.point)
        self.app.processEvents()
        self.assertFalse(self.tasks)
        self.page.enter()
        self.app.processEvents()
        task, = self.tasks
        task.keys = ('temperature_mean',)
        transform = (self.point.x - 1000, 250, 0, self.point.y + 1000, 0, -250)
        values = np.full((8, 8), 35., np.float32)
        values[2:6, 2:6] = 9.
        source = AgroSource(values, transform, task.crs_wkt, (), 'GeoTIFF de prueba')
        folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.enterContext(patch('caumax_consulta.agroclimate_controller.results_directory',
                                return_value=folder))
        self.enterContext(patch('caumax_consulta.agroclimate_controller._export_directory',
                                return_value=folder))
        with patch('caumax_consulta.agroclimate_controller.get_source', return_value=source):
            self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertFalse(self.controller._errors)
        row = self.table._rows['temperature_mean']
        self.assertAlmostEqual(row.value, 9.)
        self.assertIn('del círculo', row.detail)
        self.table.focus_key('temperature_mean')
        self.table.table.item(self.table.table.currentRow(), 0).setCheckState(Qt.Checked)
        self.table.clip_button.click()
        layer_id = self.controller._layer_ids['temperature_mean']
        self.assertIsNotNone(self.controller.project.mapLayer(layer_id))
        self.table.export_button.click()
        self.assertTrue((folder / 'Temperatura_Media_Anual_Circulo_R500m.tif').exists())
        self.assertTrue((folder / 'Temperatura_Media_Anual_Circulo_R500m.qml').exists())
        crop = self.controller._results['temperature_mean']
        self.table.clip_button.click()
        self.assertIsNone(self.controller.project.mapLayer(layer_id))
        self.assertFalse(crop.path.exists())
        self.assertFalse(crop.buffer_path.exists())
        self.assertAlmostEqual(self.table._rows['temperature_mean'].value, 9.)
        self.assertTrue((folder / 'Temperatura_Media_Anual_Circulo_R500m.tif').is_file())
        self.table.clip_button.click()
        self.assertEqual(len(self.tasks), 2)
        task = self.tasks[-1]
        self.assertEqual(task.keys, ('temperature_mean',))
        with patch('caumax_consulta.agroclimate_controller.get_source', return_value=source):
            self.assertTrue(task.run(), task.error)
        task.finished(True)
        layer_id = self.controller._layer_ids['temperature_mean']
        self.assertIsNotNone(self.controller.project.mapLayer(layer_id))
        self.page.dispose()
        self.assertIsNone(self.controller.project.mapLayer(layer_id))
