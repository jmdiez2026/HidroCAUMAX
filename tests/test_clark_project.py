"""Exercise the IC-5.2 and SNCZI project buttons from Clark using test GeoTIFFs.

These are portable archives created, unpacked, copied and used for hydrology
through the actual dialogs. The fixture supplies a synchronous task manager.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from qgis.PyQt.QtWidgets import QFileDialog, QMainWindow, QMessageBox
from qgis.core import QgsApplication

from caumax_consulta.clark_dialog import ClarkDialog
from caumax_consulta.clark_context import capture_saved
from caumax_consulta.clark_project import project_has_episode
from caumax_consulta.project_files import MANIFEST, is_portable
from caumax_consulta.session_store import load_session
import test_crop_edit_dialog as fixtures


class ClarkProjectTests(unittest.TestCase):
    @staticmethod
    def _contents(archive,name):
        data=archive.read(name)
        if name!=MANIFEST:
            return data
        manifest=json.loads(data)
        for path,record in manifest['files'].items():
            if path.startswith('episodio/'):
                del record['mtime_ns']
        return manifest

    @classmethod
    def setUpClass(cls):
        cls.app=QgsApplication.instance() or QgsApplication([],False)
        cls.app.initQgis()

    def _roundtrip(self,snczi):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        output=root/'consulta.hidrocuenca'
        duplicate=root/'copia.hidrocuenca'
        fx=fixtures.CropEditDialogTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        if snczi:
            fx.open_snczi_clip_dialog()
        d=fx.dialog
        w=d.basin_hydrology_widget
        w.set_po_source('miteco500')
        self.assertEqual(d.rational_p0_input()[2],17.)
        owner=QMainWindow()
        fx.case.iface.mainWindow=lambda:owner
        self.addCleanup(owner.close)
        sources=[d]
        dialog=ClarkDialog(fx.case.iface,lambda:sources)
        self.addCleanup(dialog.close)
        self.addCleanup(dialog.dispose)

        # Clark uses the same queue for saving, loading and running the event.
        def enqueue(task):
            fx.case.manager.tasks.append(task)
            return True

        fx.case.manager.addTask=enqueue

        def finish_job():
            job=dialog._task
            self.assertIsNotNone(job,dialog.status.text())
            self.assertIs(fx.case.manager.tasks[-1],job)
            success=job.run()
            job.finished(success)
            self.assertTrue(success,job.error)
            self.assertIsNone(dialog._task)

        self.assertTrue(dialog.save_project_button.isEnabled())
        self.assertEqual(dialog.po_threshold.value(),17.)
        self.assertFalse(dialog.save_project_button.icon().isNull())
        self.assertFalse(dialog.open_project_button.icon().isNull())
        self.enterContext(patch('caumax_consulta.portable_project.results_directory',return_value=root))
        self.enterContext(patch('caumax_consulta.storage_layout.results_root',return_value=root))
        self.enterContext(patch('caumax_consulta.project_calculation_settings.capture_settings',return_value={}))
        self.enterContext(patch('caumax_consulta.basin_dialog.default_application_path',return_value=output))
        self.enterContext(patch('caumax_consulta.basin_dialog.default_consultation_path',return_value=output))
        critical=self.enterContext(patch.object(QMessageBox,'critical'))
        fx.warnings.reset_mock()
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(output),'')) as select, \
                patch.object(d,'_export_consultation_layers',return_value=([],[])), \
                patch('caumax_consulta.map_capture.capture_basin_map', return_value={}):
            self.assertTrue(d.save_project_button.isEnabled())
            dialog.save_project_button.click()
            self.assertFalse(critical.called,critical.call_args)
            self.assertFalse(fx.warnings.called,fx.warnings.call_args)
            select.assert_called_once()
            self.assertIs(select.call_args.args[0],dialog)
            finish_job()
        self.assertTrue(is_portable(output))
        self.assertTrue(project_has_episode(output))
        before=output.read_bytes()
        original=dialog._context
        d.dispose()
        d.close()
        sources.clear()
        dialog.refresh_button.click()
        self.assertFalse(dialog.save_project_button.isEnabled())
        self.assertIsNone(dialog._context)
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(output),'')):
            dialog.open_project_button.click()
            finish_job()
        self.assertFalse(fx.warnings.called,fx.warnings.call_args)
        self.assertTrue(dialog.save_project_button.isEnabled(),dialog.status.text())
        self.assertEqual(dialog.po_threshold.value(),17.)
        restored=dialog._context
        self.assertEqual(original.fingerprint,restored.fingerprint)
        self.assertEqual(original.po_mean,restored.po_mean)
        self.assertEqual(original.tc,restored.tc)
        self.assertEqual(original.area,restored.area)
        # The episode reads its embedded grid directly. The native analysis
        # extracts the three source rasters when opening this same project.
        self.assertIsNone(dialog._result)
        self.assertIsNotNone(dialog._stored_grid())
        native=capture_saved(load_session(output))
        self.assertEqual(native.fingerprint,restored.fingerprint)
        self.assertEqual(native.po_mean,restored.po_mean)
        for name in ('directions','dem_path','po_path'):
            raster=Path(getattr(native,name))
            self.assertTrue(raster.is_file(),name)
            self.assertTrue(raster.is_relative_to(root),raster)
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(duplicate),'')):
            dialog.save_project_button.click()
            finish_job()
        self.assertTrue(duplicate.is_file(),dialog.status.text())
        # Repacking renews ZIP timestamps and the episode's inventory timestamps.
        with ZipFile(output) as original_file, ZipFile(duplicate) as copy:
            self.assertCountEqual(original_file.namelist(),copy.namelist())
            for name in original_file.namelist():
                self.assertEqual(self._contents(original_file,name),self._contents(copy,name),name)
        self.assertEqual(output.read_bytes(),before)
        self.assertEqual(load_session(duplicate).query.source_kind,
                         'caumax_raster' if snczi else 'rational')
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(output),'')), \
                patch.object(QMessageBox,'question',return_value=QMessageBox.No) as confirm:
            dialog.save_project_button.click()
            confirm.assert_called_once()
            self.assertIsNone(dialog._task)
        self.assertEqual(output.read_bytes(),before)
        self.assertTrue(dialog.modclark.isChecked())
        dialog.tc.setValue(1.)
        dialog.storm_mode.setCurrentIndex(1)
        dialog.end_time.setCurrentIndex(5)
        dialog.rain_table.paste_text('45')
        dialog.suggest_end()
        dialog.run.click()
        finish_job()
        self.assertIsNotNone(dialog._result,dialog.status.text())
        self.assertEqual(set(dialog._result['methods']),{'clark','modclark_ki'})
        self.assertTrue(all(max(series['q'])>0. for series in dialog._result['methods'].values()))
        fx.assert_originals()

    def test_rational_project(self):
        self._roundtrip(False)

    def test_snczi_project(self):
        self._roundtrip(True)
