"""Coarse DEM cells must retain the areas and boundaries of all CLC uses."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

import test_internal_po as raster_fixtures
from caumax_consulta import internal_po
from caumax_consulta.basin_hydrology import basin_fingerprint, basin_raster_mean
from caumax_consulta.crop_edit import CropEditTask, read_edit_grid
from caumax_consulta.internal_po_hover import open_classes
from caumax_consulta.po_reference_breakdown import reference_breakdown


class MixedPoTests(unittest.TestCase):
    def setUp(self):
        case = self.case = raster_fixtures.InternalPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.configure(500, boundary=(2, 2, 3, 3))
        # A strip 135 m wide beside a 365 m strip. Only the latter contains
        # the cell centre. Both are subtypes of the same three-digit code.
        case.uses = case.clc(('32311', (2, 2, 2.27, 3)), ('32312', (2.27, 2, 3, 3)))

    def assert_parts(self, result, expected):
        """Expected rows are (SNCZI code, Po in mm, area in square metres)."""
        area = self.case.analysis.area_m2
        self.assertAlmostEqual(sum(m2 for _, _, m2 in expected), area)
        self.assertEqual(len(result['rows']), len(expected))
        for row, (code, po, m2) in zip(result['rows'], sorted(expected)):
            self.assertEqual((row['group'], row['code'], row['po']), ('C', code, po))
            self.assertAlmostEqual(row['area_km2'] * 1e6, m2)
            self.assertAlmostEqual(row['percent'], 100 * m2 / area)
        stats = result['stats']
        self.assertEqual(stats['status'], 'ok')
        self.assertAlmostEqual(stats['valid_area_m2'], area)
        self.assertAlmostEqual(stats['mean_mm'], sum(po * m2 for _, po, m2 in expected) / area)

    def test_two_subtypes_survive_reopening_with_their_exact_geometry(self):
        case = self.case
        result = case.compute()
        self.assert_parts(result, [('32311', 22, 67500), ('32312', 14, 182500)])
        self.assertEqual(result['stats']['pixel_count'], 1)
        np.testing.assert_allclose(gdal.Open(str(case.target)).ReadAsArray(), [[16.16]])
        self.assertEqual(internal_po.internal_po_statistics(case.analysis, case.target), result)
        index, labels = open_classes(case.target, basin_fingerprint(case.analysis))
        label = labels[index.ReadAsArray().item()]
        index = None
        expected = {f.national_code: ogr.CreateGeometryFromWkb(f.geometry_wkb) for f in case.uses.features}
        for key, fraction, wkb in label['parts']:
            shape = ogr.CreateGeometryFromWkb(bytes.fromhex(wkb))
            original = expected.pop(labels[key]['code'])
            self.assertAlmostEqual(shape.SymDifference(original).GetArea(), 0.)
            self.assertAlmostEqual(fraction, original.GetArea() / case.analysis.area_m2)
        self.assertFalse(expected)

    def test_three_uses_include_one_metre_strip_and_never_count_duplicates_twice(self):
        case = self.case
        water = ('51100', (2, 2, 2.002, 3))
        case.uses = case.clc(water, water, ('31200', (2.002, 2, 2.958, 3)),
                             ('11200', (2.958, 2, 3, 3)))
        result = case.compute()
        self.assert_parts(result, [('51100', 0, 500), ('31200', 31, 239000), ('11200', 8, 10500)])
        self.assertAlmostEqual(gdal.Open(str(case.target)).ReadAsArray().item(), 29.972, places=5)

    def test_basin_fragment_excluding_cell_centre_counts_only_its_two_uses(self):
        case = self.case
        case.configure(500, boundary=(2.1, 2.1, 2.4, 2.8))
        case.uses = case.clc(('32311', (2.1, 2.1, 2.2, 2.8)), ('32312', (2.2, 2.1, 2.4, 2.8)))
        self.assert_parts(case.compute(), [('32311', 22, 17500), ('32312', 14, 35000)])

    def test_missing_coverage_is_not_filled_by_the_only_observed_code(self):
        case = self.case
        # A known value at the centre does not describe the unobserved 27 %.
        case.uses = case.clc(('32312', (2.27, 2, 3, 3)))
        result = case.compute()
        self.assertEqual(result['stats']['status'], 'unavailable')
        self.assertIsNone(result['stats']['mean_mm'])
        self.assertEqual(result['stats']['valid_area_m2'], 0)
        self.assertEqual(result['rows'], [])

    def test_one_use_fully_covering_a_partial_basin_cell_is_valid(self):
        case = self.case
        case.configure(500, boundary=(2.1, 2.1, 2.4, 2.8))
        for i, bounds in enumerate((case.land, (2, 2, 3, 3))):
            with self.subTest(bounds=bounds):
                case.uses = case.clc(('32312', bounds))
                result = case.compute(case.folder / f'one-{i}.tif')
                self.assert_parts(result, [('32312', 14, 52500)])

    def test_buffer_changes_neither_the_basin_area_nor_the_mix_after_editing(self):
        case = self.case
        case.uses.buffered_features = case.clc(('11200', (1, 1, 4, 4))).features
        result = case.compute(buffer_metres=500)
        self.assert_parts(result, [('32311', 22, 67500), ('32312', 14, 182500)])
        data = gdal.Open(str(case.target)).ReadAsArray()
        np.testing.assert_allclose(data, [[8, 8, 8], [8, 16.16, 8], [8, 8, 8]])
        outside = internal_po.internal_po_statistics(case.analysis, case.target, overrides={(1, 0): 90})
        self.assertEqual(outside, result)

    def test_saved_edits_preserve_subtypes_on_a_second_edit_and_reset(self):
        case = self.case
        result = case.compute()
        grid = case.edit_grid(case.target, 0)
        original = grid.physical(0, 0)
        for i, value in enumerate((30.5, 6., original)):
            with self.subTest(value=value):
                path = case.folder / f'edited-{i}.tif'
                task = CropEditTask(case.analysis, grid, {(0, 0): value}, path, None, lambda *_: None)
                self.assertTrue(task.run(), task.error)
                if value == original:
                    self.assertEqual(task.internal_po_rows, result['rows'])
                else:
                    self.assert_parts(dict(stats=task.result, rows=task.internal_po_rows),
                                      [('32311', value, 67500), ('32312', value, 182500)])
                grid = read_edit_grid(path, case.target, 'po_internal', grid.fingerprint,
                                      expected_sha256=task.result['edited_clip_sha256'])
                self.assertAlmostEqual(grid.physical(0, 0), value)

    def test_reference_100m_crosses_only_the_real_strip_boundary_including_after_edit(self):
        case = self.case
        result = case.compute()
        x, y = gdal.ApplyGeoTransform(case.transform, 2, 2)
        path = case.raster('reference.tif', [[10, 20, 30, 40, 50]] * 5, (x, 100, 0, y, 0, -100))
        reference = basin_raster_mean(case.analysis, path)
        grid = case.edit_grid(case.target, 0)
        task = CropEditTask(case.analysis, grid, {(0, 0): 36}, case.folder / 'edit.tif',
                            None, lambda *_: None)
        self.assertTrue(task.run(), task.error)
        for context, left, right in ((result['stats'], 22, 14), (task.result, 36, 36)):
            with self.subTest(edited=bool(context.get('edited_clip_path'))):
                rows = reference_breakdown(case.analysis, reference, context)
                # The second column straddles the boundary, 35 m on the left,
                # 65 m on the right. All other columns lie in a single use.
                self.assertEqual([(r['code'], r['po'], r['internal_po'], r['percent'])
                                  for r in rows], [
                    ('32311', 10, left, 20), ('32311', 20, left, 7),
                    ('32312', 20, right, 13), ('32312', 30, right, 20),
                    ('32312', 40, right, 20), ('32312', 50, right, 20)])
                self.assertAlmostEqual(sum(r['area_km2'] for r in rows), .25)
                self.assertAlmostEqual(sum(r['contribution_mm'] for r in rows), 30.)

    def test_subtypes_cross_multiple_read_and_write_windows(self):
        case = self.case
        case.configure(500)
        case.uses = case.clc(('32311', (0, 0, .25, 6)), ('32312', (.25, 0, 4.35, 6)),
                             ('31200', (4.35, 0, 6, 6)))
        # Two mixed columns in different windows. Both extend through all rows.
        with patch.object(internal_po, '_BLOCK', 2):
            result = case.compute()
        self.assert_parts(result, [('32311', 22, 375000), ('32312', 14, 6150000),
                                   ('31200', 31, 2475000)])
        np.testing.assert_allclose(gdal.Open(str(case.target)).ReadAsArray(),
                                   [[16, 14, 14, 14, 25.05, 31]] * 6)
        with patch.object(internal_po, '_BLOCK', 3):
            reopened = internal_po.internal_po_statistics(case.analysis, case.target)
            edited = internal_po.internal_po_statistics(case.analysis, case.target,
                                                         overrides={(5, 4): 40})
        self.assertEqual(reopened, result)
        self.assert_parts(edited, [('32311', 22, 375000), ('32312', 14, 6062500),
                                   ('32312', 40, 87500), ('31200', 31, 2312500),
                                   ('31200', 40, 162500)])
        reference = case.raster('reference.tif', np.full((6, 6), 47))
        rows = reference_breakdown(case.analysis, basin_raster_mean(case.analysis, reference),
                                   result['stats'])
        self.assertEqual([(r['code'], r['internal_po'], r['area_km2']) for r in rows],
                         [('31200', 31, 2.475), ('32311', 22, .375), ('32312', 14, 6.15)])
