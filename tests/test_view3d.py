"""End-to-end tests through both IC-5.2 dialogs with local 5 m terrain."""
import csv
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr
import test_active_basin_layers as fixture

from caumax_consulta import view3d, view3d_controller


class View3DTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.ActiveBasinLayersTests.setUpClass()

    def setUp(self):
        holder = self.holder = fixture.ActiveBasinLayersTests()
        holder.setUp()
        self.addCleanup(holder.doCleanups)
        self.root = holder.fixture.folder / 'VISTA3D'
        variants = self.variants = holder.cached_resolution_variants()
        dem = holder.fixture.folder / 'source5.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(dem), 41, 41, 1, gdal.GDT_Float32)
        dataset.SetProjection(holder.fixture.crs.toWkt())
        dataset.SetGeoTransform((499960, 5, 0, 4700040, 0, -5))
        dataset.GetRasterBand(1).WriteArray(100 + np.arange(1681).reshape(41, 41)/50)
        dataset = None
        variants['5'] = variants['5'][0], replace(variants['5'][1], dem_path=str(dem))
        self.browser = self.enterContext(patch.object(view3d_controller.QDesktopServices,
                                                      'openUrl', return_value=True))
        self.enterContext(patch('caumax_consulta.view3d_imagery._reachable', return_value=False))
        self.enterContext(patch('caumax_consulta.view3d_dem.provider.discover_resolutions',
                                side_effect=AssertionError('The local DEM should be sufficient.')))
        self.warnings = self.enterContext(patch.object(view3d_controller.QMessageBox, 'warning'))

    def make_dialog(self, source):
        dialog = self.holder.analysis_dialog(source, self.variants)
        with patch.object(dialog, '_queue_smoothing'):
            dialog.resolution_checkboxes['25'].click()
        dialog._drainage_state = self.holder.fixture.state
        return dialog

    def click(self, dialog):
        button = dialog.view3d_button
        self.assertEqual(button.text(), 'Escena 3D' if dialog.query.source_kind == 'free_basin' else 'Vista 3D')
        self.assertFalse(button.icon().isNull())
        self.assertTrue(button.isEnabled())
        self.assertEqual(button.styleSheet(), dialog.flow_animation_button.styleSheet())
        tasks = []
        manager = SimpleNamespace(addTask=lambda task: tasks.append(task) or len(tasks))
        with patch.object(view3d_controller.QgsApplication, 'taskManager', return_value=manager):
            button.click()
            button.click()
        self.warnings.assert_not_called()
        self.assertEqual(len(tasks), 1)
        self.assertFalse(button.isEnabled())
        return tasks[0]

    def test_button_opens_self_contained_scene_in_both_basin_modes(self):
        paths = []
        for source in ('caumax_raster', 'rational'):
            with self.subTest(source=source):
                dialog = self.make_dialog(source)
                analysis = dialog.analysis
                self.assertEqual(analysis.cell_width, 25)
                before = dict(analysis.values)
                ids = set(self.holder.fixture.project.mapLayers())
                task = self.click(dialog)
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                self.warnings.assert_not_called()
                self.browser.assert_called_once()
                path = Path(self.browser.call_args.args[0].toLocalFile())
                self.browser.reset_mock()
                paths.append(path)
                self.assertTrue(path.is_relative_to(self.root))
                self.assertEqual(path.name, 'Vista_3D.html')
                html = path.read_text(encoding='utf-8')
                self.assertNotIn('@@VIEW_DATA@@', html)
                self.assertNotIn('<script src=', html)
                self.assertNotIn(self.holder.storage.name, html)
                self.assertIn('id="plan" aria-label="Vista en 2D"', html)
                self.assertIn('<option value="1.5">1,5×</option>', html)
                self.assertIn('<option value="2">2×</option>', html)
                info = json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
                self.assertEqual(info['originalResolution'], 25)
                self.assertFalse(info['outletMinimum'])
                self.assertTrue(info['originalNetwork'])
                self.assertAlmostEqual(info['area'], analysis.area_m2/1e6)
                self.assertEqual(info['dates'], [])
                self.assertFalse(info['orthophoto'])
                folder = path.parent
                self.assertIn('"original":"', html)
                self.assertTrue((folder / 'Hidrologia' / 'Curva_hipsometrica.csv').is_file())
                self.assertTrue((folder / 'Hidrologia' / 'Indicadores.csv').is_file())
                self.assertTrue((folder / 'Drenaje_D8_5m.gpkg').is_file())
                ds = ogr.Open(str(folder / 'Drenaje_original.gpkg'))
                row = ds.GetLayer(0).GetNextFeature()
                self.assertEqual(row['LINKNO'], 1)
                self.assertTrue(row.GetGeometryRef().Is3D())
                row = ds = None
                ds = ogr.Open(str(folder / 'Divisoria.gpkg'))
                self.assertEqual(ds.GetLayerByName('cierre').GetFeatureCount(), 2)
                ds = gdal.Open(str(folder / 'MDT_5m.tif'))
                self.assertEqual(ds.GetGeoTransform()[1::4], (5., -5.))
                ds = None
                self.assertTrue(dialog.view3d_button.isEnabled())
                self.assertIs(dialog.analysis, analysis)
                self.assertEqual(dialog.analysis.values, before)
                self.assertEqual(set(self.holder.fixture.project.mapLayers()), ids)
        self.assertEqual(len(set(paths)), 2)
        self.assertTrue(all(path.is_file() for path in paths))

    def test_free_basin_scene_uses_its_native_outlet_for_altimetry_only(self):
        self.variants = {key: (analysis, replace(query, flow=None, period=None))
                         for key, (analysis, query) in self.variants.items()}
        dialog = self.make_dialog('free_basin')
        results = []
        for use_outlet_minimum in (False, True):
            dialog.hypsometry_widget.set_outlet_minimum(use_outlet_minimum)
            task = self.click(dialog)
            self.assertEqual(task.request.use_outlet_minimum, use_outlet_minimum)
            self.assertTrue(task.run(), task.error)
            task.finished(True)
            self.warnings.assert_not_called()
            self.browser.assert_called_once()
            path = Path(self.browser.call_args.args[0].toLocalFile())
            self.browser.reset_mock()
            html = path.read_text(encoding='utf-8')
            scene = json.loads(html.split('<script type="application/json" id="sceneData">', 1)[1]
                               .split('</script>', 1)[0])
            metrics = json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
            self.assertEqual(metrics['outletMinimum'], use_outlet_minimum)
            self.assertEqual(metrics['originalResolution'], 25)
            self.assertEqual(metrics['pixelSizeMetres'], 5)
            with (path.parent / 'Hidrologia' / 'Indicadores.csv').open(encoding='utf-8-sig', newline='') as f:
                indicators = {row['Indicador']: row['Valor'] for row in csv.DictReader(f, delimiter=';')}
            self.assertEqual(float(indicators['Cota mínima']), scene['minZ'])
            self.assertEqual(float(indicators['Cota media']), scene['meanZ'])
            self.assertEqual(float(indicators['Cota de cierre']), scene['closingZ'])
            with (path.parent / 'Hidrologia' / 'Curva_hipsometrica.csv').open(encoding='utf-8-sig', newline='') as f:
                hypsometry = list(csv.DictReader(f, delimiter=';'))
            self.assertEqual(float(hypsometry[-1]['Cota (m)']), scene['minZ'])
            self.assertEqual(scene['hypso'][-1][1], scene['minZ'])
            results.append(scene)

        raw, projected = results
        self.assertLess(raw['minZ'], raw['closingZ'])
        self.assertEqual(projected['minZ'], projected['closingZ'])
        self.assertLess(raw['meanZ'], projected['meanZ'])
        self.assertNotEqual(raw['integral'], projected['integral'])
        for key in ('loZ', 'hiZ', 'maxZ', 'closingZ', 'elevations', 'directions', 'relief', 'path', 'meanSlope'):
            self.assertEqual(raw[key], projected[key], key)

    def test_cannot_use_an_old_or_empty_drainage_snapshot(self):
        dialog = self.make_dialog('rational')
        dialog._refresh_drainage_controls()
        dialog.drainage_threshold.setValue(dialog.drainage_threshold.minimum())
        self.assertTrue(dialog._drainage_timer.isActive())
        self.assertFalse(dialog.view3d_button.isEnabled())
        dialog._cancel_drainage()
        self.assertTrue(dialog.view3d_button.isEnabled())
        with patch.object(gdal, 'VectorTranslate') as copy_layer:
            state = dict(features=[], network_path=str(self.variants['5'][1].dem_path))
            self.assertFalse(view3d._copy_network(self.root / 'empty.gpkg', state, lambda: False))
            copy_layer.assert_not_called()

    def test_no_browser_on_cancel_or_dispose(self):
        dialog = self.make_dialog('rational')
        task = self.click(dialog)
        task.cancel()
        self.assertFalse(task.run())
        task.finished(False)
        self.assertTrue(dialog.view3d_button.isEnabled())
        task = self.click(dialog)
        dialog.dispose()
        self.assertTrue(task.isCanceled())
        task.finished(True)
        self.browser.assert_not_called()
        self.warnings.assert_not_called()
        self.assertFalse(list(self.root.glob('Cuenca_*')))

    def test_interrupted_scene_does_not_replace_an_existing_view(self):
        request = replace(view3d_controller.snapshot(self.make_dialog('caumax_raster')),
                          online=False, drainage=None)
        existing = self.root / 'Cuenca_anterior' / 'Vista_3D.html'
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b'old')
        def check(percent, text):
            if percent >= 80:
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            view3d.generate(request, self.root, progress=check)
        self.assertEqual(existing.read_bytes(), b'old')
        self.assertFalse(list(self.root.glob('.preparando-*')))
        self.assertEqual(list(self.root.glob('Cuenca_*')), [existing.parent])
