"""Real ratio rasters: exact basin weights, clipping, editing and provenance."""

from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.core import QgsProject, QgsRasterLayer

import test_basin_hydrology as fixture
from test_rational_basin import _app
from caumax_consulta.basin_hydrology import basin_fingerprint, basin_raster_mean
from caumax_consulta.crop_edit import read_edit_grid, prepare_edited_clip, inspect_edited_clip
from caumax_consulta.po_clip import (
    BUFFER_METADATA, clip_po_to_basin, clipped_raster_sha256,
    export_clipped_raster, inspect_clipped_raster,
)


class BasinTorrentialityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def setUp(self):
        self.fixture = fixture.BasinHydrologyTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.folder = self.fixture.folder

    def raster(self, values, *, unit='1', **kwargs):
        source = self.fixture.raster(values, **kwargs)
        dataset = gdal.Open(str(source), gdal.GA_Update)
        dataset.GetRasterBand(1).SetUnitType(unit)
        dataset.FlushCache()
        dataset = None
        return source

    def mean(self, analysis, source, **kwargs):
        return basin_raster_mean(analysis, source, physical_unit='ratio', **kwargs)

    def test_partial_pixel_weights_and_changed_basin_use_current_geometry(self):
        source = self.raster([[5., 11.]])
        original = source.read_bytes()
        basin = self.fixture.rectangle(0, 500, 750, 1000)
        basin.cell_width = basin.cell_height = 500
        result = self.mean(basin, source)
        self.assertAlmostEqual(result['mean_mm'], (5 * 250000 + 11 * 125000) / 375000)
        self.assertEqual(result['valid_area_m2'], 375000)
        self.assertEqual(result['status'], 'ok')
        # A finer MDT alone does not change the climatological K grid; its
        # newly delineated basin does. Never substitute a centre-cell sample.
        basin.cell_width = basin.cell_height = 5
        self.assertAlmostEqual(self.mean(basin, source)['mean_mm'], 7.)
        changed = self.fixture.rectangle(500, 500, 750, 1000)
        changed.cell_width = changed.cell_height = 5
        self.assertEqual(self.mean(changed, source)['mean_mm'], 11.)
        self.assertNotEqual(basin_fingerprint(basin), basin_fingerprint(changed))
        self.assertEqual(source.read_bytes(), original)

    def test_ratio_excludes_nodata_masks_nonfinite_negative_and_physical_zero(self):
        source = self.raster([[8., 0., -9999., np.nan, 40., -2.]],
                             mask=[[255, 255, 255, 255, 0, 255]])
        basin = self.fixture.rectangle(0, 500, 3000, 1000)
        result = self.mean(basin, source)
        self.assertEqual(result['mean_mm'], 8.)
        self.assertEqual(result['valid_area_m2'], 250000.)
        self.assertAlmostEqual(result['valid_fraction'], 1 / 6)
        self.assertEqual(result['status'], 'partial')
        absent = self.mean(self.fixture.rectangle(0, 500, 1000, 1000),
                           self.raster([[0., -9999.]]))
        self.assertIsNone(absent['mean_mm'])
        self.assertEqual(absent['status'], 'unavailable')

    def test_scale_offset_is_applied_before_positive_ratio_filter(self):
        source = self.raster([[0., 1., -1.]], scale=2., offset=4.)
        result = self.mean(self.fixture.rectangle(0, 500, 1500, 1000), source)
        self.assertEqual(result['mean_mm'], 4.)
        self.assertEqual(result['valid_fraction'], 1.)

    def test_millimetres_are_rejected_for_a_dimensionless_factor(self):
        basin = self.fixture.rectangle(0, 500, 500, 1000)
        result = self.mean(basin, self.raster([[9.]], unit='mm'))
        self.assertEqual(result['status'], 'unavailable')
        self.assertIsNone(result['mean_mm'])
        self.assertTrue(any('adimensional' in note for note in result['notes']))
        for unit in ('1', 'ratio', 'I1/Id', ''):
            with self.subTest(unit=unit):
                self.assertEqual(self.mean(basin, self.raster([[9.]], unit=unit))['mean_mm'], 9.)

    def test_clip_preserves_ratio_metadata_alignment_and_buffer_does_not_change_basin_mean(self):
        values = np.full((5, 5), 99., dtype=float)
        values[2, 2] = 9.
        transform = (0, 100, 0, 500, 0, -100)
        source = self.raster(values, transform=transform)
        original = source.read_bytes()
        basin = self.fixture.rectangle(200, 200, 300, 300)
        for buffer in (0, 150):
            with self.subTest(buffer=buffer):
                target = self.folder / f'K-buffer-{buffer}.tif'
                clip_po_to_basin(source, basin.geometry_wkb, basin.crs_wkt, target,
                                 kind='k', buffer_metres=buffer, buffer_all_touched=True)
                self.assertEqual(inspect_clipped_raster(target, 'k', str(source),
                    fingerprint=basin_fingerprint(basin)), target)
                ds = gdal.Open(str(target))
                self.assertEqual(ds.GetMetadataItem('HIDROCAUMAX_PRODUCT'), 'K_BASIN_CLIP')
                self.assertEqual(ds.GetMetadataItem('HIDROCAUMAX_SOURCE'), str(source))
                self.assertEqual(ds.GetRasterBand(1).GetUnitType(), '1')
                clip_transform = ds.GetGeoTransform()
                for component in (1, 2, 4, 5):
                    self.assertEqual(clip_transform[component], transform[component])
                self.assertEqual((clip_transform[0] - transform[0]) % 100, 0)
                self.assertEqual((clip_transform[3] - transform[3]) % 100, 0)
                if buffer:
                    self.assertEqual(float(ds.GetMetadataItem(BUFFER_METADATA)), buffer)
                    self.assertGreater(ds.RasterXSize * ds.RasterYSize, 1)
                ds = None
                self.assertEqual(self.mean(basin, target)['mean_mm'], 9.)
        self.assertEqual(source.read_bytes(), original)

    def test_editing_K_preserves_originals_positive_values_unit_and_export_hash(self):
        source = self.raster([[5., 11.]])
        basin = self.fixture.rectangle(0, 500, 750, 1000)
        crop = self.folder / 'K-clip.tif'
        clip_po_to_basin(source, basin.geometry_wkb, basin.crs_wkt, crop, kind='k')
        source_before, crop_before = source.read_bytes(), crop.read_bytes()
        grid = read_edit_grid(crop, source, 'k', basin_fingerprint(basin))
        edited = self.folder / 'K-edited.tif'
        result = prepare_edited_clip(basin, grid, {(0, 0): 1.}, edited)
        self.assertAlmostEqual(result['mean_mm'], (1 * 250000 + 11 * 125000) / 375000)
        self.assertEqual(result['source_path'], str(source))
        digest = result['edited_clip_sha256']
        self.assertEqual(inspect_edited_clip(edited, 'k', str(source), grid.fingerprint,
                                            expected_sha256=digest), edited)
        ds = gdal.Open(str(edited))
        self.assertEqual(ds.GetRasterBand(1).GetUnitType(), '1')
        self.assertEqual(ds.GetMetadataItem('HIDROCAUMAX_EDITED'), '1')
        self.assertEqual(ds.GetRasterBand(1).ReadAsArray()[0, 0], 1.)
        ds = None
        exported = self.folder / 'K-exported.tif'
        export_clipped_raster(edited, exported, label='K', expected_sha256=digest)
        self.assertEqual(clipped_raster_sha256(exported), digest)
        self.assertEqual(exported.read_bytes(), edited.read_bytes())
        self.assertEqual(source.read_bytes(), source_before)
        self.assertEqual(crop.read_bytes(), crop_before)
        for value in (0., -1., float('nan')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                prepare_edited_clip(basin, grid, {(0, 0): value}, self.folder / 'invalid.tif')
        self.assertFalse((self.folder / 'invalid.tif').exists())

    def test_buffer_only_edits_never_contribute_to_basin_mean(self):
        source = self.raster(np.full((5, 5), 9.), transform=(0, 100, 0, 500, 0, -100))
        basin = self.fixture.rectangle(200, 200, 300, 300)
        crop = self.folder / 'K-buffered.tif'
        clip_po_to_basin(source, basin.geometry_wkb, basin.crs_wkt, crop, kind='k',
                         buffer_metres=150, buffer_all_touched=True)
        grid = read_edit_grid(crop, source, 'k', basin_fingerprint(basin))
        self.assertTrue(grid.buffered)
        candidates = [tuple(map(int, point)) for point in np.argwhere(grid.valid)
                      if tuple(point) != (2, 2)]
        self.assertTrue(candidates)
        record = prepare_edited_clip(basin, grid, {candidates[0]: 30.}, self.folder / 'K-buffer-edit.tif')
        self.assertEqual(record['mean_mm'], 9.)

    def test_service_returns_dimensionless_mean_key(self):
        from caumax_consulta.basin_torrentiality import torrentiality_mean
        source = self.raster([[5., 11.]])
        basin = self.fixture.rectangle(0, 500, 750, 1000)
        record = torrentiality_mean(basin, source)
        self.assertEqual(record['mean'], 7.)
        self.assertNotIn('mean_mm', record)
        self.assertEqual(record['source_path'], str(source))

    def test_snapshot_is_portable_and_rejects_another_basin_or_invalid_factor(self):
        from caumax_consulta.basin_torrentiality import torrentiality_mean, normalise_snapshot
        source = self.raster([[5., 11.]])
        basin = self.fixture.rectangle(0, 500, 750, 1000)
        record = torrentiality_mean(basin, source)
        saved = dict(version=1, basin_fingerprint=basin_fingerprint(basin), result=record,
                     clip=dict(path=str(self.folder / 'saved-K.tif'), source_path=str(source),
                               sha256='a' * 64, buffer_visible=True))
        before = deepcopy(saved)
        source.unlink()
        with patch.object(gdal, 'Open', side_effect=AssertionError('Saved data must not reopen rasters')):
            restored = normalise_snapshot(saved, basin)
        self.assertEqual(restored, saved)
        self.assertIsNot(restored['result'], saved['result'])
        self.assertEqual(saved, before)
        different = self.fixture.rectangle(0, 500, 500, 1000)
        with self.assertRaisesRegex(ValueError, 'otra cuenca'):
            normalise_snapshot(saved, different)
        for value in (0., -1., float('nan')):
            invalid = deepcopy(saved)
            invalid['result']['mean'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalise_snapshot(invalid, basin)
        invalid = deepcopy(saved)
        invalid['result']['mean_mm'] = invalid['result'].pop('mean')
        with self.assertRaises(ValueError):
            normalise_snapshot(invalid, basin)
        invalid = deepcopy(saved)
        invalid['clip']['source_path'] = '/different-source.tif'
        with self.assertRaises(ValueError):
            normalise_snapshot(invalid, basin)

    def test_source_discovery_prioritizes_I1Id_in_CAUMAX_groups_over_external_layers(self):
        from caumax_consulta.basin_torrentiality import source_path
        query = SimpleNamespace(dem_path=str(self.folder / 'no-dem.tif'))
        for group_name in ('CAPAS_CAUMAX', 'CAUMAX_CAPAS'):
            project = QgsProject()
            source = self.raster([[9.]])
            decoy = self.raster([[90.]])
            selected = QgsRasterLayer(str(source), 'I1 / Id')
            unrelated = QgsRasterLayer(str(decoy), 'I1Id')
            self.assertTrue(selected.isValid())
            project.addMapLayer(unrelated)
            project.addMapLayer(selected, False)
            group = project.layerTreeRoot().addGroup(group_name)
            group.addLayer(selected)
            try:
                self.assertEqual(Path(source_path(query, project)), source)
            finally:
                project.clear()

    def test_native_source_fallback_keeps_SNCZI_default_and_rational_mutable_paths(self):
        from caumax_consulta import basin_torrentiality as service
        original = str(self.folder / 'official-I1Id.tif')
        selected = str(self.folder / 'selected-I1Id.tif')
        getter = Mock(return_value=selected + '|layerid=0')
        native = SimpleNamespace(I1ID=7, getLayerPath=getter,
                                 _defaultLayerPaths={7: original + '|layerid=0'})
        project = QgsProject()
        # Isolate native module discovery without changing the interpreter's
        # import registry or relying on whatever plugins were loaded by Qt.
        with patch.object(service, 'sys', SimpleNamespace(modules={'caumax.layers': native})):
            for query in ({'source_kind': 'caumax_raster'}, SimpleNamespace(), {}):
                with self.subTest(query=query):
                    self.assertEqual(service.source_path(query, project), original)
            getter.assert_not_called()
            for query in ({'source_kind': 'rational'}, SimpleNamespace(source_kind='rational')):
                with self.subTest(query=query):
                    self.assertEqual(service.source_path(query, project), selected)
            self.assertEqual(getter.call_count, 2)
            getter.assert_called_with(7)
            # Missing immutable defaults must not reuse a mutable setting from
            # another rational calculation for the SNCZI analysis.
            native._defaultLayerPaths.clear()
            self.assertEqual(service.source_path({'source_kind': 'caumax_raster'}, project), '')
            self.assertEqual(getter.call_count, 2)


if __name__ == '__main__':
    unittest.main()
