"""Opening CAUMAX tools follows the map, then the user owns the window."""
from types import SimpleNamespace
import unittest

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QMainWindow, QPushButton, QVBoxLayout, QWidget

from caumax_consulta.native_dialog_resize import NativeDialogResize, _visible_frame


class RationalMethodDialog(QDialog):
    __module__ = 'caumax.rationalmethoddialog'


class MaxFlowDialog(QDialog):
    __module__ = 'caumax.maxflowdialog'


class ConsultationPlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)

    def setUp(self):
        main = self.main = QMainWindow()
        main.setAttribute(Qt.WA_ShowWithoutActivating)
        self.addCleanup(main.close)
        main.resize(610, 415)
        work = self.app.primaryScreen().availableGeometry()
        main.move(work.left() + 40, work.top() + 35)
        main.addToolBar('Tools').addAction('Open')
        self.canvas = QWidget(main)
        main.setCentralWidget(self.canvas)
        main.show()
        QTest.qWait(50)
        self.watcher = NativeDialogResize(iface=SimpleNamespace(
            mainWindow=lambda: main, mapCanvas=lambda: self.canvas))
        self.watcher.start()
        self.addCleanup(self.watcher.stop)

    def check_position(self, dialog):
        frame = _visible_frame(dialog)
        self.assertAlmostEqual(frame.right(), _visible_frame(self.main).right(), delta=1)
        self.assertAlmostEqual(frame.top(), self.canvas.mapToGlobal(QPoint()).y(), delta=1)

    def test_initial_and_late_layout_then_user_move(self):
        for kind in (RationalMethodDialog, MaxFlowDialog):
            with self.subTest(kind=kind):
                dialog = kind(self.main)
                dialog.setAttribute(Qt.WA_ShowWithoutActivating)
                QVBoxLayout(dialog).addWidget(QPushButton('Calculate', dialog))
                dialog.resize(325, 210)
                dialog.show()
                QTest.qWait(80)
                self.check_position(dialog)
                dialog.resize(dialog.width() + 25, dialog.height() + 10)
                QTest.qWait(60)
                self.check_position(dialog)
                dialog.move(dialog.pos() + QPoint(-40, 35))
                moved = dialog.pos()
                dialog.resize(dialog.width() + 4, dialog.height())
                QTest.qWait(40)
                self.assertEqual(dialog.pos(), moved)
                dialog.hide()
                dialog.show()
                QTest.qWait(40)
                self.assertEqual(dialog.pos(), moved)
                dialog.reject()
                dialog.show()
                QTest.qWait(60)
                self.check_position(dialog)
                dialog.close()

    def test_tall_window_stays_accessible(self):
        dialog = MaxFlowDialog(self.main)
        dialog.setAttribute(Qt.WA_ShowWithoutActivating)
        screen = self.main.screen().availableGeometry()
        dialog.resize(330, screen.height())
        dialog.show()
        QTest.qWait(70)
        self.check_position(dialog)
        self.assertLessEqual(_visible_frame(dialog).bottom(), screen.bottom() + 1)
        dialog.close()

    def test_analysis_keeps_source_title_visible_and_uses_qgis_right_edge(self):
        from caumax_consulta.basin_dialog import BasinDialog
        for kind in (RationalMethodDialog, MaxFlowDialog):
            with self.subTest(kind=kind):
                source = kind(self.main)
                source.setAttribute(Qt.WA_ShowWithoutActivating)
                source.resize(375, 230)
                source.show()
                QTest.qWait(50)
                source.move(source.pos() + QPoint(-30, 25))
                analysis = QDialog(source)
                analysis.setAttribute(Qt.WA_ShowWithoutActivating)
                analysis._placement_origin = source
                analysis._qgis_window = self.main
                analysis._initial_placement_done = analysis._disposed = False
                analysis.setMinimumHeight(analysis.screen().availableGeometry().height())
                analysis.show()
                QTest.qWait(40)
                BasinDialog._place_beside_map(analysis)
                QTest.qWait(35)
                frame = _visible_frame(analysis)
                self.assertAlmostEqual(frame.right(), _visible_frame(self.main).right(), delta=1)
                self.assertAlmostEqual(frame.top(), source.mapToGlobal(QPoint()).y(), delta=1)
                self.assertAlmostEqual(frame.width(), _visible_frame(source).width(), delta=1)
                self.assertLessEqual(frame.bottom(), analysis.screen().availableGeometry().bottom() + 1)
                analysis.close()
                source.close()
