"""Verify that native CAUMAX dialogs retain their contents when unlocked."""

import unittest

from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QIcon, QPixmap
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QPushButton, QVBoxLayout,
)
from qgis.core import QgsApplication

from caumax_consulta.native_dialog_resize import NativeDialogResize, make_native_dialog_resizable


class NativeDialogResizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def make_dialog(self, flags=Qt.Dialog, dialog_class=QDialog):
        dialog = dialog_class(None, flags)
        dialog.setWindowTitle('Consulta CAUMAX')
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        layout = QVBoxLayout(dialog)
        fields = QFormLayout()
        coordinate = QLineEdit('500123,45')
        method = QComboBox()
        method.addItems(('Automático', 'Manual'))
        method.setCurrentIndex(1)
        fields.addRow('Coordenada', coordinate)
        fields.addRow('Método de cálculo', method)
        layout.addLayout(fields)
        layout.addWidget(QLabel('Caudal de referencia'))
        layout.addStretch()
        footer = QHBoxLayout()
        footer.addStretch()
        run = QPushButton('Calcular caudal')
        footer.addWidget(run)
        layout.addLayout(footer)
        return dialog, coordinate, method, run

    def test_fixed_native_bounds_are_released_without_changing_client_size(self):
        flags = (Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint |
                 Qt.WindowStaysOnTopHint | Qt.MSWindowsFixedSizeDialogHint)
        dialog, coordinate, method, run = self.make_dialog(flags)
        dialog.setModal(True)
        dialog.setFixedSize(dialog.minimumSizeHint() + QSize(180, 125))
        dialog.show()
        self.app.processEvents()
        original = dialog.size()
        original_coordinate_width = coordinate.width()
        handler = []
        run.clicked.connect(lambda: handler.append((coordinate.text(), method.currentIndex())))

        make_native_dialog_resizable(dialog)
        self.app.processEvents()

        self.assertEqual(dialog.size(), original)
        self.assertTrue(dialog.isVisible())
        self.assertTrue(dialog.isModal())
        self.assertEqual(dialog.windowTitle(), 'Consulta CAUMAX')
        self.assertFalse(dialog.windowFlags() & Qt.MSWindowsFixedSizeDialogHint)
        self.assertTrue(dialog.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertTrue(dialog.windowFlags() & Qt.WindowCloseButtonHint)
        grown = original + QSize(160, 90)
        self.assertGreaterEqual(dialog.maximumWidth(), grown.width())
        self.assertGreaterEqual(dialog.maximumHeight(), grown.height())

        dialog.resize(grown)
        self.app.processEvents()
        self.assertEqual(dialog.size(), grown)
        self.assertGreater(coordinate.width(), original_coordinate_width)
        content_minimum = dialog.minimumSizeHint()
        reduced = QSize(content_minimum.width() + 10, content_minimum.height() + 10)
        self.assertLess(reduced.width(), original.width())
        self.assertLess(reduced.height(), original.height())
        dialog.resize(reduced)
        self.app.processEvents()
        self.assertEqual(dialog.size(), reduced)

        make_native_dialog_resizable(dialog)
        self.app.processEvents()
        self.assertEqual(dialog.size(), reduced)
        QTest.mouseClick(run, Qt.LeftButton)
        self.assertEqual(handler, [('500123,45', 1)])

    def test_fixed_layout_becomes_responsive(self):
        dialog, coordinate, method, _ = self.make_dialog()
        layout = dialog.layout()
        layout.setSizeConstraint(QLayout.SetFixedSize)
        dialog.show()
        self.app.processEvents()

        make_native_dialog_resizable(dialog)
        self.app.processEvents()
        self.assertEqual(layout.sizeConstraint(), QLayout.SetDefaultConstraint)
        minimum = dialog.minimumSizeHint()
        first = minimum + QSize(140, 70)
        second = minimum + QSize(25, 30)
        dialog.resize(first)
        self.app.processEvents()
        self.assertEqual(dialog.size(), first)
        field_at_first = coordinate.width()
        dialog.resize(second)
        self.app.processEvents()
        self.assertEqual(dialog.size(), second)
        self.assertLess(coordinate.width(), field_at_first)
        self.assertEqual(method.currentText(), 'Manual')

        dialog.resize(QSize(1, 1))
        self.app.processEvents()
        self.assertGreaterEqual(dialog.width(), minimum.width())
        self.assertGreaterEqual(dialog.height(), minimum.height())

    def test_tall_button_becomes_compact_and_retains_label_and_icon(self):
        dialog, coordinate, method, run = self.make_dialog()
        picture = QPixmap(24, 24)
        picture.fill(Qt.darkBlue)
        run.setIcon(QIcon(picture))
        run.setIconSize(QSize(24, 24))
        run.setFixedHeight(74)
        dialog.setFixedSize(dialog.minimumSizeHint() + QSize(110, 125))
        dialog.show()
        self.app.processEvents()
        original_height = run.height()
        original_size = dialog.size()
        icon_key = run.icon().cacheKey()

        make_native_dialog_resizable(dialog)
        self.app.processEvents()

        self.assertLess(run.height(), original_height)
        self.assertGreater(run.height(), max(run.fontMetrics().height(), run.iconSize().height()))
        # Text and icon share a row. Its combined intrinsic width must fit.
        self.assertGreaterEqual(run.width(),
                                run.fontMetrics().horizontalAdvance(run.text()) + run.iconSize().width())
        self.assertEqual(run.text(), 'Calcular caudal')
        self.assertEqual(run.icon().cacheKey(), icon_key)
        self.assertEqual(run.iconSize(), QSize(24, 24))
        self.assertEqual(dialog.size(), original_size)
        self.assertEqual(coordinate.text(), '500123,45')
        self.assertEqual(method.currentIndex(), 1)

    def test_native_consultation_and_rational_can_minimize_without_losing_inputs(self):
        for module, name in (
                ('maxflowdialog', 'MaxFlowDialog'),
                ('interpolatedmaxflowdialog', 'InterpolatedMaxFlowDialog'),
                ('rationalmethoddialog', 'RationalMethodDialog'),
                ('layers', 'LayersDialog')):
            with self.subTest(dialog=name):
                cls = type(name, (QDialog,), {'__module__': 'caumax.' + module})
                flags = Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint
                dialog, coordinate, method, button = self.make_dialog(flags, cls)
                dialog.show()
                self.app.processEvents()
                make_native_dialog_resizable(dialog)
                self.app.processEvents()
                self.assertTrue(dialog.windowFlags() & Qt.WindowMinimizeButtonHint)
                self.assertTrue(dialog.windowFlags() & Qt.WindowCloseButtonHint)
                dialog.showMinimized()
                self.app.processEvents()
                self.assertTrue(dialog.isMinimized())
                dialog.showNormal()
                self.app.processEvents()
                self.assertFalse(dialog.isMinimized())
                self.assertEqual(coordinate.text(), '500123,45')
                self.assertEqual(method.currentIndex(), 1)
                self.assertTrue(dialog.isVisible())
                dialog.close()

    def test_filter_changes_only_native_dialogs_already_open_or_shown_while_started(self):
        native_maxflow = type('MaxFlowDialog', (QDialog,), {'__module__': 'caumax.maxflowdialog'})
        native_rational = type('RationalMethodDialog', (QDialog,),
                               {'__module__': 'caumax.rationalmethoddialog'})
        foreign = type('RationalMethodDialog', (QDialog,),
                       {'__module__': 'otro_complemento.rationalmethoddialog'})
        flags = Qt.Dialog | Qt.MSWindowsFixedSizeDialogHint
        max_flow, _, _, max_flow_button = self.make_dialog(flags, native_maxflow)
        rational, *_ = self.make_dialog(flags, native_rational)
        unrelated, *_ = self.make_dialog(flags, foreign)
        max_flow_button.setFixedHeight(max_flow_button.sizeHint().height() + 30)
        original_limits = max_flow_button.minimumHeight(), max_flow_button.maximumHeight()
        for dialog in (max_flow, rational, unrelated):
            dialog.setFixedSize(dialog.minimumSizeHint() + QSize(120, 100))
        max_flow.show()
        unrelated.show()
        self.app.processEvents()
        self.assertEqual(max_flow.minimumSize(), max_flow.maximumSize())

        service = NativeDialogResize()
        self.addCleanup(service.stop)
        service.start()
        service.start()
        rational.show()
        self.app.processEvents()
        for dialog in (max_flow,):
            self.assertTrue(dialog.isVisible())
            self.assertFalse(dialog.windowFlags() & Qt.MSWindowsFixedSizeDialogHint)
            self.assertGreater(dialog.maximumWidth(), dialog.minimumWidth())
            self.assertGreater(dialog.maximumHeight(), dialog.minimumHeight())
        self.assertTrue(rational.isVisible())
        self.assertGreater(rational.maximumWidth(), rational.minimumWidth())
        self.assertGreater(rational.maximumHeight(), rational.minimumHeight())
        self.assertTrue(rational.windowFlags() & Qt.MSWindowsFixedSizeDialogHint)
        self.assertEqual(set(rational._hidrocaumax_edge_resize.handles), {
            'Left', 'Right', 'Top', 'Bottom',
            'TopLeft', 'TopRight', 'BottomLeft', 'BottomRight',
        })
        self.assertEqual(unrelated.windowTitle(), rational.windowTitle())
        self.assertEqual(unrelated.minimumSize(), unrelated.maximumSize())
        self.assertTrue(unrelated.windowFlags() & Qt.MSWindowsFixedSizeDialogHint)
        self.assertLess(max_flow_button.height(), original_limits[0])

        service.stop()
        self.assertEqual((max_flow_button.minimumHeight(), max_flow_button.maximumHeight()),
                         original_limits)
        later, *_ = self.make_dialog(flags, native_rational)
        later.setFixedSize(later.minimumSizeHint() + QSize(120, 100))
        later.show()
        self.app.processEvents()
        self.assertEqual(later.minimumSize(), later.maximumSize())
        self.assertTrue(later.windowFlags() & Qt.MSWindowsFixedSizeDialogHint)
