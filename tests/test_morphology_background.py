"""Use real QGIS jobs without relying on third-party imagery during CI."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtTest import QTest
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsProject,
                       QgsRasterLayer, QgsRectangle)
from qgis.gui import QgsMapCanvas

from caumax_consulta import morphology_background as background
from caumax_consulta import outlet_sentinel


DAY = '2025-07-01'
OTHER_DAY = '2025-07-04'
BOUNDS = (400000., 4620000., 400800., 4620600.)
SIZE = (80, 60)


def _scene(day):
    return {'date': day, 'items': [{'time': f'{day}T10:43:35.011Z'}]}


def _fetch(product, scene, grid, mask_clouds, cancel, progress):
    rgba = np.zeros((4, grid['height'], grid['width']), dtype=np.uint8)
    rgba[:, :, grid['width'] // 2:] = np.array([43, 107, 171, 255])[:, None, None]
    return rgba


class MorphologyBackgroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.loader = background.BackgroundLoader()
        self.addCleanup(self.loader.cancel)
        self.ready, self.errors = [], []
        self.loader.ready.connect(self.ready.append)
        self.loader.failed.connect(self.errors.append)
        self.wkt = QgsCoordinateReferenceSystem('EPSG:25830').toWkt()

    def _wait(self, check):
        limit = monotonic() + 5
        while monotonic() < limit and not check():
            QTest.qWait(20)
        self.assertTrue(check(), self.errors)

    def test_sentinel_only_loads_selected_utc_day_with_partial_alpha_and_reprojects(self):
        wkt = QgsCoordinateReferenceSystem('EPSG:32630').toWkt()
        with (patch.object(outlet_sentinel.satellite_sentinel, 'search',
                           return_value=[_scene(OTHER_DAY), _scene(DAY)]) as search,
              patch.object(outlet_sentinel.satellite_sentinel, 'fetch', side_effect=_fetch) as fetch):
            self.loader.request('sentinel', BOUNDS, wkt, QSize(*SIZE), date=DAY)
            self._wait(lambda: self.ready or self.errors)
        self.assertEqual(self.errors, [])
        result, = self.ready
        self.assertEqual((result.key, result.bounds, result.date), ('sentinel', BOUNDS, DAY))
        self.assertEqual(result.attribution, outlet_sentinel.SENTINEL_ATTRIBUTION)
        self.assertEqual(result.image.size(), QSize(*SIZE))
        self.assertEqual(result.image.pixelColor(3, 10).alpha(), 0)
        self.assertEqual(result.image.pixelColor(60, 10).getRgb(), (43, 107, 171, 255))
        self.assertEqual(search.call_args.args[2:4], (DAY, DAY))
        self.assertEqual(fetch.call_args.args[1]['items'], _scene(DAY)['items'])

    def test_obsolete_date_is_discarded_and_missing_date_cannot_display_previous_scene(self):
        started, release = Event(), Event()

        def search(product, bounds, first, last, limit, cancel):
            if first == DAY:
                started.set()
                release.wait(5)
                return [_scene(DAY)]
            return []

        with (patch.object(outlet_sentinel.satellite_sentinel, 'search', side_effect=search),
              patch.object(outlet_sentinel.satellite_sentinel, 'fetch', side_effect=_fetch)):
            try:
                self.loader.request('sentinel', BOUNDS, self.wkt, SIZE, date=DAY)
                self._wait(started.is_set)
                first_task = self.loader._task
                self.loader.request('sentinel', BOUNDS, self.wkt, SIZE, date=OTHER_DAY)
                self.assertTrue(first_task.isCanceled())
            finally:
                release.set()
            self._wait(lambda: self.errors)
        self.assertEqual(self.ready, [])
        error, = self.errors
        self.assertIn(OTHER_DAY, error)

    def test_continent_scale_and_invalid_date_fail_without_download(self):
        with patch.object(outlet_sentinel.satellite_sentinel, 'search') as search:
            self.loader.request('sentinel', (0., 4200000., 800000., 5000000.), self.wkt, SIZE, date=DAY)
            self.loader.request('sentinel', BOUNDS, self.wkt, SIZE)
        search.assert_not_called()
        self.assertIn('400 km', self.errors[0])
        self.assertIn('Elige una fecha', self.errors[1])
        self.assertEqual(self.ready, [])

    def test_google_sources_only_render_the_private_figure_and_return_real_georeferencing(self):
        project = QgsProject.instance()
        canvas = QgsMapCanvas()
        self.addCleanup(canvas.deleteLater)
        canvas.resize(540, 420)
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        canvas.setRotation(19.)
        canvas.setExtent(QgsRectangle(80000., 5300000., 90000., 5310000.))
        self.app.processEvents()

        def qgis_view():
            return (canvas.extent(), canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs(),
                    set(project.mapLayers()))

        with TemporaryDirectory() as folder:
            path = str(Path(folder) / 'fixture.tif')
            raster = gdal.GetDriverByName('GTiff').Create(path, 80, 60, 1, gdal.GDT_Byte)
            raster.SetProjection(self.wkt)
            raster.SetGeoTransform((400000., 10., 0., 4620600., 0., -10.))
            raster.GetRasterBand(1).Fill(137)
            raster = None
            layer = QgsRasterLayer(path, 'Imagen de prueba')
            layer.setAttribution('Cartografía de prueba')
            view = qgis_view()
            with (patch.object(background, 'QgsRasterLayer', return_value=layer) as satellite,
                  patch.object(background, 'google_basemap', return_value=layer) as terrain):
                self.loader.request('satellite', BOUNDS, self.wkt, SIZE)
                self._wait(lambda: self.ready or self.errors)
                self.loader.request('google_relief', BOUNDS, self.wkt, SIZE)
                self._wait(lambda: len(self.ready) == 2 or self.errors)
            self.assertIn('lyrs%3Ds', satellite.call_args.args[0])
            terrain.assert_called_once_with('Google Relief', 'p')
            del satellite, terrain
            self.loader._layers.clear()
            del layer
            QTest.qWait(10)
        self.assertEqual(self.errors, [])
        self.assertEqual(qgis_view(), view)
        self.assertEqual([item.key for item in self.ready], ['satellite', 'google_relief'])
        self.assertTrue(all(item.bounds == BOUNDS and item.date is None for item in self.ready))
        self.assertTrue(all(item.image.pixelColor(40, 30).alpha() == 255 for item in self.ready))


if __name__ == '__main__':
    unittest.main()
