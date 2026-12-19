"""Integración local de la zonificación, GeoTIFF y el mapa de Satélite.

Solo se sustituye el origen de las escenas. Se utilizan geometrías, GDAL, estilos
y proyectos reales de QGIS, todos ellos independientes de la sesión del usuario.
"""
import json
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.core import (
    QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
    QgsGeometry, QgsProject, QgsRasterLayer, QgsVectorLayer,
)

from caumax_consulta import (satellite_area, satellite_gibs, satellite_output, satellite_radar,
                             satellite_rainfall, satellite_sentinel)
from caumax_consulta.boundary_layers import KIND_PROPERTY, OWNER_PROPERTY, UPDATED_PROPERTY
from caumax_consulta.project_files import read_archive, write_archive
from caumax_consulta.project_map import capture_map, restore_map


_PRODUCTS = {item['id']: item for source in (satellite_sentinel, satellite_gibs,
                                             satellite_radar, satellite_rainfall)
             for item in source.PRODUCTS}
_DAYS = ('2023-06-02', '2024-06-12')
_CRS = 'EPSG:25830'
_OWNER = 'divisoria-ensayo'
# Cuadrado de 100 m con un hueco de 20 m en el centro. Malla de 10 m.
_POLYGON = (
    'POLYGON ((350000 4661000,350100 4661000,350100 4661100,350000 4661100,350000 4661000),'
    '(350040 4661040,350040 4661060,350060 4661060,350060 4661040,350040 4661040))'
)


class SatelliteOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / 'Satélite'
        self.project = QgsProject()
        self.project.setCrs(QgsCoordinateReferenceSystem(_CRS))
        self.addCleanup(self.project.clear)
        self.layer = self.boundary()
        self.layer.setCustomProperty(OWNER_PROPERTY, _OWNER)
        self.area = satellite_area.freeze_area(self.layer, 0, self.project)
        self.grid = self.area.grid(10)
        self.mask = np.ones((10, 10), dtype=bool)
        self.mask[4:6, 4:6] = False

    def boundary(self, crs=_CRS, wkt=_POLYGON, name='Divisoria de prueba'):
        layer = QgsVectorLayer(f'Polygon?crs={crs}', name, 'memory')
        geometry = QgsGeometry.fromWkt(wkt)
        if crs != _CRS:
            transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem(_CRS),
                                               layer.crs(), self.project)
            self.assertEqual(geometry.transform(transform), 0)
        feature = QgsFeature(layer.fields())
        feature.setGeometry(geometry)
        self.assertTrue(layer.dataProvider().addFeatures([feature])[0])
        layer.updateExtents()
        return layer

    def run_download(self, *arrays, key='s2_ndvi', area=None, resolution=10,
                     cancel_at=None, days=None):
        area = area or self.area
        grid = area.grid(resolution)
        scenes = [dict(date=day, detail=f'Tesela {i}', station='ATP')
                  for i, day in enumerate(days or _DAYS[:len(arrays)])]
        self.progress = []
        self.requests = []

        def fetch(product, scene, requested_grid, mask_clouds, cancel, progress):
            self.assertEqual(product, key)
            self.assertEqual(requested_grid, grid)
            self.assertTrue(mask_clouds)
            self.assertFalse(cancel())
            image = arrays[len(self.requests)]
            self.requests.append(scene['date'])
            progress(100)
            if isinstance(image, Exception):
                raise image
            return image

        return satellite_output.download(
            SimpleNamespace(fetch=fetch), _PRODUCTS[key], scenes, area, grid, self.folder, True,
            lambda: cancel_at is not None and (self.progress or [0])[-1] >= cancel_at,
            self.progress.append)

    def geotiff(self, result, row, grid=None):
        grid = grid or self.grid
        path = result['folder'] / result['rows'][row]['file']
        ds = gdal.Open(str(path))
        self.assertIsNotNone(ds)
        self.assertEqual(ds.GetGeoTransform(), grid['gt'])
        self.assertEqual((ds.RasterXSize, ds.RasterYSize), (grid['width'], grid['height']))
        crs = QgsCoordinateReferenceSystem.fromWkt(ds.GetProjection())
        self.assertEqual(crs, QgsCoordinateReferenceSystem.fromWkt(grid['wkt']))
        self.assertEqual(ds.GetMetadataItem('HIDROCAUMAX_PRODUCT'), 'SATELLITE')
        self.assertEqual(ds.GetMetadataItem('PRODUCT_ID'), result['product']['id'])
        if ds.RasterCount == 1:
            self.assertEqual(ds.GetRasterBand(1).DataType, gdal.GDT_Float32)
            self.assertEqual(ds.GetRasterBand(1).GetNoDataValue(), -9999.)
        else:
            self.assertEqual(ds.RasterCount, 4)
            self.assertEqual([ds.GetRasterBand(i).GetColorInterpretation() for i in range(1, 5)],
                             [gdal.GCI_RedBand, gdal.GCI_GreenBand, gdal.GCI_BlueBand, gdal.GCI_AlphaBand])
        return ds.ReadAsArray(), ds.GetMetadata()

    def test_fire_download_saves_automatic_and_clips_all_auxiliaries(self):
        def features(scene, grid, cancel, progress):
            post = scene['date'] == _DAYS[1]
            progress(0); progress(100)
            return {key: np.full((grid['height'], grid['width']), value, np.float32)
                    for key, value in [('s2_nbr', .2 if post else .8),
                                       ('s2_ndvi', .2 if post else .8),
                                       ('s2_ndmi', .2 if post else .6),
                                       ('s2_mirbi', 4 if post else 2)]}
        with patch.object(satellite_sentinel, 'fetch_fire', side_effect=features):
            result = self.run_download(np.full((10,10), .8), np.full((10,10), .2), key='s2_nbr')
        self.assertEqual(self.progress, sorted(self.progress))
        self.assertTrue(result['fire']['ready'])
        auto = result['folder'] / 'revision_incendios' / 'propuesta_automatica' / 'clasificacion_automatica.tif'
        ds = gdal.Open(str(auto))
        self.assertIsNotNone(ds)
        data = ds.ReadAsArray()
        self.assertTrue((data[self.mask] == 4).all())
        self.assertTrue((data[~self.mask] == 255).all())
        aux = gdal.Open(str(result['folder'] / f'fire_s2_mirbi_{_DAYS[1]}.tif'))
        self.assertTrue((aux.ReadAsArray()[~self.mask] == -9999).all())

    def test_dnbr_standard_independent_of_a_b_order(self):
        a,b = np.full((10,10), .8), np.full((10,10), .2)
        for arrays, days in (((a,b),_DAYS),((b,a),_DAYS[::-1])):
            with patch.object(satellite_sentinel, 'fetch_fire', side_effect=ValueError('no ancillary')):
                r=self.run_download(*arrays,key='s2_nbr',days=days)
            self.assertAlmostEqual(r['stats']['change'],.6)
            self.assertEqual(r['stats']['difference_kind'],'dnbr')
            actual,tags=self.geotiff(r,2)
            np.testing.assert_allclose(actual[self.mask],.6)
            self.assertEqual(tags['DATE_BEFORE'],_DAYS[0])
            self.assertEqual(tags['DATE_AFTER'],_DAYS[1])

    def test_metric_area_hole_and_real_buffer_rasterization(self):
        self.assertEqual(self.area.boundary, _OWNER)
        self.assertAlmostEqual(self.area.basin_km2, .0096)
        self.assertEqual(self.area.basin_km2, self.area.total_km2)
        self.assertEqual(self.grid['gt'], (350000, 10, 0, 4661100, 0, -10))
        result = self.run_download(np.full((10, 10), .5))
        self.assertEqual(result['stats']['cells'], 96)
        self.assertEqual(result['stats']['valid_pct'], 100)
        self.assertFalse(result['stats']['coarse'])
        self.assertNotIn('change', result['stats'])
        data, tags = self.geotiff(result, 0)
        np.testing.assert_array_equal(data, np.where(self.mask, .5, -9999))
        self.assertEqual(tags['BUFFER_M'], '0')
        self.assertEqual(result['previews'][0].pixelColor(4, 5).alpha(), 0)

        enlarged = satellite_area.freeze_area(self.layer, 1000, self.project)
        self.assertEqual(enlarged.basin_km2, self.area.basin_km2)
        self.assertAlmostEqual(enlarged.total_km2, .01 + .4 + math.pi, delta=.006)
        self.assertEqual(enlarged.extent, (349000, 4660000, 351100, 4662100))
        result = self.run_download(np.ones((21, 21)), area=enlarged, resolution=100)
        data, tags = self.geotiff(result, 0, enlarged.grid(100))
        self.assertEqual(tags['BUFFER_M'], '1000')
        # Distancia del centro de cada celda al cuadrado. El hueco desaparece
        # al rebasar su semianchura y las cuatro esquinas quedan fuera.
        d = np.maximum(0, np.abs(np.arange(-10, 11) * 100) - 50)
        inside = np.hypot(d[:, None], d[None, :]) <= 1000
        np.testing.assert_array_equal(data, np.where(inside, 1, -9999))
        self.assertEqual(result['stats']['cells'], int(inside.sum()))

    def test_metres_after_reprojecting_degree_and_web_mercator_inputs(self):
        for crs in ('EPSG:4326', 'EPSG:3857'):
            with self.subTest(crs=crs):
                layer = self.boundary(crs)
                before = bytes(next(layer.getFeatures()).geometry().asWkb())
                area = satellite_area.freeze_area(layer, 1000, self.project)
                self.assertEqual(QgsCoordinateReferenceSystem.fromWkt(area.wkt).authid(), 'EPSG:32630')
                self.assertAlmostEqual(area.basin_km2, self.area.basin_km2, places=6)
                np.testing.assert_allclose(area.bounds,
                    satellite_area.freeze_area(self.layer, 1000, self.project).bounds, rtol=0, atol=1e-6)
                self.assertEqual(bytes(next(layer.getFeatures()).geometry().asWkb()), before)
                grid = area.grid(100)
                result = self.run_download(np.ones((grid['height'], grid['width'])),
                                           area=area, resolution=100)
                data, _ = self.geotiff(result, 0, grid)
                self.assertIn(1, data)
                self.assertIn(-9999, data)

    def test_boundaries_prioritize_visible_managed_and_respect_external_selection(self):
        other = self.boundary(name='Divisoria manual')
        ignored = self.boundary(name='Municipios')
        hidden = self.boundary()
        hidden.setCustomProperty(OWNER_PROPERTY, 'antigua')
        hidden.setCustomProperty(KIND_PROPERTY, 'suavizada')
        hidden.setCustomProperty(UPDATED_PROPERTY, 100)
        self.project.addMapLayers([self.layer, other, ignored, hidden])
        self.project.layerTreeRoot().findLayer(hidden.id()).setItemVisibilityChecked(False)
        self.assertEqual(satellite_area.boundaries(self.project, active=hidden), [self.layer, hidden, other])
        extra = next(other.getFeatures())
        geometry = extra.geometry()
        geometry.translate(300, 0)
        extra.setGeometry(geometry)
        self.assertTrue(other.dataProvider().addFeatures([extra])[0])
        self.assertAlmostEqual(satellite_area.freeze_area(other, 0, self.project).basin_km2, .0192)
        other.selectByIds([next(other.getFeatures()).id()])
        self.assertAlmostEqual(satellite_area.freeze_area(other, 0, self.project).basin_km2, .0096)

    def test_indices_use_only_common_finite_cells_and_b_minus_a(self):
        a = np.full((10, 10), .25)
        b = np.full((10, 10), .5)
        a[0, :4] = [np.nan, 1.1, -1, 1]
        b[0, :4] = [1, -1, -1.1, np.inf]
        a[1, :3] = [-1, 1, 0]
        b[1, :3] = [1, -1, 0]
        result = self.run_download(a, b)
        self.assertEqual(self.requests, list(_DAYS))
        self.assertEqual(self.progress, sorted(self.progress))
        self.assertEqual(self.progress[-1], 100)
        self.assertEqual(len(result['rows']), 3)
        common = self.mask.copy()
        common[0, :4] = False
        for i, image in enumerate((a, b)):
            data, tags = self.geotiff(result, i)
            valid = self.mask & (abs(image) <= 1)
            np.testing.assert_array_equal(data, np.where(valid, image, -9999))
            self.assertEqual(tags['DATE_UTC'], _DAYS[i])
            self.assertEqual(tags['MASK_CLOUDS'], 'True')
            self.assertAlmostEqual(result['rows'][i]['valid_pct'], 94 / 96 * 100)
        stats = result['stats']
        self.assertEqual(stats['valid_cells'], 92)
        self.assertAlmostEqual(stats['valid_pct'], 92 / 96 * 100)
        self.assertAlmostEqual(stats['mean_a'], a[common].mean())
        self.assertAlmostEqual(stats['mean_b'], b[common].mean())
        self.assertAlmostEqual(stats['change'], (b[common] - a[common]).mean())
        delta, tags = self.geotiff(result, 2)
        np.testing.assert_array_equal(delta, np.where(common, b - a, -9999))
        self.assertEqual((tags['DATE_A'], tags['DATE_B']), _DAYS)
        self.assertEqual(tags['VARIABLE'], 'B - A NDVI')
        preview = result['previews'][2]
        self.assertEqual([preview.pixelColor(x, 1).name() for x in range(3)],
                         ['#003e48', '#882816', '#faf9f2'])
        self.assertEqual(preview.pixelColor(1, 0).alpha(), 0)
        self.assertEqual(preview.pixelColor(4, 5).alpha(), 0)
        info = json.loads((result['folder'] / 'consulta.json').read_text(encoding='utf-8'))
        self.assertEqual(info['statistics'], stats)
        self.assertEqual(info['observations'], result['rows'])
        self.assertEqual(info['grid']['gt'], list(self.grid['gt']))
        self.assertTrue(info['cloud_mask'])

    def test_zones_include_only_centres_and_handle_no_valid_basin_pixels(self):
        area = satellite_area.freeze_area(self.layer, 20, self.project)
        a = np.full((14, 14), .2)
        b = np.full((14, 14), .5)
        b[2:12, 2:12][self.mask] = np.nan
        result = self.run_download(a, b, area=area)
        zones = result['stats']['zones']
        self.assertEqual(zones['Cuenca']['cells'], 96)
        self.assertEqual(zones['Cuenca']['valid_cells'], 0)
        self.assertIsNone(zones['Cuenca']['gain_pct'])
        self.assertEqual(zones['Solo buffer']['valid_cells'], zones['Cuenca y buffer']['valid_cells'])
        self.assertEqual(result['zone_values']['Cuenca'].size, 0)
        self.assertEqual(result['emphasis']['Cuenca'].pixelColor(6, 6).red(), 54)
        self.assertEqual(result['emphasis']['Cuenca'].pixelColor(5, 6).red(), 255)
        zones = self.run_download(a[2:12, 2:12], a[2:12, 2:12])['stats']['zones']
        self.assertEqual(list(zones), ['Cuenca'])
        self.assertEqual(zones['Cuenca']['stable_pct'], 100)

    def test_no_inflated_area_for_subpixel_basin(self):
        tiny = self.boundary(wkt='POLYGON ((350001 4661001,350003 4661001,350003 4661003,'
                                 '350001 4661003,350001 4661001))')
        for buffer in (0, 20):
            area = satellite_area.freeze_area(tiny, buffer, self.project)
            grid = area.grid(10)
            a = np.ones((grid['height'], grid['width']))
            result = self.run_download(a, a, area=area)
            if not buffer:
                self.assertNotIn('zones', result['stats'])
            else:
                self.assertEqual(list(result['stats']['zones']), ['Cuenca y buffer'])

    def test_disjoint_dates_have_no_fabricated_delta_or_means(self):
        a = np.full((10, 10), np.nan)
        b = a.copy()
        a[:, :5], b[:, 5:] = 0., 1.
        result = self.run_download(a, b, key='s2_ndmi')
        self.assertEqual(result['stats']['valid_cells'], 0)
        self.assertEqual(result['stats']['valid_pct'], 0.)
        self.assertTrue({'change', 'mean_a', 'mean_b'}.isdisjoint(result['stats']))
        self.assertEqual(len(result['rows']), 2)
        self.assertEqual(len(result['previews']), 2)
        self.assertEqual(result['previews'][0].pixelColor(1, 1).name(), '#f2eed2')
        self.assertEqual(len(list(result['folder'].glob('*.tif'))), 2)

    def test_h40b_per_date_excludes_buffer_and_hole_even_if_coverage_differs(self):
        area = satellite_area.freeze_area(self.layer, 20, self.project)
        a = np.full((14, 14), 200.)
        a[2:12, 2:12][self.mask] = np.nan
        b = a / 2  # A large negative change outside the watershed must be ignored.
        a[2, 2:7] = [0, 2, 4, 12, 201]
        b[2, 2:7] = [6, 0, np.nan, -1, 9]
        result = self.run_download(a, b, key='h40b', area=area)
        self.assertEqual(result['grid'], area.grid(10))
        first, second = [r['basin'] for r in result['rows'][:2]]
        self.assertEqual((first['cells'], first['valid_cells'], second['valid_cells']), (96, 4, 3))
        self.assertEqual((first['min'], first['mean'], first['max']), (0., 4.5, 12.))
        self.assertEqual((second['min'], second['mean'], second['max']), (0., 5., 9.))
        self.assertEqual(first['unit'], 'mm/h')
        stats = result['stats']
        self.assertEqual((stats['mean_a'], stats['min_b'], stats['peak_b']), (4.5, 0., 9.))
        self.assertEqual((stats['cells'], stats['valid_cells'], stats['change']), (96, 2, 2.))
        self.assertEqual((stats['min_change'], stats['max_change']), (-2., 6.))
        report = json.loads((result['folder'] / 'consulta.json').read_text(encoding='utf-8'))
        self.assertEqual(report['observations'], result['rows'])
        self.assertEqual(report['statistics'], stats)

    def test_h40b_disjoint_basin_coverage_keeps_buffer_difference_map(self):
        area = satellite_area.freeze_area(self.layer, 20, self.project)
        a = np.full((14, 14), 10.)
        a[2:12, 2:12] = np.nan
        b = a * 2
        a[2, 2], b[2, 3] = 0., 3.
        result = self.run_download(a, b, key='h40b', area=area)
        stats = result['stats']
        self.assertEqual((stats['valid_cells'], stats['mean_a'], stats['mean_b']), (0, 0., 3.))
        self.assertTrue({'change', 'min_change', 'max_change'}.isdisjoint(stats))
        delta, _ = self.geotiff(result, 2, result['grid'])
        self.assertEqual((delta[2, 1], delta[2, 2], delta[2, 3]), (10., -9999., -9999.))
        pair = self.run_download(a[2:12, 2:12], b[2:12, 2:12], key='h40b')
        self.assertEqual(pair['stats'], stats)
        self.assertEqual(len(pair['rows']), 2)
        a[2, 2] = np.nan
        result = self.run_download(a, key='h40b', area=area)
        self.assertNotIn('mean_a', result['stats'])
        self.assertIsNone(result['rows'][0]['basin']['mean'])
        self.assertEqual(result['rows'][0]['basin']['valid_pct'], 0.)

    def test_coarse_weather_sampling_only_uses_pixels_touching_the_basin(self):
        tiny = self.boundary(wkt='POLYGON ((350001 4661001,350003 4661001,350003 4661003,'
                                 '350001 4661003,350001 4661001))')
        area = satellite_area.freeze_area(tiny, 20, self.project)
        data = np.full((5, 5), 99.)
        data[2, 2] = 1.
        result = self.run_download(data, key='h40b', area=area)
        self.assertTrue(result['stats']['coarse'])
        basin = result['rows'][0]['basin']
        self.assertEqual((basin['cells'], basin['mean'], basin['min'], basin['max']), (1, 1., 1., 1.))

    def test_radar_basin_statistics_use_published_classes_only(self):
        area = satellite_area.freeze_area(self.layer, 20, self.project)
        rgba = np.empty((4, 14, 14), dtype=np.uint8)
        rgba[:] = np.array([255, 0, 255, 255])[:, None, None]  # buffer and hole, ≥ 256 mm
        rgba[:, 2:12, 2:12][:, self.mask] = np.array([*satellite_radar.QUIET, 100])[:, None]
        rgba[:, 2, 2:4] = np.array([0, 30, 255, 255])[:, None]  # 0.5–1 mm
        rgba[:, 2, 4] = [0, 135, 255, 255]  # 2–4 mm
        result = self.run_download(rgba, key='aemet_rn1', area=area)
        basin = result['rows'][0]['basin']
        self.assertEqual((basin['cells'], basin['covered_cells'], basin['valid_cells']), (96, 96, 3))
        self.assertEqual(basin['unit'], 'mm')
        self.assertEqual(basin['intervals'], {'min': [.5, 1], 'mean': [1, 2], 'max': [2, 4]})
        self.assertIsNone(basin['mean'])
        self.assertNotIn('mean_a', result['stats'])

    def test_rgba_preserves_partial_alpha_and_transparent_holes_in_qgis(self):
        a = np.empty((4, 10, 10), dtype=np.uint8)
        a[:] = np.array([12, 36, 78, 255])[:, None, None]
        b = a.copy()
        a[3, 0, 1] = 128
        a[3, 1, 1] = b[3, 2, 1] = 0
        result = self.run_download(a, b, key='gibs_lst_day')
        self.assertEqual(len(result['rows']), 2)
        self.assertEqual(result['stats']['valid_cells'], 94)
        self.assertNotIn('change', result['stats'])
        for i, image in enumerate((a, b)):
            expected = image.copy()
            expected[:, ~self.mask | (image[3] == 0)] = 0
            data, tags = self.geotiff(result, i)
            np.testing.assert_array_equal(data, expected)
            self.assertEqual(tags['MASK_CLOUDS'], 'False')
            self.assertAlmostEqual(result['rows'][i]['valid_pct'], 95 / 96 * 100)
            preview = result['previews'][i]
            for x, y in ((1, 0), (1, 1), (1, 2), (5, 5)):
                self.assertEqual(preview.pixelColor(x, y).getRgb(), tuple(expected[:, y, x]))
        info = json.loads((result['folder'] / 'consulta.json').read_text(encoding='utf-8'))
        self.assertIsNone(info['cloud_mask'])
        group = satellite_output.publish(result, self.project)
        self.assertEqual([n.isVisible() for n in group.findLayers()], [True, False])
        for node in group.findLayers():
            self.assertEqual(node.layer().renderer().alphaBand(), 4)
            self.assertEqual(node.layer().crs().authid(), _CRS)

    def check_palette(self, group):
        self.assertFalse(group.isExpanded())
        self.assertEqual(group.customProperty(satellite_area.SATELLITE_OWNER), _OWNER)
        self.assertEqual([n.isVisible() for n in group.findLayers()], [True, False, False])
        for i, node in enumerate(group.findLayers()):
            layer = node.layer()
            self.assertTrue(layer.isValid())
            self.assertEqual(layer.customProperty(satellite_area.SATELLITE_OWNER), _OWNER)
            self.assertEqual(layer.crs().authid(), _CRS)
            self.assertEqual((layer.width(), layer.height()), (10, 10))
            self.assertEqual(layer.extent(), self.layer.extent())
            ramp = satellite_output.WATER if i < 2 else satellite_output.DELTA
            renderer = layer.renderer()
            items = renderer.shader().rasterShaderFunction().colorRampItemList()
            self.assertEqual(tuple((item.value, item.color.name()) for item in items), ramp)
            self.assertEqual(renderer.classificationMin(), ramp[0][0])
            self.assertEqual(renderer.classificationMax(), ramp[-1][0])

    def test_published_palette_and_basin_survive_portable_project(self):
        a = np.full((10, 10), .5)
        result = self.run_download(a, a - .25, key='s2_ndmi')
        self.check_palette(satellite_output.publish(result, self.project))
        # Mismo nombre, otra divisoria. Solo debe guardarse la propia.
        satellite_output.publish(dict(result, boundary='otra'), self.project)
        self.assertEqual(len(self.project.mapLayers()), 6)
        dialog = SimpleNamespace(_boundary_layers=SimpleNamespace(_result_keys={_OWNER}))
        snapshot = capture_map(self.project, self.root / 'stage', dialog)
        self.assertEqual(len(snapshot['layers']), 3)
        self.assertEqual(len(snapshot['groups']), 1)
        target = self.root / 'mapa.hidrocuenca'
        write_archive(target, dict(session={}, panels={}, settings={}, tab=-1, map=snapshot))
        self.project.clear()
        self.folder.rename(self.root / 'desconectado')
        folder = self.root / 'restored'
        payload = read_archive(target, folder)
        loaded = restore_map(self.project, payload['map'], folder=folder)
        self.assertEqual(len(loaded), 3)
        self.check_palette(self.project.layerTreeRoot().children()[0])
        for layer, value in zip(loaded, (.5, .25, -.25)):
            self.assertTrue(Path(layer.source()).is_relative_to(folder))
            data = gdal.Open(layer.source()).ReadAsArray()
            np.testing.assert_array_equal(data, np.where(self.mask, value, -9999))

    def test_replacing_product_keeps_other_products_user_layers_and_exports(self):
        image = np.full((10, 10), .5)
        old = self.run_download(image, image - .2)
        group = satellite_output.publish(old, self.project)
        group.setName('Vegetación en primavera')
        old_ids = {node.layerId() for node in group.findLayers()}
        rasters = [old['folder'] / row['file'] for row in old['rows']]
        auxiliaries = [Path(str(rasters[0]) + ext) for ext in ('.aux.xml', '.ovr', '.msk')]
        for path in auxiliaries:
            path.write_bytes(b'<PAMDataset/>' if path.suffix == '.xml' else b'')
        # Los datos del usuario pueden estar tanto en la carpeta como en el grupo.
        export = old['folder'] / 'estadisticas.csv'
        export.write_bytes(b'zona,ha\nCuenca,0.96\n')
        user_layer = self.boundary(name='Parcelas')
        user_id = user_layer.id()
        self.project.addMapLayer(user_layer, False)
        group.addLayer(user_layer)
        other = self.run_download(image, key='s2_ndmi')
        other_group = satellite_output.publish(other, self.project)
        other_ids = {node.layerId() for node in other_group.findLayers()}
        preserved = {path: path.read_bytes() for path in [export, *other['folder'].iterdir()]
                     if path.is_file()}

        # El producto sigue siendo NDVI aunque cambien divisoria, fecha, buffer y resolución.
        different = self.boundary()
        different.setCustomProperty(OWNER_PROPERTY, 'otra')
        area = satellite_area.freeze_area(different, 20, self.project)
        new = self.run_download(np.full((7, 7), .7), area=area, resolution=20, days=['2025-08-03'])
        latest = satellite_output.publish(new, self.project)
        root = self.project.layerTreeRoot()
        groups = [g for g in root.findGroups() if g.customProperty(satellite_area.SATELLITE_OWNER)]
        self.assertCountEqual(groups, [other_group, latest])
        self.assertEqual(latest.customProperty(satellite_area.SATELLITE_OWNER), 'otra')
        self.assertEqual([Path(n.layer().source()) for n in latest.findLayers()],
                         [new['folder'] / new['rows'][0]['file']])
        self.assertTrue((new['folder'] / 'consulta.json').is_file())
        self.assertFalse(old_ids.intersection(self.project.mapLayers()))
        self.assertEqual(set(self.project.mapLayers()), other_ids | {user_id, latest.findLayers()[0].layerId()})
        self.assertEqual(root.findLayer(user_id).layer(), user_layer)
        for path in [*rasters, *auxiliaries, old['folder'] / 'consulta.json']:
            self.assertFalse(path.exists(), path)
        for path, content in preserved.items():
            self.assertEqual(path.read_bytes(), content, path)

    def test_replacing_legacy_owner_only_group_uses_the_geotiff_product(self):
        image = np.full((10, 10), .5)
        old = self.run_download(image, image - .1, key='s2_ndmi')
        root = self.project.layerTreeRoot()
        # Reproducir la versión antigua sin utilizar el publicador actualizado.
        legacy = root.addGroup('HidroCAUMAX · Satélite · ' + old['product']['label'] + ' · ' + ' / '.join(_DAYS))
        legacy.setCustomProperty(satellite_area.SATELLITE_OWNER, _OWNER)
        for row in old['rows']:
            layer = QgsRasterLayer(str(old['folder'] / row['file']), row['label'], 'gdal')
            self.assertTrue(layer.isValid())
            layer.setCustomProperty(satellite_area.SATELLITE_OWNER, _OWNER)
            self.project.addMapLayer(layer, False)
            legacy.addLayer(layer)
        new = self.run_download(image, image + .1, key='s2_ndmi')
        latest = satellite_output.publish(new, self.project)
        self.assertEqual(root.findGroups(), [latest])
        self.assertEqual({Path(layer.source()) for layer in self.project.mapLayers().values()},
                         {new['folder'] / row['file'] for row in new['rows']})
        self.assertFalse((old['folder'] / 'consulta.json').exists())
        for row in old['rows']:
            self.assertFalse((old['folder'] / row['file']).exists())
        self.check_palette(latest)

    def test_failed_registration_of_second_layer_keeps_the_previous_product_intact(self):
        image = np.full((10, 10), .4)
        old = self.run_download(image, image - .1)
        group = satellite_output.publish(old, self.project)
        old_ids = [node.layerId() for node in group.findLayers()]
        before = {p: p.read_bytes() for p in old['folder'].iterdir() if p.is_file()}
        new = self.run_download(image, image + .1)
        register = self.project.addMapLayer
        attempted = []

        def fail_second(layer, *args, **kwargs):
            attempted.append(layer.id())
            if len(attempted) == 2:
                return None
            return register(layer, *args, **kwargs)

        with patch.object(self.project, 'addMapLayer', new=fail_second):
            with self.assertRaises(ValueError):
                satellite_output.publish(new, self.project)
        self.assertEqual(len(attempted), 2)
        self.assertEqual(self.project.layerTreeRoot().findGroups(), [group])
        self.assertEqual(set(self.project.mapLayers()), set(old_ids))
        self.assertEqual([node.layerId() for node in group.findLayers()], old_ids)
        self.assertTrue(all(node.layer().isValid() for node in group.findLayers()))
        self.assertEqual(before, {p: p.read_bytes() for p in old['folder'].iterdir() if p.is_file()})

    def test_abort_or_bad_second_image_leaves_only_previous_observation(self):
        a = np.ones((10, 10))
        previous = self.run_download(a)
        before = {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        for when in (0, 45, 90, 92):
            with self.subTest(progress=when):
                with self.assertRaises(InterruptedError):
                    self.run_download(a, a, cancel_at=when)
                self.assertEqual(list(self.folder.iterdir()), [previous['folder']])
        for image, error in ((OSError('sin red'), OSError), (np.full_like(a, np.nan), ValueError),
                             (a[:-1], ValueError)):
            with self.assertRaises(error):
                self.run_download(a, image)
            self.assertEqual(list(self.folder.iterdir()), [previous['folder']])
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()})

    def test_bad_second_file_leaves_no_partial_group_or_layer(self):
        a = np.ones((10, 10))
        result = self.run_download(a, a)
        result['rows'][1]['file'] = 'ausente.tif'
        with self.assertRaisesRegex(ValueError, 'ausente'):
            satellite_output.publish(result, self.project)
        self.assertFalse(self.project.mapLayers())
        self.assertFalse(self.project.layerTreeRoot().children())

    def test_tiny_basin_marks_coarse_fallback_and_validates_inputs(self):
        tiny = self.boundary(wkt='POLYGON ((350001 4661001,350003 4661001,350003 4661003,'
                                 '350001 4661003,350001 4661001))')
        area = satellite_area.freeze_area(tiny, 0, self.project)
        result = self.run_download(np.array([[.25]]), area=area)
        self.assertTrue(result['stats']['coarse'])
        self.assertEqual(result['stats']['cells'], 1)
        self.assertEqual(result['stats']['mean_a'], .25)
        for width in (-1, 50001):
            with self.assertRaises(ValueError):
                satellite_area.freeze_area(tiny, width, self.project)
        for resolution in (0, float('nan'), .001):
            with self.assertRaises(ValueError):
                self.area.grid(resolution)
        with self.assertRaises(ValueError):
            self.run_download(None, None, days=(_DAYS[0], _DAYS[0]))
        self.assertFalse(self.requests)
