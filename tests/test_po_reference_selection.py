"""Reproduce the areas and positions shown by both published Po tables."""
from types import SimpleNamespace
import unittest

from osgeo import ogr

import test_po_reference_breakdown as fixture
from caumax_consulta.basin_hydrology import basin_raster_mean
from caumax_consulta.clc2000 import CLCFeature
from caumax_consulta.internal_po import compute_internal_po
from caumax_consulta.po_reference_breakdown import _FIELDS, reference_breakdown
from caumax_consulta.po_reference_selection import selection_wkb


class ReferenceSelectionTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.ReferenceBreakdownTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.analysis = self.fx.analysis

    def selected(self, reference, internal, selection, area):
        polygons = ogr.Geometry(ogr.wkbMultiPolygon)
        for wkb in selection_wkb(self.analysis, reference, internal, selection):
            self.assertIsInstance(wkb, bytes)
            part = ogr.CreateGeometryFromWkb(wkb)
            self.assertTrue(part.IsValid())
            for polygon in part:
                polygons.AddGeometry(polygon)
        self.assertAlmostEqual(polygons.GetArea(), area, places=5)
        union = polygons.UnionCascaded()
        self.assertAlmostEqual(union.GetArea(), area, places=5)
        return union

    def footprints(self, reference, internal):
        rows = reference_breakdown(self.analysis, reference, internal)
        result = {}
        for row in rows:
            key = tuple(row[name] for name in (*_FIELDS, 'po', 'internal_po'))
            shape = self.selected(reference, internal, key, row['area_km2'] * 1e6)
            result[row['group'], row['code'], row['po'], row['internal_po']] = shape
        for group in {r['group'] for r in rows}:
            area = sum(r['area_km2'] for r in rows if r['group'] == group) * 1e6
            result[group] = self.selected(reference, internal, (group,), area)
        return result

    def check_box(self, geometry, left, right):
        box = ogr.CreateGeometryFromWkb(self.fx.box(left, right))
        self.assertAlmostEqual(geometry.SymDifference(box).GetArea(), 0.)

    def test_scaled_100m_pixels_crossing_groups_and_nodata(self):
        grid = [[-9999, 0, 0, 0, 0, 10, 5, 5, 5, 5, 5]] * 5
        source = self.fx.raster('adr', grid, step=100, x=-50, scale=2)
        reference = basin_raster_mean(self.analysis, source)
        shapes = self.footprints(reference, self.fx.internal())
        self.check_box(shapes['B'], 50, 500)
        self.check_box(shapes['C'], 500, 1000)
        self.check_box(shapes['B', '31200', 0., 47.], 50, 450)
        self.check_box(shapes['B', '31200', 20., 47.], 450, 500)
        self.check_box(shapes['C', '31200', 20., 31.], 500, 550)

    def test_fine_mdt_preserves_partial_reference_pixels_and_holes(self):
        polygon = ogr.CreateGeometryFromWkt(
            'POLYGON ((345000 4700000,346000 4700000,345000 4699500,345000 4700000),'
            '(345010 4699990,345010 4699890,345110 4699890,345110 4699990,345010 4699990))')
        self.analysis.geometry_wkb = bytes(polygon.ExportToWkb())
        self.analysis.area_m2 = polygon.GetArea()
        source = self.fx.raster('miteco', [[47, 47, 47]], x=-60)
        rows = self.footprints(basin_raster_mean(self.analysis, source), self.fx.internal(cell=2))
        self.assertAlmostEqual(rows['B'].GetArea(), 177500.)
        self.assertAlmostEqual(rows['B'].Union(rows['C']).SymDifference(polygon).GetArea(), 0.)

    def test_edited_values_on_both_grids_use_the_correct_origin(self):
        source = self.fx.raster('reference', [[10, 20, 30, 40]], x=-600)
        reference = self.fx.edit(source, 'po500', {(0, 0): 12.5})
        internal = self.fx.edit(self.fx.internal()['source_path'], 'po_internal', {(0, 1): 18.5})
        rows = self.footprints(reference, internal)
        self.check_box(rows['B', '31200', 12.5, 47.], 0, 400)
        self.check_box(rows['C', '31200', 30., 18.5], 500, 900)

    def test_missing_classes_only_highlight_the_unclassified_part(self):
        source = self.fx.raster('reference', [[47, 47]])
        reference = basin_raster_mean(self.analysis, source)
        self.check_box(self.footprints(reference, None)['—'], 0, 1000)
        self.check_box(self.footprints(reference, self.fx.internal(missing=True))['—'], 500, 1000)

    def test_mixed_cell_clips_small_parcel_against_each_reference_pixel_even_after_edit(self):
        layer = SimpleNamespace(crs_wkt=self.fx.wkt, buffered_features=(), features=(
            CLCFeature('312', '', self.fx.box(0, 170)),
            CLCFeature('112', '', self.fx.box(170, 1000))))
        internal = compute_internal_po(
            self.analysis, self.fx.raster('dem', [[0, 0]]), self.fx.raster('soil', [[3, 3]]),
            layer, self.fx.folder / 'mixed.tif')['stats']
        reference = basin_raster_mean(self.analysis, self.fx.raster(
            'adr', [[10, 20] + [10] * 8] * 5, step=100))
        rows = self.footprints(reference, internal)
        self.check_box(rows['C', '31200', 20., 31.], 100, 170)
        self.check_box(rows['C', '11200', 20., 8.], 170, 200)
        edited = self.fx.edit(internal['source_path'], 'po_internal', {(0, 0): 11.5})
        rows = self.footprints(reference, edited)
        self.check_box(rows['C', '31200', 20., 11.5], 100, 170)
        self.check_box(rows['C', '11200', 10., 11.5], 200, 500)
        self.check_box(rows['C', '11200', 10., 8.], 500, 1000)

    def test_cancellation_and_changed_results_do_not_return_a_partial_selection(self):
        source = self.fx.raster('reference', [[47, 21]])
        reference = basin_raster_mean(self.analysis, source)
        with self.assertRaises(InterruptedError):
            selection_wkb(self.analysis, reference, None, ('—',), cancelled=lambda: True)
        with self.assertRaisesRegex(ValueError, 'ha cambiado'):
            selection_wkb(self.analysis, dict(reference, mean_mm=42), None, ('—',))
