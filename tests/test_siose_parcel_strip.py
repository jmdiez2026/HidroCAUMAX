"""SIOSE candidate filtering must preserve the exact per-cell intersections."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import ogr, osr

from caumax_consulta import internal_po as po, internal_po_mixed as mixed


GT = (725000., 25., 0., 4425000., 0., -25.)


def box(x, y, x1, y1):
    left, right = GT[0] + x * 25, GT[0] + x1 * 25
    top, bottom = GT[3] - y * 25, GT[3] - y1 * 25
    return ogr.CreateGeometryFromWkt(
        f'POLYGON (({left} {bottom},{right} {bottom},{right} {top},'
        f'{left} {top},{left} {bottom}))')


class ParcelStripTests(unittest.TestCase):
    def setUp(self):
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        self.basin = box(.25, 0, 17, 10)
        self.vector = po._vector(ref, [
            (1, box(0, 0, 7.7, 10)), (1, box(.5, 0, 1.5, 10)),  # duplicate
            (2, box(7.7, 0, 8.2, 10)), (3, box(8.2, 0, 15, 10)),
            (2, box(14.9, 0, 15, 10)),  # overlap
            (3, box(15.1, 0, 16, 10)),  # gap
            (2, box(16, 0, 17, 10))])
        self.weights = np.full((10, 17), 625.)
        self.weights[:, 0] *= .75

    def classify(self, limit, cap=256, *, buffered=False):
        labels = [None, dict(po=10.), dict(po=20.), dict(po=30.)]
        lookup = np.zeros((4, 3, 5), np.uint32)
        lookup[1:, :, 1:] = np.arange(1, 4)[:, None, None]
        lookup[2, 1, 2] = 1  # two parcels can share the class after soil lookup
        state = SimpleNamespace(strict=self.vector, observed=set(), lookup=lookup,
                                labels=labels, audit=True, missing_clc=False,
                                conflicting_clc=False)
        codes = np.zeros(self.weights.shape, np.uint32)
        diagnostics = np.zeros(self.weights.shape, np.uint8)
        soil = np.ones_like(diagnostics)
        soil[1::2] = 2
        soil[0, 3] = 0
        with patch.object(mixed, '_MIN_INDEXED_PARCELS', limit), \
                patch.object(mixed, '_MAX_TILE_ENTRIES', cap):
            mixed.mix_cells(state, GT, self.weights, self.weights > 0, soil - 1,
                            soil, codes, self.basin, lambda: False,
                            vector=self.vector if buffered else None,
                            analytical=not buffered, diagnostics=diagnostics)
        self.assertIsNone(self.vector.GetLayer(0).GetSpatialFilter())
        self.assertEqual(diagnostics[0, 14], 4)
        self.assertEqual(diagnostics[0, 15], 3)
        return (codes.tolist(), diagnostics.tolist(), labels, state.observed,
                state.missing_clc, state.conflicting_clc)

    def test_exact_fractions_codes_areas_wkb_and_diagnostics(self):
        for buffered in (False, True):
            with self.subTest(buffered=buffered):
                expected = self.classify(100, buffered=buffered)
                self.assertEqual(self.classify(0, buffered=buffered), expected)
                self.assertEqual(self.classify(0, cap=1, buffered=buffered), expected)

    def test_tiles_are_reused_and_retired_as_rows_advance(self):
        layer = self.vector.GetLayer(0)
        cache = mixed._ParcelStrip(layer, GT, lambda: False)
        list(cache.candidates(0, 0, box(0, 0, 1, 1)))
        entries = cache.tiles[0]
        self.assertTrue(entries)
        list(cache.candidates(7, 7, box(7, 7, 8, 8)))
        self.assertIs(cache.tiles[0], entries)
        list(cache.candidates(8, 16, box(16, 8, 17, 9)))
        self.assertEqual(list(cache.tiles), [2])

    def test_cancellation_during_a_tile_scan_restores_filter(self):
        stop = iter([False, True])
        with patch.object(mixed, '_MIN_INDEXED_PARCELS', 0), self.assertRaises(InterruptedError):
            mixed.mix_cells(SimpleNamespace(audit=True, strict=self.vector, observed=set(),
                                            lookup=np.ones((4, 3, 5), np.uint32)),
                            GT, self.weights, self.weights > 0,
                            np.zeros((10, 17), np.uint8), np.ones((10, 17), np.uint8),
                            np.zeros((10, 17), np.uint32), self.basin, lambda: next(stop))
        self.assertIsNone(self.vector.GetLayer(0).GetSpatialFilter())
