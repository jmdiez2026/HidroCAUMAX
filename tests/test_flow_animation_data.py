"""Analytical tests of D8 playback without a QGIS project or map canvas."""
from dataclasses import replace
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import basin
from caumax_consulta.flow_animation_data import load_flow_animation
from caumax_consulta.terrain import analyze_basin


class FlowAnimationDataTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        self.crs = osr.SpatialReference()
        self.crs.ImportFromEPSG(25830)
        self.transform = (100., 10., 0., 200., 0., -10.)

    def raster(self, name, values, nodata, *, scale=None, offset=None):
        data = np.asarray(values)
        file = self.directory / name
        dataset = gdal.GetDriverByName('GTiff').Create(
            str(file), data.shape[1], data.shape[0], 1, gdal.GDT_Float32)
        dataset.SetGeoTransform(self.transform)
        dataset.SetProjection(self.crs.ExportToWkt())
        band = dataset.GetRasterBand(1)
        band.SetNoDataValue(nodata)
        if scale is not None:
            band.SetScale(scale)
        if offset is not None:
            band.SetOffset(offset)
        band.WriteArray(data)
        band = dataset = None
        return file

    def fixture(self, directions, dem, outlet, **dem_options):
        flow = self.raster('directions.tif', directions, 255)
        terrain = self.raster('dem.tif', dem, -999, **dem_options)
        row, col = outlet
        x, y = gdal.ApplyGeoTransform(self.transform, col + .5, row + .5)
        return flow, terrain, basin.delineate(flow, terrain, x, y)

    def test_all_directions_follow_orthogonal_and_diagonal_lengths(self):
        self.transform = (100., 10., 0., 200., 0., -20.)
        inputs = self.fixture(
            [[2, 4, 8], [1, 0, 16], [128, 64, 32]], np.full((3, 3), 120), (1, 1))
        model = load_flow_animation(*inputs)
        self.assertEqual(model.cell_count, 9)
        self.assertAlmostEqual(model.max_distance_m, math.hypot(10, 20))
        x, y, weights = model.frame(0)
        np.testing.assert_array_equal(x, [105, 115, 125] * 3)
        np.testing.assert_array_equal(y, [190] * 3 + [170] * 3 + [150] * 3)
        np.testing.assert_array_equal(weights, np.ones(9))
        dx, dy = model.frame_with_direction(0)[-2:]
        np.testing.assert_array_equal(dx, [10, 0, -10] * 3)
        np.testing.assert_array_equal(dy, [-20] * 3 + [0] * 3 + [20] * 3)
        x, y, weights = model.frame(10 / model.max_distance_m)
        fraction = 10 / model.max_distance_m
        np.testing.assert_allclose(x, [105 + 10 * fraction, 115, 125 - 10 * fraction] * 2)
        np.testing.assert_allclose(y, [190 - 20 * fraction, 180, 190 - 20 * fraction,
                                       150 + 20 * fraction, 160, 150 + 20 * fraction])
        self.assertEqual(len(weights), 6)
        self.assertTrue(all(not values.size for values in model.frame(1)))

    def test_inclusive_altitude_applies_only_to_origins_not_to_route(self):
        directions = np.zeros((4, 5))
        directions[0, 1:3] = [1, 4]
        directions[1, 2] = 4
        directions[2, 1:3] = [1, 1]
        terrain = np.full(directions.shape, 70)
        terrain[0, 1], terrain[2, 1] = 40, -999
        inputs = self.fixture(directions, terrain, (2, 3), scale=.5, offset=100)
        model = load_flow_animation(*inputs, max_elevation_m=120)
        self.assertEqual(model.cell_count, 1)
        self.assertEqual(model.max_distance_m, 40)
        for progress, (x, y) in ((0, (115, 195)), (.875, (130, 175)), (.375, (125, 190))):
            position = model.frame(progress)
            np.testing.assert_allclose([coordinate.item() for coordinate in position], [x, y, 1])
        with self.assertRaisesRegex(ValueError, 'No hay celdas que aporten'):
            load_flow_animation(*inputs, max_elevation_m=119.9)
        x, y, z = model.terrain
        self.assertEqual(z[0, 0], 120)
        self.assertTrue(np.isnan(z[2, 0]))
        self.assertEqual(load_flow_animation(*inputs).cell_count, 5)

    def test_equal_arrivals_merge_on_shared_downstream_edge(self):
        inputs = self.fixture(
            [[0, 4, 0], [1, 1, 0]], np.full((2, 3), 120), (1, 2))
        model = load_flow_animation(*inputs)
        values = [value.item() for value in model.frame_with_direction(.75)]
        np.testing.assert_allclose(values, [120, 185, 2, 10, 0])

    def test_concentration_counts_arrivals_when_they_reach_each_edge(self):
        directions = [[255, 4, 255], [1, 1, 0], [255, 64, 255], [255, 64, 255]]
        elevations = np.full((4, 3), 120.)
        elevations[1, 1] = elevations[3, 1] = 40.
        inputs = self.fixture(directions, elevations, (1, 2))
        full = load_flow_animation(*inputs)
        sparse = load_flow_animation(*inputs, max_particles=1)
        at_start = math.log1p(1) / math.log1p(6)
        np.testing.assert_allclose(full.frame(0, concentration=True)[2], [at_start] * 6)
        x, y, intensity, dx, dy = full.frame_with_direction(.5, concentration=True)
        branch = np.flatnonzero(y == 180.).item()
        joined = np.flatnonzero(x == 120.).item()
        np.testing.assert_allclose([x[branch], y[branch], intensity[branch], dx[branch], dy[branch]],
                                   [115., 180., math.log1p(2) / math.log1p(6), 0., 10.])
        self.assertAlmostEqual(intensity[joined], math.log1p(4) / math.log1p(6))
        for sample in (full.frame_with_direction(.5, density=.01, concentration=True),
                       sparse.frame_with_direction(.5, concentration=True)):
            self.assertAlmostEqual(sample[2].item(), intensity[branch])
        self.assertAlmostEqual(full.frame(.9, concentration=True)[2].item(),
                               math.log1p(5) / math.log1p(6))
        self.assertFalse(any(value.size for value in full.frame_with_direction(1., concentration=True)))
        selected = load_flow_animation(*inputs, max_elevation_m=40.)
        self.assertEqual(selected.cell_count, 2)
        self.assertAlmostEqual(selected.frame(.5, concentration=True)[2].item(),
                               math.log1p(1) / math.log1p(2))
        self.assertAlmostEqual(selected.frame(.9, concentration=True)[2].item(), 1.)

    def test_active_analysis_at_all_supported_resolutions_seeks_along_long_routes(self):
        width = 128
        directions = np.empty((3, width), dtype=np.uint8)
        directions[0, :], directions[1, :-1], directions[2, :] = 4, 1, 64
        directions[1, -1] = 0
        elevations = np.tile(np.arange(width, 0, -1), (3, 1))
        for resolution in (500, 25, 5):
            with self.subTest(resolution=resolution):
                west, north = 500000., 4700000.
                self.transform = (west, resolution, 0., north, 0., -resolution)
                flow = self.raster(f'directions_{resolution}.tif', directions, 255)
                dem = self.raster(f'dem_{resolution}.tif', elevations, -999)
                outlet_x = west + (width - .5) * resolution
                outlet_y = north - 1.5 * resolution
                analysis = analyze_basin(flow, dem, outlet_x, outlet_y)
                model = load_flow_animation(flow, dem, analysis)
                self.assertEqual(model.cell_count, 3 * width)
                self.assertEqual(model.max_distance_m, width * resolution)
                for passed_cells in (101.5, 65.5, 112.5):
                    x, y, weights, dx, dy = model.frame_with_direction(passed_cells / width)
                    west_origin_x = west + (passed_cells - .5) * resolution
                    index = np.flatnonzero(np.isclose(x, west_origin_x, rtol=0., atol=1e-8)).item()
                    self.assertEqual(weights[index], 2.)
                    self.assertAlmostEqual(y[index], outlet_y)
                    self.assertEqual(dx[index], resolution)
                    self.assertEqual(dy[index], 0.)
                self.assertFalse(any(values.size for values in model.frame_with_direction(1.)))

    def test_sampling_preserves_total_weight_and_longest_route(self):
        inputs = self.fixture(
            [[2, 4, 8], [1, 0, 16], [128, 64, 32]], np.full((3, 3), 120), (1, 1))
        model = load_flow_animation(*inputs, max_particles=3)
        self.assertEqual(model.cell_count, 9)
        self.assertEqual(len(model.frame(0)[0]), 3)
        self.assertEqual(model.frame(0)[2].sum(), 9)
        self.assertGreater(len(model.frame(.99)[0]), 0)
        self.assertFalse(len(model.frame(1)[0]))

    def test_farthest_particle_follows_d8_length_even_when_closer_in_a_straight_line(self):
        directions = np.full((6, 5), 255, dtype=np.uint8)
        directions[1, 2:5] = [64, 16, 0]
        directions[0, 2:5] = [1, 1, 4]
        directions[2:, 4] = 64
        model = load_flow_animation(*self.fixture(directions, np.full((6, 5), 120), (1, 4)))
        self.assertEqual(model.max_distance_m, 50.)
        # This source is only one cell from the outlet in a straight line.
        self.assertEqual(model.farthest_particle(0), (135., 185., -10., 0.))
        np.testing.assert_allclose(model.farthest_particle(.3), (125., 190., 0., 10.))
        np.testing.assert_allclose(model.farthest_particle(.9), (145., 190., 0., -10.))
        self.assertIsNone(model.farthest_particle(1))

    def test_farthest_particle_ignores_visual_cost_selection_and_sampling(self):
        directions = np.full((14, 12), 255, dtype=np.uint8)
        directions[:4, :11] = 4
        directions[4, :11], directions[4, 11] = 1, 0
        directions[5:, 11] = 64
        flow, dem, native = self.fixture(directions, np.full((14, 12), 120), (4, 11))
        analysis = analyze_basin(flow, dem, native.outlet_x, native.outlet_y)
        full = load_flow_animation(flow, dem, analysis, variable_speed=True)
        sparse = load_flow_animation(flow, dem, analysis, variable_speed=True, max_particles=1)
        self.assertEqual(full.max_distance_m, 150.)
        self.assertEqual(sparse.farthest_particle(0), (105., 195., 0., -10.))
        # With one rendered particle, the regular frame represents the
        # shorter branch which takes longer under the variable visual speed.
        self.assertEqual(tuple(values.item() for values in sparse.frame(0)[:2]), (215., 65.))
        for progress in (.15, .41, .83, .91):
            point = sparse.farthest_particle(progress)
            self.assertEqual(point, full.farthest_particle(progress))
            x, y, _, east, north = full.frame_with_direction(progress)
            edge = np.column_stack((x, y, east, north))
            self.assertTrue(np.all(np.isclose(edge, point, atol=1e-8, rtol=0.), axis=1).any())
        self.assertIsNone(sparse.farthest_particle(.95))
        self.assertGreater(sparse.frame(.95)[0].size, 0)

    def test_farthest_particle_breaks_ties_by_row_and_column_after_altitude_filter(self):
        directions = [[2, 4, 8], [1, 0, 16], [128, 64, 32]]
        altitude = [[120, 120, 40], [120, 60, 120], [40, 120, 120]]
        inputs = self.fixture(directions, altitude, (1, 1))
        self.assertEqual(load_flow_animation(*inputs).farthest_particle(0),
                         (105., 195., 10., -10.))
        self.assertEqual(load_flow_animation(*inputs, max_elevation_m=40.).farthest_particle(0),
                         (125., 195., -10., -10.))

    def test_playback_slows_hillslopes_and_speeds_the_channel_at_each_mdt_resolution(self):
        directions = np.full((4, 4), 4, dtype=np.uint8)
        directions[-1, :] = [1, 1, 1, 0]
        elevations = np.full((4, 4), 120.)
        elevations[0, 0] = 40.
        west, north = 500000., 4700000.
        for resolution in (500, 25, 5):
            with self.subTest(resolution=resolution):
                self.transform = (west, resolution, 0., north, 0., -resolution)
                flow = self.raster(f'channel_{resolution}.tif', directions, 255)
                dem = self.raster(f'slope_{resolution}.tif', elevations, -999)
                outlet_x, outlet_y = west + 3.5 * resolution, north - 3.5 * resolution
                analysis = analyze_basin(flow, dem, outlet_x, outlet_y)
                model = load_flow_animation(flow, dem, analysis, variable_speed=True)
                self.assertEqual(model.cell_count, 16)
                self.assertEqual(model.max_distance_m, 6 * resolution)
                self.assertAlmostEqual(model.channel_entry_progress, .75)
                self.assertEqual(len(model.frame(0, density=None)[0]), 16)
                x, y, _, dx, dy = model.frame_with_direction(.1)
                upper = np.flatnonzero((x == west + .5 * resolution)
                                       & (y > north - 1. * resolution)).item()
                lower = np.flatnonzero((y == outlet_y)
                                       & (np.abs(x - (west + 1.7 * resolution)) < 1e-8)).item()
                self.assertAlmostEqual(y[upper], north - .9 * resolution)
                np.testing.assert_array_equal([dx[upper], dy[upper]], [0., -resolution])
                np.testing.assert_array_equal([dx[lower], dy[lower]], [resolution, 0.])
                selected = load_flow_animation(flow, dem, analysis, variable_speed=True,
                                               max_elevation_m=40.)
                self.assertEqual(selected.cell_count, 1)
                for progress, col, row in ((.875, 2., 3.5), (.625, .5, 3.)):
                    x, y, weights = selected.frame(progress)
                    np.testing.assert_allclose(
                        [x.item(), y.item(), weights.item()],
                        [west + col * resolution, north - row * resolution, 1.],
                        rtol=0., atol=1e-8)
                self.assertFalse(selected.frame(1)[0].size)

    def test_narrow_basin_without_course_keeps_upper_route_at_hillslope_pace(self):
        width = 17
        elevations = np.full((1, width), 120.)
        elevations[0, 0] = 40.
        inputs = self.fixture([[1] * (width - 1) + [0]], elevations, (0, width - 1))
        uniform = load_flow_animation(*inputs, max_elevation_m=40.)
        variable = load_flow_animation(*inputs, max_elevation_m=40., variable_speed=True)
        self.assertEqual(variable.max_distance_m, 160.)
        self.assertAlmostEqual(uniform.frame(.5)[0].item(), 185.)
        self.assertAlmostEqual(variable.frame(.5)[0].item(), 105. + 200. / 3.)
        self.assertAlmostEqual(variable.frame(.95)[0].item(), 245.)

    def test_active_course_drives_pace_before_the_generic_accumulation_threshold(self):
        directions = [[255, 2, 4, 8], [1, 1, 0, 16], [255, 128, 64, 32]]
        elevations = np.full((3, 4), 120.)
        elevations[1, 0] = 40.
        flow, dem, native = self.fixture(directions, elevations, (1, 2))
        analysis = analyze_basin(flow, dem, native.outlet_x, native.outlet_y)
        with_course = load_flow_animation(flow, dem, analysis, max_elevation_m=40.,
                                         variable_speed=True)
        no_course = load_flow_animation(flow, dem, replace(analysis, main_course_wkb=b''),
                                       max_elevation_m=40., variable_speed=True)
        self.assertIsNone(no_course.channel_entry_progress)
        self.assertAlmostEqual(no_course.frame(.5)[0].item(), 115.)
        self.assertAlmostEqual(with_course.frame(.5)[0].item(), 105. + 20. / 3.)
        self.assertAlmostEqual(with_course.frame(.875)[0].item(), 120.)

    def test_initial_spatial_spread_and_density_with_stable_visible_routes(self):
        size = 40
        directions = np.full((size, size), 4, dtype=np.uint8)
        directions[-1, :] = 1
        directions[-1, -1] = 0
        inputs = self.fixture(directions, np.full((size, size), 120), (size - 1, size - 1))
        model = load_flow_animation(*inputs, max_particles=size, variable_speed=True)
        x, y, weights = model.frame(0, density=None)
        self.assertEqual(len(np.unique(y)), size)
        self.assertGreater(len(np.unique(x)), size // 2)
        self.assertEqual(weights.sum(), size * size)
        sparse, medium = (model.frame(0, density=density) for density in (.25, .50))
        self.assertEqual(sparse[0].size, 10)
        self.assertEqual(medium[0].size, 20)
        self.assertLess(set(zip(*sparse[:2])), set(zip(*medium[:2])))
        np.testing.assert_array_equal(model.frame(.2, density=None), model.frame(.2))
        self.assertLess(len(model.frame(.6, density=None)[0]), len(model.frame(.6)[0]))
        self.assertGreater(len(model.frame(.99, density=.01)[0]), 0)
        for invalid in (0., 1.1, math.nan):
            with self.assertRaisesRegex(ValueError, 'densidad'):
                model.frame_with_direction(.5, density=invalid)

    def test_recalculated_surface_keeps_fractional_cells_and_limits_routes(self):
        flow, dem, native = self.fixture([[1, 1, 1, 0]], [[90, 80, 70, 60]], (0, 3))
        surface = ogr.CreateGeometryFromWkt(
            'POLYGON ((106 190, 140 190, 140 200, 106 200, 106 190))')
        analysis = SimpleNamespace(
            basin=native, crs_wkt=native.crs_wkt, cell_width=10, cell_height=10,
            outlet_x=native.outlet_x, outlet_y=native.outlet_y,
            geometry_wkb=bytes(surface.ExportToWkb()),
            diagnostics={'terrain_weighting': 'exact_polygon_cell_overlap'})
        model = load_flow_animation(flow, dem, analysis)
        self.assertEqual(model.cell_count, 4)
        np.testing.assert_allclose(model.frame(0)[2], [.4, 1., 1., 1.])
        self.assertEqual(model.map_extent, (100., 190., 140., 200.))
        self.assertAlmostEqual(model.frame(0, concentration=True)[2][0],
                               math.log1p(.4) / math.log1p(3.4))
        self.assertAlmostEqual(model.frame(.9, concentration=True)[2].item(),
                               math.log1p(2.4) / math.log1p(3.4))
        self.assertAlmostEqual(load_flow_animation(flow, dem, analysis, max_particles=2).frame(0)[2].sum(), 3.4)
        filtered = load_flow_animation(flow, dem, analysis, max_elevation_m=100)
        self.assertEqual(filtered.cell_count, 3)
        np.testing.assert_allclose(filtered.frame(0)[0], [115, 125, 135])
        self.assertTrue(np.isnan(model.terrain[2][0, 0]))

    def test_terrain_sampling_preserves_native_extent_and_missing_heights(self):
        directions = np.full((55, 53), 4, dtype=np.uint8)
        directions[-1, :] = 1
        directions[-1, -1] = 0
        altitude = np.full(directions.shape, 70)
        altitude[0, 0] = -999
        inputs = self.fixture(directions, altitude, (54, 52), scale=.5, offset=100)
        x, y, z = load_flow_animation(*inputs).terrain
        self.assertEqual(z.shape, (48, 48))
        np.testing.assert_array_equal(x[[0, -1]], [105, 625])
        np.testing.assert_array_equal(y[[0, -1]], [195, -345])
        self.assertTrue(np.all(np.diff(x) > 0) and np.all(np.diff(y) < 0))
        self.assertTrue(np.isnan(z[0, 0]))
        self.assertEqual(z[-1, -1], 135)
        self.assertEqual(load_flow_animation(*inputs).map_extent, (100., -350., 630., 200.))

    def test_partial_surface_preserves_real_relief_without_valid_cell_centres(self):
        flow, dem, native = self.fixture([[1, 0]], [[120, -999]], (0, 1))
        surface = ogr.CreateGeometryFromWkt(
            'POLYGON ((100 197,112 197,115 195,118 197,120 197,120 200,100 200,100 197))')
        analysis = SimpleNamespace(
            crs_wkt=native.crs_wkt, cell_width=10, cell_height=10,
            outlet_x=native.outlet_x, outlet_y=native.outlet_y,
            geometry_wkb=bytes(surface.ExportToWkb()),
            diagnostics={'terrain_weighting': 'exact_polygon_cell_overlap'})
        model = load_flow_animation(flow, dem, analysis)
        self.assertEqual(model.cell_count, 1)
        self.assertEqual(model.terrain[2][0, 0], 120)
        self.assertTrue(np.isnan(model.terrain[2][0, 1]))
        with self.assertRaisesRegex(ValueError, 'No hay celdas que aporten'):
            load_flow_animation(flow, dem, analysis, max_elevation_m=120)

    def test_single_outlet_and_early_cancellation(self):
        inputs = self.fixture([[0]], [[120]], (0, 0))
        model = load_flow_animation(*inputs, max_elevation_m=120)
        self.assertEqual(model.cell_count, 1)
        self.assertEqual(model.max_distance_m, 0)
        self.assertEqual(model.frame(0)[0].item(), model.outlet_x)
        self.assertFalse(any(value.size for value in model.frame_with_direction(.5)))
        np.testing.assert_array_equal(model.frame_with_direction(0)[-2:], [[0], [0]])
        self.assertEqual(model.map_extent, (100., 190., 110., 200.))
        self.assertEqual(model.frame(0, concentration=True)[2].item(), 1.)
        self.assertIsNone(model.farthest_particle(0))
        self.assertIsNone(model.farthest_particle(.5))
        with self.assertRaisesRegex(ValueError, 'avance'):
            model.farthest_particle(math.nan)
        with self.assertRaises(InterruptedError):
            load_flow_animation(*inputs, cancelled=lambda: True)
        with self.assertRaisesRegex(ValueError, 'cuenca activa'):
            load_flow_animation(*inputs[:2], replace(inputs[-1], cell_count=2))

    def test_cycle_at_active_outlet_is_rejected(self):
        _, dem, native = self.fixture([[1, 0]], [[125, 120]], (0, 1))
        flow = self.raster('loop.tif', [[1, 16]], 255)
        analysis = SimpleNamespace(
            crs_wkt=native.crs_wkt, cell_width=10, cell_height=10,
            outlet_x=native.outlet_x, outlet_y=native.outlet_y,
            geometry_wkb=native.geometry_wkb,
            diagnostics={'terrain_weighting': 'exact_polygon_cell_overlap'})
        with self.assertRaisesRegex(ValueError, 'contiene un ciclo'):
            load_flow_animation(flow, dem, analysis)


if __name__ == '__main__':
    unittest.main()
