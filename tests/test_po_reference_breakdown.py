"""Numerical checks using real GeoTIFFs, independent of UI and network."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta.basin_hydrology import basin_fingerprint, basin_raster_mean
from caumax_consulta.clc2000 import CLCFeature
from caumax_consulta.crop_edit import prepare_edited_clip, read_edit_grid
from caumax_consulta.internal_po import compute_internal_po
from caumax_consulta.po_clip import clip_po_to_basin
from caumax_consulta.po_reference_breakdown import reference_breakdown


class ReferenceBreakdownTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        self.wkt = ref.ExportToWkt()
        self.analysis = SimpleNamespace(geometry_wkb=self.box(0, 1000), crs_wkt=self.wkt,
                                        area_m2=500000., cell_width=500., cell_height=500.)

    @staticmethod
    def box(left, right):
        x, y = 345000 + left, 345000 + right
        polygon = ogr.CreateGeometryFromWkt(
            f'POLYGON (({x} 4700000,{y} 4700000,{y} 4699500,{x} 4699500,{x} 4700000))')
        return bytes(polygon.ExportToWkb())

    def raster(self, name, data, step=500, x=0, scale=1, offset=0):
        data = np.asarray(data, dtype=np.float64)
        path = self.folder / (name + '.tif')
        ds = gdal.GetDriverByName('GTiff').Create(str(path), data.shape[1], data.shape[0],
                                                 1, gdal.GDT_Float64)
        ds.SetProjection(self.wkt)
        ds.SetGeoTransform((345000 + x, step, 0, 4700000, 0, -step))
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999.)
        band.SetScale(scale)
        band.SetOffset(offset)
        band.WriteArray(data)
        band = ds = None
        return path

    def internal(self, *, cell=500, missing=False):
        a = self.analysis
        a.cell_width = a.cell_height = cell
        shape = (500 // cell, 1000 // cell)
        soil = np.full(shape, 2.)
        soil[:, shape[1]//2:] = -9999 if missing else 3.
        layer = SimpleNamespace(crs_wkt=self.wkt, buffered_features=(),
                                features=(CLCFeature('312', '', self.box(0, 1000)),))
        return compute_internal_po(a, self.raster('dem', np.zeros(shape), cell),
                                   self.raster('soil', soil, cell), layer,
                                   self.folder / 'internal.tif')['stats']

    def edit(self, path, kind, edits):
        clip = self.folder / (kind + '.clip.tif')
        clip_po_to_basin(path, self.analysis.geometry_wkb, self.wkt, clip, kind=kind)
        grid = read_edit_grid(clip, path, kind, basin_fingerprint(self.analysis))
        return prepare_edited_clip(self.analysis, grid, edits, self.folder / (kind + '.edited.tif'))

    def breakdown(self, stats, context=None):
        rows = reference_breakdown(self.analysis, stats, context)
        self.assertAlmostEqual(sum(r['area_km2'] for r in rows) * 1e6, stats['valid_area_m2'])
        self.assertAlmostEqual(sum(r['percent'] for r in rows), stats['valid_fraction'] * 100)
        self.assertAlmostEqual(sum(r['contribution_mm'] for r in rows), stats['mean_mm'])
        return [(r['group'], r['po'], r['internal_po'], round(r['percent'], 6)) for r in rows]

    def test_same_reference_value_can_cover_two_distinct_soils(self):
        source = self.raster('miteco', [[47, 47]])
        stats = basin_raster_mean(self.analysis, source)
        self.assertEqual(self.breakdown(stats, self.internal()),
                         [('B', 47, 47, 50), ('C', 47, 31, 50)])
        self.assertEqual(stats['mean_mm'], 47)

    def test_bad_class_index_never_gives_a_partial_or_invented_attribution(self):
        source = self.raster('reference', [[47, 21]])
        stats = basin_raster_mean(self.analysis, source)
        internal = self.internal()
        path = Path(internal['source_path']).with_suffix('.classes.tif')
        ds = gdal.Open(str(path), gdal.GA_Update)
        ds.GetRasterBand(1).WriteArray(np.array([[65535]], dtype=np.uint16), 1, 0)
        ds = None
        self.assertEqual(self.breakdown(stats, internal),
                         [('—', 21, None, 50), ('—', 47, None, 50)])

    def test_unavailable_or_incomplete_context_does_not_remove_reference_values(self):
        source = self.raster('reference', [[47, 47]])
        stats = basin_raster_mean(self.analysis, source)
        internal = self.internal(missing=True)
        self.assertEqual(self.breakdown(stats, internal),
                         [('B', 47, 47, 50), ('—', 47, None, 50)])
        Path(internal['source_path']).with_suffix('.classes.tif').unlink()
        for context in (internal, None):
            self.assertEqual(self.breakdown(stats, context), [('—', 47, None, 100)])
            row, = reference_breakdown(self.analysis, stats, context)
            self.assertEqual(row['description'], 'Sin clasificación interna')
            self.assertEqual((row['code'], row['slope'], row['tillage']), ('—', '—', '—'))

    def test_100m_shifted_cells_partial_coverage_scaled_values_and_zero(self):
        # 50 m overlap on each exterior edge and a 50/50 split across the soil boundary.
        data = [[-9999, 0, 0, 0, 0, 10, 5, 5, 5, 5, 5]] * 5
        source = self.raster('adr', data, step=100, x=-50, scale=2)
        stats = basin_raster_mean(self.analysis, source)
        self.assertAlmostEqual(stats['valid_fraction'], .95)
        self.assertEqual(self.breakdown(stats, self.internal()),
                         [('B', 0, 47, 40), ('B', 20, 47, 5), ('C', 10, 31, 45), ('C', 20, 31, 5)])

    def test_2m_internal_and_partial_edges_on_both_grids(self):
        a = self.analysis
        a.geometry_wkb = self.box(3, 993)
        a.area_m2 = 990 * 500
        source = self.raster('reference', [[15, 25, 30]], x=-49)
        stats = basin_raster_mean(a, source)
        self.assertEqual(self.breakdown(stats, self.internal(cell=2)), [
            ('B', 15, 47, round(44800/990, 6)), ('B', 25, 47, round(4900/990, 6)),
            ('C', 25, 31, round(45100/990, 6)), ('C', 30, 31, round(4200/990, 6))])

    def test_edited_values_use_source_coordinates_and_keep_unseen_boundary(self):
        source = self.raster('reference', [[10, 20, 30, 40]], x=-600)
        stats = self.edit(source, 'po500', {(0, 0): 12.5})
        internal = self.edit(self.internal()['source_path'], 'po_internal', {(0, 1): 18.5})
        self.assertEqual(self.breakdown(stats, internal),
                         [('B', 12.5, 47, 40), ('B', 30, 47, 10),
                          ('C', 30, 18.5, 40), ('C', 40, 18.5, 10)])

    def test_irregular_boundary_and_hole_exclude_non_basin_areas(self):
        # Triangle of area 250000 m². Its left half contains 187500 m²
        # before subtracting the 10 000 m² hole entirely in group B.
        a = self.analysis
        polygon = ogr.CreateGeometryFromWkt(
            'POLYGON ((345000 4700000,346000 4700000,345000 4699500,345000 4700000),'
            '(345010 4699990,345010 4699890,345110 4699890,345110 4699990,345010 4699990))')
        a.geometry_wkb = bytes(polygon.ExportToWkb())
        a.area_m2 = 240000.
        source = self.raster('reference', [[47, 47, 47]], x=-60)
        stats = basin_raster_mean(a, source)
        self.assertEqual(self.breakdown(stats, self.internal(cell=25)), [
            ('B', 47, 47, round(177500/2400, 6)), ('C', 47, 31, round(62500/2400, 6))])

    def test_fully_masked_reference_has_no_rows(self):
        source = self.raster('reference', [[-9999, -9999]])
        stats = basin_raster_mean(self.analysis, source)
        self.assertEqual(reference_breakdown(self.analysis, stats, self.internal()), [])

    def test_stale_results_or_changed_edits_cannot_be_presented_as_valid(self):
        source = self.raster('reference', [[47, 34]])
        stats = basin_raster_mean(self.analysis, source)
        with self.assertRaisesRegex(ValueError, 'superficie'):
            reference_breakdown(self.analysis, dict(stats, valid_area_m2=1))
        with self.assertRaisesRegex(ValueError, 'medio'):
            reference_breakdown(self.analysis, dict(stats, mean_mm=42))
        with self.assertRaises(InterruptedError):
            reference_breakdown(self.analysis, stats, cancelled=lambda: True)
        edited = self.edit(source, 'po', {(0, 0): 12})
        edited['edited_clip_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'editado'):
            reference_breakdown(self.analysis, edited)
