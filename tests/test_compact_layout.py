"""Compact QGIS header, complete resolution labels and automatic interpretation."""
from dataclasses import replace
from types import ModuleType, SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

from qgis.PyQt.QtCore import QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QFontMetrics, QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QAbstractSlider, QFrame, QGroupBox, QStyle, QStyleOptionGroupBox,
    QStyleOptionTabWidgetFrame, QTableWidget, QTableWidgetSelectionRange,
)

import test_drainage_dialog as fixture
from caumax_consulta.basin_dialog import BasinDialog


OPTIONS = [dict(key=key,resolution=float(key),available=key in ('500','25','5'),
                provider='CAUMAX' if key=='500' else 'CNIG',label=key+' m',status='Disponible')
           for key in ('500','25','5','2','0.5')]
LABELS = ['500mx500m', '25mx25m', '5mx5m', '2mx2m']


class CompactLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        self.fixture = fixture.DrainageDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.dialog = self.fixture.dialog
        self.dialog._resolution_options(OPTIONS)
        self.dialog.show()
        self.resize(650)

    def resize(self, width):
        self.dialog.resize(width,1100)
        QTest.qWait(100)
        self.dialog._fit_rows()
        self.fixture.app.processEvents()

    def test_exact_resolution_labels_share_one_row_at_normal_widths(self):
        dialog = self.dialog
        for width in (650,900):
            with self.subTest(width=width):
                self.resize(width)
                boxes = list(dialog.resolution_checkboxes.values())
                self.assertEqual([box.text() for box in boxes],LABELS)
                self.assertNotIn('0.5', dialog.resolution_checkboxes)
                self.assertEqual(dialog.cell_grid_check.text(), 'Ver Malla')
                self.assertNotIn(dialog.cell_grid_check, dialog._resolution_buttons.buttons())
                self.assertEqual(dialog._resolution_layout_columns, 5)
                controls = [dialog.cell_grid_check, *boxes]
                self.assertEqual(len({box.y() for box in controls}), 1)
                self.assertEqual(sorted(controls, key=lambda box: box.x()), controls)
                for box in controls:
                    self.assertGreaterEqual(box.width(),box.minimumSizeHint().width())
                    self.assertLessEqual(box.geometry().right(),dialog._resolution_checks_widget.width())

    def test_resolution_labels_wrap_whole_choices_in_a_narrow_container(self):
        widget = self.dialog._resolution_checks_widget
        widget.setFixedWidth(320)
        self.dialog._layout_resolution_options()
        widget.layout().activate()
        grid = widget.layout()
        self.assertIs(grid.itemAtPosition(0, 0).widget(), self.dialog.cell_grid_check)
        boxes = list(self.dialog.resolution_checkboxes.values())
        self.assertGreater(len({box.y() for box in boxes}),1)
        self.assertEqual([box.text() for box in boxes],LABELS)
        for box in boxes:
            self.assertGreaterEqual(box.width(),box.minimumSizeHint().width())
            self.assertLessEqual(box.geometry().right(),widget.width())

    def test_free_basin_analysis_uses_the_tab_frame_and_keeps_vertical_scrolling(self):
        query = replace(self.fixture.query, flow=None, period=None, source_kind='free_basin')
        with patch.object(BasinDialog, '_start'), patch.object(BasinDialog, '_setup_resolutions'):
            dialog = BasinDialog(query, self.fixture.iface)
        self.fixture.dialogs.append(dialog)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog._initial_placement_done = True
        dialog.resize(430, 560)
        dialog.show()
        QTest.qWait(100)
        tabs = dialog.analysis_tabs
        option = QStyleOptionTabWidgetFrame()
        tabs.initStyleOption(option)
        self.assertGreater(option.lineWidth, 0)
        self.assertEqual(dialog.analysis_content.geometry(), tabs.currentWidget().rect())
        self.assertEqual(dialog.body_scroll.frameShape(), QFrame.NoFrame)
        self.assertEqual(dialog.body_scroll.viewport().x(), 0)
        scrollbar = dialog.body_scroll.verticalScrollBar()
        self.assertGreater(scrollbar.maximum(), scrollbar.minimum())
        scrollbar.triggerAction(QAbstractSlider.SliderPageStepAdd)
        self.assertGreater(scrollbar.value(), scrollbar.minimum())
        self.assertNotEqual(self.dialog.body_scroll.frameShape(), QFrame.NoFrame)
        self.assertEqual(self.dialog.analysis_tabs.currentWidget().layout().contentsMargins().left(), 4)

    def test_free_basin_contour_controls_fit_with_the_resolution_choices(self):
        query = replace(self.fixture.query, flow=None, period=None, source_kind='free_basin')
        with patch.object(BasinDialog, '_start'):
            dialog = BasinDialog(query, self.fixture.iface)
        self.fixture.dialogs.append(dialog)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog._initial_placement_done = True
        dialog.analysis = self.fixture.analysis
        dialog._update_context()
        dialog._update_morphometry_values()
        dialog.resize(880, 720)
        dialog.show()
        for panel in (dialog.runoff_interpretation, dialog.hypsometry_interpretation):
            self.assertEqual(panel.alignment() & Qt.AlignHorizontal_Mask, Qt.AlignHCenter)
            option = QStyleOptionGroupBox()
            panel.initStyleOption(option)
            title = panel.style().subControlRect(QStyle.CC_GroupBox, option, QStyle.SC_GroupBoxLabel, panel)
            self.assertLessEqual(abs(title.center().x() - panel.rect().center().x()), 1)
        options = [dict(key=key, resolution=float(key), available=True)
                   for key in ('500', '200', '100', '25', '5', '2', '1', '0.5')]
        dialog._active_resolution_key = '200'
        dialog._resolution_options(options)
        QTest.qWait(100)
        dialog._fit_rows()
        self.assertEqual(list(dialog.resolution_checkboxes), ['500', '200', '100', '25', '5', '2'])
        self.assertTrue(dialog.resolution_checkboxes['200'].isChecked())
        grid = dialog._resolution_checks_widget
        boxes = tuple(dialog.resolution_checkboxes.values())
        self.assertEqual([box.text() for box in boxes],
                         ['500x500m', '200x200m', '100x100m', '25x25m', '5x5m', '2x2m'])
        grid.layout().activate()
        for box in boxes:
            self.assertGreaterEqual(box.width(), box.minimumSizeHint().width())
            self.assertLessEqual(box.geometry().right(), grid.width())
        self.assertEqual((dialog.contour_transparency.minimum(), dialog.contour_transparency.maximum()), (0, 100))
        self.assertEqual(dialog.contour_transparency.width(), 42)
        layout = dialog.resolution_group.layout()
        smoothing = dialog.original_check.parentWidget()
        self.assertTrue(dialog.resolution_group.isFlat())
        self.assertTrue(smoothing.isFlat())
        self.assertEqual(smoothing.title(), 'Edición de la Divisoria')
        self.assertIs(grid.layout().itemAtPosition(0, 0).widget(), boxes[0])
        controls = (dialog.cell_grid_check, dialog.original_check, dialog.transparency_label,
                    dialog.contour_transparency,
                    dialog.smooth_check, dialog.closure_label)
        self.assertEqual(tuple(dialog._smoothing_controls_layout.itemAt(i).widget()
                               for i in range(len(controls))), controls)
        self.assertTrue(all(control.parentWidget() is smoothing for control in controls))
        self.assertEqual(dialog.smooth_check.text(), 'Suavizado')
        cancel, degree_label, degree = dialog._smoothing_degree_controls
        self.assertIs(cancel, dialog.cancel_delineation_button)
        self.assertIs(degree, dialog.smoothing_degree)
        self.assertEqual(degree_label.text(), 'Grado:')
        self.assertEqual(cancel.text(), 'Cancelar delineado')
        self.assertFalse(cancel.icon().isNull())
        self.assertFalse(cancel.isEnabled())
        self.assertEqual(layout.indexOf(smoothing), layout.indexOf(grid) + 1)
        self.assertEqual(layout.indexOf(dialog.resolution_status), layout.indexOf(smoothing) + 1)
        self.assertTrue(dialog.resolution_status.isHidden())
        self.assertEqual(dialog.closure_label.text(), 'Cierre X500062.50 Y4699937.50 EPSG25830')
        self.assertTrue(dialog.smoothing_status.isHidden())
        self.assertEqual(layout.indexOf(dialog._resolution_actions_scroll),
                         layout.indexOf(dialog.smoothing_status) + 1)
        buttons = dialog._resolution_action_buttons
        self.assertEqual([button.text() for button in buttons],
                         ['Nuevo cierre', 'Guardar cierre', 'Guardar divisoria', 'Flujo D8', 'Vista 3D'])
        self.assertIsNone(dialog.clear_delineation_button)
        self.assertIsNone(dialog.d8_open_button)
        scroll = dialog._resolution_actions_scroll
        table = dialog.table
        self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(table.columnCount())],
                         ['Parámetro', 'Valor'])
        self.assertFalse(table.wordWrap())
        natural_width = QTableWidget.sizeHintForColumn(table, 0)
        self.assertEqual(table.columnWidth(0), round(natural_width * 1.10))
        for width in (521, 380):
            with self.subTest(width=width):
                dialog.resize(width, 720)
                QTest.qWait(100)
                dialog._fit_rows()
                QTest.qWait(40)
                names = [table.item(row, 0).text() for row in range(table.rowCount())]
                self.assertGreater(table.columnWidth(0),
                                   max(table.fontMetrics().horizontalAdvance(name) for name in names))
                reserved = max(QTableWidget.sizeHintForColumn(table, 1),
                               table.horizontalHeader().sectionSizeHint(1))
                self.assertEqual(table.columnWidth(0), max(
                    natural_width, min(round(natural_width * 1.10), table.viewport().width() - reserved)))
                metrics = table.fontMetrics()
                line_height = max(metrics.height(), metrics.lineSpacing())
                self.assertEqual({table.rowHeight(row) for row in range(table.rowCount())},
                                 {line_height + 3})
                self.assertEqual(len({button.y() for button in buttons}), 1)
                self.assertEqual(len({button.height() for button in buttons}), 1)
                for left, right in zip(buttons, buttons[1:]):
                    self.assertLess(left.geometry().right(), right.geometry().left())
                for button in buttons:
                    self.assertFalse(button.icon().isNull())
                    self.assertGreaterEqual(button.width(), button.minimumSizeHint().width())
                closure = dialog.closure_label
                for control in (*controls, *dialog._smoothing_degree_controls):
                    self.assertEqual(control.font(), boxes[0].font(), control.objectName())
                    self.assertLessEqual(control.geometry().right(), smoothing.contentsRect().right())
                self.assertGreaterEqual(closure.height(), closure.heightForWidth(closure.width()))
                for left, right in zip(controls, controls[1:]):
                    if left.geometry().bottom() >= right.geometry().top():
                        self.assertLess(left.geometry().right(), right.geometry().left())
                    else:
                        self.assertEqual(right.x(), controls[0].x())
                self.assertEqual(dialog.analysis_header_scroll.horizontalScrollBar().maximum(), 0)
                self.assertEqual(cancel.x(), dialog.cell_grid_check.x())
                self.assertEqual(cancel.height(), degree.height())
                self.assertEqual(cancel.y(), degree.y())
                self.assertLess(cancel.geometry().right(), degree_label.x())
                self.assertLess(degree_label.geometry().right(), degree.x())
                self.assertGreater(degree.y(), max(control.geometry().bottom() for control in controls))
                if width == 521:
                    if dialog.smooth_check.x() > cancel.geometry().right():
                        self.assertLessEqual(abs(degree_label.x() - dialog.smooth_check.x()), 1)
                    self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                    self.assertLess(buttons[-1].geometry().right(), scroll.viewport().width())

        viewport = table.viewport()
        vertical = table.verticalScrollBar()
        self.assertFalse(vertical.isVisible())
        self.assertGreater(vertical.maximum(), 0)
        table.scrollToTop()
        center = viewport.rect().center()
        wheel = QWheelEvent(QPointF(center), QPointF(viewport.mapToGlobal(center)),
                            QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        self.fixture.app.sendEvent(viewport, wheel)
        self.assertGreater(vertical.value(), 0)
        table.scrollToTop()
        dialog.activateWindow()
        cell = table.item(0, 1)
        QTest.mouseClick(viewport, Qt.LeftButton, pos=table.visualItemRect(cell).center())
        QTest.keyClick(table, Qt.Key_C, Qt.ControlModifier)
        clipboard = self.fixture.app.clipboard()
        self.assertEqual(clipboard.text(), cell.text())
        self.assertEqual(table.selectionMode(), QAbstractItemView.ExtendedSelection)
        table.setRangeSelected(QTableWidgetSelectionRange(0, 0, 1, 1), True)
        QTest.keyClick(table, Qt.Key_C, Qt.ControlModifier)
        expected = '\n'.join('\t'.join(table.item(row, column).text() for column in range(2)) for row in range(2))
        self.assertEqual(clipboard.text(), expected)
        self.assertEqual([action.text() for action in table.actions()], ['Copiar', 'Copiar tabla'])
        table.actions()[1].trigger()
        lines = clipboard.text().splitlines()
        self.assertEqual(lines[0], 'Parámetro\tValor')
        self.assertEqual(len(lines), table.rowCount() + 1)
        area = f"{dialog.analysis.values['area_km2']:.4f}".replace('.', ',')
        self.assertEqual(table.item(2, 1).text(), area)
        self.assertEqual(lines[3].split('\t')[1], area)

        row_height = table.rowHeight(0)
        font = table.font()
        font.setPixelSize(table.fontMetrics().height() + 8)
        table.setFont(font)
        metrics = table.fontMetrics()
        self.assertGreater(table.rowHeight(0), row_height)
        self.assertEqual({table.rowHeight(row) for row in range(table.rowCount())},
                         {max(metrics.height(), metrics.lineSpacing()) + 3})

        dialog._active_resolution_key = '0.5'  # Older projects can still use their active terrain.
        dialog._resolution_options(options)
        self.assertIsNone(dialog._resolution_buttons.checkedButton())

    def test_first_header_line_keeps_mdt_and_exact_point_without_overlap(self):
        dialog = self.dialog
        self.assertIs(dialog.context_frame.parentWidget(),dialog.resolution_group)
        self.assertIs(dialog.context_header.parentWidget(),dialog.context_frame)
        self.assertIs(dialog.context.parentWidget(),dialog.context_frame)
        resolution_layout=dialog.resolution_group.layout()
        self.assertEqual(resolution_layout.indexOf(dialog.context_frame),
                         resolution_layout.indexOf(dialog.resolution_status)+1)
        self.assertEqual(resolution_layout.indexOf(dialog.resolution_progress),
                         resolution_layout.indexOf(dialog.context_frame)+1)
        header = dialog.analysis_header.layout()
        self.assertEqual([header.itemAt(i).widget() for i in range(2)],
                         [dialog.resolution_group, dialog.export_button.parentWidget()])
        self.assertLess(dialog.layout().indexOf(dialog.analysis_header_scroll),
                        dialog.layout().indexOf(dialog.analysis_tabs))
        for width in (650,900):
            with self.subTest(width=width):
                self.resize(width)
                left,right = dialog.context_mdt,dialog.context_point
                self.assertEqual(left.text(),'MDT activo: 25mx25m')
                self.assertEqual(right.text(),'Punto de cierre original: X=500062,5; Y=4699937,5 · EPSG:25830')
                self.assertEqual(left.y(),right.y())
                self.assertLess(left.geometry().right(),right.geometry().left())
                self.assertFalse(right.wordWrap())
                for label in (left,right):
                    self.assertLessEqual(QFontMetrics(label.font()).horizontalAdvance(label.text()),label.width())
                self.assertEqual(dialog.context.text(), '')
                self.assertTrue(dialog.context.isHidden())
                self.assertLess(dialog.resolution_status.geometry().bottom(),dialog.context_frame.geometry().top())
                self.assertLessEqual(dialog.context_header.geometry().bottom(),dialog.context_frame.height()-6)

    def test_automatic_interpretation_removes_both_ai_buttons(self):
        from qgis.PyQt.QtWidgets import QPushButton
        dialog = self.dialog
        self.assertIs(dialog.layout().itemAt(0).widget(), dialog.analysis_header_scroll)
        self.assertFalse(hasattr(dialog, 'analysis_ai_button'))
        self.assertFalse(hasattr(dialog, 'analysis_header_button'))
        dialog.analysis_tabs.setCurrentIndex(0)
        for width in (520, 650, 900):
            with self.subTest(width=width):
                self.resize(width)
                self.assertFalse(any('Análisis IA' in b.text() for b in dialog.findChildren(QPushButton)))
                self.assertEqual(dialog.table.horizontalHeaderItem(2).text(), 'Interpretación')
                self.assertTrue(all(dialog.table.item(row, 2).text() for row in range(dialog.table.rowCount())))

    def test_hydrology_uses_its_own_groups_without_combined_outer_frame(self):
        dialog = self.dialog
        self.assertIs(dialog.basin_hydrology_widget.parentWidget(),dialog.body_scroll.widget())
        titles = [group.title() for group in dialog.findChildren(QGroupBox)]
        self.assertNotIn('P₀ y precipitación máxima diaria de la cuenca',titles)

    def test_resolution_completion_hides_only_the_routine_status(self):
        dialog = self.dialog
        dialog._resolution_status('Consulta de resoluciones terminada.')
        self.assertTrue(dialog.resolution_status.isHidden())
        self.assertEqual(dialog.resolution_status.text(), '')
        dialog._set_resolution_status_text('No se pudo consultar el MDT.')
        self.assertTrue(dialog.resolution_status.isVisible())
        self.assertEqual(dialog.resolution_status.text(), 'No se pudo consultar el MDT.')

    def test_grid_outlet_approximation_is_identified_below_the_query_header(self):
        dialog = self.dialog
        diagnostics = dict(dialog.analysis.diagnostics)
        diagnostics['outlet_snap'] = dict(selection_mode='upstream_only',distance_m=12.5)
        dialog.analysis = replace(dialog.analysis,diagnostics=diagnostics)
        dialog._update_context()
        self.assertIn('Cierre aproximado a centro de celda; no es una sección topográfica exacta.',dialog.context.text())
        self.assertIn('12,50 m',dialog.context.text())
        self.assertIn('La referencia sigue siendo el punto original.',dialog.context.text())


if __name__ == '__main__':
    unittest.main()
