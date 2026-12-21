"""Replaying one P₀ assignment cannot erase later polygons or individual cells."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

import numpy as np
from caumax_consulta.crop_editor_dialog import CropEditModel
from caumax_consulta.polygon_drawing import polygon_mask


class PoPolygonTests(unittest.TestCase):
    def setUp(self):
        raw = np.arange(20., dtype=float).reshape(4, 5)
        self.grid = grid = SimpleNamespace(raw=raw, valid=raw != 0, scale=2., offset=1.,
                                            nodata=-999., kind='po', polygon_history={})
        grid.physical = lambda r, c: float(grid.raw[r, c]) * grid.scale + grid.offset
        self.model = CropEditModel(grid)
        self.a = [(0., 0.), (4., 0.), (4., 3.), (0., 3.)]
        self.b = [(2., 1.), (5., 1.), (5., 4.), (2., 4.)]

    def assign(self, points, op, value):
        mask = polygon_mask(self.grid.raw.shape, points)
        self.model.apply_operation(mask, op, value, vertices=points)
        return mask & self.grid.valid

    def raster(self):
        values = self.grid.raw * 2 + 1
        for index, value in self.model.edits.items():
            values[index] = value
        return values

    def reopen(self):
        self.grid.raw = (self.raster() - 1) / 2
        self.model = CropEditModel(self.grid)

    def test_numeric_operations_preserve_later_manual_and_polygon_overrides(self):
        self.model.setData(self.model.index(0, 1), '20,25')
        expected = self.raster()
        a = self.assign(self.a, 'add', '2,5')
        by_polygon = self.raster()
        np.testing.assert_array_equal(by_polygon[a], expected[a] + 2.5)
        b = self.assign(self.b, 'value', '11')
        self.model.setData(self.model.index(2, 3), '90')
        self.reopen()
        patches = self.model.patches
        first, second = patches.rows()
        patches.change(first, enabled=False)
        no_first = expected.copy()
        no_first[b] = 11
        no_first[2, 3] = 90
        np.testing.assert_array_equal(self.raster(), no_first)
        patches.change(first, enabled=True)
        patches.change(first, values=7.)
        patches.change(second, enabled=False)
        expected[a] = 7
        expected[2, 3] = 90
        np.testing.assert_array_equal(self.raster(), expected)
        self.reopen()
        patches = self.model.patches
        self.assertFalse(patches.rows()[1]['enabled'])
        patches.change(patches.rows()[1], enabled=True)
        expected[b] = 11
        expected[2, 3] = 90
        np.testing.assert_array_equal(self.raster(), expected)

    def test_invalid_assignments_and_untrusted_metadata_do_not_change_cells(self):
        with self.assertRaises(ValueError):
            self.assign(self.a, 'value', '-5')
        self.assertFalse(self.model.edits)
        self.assertEqual(self.grid.polygon_history, {})
        self.assign(self.b, 'value', '10')
        good = deepcopy(self.grid.polygon_history)
        for key, bad in [('cells', 'abc'), ('pixels', 10**15), ('vertices', [[0, 0]]),
                         ('after', float('nan')), ('enabled', 'False')]:
            self.grid.polygon_history = deepcopy(good)
            self.grid.polygon_history['patches'][0][key] = bad
            with self.assertRaises(ValueError):
                CropEditModel(self.grid)
