"""Contour controls and real QGIS layers in the shared basin analysis."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

import test_drainage_dialog as drainage_fixture

from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsGeometry, QgsVectorLayer, QgsWkbTypes

from caumax_consulta.hypsometry import curve_plot_point


CONTOUR_OWNER = 'HidroCAUMAX/hypsometry_contours_owner'


class TerrainContourDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        drainage_fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        # QGIS on Windows can cache a GeoPackage handle after layer removal.
        outputs = self.enterContext(TemporaryDirectory(prefix='hidrocaumax_contour_dialog_',
                                                        ignore_cleanup_errors=True))
        self.enterContext(patch('caumax_consulta.storage_layout.results_root', return_value=Path(outputs)))
        self.fixture = drainage_fixture.DrainageDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.project = self.fixture.project
        self.dialogs = {'caumax_raster': self.fixture.dialog}
        self.fixture.query = replace(self.fixture.query, source_kind='rational')
        self.dialogs['rational'] = self.fixture.make_dialog()

    def owned_layers(self):
        return [layer for layer in self.project.mapLayers().values()
                if str(layer.customProperty(CONTOUR_OWNER, '')).lower() == 'true']

    def wait_for(self, condition, message):
        deadline = monotonic() + 8
        while monotonic() < deadline:
            value = condition()
            if value:
                return value
            QTest.qWait(20)
        self.fail(message)

    def test_controls_start_off_and_fit_on_the_left_of_transparency(self):
        for kind, dialog in self.dialogs.items():
            with self.subTest(kind=kind):
                panel = dialog.hypsometry_widget
                self.assertFalse(panel.contours_check.isChecked())
                self.assertTrue(panel.contours_check.isEnabled())
                self.assertEqual(panel.contour_interval.value(), 10)
                self.assertEqual(self.owned_layers(), [])
                dialog.show()
                for width in (680, 420):
                    with self.subTest(width=width):
                        dialog.resize(width, 900)
                        QTest.qWait(100)
                        dialog._fit_rows()
                        QTest.qWait(150)
                        check = panel.contours_check
                        slider = panel.opacity_slider
                        left = check.mapTo(panel.canvas, QPoint())
                        right = slider.mapTo(panel.canvas, QPoint())
                        self.assertTrue(check.isVisible())
                        self.assertLessEqual(right.x() + slider.width(), panel.canvas.width())
                        if panel.controls_wrapped:
                            self.assertLessEqual(left.x(), right.x())
                            self.assertLess(left.y() + check.height(), right.y())
                        else:
                            self.assertLessEqual(left.x() + check.width(), right.x())
                            self.assertLessEqual(abs(left.y() + check.height() / 2
                                                     - right.y() - slider.height() / 2), 3)

    def test_real_contours_interval_changes_and_cleanup_for_each_entry(self):
        reference = QgsVectorLayer('LineString?crs=EPSG:25830', 'Curvas de otro origen', 'memory')
        self.assertTrue(reference.isValid())
        self.project.addMapLayer(reference)
        reference_id = reference.id()
        mdt_before = self.fixture.dem.read_bytes()
        for kind, dialog in self.dialogs.items():
            with self.subTest(kind=kind):
                panel = dialog.hypsometry_widget
                dialog.show()
                self.fixture.app.processEvents()
                self.assertEqual(self.owned_layers(), [])
                panel.contours_check.click()
                layer = self.wait_for(lambda: next(iter(self.owned_layers()), None),
                                      'QGIS no cargó las curvas de nivel iniciales de 10 m')
                self.assertEqual(len(self.owned_layers()), 1)
                self.assertIsInstance(layer, QgsVectorLayer)
                self.assertEqual(layer.geometryType(), QgsWkbTypes.LineGeometry)
                self.assertEqual(layer.crs(), self.fixture.crs)
                polygon = QgsGeometry()
                polygon.fromWkb(bytes(dialog.analysis.geometry_wkb))
                self.assertFalse(polygon.isEmpty())
                tolerance = polygon.buffer(0.001, 4)
                features = list(layer.getFeatures())
                self.assertTrue(features)
                self.assertTrue(all(tolerance.contains(feature.geometry()) for feature in features))
                self.assertTrue(all(float(feature['cota_m']) % 10 == 0 for feature in features))

                panel.contour_interval.setValue(3)

                def updated_contours():
                    layers = self.owned_layers()
                    if len(layers) == 1:
                        levels = [float(feature['cota_m']) for feature in layers[0].getFeatures()]
                        if levels and all(level % 3 == 0 for level in levels):
                            return levels
                levels = self.wait_for(updated_contours, 'QGIS no actualizó la equidistancia a 3 m')
                self.assertTrue(any(level % 10 != 0 for level in levels))
                self.assertIsNotNone(self.project.mapLayer(reference_id))

                # Resetting a graph selection leaves the independent line overlay in place.
                current_id = self.owned_layers()[0].id()
                for width in (680, 420):
                    with self.subTest(width=width):
                        dialog.resize(width, 900)
                        QTest.qWait(100)
                        dialog._fit_rows()
                        canvas = panel.canvas
                        point = curve_plot_point(panel.plot_data(), canvas.plot_bounds(), 50,
                                                 compact=canvas.compact)
                        pos = QPoint(round(point.x()), round(point.y()))
                        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, pos)
                        self.assertIsNotNone(panel.selected_elevation_m())
                        QTest.mouseDClick(canvas, Qt.LeftButton, Qt.NoModifier, pos)
                        self.assertIsNone(panel.selected_elevation_m())
                        self.assertEqual([layer.id() for layer in self.owned_layers()], [current_id])
                        self.assertTrue(panel.contours_check.isChecked())

                panel.contours_check.click()
                self.assertEqual(self.owned_layers(), [])
                self.assertIsNotNone(self.project.mapLayer(reference_id))

                panel.contours_check.click()
                self.assertEqual(panel.contour_interval.value(), 3)
                self.wait_for(updated_contours, 'QGIS no conservó la equidistancia de 3 m')
                dialog.close()
                self.fixture.app.processEvents()
                self.assertEqual(self.owned_layers(), [])
                self.assertIsNotNone(self.project.mapLayer(reference_id))

        self.assertEqual(self.fixture.dem.read_bytes(), mdt_before)

    def test_disabling_one_analysis_preserves_contours_in_the_other(self):
        snzi = self.dialogs['caumax_raster']
        rational = self.dialogs['rational']
        snzi.show()
        rational.show()
        self.fixture.app.processEvents()
        snzi.hypsometry_widget.contours_check.click()
        snzi_layer = self.wait_for(lambda: next(iter(self.owned_layers()), None),
                                   'SNZI no cargó las curvas con el intervalo inicial')
        snzi_id = snzi_layer.id()
        rational.hypsometry_widget.contours_check.click()
        self.wait_for(lambda: len(self.owned_layers()) == 2,
                      'IC-5.2 no conservó la capa de curvas de SNZI')
        rational_id, = {layer.id() for layer in self.owned_layers()} - {snzi_id}

        snzi.hypsometry_widget.contours_check.click()
        self.assertEqual([layer.id() for layer in self.owned_layers()], [rational_id])


if __name__ == '__main__':
    unittest.main()
