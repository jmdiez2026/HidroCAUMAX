"""Qt interaction with exact storm duration and the compact vertical layout."""
from copy import deepcopy
import math
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QWheelEvent
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QPushButton, QScrollArea,
)
from qgis.core import QgsApplication

from caumax_consulta import storm_blocks_widget as ui
from caumax_consulta.storm_blocks import STORM_PATTERNS, calculate_storm
from caumax_consulta.storm_blocks_state import normalise_controls


def native_inputs(**changes):
    values = dict(area_km2=15.93012345, precipitation_mm=80.76123456,
                  daily_intensity_mm_h=2.67, concentration_time_h=4.1112345,
                  torrentiality=9.1234567,
                  return_period=35.)
    values.update(changes)
    return values


class StormBlocksWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.original_font = self.app.font()
        self.app.setFont(QFont('DejaVu Sans', 9))
        self.widget = ui.StormBlocksWidget()
        self.widget.resize(670, 900)
        self.widget.show()
        self.app.processEvents()

    def tearDown(self):
        self.widget.dispose()
        self.widget.close()
        if not sip.isdeleted(self.widget):
            sip.delete(self.widget)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        self.app.setFont(self.original_font)

    def ready(self, **changes):
        self.widget.set_inputs(native_inputs(**changes))
        self.widget.recalculate()
        self.app.processEvents()
        self.assertIsNotNone(self.widget.result)
        return self.widget.result

    def test_requested_controls_and_vertical_order_with_details_table_open_by_default(self):
        w = self.widget
        self.assertEqual(w.duration_label.text(), 'Duración: D (h)')
        self.assertEqual(w.pattern_label.text(), 'Patrón temporal')
        self.assertEqual(w.moisture_label.text(), 'Humedad Antecedente')
        self.assertEqual(w.moisture_combo.currentData(), 'normal')
        self.assertEqual([w.moisture_combo.itemText(i) for i in range(w.moisture_combo.count())],
                         ['Normal Po-II', 'Suelo seco Po -I', 'Suelo húmedo Po-III'])
        self.assertEqual(w.duration_mode_combo.currentData(), 'tc')
        self.assertEqual([w.duration_mode_combo.itemText(i) for i in range(2)], ['Tc', 'Otra (h)'])
        self.assertLessEqual(w.duration_mode_combo.width(), 100)
        self.assertEqual(w.duration_mode_combo.width(), w.duration_mode_combo.sizeHint().width())
        self.assertEqual(w.block_minutes.width(), w._block_minutes_target_width)
        self.assertGreater(w.block_minutes.width(), w._block_minutes_natural_width)
        self.assertTrue(w.duration_hours.isHidden())
        self.assertEqual(w.block_count.value(), 10)
        self.assertIsNone(w.snapshot()['block_minutes'])
        self.assertEqual([(w.pattern_combo.itemData(i), w.pattern_combo.itemText(i))
                          for i in range(w.pattern_combo.count())], list(STORM_PATTERNS))
        self.assertEqual(w.export_button.text(), 'Exportar XLS')
        self.assertEqual(w.block_export_button.text(), 'Exportar XLS')
        self.assertEqual(w.export_button.height(), 17)
        self.assertEqual(w.panels_layout.direction(), QBoxLayout.TopToBottom)
        self.assertLess(w.panels_layout.indexOf(w.block_panel), w.panels_layout.indexOf(w.idf_panel))
        self.assertLess(w.block_panel.layout().indexOf(w.block_plot),
                        w.block_panel.layout().indexOf(w.block_table_section))
        self.assertLess(w.idf_panel.layout().indexOf(w.idf_plot),
                        w.idf_panel.layout().indexOf(w.idf_table_section))
        self.assertFalse(w.block_table.isHidden())
        self.assertTrue(w.idf_table.isHidden())
        self.assertEqual(w.pluviogram_disclosure.text(), 'Detalles del cálculo')
        self.assertEqual(w.idf_disclosure.text(), 'Valores de la curva IDF')
        self.assertTrue(w.snapshot()['pluviogram_table_expanded'])
        self.assertLess(w.main_layout.indexOf(w.inputs_label), w.main_layout.indexOf(w.summary_label))
        self.assertLess(w.main_layout.indexOf(w.summary_label), w.main_layout.indexOf(w.controls_scroll))
        self.assertFalse(w.export_button.isEnabled())
        self.assertNotIn('HidroMet', w.source_label.text())
        self.assertNotIn('Cuadrícula', [control.text() for control in w.findChildren(QCheckBox)])
        self.assertFalse({'Formato', 'Restablecer vista'} &
                         {control.text() for control in w.findChildren(QPushButton)})
        for removed in ('grid_check', 'idf_format_button', 'block_format_button',
                        'idf_reset_button', 'block_reset_button'):
            self.assertFalse(hasattr(w, removed))
        controls = (w.ordinate_label, w.ordinate_combo,
                    w.accumulated_check)
        self.assertEqual([c.text() for c in w.block_controls.findChildren(QCheckBox)], ['Acumulada'])
        self.assertIsNone(w.block_controls.findChild(QScrollArea))
        self.assertTrue(all(c.parent() is w.block_controls for c in controls))
        w.resize(1120, 960)
        for _ in range(4):
            self.app.processEvents()
        self.assertTrue(all(left.geometry().right() < right.geometry().left()
                            for left, right in zip(controls, controls[1:])))
        centers = [control.geometry().center().y() for control in controls]
        self.assertLessEqual(max(centers) - min(centers), 1)

    def test_duration_groups_are_contiguous_left_aligned_in_both_basin_contexts(self):
        w = self.widget
        self.ready()
        spacing = w.controls_layout.horizontalSpacing()
        for context in ('rational', 'snczi'):
            w.set_source_context(context)
            for width in (670, 1120, 400):
                w.resize(width, 900)
                for mode in ('tc', 'custom', 'tc'):
                    with self.subTest(context=context, width=width, mode=mode):
                        w.duration_mode_combo.setCurrentIndex(w.duration_mode_combo.findData(mode))
                        for _ in range(3):
                            self.app.processEvents()
                            w.fit_width(width)
                        groups = (w.duration_controls, w.block_count, w.block_minutes,
                                  w.pattern_combo, w.moisture_combo)
                        positions = [group.mapTo(w.controls, QPoint()) for group in groups]
                        self.assertEqual(positions[0].x(), 0)
                        self.assertEqual(len({pos.y() for pos in positions[:3]}), 1)
                        self.assertEqual(positions[3].y(), positions[4].y())
                        self.assertEqual(w.moisture_combo.isEnabled(), context == 'rational')
                        for index in range(4):
                            if index == 2 and positions[3].y() > positions[2].y():
                                self.assertLess(width, 1120)
                                self.assertEqual(positions[3].x(), 0)
                                continue
                            self.assertEqual(positions[index + 1].x(),
                                positions[index].x() + groups[index].width() + spacing)
                        for title, combo in ((w.pattern_label, w.pattern_combo),
                                             (w.moisture_label, w.moisture_combo)):
                            self.assertTrue(title.isVisible())
                            self.assertEqual(title.x(), combo.x())
                            self.assertLess(title.geometry().bottom(), combo.y())
                            self.assertGreaterEqual(title.width(), title.fontMetrics().horizontalAdvance(title.text()))
                            self.assertTrue(w.controls.rect().contains(combo.geometry()))
                        self.assertEqual(w.duration_hours.isHidden(), mode == 'tc')
                        self.assertEqual(w.duration_mode_combo.x(), 0)
                        if mode == 'custom':
                            self.assertEqual(w.duration_hours.x(), w.duration_mode_combo.width()
                                             + w.duration_controls.layout().spacing())
                        else:
                            # No reserved space for the hidden hours editor.
                            expected = max(w.duration_mode_combo.width(),
                                w.duration_label.fontMetrics().horizontalAdvance(w.duration_label.text())
                                + 2 + (w.duration_warning.width() + 2 if context == 'snczi' else 0))
                            self.assertEqual(w.duration_controls.width(), expected)
                        if width == 1120:
                            self.assertGreater(w.controls.width() - positions[-1].x()
                                               - w.moisture_combo.width(), 100)

    def test_calculation_details_table_has_compact_columns_and_rows(self):
        w = self.widget
        self.ready()
        table = w.block_table
        self.assertFalse(table.isHidden())
        self.assertLess(table.width(), 500)
        self.assertTrue(all(table.columnWidth(column) < 120 for column in range(table.columnCount())))
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 18)
        self.assertLessEqual(table.verticalHeader().sectionSize(0), 22)

    def _check_graph_rows(self, controls, *, one_line=False):
        panel = self.widget.block_controls
        self.assertNotIsInstance(panel, QScrollArea)
        for i, control in enumerate(controls):
            self.assertTrue(control.isVisible())
            self.assertTrue(panel.rect().contains(control.geometry()),
                            (panel.rect(), control.geometry(), control.objectName()))
            self.assertGreaterEqual(control.width(), control.minimumSizeHint().width())
            for other in controls[:i]:
                self.assertFalse(control.geometry().intersects(other.geometry()))
        if one_line:
            centers = [control.geometry().center().y() for control in controls]
            self.assertLessEqual(max(centers) - min(centers), 1)
        self.assertLessEqual(len({control.y() for control in controls[2:]}), 2)

    def test_chart_controls_wrap_without_horizontal_scrolling(self):
        w = self.widget
        self.ready()
        controls = (w.ordinate_label, w.ordinate_combo,
                    w.accumulated_check)
        for context in ('rational', 'snczi'):
            w.set_source_context(context)
            for width in (1120, 555, 380, 585, 1120):
                with self.subTest(context=context, width=width):
                    w.resize(width, 1200)
                    for _ in range(5):
                        self.app.processEvents()
                    self._check_graph_rows(controls, one_line=width > 1000)

    def test_block_table_centres_and_widens_cumulative_runoff_once_and_fits_last_row(self):
        w = self.widget
        w.resize(1100, 1200)
        self.ready(concentration_time_h=.5)
        for runoff in (None, dict(threshold_mm=8.27, coefficient=.68)):
            w.set_runoff_context(runoff)
            for count in (6, 10, 15, 3):
                w.block_count.setValue(count)
                w.recalculate()
                for _ in range(5):
                    self.app.processEvents()
                table = w.block_table
                self.assertEqual(table.columnCount(), 8 if runoff else 5)
                self.assertEqual(table.rowCount(), count)
                before = [table.columnWidth(i) for i in range(table.columnCount())]
                w._fit_block_columns()
                self.assertEqual(before, [table.columnWidth(i) for i in range(table.columnCount())])
                for i, width in enumerate(before):
                    texts = table.horizontalHeaderItem(i).text().splitlines()
                    texts.extend(table.item(row, i).text() for row in range(count))
                    old = max(table.fontMetrics().horizontalAdvance(t) for t in texts) + 8
                    if i == 5:
                        standard = (old * 11 + 5) // 10
                        self.assertAlmostEqual(width, standard * 1.20, delta=.501)
                        self.assertEqual(table.horizontalHeaderItem(i).textAlignment(), int(Qt.AlignCenter))
                        for row in range(count):
                            self.assertEqual(table.item(row, i).textAlignment(), int(Qt.AlignCenter))
                    else:
                        self.assertAlmostEqual(width, old * 1.10, delta=.501)
                self.assertEqual(table.viewport().height(),
                                 sum(table.rowHeight(r) for r in range(min(count, 10))))
                self.assertEqual(table.verticalScrollBar().isVisible(), count > 10)
                self.assertFalse(table.horizontalScrollBar().isVisible())
                self.assertEqual(table.viewport().width(), sum(before))

    def test_snczi_duration_warning_is_available_on_hover_and_click_without_changing_result(self):
        w = self.widget
        result = self.ready()
        self.assertTrue(w.duration_warning.isHidden())
        w.set_source_context('snczi')
        self.app.processEvents()
        self.assertFalse(w._scs_runoff_available())
        self.assertFalse(w.snapshot()['show_scs_runoff'])
        self.assertEqual(w.duration_mode_combo.currentData(), 'tc')
        self.assertTrue(w.duration_warning.isVisible())
        self.assertIn('cuencas de tamaño &gt;50 km²', w.duration_warning.toolTip())
        self.assertIn('D=Tc', w.duration_warning.accessibleDescription())
        self.assertGreater(w.duration_warning.mapTo(w, QPoint()).x(),
                           w.duration_label.mapTo(w, QPoint()).x())
        with patch.object(ui.QWhatsThis, 'showText') as popup:
            w.duration_warning.click()
        popup.assert_called_once()
        self.assertEqual(popup.call_args.args[1], w.duration_warning.toolTip())
        self.assertIs(w.result, result)
        w.set_source_context('rational')
        self.assertTrue(w.duration_warning.isHidden())

    def test_native_values_and_table_metadata_keep_full_precision(self):
        w = self.widget
        original = native_inputs()
        copied = deepcopy(original)
        w.set_inputs(original)
        w.recalculate()
        expected = calculate_storm(copied, duration_mode='tc')
        self.assertEqual(w.result, expected)
        self.assertEqual(original, copied)
        self.assertEqual(w.result.inputs.precipitation_mm, 80.76123456)
        self.assertEqual(w.result.duration_minutes, copied['concentration_time_h'] * 60)
        self.assertEqual(w.block_table.rowCount(), 10)
        self.assertEqual(w.idf_table.rowCount(), len(expected.idf))
        for index, row in enumerate(expected.blocks):
            self.assertEqual(w.block_table.item(index, 2).data(Qt.UserRole), row.depth_mm)
            self.assertEqual(w.block_table.item(index, 2).text(), ui._number(row.depth_mm))
        self.assertGreater(len(w.idf_plot.curve), 100)
        self.assertTrue(w.export_button.isEnabled())
        original['precipitation_mm'] = 999
        self.assertEqual(w.inputs['precipitation_mm'], copied['precipitation_mm'])

    def _click_legend(self, key):
        plot = self.widget.block_plot
        box = next(item[0] for item in plot.legend_items() if item[1] == key and item[-1])
        QTest.mouseClick(plot, Qt.LeftButton, pos=box.center().toPoint())

    def test_scs_runoff_legend_controls_incremental_red_plot_series(self):
        w = self.widget
        w.set_inputs(native_inputs(), runoff_context={'coefficient': .41, 'threshold_mm': 15.2})
        w.recalculate()
        result = w.result
        self.assertIsNotNone(result)
        self.assertTrue(w._scs_runoff_available())
        self.assertEqual(w.block_table.columnCount(), 8)
        self._click_legend('runoff')
        self.app.processEvents()
        from caumax_consulta.runoff_comparison import scs_interval_runoff, scs_runoff_depth
        increments = scs_interval_runoff(
            (row.cumulative_mm for row in result.blocks), 15.2)
        self.assertEqual(len(increments), len(result.blocks))
        self.assertAlmostEqual(sum(increments), scs_runoff_depth(result.total_depth_mm, 15.2))
        self.assertTrue(w.block_plot.show_scs_runoff)
        self.assertEqual(w.block_plot.scs_runoff, increments)
        image = QImage(800, 420, QImage.Format_ARGB32)
        image.fill(Qt.white)
        painter = QPainter(image)
        w.block_plot.paint_to(painter, QRectF(0, 0, 800, 420))
        painter.end()
        # The first nonzero Ei can be thinner than one screen pixel. Probe
        # the interval with the most room inside both solid colour bands.
        index = max(range(len(increments)), key=lambda i: min(
            increments[i], result.blocks[i].depth_mm - increments[i]))
        row, value = result.blocks[index], increments[index]
        rect = w.block_plot.plot_rect()
        maximum, _ = ui._limits(max(block.depth_mm for block in result.blocks) * 1.12)
        red_y = rect.bottom() - (value / 2 / maximum) * rect.height()
        blue_y = rect.bottom() - ((row.depth_mm + value) / 2 / maximum) * rect.height()
        # A dashed cumulative curve can cross the centre pixel. Require the
        # exact fill colour across most of the interior of each band.
        scale_x = image.width() / w.block_plot.width()
        left = w.block_plot._x(row.start_minutes) * scale_x
        right = w.block_plot._x(row.end_minutes) * scale_x
        margin = (right - left) * .15
        interior = range(math.ceil(left + margin), math.floor(right - margin))
        for y, colour in ((red_y, ui.RUNOFF_BAR_COLOR), (blue_y, w.block_plot.style['color'])):
            py = round(y * image.height() / w.block_plot.height())
            matches = sum(image.pixelColor(px, py) == QColor(colour) for px in interior)
            self.assertGreater(matches, len(interior) / 2)
        self.assertTrue(any(
            image.pixelColor(px, py) == QColor(ui.RUNOFF_CUMULATIVE_COLOR)
            for py in range(round(rect.top() * image.height() / w.block_plot.height()),
                            min(image.height(), round(rect.bottom() * image.height() / w.block_plot.height()) + 1))
            for px in range(round(rect.left() * image.width() / w.block_plot.width()),
                            min(image.width(), round(rect.right() * image.width() / w.block_plot.width()) + 1))))
        self.assertEqual(w.block_table.columnCount(), 8)
        self.assertEqual(w.block_table.horizontalHeaderItem(5).text(), '∑Ei\n(mm)')
        self.assertEqual(w.block_table.horizontalHeaderItem(6).text(), 'Escorrentía Eᵢ\n(mm)')
        for index, value in enumerate(increments):
            self.assertAlmostEqual(w.block_table.item(index, 5).data(Qt.UserRole), sum(increments[:index+1]))
            item = w.block_table.item(index, 6)
            self.assertEqual(item.data(Qt.UserRole), value)
            self.assertEqual(item.foreground().color(), QColor('#c62828'))
            self.assertAlmostEqual(w.block_table.item(index, 7).data(Qt.UserRole),
                                   value / result.blocks[index].depth_mm if result.blocks[index].depth_mm else 0.)
        w.ordinate_combo.setCurrentIndex(w.ordinate_combo.findData('intensity'))
        self.assertTrue(w.block_plot.show_scs_runoff)
        self.assertEqual(w.block_table.columnCount(), 8)
        w.set_runoff_context(None)
        self.assertFalse(w._scs_runoff_available())
        self.assertFalse(w.block_plot.show_scs_runoff)
        self.assertEqual(w.block_table.columnCount(), 5)
        self.assertIs(w.result, result)

    def test_hyetograph_legend_toggles_red_rates_without_changing_depths(self):
        w = self.widget
        w.block_count.setValue(7)
        w.ordinate_combo.setCurrentIndex(w.ordinate_combo.findData('intensity'))
        self.ready(area_km2=16., precipitation_mm=92.10, concentration_time_h=318.36 / 60,
                   torrentiality=9., return_period=100.)
        w.set_runoff_context(dict(coefficient=.3, threshold_mm=42.13))
        w.accumulated_check.setChecked(False)
        self.app.processEvents()
        plot, storm, runoff = w.block_plot, w.result, w.runoff_snapshot()
        self.assertFalse(plot._show_runoff_bars())
        self._click_legend('runoff')
        self.assertTrue(plot._show_runoff_bars())
        self.assertTrue(w.snapshot()['show_scs_runoff'])
        self.assertEqual(len(runoff.incremental_mm), 7)
        self.assertGreater(runoff.total_mm, 0)
        self.assertEqual(runoff.incremental_mm[1], 0.)
        for i, ei in enumerate(runoff.incremental_mm):
            self.assertAlmostEqual(plot._runoff_bar_value(ei), ei * 60 / 45.48)
            self.assertEqual(w.block_table.item(i, 6).data(Qt.UserRole), ei)
            self.assertEqual(w.block_table.item(i, 5).data(Qt.UserRole), runoff.cumulative_mm[i])
        self._click_legend('precipitation')
        high, _, title = plot._axis_scales()[0]
        self.assertEqual(title, 'Intensidad de escorrentía (mm/h)')
        peak = max(runoff.incremental_mm) * 60 / 45.48
        self.assertEqual(high, ui._limits(peak * 1.12)[0])
        row = storm.blocks[runoff.incremental_mm.index(max(runoff.incremental_mm))]
        x = plot._x((row.start_minutes + row.end_minutes) / 2)
        rect = plot.plot_rect()
        y = rect.bottom() - peak / high * rect.height() / 2
        def pixel():
            image = plot.grab().toImage()
            ratio = image.devicePixelRatio()
            return image.pixelColor(round(x * ratio), round(y * ratio))
        self.assertEqual(pixel(), QColor(ui.RUNOFF_BAR_COLOR))
        self._click_legend('runoff')
        self.assertNotEqual(pixel(), QColor(ui.RUNOFF_BAR_COLOR))
        self.assertFalse(plot._show_runoff_bars())
        self._click_legend('runoff')
        w.accumulated_check.setChecked(True)
        self.assertEqual(plot._axis_scales()[1][0], ui._limits(runoff.total_mm * 1.04)[0])
        w.ordinate_combo.setCurrentIndex(w.ordinate_combo.findData('precipitation'))
        self.assertTrue(plot._show_runoff_bars())
        self.assertAlmostEqual(plot._runoff_bar_value(runoff.total_mm), runoff.total_mm)
        self.assertIs(w.result, storm)
        self.assertIs(w.runoff_snapshot(), runoff)

    def test_moisture_recomputes_only_runoff_from_original_po_and_restores_selection(self):
        from caumax_consulta.runoff_comparison import storm_runoff
        w = self.widget
        base = 8.27321234
        args = native_inputs(area_km2=3., precipitation_mm=86.81, daily_intensity_mm_h=3.502,
                             concentration_time_h=.5, torrentiality=10., return_period=100.)
        w.set_inputs(args, runoff_context={'coefficient': .6785, 'threshold_mm': base})
        w.block_count.setValue(5)
        w.recalculate()
        self._click_legend('runoff')
        w.block_table.selectRow(2)
        rain = w.result
        seen = QSignalSpy(w.changed)
        for moisture, factor in (('normal', 1.), ('dry', 2.4191), ('wet', .4417), ('normal', 1.)):
            w.moisture_combo.setCurrentIndex(w.moisture_combo.findData(moisture))
            self.assertIs(w.result, rain)
            self.assertEqual(w.inputs, args)
            self.assertEqual(w.block_plot.selected_interval, 2)
            self.assertEqual(w.snapshot()['antecedent_moisture'], moisture)
            expected = storm_runoff(rain.blocks, base * factor)
            self.assertEqual(w.runoff_snapshot(), expected)
            self.assertEqual(w.block_plot.runoff, expected)
            self.assertIn('Po = ' + ui._number(expected.threshold_mm), w.runoff_comparison_label.text())
            for i in range(5):
                for column, series in enumerate((expected.cumulative_mm, expected.incremental_mm,
                                                 expected.interval_coefficients), 5):
                    self.assertEqual(w.block_table.item(i, column).data(Qt.UserRole), series[i])
        self.assertEqual(len(seen), 3)
        w.moisture_combo.setCurrentIndex(1)
        w.set_runoff_context({'coefficient': .51, 'threshold_mm': 20.})
        self.assertEqual(w.runoff_snapshot().threshold_mm, 20. * 2.4191)
        self.assertEqual(w.runoff_snapshot().total_mm, 0.)
        self.assertIsNone(w.runoff_snapshot().onset_index)
        self.assertIs(w.result, rain)
        saved = w.snapshot()
        w.moisture_combo.setCurrentIndex(2)
        w.restore(saved)
        w.recalculate()
        self.assertEqual(w.runoff_snapshot().threshold_mm, 20. * 2.4191)
        saved.pop('antecedent_moisture')
        w.restore(saved)
        w.recalculate()
        self.assertEqual(w.moisture_combo.currentData(), 'normal')
        self.assertEqual(w.runoff_snapshot().threshold_mm, 20.)
        w.set_runoff_context(None)
        w.moisture_combo.setCurrentIndex(1)
        self.assertIsNone(w.runoff_snapshot())
        self.assertEqual(w.block_table.columnCount(), 5)
        self.assertFalse(w.runoff_comparison_label.isVisible())

    def test_blue_summary_formats_event_coefficient_and_percent_independently(self):
        w = self.widget
        w.block_count.setValue(5)
        w.set_inputs(native_inputs(area_km2=14.25, precipitation_mm=86.81, concentration_time_h=5.1,
                                   torrentiality=9., return_period=100.),
                     runoff_context=dict(coefficient=.41, threshold_mm=42.13))
        w.recalculate()
        summary = w.runoff_comparison_label
        self.assertIn('P = 57,34 mm', summary.text())
        self.assertIn('E = 1,02 mm', summary.text())
        self.assertIn('C = 0,018 (1,79 %)', summary.text())
        self.assertAlmostEqual(w.runoff_snapshot().event_coefficient, .017858061106049424)
        self.assertEqual(w.block_table.item(2, 7).text(), '0,00')
        for threshold, display in ((100., '0,000 (0,00 %)'), (0., '1,000 (100,00 %)')):
            w.set_runoff_context(dict(coefficient=.41, threshold_mm=threshold))
            self.assertIn('C = ' + display, summary.text())

    def test_legend_rescales_each_axis_and_retains_selection_and_data(self):
        w = self.widget
        w.block_count.setValue(5)
        w.set_inputs(native_inputs(area_km2=14.25, precipitation_mm=86.81, concentration_time_h=5.1,
                                   torrentiality=9., return_period=100.),
                     runoff_context=dict(coefficient=.41, threshold_mm=42.13))
        w.recalculate()
        plot = w.block_plot
        original, runoff = w.result, w.runoff_snapshot()
        w.block_table.selectRow(2)
        self._click_legend('runoff')
        self.assertEqual([axis[0] for axis in plot._axis_scales()], [40., 60.])
        self._click_legend('precipitation')
        left, right = plot._axis_scales()
        self.assertAlmostEqual(left[0], .6)
        self.assertEqual(left[2], 'Escorrentía por bloque (mm)')
        self.assertEqual(right[0], 1.25)
        self._click_legend('coefficient')
        self.assertFalse(w.accumulated_check.isChecked())
        left, right = plot._axis_scales()
        self.assertAlmostEqual(left[0], .6)
        self.assertAlmostEqual(right[0], .125)
        self.assertIn('0,025', [plot._tick_text(tick) for tick in right[1]])
        # Verify the right axis rescales the dots themselves, not just tick text.
        rect = plot.plot_rect()
        x = plot._x(original.blocks[-1].start_minutes)
        y = rect.bottom() - runoff.interval_coefficients[-1] / right[0] * rect.height()
        image = plot.grab().toImage()
        ratio = image.devicePixelRatio()
        self.assertLess(image.pixelColor(round(x * ratio), round(y * ratio)).lightness(), 40)
        self._click_legend('threshold')
        self.assertEqual(plot._axis_scales(), (left, right))
        self._click_legend('runoff')
        empty, ci_only = plot._axis_scales()
        self.assertFalse(empty[1])
        self.assertEqual(ci_only, right)
        self._click_legend('coefficient')
        self.assertIsNone(plot._axis_scales()[1][0])
        w.accumulated_check.setChecked(True)
        self.assertIsNone(plot._axis_scales()[1][0])
        self._click_legend('precipitation')
        self.assertEqual([axis[0] for axis in plot._axis_scales()], [40., 60.])
        self._click_legend('runoff')
        w.ordinate_combo.setCurrentIndex(w.ordinate_combo.findData('intensity'))
        left, right = plot._axis_scales()
        self.assertEqual(left[2], 'Intensidad (mm/h)')
        self.assertEqual(right[0], 60.)
        self.assertTrue(plot._show_runoff_bars())
        self.assertIs(w.result, original)
        self.assertIs(w.runoff_snapshot(), runoff)
        self.assertEqual(plot.selected_interval, 2)
        self.assertEqual(w.block_table.columnCount(), 8)

    def test_runoff_scale_is_legible_for_zero_or_tiny_runoff(self):
        w = self.widget
        rain = self.ready()
        w.set_runoff_context(dict(coefficient=.3, threshold_mm=rain.total_depth_mm + 1.))
        plot = w.block_plot
        self._click_legend('runoff')
        self._click_legend('precipitation')
        self._click_legend('coefficient')
        self.assertEqual([axis[0] for axis in plot._axis_scales()], [1., 1.])
        w.set_runoff_context(dict(coefficient=.3, threshold_mm=rain.total_depth_mm * .9999))
        for high, ticks, _ in plot._axis_scales():
            self.assertGreater(high, 0)
            self.assertLess(high, .001)
            self.assertEqual(len(set(map(plot._tick_text, ticks))), len(ticks))
        w.set_runoff_context(dict(coefficient=.3, threshold_mm=0.))
        self.assertEqual(plot._axis_scales()[1][0], 1.)

    def test_blue_summary_fits_text_across_panel_above_one_left_aligned_row(self):
        w = self.widget
        self.ready()
        w.set_runoff_context(dict(coefficient=.3, threshold_mm=14.))
        controls = (w.ordinate_label, w.ordinate_combo, w.accumulated_check)
        for width, height in ((1120, 900), (600, 1700), (550, 900), (380, 1200), (1120, 1700)):
            w.resize(width, height)
            for _ in range(5):
                self.app.processEvents()
            box = w.runoff_comparison_label
            self.assertTrue(box.isVisible())
            self.assertEqual(box.x(), 0)
            self.assertEqual(box.width(), w.block_controls.width())
            self.assertTrue(box.alignment() & Qt.AlignLeft)
            self.assertEqual(w.ordinate_label.x(), box.x())
            self.assertLess(box.geometry().bottom(), min(c.y() for c in controls))
            self._check_graph_rows(controls, one_line=True)
            self.assertTrue(all(0 < right.x() - left.geometry().right() <= 9
                                for left, right in zip(controls, controls[1:])))
            self.assertTrue(w.block_controls.rect().contains(box.geometry()))
            lines = box.text().splitlines()
            fm = box.fontMetrics()
            self.assertLessEqual(max(fm.horizontalAdvance(line) for line in lines),
                                 box.contentsRect().width())
            self.assertLessEqual(box.height(), fm.height() * len(lines) + 6)
            self.assertGreaterEqual(box.height(), fm.lineSpacing() * len(lines) - 2)
            self.assertIn('C = ', box.text())
            self.assertIn(' %)', box.text())
        w.set_runoff_context(None)
        for _ in range(5):
            self.app.processEvents()
        self.assertTrue(box.isHidden())
        self.assertLessEqual(w.block_controls.height(), max(c.height() for c in controls) + 2)

    def test_runoff_summary_legend_and_table_selection_are_linked(self):
        w = self.widget
        w.set_inputs(native_inputs(), runoff_context={'coefficient': .41, 'threshold_mm': 15.2})
        w.recalculate()
        self._click_legend('runoff')
        self.app.processEvents()
        plot = w.block_plot
        data = w.runoff_snapshot()
        self.assertIsNotNone(data)
        # Qt can select the compact captions depending on the font and available width.
        summary = w.runoff_comparison_label.text()
        for key, value in (('P', w.result.total_depth_mm), ('Po', data.threshold_mm), ('E', data.total_mm)):
            self.assertIn(f'{key} = {ui._number(value)} mm', summary)
        self.assertIn(f'Inicio: t = {ui._number(data.onset_minutes)} min', summary)
        self.assertIn(f'C = {ui._number(data.event_coefficient, 3)} '
                      f'({ui._number(100 * data.event_coefficient)} %)', summary)
        layout = w.block_panel.layout()
        self.assertLess(layout.indexOf(w.block_controls), layout.indexOf(plot))
        self.assertIs(w.runoff_comparison_label.parent(), w.block_controls)
        self.assertLess(w.runoff_comparison_label.geometry().bottom(), w.ordinate_combo.y())
        self.assertTrue(w.block_export_button.isEnabled())
        w.accumulated_check.setChecked(False)
        self.assertFalse(plot.show_accumulated)
        self.assertTrue(plot.show_scs_runoff)
        w.accumulated_check.setChecked(True)
        self._click_legend('coefficient')
        self.assertFalse(w.accumulated_check.isChecked())
        self.assertTrue(plot.show_runoff_coefficient)
        w.accumulated_check.setChecked(True)
        self.assertFalse(w.snapshot()['show_runoff_coefficient'])
        self.assertFalse(plot.show_runoff_coefficient)
        self.assertIn('Umbral de escorrentía (Po)', [item[3] for item in plot.legend_items()])
        self.assertIn('Coeficiente de escorrentía (Ci)', [item[3] for item in plot.legend_items()])
        self.assertEqual([item[1] for item in plot.legend_items()],
                         ['precipitation', 'runoff', 'threshold', 'coefficient'])
        for key in ('precipitation', 'threshold'):
            before = getattr(plot, 'show_' + key)
            box = next(item[0] for item in plot.legend_items() if item[1] == key)
            QTest.mouseClick(plot, Qt.LeftButton, pos=box.center().toPoint())
            self.assertEqual(getattr(plot, 'show_' + key), not before)
            QTest.mouseClick(plot, Qt.LeftButton, pos=box.center().toPoint())
        row = w.result.blocks[data.onset_index]
        position = QPointF(plot._x((row.start_minutes + row.end_minutes)/2),
                           plot.plot_rect().center().y()).toPoint()
        QTest.mouseClick(plot, Qt.LeftButton, pos=position)
        self.assertEqual(w.block_table.selectionModel().selectedRows()[0].row(), data.onset_index)
        w.block_table.selectRow(0)
        self.assertEqual(plot.selected_interval, 0)
        self._click_legend('runoff')
        self.assertEqual(w.block_table.columnCount(), 8)
        self.assertEqual(plot.selected_interval, 0)

    def test_labels_are_visible_for_each_block_even_in_old_sessions(self):
        w = self.widget
        self.ready()
        for ordinate, key in (('precipitation', 'depth_mm'), ('intensity', 'intensity_mm_h')):
            with self.subTest(ordinate=ordinate):
                w.restore(dict(w.snapshot(), labels=False, ordinate=ordinate, show_accumulated=False))
                w.recalculate()
                self.assertTrue(w.snapshot()['labels'])
                self.assertEqual(w.block_plot.ordinate, ordinate)
                self._check_block_labels(key)

    def _check_block_labels(self, key):
        w = self.widget
        result = w.result
        plot = w.block_plot
        image = QImage(1000, 600, QImage.Format_ARGB32)
        image.fill(Qt.white)
        painter = QPainter(image)
        plot.paint_to(painter, QRectF(0, 0, image.width(), image.height()))
        painter.end()
        rect = plot.plot_rect()
        maximum, _ = ui._limits(max(getattr(row, key) for row in result.blocks) * 1.12)
        sx, sy = image.width() / plot.width(), image.height() / plot.height()
        metrics = plot.fontMetrics()
        for row in result.blocks:
            x1, x2 = plot._x(row.start_minutes), plot._x(row.end_minutes)
            bar_top = rect.bottom() - getattr(row, key) / maximum * rect.height()
            label = ui._number(getattr(row, key))
            label_width = max(x2 - x1 + 4, metrics.horizontalAdvance(label) + 5)
            label_x = (x1 + x2 - label_width) / 2
            label_y = max(rect.top(), bar_top - metrics.height() - 3)
            left = max(0, round(label_x * sx))
            right = min(image.width(), round((label_x + label_width) * sx))
            top = max(0, round(label_y * sy))
            bottom = min(image.height(), round((label_y + metrics.height()) * sy))
            ink = any(
                (color := image.pixelColor(x, y)).red() < 55
                and color.green() < 90 and color.blue() < 115
                for y in range(top, max(top + 1, bottom))
                for x in range(left, max(left + 1, right)))
            self.assertTrue(ink, f'Falta la etiqueta del intervalo {row.index}: {label}')

    def test_Tc_duration_tracks_inputs_and_N_divides_the_exact_duration(self):
        w = self.widget
        result = self.ready()
        duration = native_inputs()['concentration_time_h'] * 60
        self.assertEqual(result.duration_minutes, duration)
        for count in (7, 37, 10):
            w.block_count.setValue(count)
            w.recalculate()
            self.assertEqual(w.result.duration_minutes, duration)
            self.assertEqual(w.result.config.block_minutes, duration / count)
            self.assertEqual(w.snapshot()['block_minutes'], duration / count)
        updated_tc = 1.23456789012345
        self.ready(concentration_time_h=updated_tc)
        self.assertEqual(w.result.duration_minutes, updated_tc * 60)
        self.assertEqual(w.snapshot()['duration_hours'], updated_tc)

    def test_custom_hours_initialize_from_Tc_then_keep_user_duration_and_minute_step(self):
        w = self.widget
        self.ready(concentration_time_h=6.346, precipitation_mm=71.98, return_period=100.)
        self.assertEqual(
            w.inputs_label.text(),
            'Método racional: T=100 -- Pd-T= 71,98 mm -- Id-T = 2,67 mm/h -- '
            'Tc = 6,35 h (380,76 min)')
        self.assertEqual(w.summary_label.text(),
                         f'Aguacero de cálculo: Intensidad = {ui._number(w.result.average_intensity_mm_h)} mm/h -- '
                         f'Duración = {ui._number(w.result.duration_minutes / 60)} h = '
                         f'{ui._number(w.result.duration_minutes)} min -- '
                         f'Precipitación = {ui._number(w.result.total_depth_mm)} mm.')
        tc = 6.346
        w.duration_mode_combo.setCurrentIndex(w.duration_mode_combo.findData('custom'))
        self.assertFalse(w.duration_hours.isHidden())
        self.assertEqual(w.snapshot()['duration_hours'], tc)
        self.assertAlmostEqual(w.duration_hours.singleStep(), 1 / 60, places=14)
        w.duration_hours.stepUp()
        w.recalculate()
        self.assertEqual(w.snapshot()['duration_hours'], tc + 1 / 60)
        for _ in range(59):
            w.duration_hours.stepUp()
        w.recalculate()
        self.assertEqual(w.snapshot()['duration_hours'], tc + 1)
        w.duration_hours.setValue(1.23456789)
        exact = w.snapshot()['duration_hours']
        self.ready(concentration_time_h=2.3456789)
        self.assertEqual(w.result.duration_minutes, exact * 60)
        self.assertEqual(w.snapshot()['duration_hours'], exact)
        w.duration_mode_combo.setCurrentIndex(0)
        w.recalculate()
        self.assertEqual(w.result.duration_minutes, 2.3456789 * 60)
        w.duration_mode_combo.setCurrentIndex(1)
        w.recalculate()
        self.assertEqual(w.result.duration_minutes, exact * 60)
        self.assertIn('horas', w.duration_hours.toolTip())
        self.assertIn('minutos', w.block_minutes.toolTip())

    def test_duration_and_minutes_accept_both_decimal_marks_across_input_refreshes(self):
        w = self.widget
        self.ready()
        w.duration_mode_combo.setCurrentIndex(1)
        w.duration_hours.setValue(318 + 25 / 60)
        w.recalculate()
        self.assertIn('24 horas', w.status_label.text())
        self.assertEqual(w.block_minutes.text(), '—')
        for control, text, expected in ((w.duration_hours, '1.5', 1.5),
                                        (w.block_minutes, '7,5', 7.5),
                                        (w.duration_hours, '2,5', 2.5),
                                        (w.block_minutes, '2.5', 2.5)):
            control.setFocus()
            QTest.keyClick(control, Qt.Key_A, Qt.ControlModifier)
            QTest.keyClick(control, Qt.Key_Backspace)
            updates = QSignalSpy(w.result_changed)
            w.set_inputs(native_inputs())
            self.assertFalse(w._timer.isActive())
            self.assertEqual(control.cleanText(), '')
            for char in text:
                QTest.keyClicks(control, char)
                w.set_inputs(native_inputs())
            self.assertEqual(len(updates), 0)
            QTest.keyClick(control, Qt.Key_Return)
            QTest.qWait(120)
            self.assertEqual(control.value(), expected)
            self.assertIsNotNone(w.result, w.status_label.text())
        self.assertEqual(w.result.duration_minutes, 150.)
        self.assertEqual(w.result.config.block_count, 60)

    def test_pending_interval_survives_new_tc_and_blank_reverts_to_latest_interval(self):
        w = self.widget
        self.ready(concentration_time_h=1.)
        m = w.block_minutes
        m.setFocus()
        m.selectAll()
        QTest.keyClick(m, Qt.Key_Backspace)
        w.set_inputs(native_inputs(concentration_time_h=2.))
        self.assertEqual(m.cleanText(), '')
        QTest.keyClick(m, Qt.Key_Return)
        self.assertEqual(m.value(), 12.)

    def test_manual_delta_t_chooses_nearest_N_then_reconciles_exact_duration(self):
        w = self.widget
        self.ready(concentration_time_h=1.0000123456789)
        duration = w.result.duration_minutes
        w.block_minutes.setValue(7.)
        count = int(math.floor(duration / 7. + .5))
        w.recalculate()
        self.assertEqual(w.block_count.value(), count)
        self.assertEqual(w.result.duration_minutes, duration)
        self.assertEqual(w.result.config.block_minutes, duration / count)
        self.assertEqual(w.snapshot()['block_minutes'], duration / count)
        self.assertIn('entero', w.block_minutes.toolTip())

    def test_missing_Pd_or_pending_update_clears_and_blocks_result_in_either_context(self):
        w = self.widget
        for context in ('rational', 'snczi'):
            w.set_source_context(context)
            self.ready()
            w.set_inputs(native_inputs(precipitation_mm=None))
            self.assertIsNone(w.result)
            self.assertIn('Pd (mm)', w.status_label.text())
            self.assertEqual(w.idf_table.rowCount(), 0)
            self.assertEqual(w.block_table.rowCount(), 0)
            self.assertIsNone(w.idf_plot.result)
            self.assertIsNone(w.block_plot.result)
            self.assertFalse(w.export_button.isEnabled())
            if context == 'snczi':
                for text in (w.source_label.text(), w.inputs_label.text(), w.inputs_label.toolTip(),
                             w.status_label.text(), w.idf_plot.empty_message):
                    self.assertNotIn('racional', text.casefold())
            w.set_inputs(native_inputs(), message='Actualizando delimitación de cuenca…')
            self.assertIn('80,76', w.inputs_label.text())
            with patch.object(ui, 'calculate_storm', wraps=calculate_storm) as calculate:
                w.block_count.setValue(w.block_count.value() + 1)
                QTest.qWait(120)
                w.recalculate()
                self.assertFalse(calculate.called)
                self.assertIsNone(w.result)
                self.assertEqual(w.status_label.text(), 'Actualizando delimitación de cuenca…')
            w.set_inputs(None)
            self.assertIsNone(w.result)
            self.assertIsNone(w.snapshot()['duration_hours'])
            self.assertIsNone(w.snapshot()['block_minutes'])

    def test_configuration_changes_are_debounced_and_patterns_preserve_engine_results(self):
        w = self.widget
        self.ready()
        changed = QSignalSpy(w.changed)
        with patch.object(ui, 'calculate_storm', wraps=calculate_storm) as calculate:
            w.block_count.setValue(8)
            w.block_minutes.setValue(4.)
            w.pattern_combo.setCurrentIndex(w.pattern_combo.findData('early'))
            self.assertIsNone(w.result)
            self.assertFalse(calculate.called)
            QTest.qWait(130)
            self.assertEqual(calculate.call_count, 1)
        self.assertEqual(w.result, calculate_storm(native_inputs(), block_count=w.block_count.value(),
                                                  duration_mode='tc', pattern='early'))
        self.assertEqual(len(changed), 3)
        for key, _label in STORM_PATTERNS:
            w.pattern_combo.setCurrentIndex(w.pattern_combo.findData(key))
            w.recalculate()
            self.assertEqual(w.result.config.pattern, key)
        w.duration_mode_combo.setCurrentIndex(1)
        w.duration_hours.setValue(0.)
        w.recalculate()
        self.assertIsNone(w.result)
        self.assertTrue(w.status_label.text())
        self.assertFalse(w.export_button.isEnabled())

    def test_presentation_options_disclosures_and_export_do_not_recalculate(self):
        w = self.widget
        result = self.ready()
        w.pluviogram_disclosure.setChecked(False)
        changes = QSignalSpy(w.changed)
        exports = QSignalSpy(w.export_requested)
        with patch.object(ui, 'calculate_storm', wraps=calculate_storm) as calculate:
            w.accumulated_check.setChecked(False)
            w.ordinate_combo.setCurrentIndex(w.ordinate_combo.findData('intensity'))
            w.pluviogram_disclosure.click()
            w.idf_disclosure.click()
            w.export_button.click()
            self.assertFalse(calculate.called)
        self.assertEqual(len(changes), 4)
        self.assertEqual(list(exports), [[]])
        self.assertTrue(w.snapshot()['labels'])
        self.assertFalse(w.block_plot.show_accumulated)
        self.assertEqual(w.block_plot.ordinate, 'intensity')
        self.assertEqual([w.ordinate_combo.itemText(i) for i in range(2)],
                         ['Pluviograma (mm)', 'Hietograma (mm/h)'])
        self.assertEqual(w.ordinate_label.text(), 'Tipo de gráfico')
        self.assertFalse(w.block_table.isHidden())
        self.assertFalse(w.idf_table.isHidden())
        self.assertTrue(w.snapshot()['pluviogram_table_expanded'])
        self.assertTrue(w.snapshot()['idf_table_expanded'])
        self.assertIs(w.result, result)
        self.assertEqual(w.inputs, native_inputs())

    def test_snapshot_restore_keeps_v3_configuration_styles_and_disclosures(self):
        w = self.widget
        self.ready()
        config = dict(ui.DEFAULT_CONFIG, block_count=9, block_minutes=2.5,
                      duration_mode='custom', duration_hours=.375, pattern='late',
                      labels=False, grid=False, ordinate='intensity',
                      pluviogram_table_expanded=True, idf_table_expanded=True,
                      idf_style=dict(color='#124578', width=3., line_style='solid'))
        original = deepcopy(config)
        changed = QSignalSpy(w.changed)
        w.restore(config)
        w.recalculate()
        self.assertEqual(w.snapshot(), dict(config, labels=True))
        self.assertEqual(config, original)
        self.assertEqual(len(changed), 0)
        self.assertEqual(w.result.inputs.precipitation_mm, native_inputs()['precipitation_mm'])
        self.assertNotIn('inputs', w.snapshot())
        self.assertNotIn('precipitation_mm', w.snapshot())
        self.assertFalse(w.idf_plot.grid)
        self.assertFalse(w.block_plot.grid)
        config['idf_style']['color'] = '#ffffff'
        self.assertEqual(w.idf_plot.style['color'], '#124578')

    def test_legacy_config_retains_its_N_times_delta_t_duration_and_styles(self):
        w = self.widget
        self.ready()
        old = dict(version=1, block_count=9, block_minutes=2.5, pattern='late',
                   labels=False, grid=False, show_accumulated=False, ordinate='intensity',
                   idf_style=dict(color='#124578', width=3., line_style='solid'),
                   block_style=dict(color='#abcdef', width=1., line_style='dotted'))
        w.restore(old)
        w.recalculate()
        self.assertEqual(w.result.duration_minutes, 22.5)
        self.assertEqual(w.result.config.block_minutes, 2.5)
        self.assertEqual(w.duration_mode_combo.currentData(), 'custom')
        self.assertEqual(w.snapshot()['version'], 4)
        self.assertTrue(w.snapshot()['labels'])
        for key in ('grid', 'idf_style', 'block_style'):
            self.assertEqual(w.snapshot()[key], old[key])
        self.assertTrue(w.pluviogram_disclosure.isChecked())
        self.assertFalse(w.idf_disclosure.isChecked())

    def test_invalid_legacy_duration_is_visible_without_clamping_and_can_be_corrected(self):
        w = self.widget
        self.ready()
        w.restore(dict(version=1, block_count=1000, block_minutes=3., pattern='alternating'))
        w.recalculate()
        self.assertEqual(w.duration_hours.value(), 50.)
        self.assertEqual(w.snapshot()['duration_hours'], 50.)
        self.assertIsNone(w.result)
        self.assertIn('24 horas', w.status_label.text())
        self.assertFalse(w.export_button.isEnabled())
        w.duration_hours.setValue(30.)
        w.block_count.setValue(20)
        w.recalculate()
        self.assertEqual(w.snapshot()['duration_hours'], 30.)
        self.assertEqual(w.snapshot()['block_minutes'], 90.)
        self.assertEqual(w.block_minutes.value(), 90.)
        self.assertEqual(normalise_controls(w.snapshot()), w.snapshot())
        w.duration_hours.setValue(1.)
        w.recalculate()
        self.assertEqual(w.result.duration_minutes, 60.)
        self.assertEqual(w.result.config.block_count, 20)

    def test_incomplete_custom_and_zero_hour_drafts_remain_portable_without_result(self):
        w = self.widget
        w.set_source_context('snczi')
        w.duration_mode_combo.setCurrentIndex(1)
        pending = w.snapshot()
        self.assertEqual(pending['duration_mode'], 'custom')
        self.assertIsNone(pending['duration_hours'])
        self.assertIsNone(pending['block_minutes'])
        self.assertEqual(normalise_controls(pending), pending)
        self.assertIsNone(w.result)
        self.ready()
        w.duration_hours.setValue(0.)
        w.recalculate()
        empty = w.snapshot()
        self.assertEqual(empty['duration_hours'], 0.)
        self.assertEqual(empty['block_minutes'], 0.)
        self.assertEqual(normalise_controls(empty), empty)
        w.restore(empty)
        w.recalculate()
        self.assertEqual(w.snapshot(), empty)
        self.assertIsNone(w.result)
        self.assertFalse(w.export_button.isEnabled())

    def test_dispose_stops_queued_work_and_ignores_later_updates(self):
        w = self.widget
        with patch.object(ui, 'calculate_storm', wraps=calculate_storm) as calculate:
            w.set_inputs(native_inputs())
            self.assertTrue(w._timer.isActive())
            w.dispose()
            w.dispose()
            w.set_inputs(native_inputs(precipitation_mm=99.))
            w.block_count.setValue(20)
            w.recalculate()
            QTest.qWait(120)
            self.assertFalse(calculate.called)
        self.assertEqual(w.inputs['precipitation_mm'], native_inputs()['precipitation_mm'])
        self.assertFalse(w._timer.isActive())
        self.assertFalse(w.export_button.isEnabled())

    def test_zoom_pan_double_click_and_vector_paint_remain_interactive(self):
        w = self.widget
        self.ready()
        for plot in (w.idf_plot, w.block_plot):
            before = plot.view
            pos = plot.plot_rect().center()
            wheel = QWheelEvent(pos, QPointF(plot.mapToGlobal(pos.toPoint())), QPoint(), QPoint(0, 120),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            self.app.sendEvent(plot, wheel)
            self.assertLess(plot.view[1] - plot.view[0], before[1] - before[0])
            zoomed = plot.view
            QTest.mousePress(plot, Qt.LeftButton, pos=pos.toPoint())
            move = QMouseEvent(QEvent.MouseMove, pos + QPointF(25, 0), Qt.NoButton,
                               Qt.LeftButton, Qt.NoModifier)
            self.app.sendEvent(plot, move)
            QTest.mouseRelease(plot, Qt.LeftButton, pos=pos.toPoint() + QPoint(25, 0))
            self.assertNotEqual(plot.view, zoomed)
            image = QImage(800, 420, QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            plot.paint_to(painter, QRectF(0, 0, 800, 420))
            painter.end()
            self.assertEqual(image.pixelColor(2, 2).name(), '#ffffff')
            QTest.mouseDClick(plot, Qt.LeftButton, pos=pos.toPoint())
            self.assertEqual(plot.view, before)

    def test_wrapped_graph_controls_and_stacked_plots_at_both_widths_and_fonts(self):
        w = self.widget
        self.ready()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(w)
        self.addCleanup(scroll.close)
        for font_size in (9, 12):
            w.setFont(QFont('DejaVu Sans', font_size))
            for width in (670, 400, 1120):
                for mode in ('tc', 'custom'):
                    with self.subTest(width=width, font=font_size, mode=mode):
                        w.duration_mode_combo.setCurrentIndex(w.duration_mode_combo.findData(mode))
                        scroll.resize(width, 900)
                        scroll.show()
                        for _ in range(4):
                            self.app.processEvents()
                            w.fit_width(scroll.viewport().width())
                        usable = scroll.viewport().width()
                        self.assertLessEqual(w.width(), usable)
                        self.assertEqual(w.panels_layout.direction(), QBoxLayout.TopToBottom)
                        tops = [control.mapTo(w.controls, QPoint()).y() for control in
                                (w.duration_mode_combo, w.block_count, w.block_minutes,
                                 w.pattern_combo, w.moisture_combo)]
                        self.assertEqual(len(set(tops[:3])), 1)
                        self.assertEqual(tops[3], tops[4])
                        self.assertGreaterEqual(tops[3], tops[0])
                        for combo in (w.duration_mode_combo, w.pattern_combo, w.moisture_combo, w.ordinate_combo):
                            self.assertIsInstance(combo, QComboBox)
                            self.assertLessEqual(combo.height(), w.block_minutes.height() + 2)
                            if combo is not w.pattern_combo:
                                self.assertGreaterEqual(combo.width(),
                                    combo.fontMetrics().horizontalAdvance(combo.currentText()) + 20)
                        self.assertEqual(w.pattern_combo.toolTip(), w.pattern_combo.currentText())
                        self.assertGreaterEqual(w.pattern_combo.view().minimumWidth(),
                            w.pattern_combo.fontMetrics().horizontalAdvance(w.pattern_combo.currentText()) + 20)
                        graph_row = (w.ordinate_label, w.ordinate_combo,
                                     w.accumulated_check)
                        self._check_graph_rows(graph_row, one_line=width >= 1120)
                        for plot in (w.idf_plot, w.block_plot):
                            self.assertGreaterEqual(plot.height(), 200)
                            self.assertLessEqual(plot.height(), 224)
                        self.assertGreater(w.idf_plot.mapTo(w, QPoint()).y(),
                                           w.block_plot.mapTo(w, QPoint(0, w.block_plot.height())).y())
                        if width >= 670 or mode == 'tc':
                            self.assertEqual(w.controls_scroll.horizontalScrollBar().maximum(), 0)
                        self.assertTrue(w.block_table.isVisible())
                        self.assertFalse(w.idf_table.isVisible())
        scroll.takeWidget()


if __name__ == '__main__':
    unittest.main()
