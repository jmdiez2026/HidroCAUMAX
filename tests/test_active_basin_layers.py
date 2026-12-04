"""One active course/outline across resolution changes and fresh dialogs."""
from dataclasses import replace
import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsVectorLayer, QgsWkbTypes
from qgis.gui import QgsRubberBand

import test_drainage_dialog as fixture
from caumax_consulta.terrain import analyze_basin
from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.delineation_cleanup import PREVIEW_ATTRIBUTES


class ActiveBasinLayersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        self.storage = tempfile.TemporaryDirectory(prefix='hidrocaumax_active_', ignore_cleanup_errors=True)
        self.addCleanup(self.storage.cleanup)
        storage_patch = patch('caumax_consulta.boundary_layers.storage_directory',
                              return_value=Path(self.storage.name)/'boundaries')
        storage_patch.start()
        self.addCleanup(storage_patch.stop)
        self.enterContext(patch('caumax_consulta.storage_layout.results_root',
                                return_value=Path(self.storage.name)))
        self.fixture = fixture.DrainageDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.dialog = self.fixture.dialog
        self.tree = self.fixture.project.layerTreeRoot()

    def coarse_variant(self):
        original = self.fixture.query
        paths = []
        for name, data in (
            ('coarse_dem', 100+np.arange(25,dtype=np.float64).reshape(5,5)),
            ('coarse_d8', np.pad(np.array([[2,4,8],[1,0,16],[128,64,32]]),1)),
        ):
            path = self.fixture.folder/(name+'.tif')
            dataset = gdal.GetDriverByName('GTiff').Create(str(path),5,5,1,gdal.GDT_Float64)
            dataset.SetProjection(self.fixture.crs.toWkt())
            # The original click and the coarse cell centre differ by 250 m.
            dataset.SetGeoTransform((original.x-1000,500,0,original.y+1250,0,-500))
            dataset.GetRasterBand(1).WriteArray(data)
            dataset = None
            paths.append(str(path))
        query = replace(original,dem_path=paths[0],directions_path=paths[1])
        analysis = analyze_basin(query.directions_path,query.dem_path,query.x,query.y)
        return analysis, query

    def assert_active_course_matches(self, dialog):
        active = dialog._course_layers.layers['main']
        visible = [node.layerId() for node in self.tree.findLayers()
                   if node.isVisible() and node.layer().customProperty('HidroCAUMAX/course_owner',None)
                   and next(node.layer().getFeatures(),None)['TIPO']=='total']
        self.assertEqual(visible,[active.id()])
        feature = next(active.getFeatures())
        start = feature.geometry().asPolyline()[0]
        self.assertEqual((start.x(),start.y()),(dialog.analysis.outlet_x,dialog.analysis.outlet_y))
        marker = dialog._marker.center()
        self.assertAlmostEqual(start.x(),marker.x())
        self.assertAlmostEqual(start.y(),marker.y())
        self.assertEqual(feature['RES_X_M'],dialog.analysis.cell_width)
        self.assertAlmostEqual(feature.geometry().length()/1000,dialog.analysis.values['main_length_km'])

    def two_resolution_dialogs(self):
        """Publish two real basins on the same canvas; keep both layers loaded."""
        fine = self.dialog
        analysis, query = self.coarse_variant()
        with patch.object(BasinDialog, '_start'), patch.object(BasinDialog, '_setup_resolutions'):
            coarse = BasinDialog(query, self.fixture.iface)
        coarse.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.fixture.dialogs.append(coarse)
        coarse.analysis = analysis
        coarse._base_geometry_wkb = bytes(analysis.geometry_wkb)
        coarse._active_resolution_key = '500'
        coarse._display_analysis()
        coarse._update_smoothing()
        self.assertEqual(fine.analysis.cell_width, 25)
        self.assertEqual(coarse.analysis.cell_width, 500)
        groups = {}
        for key, dialog in (('25', fine), ('500', coarse)):
            layer = dialog._boundary_layers.layers['original']
            node = self.tree.findLayer(layer.id())
            self.assertIsNotNone(node)
            groups[key] = node.parent()
            self.assertTrue(dialog.original_check.isChecked())
            self.assertTrue(dialog.cell_grid_check.isChecked())
        return coarse, fine, groups

    def assert_preview_hidden(self, dialog):
        for name in PREVIEW_ATTRIBUTES:
            item = getattr(dialog, name, None)
            self.assertFalse(item is not None and not sip.isdeleted(item) and item.isVisible(), name)

    def assert_preview_visible(self, dialog):
        for name in ('_rubber', '_grid', '_marker'):
            item = getattr(dialog, name, None)
            self.assertIsNotNone(item, name)
            self.assertFalse(sip.isdeleted(item), name)
            self.assertTrue(item.isVisible(), name)

    def cached_resolution_variants(self):
        query = self.fixture.query
        variants = {'25': (self.fixture.analysis, query)}
        for size in (5, 2):
            paths = {}
            shape = (5, 5)
            for name, data in (
                ('dem_path', 100 + np.arange(25, dtype=np.float64).reshape(shape)),
                ('directions_path', np.pad(np.array([[2, 4, 8], [1, 0, 16], [128, 64, 32]]), 1)),
            ):
                path = self.fixture.folder / f'{name}_{size}m.tif'
                dataset = gdal.GetDriverByName('GTiff').Create(str(path), *shape, 1, gdal.GDT_Float64)
                dataset.SetProjection(self.fixture.crs.toWkt())
                dataset.SetGeoTransform((query.x - 2.5 * size, size, 0, query.y + 2.5 * size, 0, -size))
                dataset.GetRasterBand(1).WriteArray(data)
                dataset = None
                paths[name] = str(path)
            updated = replace(query, **paths)
            variants[str(size)] = (analyze_basin(updated.directions_path, updated.dem_path,
                                                updated.x, updated.y), updated)
        variants['500'] = self.coarse_variant()
        return variants

    def analysis_dialog(self, source, variants):
        context = None
        if source == 'rational':
            native = gdal.Open(variants['500'][1].dem_path, gdal.GA_ReadOnly)
            context = {'geotransform': native.GetGeoTransform()}
            native = None
        state = {
            'active_key': '500',
            'options': [{'key': key, 'resolution': float(key), 'available': True} for key in variants],
            'variants': {key: {'analysis': analysis, 'query': replace(query, source_kind=source,
                                                                     rational_context=context),
                               'metadata': {'manual_outlet_selected': True}}
                         for key, (analysis, query) in variants.items()},
        }
        with patch.object(BasinDialog, '_start'), patch.object(BasinDialog, '_setup_resolutions'):
            dialog = BasinDialog(state['variants']['500']['query'], self.fixture.iface)
        dialog.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.fixture.dialogs.append(dialog)
        dialog._setup_resolutions(state)
        return dialog

    def test_only_confirmed_fine_dem_is_visible_between_both_analysis_dialogs(self):
        variants = self.cached_resolution_variants()
        inputs = {Path(path) for _, query in variants.values()
                  for path in (query.dem_path, query.directions_path)}
        hashes = {path: hashlib.sha256(path.read_bytes()).digest() for path in inputs}
        project = self.fixture.project
        official = self.tree.addGroup('CAUMAX_CAPAS')
        user_group = self.tree.addGroup('Capas ajenas')
        external = []
        for group in (official, user_group):
            layer = QgsVectorLayer('LineString?crs=EPSG:25830', group.name(), 'memory')
            project.addMapLayer(layer, False)
            external.append(group.addLayer(layer))
        snzi = self.analysis_dialog('caumax_raster', variants)
        rational = self.analysis_dialog('rational', variants)

        def visible_terrain():
            return [group for group in self.tree.findGroups()
                    if group.customProperty('HidroCAUMAX/terrain_owner', '') and group.isVisible()]

        def select(dialog, key):
            with patch.object(dialog, '_queue_smoothing'):
                dialog.resolution_checkboxes[key].click()
            self.assertEqual(dialog._active_resolution_key, key)
            self.assertTrue(dialog.resolution_checkboxes[key].isChecked())
            expected = f'HidroCAUMAX · MDT {key} × {key} m · Relieve'
            group = dialog._terrain_layers._group
            self.assertEqual(group.name(), expected)
            self.assertEqual(visible_terrain(), [group])
            nodes = group.findLayers()
            self.assertEqual([node.layer().name() for node in nodes],
                             [f'HidroCAUMAX · Relieve MDT {key}×{key} m',
                              f'HidroCAUMAX · Altitud MDT {key}×{key} m'])
            self.assertTrue(all(node.isVisible() for node in nodes))
            return nodes

        self.assertEqual(visible_terrain(), [])
        original_nodes = select(snzi, '25')
        original_ids = [node.layerId() for node in original_nodes]
        select(rational, '5')
        select(snzi, '2')
        select(rational, '25')
        reactivated_nodes = select(snzi, '25')
        self.assertEqual([node.layerId() for node in reactivated_nodes], original_ids)

        reactivated_nodes[0].setItemVisibilityChecked(False)
        snzi._display_analysis()
        self.assertFalse(reactivated_nodes[0].isVisible())
        self.assertTrue(reactivated_nodes[1].isVisible())

        with patch.object(snzi, '_queue_smoothing'):
            snzi.resolution_checkboxes['500'].click()
        self.assertEqual(snzi._active_resolution_key, '500')
        self.assertEqual(visible_terrain(), [])
        self.assertTrue(all(node.isVisible() for node in external))
        self.assertEqual({path: hashlib.sha256(path.read_bytes()).digest() for path in inputs}, hashes)

    def test_hidden_resolution_overlays_follow_groups_and_stay_hidden_after_canvas_changes(self):
        coarse, fine, groups = self.two_resolution_dialogs()
        canvas, project = self.fixture.canvas, self.fixture.project
        foreign = QgsRubberBand(canvas, QgsWkbTypes.LineGeometry)
        foreign.setToGeometry(QgsGeometry.fromWkt(
            'LINESTRING (500000 4699900, 500100 4700000)'), None)
        foreign.show()
        def remove_foreign():
            if not sip.isdeleted(foreign):
                canvas.scene().removeItem(foreign)
                sip.delete(foreign)
        self.addCleanup(remove_foreign)
        foreign_geometry = bytes(foreign.asGeometry().asWkb())
        layers = {key: layer.source() for key, layer in project.mapLayers().items()}
        files = {Path(source.split('|', 1)[0]) for source in layers.values()}
        files.update(Path(path) for dialog in (coarse, fine)
                     for path in (dialog.query.dem_path, dialog.query.directions_path))
        hashes = {path: hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in files if path.is_file()}
        self.assertTrue(hashes)

        # The tree switch must affect overlays immediately, before any pan.
        groups['500'].setItemVisibilityChecked(False)
        groups['25'].setItemVisibilityChecked(True)
        self.assert_preview_hidden(coarse)
        self.assert_preview_visible(fine)
        canvas.extentsChanged.emit()
        self.assert_preview_hidden(coarse)
        self.assert_preview_visible(fine)
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        self.assert_preview_hidden(coarse)
        self.assert_preview_visible(fine)

        # Selecting the other existing result reverses the drawings, without
        # recreating layers or removing a user-owned graphics item.
        groups['25'].setItemVisibilityChecked(False)
        groups['500'].setItemVisibilityChecked(True)
        self.assert_preview_hidden(fine)
        self.assert_preview_visible(coarse)
        canvas.extentsChanged.emit()
        canvas.setDestinationCrs(self.fixture.crs)
        self.assert_preview_hidden(fine)
        self.assert_preview_visible(coarse)
        self.assertEqual({key: layer.source() for key, layer in project.mapLayers().items()}, layers)
        for path, digest in hashes.items():
            self.assertTrue(path.is_file(), str(path))
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, str(path))
        self.assertFalse(sip.isdeleted(foreign))
        self.assertIs(foreign.scene(), canvas.scene())
        self.assertTrue(foreign.isVisible())
        self.assertEqual(bytes(foreign.asGeometry().asWkb()), foreign_geometry)

    def test_group_visibility_does_not_merge_contour_and_grid_controls(self):
        coarse, fine, groups = self.two_resolution_dialogs()
        groups['500'].setItemVisibilityChecked(False)
        groups['25'].setItemVisibilityChecked(True)
        fine.original_check.setChecked(False)
        fine._update_smoothing()
        self.assertTrue(groups['25'].isVisible())
        self.assertFalse(fine.original_check.isChecked())
        self.assertTrue(fine.cell_grid_check.isChecked())
        self.assertIsNone(fine._rubber)
        self.assertIsNotNone(fine._grid)
        self.assertTrue(fine._grid.isVisible())
        self.assert_preview_hidden(coarse)
        self.fixture.canvas.extentsChanged.emit()
        self.assertIsNone(fine._rubber)
        self.assertTrue(fine._grid.isVisible())
        self.assert_preview_hidden(coarse)
        fine.cell_grid_check.setChecked(False)
        self.assertIsNone(fine._grid)
        self.assertFalse(fine.original_check.isChecked())

    def test_latest_d8_group_retires_course_without_deleting_terrain_or_input_rasters(self):
        from caumax_consulta.course_layers import CourseLayers
        from caumax_consulta.drainage_layers import OWNER_PROPERTY, PIN_PROPERTY
        dialog = self.dialog
        # The old 500 m/main-course group may have been produced by a
        # previous maximum-flow calculation; the new rational D8 must replace
        # it while preserving both the displayed network and source rasters.
        dialog._course_layers = CourseLayers(self.fixture.iface)
        old = dialog._course_layers.update(dialog.analysis, dialog.query)
        old_ids = {layer.id() for layer in old.values()}
        terrain = [layer for layer in self.fixture.project.mapLayers().values()
                   if layer.customProperty('HidroCAUMAX/terrain_owner', '')]
        terrain_ids = {layer.id() for layer in terrain}
        self.assertTrue(old_ids)
        self.assertTrue(terrain_ids)
        new_dialog = self.fixture.make_dialog()
        self.assertTrue(all(self.fixture.project.mapLayer(key) is None for key in old_ids))
        self.assertFalse(any(g.customProperty('HidroCAUMAX/course_owner', '')
                             for g in self.tree.findGroups(recursive=True)))
        self.assertTrue(terrain_ids.issubset(self.fixture.project.mapLayers()))
        published = [g for g in self.tree.findGroups(recursive=True)
                     if g.customProperty(OWNER_PROPERTY, '')
                     and g.customProperty(PIN_PROPERTY, False)]
        self.assertTrue(published)
        self.assertTrue(all(self.fixture.project.mapLayer(layer.id()) is layer
                            for layer in new_dialog._drainage_layers.layers.values()
                            if layer is not None))
        self.assertTrue(self.fixture.dem.exists())
        self.assertTrue(self.fixture.directions.exists())


if __name__ == '__main__':
    unittest.main()
