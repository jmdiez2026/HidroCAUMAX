import itertools
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import free_basin
from caumax_consulta.free_basin import build_free_basin
from caumax_consulta.outlet_errors import IncompleteD8Coverage
from caumax_consulta.supervised_outlet import ReviewSession


class FreeBasinTests(unittest.TestCase):
    x, y = 400125., 4600125.

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        self.option = SimpleNamespace(available=True, resolution_m=25.)

    @staticmethod
    def result(left, bottom, right, top, *, boundary=False):
        return SimpleNamespace(bounds=(left, bottom, right, top), boundary=boundary,
                               analysis=SimpleNamespace(diagnostics={}))

    @staticmethod
    def analyze(download, results):
        def run(*args, coverage_check, **kwargs):
            result = next(results)
            left, bottom, right, top = result.bounds
            xmin, _, _, ymax = download.call_args.args[1]
            width, height = (right-left)//25, (top-bottom)//25
            coverage_check(np.ones((int(height), int(width)), dtype=np.uint8),
                           ((left-xmin)//25, (ymax-top)//25, width, height),
                           result.boundary, (xmin, 25, 0, ymax, 0, -25))
            return result
        return run

    def test_exact_outlet_and_expansion_toward_truncated_headwaters(self):
        x, y = self.x, self.y
        clipped = self.result(x-2500, y-25, x+25, y+4975)
        full = self.result(x-2500, y-25, x+25, y+10000)
        with patch.object(free_basin, 'discover_resolutions', return_value=[self.option]) as discover, \
             patch.object(free_basin, 'download_dem', side_effect=lambda o,b,c,p,**kw:p) as download, \
             patch.object(free_basin, 'analyze_dem',
                          side_effect=self.analyze(download, iter([clipped, full, full]))) as analyze:
            self.assertIs(build_free_basin(x, y, self.cache.name), full)
            self.assertEqual(download.call_count, 3)
            self.assertEqual(discover.call_args.kwargs['resolutions'], (25.,))
            for call in analyze.call_args_list:
                self.assertEqual(call.args[1:3], (x, y))
                self.assertFalse(call.kwargs['snap_enabled'])
            first, second, third = download.call_args_list
            self.assertGreater(second.args[1][3]-first.args[1][3], first.args[1][1]-second.args[1][1])
            self.assertEqual(second.kwargs['reuse_from'], first.args[3])
            self.assertEqual(third.kwargs['reuse_from'], second.args[3])

    def test_interior_divisoria_must_survive_a_larger_d8_grid(self):
        x, y = self.x, self.y
        false_interior = self.result(x-25, y-25, x+25, y+50)
        full = self.result(x-6000, y-150, x+25, y+5500)
        with patch.object(free_basin, 'discover_resolutions', return_value=[self.option]), \
             patch.object(free_basin, 'download_dem', side_effect=lambda o,b,c,p,**kw:p) as download, \
             patch.object(free_basin, 'analyze_dem',
                          side_effect=self.analyze(download, iter([false_interior, full, full]))):
            self.assertIs(build_free_basin(x, y, self.cache.name), full)
            self.assertEqual(download.call_count, 3)

    def test_preliminary_expansion_switches_to_native_200_and_500_m_grids(self):
        from caumax_consulta.dem_hydrology import DemResult
        from caumax_consulta.terrain import Analysis

        x, y = self.x, self.y
        spans = (150000, 310000, 360000)
        windows = [tuple(coord + offset for coord, offset in zip((x,y,x,y), (-s,-s,0,0)))
                   for s in spans]
        # Keep the click inside the expansions used by this controlled test.
        windows = [(left, bottom, right + 5000, top + 5000) for left, bottom, right, top in windows]
        discovered = []
        computed = []
        complete = DemResult(Analysis(None, {}, (), {}, b'', b'', x, y), 'd8.tif', 'mdt.tif', {})

        def discover(*args, resolutions, **kwargs):
            discovered.extend(resolutions)
            return [SimpleNamespace(available=True, resolution_m=step) for step in resolutions]

        def analyze(dem, *_args, coverage_check, **_kwargs):
            step = int(dem.stem.removeprefix('mdt'))
            computed.append(step)
            origin = abs(step) * 2
            coverage_check(np.ones((1, 1), dtype=np.uint8), (2, 2, 1, 1), step < 500,
                           (x-origin, step, 0, y+origin, 0, -step))
            return complete

        with patch.object(free_basin, 'discover_resolutions', side_effect=discover), \
             patch.object(free_basin, 'download_dem', side_effect=lambda o,b,c,p,**kw:p) as download, \
             patch.object(free_basin, '_expand', side_effect=windows), \
             patch('caumax_consulta.supervised_outlet.preliminary_grid', return_value='mdt25_source.tif') as preview, \
             patch.object(free_basin, 'analyze_dem', side_effect=analyze):
            result = build_free_basin(x, y, self.cache.name, step=100, standalone=True,
                                      preview_session=ReviewSession())
        self.assertEqual(result, complete)
        self.assertEqual(discovered, [25., 200., 500.])
        self.assertEqual(computed, [100, 200, 500, 500])
        self.assertEqual([call.args[0].resolution_m for call in download.call_args_list], [200., 500., 500.])
        preview.assert_called_once()
        self.assertEqual(free_basin._preview_resolution(windows[1], 100), 500)

    def test_download_budget_counts_the_native_cells_at_100_m(self):
        self.assertEqual(free_basin._preview_resolution((0, 0, 35000, 35000), 100), 100)
        self.assertEqual(free_basin._preview_resolution((0, 0, 36000, 36000), 100), 200)
        self.assertEqual(free_basin._preview_resolution((0, 0, 210000, 210000), 200), 500)

    def test_explicit_100_and_500_m_builds_keep_the_selected_dem_and_d8_cell_size(self):
        from caumax_consulta import dem_hydrology, dem_provider
        from caumax_consulta.grid import cell_at_point

        x, y = self.x, self.y
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        wkt = crs.ExportToWkt()

        def elevations(east, north):
            east, north = (east - x) / 100, (north - y) / 100
            return 500 + 2 * east + north + (east**2 + north**2) / 100

        def download(option, bounds, wkt, destination, **_kwargs):
            step = option.resolution_m
            left, bottom, right, top = bounds
            cols, rows = round((right-left) / step), round((top-bottom) / step)
            dataset = gdal.GetDriverByName('GTiff').Create(str(destination), cols, rows, 1, gdal.GDT_Float32)
            dataset.SetProjection(wkt)
            dataset.SetGeoTransform((left, step, 0, top, 0, -step))
            east = left + (np.arange(cols) + .5) * step
            north = top - (np.arange(rows) + .5) * step
            dataset.GetRasterBand(1).WriteArray(elevations(east[None, :], north[:, None]))
            dataset = None
            return destination

        def grass_output(_engine, terrain, destination, _work, _cancelled):
            # Supply a fixed 12-cell catchment in each expanded extent. Only
            # the external GRASS process is replaced, not D8 conversion or analysis.
            dem = gdal.Open(str(terrain))
            left, step, _, top, _, _ = dem.GetGeoTransform()
            cols, rows = dem.RasterXSize, dem.RasterYSize
            cell = cell_at_point(x, y, left, top-rows*step, left+cols*step, top, cols, rows)
            row, col = cell.row, cell.col
            codes = np.zeros((rows, cols), dtype=np.uint8)
            codes[row-3:row+1, col-1] = 8  # GRASS east, towards the outlet column.
            codes[row-3:row+1, col+1] = 4  # GRASS west.
            codes[row-3:row, col] = 6      # GRASS south, towards the outlet row.
            output = gdal.GetDriverByName('GTiff').Create(str(destination), cols, rows, 1, gdal.GDT_Byte)
            output.SetProjection(dem.GetProjection())
            output.SetGeoTransform(dem.GetGeoTransform())
            output.GetRasterBand(1).WriteArray(codes)
            output = dem = None

        for requested, native in ((100., 25.), (500., 500.)):
            with self.subTest(requested=requested):
                left, top = x // requested * requested, (y // requested + 1) * requested
                xmin, xmax = left-requested, left+2*requested
                ymin, ymax = top-requested, top+3*requested
                footprint = ogr.CreateGeometryFromWkt(f'POLYGON (({xmin} {ymin}, {xmax} {ymin}, '
                    f'{xmax} {ymax}, {xmin} {ymax}, {xmin} {ymin}))')
                reference = SimpleNamespace(geometry_wkb=footprint.ExportToWkb(), crs_wkt=wkt,
                    selected_x=x, selected_y=y, cell_width=25.)
                option = SimpleNamespace(available=True, resolution_m=native)
                with (patch.object(free_basin, 'discover_resolutions', return_value=[option]) as discover,
                      patch.object(free_basin, 'download_dem', side_effect=download),
                      patch.object(dem_provider, 'download_dem', side_effect=download),
                      patch.object(free_basin, '_preview_resolution', side_effect=AssertionError),
                      patch.object(dem_hydrology, 'availability_engine', return_value={'available': True, 'kind': 'grass'}),
                      patch.object(dem_hydrology, '_run_grass', side_effect=grass_output)):
                    result = build_free_basin(x, y, self.cache.name, reference=reference,
                                             step=requested, standalone=True)
                self.assertEqual(discover.call_args.kwargs['resolutions'], (native,))
                self.assertEqual((result.cell_width, result.cell_height), (requested, requested))
                self.assertEqual((result.selected_x, result.selected_y), (x, y))
                self.assertEqual((result.outlet_x, result.outlet_y),
                                 (left + requested/2, top - requested/2))
                self.assertEqual(result.cell_count, 12)
                self.assertEqual(result.area_m2, 12 * requested**2)
                with (gdal.Open(result.dem_path) as dem, gdal.Open(result.directions_path) as d8):
                    transform = dem.GetGeoTransform()
                    self.assertEqual((transform[1], transform[5]), (requested, -requested))
                    self.assertEqual(d8.GetGeoTransform(), transform)
                    native_offsets = np.arange(native/2, requested, native)
                    east = transform[0] + native_offsets
                    north = transform[3] - native_offsets
                    mean = elevations(east[None, :], north[:, None]).mean()
                    actual = dem.GetRasterBand(1).ReadAsArray(0, 0, 1, 1)[0, 0]
                    self.assertAlmostEqual(actual, mean, delta=.0001)
                    self.assertIn('ESRI', d8.GetMetadataItem('D8_CONVENTION'))

    def test_large_verified_result_opens_review_without_downloading_a_fine_grid(self):
        session = ReviewSession()
        session.preview = SimpleNamespace(analysis=SimpleNamespace(area_m2=51e6, cell_count=5100))
        with patch.object(free_basin, 'download_dem') as download, \
                patch.object(free_basin, '_accept_preliminary', return_value=session.preview) as accept:
            self.assertIs(build_free_basin(self.x, self.y, self.cache.name, review_session=session), session.preview)
        download.assert_not_called()
        self.assertEqual(accept.call_args.args[:3], (session.preview, (self.x, self.y), session))

    def test_equal_areas_at_refinement_are_insufficient_if_the_outlines_differ(self):
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        def reference(left):
            right = left + 100
            geometry = ogr.CreateGeometryFromWkt(f'POLYGON (({left} 0,{right} 0,{right} 100,{left} 100,{left} 0))')
            return SimpleNamespace(area_m2=10000., geometry_wkb=geometry.ExportToWkb(), crs_wkt=crs.ExportToWkt())
        mask = np.ones((4, 4), dtype=np.uint8)
        grid = (400000., 25., 0., 100., 0., -25.)
        self.assertTrue(free_basin._matches_preliminary(mask, reference(400000), grid))
        self.assertFalse(free_basin._matches_preliminary(mask, reference(400075), grid))

    def test_truncated_result_never_returns_when_limit_is_reached(self):
        x, y = self.x, self.y
        clipped = self.result(x-25, y-25, x+25, y+5000, boundary=True)
        with patch.object(free_basin, 'discover_resolutions', return_value=[self.option]), \
             patch.object(free_basin, 'download_dem', side_effect=lambda o,b,c,p,**kw:p) as download, \
             patch.object(free_basin, 'analyze_dem', side_effect=self.analyze(download, itertools.repeat(clipped))), \
             patch.object(free_basin, 'MAX_RASTER_CELLS', 400000):
            with self.assertRaisesRegex(ValueError, 'truncada'):
                build_free_basin(x, y, self.cache.name)
            cells = [free_basin._cells(call.args[1], 25.) for call in download.call_args_list]
            self.assertGreater(len(cells), 1)
            self.assertEqual(cells, sorted(set(cells)))
            self.assertLessEqual(max(cells), 400000)
            self.assertGreater(max(cells), 390000)

    def test_persistent_d8_gap_is_retried_and_never_used_as_a_divide(self):
        x, y = self.x, self.y
        clipped = self.result(x-2500, y-25, x+25, y+500)
        gap = IncompleteD8Coverage('Faltan direcciones aguas arriba.', x, y+525)
        with patch.object(free_basin, 'discover_resolutions', return_value=[self.option]), \
             patch.object(free_basin, 'download_dem', side_effect=lambda o,b,c,p,**kw:p) as download:
            simulate = self.analyze(download, itertools.repeat(clipped))

            def analyze(*args, **kwargs):
                simulate(*args, **kwargs)
                self.assertTrue(kwargs['require_direction_halo'])
                raise gap

            with patch.object(free_basin, 'analyze_dem', side_effect=analyze):
                with self.assertRaisesRegex(IncompleteD8Coverage, 'Faltan direcciones'):
                    build_free_basin(x, y, self.cache.name, standalone=True)
        self.assertEqual(download.call_count, 4)

    def test_cancel_before_network(self):
        with patch.object(free_basin, 'discover_resolutions') as discover:
            with self.assertRaises(InterruptedError):
                build_free_basin(self.x, self.y, self.cache.name, cancelled=lambda: True)
            discover.assert_not_called()

    def test_unavailable_source(self):
        with patch.object(free_basin, 'discover_resolutions', return_value=[]), \
             patch.object(free_basin, 'download_dem') as download:
            with self.assertRaisesRegex(ValueError, 'MDT25'):
                build_free_basin(self.x, self.y, self.cache.name)
            download.assert_not_called()
