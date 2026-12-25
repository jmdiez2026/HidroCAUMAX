"""Navigation, draped intervals and the georeferenced QGIS view in both analysis dialogs."""
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import unittest

from qgis.core import QgsProject, QgsPointXY
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QPushButton

import test_drainage_dialog as fixture


class MorphologyMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        f = self.fixture = fixture.DrainageDialogTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)

    def test_map_navigation_and_live_layer_in_both_methods(self):
        f = self.fixture
        f.query = replace(f.query,source_kind='rational')
        for basin in (f.dialog,f.make_dialog()):
            with self.subTest(method=basin.query.source_kind):
                basin.show()
                basin._auto_hydrology_timer.stop()
                basin._refresh_flow_animation_button()
                self.assertTrue(basin.morphology_button.isEnabled())
                with patch('caumax_consulta.morphology_dialog.QgsApplication.taskManager') as manager:
                    basin.morphology_button.click()
                    d = basin._morphology_dialog
                    task = d.task
                    manager.return_value.addTask.assert_called_once_with(task)
                    self.assertTrue(task.run(),task.error)
                    task.finished(True)
                self.assertTrue(d.qgis.isEnabled())
                d.mode.setCurrentText('Altitud')
                area = d.data.area
                d.map.zoom_by(2)
                self.assertGreater(d.map.zoom,1.)
                fit = next(button for button in d.findChildren(QPushButton)
                           if button.accessibleName() == 'Volver a la cuenca completa')
                fit.click()
                self.assertEqual(d.map.zoom,1.)
                d.background.setCurrentIndex(d.background.findData('relief'))
                self.assertFalse(d.map.grab().isNull())
                d.background.setCurrentIndex(d.background.findData('3d'))
                d.map.grab()
                before = d.map.mesh
                self.assertIsNotNone(before)
                d.rotate.click()
                d.map.grab()
                self.assertIsNot(before,d.map.mesh)
                d.qgis.click()
                self.assertIsNotNone(d.link,d.status.text())
                layer = f.project.mapLayer(d.link.layer_id)
                self.assertTrue(layer.isValid())
                self.assertEqual(layer.crs(),f.crs)
                self.assertTrue(layer.extent().contains(QgsPointXY(*d.data.outlet)))
                source = layer.source()
                d.table.selectRow(2)
                for _ in range(60):
                    QTest.qWait(50)
                    if source != layer.source():
                        break
                self.assertEqual(d.selected,2)
                self.assertNotEqual(source,layer.source())
                self.assertIn(d.table.item(2,0).text(),layer.name())
                self.assertEqual(d.data.area,area)
                d.qgis.click()
                self.assertEqual(d.link.layer_id,layer.id())
                d.close()
                self.assertTrue(Path(layer.source()).is_file())
                saved = QgsProject()
                saved.addMapLayer(layer.clone())
                path = str(f.folder/'morfologia.qgz')
                self.assertTrue(saved.write(path))
                saved.clear()
                self.assertTrue(saved.read(path))
                self.assertTrue(next(iter(saved.mapLayers().values())).isValid())
                saved.clear()
                basin.close()
