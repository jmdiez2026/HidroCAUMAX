"""CEDEX catalogue, Ccc mathematics, explicit selection and editable basin crop."""
import math
import os
import json
import shutil
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import gdal, ogr, osr
from qgis.PyQt.QtWidgets import QDialog, QLineEdit
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsProject, QgsApplication
from test_rational_basin import _app

from caumax_consulta import climate_cedex as cc
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.climate_cedex_panel import ClimateAlternativesTask, ClimateCedexPanel, OWNER
from caumax_consulta.crop_edit import prepare_edited_clip, read_edit_grid
from caumax_consulta.po_clip import clip_po_to_basin
from caumax_consulta.rational_climate import RationalClimateAdjustment, corrected_precipitation, validate_climate_selection


class ClimateCedexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.ref = osr.SpatialReference()
        self.ref.ImportFromEPSG(25830)
        self.ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.project = QgsProject.instance()
        self.project.clear()
        self.addCleanup(self.project.clear)

    def raster(self, name, values, unit='%', gt=(0, 500, 0, 1000, 0, -500)):
        path = self.folder / (name + '.tif')
        values = np.asarray(values, dtype=np.float64)
        ds = gdal.GetDriverByName('GTiff').Create(str(path), values.shape[1], values.shape[0],
                                               1, gdal.GDT_Float64)
        ds.SetProjection(self.ref.ExportToWkt())
        ds.SetGeoTransform(gt)
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999.)
        band.SetUnitType(unit)
        band.WriteArray(values)
        band = ds = None
        return path

    def basin(self, bounds=(0, 500, 750, 1000)):
        x0, y0, x1, y1 = bounds
        geom = ogr.CreateGeometryFromWkt(
            f'POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')
        return SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),
            crs_wkt=self.ref.ExportToWkt(), area_m2=geom.GetArea(), cell_width=25, cell_height=25)

    def selection(self, analysis, factor=1.2, period=100):
        return dict(factor=factor, period=period, rcp='RCP4.5', horizon='2011-2040',
                    fingerprint=basin_fingerprint(analysis), valid_fraction=1.,
                    sources=[str(self.folder / ('source' + str(t) + '.asc'))
                             for t, _ in cc.period_anchors(period)], edited=False)

    def factor_grid(self, values=((-10, 20),)):
        src = self.raster('official', values)
        path = cc.factor_raster([(str(src), 1.)], self.folder / 'factor.tif',
                               period=100, rcp='RCP4.5', horizon='2011-2040')
        return src, path

    def test_exact_catalogue_keys_and_log_period_interpolation(self):
        names = {cc.cedex_filename(s, h, t) for s in cc.SCENARIOS
                 for h in cc.HORIZONS for t in cc.PERIODS}
        self.assertEqual(len(names), 24)
        self.assertIn('asr45202010', names)
        self.assertIn('asr8520801_3', names)
        self.assertEqual(cc.period_anchors(100), ((100, 1.),))
        anchors = cc.period_anchors(math.sqrt(1000.))
        self.assertEqual([t for t, _ in anchors], [10, 100])
        self.assertAlmostEqual(anchors[0][1], .5)
        self.assertAlmostEqual(anchors[1][1], .5)
        for t in (2, 5, 1001, float('nan')):
            with self.assertRaises(ValueError):
                cc.period_anchors(t)

    def test_percent_and_weighted_intersection(self):
        analysis = self.basin()
        source, path = self.factor_grid()
        before = source.read_bytes()
        result = cc.factor_statistics(analysis, path)
        self.assertAlmostEqual(result['factor'], (0.9*250000 + 1.2*125000)/375000)
        self.assertAlmostEqual(result['valid_fraction'], 1.)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(cc.percent_factor(-10), .9)
        self.assertEqual(cc.percent_factor(0), 1.)
        with self.assertRaises(ValueError):
            cc.percent_factor(-100)

    def test_all_24_real_official_layers_calculate_with_network_blocked(self):
        cache = self.folder / 'unused-online-cache'
        seen = set()
        with patch('urllib.request.urlopen', side_effect=AssertionError('Network forbidden')), \
             patch('socket.create_connection', side_effect=AssertionError('Network forbidden')):
            for rcp in cc.SCENARIOS:
                for horizon in cc.HORIZONS:
                    for period in cc.PERIODS:
                        with self.subTest(rcp=rcp, horizon=horizon, period=period):
                            sources = cc.resolve_sources(None, cache, rcp, horizon, period)
                            seen.add(sources[0][0])
                            original = gdal.Open(sources[0][0])
                            raw = original.ReadAsArray().astype(np.float64)
                            nodata = original.GetRasterBand(1).GetNoDataValue()
                            output = self.folder / (cc.cedex_filename(rcp, horizon, period) + '.tif')
                            cc.factor_raster(sources, output, period=period, rcp=rcp, horizon=horizon)
                            result = gdal.Open(str(output))
                            valid = raw != nodata
                            self.assertTrue(valid.any())
                            np.testing.assert_array_equal(result.ReadAsArray()[valid], 1. + raw[valid] / 100.)
                            self.assertTrue(np.all(result.ReadAsArray()[~valid] == -9999.))
                            self.assertEqual(result.GetGeoTransform(), original.GetGeoTransform())
                            self.assertTrue(result.GetSpatialRef().IsSame(original.GetSpatialRef()))
                            original = result = None
        self.assertEqual(len(seen), 24)
        self.assertFalse(cache.exists())

    def test_real_offline_alternative_task_uses_the_basin_without_downloading(self):
        source = cc.official_raster(None, 'RCP4.5', '2011-2040', 100)
        dataset = gdal.Open(source)
        values = dataset.ReadAsArray()
        row, col = map(int, np.argwhere(values != dataset.GetRasterBand(1).GetNoDataValue())[0])
        x, dx, _, y, _, dy = dataset.GetGeoTransform()
        x0, x1 = x + (col + .2) * dx, x + (col + .8) * dx
        y0, y1 = y + (row + .8) * dy, y + (row + .2) * dy
        geometry = ogr.CreateGeometryFromWkt(
            f'POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')
        geographic = dataset.GetSpatialRef().Clone()
        geographic.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        geometry.Transform(osr.CoordinateTransformation(geographic, self.ref))
        analysis = SimpleNamespace(geometry_wkb=bytes(geometry.ExportToWkb()),
            crs_wkt=self.ref.ExportToWkt(), area_m2=geometry.GetArea(), cell_width=25., cell_height=25.)
        expected = 1. + float(values[row, col]) / 100.
        dataset = None
        task = ClimateAlternativesTask(analysis, 100, [('RCP4.5', '2011-2040')],
            self.folder / 'cache', self.folder / 'results', lambda *args: None)
        with patch('urllib.request.urlopen', side_effect=AssertionError('Network forbidden')), \
             patch('socket.create_connection', side_effect=AssertionError('Network forbidden')):
            self.assertTrue(task.run(), task.error)
        self.assertEqual(len(task.records), 1)
        self.assertNotIn('error', task.records[0], task.records[0])
        self.assertAlmostEqual(task.records[0]['factor'], expected)
        self.assertTrue(Path(task.records[0]['path']).is_file())

    def test_offline_catalogue_missing_incomplete_or_corrupt_fails_without_network(self):
        original_root = cc.BUNDLED_CATALOGUE.parent
        for defect in ('missing_catalogue', 'incomplete', 'missing_raster', 'corrupt_raster', 'missing_prj'):
            with self.subTest(defect=defect):
                root = self.folder / defect
                shutil.copytree(original_root, root)
                manifest = root / 'catalogue.json'
                content = json.loads(manifest.read_text(encoding='utf-8'))
                first = content['rasters'][0]
                if defect == 'missing_catalogue':
                    manifest.unlink()
                elif defect == 'incomplete':
                    content['rasters'].pop()
                    manifest.write_text(json.dumps(content), encoding='utf-8')
                elif defect == 'missing_raster':
                    (root / first['path']).unlink()
                elif defect == 'corrupt_raster':
                    (root / first['path']).write_bytes(b'Not a CEDEX raster')
                else:
                    (root / first['source']['prj_path']).unlink()
                with patch.object(cc, 'BUNDLED_CATALOGUE', manifest), \
                     patch('urllib.request.urlopen', side_effect=AssertionError('Network forbidden')):
                    with self.assertRaisesRegex(ValueError, '(?i)reinstala'):
                        cc.resolve_sources(None, self.folder / 'cache', 'RCP4.5', '2011-2040', 10)

    def test_complete_official_catalogue_preserves_significant_values_and_covers_same_domain(self):
        expected_mask = None
        with patch('urllib.request.urlopen', side_effect=AssertionError('Network forbidden')):
            for rcp in cc.SCENARIOS:
                for horizon in cc.HORIZONS:
                    for period in cc.PERIODS:
                        significant = gdal.Open(cc.official_raster(None, rcp, horizon, period))
                        complete = gdal.Open(cc.official_raster(None, rcp, horizon, period, all_mean=True))
                        a, b = significant.ReadAsArray(), complete.ReadAsArray()
                        valid, full = a != -9999., b != -9999.
                        self.assertEqual(significant.GetGeoTransform(), complete.GetGeoTransform())
                        self.assertTrue(significant.GetSpatialRef().IsSame(complete.GetSpatialRef()))
                        np.testing.assert_array_equal(a[valid], b[valid])
                        self.assertEqual(int(full.sum()), 3653)
                        if expected_mask is None:
                            expected_mask = full
                        np.testing.assert_array_equal(full, expected_mask)

    def test_complete_mean_coverage_warns_and_survives_selection_without_spatial_filling(self):
        significant = self.raster('significant', [[10., -9999.]])
        complete = self.raster('complete', [[10., -10.]])
        analysis = self.basin((0, 500, 1000, 1000))
        destination = self.folder / 'complete-factor.tif'
        args = dict(period=100, rcp='RCP4.5', horizon='2011-2040')
        cc.factor_raster([(str(complete), 1.)], destination, data_basis='official_mean_complete', **args)
        result = cc.complete_factor_statistics(analysis, destination, [(str(significant), 1.)], **args)
        self.assertAlmostEqual(result['factor'], 1.)
        self.assertAlmostEqual(result['valid_fraction'], 1.)
        self.assertAlmostEqual(result['significant_fraction'], .5)
        self.assertAlmostEqual(result['non_significant_fraction'], .5)
        self.assertIn('50,00 %', cc.coverage_notice(result))
        result.update(args, fingerprint=basin_fingerprint(analysis), sources=[str(complete)])
        selected = validate_climate_selection(result)
        self.assertEqual(selected['non_significant_fraction'], .5)
        with self.assertRaises(ValueError):
            validate_climate_selection(dict(result, non_significant_fraction=.8))
        clipped = self.folder / 'complete-crop.tif'
        clip_po_to_basin(str(destination), analysis.geometry_wkb, analysis.crs_wkt, clipped, kind='ccc')
        crop = gdal.Open(str(clipped))
        self.assertEqual(crop.GetMetadataItem('HIDROCAUMAX_CCC_DATA_BASIS'), 'official_mean_complete')
        crop = None

    def test_missing_complete_catalogue_cannot_fall_back_to_network_or_invented_values(self):
        root = self.folder / 'offline'
        shutil.copytree(cc.BUNDLED_CATALOGUE.parent, root)
        (root / 'all_mean/catalogue.json').unlink()
        with patch.object(cc, 'BUNDLED_CATALOGUE', root / 'catalogue.json'), \
             patch('urllib.request.urlopen', side_effect=AssertionError('Network forbidden')):
            with self.assertRaisesRegex(ValueError, '(?i)reinstala'):
                cc.resolve_complete_sources('RCP4.5', '2011-2040', 100)

    def test_complete_means_work_without_any_significant_cell_but_not_outside_official_coverage(self):
        analysis = self.basin()
        significant = self.raster('empty-significant', [[-9999., -9999.]])
        complete = self.raster('mean-only', [[20., 20.]])
        args = dict(period=100, rcp='RCP4.5', horizon='2011-2040')
        target = self.folder / 'mean-only-factor.tif'
        cc.factor_raster([(str(complete), 1.)], target, **args)
        result = cc.complete_factor_statistics(analysis, target, [(str(significant), 1.)], **args)
        self.assertAlmostEqual(result['factor'], 1.2)
        self.assertEqual(result['significant_fraction'], 0.)
        self.assertEqual(result['non_significant_fraction'], 1.)
        outside = self.basin((2000, 500, 3000, 1000))
        with self.assertRaises(ValueError):
            cc.complete_factor_statistics(outside, target, [(str(significant), 1.)], **args)

    def test_manual_official_directory_remains_available_without_the_bundle(self):
        source = self.raster('asr452020100', [[10., 20.]])
        with patch.object(cc, 'BUNDLED_CATALOGUE', self.folder / 'absent.json'), \
             patch('urllib.request.urlopen', side_effect=AssertionError('Network forbidden')):
            self.assertEqual(cc.resolve_sources(self.folder, None, 'RCP4.5', '2011-2040', 100),
                             [(str(source.resolve()), 1.)])

    def test_interpolation_combines_cells_and_intersects_valid_masks(self):
        source_a = self.raster('ten', [[-20, 10, 30, -9999]])
        source_b = self.raster('hundred', [[20, 30, -9999, 0]])
        period = math.sqrt(1000.)
        weights = cc.period_anchors(period)
        path = cc.factor_raster([(str(source_a), weights[0][1]),
                                (str(source_b), weights[1][1])], self.folder / 'mid.tif',
                                period=period, rcp='RCP8.5', horizon='2071-2100')
        ds = gdal.Open(str(path))
        np.testing.assert_allclose(ds.ReadAsArray(), [[1., 1.2, -9999, -9999]])
        self.assertEqual(ds.GetRasterBand(1).GetUnitType(), '1')
        with self.assertRaisesRegex(ValueError, 'no contiene valores válidos en esta cuenca'):
            cc.factor_statistics(self.basin(bounds=(1000, 500, 1500, 1000)), path)
        ds = None

    def test_tiny_basin_crop_and_edit_preserve_source(self):
        source, path = self.factor_grid()
        before = path.read_bytes()
        analysis = self.basin((10, 990, 20, 1000))
        crop = self.folder / 'tiny.tif'
        clip_po_to_basin(path, analysis.geometry_wkb, analysis.crs_wkt, crop, kind='ccc')
        grid = read_edit_grid(crop, path, 'ccc', basin_fingerprint(analysis))
        self.assertTrue(grid.valid[0, 0])
        self.assertAlmostEqual(grid.physical(0, 0), .9)
        result = prepare_edited_clip(analysis, grid, {(0, 0): 1.3}, self.folder / 'edit.tif')
        self.assertAlmostEqual(result['mean_mm'], 1.3)
        self.assertEqual(path.read_bytes(), before)
        self.assertAlmostEqual(cc.factor_statistics(analysis, path)['factor'], .9)

    def test_rational_factor_is_single_reversible_and_never_compounded(self):
        dialog = QDialog()
        for name, value in (('txtRainfall', '100'), ('txtRainfallCorrection', '0.8'),
                            ('txtCorrectedRainfall', '80.00'), ('txtClimateChangeCcc', '0,00')):
            setattr(dialog, name, QLineEdit(value, dialog))
        adjustment = RationalClimateAdjustment(dialog)
        self.assertEqual(adjustment.factor, 1.)
        adjustment.update_corrected(True)
        self.assertEqual(dialog.txtCorrectedRainfall.text(), '80.00')
        analysis = self.basin()
        adjustment.select(self.selection(analysis), 'basis', analysis)
        adjustment.update_corrected(True)
        adjustment.update_corrected(True)
        self.assertAlmostEqual(float(dialog.txtCorrectedRainfall.text()), 96.)
        self.assertEqual(dialog.txtClimateChangeCcc.text(), '20,00')
        self.assertEqual(dialog.txtRainfall.text(), '100')
        self.assertEqual(dialog.txtRainfallCorrection.text(), '0.8')
        adjustment.select(self.selection(analysis, .9), 'basis', analysis)
        adjustment.update_corrected(True)
        self.assertAlmostEqual(float(dialog.txtCorrectedRainfall.text()), 72.)
        original = {10: 70., 100: 100.}
        self.assertEqual(adjustment.scaled_series(original), {10: 63., 100: 90.})
        self.assertEqual(original, {10: 70., 100: 100.})
        adjustment.reset()
        self.assertEqual(dialog.txtCorrectedRainfall.text(), '80.00')
        self.assertEqual(dialog.txtClimateChangeCcc.text(), '0,00')
        self.assertEqual(corrected_precipitation(100, .8, 1), 80)
        dialog.close()

    def test_persisted_selection_validation(self):
        data = self.selection(self.basin())
        self.assertEqual(validate_climate_selection(data), data)
        for factor in (0, -1, True, None, float('nan')):
            with self.subTest(factor=factor), self.assertRaises(ValueError):
                validate_climate_selection(dict(data, factor=factor))

    def test_saved_climate_is_not_presented_as_live_or_reset_without_native_calculation(self):
        owner = QDialog()
        owner.analysis = self.basin()
        historical = self.selection(owner.analysis)
        owner.query = SimpleNamespace(period=100, rational_context={'flow_result': {'climate_change': historical}})
        owner._surface_valid = True
        ready, current, applied = [False], [None], []
        panel = ClimateCedexPanel(owner, owner)
        self.addCleanup(panel.dispose)
        panel.set_link(lambda: 100, applied.append, lambda: current[0], lambda: ready[0])
        self.assertFalse(hasattr(panel, 'applied'))
        self.assertFalse(panel.reset.isEnabled())
        self.assertFalse(panel.apply.isEnabled())
        self.assertIn('Calcular variables intermedias', panel.apply.toolTip())
        ready[0] = True
        panel.refresh_context()
        self.assertFalse(panel.reset.isEnabled())
        current[0] = historical
        panel.refresh_context()
        self.assertTrue(panel.reset.isEnabled())
        self.assertFalse(applied)

    def test_panel_comparison_never_applies_until_explicit_single_selection(self):
        analysis = self.basin()
        owner = QDialog()
        owner.analysis = analysis
        owner.query = SimpleNamespace(period=100, rational_context=None)
        owner._surface_valid = True
        owner._clip_buffer_metres = lambda: 0
        applied = []
        selection = [None]
        panel = ClimateCedexPanel(owner, owner)
        self.addCleanup(panel.dispose)
        panel.set_link(lambda: owner.query.period,
                       lambda record: (applied.append(record), selection.__setitem__(0, record)),
                       lambda: selection[0])
        self.assertEqual(len(panel._alternatives()), 6)
        source = self.raster('percentage', [[-10, 20]])
        task = ClimateAlternativesTask(analysis, 100, panel._alternatives(),
            self.folder / 'cache', self.folder / 'results', panel._calculated)
        panel._task = task
        with patch('caumax_consulta.climate_cedex_panel.resolve_operational_sources', return_value=([(str(source), 1.)], dict(spatial_methods=['ordinary_kriging'], spatial_cv_rmse_percent=2., spatial_max_distance_km=35.))), \
             patch('caumax_consulta.climate_cedex_panel.resolve_complete_sources', return_value=[(str(source), 1.)]), \
             patch('caumax_consulta.climate_cedex_panel.resolve_sources',
                   return_value=[(str(source), 1.)]):
            self.assertTrue(task.run(), task.error)
        panel._calculated(task, True)
        self.assertEqual(panel.table.rowCount(), 6)
        self.assertEqual(panel.table.columnCount(), 4)
        self.assertEqual([panel.table.horizontalHeaderItem(i).text()
                          for i in range(panel.table.columnCount())],
                         ['RCP', 'Horizonte', 'Ccc (%)', 'Área válida (%)'])
        first = panel._records[0]
        self.assertAlmostEqual(first['delta_percent'], 100 * (first['factor'] - 1))
        self.assertEqual(panel.table.item(0, 2).text(),
                         f"{first['delta_percent']:.2f}".replace('.', ','))
        self.assertNotEqual(panel.table.item(0, 2).text(),
                            f"{first['factor']:.2f}".replace('.', ','))
        self.assertIn('multiplicador interno', panel.table.item(0, 2).toolTip())
        self.assertTrue(panel.status.isHidden())
        self.assertFalse(hasattr(panel, 'coverage'))
        self.assertEqual(applied, [])
        self.assertFalse(panel.apply.isEnabled())
        panel.table.selectRow(4)
        self.assertTrue(panel.apply.isEnabled())
        panel._apply()
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]['rcp'], 'RCP8.5')
        self.assertEqual(applied[0]['horizon'], '2041-2070')
        self.assertEqual(len([l for l in self.project.mapLayers().values()
                             if l.customProperty(OWNER, '')]), 1)
        self.assertTrue(panel.clip.isEnabled())
        panel._reset()
        self.assertIsNone(applied[-1])
        self.assertFalse(panel.clip.isEnabled())
        owner.query.period = 25
        panel.refresh_context()
        self.assertEqual(panel.table.rowCount(), 0)
        self.assertFalse(panel.apply.isEnabled())

    def test_climate_layer_tools_share_one_row_directly_under_the_table(self):
        from qgis.PyQt.QtGui import QFont
        from qgis.PyQt.QtWidgets import QBoxLayout
        owner = QDialog()
        font = QFont('Segoe UI')
        font.setPixelSize(12)
        owner.setFont(font)
        owner.query = SimpleNamespace(period=100, rational_context=None)
        owner.analysis = None
        owner._surface_valid = True
        owner.resize(660, 340)
        owner.show()
        self.addCleanup(owner.close)
        panel = ClimateCedexPanel(owner, owner)
        self.addCleanup(panel.dispose)
        panel.setGeometry(0, 0, 640, 300)
        panel.show()
        self.app.processEvents()
        panel.tool_row.activate()
        self.app.processEvents()
        controls = (panel.clip, panel.export, panel.edit)
        self.assertEqual([panel.tool_row.itemAt(index).widget() for index in range(3)],
                         list(controls))
        self.assertEqual([button.text() for button in controls], ['Recortar', 'Exportar', 'Editar ráster'])
        self.assertFalse(hasattr(panel, 'buffer'))
        self.assertFalse(hasattr(panel, 'ramp'))
        self.assertEqual(panel.catalogue_note.text(),
                         'Tasas de cambio de cuantil por Cambio Climático (Ccc) del CEDEX (SQRT, alfa=0,10)')
        self.assertLess(panel.layout().indexOf(panel.catalogue_note),
                        panel.layout().indexOf(panel.progress))
        heights = {widget.height() for widget in controls}
        self.assertEqual(len(heights), 1)
        self.assertGreaterEqual(next(iter(heights)), 24)
        for button in controls:
            self.assertFalse(button.icon().isNull())
            self.assertEqual(button.iconSize().width(), 16)
            self.assertEqual(button.iconSize().height(), 16)
        self.assertEqual(len({widget.y() for widget in controls}), 1)
        self.assertTrue(all(left.geometry().right() < right.geometry().left()
                            for left, right in zip(controls, controls[1:])))
        directions = set()
        for pixels, width in ((12, 1400), (12, 470), (12, 365), (20, 365), (12, 1400)):
            font.setPixelSize(pixels)
            owner.setFont(font)
            self.app.processEvents()
            panel.resize(width, panel.sizeHint().height())
            self.app.processEvents()
            self.app.processEvents()
            self.assertEqual(panel.layer_tools.x(), panel.table.x())
            self.assertEqual(panel.layer_tools.y(), panel.table.geometry().bottom() + 5)
            self.assertLessEqual(panel.edit.geometry().right(), panel.layer_tools.width())
            self.assertLess(panel.layer_tools.geometry().right(), panel.width())
            direction = panel._comparison_layout.direction()
            directions.add(direction)
            if direction == QBoxLayout.LeftToRight:
                self.assertGreater(panel.application_controls.x(), panel.layer_tools.geometry().right())
            else:
                self.assertGreater(panel.application_controls.y(), panel.layer_tools.geometry().bottom())
        self.assertEqual(directions, {QBoxLayout.LeftToRight, QBoxLayout.TopToBottom})

    def test_catalogue_method_can_be_omitted_from_the_note(self):
        owner = QDialog()
        panel = ClimateCedexPanel(owner, owner, show_catalogue_method=False)
        self.addCleanup(panel.dispose)
        self.assertEqual(panel.catalogue_note.text(),
                         'Tasas de cambio de cuantil por Cambio Climático (Ccc) del CEDEX')

    def test_free_basin_application_buttons_share_a_row_with_complete_labels(self):
        from qgis.PyQt.QtGui import QFont

        for pixels, sizes in ((12, ((420, False), (900, False), (395, False))),
                              (20, ((680, False), (460, True), (750, False)))):
            owner = QDialog()
            font = QFont('Segoe UI')
            font.setPixelSize(pixels)
            owner.setFont(font)
            owner.analysis = None
            owner.resize(1000, 900)
            owner.show()
            self.addCleanup(owner.close)
            panel = ClimateCedexPanel(owner, owner, inline_application=True)
            self.addCleanup(panel.dispose)
            panel.show()
            QTest.qWait(20)
            apply, reset = panel.apply, panel.reset
            for width, wrapped in sizes:
                with self.subTest(pixels=pixels, width=width):
                    panel.resize(width, panel.sizeHint().height())
                    self.app.processEvents()
                    self.assertEqual(apply.height(), reset.height())
                    self.assertEqual(apply.y(), reset.y())
                    self.assertLess(apply.geometry().right(), reset.x())
                    for button, label in ((apply, 'Aplicar Ccc al Método Racional'),
                                          (reset, 'Restaurar Ccc = 0,00 %')):
                        self.assertEqual(button.text().replace('\n', ' '), label)
                        self.assertEqual('\n' in button.text(), wrapped)
                        metrics = button.fontMetrics()
                        self.assertGreater(button.width(), max(map(metrics.horizontalAdvance,
                                                                   button.text().splitlines())))
                        self.assertGreaterEqual(button.height(), metrics.height() + (metrics.lineSpacing() if wrapped else 0))
                        self.assertLess(button.geometry().right(), panel.application_controls.width())

    def test_snczi_mode_shows_the_comparison_without_rational_or_layer_actions(self):
        owner = QDialog()
        owner.query = SimpleNamespace(period=100, rational_context=None)
        owner.analysis = None
        owner._surface_valid = True
        panel = ClimateCedexPanel(owner, owner, rational_application=False)
        self.addCleanup(panel.dispose)
        owner.show()
        panel.show()
        self.app.processEvents()

        self.assertTrue(panel.isVisible())
        self.assertTrue(panel.table.isVisible())
        self.assertTrue(panel.application_controls.isHidden())
        self.assertTrue(panel.layer_tools.isHidden())
        self.assertTrue(panel.catalogue_note.isVisible())
        self.assertIsNone(panel._apply_handler)

    def test_automatic_changes_coalesce_cancel_obsolete_work_and_stop_on_dispose(self):
        owner = QDialog()
        owner.analysis = self.basin()
        owner.query = SimpleNamespace(period=100, rational_context=None)
        owner._surface_valid = True
        tasks, applied = [], []
        manager = SimpleNamespace(addTask=lambda task: (tasks.append(task), 1)[1])
        with patch.object(QgsApplication, 'taskManager', return_value=manager), \
             patch('caumax_consulta.climate_cedex_panel.results_directory', return_value=self.folder):
            panel = ClimateCedexPanel(owner, owner)
            self.addCleanup(panel.dispose)
            panel.set_link(lambda: owner.query.period, applied.append, lambda: None)
            QTest.qWait(350)
            self.assertEqual(len(tasks), 1)
            first = tasks[0]
            self.assertEqual(len(first.alternatives), 6)
            self.assertTrue(panel.scenarios['RCP4.5'].isEnabled())
            panel.horizons['2011-2040'].setChecked(False)
            panel.horizons['2041-2070'].setChecked(False)
            panel.scenarios['RCP4.5'].setChecked(False)
            self.assertTrue(first.isCanceled())
            QTest.qWait(350)
            self.assertEqual(len(tasks), 2)
            latest = tasks[-1]
            self.assertEqual(latest.alternatives, (('RCP8.5', '2071-2100'),))
            with patch.object(first, 'discard') as discard:
                panel._calculated(first, True)
                discard.assert_called_once()
            self.assertIs(panel._task, latest)
            owner.query.period = 25
            panel.refresh_context()
            self.assertTrue(latest.isCanceled())
            QTest.qWait(350)
            self.assertEqual(len(tasks), 3)
            self.assertEqual(tasks[-1].period, 25)
            owner.analysis = self.basin((0, 500, 500, 1000))
            panel.refresh_context()
            QTest.qWait(350)
            self.assertEqual(len(tasks), 4)
            self.assertNotEqual(tasks[-1].fingerprint, first.fingerprint)
            owner.analysis.cell_width = owner.analysis.cell_height = 5
            panel.refresh_context()
            QTest.qWait(350)
            self.assertEqual(len(tasks), 5)
            owner._resolution_pending = True
            panel.refresh_context()
            self.assertTrue(tasks[-1].isCanceled())
            QTest.qWait(350)
            self.assertEqual(len(tasks), 5)
            owner._resolution_pending = False
            panel.refresh_context()
            panel.dispose()
            QTest.qWait(350)
            self.assertEqual(len(tasks), 5)
            self.assertEqual(applied, [])

    def test_queued_progress_is_bound_to_the_current_task_and_panel_lifetime(self):
        from qgis.PyQt import sip
        manager = SimpleNamespace(addTask=lambda task: 1)
        with patch.object(QgsApplication, 'taskManager', return_value=manager), \
                patch('caumax_consulta.climate_cedex_panel.results_directory', return_value=self.folder):
            owner = QDialog()
            owner.analysis = self.basin()
            owner.query = SimpleNamespace(period=100, rational_context=None)
            owner._surface_valid = True
            panel = ClimateCedexPanel(owner, owner)
            panel.set_link(lambda: owner.query.period, lambda record: None, lambda: None)
            panel._calculate()
            old = panel._task
            old.progressChanged.emit(60.)
            owner.query.period = 25
            panel._calculate()
            current = panel._task
            self.assertIsNot(old, current)
            current.progressChanged.emit(38.)
            old.progressChanged.emit(95.)
            self.app.processEvents()
            self.assertEqual(panel.progress.value(), 38)
            # A queued notification may outlive both the calculation and its
            # parent dialog. The task manager can still own the QgsTask.
            current.progressChanged.emit(99.)
            panel.dispose()
            sip.delete(owner)
            self.assertTrue(sip.isdeleted(panel))
            for task in (old, current):
                self.assertEqual(task.receivers(task.progressChanged), 0)
                task.progressChanged.emit(100.)
                task.finished(False)
            self.app.processEvents()

    def test_automatic_results_stable_empty_selection_and_compact_native_layout(self):
        from caumax_consulta.basin_dialog import BLUE_BUTTON_STYLE
        from qgis.PyQt.QtGui import QFont
        owner = QDialog()
        font = QFont('Segoe UI')
        font.setPixelSize(12)
        owner.setFont(font)
        owner.setStyleSheet(BLUE_BUTTON_STYLE)
        owner.analysis = self.basin()
        owner.query = SimpleNamespace(period=100, rational_context=None)
        owner._surface_valid = True
        tasks = []
        manager = SimpleNamespace(addTask=lambda task: (tasks.append(task), 1)[1])
        source = self.raster('automatic_percent', [[10, 20]])
        with patch.object(QgsApplication, 'taskManager', return_value=manager), \
             patch('caumax_consulta.climate_cedex_panel.results_directory', return_value=self.folder), \
             patch('caumax_consulta.climate_cedex_panel.resolve_sources', return_value=[(str(source), 1.)]), \
             patch('caumax_consulta.climate_cedex_panel.resolve_operational_sources', return_value=([(str(source), 1.)], dict(spatial_methods=['ordinary_kriging'], spatial_cv_rmse_percent=2., spatial_max_distance_km=35.))), \
             patch('caumax_consulta.climate_cedex_panel.resolve_complete_sources', return_value=[(str(source), 1.)]):
            panel = ClimateCedexPanel(owner, owner)
            self.addCleanup(panel.dispose)
            panel.resize(470, panel.sizeHint().height())
            panel.show()
            QTest.qWait(350)
            task = tasks[-1]
            self.assertTrue(task.run(), task.error)
            panel._calculated(task, True)
            QTest.qWait(500)
            self.assertEqual(len(tasks), 1)  # No repeated background polling calculations.
            self.assertEqual(panel.table.rowCount(), 6)
            self.assertEqual(panel.table.verticalScrollBar().maximum(), 0)
            self.assertEqual(len({box.y() for box in panel.horizons.values()}), 1)
            self.assertEqual(panel.table.horizontalScrollBar().maximum(), 0)
            self.assertFalse(hasattr(panel, 'calculate'))
            self.assertFalse(hasattr(panel, 'cancel'))
            self.assertNotIn('(RCP y Horizonte)', panel.application_hint.text())
            self.assertFalse(hasattr(panel, 'applied'))
            requested_height = panel.apply.height()
            font.setPointSizeF(8.)
            owner.setFont(font)  # Font change when QGIS fits the rainfall tab.
            owner.show()
            QTest.qWait(50)
            self.assertEqual(panel.apply.minimumHeight(), requested_height)
            self.assertEqual(panel.apply.maximumHeight(), requested_height)
            self.assertEqual(panel.table.item(0, 0).textAlignment(), int(Qt.AlignCenter))
            self.assertEqual(panel.table.item(0, 2).textAlignment(), int(Qt.AlignCenter))
            for box in panel.scenarios.values():
                box.setChecked(False)
            QTest.qWait(350)
            self.assertEqual(len(tasks), 1)
            self.assertEqual(panel.table.rowCount(), 0)
            self.assertFalse(panel.apply.isEnabled())
            panel.scenarios['RCP4.5'].setChecked(True)
            QTest.qWait(350)
            self.assertEqual(len(tasks), 2)
            tasks[-1].error = 'Error de prueba'
            panel._calculated(tasks[-1], False)
            QTest.qWait(500)
            self.assertEqual(len(tasks), 2)  # Failed data are not retried endlessly.
            self.assertIn('Error de prueba', panel.status.text())


    def test_selected_layer_crop_export_and_edit_preserve_default_buffer_and_style(self):
        from caumax_consulta.climate_cedex_style import DEFAULT_RAMP
        from caumax_consulta.po_clip import BUFFER_BAND_PROPERTY, CLIP_VIEW_FILES_PROPERTY, clip_layer_path
        analysis = self.basin()
        owner = QDialog()
        owner.analysis = analysis
        owner.query = SimpleNamespace(period=100, rational_context=None)
        owner._surface_valid = True
        owner._clip_buffer_metres = lambda: 100
        owner.iface = SimpleNamespace(mapCanvas=lambda: None)
        applied, current = [], [None]
        panel = ClimateCedexPanel(owner, owner)
        self.addCleanup(panel.dispose)
        panel.set_link(lambda: owner.query.period,
                       lambda record: (applied.append(record), current.__setitem__(0, record)),
                       lambda: current[0])
        source = self.raster('official_percent', [[-10, 20], [5, 15]])
        original = source.read_bytes()
        task = ClimateAlternativesTask(analysis, 100, panel._alternatives(),
            self.folder / 'cache', self.folder / 'results', panel._calculated)
        panel._task = task
        with patch('caumax_consulta.climate_cedex_panel.resolve_operational_sources', return_value=([(str(source), 1.)], dict(spatial_methods=['ordinary_kriging'], spatial_cv_rmse_percent=2., spatial_max_distance_km=35.))), \
             patch('caumax_consulta.climate_cedex_panel.resolve_complete_sources', return_value=[(str(source), 1.)]), \
             patch('caumax_consulta.climate_cedex_panel.resolve_sources',
                   return_value=[(str(source), 1.)]):
            self.assertTrue(task.run(), task.error)
        task.finished(True)
        panel.table.selectRow(0)
        panel._apply()
        self.assertEqual(len(applied), 1)
        self.assertIsNotNone(panel._active)
        selected_path = Path(panel._active['path'])
        factor_original = selected_path.read_bytes()
        selected_identity = (current[0]['rcp'], current[0]['horizon'])
        other_values = [record['factor'] for record in panel._records[1:]]
        tasks = []
        manager = SimpleNamespace(addTask=lambda task: (tasks.append(task), 1)[1])
        with patch.object(QgsApplication, 'taskManager', return_value=manager), \
             patch('caumax_consulta.climate_cedex_panel.results_directory', return_value=self.folder), \
             patch('caumax_consulta.boundary_layers.storage_directory', return_value=self.folder), \
             patch('caumax_consulta.climate_cedex_panel.QMessageBox.warning') as warning:
            panel.clip.click()
            self.assertEqual(len(tasks), 1)
            crop = tasks[-1]
            self.assertTrue(crop.run(), crop.error)
            crop.finished(True)
            self.assertIsNotNone(panel._clip_path)
            clipped = panel._layer(panel._clip_layer_id)
            self.assertTrue(clipped.isValid())
            self.assertEqual(clipped.customProperty(BUFFER_BAND_PROPERTY), 2)
            self.assertEqual(clip_layer_path(clipped), panel._clip_path)
            self.assertTrue(panel.edit.isEnabled())
            self.assertTrue(panel.export.isEnabled())
            self.assertEqual(len(applied), 1)
            self.assertEqual(clipped.customProperty('HidroCAUMAX/ccc_ramp'), DEFAULT_RAMP)
            self.assertEqual(clipped.renderer().alphaBand(), -1)
            exported = self.folder / 'exported.tif'
            with patch('caumax_consulta.climate_cedex_panel.QFileDialog.getSaveFileName',
                       return_value=(str(exported), 'GeoTIFF')):
                panel.export.click()
            self.assertEqual(exported.read_bytes(), panel._clip_path.read_bytes())
            first = panel._clip_path
            layer_id = clipped.id()
            views = [Path(name) for name in clipped.customProperty(CLIP_VIEW_FILES_PROPERTY)]
            self.assertTrue(views)
            panel.clip.click()
            self.assertIsNone(self.project.mapLayer(layer_id))
            self.assertFalse(any(path.exists() for path in [first, *views]))
            self.assertFalse(panel.export.isEnabled())
            self.assertFalse(panel.edit.isEnabled())
            self.assertEqual(selected_path.read_bytes(), factor_original)
            self.assertTrue(exported.is_file())
            self.assertEqual(len(applied), 1)
            panel.clip.click()
            self.assertEqual(len(tasks), 2)
            crop = tasks[-1]
            self.assertTrue(crop.run(), crop.error)
            crop.finished(True)
            self.assertNotEqual(panel._clip_path, first)
            self.assertTrue(panel.edit.isEnabled())
            original_clip = panel._clip_path
            panel.edit.click()
            editor = panel._editor
            self.assertIsNotNone(editor)
            row, col = map(int, np.argwhere(editor.model.basin_mask)[0])
            self.assertTrue(editor.model.setData(editor.model.index(row, col), '1,30'))
            panel.clip.click()
            self.assertIn('edición', panel.status.text())
            self.assertIsNotNone(panel._layer(panel._clip_layer_id))
            self.assertTrue(original_clip.is_file())
            editor.accept()
            self.assertEqual(len(tasks), 3)
            editing = tasks[-1]
            self.assertTrue(editing.run(), editing.error)
            editing.finished(True)
            self.assertFalse(warning.called, str(warning.call_args))
            self.assertEqual(len(applied), 2)
            self.assertEqual((current[0]['rcp'], current[0]['horizon']), selected_identity)
            self.assertTrue(current[0]['edited'])
            self.assertAlmostEqual(current[0]['factor'],
                                   (1.3 * 250000 + 1.2 * 125000) / 375000)
            self.assertEqual([record['factor'] for record in panel._records[1:]], other_values)
            self.assertNotEqual(panel._clip_path, original_clip)
            self.assertEqual(panel._layer(panel._clip_layer_id).customProperty('HidroCAUMAX/ccc_ramp'), DEFAULT_RAMP)
            self.assertEqual(panel._layer(panel._clip_layer_id).renderer().alphaBand(), -1)
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(selected_path.read_bytes(), factor_original)
            self.assertEqual(exported.read_bytes(), original_clip.read_bytes())
            edited = panel._clip_path
            altered = panel._layer(panel._clip_layer_id)
            views = [Path(name) for name in altered.customProperty(CLIP_VIEW_FILES_PROPERTY)]
            panel.clip.click()
            self.assertIsNone(panel._clip_layer_id)
            self.assertFalse(any(path.exists() for path in views))
            self.assertTrue(edited.is_file())
            panel.clip.click()
            self.assertEqual(clip_layer_path(panel._layer(panel._clip_layer_id)), edited)
            self.assertEqual(len(tasks), 3)
            self.assertEqual(len(applied), 2)
        panel._reset()
        self.assertIsNone(current[0])
        self.assertFalse(panel.clip.isEnabled())
        self.assertFalse(any(layer.customProperty(OWNER, '') for layer in self.project.mapLayers().values()))


if __name__ == '__main__':
    unittest.main()
