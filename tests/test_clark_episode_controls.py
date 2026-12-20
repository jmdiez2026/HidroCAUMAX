"""GUI round trips for portable Clark episodes, without playback or automatic recomputation."""
from datetime import datetime
import json
import time
import unittest

import numpy as np
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsApplication

import test_clark_dialog as dialogs
from caumax_consulta.clark_compare import SavedHydrograph
from caumax_consulta.clark_episode_controls import (capture_controls, validate_controls,
                                                     restore_controls, restore_view)


class EpisodeControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def dialog(self):
        return dialogs.ClarkDialogTests._dialog_with_storm(self)[0]

    def calculate(self, d):
        d.calculate()
        deadline = time.monotonic() + 10
        while d._task is not None and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertIsNotNone(d._result, d.status.text())

    def recover(self, d):
        state = json.loads(json.dumps(capture_controls(d), allow_nan=False))
        target = self.dialog()
        target._context = d._context
        validate_controls(state, target._context, d._result)
        restore_controls(target, state)
        target._result, target._grid = d._result, d._grid
        if d._result:
            target.render()
        restore_view(target, state)
        target._ready()
        self.assertFalse(target._recalc_timer.isActive())
        self.assertFalse(target.animation.timer.isActive())
        self.assertIsNone(target._task)
        return target

    def test_wet_manual_unequal_intervals_and_view_preferences(self):
        d = self.dialog()
        d.storm_mode.setCurrentIndex(1)
        start = datetime(2026, 10, 19, 0, 20)
        d._storm_mode_changed(imported=(start, (300., 600., 710.25), (0., 1.2345678901, 50.)))
        d.po_threshold.setValue(24.6)
        d.moisture.setCurrentIndex(2)
        d.tc.setValue(4.328)
        d.c.setValue(.27)
        d.iso.setValue(27)
        d.dt.setValue(.5)
        d.recession.setValue(2)
        d.auto_recalculate.setChecked(True)
        d.rain_cumulative.setChecked(True)
        d.area_amplitude.setValue(17)
        d.area_mode.setCurrentIndex(0)
        d.axis_minutes.setValue(45)
        self.calculate(d)
        d.animation.loop.setChecked(True)
        d.animation.variable.setCurrentIndex(2)
        d.animation.slider.setValue(5)
        d.animation.speed.setValue(1250)
        d.animation.stride.setValue(9)
        d.tabs.setCurrentIndex(5)
        d.comparison.slots[0] = SavedHydrograph('Clark (discreto)', 'test.csv', start, 30., np.array([1., 2.]))
        restored = self.recover(d)
        self.assertEqual(restored.storm_data(), d.storm_data())
        self.assertEqual(restored._instant(), start)
        self.assertEqual(restored._simulation_end(), d._simulation_end())
        self.assertAlmostEqual(restored._base_po(), 24.6)
        self.assertAlmostEqual(restored._effective_po(), 24.6*.4417)
        self.assertEqual(restored.applied_po.text(), '10,87 mm')
        self.assertTrue(restored.auto_recalculate.isChecked())
        self.assertEqual(restored.iso.value(), 27)
        self.assertEqual(restored.area_amplitude.value(), 17)
        self.assertEqual(restored.animation.stride.value(), 9)
        self.assertEqual(restored.animation.slider.value(), 5)
        self.assertEqual(restored.animation.variable.currentData(), 'routed_q')
        self.assertTrue(restored.animation.loop.isChecked())
        self.assertEqual(restored.tabs.currentIndex(), 5)
        self.assertEqual(restored.comparison.table.rowCount(), 2)
        self.assertEqual(restored.event_summary.text(), d.event_summary.text())

    def test_synthetic_and_manual_cache(self):
        d = self.dialog()
        d.storm_mode.setCurrentIndex(1)
        d.rain_table.paste_text('12,456\n6\n3')
        d.storm_mode.setCurrentIndex(0)
        d.moisture.setCurrentIndex(0)
        d.modclark.setChecked(False)
        d.recession_mode.setCurrentIndex(1)
        d.sim_end.setDateTime(d.sim_end.dateTime().addSecs(60*10))
        self.calculate(d)
        restored = self.recover(d)
        self.assertEqual(restored.storm_data(), d.storm_data())
        self.assertFalse(restored._po_edited)
        self.assertEqual(restored._effective_po(), d._context.po_mean*2.4191)
        self.assertFalse(restored.modclark.isChecked())
        self.assertTrue(restored.sim_end.isEnabled())
        self.assertEqual(restored._simulation_end(), d._simulation_end())
        restored.storm_mode.setCurrentIndex(1)
        self.assertEqual(restored.rain_table.manual_values()[:3], ['12,456', '6', '3'])

    def test_draft_preserves_missing_rain_and_hidden_rows(self):
        d = self.dialog()
        d.storm_mode.setCurrentIndex(1)
        d.rain_table.item(2, 1).setText('0')
        d.rain_table.item(4, 1).setText('8,83')
        d.count.setEditText('3')
        d._choose_interval(d.count)
        restored = self.recover(d)
        self.assertEqual(restored.rain_table.manual_values(), ['', '0', ''])
        self.assertTrue(restored.rain_table.hidden_rain())
        restored.count.setEditText('4')
        restored._choose_interval(restored.count)
        self.assertEqual(restored.rain_table.item(4, 1).text(), '8,83')
        restored.count.setEditText('')
        restored._choose_interval(restored.count)
        reopened = self.recover(restored)
        self.assertEqual(reopened.count.currentText(), '')
        self.assertTrue(reopened._error)
        self.assertEqual(reopened.rain_table.item(4, 1).text(), '8,83')

    def test_portable_185_intervals_unrounded_basin_threshold(self):
        from dataclasses import replace
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        from caumax_consulta.clark_episode_archive import read_episode, write_episode

        d = self.dialog()
        d.storm_mode.setCurrentIndex(1)
        ends = tuple(300.*i for i in range(1, 186))
        depths = tuple([.2]*144 + [0.]*41)
        d._storm_mode_changed(imported=(datetime(2026, 10, 19, 0, 20), ends, depths))
        d.moisture.setCurrentIndex(2)
        d.clark.setChecked(False)
        self.calculate(d)
        state = capture_controls(d)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'Artana.zip'
            with ZipFile(path, 'w') as archive:
                write_episode(archive, d._context, d._grid, d._result, state)
            context, grid, result, state = read_episode(path)
        validate_controls(state, context, result)
        target = self.dialog()
        target._context = context
        restore_controls(target, state)
        target._result, target._grid = result, grid
        target.render()
        restore_view(target, state)
        self.assertEqual(target.storm_data(), d.storm_data())
        np.testing.assert_array_equal(grid.po, d._grid.po)
        self.assertEqual(target.count.currentText(), '185')
        self.assertEqual(target.minutes.currentText(), '5')
        self.assertEqual(target._instant(True), datetime(2026, 10, 19, 15, 45))
        self.assertEqual(target.event_summary.text(), d.event_summary.text())
        self.assertEqual(target._effective_po(), context.po_mean * .4417)
        target.invalidate()
        target._context = replace(context, po_mean=24.6012379)
        target._restore_po()
        restored = self.recover(target)
        self.assertEqual(restored._effective_po(), 24.6012379*.4417)
        self.assertFalse(restored.restore_po.isEnabled())

    def test_inconsistent_data_rejected_before_restore(self):
        d = self.dialog()
        self.calculate(d)
        state = capture_controls(d)
        for key, wrong in [('moisture','III'), ('po_effective_mm',999), ('speed',1), ('dt_min',.5),
                           ('ends',[0., 300.]), ('tc_h', -1.), ('mode','bad')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_controls(dict(state, **{key:wrong}), d._context, d._result)
