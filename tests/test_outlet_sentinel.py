"""Check dated Sentinel RGB, an out-of-scale view and non-reframing layer updates."""

from pathlib import Path
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsProject, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapCanvas
from qgis.PyQt.QtTest import QTest

from caumax_consulta import outlet_sentinel as sentinel
from caumax_consulta.free_basin_project_map import ProjectPickerLayers


DAY = '2024-07-15'
OTHER_DAY = '2024-07-16'


def _scene(day):
    return {'date': day, 'items': [{'time': f'{day}T10:43:35.011Z'}]}


def _fetch(product, scene, grid, mask_clouds, cancel, progress):
    rgba = np.zeros((4, grid['height'], grid['width']), dtype=np.uint8)
    rgba[:] = np.array([53, 147, 106, 255])[:, None, None]
    return rgba


class SentinelProviderTests(unittest.TestCase):
    def setUp(self):
        self.window = sentinel.SentinelWindow((400000., 4620000., 401000., 4621000.), 10)

    def test_search_interval_counts_the_end_day_and_stops_at_the_archive_start(self):
        bounds = sentinel.sentinel_search_range
        self.assertEqual(bounds('2025-07-15', 15), ('2025-07-01', '2025-07-15'))
        self.assertEqual(bounds('2025-07-15', 1), ('2025-07-15', '2025-07-15'))
        self.assertEqual(bounds('2015-06-24', 15), ('2015-06-23', '2015-06-24'))
        with self.assertRaises(ValueError):
            bounds('2025-07-15', 91)

    def test_exact_utc_dates_and_local_geotiff_with_alpha(self):
        result = _scene(DAY)
        result['items'] += [{'time': '2024-07-15T23:15:00-03:00'}]
        with (patch.object(sentinel.satellite_sentinel, 'search', return_value=[_scene(OTHER_DAY), result]) as search,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch) as fetch):
            path = sentinel.load_sentinel_background(DAY, self.window, lambda: False, lambda _: None)
        self.addCleanup(sentinel.discard_image, path)
        self.assertEqual(search.call_args.args[2:5], (DAY, DAY, 100))
        self.assertEqual(fetch.call_args.args[1]['items'], result['items'][:1])
        self.assertIs(fetch.call_args.args[3], False)
        ds = gdal.Open(str(path))
        self.assertEqual(ds.GetMetadataItem('DATE_UTC'), DAY)
        self.assertEqual(ds.GetSpatialRef().GetAuthorityCode(None), '25830')
        self.assertEqual(ds.GetGeoTransform(), (400000., 10., 0., 4621000., 0., -10.))
        self.assertEqual(ds.GetRasterBand(4).GetColorInterpretation(), gdal.GCI_AlphaBand)
        self.assertEqual(ds.ReadAsArray(0, 0, 1, 1).ravel().tolist(), [53, 147, 106, 255])
        ds = None

    def test_absence_does_not_download_another_day(self):
        with (patch.object(sentinel.satellite_sentinel, 'search', return_value=[_scene(OTHER_DAY)]),
              patch.object(sentinel.satellite_sentinel, 'fetch') as fetch,
              self.assertRaisesRegex(ValueError, 'No hay escenas.*' + DAY)):
            sentinel.load_sentinel_background(DAY, self.window, lambda: False, lambda _: None)
        fetch.assert_not_called()


class SentinelMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject.instance()
        self.canvas = QgsMapCanvas()
        self.canvas.resize(800, 600)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        self.canvas.setRotation(18.)
        self.bridge = QgsLayerTreeMapCanvasBridge(self.project.layerTreeRoot(), self.canvas)
        self.bridge.setAutoSetupOnFirstLayer(False)
        self.overlay = QgsVectorLayer('Point?crs=EPSG:25830', 'Cierre del usuario', 'memory')
        self.project.addMapLayer(self.overlay)
        self.layer_id = self.overlay.id()
        self.picker = ProjectPickerLayers(self.canvas, lambda _: None)
        self.states = []
        self.catalogs = []
        self._extent(400000)
        self.app.processEvents()

    def tearDown(self):
        self.picker.dispose()
        self.project.removeMapLayer(self.layer_id)
        self.bridge.deleteLater()
        self.canvas.deleteLater()

    def _extent(self, east, width=1000):
        src = QgsCoordinateReferenceSystem('EPSG:25830')
        dst = self.canvas.mapSettings().destinationCrs()
        transform = QgsCoordinateTransform(src, dst, self.project)
        rect = QgsRectangle(east, 4620000., east + width, 4620000. + width)
        self.canvas.setExtent(transform.transformBoundingBox(rect))

    def _view(self):
        return (QgsRectangle(self.canvas.extent()), self.canvas.rotation(),
                self.canvas.mapSettings().destinationCrs(), self.canvas.scale())

    def _choose(self, day):
        self.picker.change_background(sentinel.SENTINEL_LABEL, sentinel.SENTINEL_KEY, date=day,
                                      sentinel_status=lambda state, text: self.states.append((state, text)))

    def _choose_range(self, day=OTHER_DAY, days=15):
        self.picker.change_background(
            sentinel.SENTINEL_LABEL, sentinel.SENTINEL_KEY, date=day, sentinel_days=days,
            sentinel_catalog=lambda dates, selected: self.catalogs.append((dates, selected)),
            sentinel_status=lambda state, text: self.states.append((state, text)))

    def _wait(self, state):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and (not self.states or self.states[-1][0] != state):
            QTest.qWait(20)
        self.assertTrue(self.states)
        self.assertEqual(self.states[-1][0], state, self.states)

    def test_requires_zoom_at_peninsula_then_loads_on_zoom_without_reframing(self):
        self._extent(100000, 900000)
        view = self._view()
        with (patch.object(sentinel.satellite_sentinel, 'search', return_value=[_scene(DAY)]) as search,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch)):
            self._choose(DAY)
            self._wait('unavailable')
            self.assertIn('400 km', self.states[-1][1])
            search.assert_not_called()
            self.assertEqual(self._view(), view)
            self._extent(400000)
            view = self._view()
            self._wait('ready')
            search.assert_called_once()
        self.assertEqual(self._view(), view)
        layer = self.project.mapLayer(self.picker.basemap_id)
        self.assertEqual(layer.customProperty(sentinel.SENTINEL_DATE_PROPERTY), DAY)
        self.assertEqual(layer.crs().authid(), 'EPSG:25830')
        self.assertEqual(layer.renderer().alphaBand(), 4)
        self.assertTrue(self.project.layerTreeRoot().findLayer(self.layer_id).isVisible())

    def test_switching_dates_removes_old_image_then_reports_no_scene_without_reframing(self):
        view = self._view()
        with (patch.object(sentinel.satellite_sentinel, 'search', side_effect=[[_scene(DAY)], []]),
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch)):
            self._choose(DAY)
            self._wait('ready')
            first = self.picker.basemap_id
            old_path = Path(self.project.mapLayer(first).source())
            self.assertTrue(old_path.is_file())
            self._choose(OTHER_DAY)
            self.assertIsNone(self.project.mapLayer(first))
            self._wait('unavailable')
            self.assertIn(OTHER_DAY, self.states[-1][1])
            self.assertIsNone(self.picker.basemap_id)
            self.assertFalse(old_path.is_file())
        self.assertEqual(self._view(), view)

    def test_late_answer_from_the_previous_date_cannot_replace_the_new_background(self):
        started = Event()
        release = Event()
        self.addCleanup(release.set)

        def search(product, bounds, day, end, cloud, cancel):
            if day == DAY:
                started.set()
                release.wait(timeout=3)
            return [_scene(day)]

        view = self._view()
        with (patch.object(sentinel.satellite_sentinel, 'search', side_effect=search),
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch)):
            self._choose(DAY)
            self.assertTrue(started.wait(timeout=2))
            self._choose(OTHER_DAY)
            release.set()
            self._wait('ready')
            self.assertIn(OTHER_DAY, self.states[-1][1])
            self.assertEqual(self._view(), view)
            self.assertNotIn(('ready', f'Sentinel-2 · {DAY} (UTC)'), self.states)

    def test_native_first_layer_auto_setup_does_not_change_the_view(self):
        self.project.removeMapLayer(self.layer_id)
        self.bridge.setAutoSetupOnFirstLayer(True)
        self.app.processEvents()
        iface = SimpleNamespace(layerTreeCanvasBridge=lambda: self.bridge)
        view = self._view()
        with (patch('qgis.utils.iface', iface),
              patch.object(sentinel.satellite_sentinel, 'search', return_value=[_scene(DAY)]),
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch)):
            self._choose(DAY)
            self._wait('ready')
            self.app.processEvents()
            self.assertEqual(self._view(), view)
            self.assertTrue(self.bridge.autoSetupOnFirstLayer())
            self.picker.restore_background()
            self.app.processEvents()
            self.assertEqual(self._view(), view)

    def test_pan_uses_the_loaded_margin_and_requests_a_different_window_when_needed(self):
        with (patch.object(sentinel.satellite_sentinel, 'search', return_value=[_scene(DAY)]) as search,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch)):
            self._choose(DAY)
            self._wait('ready')
            layer = self.picker.basemap_id
            search.assert_called_once()
            self._extent(400030)
            QTest.qWait(550)
            search.assert_called_once()
            self.assertEqual(self.picker.basemap_id, layer)
            self.states.clear()
            self._extent(406000)
            view = self._view()
            self._wait('ready')
            self.assertEqual(search.call_count, 2)
            self.assertNotEqual(self.picker.basemap_id, layer)
            self.assertEqual(self._view(), view)

    def test_catalog_uses_the_visible_bbox_on_small_pan_but_reuses_loaded_image_margin(self):
        original_window = sentinel.visible_window(self.canvas, self.project)
        original_view = self._view()
        with (patch.object(sentinel.satellite_sentinel, 'search', return_value=[_scene(OTHER_DAY)]) as search,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch) as fetch):
            self._choose_range()
            self._wait('ready')
            self.assertEqual(self._view(), original_view)
            self.assertEqual(search.call_args.args[1], sentinel._grid_and_bounds(original_window)[1])
            self.assertNotEqual(search.call_args.args[1], sentinel._grid_and_bounds(original_window.padded())[1])
            self.assertEqual(search.call_args.args[2:4], ('2024-07-02', OTHER_DAY))
            layer = self.picker.basemap_id
            self.states.clear()
            self._extent(400030)
            moved_window = sentinel.visible_window(self.canvas, self.project)
            moved_view = self._view()
            self.assertTrue(original_window.padded().covers(moved_window))
            self._wait('ready')
            self.assertEqual(search.call_count, 2)
            self.assertEqual(search.call_args.args[1], sentinel._grid_and_bounds(moved_window)[1])
            fetch.assert_called_once()
            self.assertEqual(self.picker.basemap_id, layer)
            self.assertEqual(self._view(), moved_view)
        self.assertEqual(self.catalogs, [((OTHER_DAY,), OTHER_DAY)] * 2)

    def test_catalog_order_manual_selection_and_range_changes_keep_only_the_right_image(self):
        rendering, release = Event(), Event()
        self.addCleanup(release.set)

        def delayed_fetch(product, scene, grid, mask_clouds, cancel, progress):
            if scene['date'] == DAY:
                rendering.set()
                release.wait(timeout=3)
            return _fetch(product, scene, grid, mask_clouds, cancel, progress)

        view = self._view()
        days = [_scene(DAY), _scene(OTHER_DAY)]
        with (patch.object(sentinel.satellite_sentinel, 'search', side_effect=[days, days, []]) as search,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=delayed_fetch) as fetch):
            self._choose_range()
            self._wait('ready')
            self.assertEqual(self.catalogs, [((OTHER_DAY, DAY), OTHER_DAY)])
            first = self.picker.basemap_id
            first_layer = self.project.mapLayer(first)
            self.assertEqual(first_layer.customProperty(sentinel.SENTINEL_DATE_PROPERTY), OTHER_DAY)
            self.assertEqual(fetch.call_args.args[1]['date'], OTHER_DAY)

            self.states.clear()
            self.picker.select_sentinel_image(DAY)
            self.assertTrue(rendering.wait(timeout=2))
            self.assertIsNone(self.picker.basemap_id)
            self.assertIsNone(self.project.mapLayer(first))
            search.assert_called_once()
            release.set()
            self._wait('ready')
            second = self.picker.basemap_id
            second_layer = self.project.mapLayer(second)
            self.assertEqual(second_layer.customProperty(sentinel.SENTINEL_DATE_PROPERTY), DAY)
            self.assertEqual(fetch.call_count, 2)

            self.states.clear()
            self._choose_range(days=7)
            self._wait('ready')
            self.assertEqual(search.call_args.args[2:4], ('2024-07-10', OTHER_DAY))
            self.assertEqual(self.catalogs[-1], ((OTHER_DAY, DAY), DAY))
            self.assertEqual(self.picker.basemap_id, second)
            self.assertEqual(fetch.call_count, 2)

            self.states.clear()
            self._choose_range(days=6)
            self._wait('unavailable')
            self.assertEqual(self.catalogs[-1], ((), None))
            self.assertIsNone(self.picker.basemap_id)
            self.assertIsNone(self.project.mapLayer(second))
            self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self._view(), view)
        self.assertTrue(self.project.layerTreeRoot().findLayer(self.layer_id).isVisible())

    def test_late_catalog_of_superseded_date_range_is_ignored(self):
        started, release = Event(), Event()
        self.addCleanup(release.set)

        def search(product, bounds, first, last, cloud, cancel):
            if first == '2024-07-02':
                started.set()
                release.wait(timeout=3)
                return [_scene(DAY)]
            return [_scene(OTHER_DAY)]

        view = self._view()
        with (patch.object(sentinel.satellite_sentinel, 'search', side_effect=search) as catalogue,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch) as fetch):
            self._choose_range()
            self.assertTrue(started.wait(timeout=2))
            previous = self.picker._sentinel_search
            self._choose_range(days=2)
            self.assertTrue(previous.isCanceled())
            release.set()
            self._wait('ready')
            self.assertEqual(self.catalogs, [((OTHER_DAY,), OTHER_DAY)])
            self.assertEqual(catalogue.call_count, 2)
            fetch.assert_called_once()
            self.assertEqual(fetch.call_args.args[1]['date'], OTHER_DAY)
            layer = self.project.mapLayer(self.picker.basemap_id)
            self.assertEqual(layer.customProperty(sentinel.SENTINEL_DATE_PROPERTY), OTHER_DAY)
        self.assertEqual(self._view(), view)

    def test_returning_to_the_original_extent_retries_a_discarded_catalog(self):
        started, release = Event(), Event()
        self.addCleanup(release.set)

        def delayed_search(product, bounds, first, last, cloud, cancel):
            started.set()
            release.wait(timeout=3)
            return [_scene(OTHER_DAY)]

        self.picker._sentinel_timer.setInterval(5000)
        with (patch.object(sentinel.satellite_sentinel, 'search', side_effect=delayed_search) as search,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch) as fetch):
            self._choose_range()
            self.assertTrue(started.wait(timeout=2))
            self._extent(400030)
            release.set()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and self.picker._sentinel_search is not None:
                QTest.qWait(20)
            self.assertIsNone(self.picker._sentinel_search)
            self.assertEqual(self.catalogs, [])

            self._extent(400000)
            self.picker._sentinel_timer.setInterval(0)
            self._wait('ready')
            self.assertEqual(search.call_count, 2)
            self.assertEqual(search.call_args_list[0].args[1], search.call_args_list[1].args[1])
            self.assertEqual(self.catalogs, [((OTHER_DAY,), OTHER_DAY)])
            fetch.assert_called_once()
