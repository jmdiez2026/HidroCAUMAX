"""The rational form keeps native values while all eight drag zones resize it."""
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip, uic
from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QFont, QMouseEvent, QPalette, QTextDocument
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QWidget
from qgis.core import QgsApplication

from caumax_consulta.native_decimal import RationalDecimalPresentation
from caumax_consulta.native_dialog_resize import keep_rational_dialog_native, make_native_dialog_resizable
from caumax_consulta.rational_dialog_layout import make_rational_dialog_responsive
from caumax_consulta.rational_precipitation_link import HIDROMET_ESP_URL
from caumax_consulta.rational_small import SmallTerrain, terrain_for
from caumax_consulta.rational_small_controller import SmallBasinController
from caumax_consulta.rational_value_styles import apply_rational_value_styles
from test_rational_dialog_layout import RationalMethodDialog, native_fixture


NATIVE_SOURCE = Path(os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE',
    str(Path(__file__).resolve().parents[2] / 'inputs/caumax/caumax')))
RESULT_CONTROLS = {'label_5', 'txtResultFlow', 'label_6', 'txtResultReturnPeriod',
                   'btnFrequencyLaw', 'btnFitInfo'}


def native_form():
    path = NATIVE_SOURCE / 'rationalmethoddialog.ui'
    if path.is_file():
        dialog = RationalMethodDialog()
        uic.loadUi(str(path), dialog)
    else:
        dialog = native_fixture()
    dialog.setFont(QFont('DejaVu Sans', 9))
    return dialog


def positions(dialog):
    result = {}
    for grid in dialog.findChildren(QGridLayout):
        for index in range(grid.count()):
            widget = grid.itemAt(index).widget()
            if widget is not None:
                result[widget.objectName()] = (grid.objectName(), grid.getItemPosition(index))
    return result


class RationalOriginalLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.original_font = self.app.font()
        self.app.setFont(QFont('DejaVu Sans', 9))
        self.screen = patch('caumax_consulta.native_dialog_resize._available_geometry',
                            return_value=QRect(0, 0, 1920, 1080))
        self.available = self.screen.start()
        self.addCleanup(self.screen.stop)
        self.dialog = native_form()
        self.dialog.show()
        self.flush()
        self.original_size = self.dialog.size()
        self.original_positions = positions(self.dialog)
        self.original_root = [self.dialog.layout().itemAt(index).widget()
                              or self.dialog.layout().itemAt(index).layout()
                              for index in range(self.dialog.layout().count())]
        self.styles = self.decimal = self.controller = None

    def tearDown(self):
        for controller in (self.styles, self.decimal, self.controller):
            if controller is not None:
                controller.dispose()
        self.dialog.close()
        sip.delete(self.dialog)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        self.app.setFont(self.original_font)

    def flush(self):
        for _ in range(5):
            self.app.processEvents()

    def prepare(self):
        make_native_dialog_resizable(self.dialog)
        self.controller = keep_rational_dialog_native(self.dialog)
        self.flush()

    def test_original_rows_and_recommended_values_are_preserved_inside_viewport(self):
        self.prepare()
        expected = dict(self.original_positions)
        grid, (row, column, rows, _columns) = expected['labelRainfall']
        intensity_row = expected['txtIntensity'][1][0] + int(expected['txtIntensity'][1][0] > row)
        expected = {name: (g, (r + int(g == grid and r > row)
                              + int(g == grid and r + int(r > row) > intensity_row), col, rs, cs))
                    for name, (g, (r, col, rs, cs)) in expected.items()}
        expected['labelRainfall'] = (grid, (row, column, rows, 2))
        for name, (g, (r, col, rs, cs)) in list(expected.items()):
            if g == grid and name.startswith('label') and col == 0 and name != 'label_20':
                expected[name] = (g, (r, col, rs, 2))
        expected['txtClimateChangeCcc'] = (grid, (row + 1, 2, 1, 1))
        self.assertEqual(self.dialog.txtClimateChangeCcc.text(), '0,00')
        self.assertEqual(positions(self.dialog)['txtComputedRainfall'][1][0], intensity_row + 1)
        packed = {widget.objectName() for _, _, items in self.controller.sections._packed_rows
                  for widget, _, _ in items}
        for name, old_position in expected.items():
            if name not in RESULT_CONTROLS | packed:
                self.assertEqual(positions(self.dialog)[name], old_position)
        label = self.dialog.label_20
        recommended = self.dialog.btnRecommendedValues
        self.assertLessEqual(recommended.x() - label.geometry().right(), 4)
        for field in (self.dialog.txtX, self.dialog.txtY):
            line = field.parentWidget().layout().itemAt(0).layout()
            preceding = line.itemAt(line.indexOf(field) - 1).widget()
            self.assertLessEqual(field.x() - preceding.geometry().right(), 4)
        self.assertEqual(self.controller.sections.river_toggle.x(), self.dialog.groupBox_2.x())
        period_label = self.dialog.label_18
        self.assertLessEqual(period_label.x(),
                             self.dialog.groupBox_2.layout().contentsMargins().left() + 4)
        actual_root = [self.dialog.layout().itemAt(index).widget()
                       or self.dialog.layout().itemAt(index).layout()
                       for index in range(self.dialog.layout().count())]
        scroll = self.dialog.findChild(QScrollArea, 'HidroCAUMAXNativeVariablesScroll')
        self.assertIs(scroll.widget(), self.dialog.groupBox_5)
        actual_root.remove(self.controller.sections.river_toggle)
        actual_root[actual_root.index(scroll)] = self.dialog.groupBox_5
        self.assertEqual(actual_root, self.original_root)
        self.assertEqual(expected['btnRecommendedValues'][1][0], expected['txtP0Corrector'][1][0])
        self.assertEqual(expected['txtRainfall'][1][1], 2)
        self.assertEqual(len(self.dialog.findChildren(QScrollArea)), 1)
        self.assertGreaterEqual(self.dialog.width(), self.dialog.minimumWidth())
        self.assertIsNone(getattr(self.dialog, '_hidrocaumax_rational_layout', None))
        self.assertEqual(set(self.controller.edges.handles), {
            'Left', 'Right', 'Top', 'Bottom',
            'TopLeft', 'TopRight', 'BottomLeft', 'BottomRight',
        })
        self.assertEqual(self.dialog.groupBox_2.title(),
                         'Periodo de retorno (entre 2 y 500; desplegable o manual)')

    def test_native_labels_are_complete_single_lines_at_minimum_width(self):
        self.prepare()
        self.styles = apply_rational_value_styles(self.dialog)
        for width in (self.dialog.minimumWidth(), self.dialog.width() + 200):
            self.dialog.resize(width, self.dialog.height())
            self.flush()
            self.controller.fit()
            self.flush()
            for label in self.dialog.groupBox_5.findChildren(QLabel):
                if label.text():
                    wrapped = label.objectName() in {
                        'labelCorrectedRainfall', 'labelClimateChangeCcc',
                        'labelComputedRainfall', 'label_11', 'label_13',
                        'labelIntensity',
                    }
                    self.assertEqual(label.wordWrap(), wrapped, label.objectName())
                    if not wrapped:
                        self.assertGreaterEqual(label.width(), label.sizeHint().width(), label.objectName())
                    self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()), label.objectName())
            self.assertEqual(self.controller._scroll.horizontalScrollBar().maximum(), 0)
            region = self.dialog.label_20.geometry()
            recommended = self.dialog.btnRecommendedValues.geometry()
            self.assertIn(recommended.left() - region.right(), range(1, 5))
            self.assertLessEqual(abs(region.center().y() - recommended.center().y()), 1)
        self.assertLess(self.dialog.label_20.width(), self.dialog.groupBox_5.width() * .8)

    def test_linked_basin_hides_terrain_row_without_rounding_the_outlet(self):
        self.prepare()
        dialog = self.dialog
        self.decimal = RationalDecimalPresentation(dialog)
        dialog.basinCalc = None
        dialog.rubberBand = None
        bridge = Mock()
        bridge._study_point.side_effect = lambda _: (float(dialog.txtX.text()), float(dialog.txtY.text()))
        bridge.calculate_restored_flow.return_value = True
        binding = SimpleNamespace(dialog=dialog, recalculation_timer=QTimer(dialog),
                                  decimal_presentation=self.decimal)
        terrain = SmallTerrain(402979.28558904, 4696700.28308305, 'mdt.tif', 'd8.tif', 576)
        source = QWidget(dialog)
        source.analysis = object()
        source._disposed = source._delineation_cleared = source._resolution_pending = source._surface_pending = False
        source._surface_valid = True
        source._torrentiality_controller = SimpleNamespace(rational_input=lambda: None)

        small = SmallBasinController(bridge, binding, dialog.groupBox_3)
        try:
            self.assertTrue(small.use_delineation(terrain, period=25, po=None, source=source))
            self.flush()
            self.assertIs(small.source_basin(), source)
            self.assertIs(terrain_for(dialog), terrain)
            self.assertTrue(small.check.isChecked())
            self.assertTrue(small.check.isHidden())
            self.assertTrue(small.status.isHidden())
            bridge.calculate_restored_flow.assert_called_once_with(dialog)
            fields = ((dialog.txtX, terrain.x, '402979,29'), (dialog.txtY, terrain.y, '4696700,28'))
            original_widths = [field.width() for field, _, _ in fields]
            for field, _, _ in fields:
                self.assertLessEqual(field.width(), field.fontMetrics().horizontalAdvance('-9999999,99') + 24)

            dialog.setFont(QFont('DejaVu Sans', 12))
            self.flush()
            for (field, exact, shown), original in zip(fields, original_widths):
                editor = field.findChild(QLineEdit)
                self.assertEqual(field.text(), repr(exact))
                self.assertEqual(editor.text(), shown)
                self.assertGreater(field.width(), original)
                margins = editor.textMargins()
                visible_width = editor.width() - margins.left() - margins.right()
                self.assertGreaterEqual(visible_width, editor.fontMetrics().horizontalAdvance(shown))

            small.clear()
            self.flush()
            self.assertIsNone(small.source_basin())
            self.assertIsNone(terrain_for(dialog))
            self.assertTrue(small.check.isVisible())
            self.assertTrue(small.status.isVisible())
        finally:
            small.dispose(False)

    def test_result_document_actions_follow_outputs_and_keep_original_buttons_and_signals(self):
        dialog = self.dialog
        names = ('btnCalculate', 'btnFrequencyLaw', 'btnFitInfo', 'btnReport', 'btnClose')
        buttons = {name: getattr(dialog, name) for name in names}
        flow_width, period_width = dialog.txtResultFlow.width(), dialog.txtResultReturnPeriod.width()
        spies = {name: QSignalSpy(button.clicked) for name, button in buttons.items()}
        self.prepare()
        self.decimal = RationalDecimalPresentation(dialog)
        self.styles = apply_rational_value_styles(dialog)
        overlay = dialog.txtResultFlow.findChild(QLineEdit, 'hidrocaumax_decimal_txtResultFlow')
        calculate = buttons['btnCalculate']
        self.assertIn('background-color: #148329', calculate.styleSheet())
        previous_width = calculate.fontMetrics().horizontalAdvance(calculate.text()) + 12
        self.assertEqual(calculate.width(), round(previous_width * 1.10))
        for field in (dialog.txtResultFlow, overlay):
            self.assertEqual(field.palette().color(QPalette.Base).name(), '#e5f4e7')
            self.assertEqual(field.palette().color(QPalette.Text).name(), '#000000')
        self.assertNotEqual(dialog.txtResultReturnPeriod.palette().color(QPalette.Base).name(), '#e5f4e7')
        from types import SimpleNamespace
        from caumax_consulta.rational_layers_bridge import RationalLayersBridge
        gea_buttons = [QPushButton(text, dialog) for text in ('Guardar APLICACIÓN', 'D8', 'Cuenca')]
        for button in gea_buttons:
            button.setFixedHeight(22)
            button.hide()
        binding = SimpleNamespace(dialog=dialog, application_button=gea_buttons[0],
                                  d8_button=gea_buttons[1], basin_button=gea_buttons[2])
        RationalLayersBridge._group_save_button(binding)
        self.flush()
        self.assertEqual({button.height() for button in buttons.values()}, {gea_buttons[0].height()})
        points = {name: button.mapTo(dialog, QPoint()) for name, button in buttons.items()}
        calc, graph, info, report, close = (points[name] for name in names)
        self.assertEqual(graph.y(), info.y())
        self.assertEqual(report.y(), close.y())
        self.assertEqual(graph.y(), report.y())
        self.assertEqual(calc.x(), graph.x())
        self.assertLess(calc.y(), graph.y())
        self.assertLess(graph.x(), info.x())
        self.assertLess(info.x(), report.x())
        self.assertLess(report.x(), close.x())
        # Calculation and outputs form one line without overlaps.
        result_line = (buttons['btnCalculate'], dialog.label_5, dialog.txtResultFlow,
                       dialog.label_6, dialog.txtResultReturnPeriod)
        for previous, following in zip(result_line, result_line[1:]):
            self.assertLessEqual(previous.mapTo(dialog, QPoint()).x() + previous.width(),
                                 following.mapTo(dialog, QPoint()).x())
        centers = [widget.mapTo(dialog, widget.rect().center()).y() for widget in result_line]
        self.assertLessEqual(max(centers) - min(centers), 2)
        actions = tuple(buttons[name] for name in names[1:])
        for previous, following in zip(actions, actions[1:]):
            self.assertLessEqual(previous.mapTo(dialog, QPoint()).x() + previous.width(),
                                 following.mapTo(dialog, QPoint()).x())
        # Both pairs must also remain visible when the dialog is narrowed.
        dialog.resize(dialog.minimumWidth(), dialog.height())
        self.flush()
        self.assertEqual(buttons['btnFrequencyLaw'].mapTo(dialog, QPoint()).y(),
                         buttons['btnFitInfo'].mapTo(dialog, QPoint()).y())
        self.assertEqual(buttons['btnReport'].mapTo(dialog, QPoint()).y(),
                         buttons['btnClose'].mapTo(dialog, QPoint()).y())
        self.assertLessEqual(dialog.txtResultFlow.width(), (flow_width + 1) // 2)
        self.assertLessEqual(dialog.txtResultReturnPeriod.width(), (period_width + 1) // 2)
        for name, button in buttons.items():
            self.assertIs(getattr(dialog, name), button)
            self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()), name)
            self.assertTrue(dialog.rect().contains(QRect(button.mapTo(dialog, QPoint()), button.size())))
            button.setEnabled(True)
            button.click()
            self.assertEqual(len(spies[name]), 1)

    def test_interpolated_result_note_is_green_above_flow_and_can_be_cleared(self):
        self.prepare()
        dialog = self.dialog
        sections = self.controller.sections
        note = dialog.findChild(QLabel, 'HidroCAUMAXInterpolatedFlowNote')
        self.assertIsNotNone(note)
        self.assertTrue(note.isHidden())
        sections.set_interpolated_result(30.)
        self.flush()
        self.assertTrue(note.isVisible())
        self.assertEqual(note.text(), 'Caudal interpolado · T = 30 años')
        self.assertIn('#176b32', note.styleSheet())
        self.assertLess(note.mapTo(dialog, QPoint()).y(),
                        dialog.txtResultFlow.mapTo(dialog, QPoint()).y())
        sections.set_interpolated_result(None)
        self.assertTrue(note.isHidden())

    def test_four_edges_and_corners_resize_without_losing_native_controls(self):
        self.prepare()
        dialog = self.dialog
        size = dialog.size()
        self.assertLess(dialog.minimumHeight(), size.height())
        self.assertGreater(dialog.maximumHeight(), size.height())
        self.assertFalse(dialog.isSizeGripEnabled())
        self.controller.edges._start_system_resize = Mock(return_value=False)
        fixed_rows = positions(dialog)
        for name, delta in (
                ('Left', QPoint(-40, 0)), ('Right', QPoint(40, 0)),
                ('Top', QPoint(0, -35)), ('Bottom', QPoint(0, 35)),
                ('TopLeft', QPoint(-40, -35)), ('TopRight', QPoint(40, -35)),
                ('BottomLeft', QPoint(-40, 35)), ('BottomRight', QPoint(40, 35))):
            dialog.resize(size)
            self.flush()
            before = dialog.geometry()
            handle = self.controller.edges.handles[name]
            origin = handle.mapToGlobal(handle.rect().center())
            for kind, point in ((QEvent.MouseButtonPress, origin),
                                (QEvent.MouseMove, origin + delta),
                                (QEvent.MouseButtonRelease, origin + delta)):
                button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
                buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
                event = QMouseEvent(kind, QPointF(handle.mapFromGlobal(point)), QPointF(point),
                                    button, buttons, Qt.NoModifier)
                self.app.sendEvent(handle, event)
                self.flush()
            expected_size = size + QSize(abs(delta.x()), abs(delta.y()))
            self.assertEqual(dialog.size(), expected_size)
            if 'Left' in name:
                self.assertEqual(dialog.geometry().right(), before.right())
            if 'Right' in name:
                self.assertEqual(dialog.geometry().left(), before.left())
            if 'Top' in name:
                self.assertEqual(dialog.geometry().bottom(), before.bottom())
            if 'Bottom' in name:
                self.assertEqual(dialog.geometry().top(), before.top())
            self.controller.fit()
            self.flush()
            self.assertEqual(dialog.size(), expected_size)
            self.assertEqual(positions(dialog), fixed_rows)

    def test_short_window_scrolls_variables_and_keeps_results_and_footer_visible(self):
        self.available.return_value = QRect(0, 0, 1366, 540)
        self.prepare()
        dialog = self.dialog
        scroll = self.controller._scroll
        self.assertLess(dialog.height(), self.original_size.height())
        self.assertLessEqual(dialog.frameGeometry().height(), 540)
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        for name in ('groupBox_4', 'btnCalculate', 'btnClose'):
            widget = getattr(dialog, name)
            self.assertTrue(dialog.rect().contains(QRect(widget.mapTo(dialog, QPoint()), widget.size())))
        scroll.ensureWidgetVisible(dialog.txtCorrectedP0)
        self.flush()
        field = QRect(dialog.txtCorrectedP0.mapTo(scroll.viewport(), QPoint()), dialog.txtCorrectedP0.size())
        self.assertTrue(scroll.viewport().rect().contains(field))
        requested = QSize(dialog.width() + 40, dialog.minimumHeight() + 20)
        dialog.resize(requested)
        self.controller.fit()
        self.flush()
        self.assertEqual(dialog.size(), requested)

    def test_decimal_styles_dynamic_link_and_GEA_fit_without_geometry_feedback(self):
        dialog = self.dialog
        dialog.txtRainfall.setText('80.76123456')
        changes = QSignalSpy(dialog.txtRainfall.textChanged)
        self.prepare()
        frame = QFrame(dialog)
        frame.setObjectName('HidroCAUMAXRationalActionFrame')
        row = QHBoxLayout(frame)
        for text in ('GEA', 'IC-5.2 Análisis Cuenca', 'Guardar Cierre', 'Guardar Divisoria'):
            row.addWidget(QPushButton(text, frame))
        dialog.layout().addWidget(frame)
        self.decimal = RationalDecimalPresentation(dialog)
        self.styles = apply_rational_value_styles(dialog)
        self.flush()
        self.controller.fit(finalize_initial=True)
        self.flush()
        self.assertEqual(self.controller._scroll.verticalScrollBar().maximum(), 0)
        settled = dialog.size()
        for _ in range(12):
            self.decimal.sync()
            self.styles.sync()
            self.flush()
            self.assertEqual(dialog.size(), settled)
        self.assertEqual(dialog.txtRainfall.text(), '80.76123456')
        self.assertEqual(len(changes), 0)
        self.assertTrue(dialog.rect().contains(QRect(frame.mapTo(dialog, QPoint()), frame.size())))
        rich = QTextDocument()
        rich.setHtml(dialog.labelRainfall.text())
        self.assertFalse(rich.find('[CEDEX]').charFormat().fontItalic())
        self.assertEqual(rich.find('[CEDEX]').charFormat().foreground().color().name(), '#000000')
        self.assertFalse(rich.find('Serie histórica').charFormat().isAnchor())
        self.assertEqual(rich.find('HidroMET').charFormat().anchorHref(), HIDROMET_ESP_URL)
        self.assertTrue(rich.find('HidroMET').charFormat().fontUnderline())
        self.assertEqual(rich.find('HidroMET').charFormat().foreground().color().name(), '#000000')
        for label in dialog.groupBox_5.findChildren(QLabel):
            expected = '#c00000' if label is dialog.labelClimateChangeCcc else '#000000'
            self.assertEqual(label.palette().color(QPalette.WindowText).name(), expected, label.objectName())
            self.assertFalse(label.font().bold(), label.objectName())
        self.assertEqual(dialog.txtClimateChangeCcc.palette().color(QPalette.Text).name(), '#c00000')
        self.assertEqual(dialog.txtClimateChangeCcc.palette().color(QPalette.Base).name(), '#fff1f1')
        self.assertFalse(dialog.txtComputedRainfall.font().bold())
        block = rich.begin()
        image_heights = []
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fmt = iterator.fragment().charFormat()
                if fmt.isImageFormat():
                    image_heights.append(fmt.toImageFormat().height())
                    self.assertEqual(fmt.anchorHref(), HIDROMET_ESP_URL)
                iterator += 1
            block = block.next()
        base_height = round(dialog.txtRainfall.height() * .90)
        self.assertEqual(image_heights, [max(1, round(base_height * .90))])

    def test_previously_responsive_dialog_can_restore_its_native_rows_and_size(self):
        responsive = make_rational_dialog_responsive(self.dialog)
        self.flush()
        self.dialog.resize(800, 700)
        self.flush()
        self.controller = keep_rational_dialog_native(self.dialog)
        self.flush()
        self.assertTrue(responsive._disposed)
        self.assertEqual(self.controller.original_size, self.original_size)
        self.assertEqual(len(self.dialog.findChildren(QScrollArea)), 1)
        restored = positions(self.dialog)
        packed = {widget.objectName() for _, _, items in self.controller.sections._packed_rows
                  for widget, _, _ in items}
        rain_grid, (rain_row, _, _, _) = self.original_positions['labelRainfall']
        intensity_row = (self.original_positions['txtIntensity'][1][0]
                         + int(self.original_positions['txtIntensity'][1][0] > rain_row))
        for name, (g, (r, col, rs, cs)) in self.original_positions.items():
            if name not in RESULT_CONTROLS | {'labelRainfall'} | packed:
                if g == rain_grid and name.startswith('label') and col == 0 and name != 'label_20':
                    cs = 2
                shifted = r + int(g == rain_grid and r > rain_row)
                shifted += int(g == rain_grid and shifted > intensity_row)
                self.assertEqual(restored[name], (g, (shifted,
                                                    col, rs, cs)))
        self.controller.dispose()
        self.assertFalse(self.dialog.findChildren(QScrollArea))
        self.assertIsNone(getattr(self.dialog, '_hidrocaumax_edge_resize', None))
        self.assertEqual(positions(self.dialog), self.original_positions)
        self.assertEqual(self.dialog.size(), self.original_size)


if __name__ == '__main__':
    unittest.main()
