"""Verify explicit application without saving any real CAUMAX preferences."""
from pathlib import Path
import os
import shutil
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem

import test_rational_grid_validation as fixture
from caumax_consulta import improved_storage
from caumax_consulta.rational_source_recovery import apply_active_rational_pair


class RationalApplySourcesTests(unittest.TestCase):
    pair = fixture.RationalGridValidationTests.pair
    grid = fixture.RationalGridValidationTests.grid

    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()

    def setUp(self):
        fixture.RationalGridValidationTests.setUp(self)
        self.output = self.root / 'exports'
        self.output.mkdir()
        self.coordinates = [self.default_x, self.default_y]
        self.original_calculator = object()
        native_module = ModuleType('_rational_apply_test.rationalmethoddialog')
        native_type = type('RationalMethodDialog', (), {'__module__': native_module.__name__})
        self.native = native_type()
        self.native.txtX = SimpleNamespace(text=lambda: str(self.coordinates[0]).replace('.', ','))
        self.native.txtY = SimpleNamespace(text=lambda: str(self.coordinates[1]).replace('.', ','))
        self.native.basinCalc = self.original_calculator
        self.native.outletPoint = self.fail  # Avoid the native modal and BASINS sampling.
        self.selected = dict(MDT='previous-mdt.tif', FLOWDIRS='previous-d8.tif', P0='official-po.tif')
        self.original_p0_layer = object()
        self.cached = dict(MDT=object(), FLOWDIRS=object(), P0=self.original_p0_layer)
        layers = SimpleNamespace(MDT='MDT', FLOWDIRS='FLOWDIRS', _layerPaths=self.selected,
                                 _layers=self.cached, getLayerPath=self.selected.__getitem__)
        self.enterContext(patch.dict(sys.modules, {native_module.__name__: native_module,
                                                   '_rational_apply_test.layers': layers}))
        self.writes = {'/caumax/MDT': 'previous-mdt.tif', '/caumax/P0': 'official-po.tif'}
        writes = self.writes

        class FakeSettings:
            NoError = 0
            value = staticmethod(writes.get)
            setValue = staticmethod(writes.__setitem__)

            def remove(self, key):
                writes.pop(key, None)

            def sync(self):
                pass

            def status(self):
                return self.NoError

        self.settings = FakeSettings
        self.enterContext(patch('caumax_consulta.rational_source_recovery.QSettings', FakeSettings))
        self.enterContext(patch('caumax_consulta.improved_storage.export_directory',
                                return_value=self.output))
        self.enterContext(patch.object(improved_storage, 'preserve_exports'))
        self.recorder = self.enterContext(patch.object(improved_storage, 'record_exports',
                                                       wraps=improved_storage.record_exports))
        if os.name == 'nt':
            # The restricted Windows test runner denies hard links. Keep the
            # GDAL copy and read-back real, and isolate the file-publish primitive.
            self.enterContext(patch('caumax_consulta.hydro_export._publish', self.publish_copy))

    @staticmethod
    def publish_copy(staged, destination):
        for source in staged.parent.iterdir():
            with source.open('rb') as original, (destination.parent / source.name).open('xb') as copy:
                shutil.copyfileobj(original, copy)

    def inputs(self, size, adjusted_shift=0):
        dem, d8 = self.pair(size, prefix=f'{size}-')
        crs = QgsCoordinateReferenceSystem('EPSG:25830')
        query = SimpleNamespace(x=self.default_x, y=self.default_y, crs=crs,
                                dem_path=str(dem), directions_path=str(d8), source_kind='rational')
        analysis = SimpleNamespace(crs_wkt=crs.toWkt(), cell_width=size, cell_height=size,
                                   outlet_x=query.x + adjusted_shift, outlet_y=query.y)
        return query, analysis

    def test_apply_real_pair_preserves_native_point_and_other_settings(self):
        for size in (5, 25):
            with self.subTest(size=size):
                query, analysis = self.inputs(size, adjusted_shift=3 * size)
                originals = {path: Path(path).read_bytes()
                             for path in (query.dem_path, query.directions_path)}
                paths, changed = apply_active_rational_pair(self.native, query, analysis)
                self.assertTrue(changed)
                self.assertTrue(all(Path(path).is_file() for path in paths))
                self.assertEqual(paths, (self.selected['MDT'], self.selected['FLOWDIRS']))
                self.assertEqual(paths, (self.writes['/caumax/MDT'], self.writes['/caumax/FLOWDIRS']))
                self.assertEqual({path: Path(path).read_bytes() for path in originals}, originals)
                self.assertEqual(self.coordinates, [self.default_x, self.default_y])
                self.assertIs(self.native.basinCalc, self.original_calculator)
                self.assertEqual(self.selected['P0'], 'official-po.tif')
                self.assertIs(self.cached['P0'], self.original_p0_layer)
                self.assertNotIn('MDT', self.cached)
                self.assertNotIn('FLOWDIRS', self.cached)

    def test_exact_native_pair_is_verified_without_writes_or_calculator_reset(self):
        query, analysis = self.inputs(5, adjusted_shift=-5)
        self.selected.update(MDT=query.dem_path, FLOWDIRS=query.directions_path)
        baseline = dict(self.writes)
        files_before = tuple(self.output.iterdir())
        self.assertEqual(apply_active_rational_pair(self.native, query, analysis),
                         ((query.dem_path, query.directions_path), False))
        self.assertEqual(self.writes, baseline)
        self.assertEqual(tuple(self.output.iterdir()), files_before)
        self.assertIs(self.native.basinCalc, self.original_calculator)

    def test_apply_legacy_five_metre_d8_keeps_zero_nodata_and_mask(self):
        query, analysis = self.inputs(5)
        grid = np.full((7, 7), 1, dtype=np.uint8)
        grid[0, 0] = 0  # A valid legacy cell with no outgoing direction.
        grid[0, 1] = 254
        mask = np.full_like(grid, 255)
        mask[6, 6] = 0
        source = self.grid('legacy-d8.tif', 5, grid, nodata=254)
        query.directions_path = str(source)
        dataset = gdal.Open(str(source), gdal.GA_Update)
        previous_mask_setting = gdal.GetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK')
        try:
            gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', 'YES')
            self.assertEqual(dataset.CreateMaskBand(gdal.GMF_PER_DATASET), gdal.CE_None)
            self.assertEqual(dataset.GetRasterBand(1).GetMaskBand().WriteArray(mask), gdal.CE_None)
        finally:
            dataset = None
            gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', previous_mask_setting)
        original_bytes = source.read_bytes()

        paths, changed = apply_active_rational_pair(self.native, query, analysis)
        self.assertTrue(changed)
        self.assertEqual(self.selected['FLOWDIRS'], paths[1])
        copied = gdal.Open(paths[1], gdal.GA_ReadOnly)
        try:
            self.assertEqual(copied.GetMetadataItem('HIDROCAUMAX_PRODUCT'),
                             improved_storage.APPLIED_COMPATIBLE_D8_PRODUCT)
            self.assertEqual(copied.GetMetadataItem('FLOW_DIRECTION_ENCODING'), 'ESRI_D8')
            self.assertEqual(copied.GetRasterBand(1).GetNoDataValue(), 254)
            np.testing.assert_array_equal(copied.ReadAsArray(), grid)
            np.testing.assert_array_equal(copied.GetRasterBand(1).GetMaskBand().ReadAsArray(), mask)
        finally:
            copied = None
        self.assertEqual(source.read_bytes(), original_bytes)
        self.assertIn(tuple(map(Path, paths)), improved_storage.exported_pairs())
        self.assertEqual(apply_active_rational_pair(self.native, query, analysis), (paths, False))
        self.recorder.assert_called_once()

    def test_second_click_reuses_verified_exports_until_an_active_source_changes(self):
        query, analysis = self.inputs(5, adjusted_shift=-5)
        paths, changed = apply_active_rational_pair(self.native, query, analysis)
        self.assertTrue(changed)
        original_files = sorted(self.output.iterdir())
        self.assertEqual(apply_active_rational_pair(self.native, query, analysis), (paths, False))
        self.assertEqual(sorted(self.output.iterdir()), original_files)
        self.recorder.assert_called_once()

        stamp = Path(query.dem_path).stat()
        os.utime(query.dem_path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
        updated, changed = apply_active_rational_pair(self.native, query, analysis)
        self.assertTrue(changed)
        self.assertNotEqual(updated, paths)
        self.assertTrue(all(path.is_file() for path in map(Path, paths)))

    def test_pam_statistics_do_not_republish_but_a_pam_band_scale_change_does(self):
        query, analysis = self.inputs(5)
        paths, changed = apply_active_rational_pair(self.native, query, analysis)
        self.assertTrue(changed)
        original_files = sorted(self.output.iterdir())
        dem = Path(query.dem_path)
        stamp = dem.stat().st_mtime_ns
        aux = Path(str(dem) + '.aux.xml')
        self.assertFalse(aux.exists())

        dataset = gdal.Open(str(dem), gdal.GA_ReadOnly)
        self.assertEqual(dataset.GetRasterBand(1).ComputeStatistics(False)[0], 100)
        dataset = None
        self.assertTrue(aux.is_file())
        self.assertEqual(dem.stat().st_mtime_ns, stamp)
        self.assertEqual(apply_active_rational_pair(self.native, query, analysis), (paths, False))
        self.assertEqual(sorted(self.output.iterdir()), original_files)
        self.recorder.assert_called_once()

        dataset = gdal.Open(str(dem), gdal.GA_ReadOnly)
        self.assertEqual(dataset.GetRasterBand(1).SetScale(2.0), gdal.CE_None)
        dataset = None
        self.assertEqual(dem.stat().st_mtime_ns, stamp)
        updated, changed = apply_active_rational_pair(self.native, query, analysis)
        self.assertTrue(changed)
        self.assertNotEqual(updated, paths)

    def test_invalid_point_resolution_or_adjusted_outlet_leaves_configuration_untouched(self):
        query, analysis = self.inputs(5)
        baseline = dict(self.selected), dict(self.writes), dict(self.cached)
        self.coordinates[0] += 0.01
        with self.assertRaisesRegex(ValueError, 'cierre nativo ha cambiado'):
            apply_active_rational_pair(self.native, query, analysis)
        self.coordinates[0] = self.default_x
        analysis.cell_width = 25
        with self.assertRaisesRegex(ValueError, 'resolución activa'):
            apply_active_rational_pair(self.native, query, analysis)
        analysis.cell_width = 5
        analysis.outlet_x += 20_000
        with self.assertRaisesRegex(ValueError, 'no está cubierto'):
            apply_active_rational_pair(self.native, query, analysis)
        self.assertEqual((self.selected, self.writes, self.cached), baseline)
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertIs(self.native.basinCalc, self.original_calculator)

    def test_setting_write_failure_restores_exact_disk_and_memory_configuration(self):
        query, analysis = self.inputs(5)
        baseline = dict(self.selected), dict(self.writes), dict(self.cached)
        with patch.object(self.settings, 'status', return_value=1):
            with self.assertRaisesRegex(OSError, 'guardar las nuevas rutas'):
                apply_active_rational_pair(self.native, query, analysis)
        self.assertEqual((self.selected, self.writes, self.cached), baseline)
        self.assertIs(self.native.basinCalc, self.original_calculator)

    def test_native_point_requires_valid_inflow_even_when_the_adjusted_point_has_inflow(self):
        query, analysis = self.inputs(5, adjusted_shift=5)
        baseline = dict(self.selected), dict(self.writes), dict(self.cached)
        dataset = gdal.Open(query.directions_path, gdal.GA_Update)
        dataset.GetRasterBand(1).WriteArray(np.array([[16]], dtype=np.uint8), 1, 2)
        dataset = None

        with self.assertRaisesRegex(ValueError, 'punto original de CAUMAX no recibe flujo'):
            apply_active_rational_pair(self.native, query, analysis)

        dataset = gdal.Open(query.directions_path, gdal.GA_Update)
        band = dataset.GetRasterBand(1)
        band.WriteArray(np.array([[1]], dtype=np.uint8), 1, 2)
        self.assertEqual(band.CreateMaskBand(gdal.GMF_PER_DATASET), gdal.CE_None)
        mask = np.full((7, 7), 255, dtype=np.uint8)
        mask[2, 1] = 0
        band.GetMaskBand().WriteArray(mask)
        band = dataset = None

        with self.assertRaisesRegex(ValueError, 'punto original de CAUMAX no recibe flujo'):
            apply_active_rational_pair(self.native, query, analysis)
        self.assertEqual((self.selected, self.writes, self.cached), baseline)
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertIs(self.native.basinCalc, self.original_calculator)


if __name__ == '__main__':
    unittest.main()
