"""Numerical checks of the on-grid SNCZI Po raster and its class table."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import internal_po
from caumax_consulta.basin_hydrology import basin_fingerprint, basin_raster_mean
from caumax_consulta.clc2000 import CLCFeature
from caumax_consulta.crop_edit import (CropEditTask, _edit_limit, read_edit_grid,
                                       transplant_internal_po_edits)
from caumax_consulta.po_clip import clip_po_to_basin


class InternalPoTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.crs = osr.SpatialReference()
        self.crs.ImportFromEPSG(25830)
        self.crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.wkt = self.crs.ExportToWkt()
        self.origin = (360000, 4600000)
        self.target = self.folder / 'po.tif'
        self.step = 5
        self.configure(5)

    def configure(self, size, *, width=6, height=6, boundary=None):
        self.step = size
        self.transform = (self.origin[0], size, 0., self.origin[1], 0., -size)
        self.land = boundary or (0, 0, width, height)
        x0, y0, x1, y1 = self.land
        self.analysis = SimpleNamespace(geometry_wkb=self.box(*self.land), crs_wkt=self.wkt,
            area_m2=(x1 - x0) * (y1 - y0) * size**2, cell_width=size, cell_height=size)
        self.dem = self.raster('mdt.tif', np.zeros((height, width)))
        self.soil = self.raster('hysogs.tif', np.full((height, width), 3))
        self.uses = self.clc(('211', self.land))

    def raster(self, name, data, gt=None, wkt=None):
        array = np.asarray(data)
        path = self.folder / name
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), array.shape[1], array.shape[0],
            1, gdal.GDT_Float64)
        dataset.SetGeoTransform(gt or self.transform)
        dataset.SetProjection(wkt or self.wkt)
        dataset.GetRasterBand(1).SetNoDataValue(-9999)
        dataset.GetRasterBand(1).WriteArray(array)
        dataset = None
        return path

    def box(self, left, top, right, bottom):
        x0, y0 = gdal.ApplyGeoTransform(self.transform, left, top)
        x1, y1 = gdal.ApplyGeoTransform(self.transform, right, bottom)
        return bytes(ogr.CreateGeometryFromWkt(
            f'POLYGON (({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))').ExportToWkb())

    def clc(self, *parts, outer=()):
        def features(items):
            return tuple(CLCFeature(code[:3], '', self.box(*bounds), code if len(code) == 5 else '')
                         for code, bounds in items)
        return SimpleNamespace(features=features(parts), buffered_features=features(outer), crs_wkt=self.wkt)

    def compute(self, target=None, **options):
        return internal_po.compute_internal_po(
            self.analysis, self.dem, self.soil, self.uses, target or self.target, **options)

    def test_snczi_example_uses_full_codes_groups_and_weighted_statistics(self):
        self.uses = self.clc(('112', (0, 0, 1, 6)), ('142', (1, 0, 2, 6)), ('211', (2, 0, 4, 6)),
                             ('243', (4, 0, 5, 6)), ('312', (5, 0, 6, 6)))
        result = self.compute()
        stats, rows = result['stats'], result['rows']
        self.assertEqual(stats['status'], 'ok')
        self.assertEqual([(r['group'], r['code'], r['po']) for r in rows], [
            ('C','11200',8), ('C','14200',18), ('C','21100',14), ('C','24310',13), ('C','31200',31)])
        self.assertTrue(any('211' in note for note in result['notes']))
        self.assertEqual(rows[2]['slope'], '< 3 %')
        self.assertEqual(rows[2]['tillage'], 'R/N')
        sample = np.array([8., 18., 14., 14., 13., 31.])
        self.assertAlmostEqual(stats['mean_mm'], sample.mean())
        self.assertAlmostEqual(stats['statistics']['stddev_mm'], sample.std())
        self.assertAlmostEqual(stats['statistics']['median_mm'], np.median(sample))
        self.assertEqual(stats['statistics']['min_mm'], 8)
        self.assertEqual(stats['statistics']['max_mm'], 31)
        self.assertAlmostEqual(sum(r['percent'] for r in rows), 100.)
        self.assertAlmostEqual(sum(r['area_km2'] for r in rows)*1e6, self.analysis.area_m2)
        self.assertEqual(result, internal_po.internal_po_statistics(self.analysis, self.target))
        raster = gdal.Open(str(self.target))
        self.assertEqual(raster.GetGeoTransform(), self.transform)
        np.testing.assert_array_equal(raster.ReadAsArray(), np.tile(sample, (6, 1)))

    def test_slope_at_three_percent_and_labour_on_every_resolution_with_block_halo(self):
        for size in (2, 5, 25, 500):
            with self.subTest(size=size):
                self.configure(size)
                self.dem = self.raster('dem.tif', np.tile(100 + np.arange(6)*(.03 * size), (6, 1)))
                with patch.object(internal_po, '_BLOCK', 2):
                    result = self.compute(self.folder / f'po{size}.tif')
                self.assertEqual(result['stats']['mean_mm'], 10)
                self.assertEqual(result['rows'][0]['slope'], '≥ 3 %')
                self.assertEqual(result['rows'][0]['tillage'], 'R')
                other = self.compute(self.folder / f'poN{size}.tif', overrides={'211': '21100-cereales-N'})
                self.assertEqual(other['rows'][0]['tillage'], 'N')
                self.assertEqual(other['stats']['mean_mm'], 12)
                self.assertFalse(any('Se supone' in note for note in other['notes']))

    def test_national_subtypes_and_dual_soils_without_drainage(self):
        self.uses = self.clc(('14220', (0,0,3,6)), ('24330', (3,0,6,6)))
        self.soil = self.raster('soil.tif', np.tile([11,1,2,3,4,12],(6,1)))
        result = self.compute()
        self.assertEqual([(r['group'],r['code'],r['po']) for r in result['rows']],
                         [('A','14220',53),('B','14220',23),('C','24330',22),
                          ('D','14220',10),('D','24330',14)])
        self.assertTrue(any('duales' in note for note in result['notes']))

    def test_reprojection_preserves_zero_excludes_holes_and_unknown_soil(self):
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(4326)
        ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        lon, lat, _ = osr.CoordinateTransformation(self.crs, ref).TransformPoint(*self.origin)
        self.soil = self.raster('soil.tif', [[2]],(lon-.01, .02, 0, lat+.01, 0, -.02),ref.ExportToWkt())
        self.uses = self.clc(('511', (0,0,2,6)), ('112',(2,0,4,6)))
        result = self.compute()
        self.assertEqual(result['stats']['status'], 'partial')
        self.assertAlmostEqual(result['stats']['valid_fraction'], 2/3)
        self.assertEqual(result['stats']['mean_mm'], 7)
        self.assertEqual(result['stats']['statistics']['min_mm'], 0)
        self.assertEqual(result['stats']['statistics']['median_mm'], 7)
        self.assertEqual(result['rows'][0]['group'], 'B')
        self.soil = self.raster('unknown.tif', np.full((6,6), 255))
        other = self.compute(self.folder / 'no-data.tif')
        self.assertEqual(other['stats']['status'], 'unavailable')
        self.assertIsNone(other['stats']['mean_mm'])
        self.assertEqual(other['rows'], [])

    def test_no_elevation_is_not_a_zero_slope(self):
        self.uses = self.clc(('211', (0,0,2,6)), ('312',(2,0,6,6)))
        self.dem = self.raster('missing.tif', np.full((6,6), -9999))
        result = self.compute()
        self.assertEqual(result['stats']['status'], 'partial')
        self.assertEqual(result['stats']['mean_mm'], 31)
        self.assertTrue(any('pendiente' in note for note in result['notes']))

    def test_siose_diagnostic_band_conserves_invalid_area_and_zero_is_valid(self):
        import json
        self.uses=self.clc(('211',(0,0,2,6)),('511',(2,0,3,6)),('312',(3,0,5,6)))
        self.uses.siose_coverage_audit=True
        self.dem=self.raster('missing.tif',np.full((6,6),-9999))
        self.soil=self.raster('soil.tif',np.tile([255,3,3,3,3,3],(6,1)))
        result=self.compute()
        index=gdal.Open(str(self.target.with_suffix('.classes.tif')))
        self.assertEqual(index.RasterCount,2)
        causes=index.GetRasterBand(2).ReadAsArray()
        np.testing.assert_array_equal(causes,np.tile([1,2,0,0,0,3],(6,1)))
        np.testing.assert_array_equal(index.GetRasterBand(1).ReadAsArray()==0,causes>0)
        areas=json.loads(index.GetMetadataItem('HIDROCAUMAX_SIOSE_COVERAGE_AUDIT'))
        self.assertEqual([areas[str(k)] for k in (1,2,3)],[150.,150.,150.])
        self.assertEqual(sum(areas.values()),self.analysis.area_m2-result['stats']['valid_area_m2'])
        self.assertEqual(result['stats']['valid_fraction'],.5)
        self.assertEqual(result['stats']['statistics']['min_mm'],0.)
        index=None
        self.assertEqual(result,internal_po.internal_po_statistics(self.analysis,self.target))

    def test_exact_area_on_fractional_boundary_and_median(self):
        self.configure(25, boundary=(.1,.1,3.2,3.7))
        self.uses = self.clc(('112',(.1,.1,3,3.7)), ('312',(3,.1,3.2,3.7)))
        stats = self.compute()['stats']
        self.assertEqual(stats['status'], 'ok')
        self.assertAlmostEqual(stats['mean_mm'], (8*2.9 + 31*.2) / 3.1)
        reference = basin_raster_mean(self.analysis, self.target, statistics=True)
        for key in ('mean_mm','valid_fraction','covered_area_m2'):
            self.assertAlmostEqual(stats[key], reference[key])
        self.assertAlmostEqual(stats['statistics']['median_mm'], reference['statistics']['median_mm'])

    def test_context_grid_does_not_change_basin_statistics_or_area(self):
        self.configure(5,boundary=(2,2,4,4))
        self.uses = self.clc(('112', self.land), outer=(('312',(0,0,6,6)),))
        result = self.compute(buffer_metres=5)
        self.assertEqual(result['stats']['mean_mm'],8)
        self.assertEqual(result['stats']['pixel_count'],4)
        self.assertEqual(len(result['rows']),1)
        data = gdal.Open(str(self.target))
        self.assertEqual(data.GetGeoTransform(), (360005,5,0,4599995,0,-5))
        self.assertEqual(data.ReadAsArray()[0,0],31)
        edited = internal_po.internal_po_statistics(self.analysis, self.target,
                                                   overrides={(0,0):100., (1,1):10.})
        self.assertEqual(edited['stats']['mean_mm'],8.5)
        self.assertEqual([(r['po'],r['percent']) for r in edited['rows']], [(8,75), (10,25)])

    def test_cancellation_keeps_neither_file_and_never_replaces_existing_data(self):
        progress=[]
        with self.assertRaises(InterruptedError):
            self.compute(cancelled=lambda: bool(progress and progress[-1] > 0), progress=progress.append)
        self.assertFalse(self.target.exists())
        index = self.target.with_suffix('.classes.tif')
        self.assertFalse(index.exists())
        index.write_bytes(b'protected')
        with self.assertRaises(ValueError):
            self.compute()
        self.assertEqual(index.read_bytes(),b'protected')

    def edit_grid(self, source, width):
        clip = source.with_suffix('.clip.tif')
        clip_po_to_basin(source, self.analysis.geometry_wkb, self.wkt, clip,
                         kind='po_internal', buffer_metres=width, buffer_all_touched=True)
        return read_edit_grid(clip, source, 'po_internal', basin_fingerprint(self.analysis))

    def test_edit_and_resize_buffer_changes_only_edited_cells_at_same_map_coordinates(self):
        self.configure(5, boundary=(2, 2, 4, 4))
        self.uses = self.clc(('112', self.land), outer=(('312', (0, 0, 6, 6)),))
        self.compute(buffer_metres=5)
        grid = self.edit_grid(self.target, 5)
        self.assertEqual(grid.raw.shape, (4, 4))
        task = CropEditTask(self.analysis, grid, {(1,1):10., (0,0):100.},
                            self.folder/'edited.tif', None, lambda *_:None, keep_grid=True)
        self.assertTrue(task.run(), task.error)
        self.assertEqual(task.result['mean_mm'], 8.5)
        rows = task.internal_po_rows
        self.assertEqual([(r['po'], r['percent']) for r in rows], [(8,75), (10,25)])
        self.assertEqual(task.saved_grid.physical(0,0), 100.)
        larger = self.folder/'larger.tif'
        self.compute(larger, buffer_metres=10)
        new = self.edit_grid(larger, 10)
        edited = self.folder/'larger-edited.tif'
        self.assertIsNone(transplant_internal_po_edits(self.analysis, grid, new, edited))
        self.assertFalse(edited.exists())
        stats, new_rows = transplant_internal_po_edits(self.analysis, task.saved_grid, new, edited)
        self.assertEqual(stats['mean_mm'], 8.5)
        self.assertEqual(new_rows, rows)
        result = read_edit_grid(edited, larger, 'po_internal', new.fingerprint,
                                expected_sha256=stats['edited_clip_sha256'])
        self.assertEqual(result.raw.shape, (6,6))
        self.assertEqual(result.physical(2,2), 10.)
        self.assertEqual(result.physical(1,1), 100.)
        self.assertEqual(result.physical(2,3), 8.)
        self.assertEqual(result.physical(0,0), 31.)
        smaller = self.folder/'smaller.tif'
        self.compute(smaller)
        strict = self.edit_grid(smaller, 0)
        stored = self.folder/'smaller-edited.tif'
        stats, new_rows = transplant_internal_po_edits(self.analysis, result, strict, stored)
        self.assertEqual(new_rows, rows)
        self.assertEqual(stats['mean_mm'], 8.5)
        self.assertEqual(gdal.Open(str(stored)).ReadAsArray().tolist(), [[10.,8.],[8.,8.]])

    def test_edits_require_matched_grid_and_class_index(self):
        self.compute()
        grid = self.edit_grid(self.target, 0)
        target = self.folder/'invalid.tif'
        with self.assertRaises(InterruptedError):
            transplant_internal_po_edits(self.analysis, grid, grid, target, cancelled=lambda: True)
        from dataclasses import replace
        shifted = replace(grid, transform=(grid.transform[0]+2., *grid.transform[1:]))
        with self.assertRaisesRegex(ValueError, 'alineadas'):
            transplant_internal_po_edits(self.analysis, grid, shifted, target)
        wrong = self.folder/'other.tif'
        self.compute(wrong)
        wrong.with_suffix('.classes.tif').replace(self.target.with_suffix('.classes.tif'))
        task = CropEditTask(self.analysis, grid, {(0,0):10.}, target, None, lambda *_:None)
        self.assertFalse(task.run())
        self.assertIn('clases', task.error)
        self.assertFalse(target.exists())

    def test_only_internal_edit_limit_depends_on_available_ram(self):
        with patch('caumax_consulta.dem_hydrology._available_memory', return_value=8*1024**3):
            self.assertGreaterEqual(_edit_limit('po_internal'), 25_000_000)
            self.assertEqual(_edit_limit('po'), 5_000_000)
        with patch('caumax_consulta.dem_hydrology._available_memory', return_value=1024**3):
            self.assertLess(_edit_limit('po_internal'), 25_000_000)
