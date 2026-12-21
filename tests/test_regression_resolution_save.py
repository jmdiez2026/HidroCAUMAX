"""Real basin save and reopen regressions for a single applied terrain grid."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.core import QgsGeometry

import test_drainage_dialog as fixture
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.portable_project import unpack_project
from caumax_consulta.terrain import analyze_basin


class ResolutionSaveRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        self.fixture = fixture.DrainageDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.dialog = self.fixture.dialog
        self.manager = SimpleNamespace(tasks=[])
        self.manager.addTask = self.manager.tasks.append
        task_patch = patch('caumax_consulta.basin_dialog.QgsApplication.taskManager',return_value=self.manager)
        task_patch.start()
        self.addCleanup(task_patch.stop)
        values = 10+np.arange(25,dtype=np.float32).reshape(5,5)**2
        p0 = self.fixture.raster('p0.tif',values,gdal.GDT_Float32,-9999)
        rainfall = {str(t):str(self.fixture.raster(f't{t}.tif',values+i*20,
                    gdal.GDT_Float32,-9999)) for i,t in enumerate((2,5,10,25,100,500))}
        for patcher in (
            patch('caumax_consulta.basin_hydrology.source_paths',return_value=dict(p0=str(p0),rainfall=rainfall)),
            patch('caumax_consulta.flow_quantiles._source_paths',return_value=list(rainfall.values())),
            patch('caumax_consulta.map_capture.capture_basin_map',return_value={}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.path = self.fixture.folder/'complete.hidrocuenca'
        self.enterContext(patch('caumax_consulta.portable_project.results_directory',
                                return_value=self.fixture.folder))
        chooser = patch('caumax_consulta.basin_dialog.QFileDialog.getSaveFileName',return_value=(str(self.path),''))
        self.enterContext(patch('caumax_consulta.portable_project.settings_api.capture_settings', return_value={}))
        self.enterContext(patch('caumax_consulta.basin_dialog.default_consultation_path', return_value=self.path))
        self.export = self.enterContext(patch.object(self.dialog, '_export_consultation_layers', return_value=([], [])))
        self.choose = chooser.start()
        self.addCleanup(chooser.stop)
        errors = patch('caumax_consulta.basin_dialog.QMessageBox.critical')
        self.errors = errors.start()
        self.addCleanup(errors.stop)

    def variant(self, step):
        x,y = self.fixture.query.x,self.fixture.query.y
        paths = []
        for name,values in (
            ('dem',100+np.arange(25,dtype=np.float64).reshape(5,5)),
            ('directions',np.pad(np.array([[2,4,8],[1,0,16],[128,64,32]]),1)),
        ):
            path = self.fixture.folder/f'{name}_{step}.tif'
            dataset = gdal.GetDriverByName('GTiff').Create(str(path),5,5,1,gdal.GDT_Float64)
            dataset.SetProjection(self.fixture.crs.toWkt())
            dataset.SetGeoTransform((x-2.5*step,step,0,y+2.5*step,0,-step))
            dataset.GetRasterBand(1).WriteArray(values)
            dataset = None
            paths.append(str(path))
        query = replace(self.fixture.query,dem_path=paths[0],directions_path=paths[1])
        analysis = analyze_basin(query.directions_path,query.dem_path,x,y)
        return dict(analysis=analysis,query=query,smoothing_state=None)

    def configure(self, steps=(5,), smoothed=False):
        if smoothed:
            self.dialog.smooth_check.setChecked(True)
            self.dialog.smoothing_degree.setValue(18)
            self.dialog._smoothing_timer.stop()
            self.dialog._update_smoothing()
            self.publish(self.manager.tasks[-1])
        variants = {'25':dict(analysis=self.dialog.analysis,query=self.dialog.query,smoothing_state=None)}
        variants.update({str(step):self.variant(step) for step in steps})
        options = [dict(key=key,resolution=float(key),available=True,provider='Fixture',
                        label=f'{key} m',status='Disponible') for key in variants]
        controller = SimpleNamespace(active_key="25", options=options,variants=variants,last_errors={},dispose=lambda:None)
        controller.ensure_all = Mock(side_effect=AssertionError("Unexpected bulk preparation"))
        self.dialog._resolution_controller = controller
        self.controller = controller

    def publish(self, task):
        success = task.run()
        self.assertTrue(success,task.error+'\n'+task.trace)
        task.finished(success)

    def save_active(self):
        before = list(self.manager.tasks)
        active = self.dialog.analysis
        self.dialog._choose_save_project()
        self.errors.assert_not_called()
        self.controller.ensure_all.assert_not_called()
        self.assertEqual(self.manager.tasks, before)
        self.assertFalse(self.dialog._saving_project)
        self.assertIs(self.dialog.analysis, active)
        self.export.assert_called_once_with()
        restored = unpack_project(self.path).saved
        self.assertEqual(restored.resolution_state['active_key'], '25')
        self.assertEqual(set(restored.resolution_state['variants']), {'25'})
        self.assertEqual([o['key'] for o in restored.resolution_state['options']], ['25'])
        self.assertEqual(restored.analysis.geometry_wkb, active.geometry_wkb)
        self.assertEqual(restored.smoothing_state['basin_hydrology']['basin_fingerprint'],
                         basin_fingerprint(active))
        return restored

    def test_original_active_grid_keeps_its_state_without_starting_other_grids(self):
        self.configure()
        saved = self.save_active()
        self.assertFalse(saved.smoothing_state['smooth_checked'])
        self.assertNotIn('analysis_surface', saved.analysis.diagnostics)
        self.assertEqual(saved.smoothing_state['base_geometry_wkb'], saved.analysis.geometry_wkb)
        self.assertIsNone(self.controller.variants['5']['smoothing_state'])
        self.assertTrue(self.dialog.original_check.isEnabled())

    def test_active_smoothed_grid_keeps_matching_metrics_geometry_and_means(self):
        base = self.dialog.analysis
        self.configure(smoothed=True)
        saved = self.save_active()
        analysis, state = saved.analysis, saved.smoothing_state
        geometry = QgsGeometry()
        geometry.fromWkb(state['geometry_wkb']['suavizada'])
        self.assertTrue(state['smooth_checked'])
        self.assertEqual(analysis.diagnostics['analysis_surface']['kind'], 'smoothed')
        self.assertEqual(analysis.geometry_wkb, state['geometry_wkb']['suavizada'])
        # GEOS and the stored metric can differ slightly at projected UTM coordinates.
        self.assertAlmostEqual(analysis.area_m2, geometry.area(), delta=1e-6)
        self.assertNotAlmostEqual(analysis.area_m2, base.area_m2, places=4)
        self.assertEqual(state['base_geometry_wkb'], base.geometry_wkb)
        rainfall = state['basin_hydrology']['rainfall_results']
        self.assertEqual(len(rainfall), 6)
        for result in rainfall.values():
            self.assertAlmostEqual(result['basin_area_m2'], analysis.area_m2, places=7)

    def test_unavailable_inactive_grid_never_blocks_save_or_changes_cache(self):
        self.configure((5, 2))
        variant = self.controller.variants['2']
        variant['query'] = replace(variant['query'], directions_path=str(self.fixture.folder / 'missing.tif'))
        self.controller.last_errors['2'] = 'Sin MDT de 2 m'
        self.save_active()
        self.assertEqual(set(self.controller.variants), {'2', '5', '25'})
        self.assertIsNone(self.controller.variants['2']['smoothing_state'])
        self.assertIsNone(self.controller.variants['5']['smoothing_state'])

    def test_cancel_file_chooser_does_not_prepare_or_replace_anything(self):
        self.configure((5, 2))
        self.path.write_bytes(b'previous')
        self.choose.return_value = ('', '')
        self.dialog._choose_save_project()
        self.choose.assert_called_once()
        self.assertEqual(self.path.read_bytes(), b'previous')
        self.assertFalse(self.dialog._saving_project)
        self.controller.ensure_all.assert_not_called()
        self.export.assert_not_called()
        self.errors.assert_not_called()

    def test_missing_active_variant_never_falls_back_to_another_grid(self):
        self.configure()
        self.path.write_bytes(b'previous')
        del self.controller.variants['25']
        with self.assertRaisesRegex(ValueError, 'divisoria calculada'):
            self.dialog.save_project(self.path)
        self.assertEqual(self.path.read_bytes(), b'previous')
        self.assertFalse(self.dialog._saving_project)
        self.assertIsNone(self.controller.variants['5']['smoothing_state'])

    def test_dispose_during_capture_aborts_save_without_publishing(self):
        self.configure()
        capture = self.dialog._state_for_output

        def close_after_capture():
            state = capture()
            self.dialog.dispose()
            return state

        with patch.object(self.dialog, '_state_for_output', side_effect=close_after_capture):
            with self.assertRaisesRegex(ValueError, 'cuenca ha cambiado'):
                self.dialog.save_project(self.path)
        self.assertFalse(self.dialog._saving_project)
        self.assertFalse(self.path.exists())
        self.controller.ensure_all.assert_not_called()
        self.export.assert_not_called()


if __name__ == '__main__':
    unittest.main()
