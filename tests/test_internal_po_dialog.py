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

    def supply(self, code='112', *, national_code='', inferred_code=''):
        dialog = self.fx.dialog
        a = dialog.analysis
        c = dialog._clc2000_controller
        c._timer.stop()
        feature = CLCFeature(code, 'Uso simulado', bytes(a.geometry_wkb), national_code, inferred_code)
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

    def test_estimate_is_visible_in_all_three_tables_in_both_dialogs(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                if kind == 'snczi':
                    self.fx.open_snczi_clip_dialog()
                code, po = ('31150', 22.) if kind == 'rational' else ('14220', 14.)
                self.complete(self.supply(code[:3], inferred_code=code))
                w = self.fx.widget
                before = w.snapshot()
                self.assertEqual(before['po_internal_result']['mean_mm'], po)
                for panel in [w._internal_panel, *w.po_reference_panels.values()]:
                    if not panel.details_button.isChecked():
                        panel.details_button.click()
                        self.complete(panel._task)
                    self.assertIn('Estimación con SIOSE 2005 100 %', panel.summary.text())
                    self.assertNotIn('1 de 5 cifras', panel.summary.text())
                    self.assertEqual(panel.table.item(2, 1).text(), code)
                    self.assertIn('Estimación con SIOSE 2005', panel.table.item(2, 1).toolTip())
                for key in ('po_miteco_result', 'p0_result'):
                    self.assertEqual(w.snapshot()[key], before[key])

    def test_rational_distinguishes_assumed_and_selected_snczi_codes(self):
        self.check_code_tips()

    def test_snczi_distinguishes_assumed_and_selected_snczi_codes(self):
        self.fx.open_snczi_clip_dialog()
        self.check_code_tips()

    def check_code_tips(self):
        self.complete(self.supply('321', national_code='32120'))
        w = self.fx.widget
        before = w.snapshot()
        for code, choice in (('32122', 'asignación supuesta'), ('32121', 'elección del usuario')):
            if code == '32121':
                w.internal_po_overrides_changed.emit({'32120': code})
                self.complete(self.pending())
            for panel in [w._internal_panel, *w.po_reference_panels.values()]:
                if not panel.details_button.isChecked():
                    panel.details_button.click()
                if getattr(panel, '_task', None):
                    self.complete(panel._task)
                item = panel.table.item(2, 1)
                self.assertEqual(item.text(), code)
                self.assertIn(f'CLC 32120 → SNCZI {code} · {choice}', item.toolTip())
            for key in ('po_miteco_result', 'p0_result'):
                self.assertEqual(w.snapshot()[key], before[key])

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
                self.assertIn('1 código SNCZI en 1 fila.', panel.summary.text())
                self.assertIn('0 de 5 cifras · 1 de 3 cifras', panel.summary.text())
                panel.details_button.click()
                self.assertTrue(panel.table.isHidden())
                self.assertTrue(panel.summary.isHidden())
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
                    self.assertIn(f'1 código SNCZI en {len(rows)} fila', section.summary.text())
                    self.assertIn('cruzar las clases internas con el Po del ráster', section.summary.text())
                    self.assertIn('0 de 5 cifras · 1 de 3 cifras', section.summary.text())
                    self.assertFalse(section.summary.isHidden())
                    self.assertEqual(section.table.columnCount(), 9)
                    self.assertAlmostEqual(sum(r['contribution_mm'] for r in rows), before[record]['mean_mm'])
                    self.assertIn('Superficie válida', section.status.text())
                panel.details_button.click()
                self.assertFalse(panel.table.isHidden())
                first, second = w.po_reference_panels.values()
                first.details_button.click()
                self.assertTrue(first.table.isHidden())
                self.assertTrue(first.summary.isHidden())
                self.assertFalse(second.table.isHidden())
                first.details_button.click()
                self.assertFalse(first.table.isHidden())
                self.assertFalse(first.summary.isHidden())
                self.assertIsNone(first._task)
                self.assertEqual(w.snapshot(), before)
                self.assertEqual(d.rational_p0_input(), active)

    def test_reference_rows_use_their_own_crop_and_do_not_change_the_rational_po(self):
        from qgis.PyQt.QtTest import QTest
        from qgis.core import QgsRectangle
        for mode in ('rational', 'snczi'):
            with self.subTest(mode=mode):
                if mode == 'snczi':
                    self.fx.open_snczi_clip_dialog()
                self.complete(self.supply('312' if mode == 'rational' else '112'))
                d, w = self.fx.dialog, self.fx.widget
                canvas = self.fx.case.canvas
                canvas.resize(500, 400)
                canvas.setExtent(QgsRectangle(0, 0, 225, 225))
                canvas.show()
                w.set_po_source('internal')
                before = w.snapshot()
                active = d.rational_p0_input()
                highlight = d._internal_po_highlight
                for key, kind in (('miteco500', 'po500'), ('adr100', 'po')):
                    panel = w.po_reference_panels[key]
                    panel.details_button.click()
                    self.complete(panel._task)
                    table = panel.table
                    table.cellClicked.emit(2, 1)
                    task = highlight._task
                    self.assertIsNotNone(task)
                    self.complete(getattr(d, '_' + kind + '_clip_task'))
                    layer = d._active_clip_layer(kind)
                    self.assertIsNotNone(layer)
                    self.complete(task)
                    for _ in range(100):
                        if highlight._item is not None:
                            break
                        QTest.qWait(20)
                    self.assertIsNotNone(highlight._item, self.fx.bar.mock_calls)
                    self.assertEqual(highlight._layer_id, layer.id())
                    area = sum(f.geometry().area() for f in highlight._mask[0].getFeatures())
                    self.assertAlmostEqual(area, table._rows[0]['area_km2'] * 1e6)
                    table.cellClicked.emit(2, 5)
                    self.assertIsNone(highlight._item)
                    table.cellClicked.emit(2, 0)
                    first_task = highlight._task
                    table.cellClicked.emit(2, 5)
                    self.assertTrue(first_task.isCanceled())
                    first_task.finished(True)
                    self.assertIsNot(highlight._task, first_task)
                    panel.details_button.click()
                    self.assertIsNone(highlight._task)
                    self.assertIsNone(highlight._mask)
                self.assertEqual(active, d.rational_p0_input())
                self.assertEqual(before, w.snapshot())
                self.fx.assert_originals()

    def test_open_reference_rebuilds_after_arrival_of_classes_and_edited_values(self):
        w = self.fx.widget
        section = w.po_reference_panels['miteco500']
        section.details_button.click()
        self.complete(section._task)
        self.assertEqual(section.table._rows[0]['group'], '—')
        self.assertTrue(section.summary.isHidden())
        self.assertIn('Falta la clasificación interna', section.status.text())
        self.complete(self.supply('312', national_code='31200'))
        self.complete(section._task)
        self.assertEqual(section.table._rows[0]['group'], 'C')
        self.assertIn('1 de 5 cifras · 0 de 3 cifras', section.summary.text())
        self.fx.crop('po500')
        self.fx.finish_edit(self.fx.begin_edit('po500', 40))
        self.assertTrue(section.table.isHidden())
        self.complete(section._task)
        self.assertIn('editada', section.title.text())
        self.assertIn(40., {r['po'] for r in section.table._rows})
        self.assertAlmostEqual(sum(r['contribution_mm'] for r in section.table._rows),
                               w.snapshot()['po_miteco_result']['mean_mm'])
        self.fx.assert_originals()

    def test_reference_counts_distinct_uses_across_groups_and_po_values(self):
        self.complete(self.supply('312'))
        section = self.fx.widget.po_reference_panels['miteco500']
        section.details_button.click()
        self.complete(section._task)
        row = section.table._rows[0]
        section.table.set_rows([
            row, dict(row, po=29), dict(row, group='B'),
            dict(row, code='31300', description='Bosque mixto'),
            dict(row, code='—', group='—', description='Sin clasificación interna'),
        ])
        self.assertIn('2 códigos SNCZI distintos en 5 filas', section.table.summary_text(''))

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
            expected_labels = {
                'miteco500': f'MITECO 500x500m · MDT {key}x{key}m',
                'adr100': f'AdrlBallesteros 100x100m · MDT {key}x{key}m',
                'internal': f'HidroCAUMAX CLC 25x25m · MDT {key}x{key}',
                'siose': f'HidroCAUMAX SIOSE-AR-5x5m · MDT {key}x{key}m',
            }
            self.assertEqual({source: check.text() for source, check in w.po_source_checks.items()}, expected_labels)
            self.assertTrue(w.po_source_checks['siose'].font().strikeOut())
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
        self.assertIn('1 asignación supuesta', w._internal_panel.summary.text())
        self.assertIn('CLC 211 → SNCZI 21100 · asignación supuesta', w.po_internal_table.item(2, 1).toolTip())
        self.assertTrue(any('supone' in note for note in info['notes']))
        option = next(opt for opt in options_for('211') if 'viveros' in opt.description)
        w.internal_po_overrides_changed.emit({'211': option.key})
        self.complete(self.pending())
        state = w.snapshot()
        self.assertIn('0 asignaciones supuestas', w._internal_panel.summary.text())
        self.assertIn('elección del usuario', w.po_internal_table.item(2, 1).toolTip())
        self.assertNotIn('asignación supuesta', w.po_internal_table.item(2, 1).toolTip())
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
