"""Exercise the shared CLC panel and vector actions through both QGIS dialogs."""

from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from osgeo import ogr, osr
from qgis.core import QgsGeometry, QgsRectangle, QgsVectorLayer

import test_basin_analysis_tabs as analysis_fixture
from caumax_consulta.clc2000_controller import _ClipTask, _CODE, _USE
from caumax_consulta.delineation_cleanup import clear_delineation_layers


class CLCDialogTests(TestCase):
    @classmethod
    def setUpClass(cls):
        analysis_fixture.BasinAnalysisTabTests.setUpClass()

    def setUp(self):
        self.ui = analysis_fixture.BasinAnalysisTabTests()
        self.ui.setUp()
        self.addCleanup(self.ui.doCleanups)
        self.addCleanup(self.ui.fixture.tearDown)
        self.folder = self.ui.fixture.folder
        self.source = self.folder / 'CLC2000.gpkg'
        source = ogr.GetDriverByName('GPKG').CreateDataSource(str(self.source))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        layer = source.CreateLayer('CLC2000', crs, ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn('CODE_00', ogr.OFTString))
        for code, rectangle in (('211', (499000, 4699200, 500075, 4700800)),
                                ('311', (500075, 4699200, 501000, 4700800))):
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetField('CODE_00', code)
            feature.SetGeometry(ogr.CreateGeometryFromWkb(self.wkb(rectangle)))
            self.assertEqual(layer.CreateFeature(feature), 0)
        layer = source = None
        self.ui.fixture.iface.setActiveLayer = lambda layer: None
        self.ui.fixture.iface.showAttributeTable = lambda layer: None

    @staticmethod
    def wkb(rectangle):
        return bytes(QgsGeometry.fromRect(QgsRectangle(*rectangle)).asWkb())

    def calculate(self, dialog, analysis):
        dialog.basin_hydrology_widget.set_analysis(analysis)
        controller = dialog._clc2000_controller
        task = _ClipTask(analysis, self.source, controller._finished)
        controller._task = task
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        return controller

    def test_summary_recalculation_and_vector_controls_in_both_dialogs(self):
        for method, dialog in zip(('SNCZI', 'IC52'), self.ui.dialogs):
            with self.subTest(method=method), patch(
                    'caumax_consulta.clc2000_controller.results_directory', return_value=self.folder):
                self.ui._show(dialog)
                widget = dialog.basin_hydrology_widget.clc2000_widget
                if method == 'SNCZI':
                    self.ui._select_tab(dialog, 1)
                    self.assertFalse(widget.isVisible())
                    self.ui._select_tab(dialog, 3)
                    self.assertEqual(dialog.analysis_tabs.tabText(3), 'Umbral Escorrentía (Po)')
                self.assertTrue(widget.isVisible())
                basin_shape = replace(dialog.analysis.basin, area_m2=30000,
                                      geometry_wkb=self.wkb((500000, 4699800, 500150, 4700000)))
                analysis = replace(dialog.analysis, basin=basin_shape)
                controller = self.calculate(dialog, analysis)
                self.assertEqual([widget.table.item(i, 0).text() for i in range(2)], ['211', '311'])
                self.assertEqual([widget.table.item(i, 3).text() for i in range(2)], ['50', '50'])
                self.assertIsNone(controller._layer('basin'))
                self.assertFalse(widget.buffer_check.isChecked())
                widget.clip_button.click()
                basin = controller._layer('basin')
                self.assertTrue(basin.isValid())
                self.assertEqual({f[_CODE] for f in basin.getFeatures()}, {'211', '311'})
                widget.buffer_check.setChecked(True)
                band = controller._layer('buffer')
                self.assertTrue(band.readOnly())
                for feature in band.getFeatures():
                    self.assertLess(feature.geometry().intersection(
                        QgsGeometry.fromRect(QgsRectangle(500000, 4699800, 500150, 4700000))).area(), .01)
                widget.buffer_check.setChecked(False)
                self.assertFalse(controller.project.layerTreeRoot().findLayer(band.id()).isVisible())
                widget.palette_changed.emit('contraste')
                self.assertEqual(len(basin.renderer().categories()), 2)

                widget.edit_button.click()
                self.assertEqual(widget.edit_button.text(), 'Guardar edición')
                first = next(f for f in basin.getFeatures() if f[_CODE] == '211')
                self.assertTrue(basin.changeAttributeValue(first.id(), basin.fields().indexFromName(_CODE), '311'))
                self.assertTrue(basin.getFeature(first.id())[_USE])
                widget.edit_button.click()
                self.assertFalse(basin.isEditable())
                self.assertEqual(widget.table.rowCount(), 1)
                self.assertEqual(widget.table.item(0, 3).text(), '100')

                target = self.folder / f'{method}_CLC2000.shp'
                with patch('caumax_consulta.clc2000_controller.QFileDialog.getSaveFileName',
                           return_value=(str(target), 'Shapefile (*.shp)')):
                    widget.export_button.click()
                exported = QgsVectorLayer(str(target), 'Exportado', 'ogr')
                self.assertTrue(exported.isValid())
                self.assertEqual({f[_CODE] for f in exported.getFeatures()}, {'311'})
                del exported

                fine_shape = replace(basin_shape, cell_width=5, cell_height=5, area_m2=14250,
                                     geometry_wkb=self.wkb((500075, 4699810, 500150, 4700000)))
                fine = replace(analysis, basin=fine_shape)
                old_layer = basin.id()
                self.calculate(dialog, fine)
                self.assertIsNone(controller.project.mapLayer(old_layer))
                self.assertIsNotNone(controller._layer('basin'))
                self.assertEqual(widget.table.item(0, 0).text(), '311')
                self.assertEqual(widget.table.item(0, 3).text(), '100')
                controller.clear()

    def test_pending_vector_edits_are_kept_when_clearing_delineation(self):
        dialog = self.ui.dialogs[0]
        with patch('caumax_consulta.clc2000_controller.results_directory', return_value=self.folder):
            controller = self.calculate(dialog, dialog.analysis)
            controller.edit()
            layer = controller._layer('basin')
            for feature in layer.getFeatures():
                self.assertTrue(layer.changeAttributeValue(feature.id(), layer.fields().indexFromName(_CODE), '324'))
            self.assertTrue(layer.isModified())
            layer_id = layer.id()
            controller.clear()
            clear_delineation_layers(controller.project)
            self.assertIsNotNone(controller.project.mapLayer(layer_id))
            self.assertTrue(layer.rollBack())
            controller.project.removeMapLayer(layer_id)
