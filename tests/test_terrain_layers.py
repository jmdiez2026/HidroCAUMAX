"""Lifecycle and ownership of the active native terrain background."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import gdal, osr
from qgis.PyQt import sip
from qgis.PyQt.QtTest import QTest
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry,
                       QgsProject, QgsRectangle, QgsVectorLayer, QgsRasterLayer)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from caumax_consulta.terrain_layers import TerrainLayers, remove_native_terrain


class NoCanvas:
    def mapCanvas(self):
        raise AssertionError('Terrain lifecycle must not modify the map extent or tool')


class TerrainLayersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject.instance()
        self.initial_ids = set(self.project.mapLayers())
        self.initial_groups = list(self.project.layerTreeRoot().children())
        self.temp = tempfile.TemporaryDirectory()
        self.path = self.dem('mdt25.tif', 25)
        self.analysis = SimpleNamespace(z_min=100.,z_max=200.,cell_width=25.,cell_height=25.)
        self.query = SimpleNamespace(dem_path=str(self.path))
        self.controllers = []

    def dem(self, name, resolution):
        path = Path(self.temp.name)/name
        ds = gdal.GetDriverByName('GTiff').Create(str(path),20,20,1,gdal.GDT_Float32)
        ref = osr.SpatialReference(); ref.ImportFromEPSG(25830)
        ds.SetProjection(ref.ExportToWkt())
        ds.SetGeoTransform((330000,resolution,0,4730000,0,-resolution))
        ds.GetRasterBand(1).WriteArray(np.linspace(100,200,400,dtype=np.float32).reshape(20,20))
        ds = None
        return path

    def controller(self):
        obj = TerrainLayers(NoCanvas())
        self.controllers.append(obj)
        return obj

    def basin_analysis(self, bounds, resolution=25):
        geometry = QgsGeometry.fromRect(QgsRectangle(*bounds))
        return SimpleNamespace(z_min=100., z_max=200., cell_width=float(resolution),
                               cell_height=float(resolution), geometry_wkb=bytes(geometry.asWkb()),
                               crs_wkt=QgsCoordinateReferenceSystem('EPSG:25830').toWkt())

    def assert_context(self, layers, bounds, analysis):
        for layer in layers:
            self.assertEqual(layer.customProperty('hidrocaumax/dem_basin_bounds'), list(bounds))
            self.assertEqual(layer.customProperty('hidrocaumax/dem_basin_crs'), analysis.crs_wkt)

    def tearDown(self):
        for obj in self.controllers: obj.remove()
        for layer_id in set(self.project.mapLayers())-self.initial_ids:
            self.project.removeMapLayer(layer_id)
        for node in list(self.project.layerTreeRoot().children()):
            if node not in self.initial_groups:
                self.project.layerTreeRoot().removeChildNode(node)
        self.temp.cleanup()

    def test_real_background_is_owned_and_repeated_update_keeps_user_visibility(self):
        obj = self.controller()
        layers = obj.update(self.analysis,self.query)
        self.assertEqual(len(layers),2)
        ids = [x.id() for x in layers]
        node = self.project.layerTreeRoot().findLayer(ids[0])
        root = self.project.layerTreeRoot()
        official = root.insertGroup(0, 'CAUMAX_CAPAS')
        self.assertFalse(obj._group.itemVisibilityChecked())
        self.assertTrue(all(not node.isExpanded() for node in obj._group.children()))
        self.assertTrue(all(not root.findLayer(layer.id()).itemVisibilityChecked()
                            for layer in layers))
        obj._group.setItemVisibilityChecked(True)
        node.setItemVisibilityChecked(True)
        self.assertEqual([x.id() for x in obj.update(self.analysis,self.query)],ids)
        self.assertTrue(node.isVisible(), 'Reusing a layer must preserve an explicit user choice.')
        self.assertLess(root.children().index(obj._group), root.children().index(official))
        self.assertEqual(set(self.project.mapLayers())-self.initial_ids,set(ids))
        self.assertTrue(all(Path(x.source()).resolve()==self.path.resolve() for x in layers))

    def test_native_500m_never_builds_or_loads_a_terrain_background(self):
        obj = self.controller()
        native = SimpleNamespace(z_min=100., z_max=200., cell_width=500., cell_height=500.)
        before = set(self.project.mapLayers())
        with patch('caumax_consulta.dem_display.build_terrain_layers') as build:
            for retained in (False, True):
                obj.retain_variants = retained
                self.assertEqual(obj.update(native, self.query), [])
            build.assert_not_called()
        self.assertEqual(set(self.project.mapLayers()), before)
        self.assertIsNone(obj._group)

    def test_legacy_500m_background_is_retired_without_touching_native_dem_or_user_layers(self):
        from caumax_consulta.dem_display import build_terrain_layers
        root = self.project.layerTreeRoot()
        path = self.dem('native500.tif', 500)
        before = path.read_bytes()
        layers = build_terrain_layers(str(path), elevation_range=(100., 200.))
        group = root.addGroup('HidroCAUMAX · MDT 500 × 500 m · Relieve')
        group.setCustomProperty('HidroCAUMAX/terrain_owner', 'old')
        ids = []
        for layer in layers:
            layer.setCustomProperty('HidroCAUMAX/terrain_owner', 'old')
            self.project.addMapLayer(layer, False); group.addLayer(layer); ids.append(layer.id())
        foreign = QgsVectorLayer('Point?crs=EPSG:25830', 'User layer', 'memory')
        self.project.addMapLayer(foreign, False); group.addLayer(foreign)
        native = QgsRasterLayer(str(path), 'MDT original CAUMAX', 'gdal')
        self.project.addMapLayer(native)
        self.assertEqual(remove_native_terrain(), 2)
        self.assertTrue(all(self.project.mapLayer(key) is None for key in ids))
        self.assertIsNone(root.findGroup('HidroCAUMAX · MDT 500 × 500 m · Relieve'))
        self.assertIs(self.project.mapLayer(foreign.id()), foreign)
        self.assertIs(self.project.mapLayer(native.id()), native)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(remove_native_terrain(), 0)

    def test_switching_resolution_replaces_only_this_owned_background(self):
        obj = self.controller()
        ids = {x.id() for x in obj.update(self.analysis,self.query)}
        foreign = QgsVectorLayer('Point?crs=EPSG:25830','unrelated','memory')
        self.project.addMapLayer(foreign)
        new_path = self.dem('mdt5.tif',5)
        changed = obj.update(SimpleNamespace(z_min=100.,z_max=200.,cell_width=5.,cell_height=5.),
                             SimpleNamespace(dem_path=str(new_path)))
        self.assertTrue(all(self.project.mapLayer(i) is None for i in ids))
        self.assertIs(self.project.mapLayer(foreign.id()),foreign)
        self.assertTrue(all(Path(x.source()).resolve()==new_path.resolve() for x in changed))
        self.assertIn('5 × 5 m', obj._group.name())

    def test_free_terrain_replaces_the_display_file_and_keeps_native_grids(self):
        obj = self.controller()
        obj.retain_variants = True
        root = self.project.layerTreeRoot()
        paths = {25: self.path, 5: self.dem('mdt5.tif', 5), 500: self.dem('mdt500.tif', 500)}
        original_bytes = {key: source.read_bytes() for key, source in paths.items()}
        results = Path(self.temp.name) / 'results'
        previous = None
        with patch('caumax_consulta.free_relief_files.results_root', return_value=results):
            for resolution in (25, 5, 25, 500):
                with self.subTest(resolution=resolution):
                    query = SimpleNamespace(dem_path=str(paths[resolution]), source_kind='free_basin')
                    analysis = SimpleNamespace(z_min=100., z_max=200., cell_width=resolution, cell_height=resolution)
                    layers = obj.update(analysis, query)
                    self.assertEqual(len(layers), 2)
                    display = Path(layers[0].source())
                    self.assertEqual(Path(layers[1].source()), display)
                    self.assertEqual(display.suffix, '.vrt')
                    self.assertTrue(display.is_file())
                    self.assertFalse(obj._group.isVisible())
                    self.assertEqual([group for group in root.findGroups() if group.customProperty('HidroCAUMAX/terrain_owner')],
                                     [obj._group])
                    if previous is not None:
                        old_file, old_ids = previous
                        self.assertFalse(old_file.exists())
                        self.assertFalse(old_ids.intersection(self.project.mapLayers()))
                    self.assertEqual(obj.update(analysis, query), layers)
                    previous = display, {layer.id() for layer in layers}
                    if resolution == 25:
                        # Ownership survives dragging the result outside its group in QGIS.
                        node = obj._group.findLayer(layers[0].id())
                        root.addChildNode(node.clone())
                        obj._group.removeChildNode(node)

        self.assertEqual({key: source.read_bytes() for key, source in paths.items()}, original_bytes)

    def test_locked_legacy_relief_retries_after_unloading_and_checks_current_ownership(self):
        from caumax_consulta.free_basin_cleanup import TERRAIN, remove_legacy_views
        from caumax_consulta.free_relief_files import RELIEF_FILE_PROPERTY, create_relief_file

        results = Path(self.temp.name) / 'results'
        original_unlink = Path.unlink
        with (patch('caumax_consulta.free_relief_files.results_root', return_value=results),
              patch('caumax_consulta.free_basin_files.results_root', return_value=results)):
            views = [create_relief_file(self.path) for _ in range(3)]
            retired, shared, changed = views
            layer_ids = []
            for path in views:
                layer = QgsRasterLayer(str(path), 'Relieve heredado', 'gdal')
                self.assertTrue(layer.isValid())
                layer.setCustomProperty(TERRAIN, 'heredado')
                layer.setCustomProperty(RELIEF_FILE_PROPERTY, True)
                self.project.addMapLayer(layer)
                layer_ids.append(layer.id())

            def temporarily_locked(path, *args, **kwargs):
                if path in views:
                    raise PermissionError('Vista en uso por el proveedor')
                return original_unlink(path, *args, **kwargs)

            with patch.object(Path, 'unlink', temporarily_locked):
                self.assertEqual(set(remove_legacy_views(self.project)), set(views))
            self.assertTrue(all(path.is_file() for path in views))
            self.assertTrue(all(self.project.mapLayer(layer_id) is None for layer_id in layer_ids))

            reference = QgsRasterLayer(str(shared), 'Referencia del usuario', 'gdal')
            self.assertTrue(reference.isValid())
            self.project.addMapLayer(reference)
            replacement = b'Archivo del usuario'
            changed.write_bytes(replacement)
            for _ in range(30):
                if not retired.exists():
                    break
                QTest.qWait(50)

            self.assertFalse(retired.exists())
            self.assertTrue(shared.is_file())
            self.assertIs(self.project.mapLayer(reference.id()), reference)
            self.assertEqual(changed.read_bytes(), replacement)
            self.assertTrue(self.path.is_file())

    def test_a_portable_free_terrain_view_uses_the_native_dem_and_reuses_layers(self):
        from caumax_consulta.project_map import capture_map, restore_map

        obj = self.controller()
        obj.retain_variants = True
        query = SimpleNamespace(dem_path=str(self.path), source_kind='free_basin')
        results = Path(self.temp.name) / 'results'
        with patch('caumax_consulta.free_relief_files.results_root', return_value=results):
            layers = obj.update(self.analysis, query)
            active_ids = {layer.id() for layer in layers}
            data = capture_map(self.project, Path(self.temp.name) / 'archive')
            self.assertEqual({info['path'] for info in data['layers']}, {str(self.path.resolve())})
            for info in data['layers']:
                info['id'] = 'another-project-' + info['id']
            restored = restore_map(self.project, data)
            self.assertEqual({layer.id() for layer in restored}, active_ids)
            self.assertEqual(set(self.project.mapLayers()) - self.initial_ids, active_ids)

    def test_new_terrain_precedes_official_with_custom_drawing_order_enabled(self):
        root = self.project.layerTreeRoot()
        official = root.addGroup('CAUMAX_CAPAS')
        background = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Official background', 'memory')
        self.project.addMapLayer(background, False)
        official.addLayer(background)
        root.setCustomLayerOrder([background])
        root.setHasCustomLayerOrder(True)
        self.addCleanup(root.setHasCustomLayerOrder, False)
        obj = self.controller()
        layers = obj.update(self.analysis, self.query)
        drawing = root.customLayerOrder()
        self.assertTrue(all(drawing.index(layer) < drawing.index(background) for layer in layers))

    def test_missing_dem_keeps_offline_results_without_stale_terrain(self):
        obj = self.controller()
        ids = [x.id() for x in obj.update(self.analysis,self.query)]
        result = obj.update(self.analysis,SimpleNamespace(dem_path=str(Path(self.temp.name)/'missing.tif')))
        self.assertEqual(result,[])
        self.assertTrue(all(self.project.mapLayer(i) is None for i in ids))
        self.assertIn('captura',obj.note)

    def test_background_is_inserted_below_course_groups_and_explicit_removal_is_scoped(self):
        root = self.project.layerTreeRoot()
        courses = root.insertGroup(0,'courses')
        courses.setCustomProperty('HidroCAUMAX/course_owner','another-consultation')
        obj = self.controller()
        obj.update(self.analysis,self.query)
        self.assertLess(root.children().index(courses),root.children().index(obj._group))
        obj.remove()
        self.assertIn(courses,root.children())
        self.assertEqual(set(self.project.mapLayers()),self.initial_ids)

    def test_reused_layers_receive_changed_basin_even_with_same_elevation_range(self):
        obj = self.controller()
        first_bounds = (330000., 4729500., 330250., 4729750.)
        first = self.basin_analysis(first_bounds)
        layers = obj.update(first, self.query)
        self.assert_context(layers, first_bounds, first)
        ids = [layer.id() for layer in layers]
        changes = {layer.id(): [] for layer in layers}
        for layer in layers:
            layer.customPropertyChanged.connect(
                lambda key, events=changes[layer.id()]: events.append(key))
        second_bounds = (330050., 4729600., 330400., 4729900.)
        second = self.basin_analysis(second_bounds)
        self.assertEqual([layer.id() for layer in obj.update(second, self.query)], ids)
        self.assert_context(layers, second_bounds, second)
        for events in changes.values():
            self.assertEqual(events, ['hidrocaumax/dem_basin_bounds'])
        obj.update(second, self.query)
        for events in changes.values():
            self.assertEqual(events, ['hidrocaumax/dem_basin_bounds'])

    def test_retained_terrain_starts_hidden_after_each_resolution_change(self):
        obj = self.controller()
        obj.retain_variants = True
        root = self.project.layerTreeRoot()
        source_paths = {25: self.path, 5: self.dem('mdt5.tif', 5), 2: self.dem('mdt2.tif', 2),
                        500: self.dem('mdt500.tif', 500)}
        sources = {key: path.read_bytes() for key, path in source_paths.items()}
        background = QgsRasterLayer(str(source_paths[500]), 'MDT ajeno', 'gdal')
        self.assertTrue(background.isValid())
        self.project.addMapLayer(background)
        foreign = root.findLayer(background.id())
        bounds = (330000., 4729970., 330030., 4730000.)
        obsolete_ids = set()

        for resolution in (25, 5, 2):
            analysis = self.basin_analysis(bounds, resolution)
            query = SimpleNamespace(dem_path=str(source_paths[resolution]))
            active = obj.update(analysis, query)
            self.assertEqual(len(active), 2)
            nodes = [root.findLayer(layer.id()) for layer in active]
            self.assertFalse(obj._group.itemVisibilityChecked())
            self.assertTrue(all(not node.isVisible() for node in nodes))
            obj._group.setItemVisibilityChecked(True)
            self.assertTrue(all(node.isVisible() for node in nodes))
            self.assertEqual([group for group in root.findGroups() if group.customProperty('HidroCAUMAX/terrain_owner')],
                             [obj._group])
            self.assertFalse(obj._group.isExpanded())
            self.assertFalse(obsolete_ids.intersection(self.project.mapLayers()))
            obsolete_ids.update(layer.id() for layer in active)
            self.assertTrue(foreign.isVisible())

        analysis = self.basin_analysis(bounds)
        reloaded = obj.update(analysis, self.query)
        cached_nodes = [root.findLayer(layer.id()) for layer in reloaded]
        self.assertFalse(obj._group.itemVisibilityChecked())
        obj._group.setItemVisibilityChecked(True)
        self.assertTrue(all(node.isVisible() for node in cached_nodes))
        self.assertFalse(obsolete_ids.intersection(self.project.mapLayers()))
        obsolete_ids.update(layer.id() for layer in reloaded)

        cached_nodes[0].setItemVisibilityChecked(False)
        analysis.z_max = 190.
        self.assertEqual(obj.update(analysis, self.query), reloaded)
        self.assertFalse(cached_nodes[0].itemVisibilityChecked())
        self.assertTrue(cached_nodes[1].isVisible())
        obj._group.setItemVisibilityChecked(False)
        self.assertEqual(obj.update(analysis, self.query), reloaded)
        self.assertFalse(obj._group.itemVisibilityChecked())

        bounds500 = (330000., 4729000., 331000., 4730000.)
        analysis500 = self.basin_analysis(bounds500, 500)
        query500 = SimpleNamespace(dem_path=str(source_paths[500]))
        self.assertEqual(obj.update(analysis500, query500), [])
        self.assertIsNone(root.findGroup('HidroCAUMAX · MDT 500 × 500 m · Relieve'))
        self.assertFalse(any(group.customProperty('HidroCAUMAX/terrain_owner') for group in root.findGroups()))
        self.assertFalse(obsolete_ids.intersection(self.project.mapLayers()))
        self.assertTrue(foreign.isVisible())
        self.assertEqual({key: path.read_bytes() for key, path in source_paths.items()}, sources)

    def test_new_improved_resolution_unloads_relief_from_earlier_analysis(self):
        earlier = self.controller()
        earlier.retain_variants = True
        active = self.controller()
        active.retain_variants = True
        earlier_layers = earlier.update(self.analysis, self.query)
        root = self.project.layerTreeRoot()
        earlier._group.setItemVisibilityChecked(True)
        earlier_ids = {layer.id() for layer in earlier_layers}
        for layer in earlier_layers:
            root.findLayer(layer.id()).setItemVisibilityChecked(True)
        bounds = (330000., 4729970., 330030., 4730000.)
        path5 = self.dem('mdt5.tif', 5)
        layers = active.update(self.basin_analysis(bounds, 5), SimpleNamespace(dem_path=str(path5)))
        self.assertTrue(sip.isdeleted(earlier._group))
        self.assertFalse(earlier_ids.intersection(self.project.mapLayers()))
        self.assertTrue(all(not root.findLayer(layer.id()).isVisible() for layer in layers))

    def test_replacement_dem_at_same_resolution_inherits_manual_visibility(self):
        earlier = self.controller()
        earlier.retain_variants = True
        bounds = (330000., 4729970., 330030., 4730000.)
        path5 = self.dem('mdt5.tif', 5)
        earlier.update(self.basin_analysis(bounds, 5), SimpleNamespace(dem_path=str(path5)))

        current = self.controller()
        current.retain_variants = True
        old_layers = current.update(self.analysis, self.query)
        old_group = current._group
        old_group.setItemVisibilityChecked(True)
        old_ids = {layer.id() for layer in old_layers}
        old_group.findLayer(old_layers[0].id()).setItemVisibilityChecked(False)

        path = self.dem('mdt25_preparado_d8.tif', 25)
        new_layers = current.update(self.analysis, SimpleNamespace(dem_path=str(path)))
        self.assertIsNot(current._group, old_group)
        self.assertTrue(sip.isdeleted(old_group))
        self.assertTrue(current._group.itemVisibilityChecked())
        self.assertEqual([current._group.findLayer(layer.id()).itemVisibilityChecked()
                          for layer in new_layers], [False, True])
        self.assertFalse(old_ids.intersection(self.project.mapLayers()))
        self.assertTrue(sip.isdeleted(earlier._group))

    def test_legacy_layers_gain_context_on_reuse_and_missing_geometry_is_not_invented(self):
        obj = self.controller()
        layers = obj.update(self.analysis, self.query)
        for layer in layers:
            self.assertNotIn('hidrocaumax/dem_basin_bounds', layer.customPropertyKeys())
        bounds = (330000., 4729500., 330500., 4730000.)
        analysis = self.basin_analysis(bounds)
        self.assertEqual(obj.update(analysis, self.query), layers)
        self.assert_context(layers, bounds, analysis)

    def test_invalid_basin_geometry_or_crs_does_not_set_context(self):
        for geometry, crs in (
                (QgsGeometry.fromWkt('POINT (330000 4730000)'), 'EPSG:25830'),
                (QgsGeometry.fromWkt('POLYGON ((0 0, 1 1, 1 0, 0 1, 0 0))'), 'EPSG:25830'),
                (QgsGeometry.fromRect(QgsRectangle(330000, 4729500, 330500, 4730000)), '')):
            with self.subTest(crs=crs, geometry=geometry.asWkt()):
                obj = self.controller()
                analysis = SimpleNamespace(**vars(self.analysis),
                    geometry_wkb=bytes(geometry.asWkb()),
                    crs_wkt=QgsCoordinateReferenceSystem(crs).toWkt())
                layers = obj.update(analysis, self.query)
                for layer in layers:
                    self.assertNotIn('hidrocaumax/dem_basin_bounds', layer.customPropertyKeys())

    def test_basin_context_survives_clone_and_qgis_project_reopening(self):
        obj = self.controller()
        bounds = (330000., 4729500., 330500., 4730000.)
        analysis = self.basin_analysis(bounds)
        layers = obj.update(analysis, self.query)
        project, restored = QgsProject(), QgsProject()
        try:
            clones = [layer.clone() for layer in layers]
            for layer in clones:
                project.addMapLayer(layer)
            self.assert_context(clones, bounds, analysis)
            destination = str(Path(self.temp.name)/'terrain_context.qgz')
            self.assertTrue(project.write(destination))
            self.assertTrue(restored.read(destination))
            self.assertEqual(len(restored.mapLayers()), 2)
            self.assert_context(list(restored.mapLayers().values()), bounds, analysis)
        finally:
            restored.clear()
            project.clear()
