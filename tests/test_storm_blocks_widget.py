"""Actual Qt interaction with IC-5.2 storm inputs, graphs and state."""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QFont, QImage, QMouseEvent, QPainter, QWheelEvent
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QBoxLayout, QScrollArea
from qgis.core import QgsApplication

from caumax_consulta import storm_blocks_widget as ui
from caumax_consulta.storm_blocks import STORM_PATTERNS, calculate_storm


def native_inputs(**changes):
    values = dict(area_km2=15.93012345, precipitation_mm=80.76123456,
                  concentration_time_h=4.1112345, torrentiality=9.1234567,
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
        self.widget.resize(1000, 900)
        self.widget.show()
        self.app.processEvents()

    def tearDown(self):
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

    def test_requested_defaults_patterns_and_two_tables_below_plots(self):
        w = self.widget
        self.assertEqual(w.block_count.value(), 10)
        self.assertEqual(w.block_minutes.value(), 3.)
        self.assertEqual([(w.pattern_combo.itemData(i), w.pattern_combo.itemText(i))
                          for i in range(w.pattern_combo.count())], list(STORM_PATTERNS))
        self.assertEqual(w.export_button.text(), 'Exportar IDF y Pluviograma')
        for panel, plot, table in ((w.idf_panel, w.idf_plot, w.idf_table),
                                  (w.block_panel, w.block_plot, w.block_table)):
            self.assertLess(panel.layout().indexOf(plot), panel.layout().indexOf(table))
        self.assertFalse(w.export_button.isEnabled())
        self.assertNotIn('HidroMet', w.source_label.text())

    def test_native_values_and_table_metadata_keep_full_precision(self):
        w = self.widget
        original = native_inputs()
        copied = deepcopy(original)
        w.set_inputs(original)
        w.recalculate()
        expected = calculate_storm(copied)
        self.assertEqual(w.result, expected)
        self.assertEqual(original, copied)
        self.assertEqual(w.result.inputs.precipitation_mm, 80.76123456)
        self.assertEqual(w.block_table.rowCount(), 10)
        self.assertEqual(w.idf_table.rowCount(), len(expected.idf))
        for index, row in enumerate(expected.blocks):
            self.assertEqual(w.block_table.item(index, 2).data(Qt.UserRole), row.depth_mm)
            self.assertEqual(w.block_table.item(index, 2).text(), ui._number(row.depth_mm))
        self.assertGreater(len(w.idf_plot.curve), 100)
        self.assertTrue(w.export_button.isEnabled())
        original['precipitation_mm'] = 999
        self.assertEqual(w.inputs['precipitation_mm'], copied['precipitation_mm'])

    def test_missing_native_Pd_and_pending_updates_clear_results_and_block_every_recalculation(self):
        w = self.widget
        self.ready()
        w.set_inputs(native_inputs(precipitation_mm=None))
        self.assertIsNone(w.result)
        self.assertIn('Pd (mm)', w.status_label.text())
        self.assertEqual(w.idf_table.rowCount(), 0)
        self.assertEqual(w.block_table.rowCount(), 0)
        self.assertIsNone(w.idf_plot.result)
        self.assertIsNone(w.block_plot.result)
        self.assertFalse(w.export_button.isEnabled())
        w.set_inputs(native_inputs(), message='Actualizando delimitación de cuenca…')
        self.assertIn('80,76', w.inputs_label.text())
        with patch.object(ui, 'calculate_storm', wraps=calculate_storm) as calculate:
            w.block_count.setValue(12)
            QTest.qWait(120)
            w.recalculate()
            self.assertFalse(calculate.called)
            self.assertIsNone(w.result)
            self.assertEqual(w.status_label.text(), 'Actualizando delimitación de cuenca…')
        w.set_inputs(native_inputs())
        w.recalculate()
        self.assertIsNotNone(w.result)
        w.set_inputs(None)
        self.assertIsNone(w.result)
        self.assertIn('Pd (mm)', w.status_label.text())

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
        self.assertEqual(w.result, calculate_storm(native_inputs(), block_count=8,
                                                  block_minutes=4., pattern='early'))
        self.assertEqual(len(changed), 3)
        for key, _label in STORM_PATTERNS:
            w.pattern_combo.setCurrentIndex(w.pattern_combo.findData(key))
            w.recalculate()
            self.assertEqual(w.result.config.pattern, key)
        w.block_count.setValue(1000)
        w.recalculate()
        self.assertIsNone(w.result)
        self.assertIn('24 horas', w.status_label.text())
        self.assertFalse(w.export_button.isEnabled())

    def test_presentation_options_and_export_do_not_recalculate_or_mutate_inputs(self):
        w = self.widget
        result = self.ready()
        changes = QSignalSpy(w.changed)
        exports = QSignalSpy(w.export_requested)
        with patch.object(ui, 'calculate_storm', wraps=calculate_storm) as calculate:
            w.labels_check.setChecked(False)
            w.grid_check.setChecked(False)
            w.accumulated_check.setChecked(False)
            w.ordinate_combo.setCurrentIndex(w.ordinate_combo.findData('intensity'))
            w.export_button.click()
            self.assertFalse(calculate.called)
        self.assertEqual(len(changes), 4)
        self.assertEqual(list(exports), [[]])
        self.assertFalse(w.idf_plot.labels)
        self.assertFalse(w.block_plot.grid)
        self.assertFalse(w.block_plot.show_accumulated)
        self.assertEqual(w.block_plot.ordinate, 'intensity')
        self.assertIs(w.result, result)
        self.assertEqual(w.inputs, native_inputs())

    def test_snapshot_restore_keeps_configuration_and_styles_without_saved_precipitation(self):
        w = self.widget
        self.ready()
        config = dict(ui.DEFAULT_CONFIG, block_count=9, block_minutes=2.5, pattern='late',
                      labels=False, ordinate='intensity',
                      idf_style=dict(color='#124578', width=3., line_style='solid'))
        original = deepcopy(config)
        changed = QSignalSpy(w.changed)
        w.restore(config)
        w.recalculate()
        self.assertEqual(w.snapshot(), config)
        self.assertEqual(config, original)
        self.assertEqual(len(changed), 0)
        self.assertEqual(w.result.inputs.precipitation_mm, native_inputs()['precipitation_mm'])
        self.assertNotIn('inputs', w.snapshot())
        self.assertNotIn('precipitation_mm', w.snapshot())
        config['idf_style']['color'] = '#ffffff'
        self.assertEqual(w.idf_plot.style['color'], '#124578')

    def test_dispose_stops_queued_work_and_ignores_later_native_updates(self):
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

    def test_zoom_pan_reset_and_vector_paint_remain_interactive(self):
        w = self.widget
        self.ready()
        for plot, button in ((w.idf_plot, w.idf_reset_button), (w.block_plot, w.block_reset_button)):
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
            button.click()
            self.assertEqual(plot.view, before)

    def test_plots_stack_and_controls_fit_at_narrow_and_wide_width_with_larger_font(self):
        w = self.widget
        self.ready()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(w)
        self.addCleanup(scroll.close)
        for font_size in (9, 12):
            w.setFont(QFont('DejaVu Sans', font_size))
            for width in (1120, 380, 328, 1120):
                with self.subTest(width=width, font=font_size):
                    scroll.resize(width, 850)
                    scroll.show()
                    for _ in range(3):
                        self.app.processEvents()
                        w.fit_width(scroll.viewport().width())
                    usable = scroll.viewport().width()
                    self.assertLessEqual(w.width(), usable)
                    self.assertEqual(w.panels_layout.direction(),
                                     QBoxLayout.LeftToRight if usable >= 900 else QBoxLayout.TopToBottom)
                    for control in (w.block_count, w.block_minutes, w.pattern_combo, w.grid_check,
                                    w.labels_check, w.accumulated_check, w.ordinate_combo,
                                    w.idf_format_button, w.idf_reset_button, w.block_format_button,
                                    w.block_reset_button, w.export_button):
                        edge = control.mapTo(w, control.rect().bottomRight())
                        self.assertLess(edge.x(), usable, control.objectName() or type(control).__name__)
                        self.assertGreaterEqual(control.height(), control.minimumSizeHint().height())
                    for button in (w.idf_format_button, w.idf_reset_button, w.block_format_button,
                                   w.block_reset_button, w.export_button):
                        self.assertGreaterEqual(button.width(), button.sizeHint().width())
                    self.assertEqual(w.block_table.horizontalScrollBar().maximum(), 0)
                    if usable < 330 and font_size == 12:
                        self.assertGreater(w.pattern_combo.height(), w.block_minutes.height())
        scroll.takeWidget()


if __name__ == '__main__':
    unittest.main()
