"""Portable project map preflight and offline round-trips with real QGIS providers."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsMapCanvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import project_map as pm
from caumax_consulta.closure_layers import make_closure_layer
from caumax_consulta.course_layers import course_symbol
from caumax_consulta.po_style import apply_raster_style


class ProjectMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project, self.copy = QgsProject(), QgsProject()
        self.addCleanup(self.project.clear)
        self.addCleanup(self.copy.clear)
        self.crs = QgsCoordinateReferenceSystem('EPSG:25830')
        self.project.setCrs(self.crs)
        self.canvas = QgsMapCanvas()
        self.addCleanup(self.canvas.deleteLater)
        self.canvas.setDestinationCrs(self.crs)
        self.canvas.setExtent(QgsRectangle(100, 200, 300, 400))
        self.iface = SimpleNamespace(mapCanvas=lambda: self.canvas)

    def course(self, project, owner='A'):
        layer = QgsVectorLayer('LineString?crs=EPSG:25830', 'Tramo central', 'memory')
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromWkt('LINESTRING(100 200,200 300)'))
        self.assertTrue(layer.dataProvider().addFeatures([feature])[0])
        layer.setCustomProperty('HidroCAUMAX/course_owner', owner)
        layer.renderer().setSymbol(course_symbol('central', for_map_layer=True))
        layer.setOpacity(.53)
        project.addMapLayer(layer, False)
        group = project.layerTreeRoot().addGroup('Curso principal')
        group.setCustomProperty('HidroCAUMAX/course_owner', owner)
        group.setExpanded(False)
        group.addLayer(layer).setItemVisibilityChecked(False)
        return layer

    def raster(self):
        source = self.folder / 'source.tif'
        ds = gdal.GetDriverByName('GTiff').Create(str(source), 2, 1, 1, gdal.GDT_Byte)
        ds.SetGeoTransform((100., 1., 0., 201., 0., -1.))
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        ds.SetProjection(ref.ExportToWkt())
        ds.GetRasterBand(1).WriteRaster(0, 0, 2, 1, bytes([10, 35]))
        ds = None
        vrt = self.folder / 'view.vrt'
        gdal.Translate(str(vrt), str(source), format='VRT')
        layer = QgsRasterLayer(str(vrt), 'Po interno', 'gdal')
        self.assertTrue(layer.isValid())
        layer.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'po_internal')
        layer.setCustomProperty('HidroCAUMAX/hydrology_clip_path', str(source))
        apply_raster_style(layer, kind='po_internal')
        self.project.addMapLayer(layer)
        return layer

    def test_buffer_view_preserves_fractional_values_and_byte_mask_without_type_loss(self):
        import numpy as np
        source, alpha = self.folder / 'source.tif', self.folder / 'alpha.tif'
        values = np.array([[8.125, -9999., 111.625]], dtype='float32')
        mask = np.array([[255, 0, 0]], dtype='uint8')
        for path, array, dtype in ((source, values, gdal.GDT_Float32), (alpha, mask, gdal.GDT_Byte)):
            ds = gdal.GetDriverByName('GTiff').Create(str(path), 3, 1, 1, dtype)
            ds.SetGeoTransform((100., 1., 0., 201., 0., -1.))
            ds.SetProjection(self.crs.toWkt())
            ds.GetRasterBand(1).WriteArray(array)
            if path == source:
                ds.GetRasterBand(1).SetNoDataValue(-9999.)
            ds = None
        vrt = self.folder / 'buffer.vrt'
        ds = gdal.BuildVRT(str(vrt), [str(source), str(alpha)], separate=True)
        ds.GetRasterBand(2).SetColorInterpretation(gdal.GCI_AlphaBand)
        ds = None
        layer = QgsRasterLayer(str(vrt), 'Po con franja', 'gdal')
        layer.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'po_internal')
        layer.setCustomProperty('HidroCAUMAX/hydrology_clip_path', str(source))
        layer.setCustomProperty('HidroCAUMAX/hydrology_buffer_band', 2)
        apply_raster_style(layer, kind='po_internal')
        layer.renderer().setAlphaBand(2)
        self.project.addMapLayer(layer)
        data = pm.capture_map(self.project, self.folder)
        ds = gdal.Open(data['layers'][0]['path'])
        self.assertEqual(ds.RasterCount, 2)
        self.assertEqual(ds.GetRasterBand(1).GetNoDataValue(), -9999.)
        self.assertEqual(ds.GetRasterBand(2).GetColorInterpretation(), gdal.GCI_AlphaBand)
        np.testing.assert_array_equal(ds.GetRasterBand(1).ReadAsArray(), values)
        np.testing.assert_array_equal(ds.GetRasterBand(2).ReadAsArray(), mask)
        ds = None
        restored, = pm.restore_map(self.copy, data, folder=self.folder)
        self.assertEqual(restored.renderer().alphaBand(), 2)

    def test_roundtrip_relocated_tiff_and_memory_vectors_preserves_visuals(self):
        unrelated = QgsVectorLayer('Point', 'HidroCAUMAX · unrelated', 'memory')
        self.project.addMapLayer(unrelated)
        self.project.addMapLayer(make_closure_layer(190, 310, self.crs))
        line = self.course(self.project)
        raster = self.raster()
        data = pm.capture_map(self.project, self.folder, self.iface)
        self.assertEqual(len(data['layers']), 3)
        self.assertTrue(all(item['renderer'] for item in data['layers']))
        self.assertTrue(data['layers'][0]['path'].endswith('.tif'))
        self.assertIn('clip_path', data['layers'][0])
        self.assertNotIn('.vrt', json.dumps(data))
        self.assertNotIn('unrelated', json.dumps(data))
        self.assertIsNotNone(data['extent'])
        self.assertEqual(data['crs'], 'EPSG:25830')
        relocated = self.folder / 'offline'
        relocated.mkdir()
        for row in data['layers']:
            for key in ('path', 'clip_path'):
                if key in row:
                    row[key] = str(shutil.copy2(row[key], relocated))
        data = json.loads(json.dumps(data))
        current_crs = QgsCoordinateReferenceSystem('EPSG:3857')
        self.copy.setCrs(current_crs)
        self.canvas.setDestinationCrs(current_crs)
        self.canvas.setExtent(QgsRectangle(2000, 1000, 4000, 3000))
        self.canvas.setRotation(19)
        extent = self.canvas.extent()
        loaded = pm.restore_map(self.copy, data, self.iface, folder=relocated)
        self.assertEqual(len(loaded), 3)
        self.assertEqual(self.copy.crs(), current_crs)
        self.assertEqual(self.canvas.mapSettings().destinationCrs(), current_crs)
        self.assertEqual(self.canvas.extent(), extent)
        self.assertEqual(self.canvas.rotation(), 19)
        self.assertEqual([x.name() for x in self.copy.layerTreeRoot().findLayers()],
                         [item['name'] for item in data['layers']])
        self.assertEqual(loaded[0].renderer().type(), raster.renderer().type())
        self.assertAlmostEqual(loaded[0].renderer().opacity(), raster.renderer().opacity())
        recovered = loaded[-1]
        self.assertEqual(recovered.renderer().symbol().symbolLayerCount(), 4)
        self.assertAlmostEqual(recovered.opacity(), .53, places=5)
        self.assertEqual(recovered.customProperty('HidroCAUMAX/project_original_id'), line.id())
        node = self.copy.layerTreeRoot().findLayer(recovered.id())
        self.assertFalse(node.itemVisibilityChecked())
        self.assertFalse(node.parent().isExpanded())
        pm.restore_map(self.copy, data, folder=relocated)
        self.assertEqual(len(self.copy.layerTreeRoot().findLayers()), 3)
        self.assertEqual(len(self.copy.mapLayers()), 3)

    def test_other_consultation_and_official_group_excluded_and_existing_reused(self):
        current = self.course(self.project)
        self.course(self.project, 'B')
        official = self.project.layerTreeRoot().addGroup('CAUMAX_CAPAS')
        original = make_closure_layer(100, 300, self.crs)
        self.project.addMapLayer(original, False)
        official.addLayer(original)
        dialog = SimpleNamespace(_course_layers=SimpleNamespace(owner_key='A'))
        data = pm.capture_map(self.project, self.folder, dialog)
        self.assertEqual([r['id'] for r in data['layers']], [current.id()])
        recreated = self.course(self.copy, 'recreated')
        self.assertEqual(pm.restore_map(self.copy, data, folder=self.folder)[0].id(), recreated.id())
        self.assertEqual(recreated.customProperty('HidroCAUMAX/course_owner'), 'recreated')
        self.assertEqual(len(self.copy.mapLayers()), 1)

    def test_free_basin_archive_skips_yellow_selection_and_preserves_contours(self):
        from caumax_consulta.delineation_cleanup import (
            HYPSOMETRIC_CONTOURS_OWNER, HYPSOMETRIC_GROUP_OWNER, HYPSOMETRIC_SELECTION_OWNER)
        from caumax_consulta.free_basin_cleanup import without_legacy_views

        context = self.raster()
        group = self.project.layerTreeRoot().addGroup('HidroCAUMAX · Hipsometría')
        group.setCustomProperty(HYPSOMETRIC_GROUP_OWNER, 'true')
        contours = QgsVectorLayer('MultiLineString?crs=EPSG:25830', 'Curvas de nivel', 'memory')
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromWkt('MULTILINESTRING ((100 200,102 201))'))
        self.assertTrue(contours.dataProvider().addFeatures([feature])[0])
        contours.setCustomProperty(HYPSOMETRIC_CONTOURS_OWNER, 'true')
        self.project.addMapLayer(contours, False)
        group.addLayer(contours)

        selections = []
        for name in ('HidroCAUMAX · Celdas de la cota elegida', 'HidroCAUMAX · Vista previa hipsométrica'):
            layer = QgsRasterLayer(str(self.folder / 'source.tif'), name, 'gdal')
            self.assertTrue(layer.isValid())
            layer.setCustomProperty(HYPSOMETRIC_SELECTION_OWNER, 'true')
            self.project.addMapLayer(layer, False)
            group.addLayer(layer)
            selections.append(layer)

        saved = pm.capture_map(self.project, self.folder)
        self.assertEqual({row['id'] for row in saved['layers']},
                         {layer.id() for layer in (context, contours, *selections)})
        dialog = SimpleNamespace(query=SimpleNamespace(source_kind='free_basin'))
        captured = pm.capture_map(self.project, self.folder, dialog)
        self.assertEqual({row['id'] for row in captured['layers']}, {context.id(), contours.id()})
        self.assertTrue(all(self.project.mapLayer(layer.id()) is layer for layer in selections))

        # A user layer with the same label as the selection has no ownership flag.
        user = self.copy.addMapLayer(QgsRasterLayer(str(self.folder / 'source.tif'),
                                                    selections[0].name(), 'gdal'))
        restored = pm.restore_map(self.copy, without_legacy_views(saved), folder=self.folder)
        self.assertEqual({layer.name() for layer in restored}, {context.name(), contours.name()})
        self.assertTrue(any(g.customProperty(HYPSOMETRIC_GROUP_OWNER) == 'true'
                            for g in self.copy.layerTreeRoot().findGroups()))
        self.assertIs(self.copy.mapLayer(user.id()), user)

    def test_free_basin_archive_skips_the_retired_flow_accumulation_product(self):
        from caumax_consulta.portable_project import PortableProject
        from caumax_consulta.terrain_raster_panel import TERRAIN_RASTER_OWNER

        self.raster()
        source = str(self.folder / 'source.tif')
        name = 'Acumulación de flujo · 25×25 m'
        group = self.project.layerTreeRoot().addGroup('HidroCAUMAX · Rásteres Morfología y Drenaje')
        group.setCustomProperty(TERRAIN_RASTER_OWNER, 'group')
        for key, title in (('accumulation', name), ('direction', 'Dirección de Flujo D8')):
            layer = QgsRasterLayer(source, title, 'gdal')
            self.assertTrue(layer.isValid())
            layer.setCustomProperty(TERRAIN_RASTER_OWNER, key)
            self.project.addMapLayer(layer, False)
            group.addLayer(layer).setItemVisibilityChecked(True)
        saved = pm.capture_map(self.project, self.folder)
        bundle = PortableProject(None, self.folder, {}, saved, {}, -1)

        def restore_into_copy(project, data, iface, *, folder):
            return pm.restore_map(self.copy, data, folder=folder)

        for kind, expected in (('rational', {'accumulation', 'direction'}),
                               ('free_basin', {'direction'})):
            with self.subTest(kind=kind):
                self.copy.clear()
                user = self.copy.addMapLayer(QgsRasterLayer(source, name, 'gdal'))
                dialog = SimpleNamespace(query=SimpleNamespace(source_kind=kind))
                with patch('caumax_consulta.portable_project.restore_map', side_effect=restore_into_copy):
                    bundle.restore_view(dialog)
                self.assertEqual({layer.customProperty(TERRAIN_RASTER_OWNER)
                                  for layer in self.copy.mapLayers().values()
                                  if layer.customProperty(TERRAIN_RASTER_OWNER)}, expected)
                self.assertIs(self.copy.mapLayer(user.id()), user)

    def test_corrupt_paths_styles_and_files_fail_before_project_change(self):
        self.course(self.project)
        self.raster()
        data = pm.capture_map(self.project, self.folder)
        for field, value in (('path', 'https://host.example/x.tif'), ('path', str(self.folder.parent / 'x.tif')),
                             ('path', str(self.folder / 'x.tif') + '|openOptions:foo'),
                             ('renderer', '<!DOCTYPE xml><rasterrenderer type="paletted"/>'),
                             ('renderer', '<rasterrenderer type="hillshade"><action/></rasterrenderer>'),
                             ('opacity', float('nan')), ('properties', {'HidroCAUMAX/generated_files_v1': 'x'})):
            altered = deepcopy(data)
            altered['layers'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                pm.restore_map(self.copy, altered, folder=self.folder)
            self.assertFalse(self.copy.mapLayers())
        altered = deepcopy(data)
        altered['layers'][1]['renderer'] = altered['layers'][1]['renderer'].replace('SimpleLine', 'SvgMarker')
        with self.assertRaises(ValueError):
            pm.restore_map(self.copy, altered, folder=self.folder)
        fake = self.folder / 'fake.gpkg'
        fake.write_text('<OGRVRTDataSource/>')
        data['layers'][1]['path'] = str(fake)
        with self.assertRaises(ValueError):
            pm.restore_map(self.copy, data, folder=self.folder)
        self.assertFalse(self.copy.mapLayers())
