"""The free outlet reuses the real SCS chart without opening Método Racional."""
from dataclasses import replace
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QFileDialog, QStyle, QStyleOptionComboBox
from qgis.core import QgsApplication

import test_free_basin_chain as outlets
from test_basin_hydrology_widget import PERIODS, result, saved_state
from caumax_consulta import free_basin_products
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.native_decimal import format_decimal
from caumax_consulta.runoff_comparison import scs_runoff_depth
from caumax_consulta.storm_blocks_state import DURATION_TC_L10_85, normalise_storm_state
from caumax_consulta.storm_rain_export import read_storm_pluviogram


class FreeBasinSCSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        original_font = self.app.font()
        self.addCleanup(self.app.setFont, original_font)
        font = QFont(original_font)
        font.setPointSize(12)
        self.app.setFont(font)
        self.enterContext(patch('caumax_consulta.basin_erosivity_controller.BasinErosivityController._calculate'))
        case = self.case = outlets.FreeBasinChain()
        case.setUp()
        self.addCleanup(case.doCleanups)
        plugin, window, held = case._free_analysis_plugin()
        self.plugin = plugin
        self.held = held
        self.addCleanup(window.close)
        self.addCleanup(lambda: case.project.removeMapLayers(list(set(case.project.mapLayers()) - held)))
        self.addCleanup(plugin._close_dialogs)
        self.dialog = plugin._free_basin_ready(
            free_basin_products.build_layers(case.source, case.directory))
        case._wait(self.dialog)
        self.hydrology = self.dialog.basin_hydrology_widget
        self.storm = self.dialog.storm_blocks_widget
        self.area = self.dialog.analysis.area_m2
        self.fingerprint = basin_fingerprint(self.dialog.analysis)
        self.enterContext(patch.object(self.dialog._torrentiality_controller, 'rational_input',
                                       return_value=(self.fingerprint, 'I1/Id', 9.25)))
        self.rain = (32.8, 42.8, 50.6, 61.0789, 77.87, 99.67)
        self.restore_po(4.56789)
        self.storm.recalculate()

    def restore_po(self, value):
        state = saved_state(basin_fingerprint=self.fingerprint, basin_area_m2=self.area,
                            rainfall_results={str(t): result(p, area=self.area)
                                              for t, p in zip(PERIODS, self.rain)},
                            input_period=25., p0_result=None,
                            po_miteco_result=result(value, area=self.area))
        self.hydrology.restore(state)

    def test_save_button_transfers_both_modes_and_manual_uses_active_basic_po(self):
        self.dialog.analysis_tabs.setCurrentIndex(4)
        calculation = self.dialog.scs_calculation_widget
        self.assertEqual(calculation.mode_combo.currentData(), 'synthetic')
        self.assertTrue(self.storm.isVisible())
        self.assertTrue(calculation.manual.isHidden())
        self.assertTrue(calculation.save_button.isEnabled())
        synthetic = self.case.directory / 'sintetico.csv'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(synthetic), '')):
            calculation.save_button.click()
        ends, depths = read_storm_pluviogram(synthetic)
        self.assertEqual(ends, tuple(row.end_minutes * 60 for row in self.storm.result.blocks))
        self.assertEqual(depths, tuple(row.depth_mm for row in self.storm.result.blocks))

        draft = dict(mode='manual', durations_minutes=[4., 7., 1.5], depths_mm=[2., None, 18.5],
                     antecedent_moisture='wet')
        calculation.restore_user_rainfall(draft)
        self.assertTrue(self.storm.isHidden())
        self.assertTrue(calculation.manual.isVisible())
        self.assertFalse(calculation.save_button.isEnabled())

        calculation.restore_user_rainfall(dict(draft, depths_mm=[2., 0., 18.5]))
        self.assertTrue(calculation.save_button.isEnabled())
        with patch.object(self.dialog._torrentiality_controller, 'rational_input', return_value=None):
            self.dialog._refresh_snczi_storm_inputs()
            self.assertIsNone(self.storm.result)
            self.assertAlmostEqual(calculation.manual.runoff_snapshot().threshold_mm, 4.56789 * .4417)
        manual = self.case.directory / 'medido.csv'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(manual), '')):
            calculation.save_button.click()
        ends, depths = read_storm_pluviogram(manual)
        self.assertEqual(ends, (240., 660., 750.))
        self.assertEqual(depths, (2., 0., 18.5))
        self.restore_po(None)
        self.assertIsNone(calculation.manual.runoff_snapshot())
        self.assertTrue(calculation.save_button.isEnabled())
        calculation.mode_combo.setCurrentIndex(calculation.mode_combo.findData('synthetic'))
        self.assertTrue(self.storm.isVisible())
        calculation.mode_combo.setCurrentIndex(calculation.mode_combo.findData('manual'))
        self.assertEqual(calculation.rainfall(), ((4., 11., 12.5), (2., 0., 18.5)))

    def test_project_restores_manual_draft_and_mode(self):
        draft = dict(mode='manual', durations_minutes=[8., 7., 4.], depths_mm=[0., None, 16.25],
                     antecedent_moisture='dry')
        self.dialog.scs_calculation_widget.restore_user_rainfall(draft)
        path = self.dialog.save_project(self.case.directory / 'pluviograma.hidrocuenca')
        self.plugin._close_dialogs()
        self.case.project.removeMapLayers(list(set(self.case.project.mapLayers()) - self.held))
        with patch('caumax_consulta.portable_project.results_directory', return_value=self.case.directory):
            project = outlets.unpack_project(path)
        dialog = outlets.open_native_session(self.plugin, project.saved, project=project)
        self.case._wait(dialog)
        calculation = dialog.scs_calculation_widget
        self.assertEqual(calculation.user_rainfall_snapshot(), draft)
        self.assertFalse(calculation.save_button.isEnabled())

    def test_selected_basic_po_drives_SCS_without_a_rational_coefficient(self):
        w = self.storm
        self.dialog.analysis_tabs.setCurrentIndex(4)
        self.assertIsNotNone(w.result, w.status_label.text())
        self.assertEqual(w.result.inputs.precipitation_mm, self.rain[3])
        self.assertEqual(w.result.inputs.torrentiality, 9.25)
        self.assertEqual(w.result.inputs.area_km2, self.area / 1e6)
        self.assertIsNone(self.dialog._free_flow)
        self.assertTrue(w.moisture_combo.isVisible())
        self.assertTrue(w.moisture_label.isVisible())
        self.assertTrue(w.block_plot.show_scs_runoff)
        rainfall = w.result
        runoff = w.runoff_snapshot()
        self.assertEqual(runoff.threshold_mm, 4.56789)
        self.assertAlmostEqual(sum(runoff.incremental_mm), scs_runoff_depth(rainfall.total_depth_mm, 4.56789))
        self.assertEqual(w.block_table.columnCount(), 8)
        self.assertEqual(w.block_table.item(w.block_table.rowCount() - 1, 5).data(Qt.UserRole),
                         runoff.total_mm)
        for condition, factor in (('wet', .4417), ('dry', 2.4191), ('normal', 1.)):
            with self.subTest(condition=condition):
                w.moisture_combo.setCurrentIndex(w.moisture_combo.findData(condition))
                self.assertIs(w.result, rainfall)
                self.assertEqual(w.runoff_snapshot().threshold_mm, 4.56789 * factor)
                value = format_decimal(4.56789 * factor, '.2f')
                self.assertEqual(w.runoff_po_label.text(), f'Po básico: 4,57 mm · Po de cálculo: {value} mm')
                self.assertTrue(w.block_plot.show_scs_runoff)

        w._toggle_legend('runoff')
        self.assertFalse(w.block_plot.show_scs_runoff)
        mode = self.dialog.scs_calculation_widget.mode_combo
        mode.setCurrentIndex(mode.findData('manual'))
        mode.setCurrentIndex(mode.findData('synthetic'))
        self.assertTrue(w.block_plot.show_scs_runoff)

    def test_exact_L10_85_duration_updates_without_moving_the_whole_course_Tc(self):
        dialog, w = self.dialog, self.storm
        whole = 1.31456789
        alternative = 1.1120321

        def recalculate(tc):
            dialog.analysis = replace(dialog.analysis, values=dict(dialog.analysis.values,
                                      tc_h=whole, tc_10_85_h=tc))
            dialog._refresh_snczi_storm_inputs()
            w.recalculate()

        recalculate(alternative)
        self.assertEqual([w.duration_mode_combo.itemText(i) for i in range(w.duration_mode_combo.count())],
                         ['Tc', 'Tc [L10-85]', 'Otra (h)'])
        self.assertEqual(w.result.duration_minutes, whole * 60)
        original_controls = w.snapshot()
        index = w.duration_mode_combo.findData(DURATION_TC_L10_85)
        w.duration_mode_combo.setCurrentIndex(index)
        w.block_count.setValue(17)
        w.recalculate()
        self.assertEqual(w.result.duration_minutes, alternative * 60)
        self.assertEqual(w.result.config.block_minutes, alternative * 60 / 17)
        self.assertEqual(w.result.tc_point.duration_minutes, whole * 60)
        self.assertEqual(w.result.inputs.concentration_time_h, whole)
        plot = w.block_plot
        legend = {item[1]: item for item in plot.legend_items()}
        for key, label in (('threshold', 'Umbral Po'), ('coefficient', 'Coeficiente Ci')):
            with self.subTest(legend=label):
                box, _key, _color, text, _kind, visible, available = legend[key]
                self.assertEqual(text, label)
                self.assertTrue(available)
                position = box.center().toPoint()
                event = SimpleNamespace(pos=lambda: position, globalPos=lambda: plot.mapToGlobal(position))
                with patch('caumax_consulta.storm_blocks_widget.QToolTip.showText') as tooltip:
                    plot._hover(event)
                self.assertEqual(tooltip.call_args.args[1].splitlines()[0],
                                 ('Ocultar ' if visible else 'Mostrar ') + label)
        QTest.mouseClick(plot, Qt.LeftButton, pos=legend['coefficient'][0].center().toPoint())
        self.assertTrue(plot.show_runoff_coefficient)
        ticks = plot._time_ticks()
        self.assertTrue(all(label.isdigit() for _, label in ticks))
        self.assertEqual(ticks[-1], (alternative * 60, '67'))
        self.assertEqual(plot.view, (0., alternative * 60))
        self.assertFalse(w.idf_plot.compact_axes)

        state = normalise_storm_state(dialog.get_smoothing_state()['storm_blocks'])
        self.assertEqual(state['inputs']['tc_10_85_h'], alternative)
        self.assertEqual(state['controls']['duration_hours'], alternative)
        recalculate(None)
        self.assertIsNone(w.result)
        self.assertIn('Tc [L10-85]', w.status_label.text())
        w.restore(original_controls)
        w.recalculate()
        self.assertEqual(w.result.duration_minutes, whole * 60)

        w.restore(state['controls'])
        recalculate(.432198765)
        self.assertEqual(w.duration_mode_combo.currentIndex(), index)
        self.assertEqual(w.result.duration_minutes, .432198765 * 60)
        self.assertEqual(w.result.config.block_minutes, .432198765 * 60 / 17)

    def test_L10_85_and_selected_moisture_reopen_from_project_with_runoff_visible(self):
        w = self.storm
        w.duration_mode_combo.setCurrentIndex(w.duration_mode_combo.findData(DURATION_TC_L10_85))
        w.recalculate()
        w.moisture_combo.setCurrentIndex(w.moisture_combo.findData('wet'))
        w._toggle_legend('runoff')
        self.assertFalse(w.snapshot()['show_scs_runoff'])
        path = self.dialog.save_project(self.case.directory / 'escorrentia.hidrocuenca')
        self.plugin._close_dialogs()
        self.case.project.removeMapLayers(list(set(self.case.project.mapLayers()) - self.held))
        with patch('caumax_consulta.portable_project.results_directory', return_value=self.case.directory):
            project = outlets.unpack_project(path)
        saved = project.saved.smoothing_state['storm_blocks']['controls']
        self.assertEqual(saved['antecedent_moisture'], 'wet')
        self.assertFalse(saved['show_scs_runoff'])
        dialog = outlets.open_native_session(self.plugin, project.saved, project=project)
        self.case._wait(dialog)
        reopened = dialog.storm_blocks_widget
        self.assertEqual(reopened.duration_mode_combo.currentData(), DURATION_TC_L10_85)
        self.assertEqual(reopened.moisture_combo.currentData(), 'wet')
        self.assertEqual(reopened.snapshot()['antecedent_moisture'], 'wet')
        self.assertTrue(reopened.snapshot()['show_scs_runoff'])
        self.assertEqual(reopened.snapshot()['duration_hours'], dialog.analysis.values.get('tc_10_85_h'))

    def test_SCS_controls_and_chart_at_dialog_width(self):
        dialog, w = self.dialog, self.storm
        dialog.analysis_tabs.setCurrentIndex(4)
        dialog.resize(458, 820)
        w.duration_mode_combo.setCurrentIndex(w.duration_mode_combo.findData(DURATION_TC_L10_85))
        QTest.qWait(120)
        groups = (w.duration_controls, w.block_count, w.block_minutes, w.pattern_combo)
        self.assertEqual(len({control.mapTo(w.controls, QPoint()).y() for control in groups}), 1)
        self.assertEqual(w.controls_scroll.horizontalScrollBar().maximum(), 0)
        self.assertGreater(w.moisture_combo.mapTo(w, QPoint()).y(),
                           w.pattern_combo.mapTo(w, QPoint()).y())
        combo = w.pattern_combo
        option = QStyleOptionComboBox()
        combo.initStyleOption(option)
        label = combo.compact_text(combo.currentIndex()) if combo.compact else combo.currentText()
        edit = combo.style().subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, combo)
        self.assertGreaterEqual(edit.width() - 3, combo.fontMetrics().horizontalAdvance(label))
        self.assertTrue(w.pluviogram_disclosure.isVisible())
        self.assertTrue(w.block_export_button.isHidden())
        self.assertTrue(w.export_button.isHidden())
        margins = w.block_panel.layout().contentsMargins()
        self.assertEqual((margins.left(), margins.top(), margins.right(), margins.bottom()), (0, 0, 0, 0))
        self.assertEqual(w.block_plot.width(), w.block_panel.width())
        self.assertTrue(w.inputs_label.text().startswith('A = '))
        self.assertEqual(w.source_label.text(), 'IDF genérica 5.2-IC')
        self.assertTrue(w.block_plot.compact_axes)
        self.assertLess(w.block_plot.height() - w.block_plot.plot_rect().bottom(),
                        w.idf_plot.height() - w.idf_plot.plot_rect().bottom())
        w.duration_mode_combo.setCurrentIndex(w.duration_mode_combo.findData('custom'))
        QTest.qWait(120)
        self.assertEqual(len({control.mapTo(w.controls, QPoint()).y() for control in groups}), 1)
        self.assertFalse(w.duration_hours.isHidden())

    def test_SCS_save_button_and_synthetic_summary_are_compact(self):
        dialog, storm = self.dialog, self.storm
        dialog.analysis_tabs.setCurrentIndex(4)
        calculation = dialog.scs_calculation_widget
        combo, save = calculation.mode_combo, calculation.save_button
        dialog.resize(458, 820)
        QTest.qWait(70)
        initial_height = combo.height()
        self.assertEqual(save.height(), initial_height)
        font = QFont(combo.font())
        font.setPointSizeF(font.pointSizeF() + 3)
        combo.setFont(font)
        dialog.resize(620, 820)
        for mode in ('synthetic', 'manual', 'synthetic'):
            with self.subTest(mode=mode):
                combo.setCurrentIndex(combo.findData(mode))
                QTest.qWait(70)
                self.assertGreater(combo.height(), initial_height)
                self.assertEqual(save.height(), combo.height())

        for period, depth in ((100, '77,87'), (500, '99,67')):
            with self.subTest(period=period):
                self.hydrology.period_spin.setValue(period)
                storm.recalculate()
                self.assertEqual(storm.result.inputs.return_period, period)
                self.assertIn(f'Pd-T{period}={depth}mm', storm.inputs_label.text())
                self.assertNotIn(f'T = {period} años', storm.inputs_label.text())
                summary = storm.summary_label.text()
                self.assertRegex(summary, r'^Aguacero de cálculo: I = .+ mm/h -- D = .+ min -- P = .+ mm\.$')

    def test_SCS_calculation_details_copy_selection_and_whole_table_with_headers(self):
        dialog, storm = self.dialog, self.storm
        dialog.analysis_tabs.setCurrentIndex(4)
        dialog.resize(620, 900)
        QTest.qWait(120)
        table = storm.block_table
        dialog.body_scroll.ensureWidgetVisible(table)
        QTest.qWait(70)
        headers = ['Bloque', 'Intervalo (min)', 'P (mm)', 'I (mm/h)', 'ΣP (mm)',
                   'ΣEi (mm)', 'Escorrentía Ei (mm)', 'Coeficiente Ci (adim.)']
        rows = [[table.item(row, col).text() for col in range(table.columnCount())]
                for row in range(table.rowCount())]
        clipboard = self.app.clipboard()
        self.addCleanup(clipboard.setText, clipboard.text())

        start = table.visualItemRect(table.item(0, 2)).center()
        end = table.visualItemRect(table.item(1, 3)).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=start)
        QTest.mouseClick(table.viewport(), Qt.LeftButton, modifier=Qt.ShiftModifier, pos=end)
        self.assertEqual({(item.row(), item.column()) for item in table.selectedIndexes()},
                         {(0, 2), (0, 3), (1, 2), (1, 3)})
        self.assertEqual(storm.block_plot.selected_interval, 1)
        QTest.keyClick(table, Qt.Key_C, Qt.ControlModifier)
        selected = [headers[2:4], rows[0][2:4], rows[1][2:4]]
        self.assertEqual(clipboard.text(), '\n'.join('\t'.join(line) for line in selected))

        copy_all = next(action for action in table.actions() if action.text() == 'Copiar tabla')
        copy_all.trigger()
        self.assertEqual(clipboard.text(), '\n'.join('\t'.join(line) for line in [headers, *rows]))
        storm.block_plot.interval_selected.emit(2)
        self.assertEqual(storm.block_plot.selected_interval, 2)
        self.assertEqual({item.row() for item in table.selectedIndexes()}, {2})

    def test_po_change_missing_zero_and_refresh_after_guard_only_update_runoff(self):
        w = self.storm
        rainfall = w.result
        self.assertIsNotNone(w.runoff_snapshot())
        self.restore_po(None)
        self.assertIs(w.result, rainfall)
        self.assertIsNone(w.runoff_snapshot())
        self.assertEqual(w.block_table.columnCount(), 5)
        self.assertIn('Umbral Po', w.status_label.text())
        self.assertEqual(w.runoff_po_label.text(), 'Po básico: — · Po de cálculo: —')
        self.assertTrue(w.moisture_combo.isEnabled())
        self.assertFalse(w.block_plot.show_scs_runoff)
        self.restore_po(0.)
        self.assertIs(w.result, rainfall)
        self.assertEqual(w.runoff_snapshot().total_mm, rainfall.total_depth_mm)
        self.assertFalse(w.status_label.text())
        w.set_runoff_context(None)
        self.dialog._refresh_snczi_storm_inputs()
        self.assertEqual(w.runoff_snapshot().threshold_mm, 0.)
        self.hydrology.period_spin.setValue(100)
        w.recalculate()
        self.assertEqual(w.result.inputs.precipitation_mm, self.rain[4])

    def test_pending_po_edit_suspends_only_runoff_and_restored_moisture_adjusts_the_new_threshold(self):
        w = self.storm
        controls = dict(w.snapshot(), antecedent_moisture='wet')
        rainfall = w.result
        editor = SimpleNamespace(model=SimpleNamespace(grid=SimpleNamespace(kind='po500')))
        with patch.object(self.dialog, '_clip_editor', editor):
            self.dialog._refresh_snczi_storm_inputs()
            self.assertIs(w.result, rainfall)
            self.assertIsNone(w.runoff_snapshot())
            self.assertIsNone(w.block_plot.runoff)
        self.restore_po(7.5)
        w.restore(controls)
        self.dialog._refresh_snczi_storm_inputs()
        w.recalculate()
        self.assertEqual(w.runoff_snapshot().threshold_mm, 7.5 * .4417)
        self.assertTrue(w.block_plot.show_scs_runoff)
