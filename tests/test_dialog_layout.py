"""Real Qt/QGIS checks for the requested dialog layout and result placement."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from html import unescape
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QPoint, QRect, Qt
from qgis.PyQt.QtGui import QFont, QFontDatabase, QFontMetrics
from qgis.PyQt.QtWidgets import QLabel, QMainWindow, QPushButton
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer

import test_drainage_dialog as fixture
from caumax_consulta.layer_order import add_result_layer, create_result_group, ensure_results_above_official
from caumax_consulta.morphology_table import three_line_text, wrapped_line_count
from caumax_consulta.parameter_schema import MORPHOLOGY_TABLE_METRICS, morphology_table_label


class DialogLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        self.fixture = fixture.DrainageDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.dialog = self.fixture.dialog
        self.dialog.show()
        self.fixture.app.processEvents()

    def test_diagnostic_notes_stay_out_of_layout_and_exports_start_beside_contour(self):
        dialog = self.dialog
        body = dialog.body_scroll.widget().layout()
        # Diagnostics remain available to reports and saved results; the user
        # removed their separate notes box from the visible dialog.
        self.assertEqual(body.indexOf(dialog.status), -1)
        self.assertTrue(dialog.status.isHidden())
        self.assertTrue(dialog.status.text())
        self.assertIs(dialog.morphology_group, dialog.table)
        self.assertIs(dialog.table.parentWidget(), dialog.body_scroll.widget())
        self.assertEqual(body.indexOf(dialog.morphology_button), 0)
        self.assertEqual(body.indexOf(dialog.table), 1)
        self.assertLess(body.indexOf(dialog.table), body.indexOf(dialog.hypsometry_widget))
        self.assertLessEqual(body.contentsMargins().top(), 2)
        self.assertLessEqual(body.spacing(), 4)
        self.assertEqual(dialog.table.accessibleName(), 'Morfología de la cuenca')
        self.assertTrue(dialog.status.isReadOnly())
        self.fixture.query = replace(self.fixture.query, source_kind='rational')
        rational = self.fixture.make_dialog()
        # Windows offscreen Qt may expose no fonts and otherwise measures
        # placeholder boxes instead of the actual button labels.
        arial = Path('C:/Windows/Fonts/arial.ttf')
        if not QFontDatabase().families() and arial.is_file():
            QFontDatabase.addApplicationFont(str(arial))
            for current in (self.dialog, rational):
                current.setFont(QFont('Arial', 9))
        rational.show()
        for dialog in (self.dialog, rational):
            closure, button = dialog.export_closure_button, dialog.export_button
            summary = dialog.smoothing_status
            self.assertEqual(closure.text(), 'Guardar Cierre')
            self.assertEqual(button.text(), 'Guardar Divisoria')
            self.assertNotIn('Cambiar el grado recalcula', summary.text())
            self.assertIn('Original: rojo y malla de celdas', summary.text())
            for width in (420, 520, 650, 900):
                with self.subTest(rational=dialog is rational, width=width):
                    self._assert_smoothing_export_layout(dialog, width)

    def _assert_smoothing_export_layout(self, dialog, width):
        closure, button = dialog.export_closure_button, dialog.export_button
        summary = dialog.smoothing_status
        dialog.resize(width, 1000)
        QTest.qWait(100)
        dialog._fit_rows()
        self.fixture.app.processEvents()
        self.assertIn(dialog.original_check.geometry().center().y(),
                      range(closure.geometry().top(), closure.geometry().bottom() + 1))
        self.assertLess(closure.y(), summary.y())
        self.assertEqual(closure.x(), button.x())
        self.assertEqual(closure.width(), button.width())
        self.assertGreater(closure.x(), summary.geometry().right())
        self.assertEqual(button.y() - closure.geometry().bottom() - 1, 2)
        for control in dialog._smoothing_controls:
            self.assertLess(control.geometry().right(), closure.x())
        group = closure.parentWidget()
        header = dialog.analysis_header
        self.assertLessEqual(group.minimumSizeHint().width(), header.contentsRect().width())
        expected_width = header.contentsRect().right() + 1
        for current in (closure, button):
            self.assertGreaterEqual(current.width(), current.minimumSizeHint().width())
            self.assertLessEqual(
                current.mapTo(header, QPoint()).x() + current.width(),
                expected_width)
            # Both controls retain 105% of their compact native button height.
            baseline = QPushButton(current.text(), current.parentWidget())
            baseline.setFont(current.font())
            baseline.setStyleSheet(current.styleSheet())
            baseline.setIcon(current.icon())
            baseline.setIconSize(current.iconSize())
            baseline.ensurePolished()
            expected = max(current.fontMetrics().height() + 4,
                           round(baseline.sizeHint().height() * 1.05))
            self.assertEqual(current.height(), expected)
            baseline.setParent(None)
            baseline.deleteLater()

    def test_report_buttons_stay_compact_and_wrap_at_narrow_widths(self):
        dialog = self.dialog
        arial = Path('C:/Windows/Fonts/arial.ttf')
        if not QFontDatabase().families() and arial.is_file():
            QFontDatabase.addApplicationFont(str(arial))
            app = self.fixture.app
            self.addCleanup(app.setFont, app.font())
            app.setFont(QFont('Arial', 9))
            dialog = self.fixture.make_dialog()
            dialog.show()
            app.processEvents()
        dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(5))
        buttons=(dialog.save_project_button,dialog.open_project_button,dialog.report_button,dialog.close_button)
        group=dialog.report_button.parentWidget()
        self.assertTrue(group.isAncestorOf(dialog.close_button))
        self.assertEqual(dialog.layout().indexOf(dialog.close_button.parentWidget()),-1)
        # Compare with 80% of the previous compact size. Native fonts and
        # icon sizes can produce a different pixel height for each button.
        for button in buttons:
            baseline=QPushButton(button.text(),button.parentWidget())
            baseline.setFont(button.font())
            baseline.setIcon(button.icon())
            baseline.setIconSize(button.iconSize())
            baseline.ensurePolished()
            previous_height = round(baseline.sizeHint().height() * .90)
            self.assertLessEqual(abs(button.height() - round(previous_height * .80)), 4)
            self.assertGreaterEqual(button.height(), button.fontMetrics().height())
            if not button.icon().isNull():
                self.assertGreaterEqual(button.height(), button.iconSize().height())
            baseline.setParent(None)
            baseline.deleteLater()
        for width in (520,650,900):
            with self.subTest(width=width):
                dialog.resize(width,900)
                self.fixture.app.processEvents()
                dialog._fit_rows()
                self.fixture.app.processEvents()
                self.assertEqual(dialog.width(), width)
                row=group.layout()
                margins=row.contentsMargins()
                bounds=group.contentsRect().adjusted(margins.left(),margins.top(),-margins.right(),-margins.bottom())
                centers = [button.mapTo(group, button.rect().center()) for button in buttons]
                if dialog._report_columns == 4:
                    self.assertEqual(len({point.y() for point in centers}), 1)
                    title = dialog.project_management_label
                    self.assertLessEqual(abs(title.mapTo(group, QPoint()).x()-bounds.left()),1)
                    self.assertGreater(buttons[0].mapTo(group, QPoint()).x(),
                                       title.mapTo(group, title.rect().topRight()).x())
                    close_right=dialog.close_button.mapTo(group,dialog.close_button.rect().topRight()).x()
                    self.assertLessEqual(abs(close_right-bounds.right()),1)
                    close_left=dialog.close_button.mapTo(group,QPoint()).x()
                    self.assertGreater(close_left,dialog.open_project_button.geometry().right())
                else:
                    self.assertGreater(centers[-1].y(), centers[0].y())
                    self.assertEqual(centers, sorted(centers, key=lambda point: (point.y(), point.x())))
                for button in buttons:
                    self.assertLessEqual(button.width(),button.sizeHint().width()+1)
                    self.assertGreaterEqual(button.width(),button.fontMetrics().horizontalAdvance(button.text())+12)
                    self.assertLessEqual(button.mapTo(group,button.rect().topRight()).x(),bounds.right())

    def test_resolution_and_complete_smoothing_section_are_first(self):
        dialog = self.dialog
        header = dialog.analysis_header.layout()
        smoothing = dialog.export_button.parentWidget()
        self.assertIs(header.itemAt(0).widget(), dialog.resolution_group)
        self.assertIs(header.itemAt(1).widget(), smoothing)
        self.assertEqual(smoothing.title(), 'Suavizado divisoria')
        self.assertLess(dialog.resolution_group.geometry().bottom(), smoothing.geometry().top())
        for control in (dialog.original_check, dialog.smooth_check, dialog.smoothing_degree,
                        dialog.smoothing_status, dialog.export_button):
            self.assertTrue(smoothing.isAncestorOf(control))
            self.assertFalse(control.isHidden())
            self.assertLessEqual(control.geometry().bottom(), smoothing.height())
        summary = dialog.smoothing_status
        self.assertIsInstance(summary,QLabel)
        self.assertEqual(summary.textFormat(),Qt.PlainText)
        self.assertTrue(summary.textInteractionFlags() & Qt.TextSelectableByMouse)
        self.assertTrue(summary.wordWrap())
        heights = {}
        for smoothed in (False,True):
            dialog.smooth_check.blockSignals(True)
            dialog.smooth_check.setChecked(smoothed)
            dialog.smooth_check.blockSignals(False)
            dialog.smoothing_degree.blockSignals(True)
            dialog.smoothing_degree.setValue(2)
            dialog.smoothing_degree.blockSignals(False)
            dialog._update_smoothing()
            stats = dialog._geometry_stats()
            dialog._show_smoothing_summary()
            self.assertEqual(stats,dialog._geometry_stats())
            self.assertNotRegex(summary.text(),r'\d\.\d')
            if smoothed:
                for title,digits in (('área',3),('perímetro',3),('Kc',4),('Ic',4)):
                    self.assertRegex(summary.text(),rf'{title} [-+]?\d+,\d{{{digits}}}')
                self.assertIn('Gauss gradual · escala 3,33333 m',summary.text())
                self.assertRegex(summary.text(),r'Variación: área [-+]\d+,\d{3} %; perímetro [-+]\d+,\d{3}')
            else:
                self.assertRegex(summary.text().splitlines()[0],
                                 r'^A=\d+,\d{2} km²; P=\d+,\d{2} km; Kc=\d+,\d{2}; Ic=\d+,\d{2}\.$')
            for width in (650,900):
                dialog.resize(width,1000)
                QTest.qWait(100)
                dialog._fit_rows()
                self.fixture.app.processEvents()
                natural = summary.heightForWidth(summary.width())
                self.assertLessEqual(abs(summary.height()-natural),2)
                heights[smoothed,width] = summary.height()
        self.assertGreater(heights[True,650],heights[False,650])
        # At both widths Qt can now fit the full summary without wrapping;
        # equality is valid as long as heightForWidth is respected above.
        self.assertGreaterEqual(heights[True,650],heights[True,900])

    def test_resolution_actions_include_vista_3d_first_and_share_height_without_truncation(self):
        dialog = self.dialog
        # The terrain view precedes the four original maximum-flow actions.
        buttons = dialog._resolution_action_buttons
        self.assertEqual(tuple(button.text() for button in buttons),
                         ('Vista 3D', 'Nuevo punto', 'Ajuste de punto',
                          'Borrar', 'Generar capas D8'))
        self.assertIs(buttons[0], dialog.view3d_button)
        self.assertIs(dialog.view3d_button.parentWidget(), dialog.resolution_group)
        self.assertIsNone(dialog.morphology_group.findChild(QPushButton, "HidroCAUMAXVista3D"))
        self.assertIs(buttons[-1], dialog.d8_open_button)
        self.assertTrue(all(not button.icon().isNull() for button in buttons))
        self.assertTrue(all(15 <= button.iconSize().width() <= 24 for button in buttons))
        self.assertTrue(all('#D9F0FF' in button.styleSheet() for button in buttons[1:]))
        self.assertIn('#62368F', buttons[0].styleSheet())
        for width in (520, 650, 900):
            with self.subTest(width=width):
                dialog.resize(width, 900)
                QTest.qWait(120)
                dialog._fit_rows()
                self.fixture.app.processEvents()
                positions = [dialog._resolution_actions_layout.getItemPosition(
                    dialog._resolution_actions_layout.indexOf(button))[:2]
                    for button in buttons]
                # Wide windows keep the five actions on one row; narrow
                # ones may wrap without reordering or truncating them.
                self.assertEqual(positions, sorted(set(positions)))
                self.assertEqual(positions[0], (0, 0))
                if width >= 650:
                    self.assertEqual(positions, [(0, i) for i in range(len(buttons))])
                self.assertEqual(len({button.height() for button in (*buttons, dialog.flow_animation_button)}), 1)
                self.assertTrue(all(button.height() ==
                                    max(25, button.fontMetrics().height() + 7)
                                    for button in buttons))
                self.assertTrue(all(button.height() <= 40 for button in buttons))
                self.assertTrue(all(button.width() > 0 for button in buttons))
                self.assertTrue(all(button.width() >= button.minimumSizeHint().width()
                                    for button in buttons))
                self.assertLessEqual(max(
                    button.mapTo(dialog.resolution_group, button.rect().bottomRight()).x()
                    for button in buttons), dialog.resolution_group.width())
                for previous, current, previous_pos, current_pos in zip(
                        buttons, buttons[1:], positions, positions[1:]):
                    if previous_pos[0] == current_pos[0]:
                        self.assertLess(previous.geometry().right(), current.x())
                        self.assertEqual(previous.geometry().center().y(),
                                         current.geometry().center().y())
                    else:
                        self.assertLess(previous.geometry().bottom(), current.y())

    def test_new_selection_button_delegates_to_connected_native_caumax_action(self):
        dialog = self.dialog
        calls = []
        dialog.set_new_selection_handler(lambda: calls.append('native') or True)
        self.assertTrue(dialog.new_selection_button.isEnabled())
        dialog.new_selection_button.click()
        self.assertEqual(calls, ['native'])
        self.assertIn('Nuevo punto activo', dialog.resolution_status.text())

    def test_new_selection_keeps_current_analysis_until_caumax_returns_valid_result(self):
        dialog = self.dialog
        active = [True]
        dialog.set_new_selection_handler(lambda: True, lambda: active[0])
        before = dialog.analysis
        dialog._parent_query_changed()
        self.assertFalse(dialog._disposed)
        self.assertIs(dialog.analysis, before)
        # Once the original native picker has been cancelled, ordinary CAUMAX
        # input changes must retain their normal invalidation behaviour.
        active[0] = False
        dialog._parent_query_changed()
        self.assertTrue(dialog._disposed)

    def test_morphology_widths_alignments_and_complete_interpretation_are_retained(self):
        dialog = self.dialog
        dialog.analysis_tabs.setCurrentIndex(0)
        for width in (520, 650, 900):
            with self.subTest(width=width):
                dialog.resize(width, 900)
                self.fixture.app.processEvents()
                dialog._fit_rows()
                table = dialog.table
                self.assertEqual(table.columnCount(), 3)
                actual = [table.columnWidth(column) for column in range(3)]
                viewport = table.viewport().width()
                self.assertLessEqual(abs(sum(actual) - viewport), 1)
                self.assertEqual([table.horizontalHeaderItem(i).text()
                                  for i in range(3)],
                                 ['Parámetro', 'Valor', 'Interpretación'])
                # Dimensional units are part of the name, not a narrow fourth
                # column; the interpretation occupies the recovered space.
                self.assertLessEqual(actual[0], max(135, int(viewport * .40)))
                self.assertGreaterEqual(actual[2], actual[0])
                header = table.horizontalHeader()
                text_width = QFontMetrics(header.font()).horizontalAdvance(
                    table.horizontalHeaderItem(2).text())
                self.assertGreaterEqual(actual[2], text_width + 10)
                self.assertEqual(header.font(), dialog.font())
                metrics = table.fontMetrics()
                for row, metric in enumerate(MORPHOLOGY_TABLE_METRICS):
                    label = table.item(row, 0)
                    self.assertEqual(label.text(), morphology_table_label(metric))
                    self.assertEqual(label.toolTip(), metric.definition)
                    self.assertEqual(table.item(row, 1).textAlignment(),
                                     int(Qt.AlignCenter))
                    # Every parameter is rendered fully, even when it needs
                    # more than three wrapped lines in a narrow QGIS dialog.
                    lines = wrapped_line_count(label.text(), table.font(), actual[0] - 12)
                    self.assertGreaterEqual(
                        table.rowHeight(row),
                        lines * max(metrics.height(), metrics.lineSpacing()) + 8)
                    item = table.item(row, 2)
                    self.assertIn(item.text(), unescape(item.toolTip()))
                    shown = three_line_text(item.text(), table.font(), actual[2] - 6)
                    self.assertLessEqual(len(shown.splitlines()), 3)

    def test_initial_dialog_aligns_right_and_uses_available_height(self):
        window = QMainWindow()
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.show()
        dialog = self.dialog
        dialog._qgis_window = window
        window.installEventFilter(dialog)
        available = QRect(0, 0, 2600, 1800)
        desktop = SimpleNamespace(availableGeometry=lambda *_: available)
        with patch('caumax_consulta.basin_dialog._available_screen_geometry', return_value=available):
            for width, height in ((1600, 900), (1900, 1050)):
                with self.subTest(width=width, height=height):
                    window.setGeometry(100, 100, width, height)
                    self.fixture.app.processEvents()
                    dialog._initial_placement_done = False
                    dialog._place_beside_map()
                    self.fixture.app.processEvents()
                    target = window.frameGeometry().intersected(available)
                    actual = dialog.frameGeometry()
                    self.assertEqual(actual.right(), target.right())
                    self.assertEqual(actual.top(), target.top())
                    self.assertEqual(actual.bottom(), available.bottom())
                    requested=round(target.width()*.36)
                    self.assertGreaterEqual(actual.width(),requested)
                    # Preserve the 36% target unless the Qt content minimum
                    # requires a somewhat wider report button row.
                    self.assertLessEqual(actual.width(),
                                         max(requested,dialog.minimumSizeHint().width())+2)

    def test_three_line_interpretation_does_not_overflow_its_text_width(self):
        font = self.dialog.table.font()
        metrics = QFontMetrics(font)
        long_text = ('Cuenca alargada con una respuesta progresiva ante la precipitación. ' * 8).strip()
        for width in (70, 150, 250):
            with self.subTest(width=width):
                lines = three_line_text(long_text, font, width).splitlines()
                self.assertEqual(len(lines), 3)
                self.assertTrue(lines[-1].endswith('…'))
                for line in lines:
                    self.assertLessEqual(metrics.horizontalAdvance(line), width + 1)
        self.assertEqual(three_line_text('Sin incidencia', font, 500), 'Sin incidencia')


class ResultLayerOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject()
        self.addCleanup(self.project.clear)
        self.root = self.project.layerTreeRoot()

    def test_new_groups_and_exported_layers_precede_official_block(self):
        before = self.root.addGroup('Cartografía anterior')
        official = self.root.addGroup('CAUMAX_CAPAS')
        after = self.root.addGroup('Cartografía posterior')
        terrain = create_result_group(self.project, 'MDT', 30)
        course = create_result_group(self.project, 'Curso', 0)
        drainage = create_result_group(self.project, 'Drenaje', 10)
        layer = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Divisoria exportada', 'memory')
        self.assertIs(add_result_layer(layer, self.project), layer)
        self.assertEqual(self.root.children(),
                         [before, course, drainage, self.root.findLayer(layer.id()), terrain, official, after])
        add_result_layer(layer, self.project)
        self.assertEqual(len(self.root.findLayers()), 1)

    def test_nested_official_block_is_not_split_by_new_results(self):
        wrapper = self.root.addGroup('Datos CAUMAX')
        official = wrapper.addGroup('CAUMAX_CAPAS')
        other = wrapper.addGroup('Otro dato oficial')
        result = create_result_group(self.project, 'Resultado', 0)
        self.assertEqual(self.root.children(), [result, wrapper])
        self.assertEqual(wrapper.children(), [official, other])

    def test_existing_results_move_intact_and_keep_visibility_and_internal_order(self):
        before = self.root.addGroup('Cartografía anterior')
        official = self.root.addGroup('CAUMAX_CAPAS')
        course = self.root.addGroup('Curso 1.2.1')
        course.setCustomProperty('HidroCAUMAX/course_owner', 'old-course')
        after = self.root.addGroup('Cartografía posterior')
        terrain = self.root.addGroup('MDT 1.2.1')
        terrain.setCustomProperty('HidroCAUMAX/terrain_owner', 'old-terrain')
        nodes = []
        for group, name, visible in ((course, 'central', False), (course, 'main', True),
                                     (terrain, 'shade', False), (terrain, 'dem', True)):
            layer = QgsVectorLayer('LineString?crs=EPSG:25830', name, 'memory')
            self.project.addMapLayer(layer, False)
            node = group.addLayer(layer)
            node.setItemVisibilityChecked(visible)
            nodes.append((node, layer, visible))
        terrain.setItemVisibilityChecked(False)
        course.setExpanded(False)
        originals = {group: list(group.children()) for group in (course, terrain)}
        for _ in range(3):
            ensure_results_above_official(self.project)
            self.assertEqual(self.root.children(), [before, course, terrain, official, after])
            self.assertFalse(terrain.itemVisibilityChecked())
            self.assertFalse(course.isExpanded())
            for group, children in originals.items():
                self.assertEqual(group.children(), children)
            for node, layer, visible in nodes:
                self.assertIs(self.project.mapLayer(layer.id()), layer)
                self.assertIs(self.root.findLayer(layer.id()), node)
                self.assertEqual(node.itemVisibilityChecked(), visible)
        self.assertTrue(self.project.layerTreeRegistryBridge().isEnabled())

    def test_custom_drawing_order_also_keeps_results_above_official_without_reordering_others(self):
        official = self.root.addGroup('CAUMAX_CAPAS')
        ours = create_result_group(self.project, 'HidroCAUMAX', 0)
        layers = [QgsVectorLayer('LineString?crs=EPSG:25830', name, 'memory')
                  for name in ('foreign before', 'official', 'course', 'terrain', 'foreign after')]
        for index, layer in enumerate(layers):
            self.project.addMapLayer(layer, False)
            parent = official if index == 1 else ours if index in (2, 3) else self.root
            parent.addLayer(layer)
        self.root.setCustomLayerOrder(layers)
        self.root.setHasCustomLayerOrder(True)
        ensure_results_above_official(self.project)
        self.assertTrue(self.root.hasCustomLayerOrder())
        self.assertEqual(self.root.customLayerOrder(), [layers[i] for i in (0, 2, 3, 1, 4)])
        self.assertEqual(ours.children()[0].layer(), layers[2])
        self.assertEqual(ours.children()[1].layer(), layers[3])

    def test_new_export_is_above_official_when_custom_drawing_order_is_enabled(self):
        official = self.root.addGroup('CAUMAX_CAPAS')
        background = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Official background', 'memory')
        self.project.addMapLayer(background, False)
        official.addLayer(background)
        self.root.setCustomLayerOrder([background])
        self.root.setHasCustomLayerOrder(True)
        exported = QgsVectorLayer('LineString?crs=EPSG:25830', 'Exported basin', 'memory')
        add_result_layer(exported, self.project)
        self.assertEqual(self.root.customLayerOrder(), [exported, background])


if __name__ == '__main__':
    unittest.main()
