"""Paired statistics can be checked without QGIS or satellite services."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.satellite_stats import reclassify, summarize, write_csv


class SatelliteStatsTests(unittest.TestCase):
    def test_only_pixels_in_zone_with_both_indices_contribute(self):
        a = np.array([[.25, .75, .50, .1], [np.nan, 0, -9999, .8]])
        b = np.array([[.50, .25, .50, .9], [0, np.inf, .75, 1.1]])
        basin = np.array([[1, 1, 1, 0], [1, 1, 1, 1]], bool)
        basin.setflags(write=False)
        stats = summarize(a, b, basin, 400, .1)
        self.assertEqual((stats['cells'], stats['valid_cells']), (7, 3))
        self.assertAlmostEqual(stats['valid_pct'], 300 / 7)
        self.assertAlmostEqual(stats['zone_ha'], .28)
        self.assertAlmostEqual(stats['valid_ha'], .12)
        self.assertAlmostEqual(stats['mean_a'], .5)
        self.assertAlmostEqual(stats['mean_b'], 1.25 / 3)
        self.assertAlmostEqual(stats['change'], -.25 / 3)
        for key in ('gain', 'loss', 'stable'):
            self.assertAlmostEqual(stats[key + '_ha'], .04)
            self.assertAlmostEqual(stats[key + '_pct'], 100 / 3)
        request = summarize(a, b, np.ones_like(basin), 400, .1)
        self.assertEqual(request['valid_cells'], 4)
        self.assertEqual(request['gain_pct'], 50)
        self.assertGreater(request['change'], 0)

    def test_boundary_inclusive_and_dates_reversible(self):
        for dtype in (np.float32, np.float64):
            with self.subTest(dtype=dtype):
                a = np.array([[.2, .3, -.9, -1, 0]], dtype=dtype)
                b = np.array([[.3, .2, -.5, 1, -.10001]], dtype=dtype)
                zone = np.ones_like(a, bool)
                stats = summarize(a, b, zone, 100, .1)
                self.assertEqual(stats['stable_pct'], 40)
                self.assertEqual(stats['gain_pct'], 40)
                self.assertEqual(stats['loss_pct'], 20)
                reverse = summarize(b, a, zone, 100, .1)
                self.assertAlmostEqual(stats['change'], -reverse['change'])
                self.assertEqual(stats['gain_ha'], reverse['loss_ha'])
                self.assertEqual(summarize(a, b, zone, 100, 2)['stable_pct'], 100)

    def test_zero_threshold_and_tiling(self):
        a = np.zeros((257, 3), dtype=np.float32)
        b = a.copy()
        b[::128, 0] = 1e-8
        b[127, 2] = -.45
        a = np.ma.array(a, mask=False)
        a[128, 0] = np.ma.masked
        stats = summarize(a, b, np.ones_like(b, bool), 100, 0)
        self.assertEqual(stats['valid_cells'], 770)
        self.assertAlmostEqual(stats['gain_ha'], .02)
        self.assertAlmostEqual(stats['loss_ha'], .01)
        self.assertAlmostEqual(stats['stable_ha'], 7.67)
        json.dumps(stats, allow_nan=False)

    def test_interactive_reclassification_matches_fresh_run_without_mutation(self):
        a = np.array([[.2, .8, -.4], [.3, -.7, .05]], dtype=np.float32)
        b = np.array([[.3, .2, .5], [.2, np.nan, .1]], dtype=np.float32)
        zone = np.ones_like(a, bool)
        original = summarize(a, b, zone, 400, .01)
        values = (b - a)[np.isfinite(b)]
        values.setflags(write=False)
        for threshold in (.1, 0., 2., .45):
            self.assertEqual(reclassify(original, values, threshold),
                             summarize(a, b, zone, 400, threshold))
        self.assertEqual(original, summarize(a, b, zone, 400, .01))
        for invalid in (values[:-1], values[None, :], np.full(5, np.nan)):
            with self.assertRaises(ValueError):
                reclassify(original, invalid, .1)
        with self.assertRaises(ValueError):
            reclassify(original, values, -.1)

    def test_no_overlap_does_not_imply_stability(self):
        for mask in ([[1, 1]], [[0, 0]]):
            stats = summarize([[np.nan, 0]], [[0, np.nan]], mask, 100, .05)
            self.assertEqual(stats['valid_pct'], 0)
            self.assertEqual(stats['stable_ha'], 0)
            for key in ('mean_a', 'mean_b', 'change', 'gain_pct', 'stable_pct', 'loss_pct'):
                self.assertIsNone(stats[key])
            self.assertEqual(reclassify(stats, [], .15), dict(stats, threshold=.15))
            json.dumps(stats, allow_nan=False)

    def test_checks_dimensions_and_ranges(self):
        for array in (np.ones((2, 1)), np.ones((1, 1, 1)), np.array([['0']])):
            with self.assertRaises(ValueError):
                summarize(array, [[1]], [[1]], 100, .1)
        for pixel, threshold in ((0, .1), (np.inf, .1), (100, -.1), (100, 2.1), (100, np.nan)):
            with self.assertRaises(ValueError):
                summarize([[0]], [[1]], [[1]], pixel, threshold)

    def test_csv_spanish_numbers_dates_and_missing_values(self):
        stats = summarize([[.5]], [[.25]], [[1]], 100, .1)
        empty = summarize([[np.nan]], [[.25]], [[1]], 100, .1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'comparación.csv'
            write_csv(path, {'Cuenca': empty, 'Cuenca y buffer': stats}, 'NDVI', '2025-05-25', '2025-08-20')
            self.assertTrue(path.read_bytes().startswith(b'\xef\xbb\xbf'))
            with path.open(encoding='utf-8-sig', newline='') as stream:
                first, second = csv.DictReader(stream, delimiter=';')
        self.assertEqual(first['Zona'], 'Cuenca')
        self.assertEqual(first['Media A'], '')
        self.assertEqual(first['Estable (%)'], '')
        self.assertEqual(second['Índice'], 'NDVI')
        self.assertEqual((second['Fecha A'], second['Fecha B']), ('2025-05-25', '2025-08-20'))
        self.assertEqual(second['Cambio medio B − A'], '-0,250000')
        self.assertEqual(second['Descenso (ha)'], '0,010000')
