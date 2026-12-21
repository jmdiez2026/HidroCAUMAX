"""Use the upper Guardar button with an actual portable basin and a ModClark event."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from osgeo import gdal
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QDate
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QFileDialog, QMainWindow, QMessageBox

from caumax_consulta import portable_project, project_files
from caumax_consulta.clark_dialog import ClarkDialog


class ClarkUnifiedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()

    def setUp(self):
        from test_session_store import SessionStoreTests
        fx = SessionStoreTests()
        fx.setUp()
        self.addCleanup(fx.tearDown)
        self.root = fx.folder
        self.out = self.root / 'proyectos'
        self.out.mkdir()
        for name in (portable_project.__name__, 'caumax_consulta.storage_layout'):
            stub = patch(name + '.results_directory', return_value=self.root)
            stub.start()
            self.addCleanup(stub.stop)
        # A non-uniform Po grid makes any second humidity adjustment observable.
        po = self.root / 'po.tif'
        grid = np.full((5, 5), 24.60)
        grid[1, 1], grid[3, 3] = 14.60, 34.60
        fx.raster(po, grid, gdal.GDT_Float64, -9999.)
        hydro = fx.basin_hydrology_fixture()
        hydro.update(po_source='miteco500', po_miteco_result=dict(
            hydro['p0_result'], source_path=str(po), mean_mm=24.60))
        fx.save(state=dict(fx.state, basin_hydrology=hydro))
        self.map_data = dict(version=1, crs='EPSG:25830', rotation=12.,
                             extent=[340000., 4645500., 342500., 4648000.], layers=[],
                             groups=[dict(group=None, order=0, name='Estudio de prueba',
                                          properties={}, visible=True, expanded=False)])
        self.panels = {'variants': {'500': {}}}
        self.source = self.root / 'cuenca.hidrocuenca'
        project_files.write_archive(self.source, dict(
            session=json.loads(fx.path.read_text(encoding='utf-8')), settings={}, tab=3,
            panels=self.panels, map=self.map_data))
        # Opening the source and generating the hydrograph must work offline.
        for path in (fx.directions_path, fx.dem_path, po):
            path.unlink()
        self.main = QMainWindow()
        self.addCleanup(self.main.close)

    def open(self, path):
        dialog = ClarkDialog(SimpleNamespace(mainWindow=lambda: self.main), lambda: [])
        self.addCleanup(dialog.close)
        self.addCleanup(dialog.dispose)
        dialog.show()
        self.app.processEvents()
        with patch('caumax_consulta.clark_dialog.solve', side_effect=AssertionError('recomputed')):
            dialog.load_saved_project(str(path))
            self.wait(dialog)
        self.assertIsNotNone(dialog._context, dialog.status.text())
        return dialog

    def wait(self, dialog):
        deadline = time.monotonic() + 15
        while dialog._task is not None and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertIsNone(dialog._task, dialog.status.text())

    def event(self):
        d = self.open(self.source)
        self.assertIsNone(d._result)
        self.assertEqual(d.moisture.currentIndex(), 1)
        self.assertTrue(d.modclark.isEnabled(), d.status.text())
        d.clark.setChecked(False)
        d.modclark.setChecked(True)
        d.moisture.setCurrentIndex(2)
        d.tc.setValue(4.328)
        d.c.setValue(.213)
        d.dt.setValue(1.)
        d.storm_mode.setCurrentIndex(d.storm_mode.findData('manual'))
        # Same period and total as the worked example, with synthetic depths.
        ends = tuple(300. * i for i in range(1, 186))
        rain = (.2,) * 144 + (0.,) * 41
        d._storm_mode_changed(imported=(datetime(2026, 10, 19, 0, 20), ends, rain))
        d.iso.setValue(185)
        d.run.click()
        self.wait(d)
        self.assertIsNotNone(d._result, d.status.text())
        self.assertGreater(max(d._result['methods']['modclark_ki']['q']), 0.)
        return d

    def save(self, d, path, confirm=True):
        answer = QMessageBox.Yes if confirm else QMessageBox.No
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')) as choose, \
                patch.object(QMessageBox, 'question', return_value=answer), \
                patch.object(QMessageBox, 'warning') as warning, patch.object(QMessageBox, 'critical') as error:
            d.save_project_button.click()
            self.wait(d)
        warning.assert_not_called()
        error.assert_not_called()
        choose.assert_called_once()
        self.assertIn('*.hidrocuenca', str(choose.call_args))

    def test_manual_table_before_first_calculation(self):
        d = self.open(self.source)
        d.storm_mode.setCurrentIndex(d.storm_mode.findData('manual'))
        d.start.setDate(QDate(2023, 1, 1))
        d.start_time.setCurrentIndex(23 * 60 + 55)
        d.end.setDate(QDate(2023, 1, 2))
        d.end_time.setCurrentIndex(10)
        d.count.setEditText('3')
        d._choose_interval(d.count, activated=True)
        d.rain_table.setCurrentCell(1, 1)
        d.rain_table.paste_text('1,234567\n0\n35,75')
        target = self.out / 'Lluvia sin calcular.hidrocuenca'
        self.save(d, target)
        restored = self.open(target)
        self.assertIsNone(restored._result)
        self.assertEqual(restored.storm_mode.currentData(), 'manual')
        self.assertEqual(restored._instant(), datetime(2023, 1, 1, 23, 55))
        self.assertEqual(restored._instant(True), datetime(2023, 1, 2, 0, 10))
        self.assertEqual(restored.rain_table.manual_values(), ['1,234567', '0', '35,75'])
        self.assertEqual(restored.storm_data()[:2], ((300., 600., 900.), (1.234567, 0., 35.75)))

    def test_native_basin_and_event_share_one_file_after_repeated_saves(self):
        d = self.event()
        target = self.out / 'Episodio húmedo.hidrocuenca'
        before = self.source.read_bytes()
        self.save(d, target.with_suffix(''))
        self.assertEqual(list(self.out.iterdir()), [target], d.status.text())
        self.assertEqual(self.source.read_bytes(), before)
        self.source.unlink()
        with ZipFile(target) as doc:
            files = json.loads(doc.read(project_files.MANIFEST))['files']
            self.assertIn('episodio/estado.json', files)
            self.assertIn('episodio/po_ii.bin', files)
            self.assertFalse(any(key.endswith(('.zip', '.hidrocuenca')) for key in doc.namelist()))
            self.assertEqual(set(files), set(doc.namelist()) - {project_files.MANIFEST})
            for name, info in files.items():
                self.assertEqual(info['sha256'], hashlib.sha256(doc.read(name)).hexdigest())
        restored = self.open(target)
        self.assertIsNotNone(restored._result, restored.status.text())
        self.assertIs(restored.plot.result, restored._result)
        self.assertFalse(restored.clark.isChecked())
        self.assertTrue(restored.modclark.isChecked())
        self.assertEqual(restored.moisture.currentIndex(), 2)
        self.assertAlmostEqual(restored._base_po(), 24.60)
        self.assertAlmostEqual(restored._effective_po(), 24.60 * .4417)
        self.assertEqual(restored.tc.value(), 4.328)
        self.assertEqual(restored.c.value(), .213)
        self.assertEqual(restored.dt.value(), 1.)
        self.assertEqual(restored.iso.value(), 185)
        self.assertEqual(restored._instant(), datetime(2026, 10, 19, 0, 20))
        self.assertEqual(restored._instant(True), datetime(2026, 10, 19, 15, 45))
        self.assertEqual(restored.storm_data(), d.storm_data())
        self.assertAlmostEqual(sum(restored.storm_data()[1]), 28.80)
        np.testing.assert_array_equal(restored._grid.po, d._grid.po)
        np.testing.assert_array_equal(restored._grid.po_ii, d._grid.po_ii)
        for key in ('q', 'excess_mm', 'arrival', 'time_area'):
            np.testing.assert_array_equal(restored._result['methods']['modclark_ki'][key],
                                          d._result['methods']['modclark_ki'][key])
        restored.axis_minutes.setValue(15)
        self.save(restored, target)
        self.assertEqual(self.open(target).axis_minutes.value(), 15, restored.status.text())
        self.assertEqual(list(self.out.iterdir()), [target])
        with ZipFile(target) as doc:
            self.assertEqual(len(doc.namelist()), len(set(doc.namelist())))
            self.assertEqual(set(doc.namelist()), set(files) | {project_files.MANIFEST})
        native = portable_project.unpack_project(target, allow_manual=False)
        self.assertEqual(native.map_data, self.map_data)
        self.assertEqual(native.panels, self.panels)
        self.assertEqual(native.tab, 3)
        self.assertTrue(Path(native.saved.query.directions_path).is_file())
        self.assertTrue(Path(native.saved.query.dem_path).is_file())
        record = native.saved.smoothing_state['basin_hydrology']['po_miteco_result']
        self.assertTrue(Path(record['source_path']).is_file())
        self.assertAlmostEqual(record['mean_mm'], 24.60)

    def test_existing_basin_can_be_overwritten_twice_in_one_session(self):
        d = self.event()
        for step in (15, 45):
            d.axis_minutes.setValue(step)
            self.save(d, self.source)
            again = self.open(self.source)
            self.assertEqual(again.axis_minutes.value(), step, d.status.text())
            self.assertIsNotNone(again._result)
            self.assertAlmostEqual(again._effective_po(), 24.6 * .4417)
            self.assertFalse(any(self.root.glob('*.zip')))
        with ZipFile(self.source) as doc:
            self.assertEqual(doc.namelist().count('episodio/estado.json'), 1)
            self.assertEqual(doc.namelist().count(project_files.MANIFEST), 1)

    def test_cancel_does_not_replace_original_or_forget_the_event(self):
        d = self.event()
        data, result = self.source.read_bytes(), d._result
        self.save(d, '')
        self.save(d, self.source, confirm=False)
        self.assertEqual(data, self.source.read_bytes())
        self.assertIs(result, d._result)
        self.assertTrue(d.save_project_button.isEnabled())
        self.assertFalse(list(self.out.iterdir()))

    def test_inconsistent_discharge_is_rejected_by_both_readers(self):
        from caumax_consulta.clark_episode_archive import read_episode
        target = self.out / 'modelo.hidrocuenca'
        self.save(self.event(), target)
        invalid = self.out / 'incompleto.hidrocuenca'
        with ZipFile(target) as src, ZipFile(invalid, 'w') as dst:
            for name in src.namelist():
                raw = src.read(name)
                if name == 'episodio/modclark_ki/q.bin':
                    raw = bytes(len(raw))
                dst.writestr(name, raw)
        with self.assertRaises(ValueError):
            read_episode(invalid)
        with self.assertRaises(ValueError):
            portable_project.unpack_project(invalid)
