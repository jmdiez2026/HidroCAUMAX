"""Visual terrain uses an independent, verified local or provider GeoTIFF."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import morphology_display_terrain as display


class MorphologyDisplayTerrainTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        reference = osr.SpatialReference()
        reference.ImportFromEPSG(25830)
        self.wkt = reference.ExportToWkt()
        polygon = ogr.CreateGeometryFromWkt('POLYGON ((400000 4600000,400150 4600000,'
                                           '400150 4600100,400000 4600100,400000 4600000))')
        self.analysis = SimpleNamespace(geometry_wkb=bytes(polygon.ExportToWkb()),
                                        crs_wkt=self.wkt, area_m2=15000., cell_width=25.)
        results = patch.object(display, 'results_directory', side_effect=self.folder.joinpath)
        results.start()
        self.addCleanup(results.stop)

    def raster(self, path, bounds, step, *, hole=False, provider='IGN de prueba'):
        west, south, east, north = bounds
        cols, rows = round((east-west)/step), round((north-south)/step)
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), cols, rows, 1, gdal.GDT_Float32)
        dataset.SetProjection(self.wkt)
        dataset.SetGeoTransform((west, step, 0, north, 0, -step))
        dataset.SetMetadataItem('MDT_PROVIDER', provider)
        x = west + (np.arange(cols)+.5)*step
        y = north - (np.arange(rows)+.5)*step
        values = (x[None,:]-400000) + (y[:,None]-4600000) + 600
        band = dataset.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        if hole:
            values[(y[:,None]>4600020)&(y[:,None]<4600080)&(x[None,:]>400030)&(x[None,:]<400120)] = -9999
        else:
            values[0,0] = -9999  # A void in the surrounding context is admissible.
        band.WriteArray(values)
        band = dataset = None
        return path

    def test_existing_grid_is_cropped_without_network_writes_or_analysis_changes(self):
        bounds = (399500,4599500,400750,4600750)
        coarse = self.raster(self.folder/'calculo25.tif', bounds, 25)
        detail = self.raster(self.folder/'local5.tif', bounds, 5, provider='MDT existente')
        originals = {path:path.read_bytes() for path in (coarse,detail)}
        analysis = vars(self.analysis).copy()
        with patch.object(display, 'discover_resolutions') as discover:
            result = display.prepare_display_terrain(self.analysis, 5, dem_paths=(coarse,detail))
        discover.assert_not_called()
        self.assertEqual((result.path,result.resolution,result.provider), (detail,5,'MDT existente'))
        self.assertEqual(result.terrain.extent, (399975,4599975,400175,4600125))
        self.assertEqual(result.terrain.heights.shape, (30,40))
        self.assertEqual({path:path.read_bytes() for path in originals}, originals)
        self.assertEqual(vars(self.analysis), analysis)

    def test_verified_provider_window_is_cached_and_reused(self):
        option = SimpleNamespace(available=True, resolution_m=25, provider='IGN de prueba')
        def download(source, bounds, wkt, destination, **kwargs):
            self.assertIs(source, option)
            self.assertTrue(kwargs['allow_partial'])
            return self.raster(destination, bounds, 25)

        with (patch.object(display, 'discover_resolutions',return_value=[option]) as discover,
              patch.object(display, 'download_dem',side_effect=download) as request):
            result = display.prepare_display_terrain(self.analysis, '25')
            cached = display.prepare_display_terrain(self.analysis, 25)
        discover.assert_called_once()
        self.assertEqual(discover.call_args.kwargs['resolutions'], (25,))
        request.assert_called_once()
        self.assertEqual(result.path,cached.path)
        self.assertTrue(result.path.is_file())
        self.assertEqual(result.path.parent.parent.name,'MDT_visual')
        np.testing.assert_array_equal(result.terrain.heights,cached.terrain.heights)

    def test_missing_ign_coverage_uses_mdt02_provider_and_retains_native_resolution(self):
        option = SimpleNamespace(available=True, resolution_m=2, provider='IGN de prueba')
        def download(_option,bounds,_wkt,path,**_kwargs):
            return self.raster(path,bounds,2,hole=True)

        def regional(bounds,_wkt,path,**_kwargs):
            return self.raster(path,bounds,2,provider='MDT regional de prueba')

        with (patch.object(display,'discover_resolutions',return_value=[option]),
              patch.object(display,'download_dem',side_effect=download),
              patch.object(display,'prepare_mdt2',side_effect=regional) as fallback):
            result = display.prepare_display_terrain(self.analysis,2)
        fallback.assert_called_once()
        self.assertEqual((result.resolution,result.provider),(2,'MDT regional de prueba'))
        raster = gdal.Open(str(result.path))
        self.assertEqual(raster.GetGeoTransform()[1:6:4], (2.,-2.))

    def test_one_kilometre_fringe_requests_a_full_window_once_and_reuses_it(self):
        option = SimpleNamespace(available=True, resolution_m=25, provider='IGN de prueba')
        def download(source, bounds, wkt, destination, **kwargs):
            return self.raster(destination, bounds, 25)

        with (patch.object(display, 'discover_resolutions', return_value=[option]),
              patch.object(display, 'download_dem', side_effect=download) as request):
            small = display.prepare_display_terrain(self.analysis, 25)
            original = small.path.read_bytes()
            kwargs = dict(buffer_m=1000, dem_paths=(small.path,))
            expanded = display.prepare_display_terrain(self.analysis, 25, **kwargs)
            cached = display.prepare_display_terrain(self.analysis, 25, **kwargs)
        self.assertEqual(request.call_count, 2)
        self.assertNotEqual(small.path, expanded.path)
        self.assertEqual(small.path.read_bytes(), original)
        self.assertEqual(cached.path, expanded.path)
        self.assertEqual(expanded.terrain.extent, (399000,4599000,401150,4601100))
        self.assertEqual(cached.terrain.heights.shape, (84, 86))

    def test_buffer_never_shrinks_silently_to_fit_a_download_budget(self):
        with (patch.object(display, 'MAX_DISPLAY_CELLS', 1000),
              patch.object(display, 'discover_resolutions') as discover):
            with self.assertRaisesRegex(ValueError, 'resolución visual más gruesa'):
                display.prepare_display_terrain(self.analysis, 25, buffer_m=1000)
        discover.assert_not_called()

    def test_download_size_and_cancellation_stop_before_publishing_a_raster(self):
        with (patch.object(display,'MAX_DISPLAY_CELLS',4),
              patch.object(display,'discover_resolutions') as discover):
            with self.assertRaisesRegex(ValueError,'resolución visual más gruesa'):
                display.prepare_display_terrain(self.analysis,2)
        discover.assert_not_called()

        option = SimpleNamespace(available=True, resolution_m=5, provider='IGN de prueba')
        stopped = False
        def download(_option,bounds,_wkt,path,**_kwargs):
            nonlocal stopped
            self.raster(path,bounds,5)
            stopped = True

        with (patch.object(display,'discover_resolutions',return_value=[option]),
              patch.object(display,'download_dem',side_effect=download)):
            with self.assertRaises(InterruptedError):
                display.prepare_display_terrain(self.analysis,5,cancelled=lambda:stopped)
        self.assertFalse(any(self.folder.rglob('*.tif')))
