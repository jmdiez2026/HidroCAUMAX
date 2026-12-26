"""Sentinel-2 dates follow the visible Cuenca delineado morphology map."""
from dataclasses import replace
from datetime import date
from threading import Event
import unittest
from unittest.mock import patch

import numpy as np
from qgis.PyQt.QtCore import QDate
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsRectangle

from caumax_consulta import outlet_sentinel as sentinel
import test_morphology_link as fixture


ANCHOR, EARLIER, LATER = '2024-07-15', '2024-07-14', '2024-07-18'


def _scene(day):
    return {'date': day, 'items': [{'time': f'{day}T10:43:35.011Z'}]}


def _fetch(product, scene, grid, mask_clouds, cancel, progress):
    rgba = np.empty((4, grid['height'], grid['width']), dtype=np.uint8)
    rgba[:] = np.array([43, 107, 171, 255])[:, None, None]
    return rgba


class SentinelRangeTests(unittest.TestCase):
    def test_inclusive_asymmetric_days_are_clamped_to_the_archive_and_utc_today(self):
        bounds = sentinel.sentinel_surrounding_range
        today = date(2024, 7, 20)
        self.assertEqual(bounds(ANCHOR, 15, 3, today=today), ('2024-06-30', LATER))
        self.assertEqual(bounds('2015-06-24', 3, 0, today=today), ('2015-06-23', '2015-06-24'))
        self.assertEqual(bounds(LATER, 0, 5, today=today), (LATER, '2024-07-20'))
        self.assertEqual(bounds(ANCHOR, 0, 0, today=today), (ANCHOR, ANCHOR))
        with self.assertRaises(ValueError):
            bounds(ANCHOR, 45, 45, today=today)
        self.assertEqual(sentinel.sentinel_search_range(ANCHOR, 15), ('2024-07-01', ANCHOR))


class MorphologySentinelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.MorphologyLinkTests.setUpClass()

    def setUp(self):
        self.viewer = fixture.MorphologyLinkTests()
        self.addCleanup(self.viewer.doCleanups)
        self.viewer.setUp()

    def free_viewer(self):
        f = self.viewer.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        dialog = self.viewer.open_viewer(f.make_dialog())
        self.addCleanup(dialog.close)
        return dialog

    def wait(self, condition, message):
        for _ in range(250):
            if condition():
                return
            QTest.qWait(20)
        self.fail(message())

    def test_catalogue_uses_current_dates_and_view_and_preserves_choice_without_reframing(self):
        dialog = self.free_viewer()
        row = dialog.sentinel_search
        self.assertEqual((row.before.value(), row.after.value()), (15, 0))
        self.assertFalse(row.isVisible())
        dialog.sentinel_date.setDate(QDate(2024, 7, 15))
        extent = QgsRectangle(dialog.basin.iface.mapCanvas().extent())
        returned = [_scene(day) for day in (EARLIER, LATER, ANCHOR)]
        def loaded(day):
            return dialog.map.photo is not None and dialog.map.photo.date == day
        with (patch.object(sentinel.satellite_sentinel, 'search', return_value=returned) as search,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch) as fetch):
            dialog.background.setCurrentIndex(dialog.background.findData('sentinel'))
            self.wait(lambda: loaded(ANCHOR), lambda: row.notice.text() + '\n' + dialog.map.message)
            self.assertTrue(row.isVisible())
            self.assertEqual(search.call_args.args[2:4], ('2024-06-30', ANCHOR))
            self.assertEqual([row.images.itemData(i) for i in range(row.images.count())], [ANCHOR, EARLIER])
            self.assertEqual(fetch.call_count, 1)

            row.images.setCurrentIndex(row.images.findData(EARLIER))
            self.wait(lambda: loaded(EARLIER), lambda: dialog.map.message)
            search.assert_called_once()
            row.after.setValue(3)
            self.wait(lambda: row.images.count() == 3 and row.images.isEnabled(), row.notice.text)
            self.assertEqual(row.date, EARLIER)
            self.assertEqual([row.images.itemData(i) for i in range(row.images.count())], [LATER, ANCHOR, EARLIER])
            self.assertEqual(search.call_args.args[2:4], ('2024-06-30', LATER))
            self.assertEqual(fetch.call_count, 2)

            previous_bounds = search.call_args.args[1]
            dialog.map.zoom_by(2)
            self.wait(lambda: search.call_count == 3 and row.images.isEnabled(), row.notice.text)
            self.assertNotEqual(search.call_args.args[1], previous_bounds)
            self.assertEqual(row.date, EARLIER)
            self.assertEqual(dialog.basin.iface.mapCanvas().extent(), extent)
            dialog.background.setCurrentIndex(dialog.background.findData('plain'))
            self.assertFalse(row.isVisible())
            self.assertIsNone(dialog.map.photo)

    def test_changing_days_cancels_the_old_catalogue_before_applying_a_new_image(self):
        dialog = self.free_viewer()
        row = dialog.sentinel_search
        dialog.sentinel_date.setDate(QDate(2024, 7, 15))
        started, release = Event(), Event()
        self.addCleanup(release.set)

        def delayed_search(product, bounds, first, last, cloud, cancel):
            if last == ANCHOR:
                started.set()
                release.wait(timeout=3)
                return [_scene(ANCHOR)]
            return [_scene(LATER)]

        with (patch.object(sentinel.satellite_sentinel, 'search', side_effect=delayed_search) as search,
              patch.object(sentinel.satellite_sentinel, 'fetch', side_effect=_fetch) as fetch):
            dialog.background.setCurrentIndex(dialog.background.findData('sentinel'))
            self.wait(started.is_set, row.notice.text)
            previous = row._task
            row.after.setValue(3)
            self.assertTrue(previous.isCanceled())
            release.set()
            self.wait(lambda: dialog.map.photo is not None, lambda: dialog.map.message)
            self.assertEqual((row.date, dialog.map.photo.date), (LATER, LATER))
            self.assertEqual(search.call_count, 2)
            fetch.assert_called_once()

    def test_3d_search_footprint_changes_with_zoom(self):
        dialog = self.free_viewer()
        self.viewer.show_map(dialog, '3d', 'basin')
        dialog.map.grab()
        complete, _ = dialog.map.sentinel_visible_view()
        dialog.map.zoom_by(6)
        dialog.map.grab()
        visible, _ = dialog.map.sentinel_visible_view()
        area = lambda bounds: (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])
        self.assertLess(area(visible), area(complete))

    def test_native_analyses_keep_the_single_date(self):
        for basin in self.viewer.dialogs:
            with self.subTest(source=basin.query.source_kind):
                dialog = self.viewer.open_viewer(basin)
                self.assertIsNone(dialog.sentinel_search)
                with patch('caumax_consulta.morphology_background.BackgroundLoader.request'):
                    dialog.background.setCurrentIndex(dialog.background.findData('sentinel'))
                    self.assertTrue(dialog.sentinel_date.isVisible())
                    dialog.sentinel_date.setDate(QDate(2024, 7, 15))
                    self.assertEqual(dialog.background_date, ANCHOR)
                    dialog.close()
