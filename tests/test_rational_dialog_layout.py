"""Responsive native rational form: usable sizes, live controls and teardown.

The portable fixture reproduces CAUMAX's original layout names and geometry
constraints. An optional check loads its unmodified .ui from
HIDROCAUMAX_CAUMAX_SOURCE, without invoking calculations or external data.
"""

import os
from pathlib import Path
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip, uic
from qgis.PyQt.QtCore import QEvent, QPoint, QRect, QSize, Qt
from qgis.PyQt.QtGui import QFont, QPixmap
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy,
    QSpacerItem, QVBoxLayout, QWidget,
)
from qgis.core import QgsApplication

from caumax_consulta.native_decimal import RationalDecimalPresentation
from caumax_consulta.rational_dialog_layout import make_rational_dialog_responsive


class RationalMethodDialog(QDialog):
    pass


RationalMethodDialog.__module__ = 'caumax.rationalmethoddialog'


VARIABLES = (
    ('label_2', 'Área (A) (km²)', 'txtArea', '18.500'),
    ('label_7', 'Tiempo de concentración (h)', 'txtConcentrationTime', '4.111'),
    ('label_8', 'Distancia al punto más alejado (m)', 'txtDistance', '8707.000'),
    ('label_9', 'Cota del punto más alejado (msnm)', 'txtHighest', '850.000'),
    ('label_10', 'Cota del punto de cálculo (msnm)', 'txtLowest', '798.000'),
    ('labelRainfall', 'Precipitación (mm)', 'txtRainfall', '80.76'),
    ('label_12', 'Factor reductor por área', 'txtRainfallCorrection', '0.92'),
    ('labelCorrectedRainfall', 'Precipitación corregida (mm)', 'txtCorrectedRainfall', '73.93'),
    ('label_13', 'Factor de intensidad', 'txtIntensityFactor', '3.87'),
    ('label_14', 'Factor de torrencialidad (I1/Id)', 'txtI1Id', '9.00'),
    ('labelIntensity', 'Intensidad (I) (mm/h)', 'txtIntensity', '11.92'),
    ('labelCFactor', 'Coeficiente de escorrentía (C)', 'txtCFactor', '0.32'),
    ('label_17', 'Coeficiente de uniformidad (K)', 'txtUniformity', '1.29'),
    ('label_19', 'P0 (mm)', 'txtP0', '20.81'),
    ('label_20', 'Coeficiente corrector de P0', 'txtP0Corrector', '0.70'),
    ('label_11', 'Coeficiente corrector de P0 según periodo de retorno',
     'txtP0CorrectorReturnPeriod', '1.44'),
    ('label_21', 'P0 corregido (mm)', 'txtCorrectedP0', '20.98'),
)


