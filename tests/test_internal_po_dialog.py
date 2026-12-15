"""Integration from the CLC/soil inputs to raster, editing and rational Po."""

import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal

import test_crop_edit_dialog as fixture
from caumax_consulta.clc2000 import CLCFeature, clipped_edition
from caumax_consulta.po_clip import crop_buffer_metres
from caumax_consulta.session_store import load_session, save_session


class InternalPoDialogTests(unittest.TestCase):
    def setUp(self):
        self.fx = fx = fixture.CropEditDialogTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        soil = fx.folder / 'hysogs.tif'
        fixture.fixture._write(soil, np.full((9, 9), 3, np.float32),
                               fx.case.fixture.transform, fx.case.fixture.reference)
        self.enterContext(patch('caumax_consulta.internal_po_controller.soil_reference_path', return_value=soil))
        self.enterContext(patch('caumax_consulta.internal_po_controller.results_directory', return_value=fx.folder))

    def supply(self, code='112'):
        dialog = self.fx.dialog
        a = dialog.analysis
        c = dialog._clc2000_controller
        c._timer.stop()
        feature = CLCFeature(code, 'Uso simulado', bytes(a.geometry_wkb))
        c.result = clipped_edition((feature,), a.geometry_wkb, a.crs_wkt)
        c.crop_changed.emit()
        return self.pending()

    def pending(self):
        controller = self.fx.dialog._internal_po_controller
        self.assertTrue(controller.timer.isActive())
        controller.timer.stop()
        controller._calculate()
        self.assertIsNotNone(controller._task, self.fx.widget.po_internal_status_label.text())
        return controller._task

    def complete(self, task):
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertFalse(self.fx.warnings.called, str(self.fx.warnings.call_args))

    def select_and_crop(self):
        d, w = self.fx.dialog, self.fx.widget
        self.complete(self.supply())
        w.po_source_checks['internal'].click()
        self.assertEqual(d.rational_p0_input()[1:], ('internal', 8.))
        self.assertIn('8,00 mm', w.po_internal_interpretation.text())
        self.assertEqual(w.snapshot()['po_internal_info']['rows'][0]['code'], '11200')
        self.assertEqual(w.po_internal_table.rowCount(), 3)
        w.po_internal_clip_button.click()
        self.assertIsNotNone(d._po_internal_clip_task)
        self.complete(d._po_internal_clip_task)
        self.assertTrue(w.po_internal_edit_button.isEnabled())
        self.assertTrue(w.po_internal_buffer_check.isChecked())
        self.assertTrue(w.po_internal_buffer_metres.isEnabled())
        self.assertEqual(crop_buffer_metres(gdal.Open(str(d._po_internal_clip_path))), 500)

    def test_three_independent_detail_buttons_keep_the_selected_source_in_both_dialogs(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                if kind == 'snczi':
                    self.fx.open_snczi_clip_dialog()
                code = '312' if kind == 'rational' else '112'
                self.complete(self.supply(code))
                d, w = self.fx.dialog, self.fx.widget
                w.set_po_source('internal')
                before = w.snapshot()
                active = d.rational_p0_input()
                panel = w._internal_panel
                self.assertEqual(panel.details_button.text(), 'Ver tabla detallada')
                self.assertTrue(panel.details_button.isChecked())
                panel.details_button.click()
                self.assertTrue(panel.table.isHidden())
                for key, record in (('miteco500', 'po_miteco_result'), ('adr100', 'p0_result')):
                    section = w.po_reference_panels[key]
                    self.assertEqual(section.details_button.text(), 'Ver tabla detallada')
                    self.assertFalse(section.details_button.isChecked())
                    self.assertTrue(section.table.isHidden())
                    section.details_button.click()
                    self.complete(section._task)
                    self.assertFalse(section.table.isHidden())
                    rows = section.table._rows
                    self.assertEqual({r['group'] for r in rows}, {'C'})
                    self.assertEqual({r['code'] for r in rows}, {code + '00'})
                    self.assertEqual(section.table.columnCount(), 9)
                    self.assertAlmostEqual(sum(r['contribution_mm'] for r in rows), before[record]['mean_mm'])
                    self.assertIn('Superficie válida', section.status.text())
                panel.details_button.click()
                self.assertFalse(panel.table.isHidden())
                first, second = w.po_reference_panels.values()
                first.details_button.click()
                self.assertTrue(first.table.isHidden())
                self.assertFalse(second.table.isHidden())
                first.details_button.click()
                self.assertFalse(first.table.isHidden())
                self.assertIsNone(first._task)
                self.assertEqual(w.snapshot(), before)
                self.assertEqual(d.rational_p0_input(), active)

    def test_open_reference_rebuilds_after_arrival_of_classes_and_edited_values(self):
        w = self.fx.widget
        section = w.po_reference_panels['miteco500']
        section.details_button.click()
        self.complete(section._task)
        self.assertEqual(section.table._rows[0]['group'], '—')
        self.complete(self.supply('312'))
        self.complete(section._task)
        self.assertEqual(section.table._rows[0]['group'], 'C')
        self.fx.crop('po500')
        self.fx.finish_edit(self.fx.begin_edit('po500', 40))
        self.assertTrue(section.table.isHidden())
        self.complete(section._task)
        self.assertIn('editada', section.title.text())
        self.assertIn(40., {r['po'] for r in section.table._rows})
        self.assertAlmostEqual(sum(r['contribution_mm'] for r in section.table._rows),
                               w.snapshot()['po_miteco_result']['mean_mm'])
        self.fx.assert_originals()

    def test_collapse_or_clear_drops_late_reference_results(self):
        w = self.fx.widget
        section = w.po_reference_panels['adr100']
        for clear in (False, True):
            section.details_button.click()
            task = section._task
            self.assertTrue(task.run(), task.error)
            if clear:
                w.set_analysis(None)
            else:
                section.details_button.click()
            self.assertTrue(task.isCanceled())
            task.finished(True)
            self.assertIsNone(section._task)
            self.assertTrue(section.table.isHidden())
            self.assertEqual(section.table.rowCount(), 2)
        self.assertFalse(section.details_button.isEnabled())

    def test_change_buffer_and_reopen_edited_project(self):
        self.select_and_crop()
        d, w = self.fx.dialog, self.fx.widget
        self.fx.finish_edit(self.fx.begin_edit('po_internal', 36))
        mean = d.rational_p0_input()[2]
        self.assertGreater(mean, 8)
        self.assertEqual(len(w.snapshot()['po_internal_info']['rows']), 2)
        w.po_internal_buffer_check.click()
        self.assertFalse(w.po_internal_buffer_metres.isEnabled())
        w.po_internal_buffer_check.click()
        field = w.po_internal_buffer_metres
        field.setValue(70)
        field.editingFinished.emit()
        self.complete(self.pending())
        self.assertEqual(crop_buffer_metres(gdal.Open(str(d._po_internal_clip_path))), 70)
        self.assertAlmostEqual(d.rational_p0_input()[2], mean)
        self.assertTrue(w.snapshot()['po_internal_result']['edited_clip_path'])
        self.assertEqual(len(w.snapshot()['po_internal_info']['rows']), 2)
        path = self.fx.folder / 'interno.json'
        save_session(path, d.analysis, d.query, d.get_smoothing_state())
        reopened = self.fx.case.make_dialog(load_session(path))
        self.assertEqual(reopened.rational_p0_input(), d.rational_p0_input())
        self.assertEqual(reopened._po_internal_clip_path, d._po_internal_clip_path)
        self.fx.assert_originals()

    def test_snczi_clip_toggle_and_stale_task(self):
        self.fx.open_snczi_clip_dialog()
        stale = self.supply('312')
        self.assertTrue(stale.run(), stale.error)
        self.select_and_crop()
        stale.finished(True)
        self.assertFalse(stale.path.exists())
        d, w = self.fx.dialog, self.fx.widget
        self.assertEqual(d.rational_p0_input()[2], 8)
        old = d._po_internal_clip_path
        w.po_internal_clip_button.click()
        self.assertIsNone(d._po_internal_clip_path)
        self.assertFalse(old.exists())
        self.complete(self.supply('312'))
        self.assertEqual(d.rational_p0_input()[2], 31)
        self.assertIn('31,00 mm', w.po_internal_interpretation.text())
        self.fx.assert_originals()

    def test_change_resolution_and_return_to_saved_grid(self):
        d, w = self.fx.dialog, self.fx.widget
        self.complete(self.supply('112'))
        w.po_source_checks['internal'].click()
        controller = self.fx.case.controller_with_fine_variant()
        for key, code, expected in (('5', '312', 31), ('25', '112', 8)):
            variant = controller.variants[key]
            d._resolution_result(key, variant['analysis'], variant['query'])
            self.assertTrue(d._surface_pending)
            d._update_smoothing()
            self.complete(d._surface_task)
            self.assertIn(f'{key} × {key} m', w.po_source_checks['internal'].text())
            if key == '5':
                self.assertEqual(d.rational_p0_input()[1:], ('internal', None))
                self.complete(self.supply(code))
            self.assertEqual(d.rational_p0_input()[1:], ('internal', expected))
            dataset = gdal.Open(w.snapshot()['po_internal_result']['source_path'])
            self.assertEqual(dataset.GetGeoTransform()[1], float(key))
            dataset = None

    def test_change_assumption_preserves_raster_sources_and_updates_mean(self):
        from caumax_consulta.internal_po_rules import options_for
        d, w = self.fx.dialog, self.fx.widget
        self.complete(self.supply('211'))
        w.po_source_checks['internal'].click()
        info = w.snapshot()['po_internal_info']
        self.assertIn('211', info['codes'])
        self.assertTrue(any('supone' in note for note in info['notes']))
        option = next(opt for opt in options_for('211') if 'viveros' in opt.description)
        w.internal_po_overrides_changed.emit({'211': option.key})
        self.complete(self.pending())
        state = w.snapshot()
        self.assertEqual({row['code'] for row in state['po_internal_info']['rows']}, {option.code})
        self.assertEqual(d.rational_p0_input()[2], 0.)
        self.assertEqual(d.rational_p0_input()[2], state['po_internal_result']['mean_mm'])
        self.fx.assert_originals()

    def test_buffer_failure_keeps_original_crop(self):
        self.select_and_crop()
        d, w = self.fx.dialog, self.fx.widget
        original = d._po_internal_clip_path
        field = w.po_internal_buffer_metres
        field.setValue(875)
        field.editingFinished.emit()
        task = self.pending()
        with patch('caumax_consulta.clc2000.clip_basin', side_effect=ValueError('Sin contexto.')):
            self.assertFalse(task.run())
        task.finished(False)
        self.assertIn('Sin contexto', w.po_internal_status_label.text())
        self.assertEqual(d._po_internal_clip_path, original)
        self.assertEqual(field.value(), 500)
        self.assertEqual(d.rational_p0_input()[2], 8)
        self.assertTrue(original.exists())
