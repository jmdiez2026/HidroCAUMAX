"""Operational coverage, unchanged official data and honest estimation provenance."""
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import climate_cedex as cc
from caumax_consulta import climate_coverage as extension
from caumax_consulta.climate_cedex_panel import ClimateAlternativesTask, ClimateCedexPanel
from caumax_consulta.rational_climate import validate_climate_selection, RationalClimateAdjustment
from caumax_consulta.basin_hydrology import basin_fingerprint
import test_climate_cedex as fixtures
from qgis.PyQt.QtWidgets import QDialog, QLineEdit


class ClimateCoverageTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.ClimateCedexTests.setUpClass.__func__)
    setUp = fixtures.ClimateCedexTests.setUp
    raster = fixtures.ClimateCedexTests.raster
    basin = fixtures.ClimateCedexTests.basin

    def test_all_24_extensions_preserve_official_cells_and_omit_outside_domain(self):
        catalogue = json.loads((cc.BUNDLED_CATALOGUE.parent / 'completed/catalogue.json').read_text('utf-8'))
        with patch('socket.create_connection', side_effect=AssertionError('Offline only')):
            for record in catalogue['rasters']:
                sources, provenance = extension.resolve_operational_sources(record['rcp'], record['horizon'], record['period'])
                original = gdal.Open(cc.official_raster(None, record['rcp'], record['horizon'], record['period'], all_mean=True))
                output = gdal.Open(sources[0][0])
                a, b = original.ReadAsArray(), output.ReadAsArray()
                official = a != -9999.
                np.testing.assert_array_equal(a[official], b[official])
                self.assertEqual(int((b != -9999.).sum()), 4036)
                self.assertTrue(np.all(b[b != -9999.] > -100))
                self.assertGreater(provenance['spatial_cv_rmse_percent'], 0.)
                self.assertLess(provenance['spatial_max_distance_km'], 35.)

    def test_every_native_terrain_cell_covered_for_all_24_layers(self):
        root = Path(os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE', 'absent')) / 'data'
        if not (root / 'mdt.tif').is_file():
            self.skipTest('Original native terrain/direction rasters not available in this test environment.')
        dem, direction = gdal.Open(str(root / 'mdt.tif')), gdal.Open(str(root / 'dir.tif'))
        valid = np.ones(dem.ReadAsArray().shape, dtype=bool)
        for ds in (dem, direction):
            raw = ds.ReadAsArray(); band = ds.GetRasterBand(1)
            valid &= np.isfinite(raw) & (raw != band.GetNoDataValue()) & (band.GetMaskBand().ReadAsArray() != 0)
        self.assertEqual(int(valid.sum()), 2043541)
        gt = dem.GetGeoTransform()
        for rcp in cc.SCENARIOS:
            for horizon in cc.HORIZONS:
                for period in cc.PERIODS:
                    sources, _ = extension.resolve_operational_sources(rcp, horizon, period)
                    ds = gdal.Warp('', sources[0][0], format='MEM', dstSRS=dem.GetProjection(),
                        outputBounds=(gt[0], gt[3]+gt[5]*dem.RasterYSize, gt[0]+gt[1]*dem.RasterXSize, gt[3]),
                        width=dem.RasterXSize, height=dem.RasterYSize, resampleAlg='near', dstNodata=-9999.)
                    values = ds.ReadAsArray()[valid]
                    self.assertTrue(np.all(np.isfinite(values) & (values > -100)))

    def test_mixed_area_proportions_survive_selection_and_native_tooltip(self):
        analysis = self.basin((0, 500, 1500, 1000))
        significant = self.raster('sig', [[10, -9999, -9999]])
        official = self.raster('full', [[10, 20, -9999]])
        operational = self.raster('derived', [[10, 20, 30]])
        args = dict(rcp='RCP4.5', horizon='2011-2040', period=100)
        provenance = dict(spatial_methods=['ordinary_kriging'], spatial_cv_rmse_percent=2., spatial_max_distance_km=34.6)
        path = self.folder / 'factor.tif'
        cc.factor_raster([(str(operational), 1.)], path, data_basis=extension.BASIS, **args)
        record = extension.operational_factor_statistics(analysis, path, [(str(significant),1.)],
            [(str(official),1.)], provenance, **args)
        self.assertAlmostEqual(record['factor'], 1.2)
        for name in ('significant_fraction', 'non_significant_fraction', 'estimated_fraction'):
            self.assertAlmostEqual(record[name], 1/3)
        record.update(args, fingerprint=basin_fingerprint(analysis), sources=[str(operational)])
        restored = validate_climate_selection(json.loads(json.dumps(record)))
        self.assertEqual(restored['estimated_fraction'], record['estimated_fraction'])
        self.assertIn('33,33 %', cc.coverage_notice(restored))
        self.assertIn('no datos oficiales', cc.coverage_notice(restored))
        dialog = QDialog(); dialog.txtClimateChangeCcc = QLineEdit(dialog)
        adjustment = RationalClimateAdjustment(dialog)
        adjustment.select(restored, None, analysis)
        self.assertIn('kriging', dialog.txtClimateChangeCcc.toolTip())
        with self.assertRaises(ValueError):
            validate_climate_selection(dict(record, estimated_fraction=.8))
        with self.assertRaises(ValueError):
            validate_climate_selection(dict(record, spatial_cv_rmse_percent=float('nan')))

    def test_real_task_calculates_six_alternatives_without_a_coverage_notice_box(self):
        mask = gdal.Open(str(cc.BUNDLED_CATALOGUE.parent / 'completed/coverage_mask.tif'))
        row, col = map(int, np.argwhere(mask.ReadAsArray() == 2)[20])
        x, dx, _, y, _, dy = mask.GetGeoTransform()
        x0, x1 = x+(col+.2)*dx, x+(col+.8)*dx
        y0, y1 = y+(row+.8)*dy, y+(row+.2)*dy
        geometry = ogr.CreateGeometryFromWkt(f'POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')
        geographic = mask.GetSpatialRef().Clone()
        geographic.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        geometry.Transform(osr.CoordinateTransformation(geographic, self.ref))
        analysis = SimpleNamespace(geometry_wkb=bytes(geometry.ExportToWkb()), crs_wkt=self.ref.ExportToWkt(),
            area_m2=geometry.GetArea(), cell_width=500., cell_height=500.)
        task = ClimateAlternativesTask(analysis, 100, [(s,h) for s in cc.SCENARIOS for h in cc.HORIZONS],
            self.folder / 'cache', self.folder / 'results', lambda *args: None)
        with patch('socket.create_connection', side_effect=AssertionError('Offline only')):
            self.assertTrue(task.run(), task.error)
        for record in task.records:
            self.assertNotIn('error', record, record)
            self.assertAlmostEqual(record['valid_fraction'], 1.)
            self.assertAlmostEqual(record['estimated_fraction'], 1.)
            self.assertEqual(record['official_fraction'], 0.)
            self.assertIn('100,00 %', cc.coverage_notice(record))
            validate_climate_selection(record)
        owner = QDialog(); owner.analysis = analysis
        owner.query = SimpleNamespace(period=100, rational_context=None); owner._surface_valid = True
        panel = ClimateCedexPanel(owner, owner); self.addCleanup(panel.dispose)
        panel.set_link(lambda:100, lambda record: None, lambda:None)
        panel._task = task; panel._calculated(task, True); panel.table.selectRow(0)
        self.assertFalse(hasattr(panel, 'coverage'))
        self.assertTrue(panel.status.isHidden())
        self.assertIn('no datos oficiales', panel.table.item(0, 2).toolTip())
        self.assertIn('kriging', panel.table.item(0, 2).toolTip())
        self.assertTrue(panel.apply.isEnabled())

    def test_corrupt_extension_is_rejected_without_network(self):
        root = self.folder / 'bundle'
        shutil.copytree(cc.BUNDLED_CATALOGUE.parent, root)
        (root / 'completed/coverage_mask.tif').write_bytes(b'corrupt')
        with patch.object(cc, 'BUNDLED_CATALOGUE', root / 'catalogue.json'), \
             patch('socket.create_connection', side_effect=AssertionError('Offline only')):
            with self.assertRaisesRegex(ValueError, '(?i)reinstala'):
                extension.resolve_operational_sources('RCP4.5', '2011-2040', 100)
