"""Native GDAL contours, polygon clipping, bounds and worker cancellation."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from caumax_consulta import contour_levels as contours
from caumax_consulta.dem_provider import _epsg, _reference


class ContourLevelsTests(unittest.TestCase):
    x, y = 334250., 4723732.

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='hc_contours_test_')
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.path = self.folder/'terrain.tif'
        self.reference = _epsg(25830)
        self.wkt = self.reference.ExportToWkt()

    def terrain(self, values=None, mask=None, *, scale=None, offset=None):
        if values is None:
            values = np.tile(np.arange(12, dtype=np.float64)*10+5, (12, 1))
        height, width = values.shape
        dataset = gdal.GetDriverByName('GTiff').Create(str(self.path), width, height, 1, gdal.GDT_Float64)
        dataset.SetProjection(self.wkt)
        dataset.SetGeoTransform((self.x, 2, 0, self.y+2*height, 0, -2))
        band = dataset.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteArray(values)
        if mask is not None:
            band.CreateMaskBand(gdal.GMF_PER_DATASET)
            band.GetMaskBand().WriteArray(mask)
        if scale is not None:
            band.SetScale(scale)
        if offset is not None:
            band.SetOffset(offset)
        band = dataset = None

    def polygon(self, *, hole=False):
        x, y = self.x, self.y
        outer = f'{x+5} {y+4},{x+21} {y+4},{x+21} {y+20},{x+5} {y+20},{x+5} {y+4}'
        inner = f'{x+11} {y+7},{x+11} {y+13},{x+17} {y+13},{x+17} {y+7},{x+11} {y+7}'
        rings = f'({outer}),({inner})' if hole else f'({outer})'
        return ogr.CreateGeometryFromWkt(f'POLYGON({rings})')

    def generate(self, polygon, interval=10., crs=None, **options):
        return contours.generate_contour_levels(
            self.path, bytes(polygon.ExportToWkb()), crs or self.wkt, interval, **options)

    def test_suggested_interval_adjusts_with_relief_and_map_scale(self):
        self.assertEqual(contours.suggest_contour_interval(200, 400), 20)
        self.assertEqual(contours.suggest_contour_interval(200, 400, 200_000), 50)
        self.assertEqual(contours.suggest_contour_interval(102, 102), 10)
        self.assertGreater(contours.suggest_contour_interval(199.9, 200.0), 0)

    def test_slope_contours_reach_active_outline_and_leave_hole_uncovered(self):
        self.terrain()
        source = self.path.read_bytes()
        polygon = self.polygon(hole=True)
        progress = []
        result = self.generate(polygon, progress=progress.append)
        self.assertTrue(_reference(result.crs_wkt).IsSame(self.reference))
        self.assertEqual(result.interval_m, 10)
        self.assertEqual(self.path.read_bytes(), source)
        self.assertEqual((progress[0], progress[-1]), (0, 100))
        self.assertEqual(progress, sorted(progress))
        features = [(value, ogr.CreateGeometryFromWkb(wkb)) for value, wkb in result.features]
        self.assertEqual(sorted(value for value, _ in features), list(range(30, 101, 10)))
        for value, line in features:
            self.assertEqual(line.GetGeometryType(), ogr.wkbMultiLineString)
            self.assertAlmostEqual(line.GetEnvelope()[0], self.x + value/5., places=4)
            self.assertAlmostEqual(line.Difference(polygon).Length(), 0.)
        affected = dict(features)[70.]
        self.assertEqual(affected.GetGeometryCount(), 2)
        self.assertAlmostEqual(affected.Length(), 10.)

    def test_nodata_mask_and_scale_are_respected(self):
        raw = np.tile(np.arange(12, dtype=np.float64)*10+5, (12, 1))
        raw[5:7, 6:8] = -9999
        mask = np.full((12, 12), 255, dtype=np.uint8)
        mask[3:5, 6:8] = 0
        self.terrain(raw, mask, scale=2., offset=10.)
        original_files = {file.name: file.read_bytes() for file in self.folder.iterdir()}
        result = self.generate(self.polygon(), 10, min_elevation_m=150, max_elevation_m=150)
        self.assertEqual(set(value for value, _ in result.features), {150.})
        midpoint = ogr.Geometry(ogr.wkbPoint)
        midpoint.AddPoint_2D(self.x+14, self.y+13)
        for _, wkb in result.features:
            line = ogr.CreateGeometryFromWkb(wkb)
            self.assertGreater(line.Distance(midpoint), 1)
            self.assertAlmostEqual(line.GetEnvelope()[0], self.x+14, places=4)
        self.assertEqual({file.name: file.read_bytes() for file in self.folder.iterdir()}, original_files)

    def test_projects_active_outline_to_dem_crs(self):
        self.terrain()
        outline = self.polygon()
        geographic = _epsg(4326)
        self.assertEqual(outline.Transform(osr.CoordinateTransformation(self.reference, geographic)), 0)
        result = self.generate(outline, min_elevation_m=60, max_elevation_m=60, crs=geographic.ExportToWkt())
        self.assertEqual(len(result.features), 1)
        self.assertAlmostEqual(ogr.CreateGeometryFromWkb(result.features[0][1]).Length(), 16.)

    def test_flat_dem_does_not_create_contours_and_limits_are_explicit(self):
        self.terrain(np.full((12, 12), 100))
        self.assertEqual(self.generate(self.polygon()).features, ())
        self.terrain()
        with self.assertRaisesRegex(ValueError, 'más de 150'):
            self.generate(self.polygon(), .1)
        with patch.object(contours, '_MAX_WINDOW_CELLS', 50):
            with self.assertRaisesRegex(ValueError, 'límite'):
                self.generate(self.polygon())
        with patch.object(contours, '_MAX_RESULT_BYTES', 50):
            with self.assertRaisesRegex(ValueError, 'demasiado extensa'):
                self.generate(self.polygon())

    def test_cancel_during_gdal_leaves_source_unchanged(self):
        self.terrain()
        source = self.path.read_bytes()
        seen = []
        with self.assertRaisesRegex(InterruptedError, 'cancelada'):
            self.generate(self.polygon(), progress=seen.append,
                          cancelled=lambda: any(progress > 40. for progress in seen))
        self.assertEqual(self.path.read_bytes(), source)
        self.assertNotIn(100, seen)

    def test_worker_returns_data_via_main_thread_callback_contract(self):
        self.terrain()
        completed = []
        task = contours.ContourTask(
            self.path, self.polygon().ExportToWkb(), self.wkt, 10.,
            lambda worker, successful: completed.append((worker, successful)),
            min_elevation_m=50, max_elevation_m=50)
        finished = task.run()
        task.finished(finished)
        self.assertEqual(completed, [(task, True)])
        self.assertIsNone(task.error)
        self.assertEqual([height for height, _ in task.result.features], [50.])
