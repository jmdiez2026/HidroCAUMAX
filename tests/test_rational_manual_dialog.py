"""Manual UI, study polygon and zonal sampling and native-state isolation in real PyQGIS."""
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtGui import QPalette
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QComboBox, QDialog, QGroupBox, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsPointXY,
                       QgsFeature, QgsGeometry, QgsMapThemeCollection, QgsProject, QgsRectangle,
                       QgsVectorLayer, QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsMapToolEmitPoint

from caumax_consulta.rational_manual_dialog import RationalManualMode, POINT_OWNER, MANUAL_PROPERTY
from caumax_consulta.rational_manual_point import sample_cell, query_point


class RationalManualDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject.instance()
        self.owner = QDialog()
        self.owner.setWindowTitle('Método racional')
        root = QVBoxLayout(self.owner)
        self.native = QGroupBox('Variables intermedias', self.owner)
        native = QVBoxLayout(self.native)
        self.native_value = QLineEdit('123.456', self.native)
        native.addWidget(self.native_value)
        self.owner.comboReturnPeriod = QComboBox(self.native)
        self.owner.comboReturnPeriod.addItem('100')
        native.addWidget(self.owner.comboReturnPeriod)
        root.addWidget(self.native)
        self.footer = QWidget(self.owner)
        actions = QHBoxLayout(self.footer)
        self.button = QPushButton('Modo Manual', self.footer)
        self.geo = QPushButton('Generar capas D8', self.footer)
        actions.addWidget(self.button)
        actions.addWidget(self.geo)
        root.addWidget(self.footer)
        self.canvas = QgsMapCanvas()
        self.crs = QgsCoordinateReferenceSystem('EPSG:25830')
        self.canvas.setDestinationCrs(self.crs)
        self.iface = type('Iface', (), {'mapCanvas': lambda _self: self.canvas})()
        self.mode = RationalManualMode(self.owner, self.iface, self.footer, self.button)
        self.owner.resize(650, 700)
        self.owner.show()
        self.app.processEvents()
        self.mode.activate()
        self.panel = self.mode.panel
        correctors = patch('caumax_consulta.rational_manual_dialog.query_correctors',
                           side_effect=lambda *a, **k: self.data(k['keys']))
        self.region = correctors.start()
        self.addCleanup(correctors.stop)
        self.app.processEvents()

    def tearDown(self):
        self.mode.deactivate()
        self.owner.close()
        sip.delete(self.owner)
        self.canvas.setLayers([])
        sip.delete(self.canvas)
        self.app.processEvents()

    @staticmethod
    def data(keys):
        values = {'pd': 86.81, 'ccc': 12., 'torrentiality': 10., 'beta': .7, 'ft': 1.44}
        return ({key: values[key] for key in keys},
                {key: 'Ráster de prueba' for key in keys}, {})

    def test_manual_field_palette_is_fixed_by_field_even_when_empty_or_overridden(self):
        p = self.panel
        blue = {'pd', 'ccc', 'torrentiality', 'beta', 'ft'}
        expected = dict.fromkeys(blue, '#eaf4ff')
        expected['p0'] = '#ffe0b2'

        def verify():
            self.app.processEvents()
            for key, field in p.fields.items():
                with self.subTest(key=key):
                    self.assertEqual(p.labels[key].palette().color(QPalette.WindowText).name(), '#000000')
                    self.assertEqual(field.palette().color(QPalette.Text).name(), '#000000')
                    self.assertEqual(field.palette().color(QPalette.Base).name(),
                                     expected.get(key, '#ffffff'))

        verify()
        with patch('caumax_consulta.rational_manual_dialog.query_zone',
                   side_effect=lambda *a, **k: self.data(k['keys'])):
            p.select_point(QgsPointXY(350250, 4679750))
        verify()
        for key in blue.union({'area', 'p0', 'tc'}):
            p.fields[key].setText('1')
        verify()
        p.fields['ccc'].setText('-100')
        p.fields['area'].setText('-1')
        p.fields['p0'].setText('-1')
        self.assertIn('p0', p.result.errors)
        self.assertIn('ccc', p.result.errors)
        verify()
        p.fields['ccc'].clear()
        p.fields['area'].clear()
        p.fields['p0'].clear()
        verify()

    def test_map_click_fills_five_fields_and_updates_study_polygon(self):
        p = self.panel
        self.assertTrue(self.owner.property(MANUAL_PROPERTY))
        self.assertTrue(self.native.isHidden())
        self.assertFalse(self.geo.isEnabled())
        self.assertEqual(self.button.text(), 'Modo automático')
        self.assertEqual(self.button.palette().color(QPalette.ButtonText).name(), '#ffffff')
        self.assertTrue(all(not field.isReadOnly() for field in p.fields.values()))
        self.assertEqual(p.climate_combo.currentText(), 'Sin cambio climático')
        self.assertEqual({k for k, f in p.fields.items() if f.text()}, {'ccc'})
        with patch('caumax_consulta.rational_manual_dialog.query_zone',
                   side_effect=lambda *a, **k: self.data(k['keys'])) as sample:
            p.start_pick()
            self.assertIs(self.canvas.mapTool(), p._tool)
            p._tool.canvasClicked.emit(QgsPointXY(350250, 4679750), Qt.LeftButton)
            self.app.processEvents()
            sample.assert_called_once()
            self.assertEqual(p.fields['pd'].text(), '86,81')
            self.assertEqual(p.fields['ccc'].text(), '0,00')
            self.assertEqual(p.fields['ft'].text(), '1,44')
            self.assertEqual(p.fields['beta'].text(), '0,70')
            self.assertEqual(sample.call_args.kwargs['keys'], {'pd', 'torrentiality'})
            self.assertEqual(self.region.call_args.kwargs['keys'], {'beta', 'ft'})
            self.assertEqual(p.fields['torrentiality'].text(), '10,00')
            self.assertEqual({k for k, f in p.fields.items() if f.text()},
                             {'pd', 'ccc', 'torrentiality', 'beta', 'ft'})
            self.assertEqual(p.flow.text(), '')
            layer = self.project.mapLayer(p.point_layer_id)
            self.assertTrue(layer.customProperty(POINT_OWNER))
            geometry = next(layer.getFeatures()).geometry()
            self.assertEqual(geometry.type(), QgsWkbTypes.PolygonGeometry)
            self.assertTrue(Path(layer.source().split('|')[0]).is_file())
            self.assertEqual(layer.storageType(), 'ESRI Shapefile')
            self.assertEqual(layer.crs(), self.crs)
            self.assertLess(geometry.centroid().asPoint().distance(QgsPointXY(350250, 4679750)), .001)
            self.assertAlmostEqual(geometry.boundingBox().width(), 1000., places=4)
            self.assertAlmostEqual(geometry.area(), math.pi * 500**2, delta=12)
            self.assertAlmostEqual(geometry.area(), sample.call_args.args[0].area(), places=3)
            marker = layer.renderer().symbol()
            self.assertEqual(marker.color().alpha(), 0)
            self.assertEqual(marker.symbolLayer(0).strokeColor().getRgb(), (255, 0, 0, 255))
            self.assertTrue(self.project.layerTreeRoot().findLayer(layer.id()).isVisible())
            self.assertTrue(geometry.isGeosEqual(sample.call_args.args[0]))
            previous = p.point_layer_id
            p.select_point(QgsPointXY(351250, 4678750), self.crs)
            self.assertIsNone(self.project.mapLayer(previous))
            self.assertNotEqual(p.point_layer_id, previous)
        active_id = p.point_layer_id
        self.mode.deactivate()
        self.assertFalse(self.owner.property(MANUAL_PROPERTY))
        self.assertFalse(self.native.isHidden())
        self.assertTrue(self.geo.isEnabled())
        self.assertEqual(self.native_value.text(), '123.456')
        self.assertEqual(self.button.text(), 'Modo Manual')
        self.assertEqual(self.button.palette().color(QPalette.ButtonText).name(), '#39ff14')
        self.assertIsNone(self.project.mapLayer(active_id))

    def test_free_click_shows_network_above_relief_and_cancel_restores_previous_layers(self):
        relief = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Google Relieve', 'memory')
        network = QgsVectorLayer('LineString?crs=EPSG:25830', 'Red 10 km²', 'memory')
        other = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Otras capas', 'memory')
        self.canvas.setLayers([other, network, relief])
        self.panel.start_pick()
        self.assertEqual(self.canvas.layers(), [network, relief])
        self.panel._tool.canvasClicked.emit(QgsPointXY(350250, 4679750), Qt.RightButton)
        self.assertEqual(self.canvas.layers(), [other, network, relief])
        self.assertIsNone(self.panel.point)
        self.canvas.setLayers([])

    def test_relief_theme_is_restored_after_cancelling_a_pick(self):
        tree = self.project.layerTreeRoot()
        group = tree.addGroup('CAUMAX_CAPAS')
        relief = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Google Terrain', 'memory')
        network = QgsVectorLayer('LineString?crs=EPSG:25830', 'Red 10 km²', 'memory')
        self.project.addMapLayers([network, relief], False)
        group.addLayer(network)
        group.addLayer(relief)
        themes = self.project.mapThemeCollection()
        record = QgsMapThemeCollection.MapThemeRecord()
        record.addLayerRecord(QgsMapThemeCollection.MapThemeLayerRecord(relief))
        themes.insert('TestHidroCAUMAX', record)
        try:
            self.canvas.setTheme('TestHidroCAUMAX')
            self.assertEqual(self.canvas.layers(), [relief])
            self.panel.start_pick()
            self.assertEqual(self.canvas.layers(), [network, relief])
            self.panel._tool.canvasClicked.emit(QgsPointXY(350250, 4679750), Qt.RightButton)
            self.assertEqual(self.canvas.theme(), 'TestHidroCAUMAX')
            self.assertEqual(self.canvas.layers(), [relief])
        finally:
            self.canvas.setTheme('')
            self.canvas.setLayers([])
            themes.removeMapTheme('TestHidroCAUMAX')
            self.project.removeMapLayers([network.id(), relief.id()])
            tree.removeChildNode(group)

    def test_manual_click_ignores_network_geometry_and_never_releases_into_previous_tool(self):
        class PreviousTool(QgsMapToolEmitPoint):
            releases = 0

            def canvasReleaseEvent(self, event):
                self.releases += 1

        previous = PreviousTool(self.canvas)
        self.canvas.setMapTool(previous)
        pressed = QSignalSpy(previous.canvasClicked)
        self.canvas.resize(640, 480)
        self.canvas.show()
        self.canvas.setExtent(QgsRectangle(350000, 4679500, 350500, 4680000))
        self.app.processEvents()
        transform = self.canvas.getCoordinateTransform()
        center = self.canvas.viewport().rect().center()
        on_line = transform.toMapCoordinates(center)
        layer = QgsVectorLayer('LineString?crs=EPSG:25830', 'Red 10 km²', 'memory')
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromPolylineXY([
            QgsPointXY(on_line.x() - 150, on_line.y()), QgsPointXY(on_line.x() + 150, on_line.y())]))
        other = QgsFeature()
        other.setGeometry(QgsGeometry.fromPolylineXY([
            QgsPointXY(on_line.x() - 150, on_line.y() + 100), QgsPointXY(on_line.x() + 150, on_line.y() + 100)]))
        ok, features = layer.dataProvider().addFeatures([feature, other])
        self.assertTrue(ok)
        layer.selectByIds([features[1].id()])
        self.canvas.setLayers([layer])
        self.canvas.setCurrentLayer(layer)
        with patch('caumax_consulta.rational_manual_dialog.query_zone',
                   side_effect=lambda *a, **k: self.data(k['keys'])) as sample:
            for offset in (0, 3, 60):
                self.panel.start_pick()
                self.assertIn(layer, self.canvas.layers())
                pos = center + QPoint(0, offset)
                expected = transform.toMapCoordinates(pos)
                QTest.mousePress(self.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
                self.assertIs(self.canvas.mapTool(), self.panel._tool)
                QTest.mouseRelease(self.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
                self.app.processEvents()
                self.assertIs(self.canvas.mapTool(), previous)
                self.assertEqual(previous.releases, 0)
                self.assertEqual(len(pressed), 0)
                self.assertEqual(layer.selectedFeatureIds(), [features[1].id()])
                self.assertLess(self.panel.point.distance(expected), .001)
                self.assertLess(self.panel.geometry.centroid().asPoint().distance(expected), .001)
                self.assertAlmostEqual(self.panel.geometry.boundingBox().width(), 1000., places=4)
                self.assertEqual(self.panel.fields['pd'].text(), '86,81')
            self.assertEqual(sample.call_count, 3)
        self.canvas.unsetMapTool(previous)
        self.canvas.setLayers([])

    def test_live_dependencies_and_manual_override_clear(self):
        p = self.panel
        with patch('caumax_consulta.rational_manual_dialog.query_zone',
                   side_effect=lambda *a, **k: self.data(k['keys'])) as sample:
            p.select_point(QgsPointXY(350250, 4679750), self.crs)
            for key, value in dict(area='3', distance='5707', highest='862',
                                   lowest='809', p0='14', beta='0,70', ft='1,44').items():
                p.fields[key].setText(value)
            self.assertIsNotNone(p.result.flow)
            self.assertTrue(p.flow.text())
            original = p.result.flow
            computed_tc = p.result.values['tc']
            p.fields['tc'].setText('0,5')
            self.assertEqual(p.result.values['tc'], .5)
            self.assertEqual(p.result.origins['tc'], 'manual')
            self.assertNotEqual(p.result.flow, original)
            p.fields['tc'].clear()
            self.assertAlmostEqual(p.result.values['tc'], computed_tc)
            self.assertAlmostEqual(p.result.flow, original)
            p.fields['intensity'].setText('-')
            self.assertIsNone(p.result.flow)
            self.assertEqual(p.flow.text(), '')
            p.fields['intensity'].clear()
            self.assertAlmostEqual(p.result.flow, original)
            p.fields['pd'].setText('99')
            p.period_combo.setCurrentText('30')
            QTest.qWait(250)
            self.assertEqual(set(sample.call_args.kwargs['keys']), {'pd'})
            self.assertEqual(set(self.region.call_args.kwargs['keys']), {'ft'})
            # The external value belongs to the original period, not to T = 30.
            self.assertEqual(p.fields['pd'].text(), '86,81')
            self.assertEqual(p.series.edits['pd', 100], 99.)
            self.assertEqual(p.fields['area'].text(), '3')
            self.assertEqual(p.result_period.text(), '30')
            previous_calls = sample.call_count
            p.climate_combo.setCurrentIndex(2)
            self.assertEqual(tuple(p.climate_combo.currentData()), ('RCP4.5', '2041-2070'))
            QTest.qWait(250)
            self.assertGreater(sample.call_count, previous_calls)
            self.assertEqual(set(sample.call_args.kwargs['keys']), {'ccc'})

    def test_overwrite_automatic_tc_by_keyboard_without_a_point(self):
        p = self.panel
        for key, value in dict(area='3', distance='5707', highest='862',
                               lowest='809', intensity='20', c='0,5').items():
            p.fields[key].setText(value)
        tc = p.fields['tc']
        self.assertEqual(tc.text(), '2,74')
        initial_flow = p.result.flow
        self.assertIsNotNone(initial_flow)
        # Xvfb has no window manager to activate the dialog. QTest can send
        # keys even to an unfocused editor, unlike a user at the keyboard.
        self.app.setActiveWindow(self.owner)
        tc.setFocus()
        self.app.processEvents()
        self.assertTrue(tc.hasFocus())
        tc.selectAll()
        QTest.keyClick(tc, Qt.Key_Backspace)
        self.assertEqual(tc.selectedText(), '2,74')
        QTest.keyClicks(tc, '0,5')
        self.assertEqual(p.result.values['tc'], .5)
        self.assertNotEqual(p.result.flow, initial_flow)
        p.fields['distance'].setText('6000')
        self.assertEqual(p.result.values['tc'], .5)
        tc.clear()
        self.assertEqual(p.result.origins['tc'], 'calculated')
        self.assertGreater(p.result.values['tc'], 2.74)

    def test_edits_after_period_or_scenario_change_win_over_pending_raster_read(self):
        p = self.panel
        with patch('caumax_consulta.rational_manual_dialog.query_zone',
                   side_effect=lambda *a, **k: self.data(k['keys'])):
            p.select_point(QgsPointXY(350250, 4679750), self.crs)
            p.period_combo.setCurrentText('25')
            p.fields['pd'].setText('115')
            p.climate_combo.setCurrentIndex(2)
            p.fields['ccc'].setText('7,5')
            self.assertEqual(p.climate_combo.currentText(), 'Ccc manual')
            QTest.qWait(250)
            self.assertEqual(p.result.values['pd'], 115.)
            self.assertEqual(p.result.values['ccc'], 7.5)
            p.fields['pd'].clear()
            p.fields['ccc'].clear()
            self.assertEqual(p.result.values['pd'], 86.81)
            self.assertEqual(p.result.values['ccc'], 12.)

    def test_manual_corrections_and_climate_reset(self):
        p = self.panel
        with patch('caumax_consulta.rational_manual_dialog.query_zone',
                   side_effect=lambda *a, **k: self.data(k['keys'])) as sample:
            p.select_point(QgsPointXY(350250, 4679750), self.crs)
            for key, text in dict(area='3', tc='0,5', p0='14').items():
                p.fields[key].setText(text)
            self.assertIsNotNone(p.result.flow)
            self.assertAlmostEqual(p.result.values['fa'], 10 ** ((28**.1 - .5**.1)/(28**.1 - 1)))
            for key in ('beta', 'ft'):
                p.fields[key].setText('1')
            self.assertEqual(p.result.values['p0_corrected'], 14.)
            p.period_combo.setCurrentText('30,5')
            QTest.qWait(260)
            self.assertEqual(self.region.call_args.args[1], 30.5)
            self.assertEqual(p.result.values['ft'], 1.)
            self.assertEqual(p.result.values['beta'], 1.)
            for key in ('beta', 'ft'):
                p.fields[key].clear()
            self.assertAlmostEqual(p.result.values['p0_corrected'], 14 * .70 * 1.44)
            initial = p.result.flow
            p.climate_combo.setCurrentIndex(1)
            QTest.qWait(260)
            self.assertGreater(p.result.flow, initial)
            p.fields['ccc'].setText('-5')
            self.assertLess(p.result.flow, initial)
            calls = sample.call_count
            p.climate_combo.setCurrentIndex(0)
            QTest.qWait(250)
            self.assertEqual(p.result.values['ccc'], 0.)
            self.assertEqual(p.result.flow, initial)
            self.assertEqual(sample.call_count, calls)

    def test_missing_raster_does_not_leave_previous_values(self):
        p = self.panel
        p.climate_combo.setCurrentIndex(2)
        with patch('caumax_consulta.rational_manual_dialog.query_zone',
                   return_value=self.data(('pd', 'ccc', 'torrentiality'))):
            p.select_point(QgsPointXY(350250, 4679750), self.crs)
        with patch('caumax_consulta.rational_manual_dialog.query_zone',
                   return_value=({'pd': 75., 'torrentiality': 9.}, {}, {'ccc': 'Sin cobertura'})):
            p.select_point(QgsPointXY(352250, 4677750), self.crs)
        self.assertEqual(p.fields['pd'].text(), '75,00')
        self.assertEqual(p.fields['ccc'].text(), '')
        self.assertIn('Sin datos de Ccc', p.point_status.text())
        p.fields['ccc'].setText('0')
        self.assertEqual(p.result.values['ccc'], 0.)

    def test_real_point_sampling_and_log_interpolation_on_two_by_two_rasters(self):
        with tempfile.TemporaryDirectory() as folder:
            def raster(name, values):
                path = str(Path(folder) / (name + '.tif'))
                ds = gdal.GetDriverByName('GTiff').Create(path, 2, 2, 1, gdal.GDT_Float32)
                ds.SetGeoTransform((350000, 500, 0, 4680000, 0, -500))
                srs = osr.SpatialReference()
                srs.ImportFromEPSG(25830)
                ds.SetProjection(srs.ExportToWkt())
                band = ds.GetRasterBand(1)
                band.SetNoDataValue(-9999)
                band.WriteArray(np.array(values, dtype=np.float32))
                band.FlushCache()
                ds = None
                return path

            low = raster('t25', [[50, 90], [110, 150]])
            high = raster('t100', [[90, 150], [170, 200]])
            climate = raster('ccc', [[-5, 10], [20, 30]])
            torrentiality = raster('i1id', [[8, 10], [12, -9999]])
            point = QgsPointXY(350250, 4679750)
            self.assertEqual(sample_cell(low, point, self.crs, self.project), 50)
            with patch('caumax_consulta.basin_hydrology.source_paths',
                       return_value={'rainfall': {'25': low, '100': high}}), \
                 patch('caumax_consulta.basin_torrentiality.source_path', return_value=torrentiality), \
                 patch('caumax_consulta.climate_cedex.resolve_complete_sources',
                       return_value=[(climate, 1.)]):
                values, notes, errors = query_point(point, self.crs, 30., 'RCP4.5', '2041-2070')
                self.assertEqual(errors, {})
                self.assertAlmostEqual(values['pd'], 50 + 40*math.log(30/25)/math.log(100/25))
                self.assertEqual(values['ccc'], -5)
                self.assertEqual(values['torrentiality'], 8)
                self.assertIn('ln(T)', notes['pd'])
                values, notes, errors = query_point(QgsPointXY(350750, 4679250), self.crs,
                    30., 'RCP4.5', '2041-2070')
                self.assertNotIn('torrentiality', values)
                self.assertIn('torrentiality', errors)
                self.assertEqual(values['ccc'], 30)


if __name__ == '__main__':
    unittest.main()