def native_fixture():
    """Keep the native three-column form and its long return-period title."""
    dialog = RationalMethodDialog()
    dialog.setWindowTitle('Método racional')
    dialog.setFont(QFont('DejaVu Sans', 9))

    def named(name, value):
        value.setObjectName(name)
        setattr(dialog, name, value)
        return value

    root = named('verticalLayout', QVBoxLayout(dialog))

    def group(name, title, layout_name):
        widget = named(name, QGroupBox(title, dialog))
        layout = named(layout_name, QGridLayout(widget))
        root.addWidget(widget)
        return layout

    def control(layout, name, widget, row, column, span=1):
        layout.addWidget(named(name, widget), row, column, 1, span)
        return widget

    rivers = group('groupBox', 'Búsqueda de ríos', 'gridLayout')
    control(rivers, 'label', QLabel('Nombre'), 0, 0)
    river = control(rivers, 'comboRiverName', QComboBox(), 0, 1)
    river.addItems(('ABANADES', 'RÍO DE NOMBRE EXTENSO PARA COMPROBAR LA ANCHURA'))
    control(rivers, 'btnZoomToRiverName', QPushButton('Zoom'), 0, 2)

    period = group('groupBox_2', 'Periodo de retorno (Seleccionar un periodo de '
                   'retorno o asignar uno manualmente entre 2 y 500)', 'gridLayout_2')
    control(period, 'label_18', QLabel('Periodo de retorno'), 0, 0)
    combo = control(period, 'comboReturnPeriod', QComboBox(), 0, 1)
    combo.setEditable(True)
    combo.addItems(('2', '5', '10', '25', '100', '500'))
    combo.setCurrentText('100')
    control(period, 'chkOrdinaryMaxFlood', QCheckBox('Máxima crecida ordinaria'), 0, 2)

    point = group('groupBox_3', 'Punto de cálculo', 'gridLayout_3')
    control(point, 'label_3', QLabel('X'), 0, 0)
    control(point, 'txtX', QLineEdit('402979.28558904'), 0, 1)
    control(point, 'label_4', QLabel('Y'), 0, 2)
    control(point, 'txtY', QLineEdit('4696700.28308305'), 0, 3)
    control(point, 'btnGetPoint', QPushButton('Seleccionar en mapa'), 0, 4)

    fields = group('groupBox_5', 'Variables intermedias', 'gridLayout_4')
    fields.setVerticalSpacing(0)
    control(fields, 'btnCalculateParameters', QPushButton('Calcular variables intermedias'), 0, 0, 3)
    editable = {'txtArea', 'txtConcentrationTime', 'txtI1Id', 'txtRainfall',
                'txtIntensityFactor', 'txtP0', 'txtP0Corrector'}
    for row, (label, text, name, value) in enumerate(VARIABLES, 1):
        control(fields, label, QLabel(text), row, 0)
        field = control(fields, name, QLineEdit(value), row, 2)
        field.setMaximumWidth(100)
        field.setEnabled(name in editable)
    recommended = control(fields, 'btnRecommendedValues', QPushButton('Valores recomendados'), 15, 1)
    recommended.setMaximumWidth(200)
    fields.addItem(QSpacerItem(20, 40, QSizePolicy.Minimum, QSizePolicy.Expanding), 18, 0)

    result = group('groupBox_4', 'Resultado', 'gridLayout_5')
    control(result, 'label_5', QLabel('Caudal (m³/s)'), 0, 0)
    control(result, 'txtResultFlow', QLineEdit('25.08'), 0, 1).setEnabled(False)
    control(result, 'label_6', QLabel('Periodo de retorno'), 0, 3)
    control(result, 'txtResultReturnPeriod', QLineEdit('100'), 0, 4).setEnabled(False)
    control(result, 'btnFrequencyLaw', QPushButton('Gráfico ley de frecuencia'), 1, 1)
    control(result, 'btnFitInfo', QPushButton('Información del ajuste'), 1, 4)

    footer = named('horizontalLayout_2', QHBoxLayout())
    footer.addItem(QSpacerItem(40, 20, QSizePolicy.Fixed, QSizePolicy.Minimum))
    for name, title in (('btnReport', 'Informe (PDF)'), ('btnCalculate', 'Calcular'), ('btnClose', 'Cerrar')):
        footer.addWidget(named(name, QPushButton(title)))
    root.addLayout(footer)
    dialog.basinCalc = object()
    dialog.rubberBand = object()
    dialog.resize(608, 719)
    return dialog


class RationalDialogLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.dialog = native_fixture()
        self.controller = None
        self.presentation = None
        self.dialog.show()
        self.flush()

    def tearDown(self):
        if self.presentation is not None:
            self.presentation.dispose()
        if self.controller is not None:
            self.controller.dispose()
        self.dialog.close()
        sip.delete(self.dialog)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def flush(self):
        # Layout requests and deferred child discovery can take another turn.
        for _ in range(4):
            self.app.processEvents()

    def prepare(self):
        self.controller = make_rational_dialog_responsive(self.dialog)
        self.assertIsNotNone(self.controller)
        self.flush()
        return self.controller

    def scroll(self):
        areas = self.dialog.findChildren(QScrollArea)
        self.assertEqual(len(areas), 1)
        return areas[0]

    def resize(self, width, height):
        self.dialog.resize(width, height)
        self.flush()
        self.assertEqual(self.dialog.size(), QSize(width, height))

    def assert_footer_visible(self):
        for name in ('btnReport', 'btnCalculate', 'btnClose'):
            button = getattr(self.dialog, name)
            self.assertTrue(button.isVisible(), name)
            rect = QRect(button.mapTo(self.dialog, QPoint()), button.size())
            self.assertTrue(self.dialog.rect().contains(rect), (name, rect))
            self.assertGreaterEqual(button.height(), button.fontMetrics().height())
            self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()))

    def assert_no_horizontal_overflow(self):
        scroll = self.scroll()
        self.assertLessEqual(scroll.widget().width(), scroll.viewport().width() + 1)
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        for group in scroll.widget().findChildren(QGroupBox):
            for control in group.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
                if control.isHidden():
                    continue
                self.assertGreater(control.width(), 0, control.objectName())
                self.assertGreaterEqual(control.x(), 0, control.objectName())
                self.assertLessEqual(control.geometry().right(), group.width(), control.objectName())

    def test_compact_window_keeps_actions_and_scrolls_only_when_needed(self):
        self.prepare()
        self.resize(480, 560)
        self.assert_footer_visible()
        self.assert_no_horizontal_overflow()
        for field in (self.dialog.txtX, self.dialog.txtY):
            self.assertGreaterEqual(field.width() - 6, field.fontMetrics().horizontalAdvance(field.text()))
        scroll = self.scroll()
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        compact_range = scroll.verticalScrollBar().maximum()
        scroll.ensureWidgetVisible(self.dialog.txtCorrectedP0)
        self.flush()
        position = self.dialog.txtCorrectedP0.mapTo(scroll.viewport(), QPoint())
        self.assertTrue(scroll.viewport().rect().intersects(QRect(position, self.dialog.txtCorrectedP0.size())))

        self.resize(800, 800)
        self.assert_footer_visible()
        self.assert_no_horizontal_overflow()
        self.assertLess(scroll.verticalScrollBar().maximum(), compact_range)
        self.assertEqual(scroll.verticalScrollBar().maximum(), 0)

    def test_native_integration_can_resize_on_all_eight_zones_at_each_font(self):
        from caumax_consulta.native_dialog_resize import make_native_dialog_resizable
        for points in (9, 12, 16):
            with self.subTest(font_size=points):
                dialog = native_fixture()
                dialog.setFont(QFont('DejaVu Sans', points))
                dialog.show()
                self.flush()
                make_native_dialog_resizable(dialog)
                self.flush()
                controller = dialog._hidrocaumax_native_rational_layout
                try:
                    compact = dialog.size()
                    self.assertGreater(dialog.maximumWidth(), compact.width())
                    self.assertGreater(dialog.maximumHeight(), compact.height())
                    self.assertEqual(len(controller.edges.handles), 8)
                    self.assertIsNotNone(controller._scroll)
                    self.assertIsNone(getattr(dialog, '_hidrocaumax_rational_layout', None))
                    enlarged = compact + QSize(90, 60)
                    dialog.resize(enlarged)
                    self.flush()
                    make_native_dialog_resizable(dialog)
                    self.flush()
                    self.assertEqual(dialog.size(), enlarged)
                    for name in ('btnReport', 'btnCalculate', 'btnClose'):
                        button = getattr(dialog, name)
                        self.assertTrue(dialog.rect().contains(
                            QRect(button.mapTo(dialog, QPoint()), button.size())))
                finally:
                    controller.dispose()
                    dialog.close()
                    sip.delete(dialog)

    def test_initial_fit_never_overrides_a_later_manual_size(self):
        controller = self.prepare()
        controller.fit_initial_size()
        self.flush()
        self.resize(480, 560)
        controller.fit_initial_size()
        self.flush()
        self.assertEqual(self.dialog.size(), QSize(480, 560))
        self.assert_footer_visible()

    def test_resizing_preserves_native_objects_values_fonts_and_connections(self):
        names = ('txtX', 'txtY', 'txtArea', 'txtP0Corrector', 'txtResultFlow')
        snapshot = {name: (getattr(self.dialog, name), getattr(self.dialog, name).text(),
                           getattr(self.dialog, name).font().toString()) for name in names}
        calculator, outline = self.dialog.basinCalc, self.dialog.rubberBand
        writes, calls = [], []
        self.dialog.txtArea.textChanged.connect(writes.append)
        self.dialog.btnCalculate.clicked.connect(lambda: calls.append(self.dialog.txtArea.text()))
        self.prepare()
        for size in ((480, 560), (800, 800), (480, 560)):
            self.resize(*size)
        for name, (original, value, font) in snapshot.items():
            current = getattr(self.dialog, name)
            self.assertIs(current, original)
            self.assertEqual(current.text(), value)
            self.assertEqual(current.font().toString(), font)
            self.assertGreaterEqual(current.height(), current.fontMetrics().height())
        self.assertEqual(writes, [])
        self.assertIs(self.dialog.basinCalc, calculator)
        self.assertIs(self.dialog.rubberBand, outline)
        QTest.mouseClick(self.dialog.btnCalculate, Qt.LeftButton)
        self.assertEqual(calls, ['18.500'])

    def test_decimal_overlay_follows_resized_original_without_changing_numbers(self):
        self.presentation = RationalDecimalPresentation(self.dialog)
        self.prepare()
        native = self.dialog.txtArea
        editor = native.findChild(QLineEdit, 'hidrocaumax_decimal_txtArea')
        for size in ((480, 560), (800, 800)):
            self.resize(*size)
            self.assertEqual(editor.text(), '18,50')
            self.assertEqual(native.text(), '18.500')
            self.assertIs(editor.parentWidget(), native)
            self.assertTrue(native.rect().contains(editor.geometry()))
        editor.setText('19,25')
        self.assertEqual(native.text(), '19.25')
        self.assertEqual(float(native.text()), 19.25)

    def test_late_gea_strip_reflows_without_hiding_actions(self):
        self.prepare()
        container = QWidget(self.dialog)
        container.setObjectName('HidroCAUMAXRationalLayersPanel')
        outer = QVBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(container)
        frame.setObjectName('HidroCAUMAXRationalActionFrame')
        rows = QGridLayout(frame)
        rows.setContentsMargins(5, 3, 5, 3)
        rows.setHorizontalSpacing(6)
        logo = QLabel(frame)
        logo.setObjectName('HidroCAUMAXSharedGEALogo')
        pixmap = QPixmap(68, 34)
        pixmap.fill(Qt.blue)
        logo.setPixmap(pixmap)
        logo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        rows.addWidget(logo, 0, 0)
        actions = QHBoxLayout()
        actions.setObjectName('HidroCAUMAXPrimaryActions')
        buttons = []
        for text in ('IC-5.2 Análisis Cuenca', 'Guardar Cierre', 'Guardar Divisoria'):
            button = QPushButton(text, frame)
            button.setFixedHeight(28)
            actions.addWidget(button)
            buttons.append(button)
        actions.addStretch()
        rows.addLayout(actions, 0, 1)
        outer.addWidget(frame)
        self.dialog.layout().addWidget(container)
        container.show()
        self.flush()

        for size in ((480, 560), (800, 800), (480, 560)):
            self.resize(*size)
            self.assert_footer_visible()
            for index, button in enumerate(buttons):
                self.assertEqual(actions.indexOf(button), index)
                self.assertTrue(button.isVisible())
                in_dialog = QRect(button.mapTo(self.dialog, QPoint()), button.size())
                self.assertTrue(self.dialog.rect().contains(in_dialog), (button.text(), in_dialog))
                self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()))
            self.assert_no_horizontal_overflow()

    def test_repeated_activation_and_disposal_restore_native_layout(self):
        root, footer = self.dialog.layout(), self.dialog.horizontalLayout_2
        original_items = [root.itemAt(i).widget() or root.itemAt(i).layout() for i in range(root.count())]
        original_title = self.dialog.groupBox_2.title()
        original_parents = {getattr(self.dialog, field): getattr(self.dialog, field).parentWidget()
                            for _, _, field, _ in VARIABLES}
        controller = self.prepare()
        self.assertIs(make_rational_dialog_responsive(self.dialog), controller)
        self.assertIs(self.dialog.layout(), root)
        self.assertIs(self.dialog.horizontalLayout_2, footer)
        self.scroll()
        self.resize(480, 560)

        controller.dispose()
        self.controller = None
        self.flush()
        self.assertEqual(self.dialog.groupBox_2.title(), original_title)
        self.assertEqual([root.itemAt(i).widget() or root.itemAt(i).layout()
                          for i in range(root.count())], original_items)
        for field, parent in original_parents.items():
            self.assertIs(field.parentWidget(), parent)
        self.assertEqual(self.dialog.findChildren(QScrollArea), [])
        second = self.prepare()
        self.assertIsNot(second, controller)
        self.resize(480, 560)
        self.assert_footer_visible()

    def test_long_corrector_labels_fit_their_wrapped_height_with_larger_font(self):
        self.dialog.setFont(QFont('DejaVu Sans', 12))
        self.dialog.label_20.setText('Coeficiente corrector de P0 (-valor medio-)')
        labels = (self.dialog.label_20, self.dialog.label_11)
        original_minima = [label.minimumHeight() for label in labels]
        controller = self.prepare()
        for width in (480, 800, 480):
            self.resize(width, 800)
            for label in labels:
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()), label.text())
            self.assert_no_horizontal_overflow()
        controller.dispose()
        self.controller = None
        self.assertEqual([label.minimumHeight() for label in labels], original_minima)

    def test_unmodified_external_caumax_ui_when_available(self):
        source = os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE', '')
        path = Path(source) / 'rationalmethoddialog.ui'
        if not source or not path.is_file():
            self.skipTest('Set HIDROCAUMAX_CAUMAX_SOURCE to test the original CAUMAX .ui')
        self.dialog.close()
        sip.delete(self.dialog)
        self.dialog = RationalMethodDialog()
        uic.loadUi(str(path), self.dialog)
        self.dialog.show()
        self.flush()
        self.prepare()
        for size in ((480, 560), (800, 800)):
            self.resize(*size)
            self.assert_footer_visible()
            self.assert_no_horizontal_overflow()


if __name__ == '__main__':
    unittest.main()
