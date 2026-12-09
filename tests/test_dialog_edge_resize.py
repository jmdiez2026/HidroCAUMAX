"""Exercise actual mouse events for every dialog edge and corner."""

import unittest
from unittest.mock import Mock

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QDialog, QPushButton, QVBoxLayout, QWidget
from qgis.core import QgsApplication

from caumax_consulta.dialog_edge_resize import install_dialog_edge_resize


class DialogEdgeResizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.dialog = QDialog()
        self.dialog.setWindowTitle('Método racional')
        layout = QVBoxLayout(self.dialog)
        layout.setContentsMargins(6, 6, 6, 6)
        self.button = QPushButton('Calcular', self.dialog)
        layout.addWidget(self.button)
        layout.addStretch()
        self.dialog.setMinimumSize(250, 180)
        self.dialog.setMaximumSize(850, 700)
        self.dialog.setGeometry(300, 240, 500, 400)
        self.dialog.show()
        self.app.processEvents()
        self.original_flags = self.dialog.windowFlags()
        self.adapter = install_dialog_edge_resize(self.dialog)
        self.adapter._start_system_resize = Mock(return_value=False)
        self.app.processEvents()

    def tearDown(self):
        if not sip.isdeleted(self.dialog):
            self.adapter.dispose()
            self.dialog.close()
            sip.delete(self.dialog)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def send(self, handle, kind, global_point, *, flush=True):
        local = handle.mapFromGlobal(global_point)
        button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
        buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
        event = QMouseEvent(kind, QPointF(local), QPointF(global_point),
                            button, buttons, Qt.NoModifier)
        QApplication.sendEvent(handle, event)
        if flush:
            self.app.processEvents()

    def drag(self, name, delta):
        handle = self.adapter.handles[name]
        origin = handle.mapToGlobal(handle.rect().center())
        self.send(handle, QEvent.MouseButtonPress, origin)
        self.send(handle, QEvent.MouseMove, origin + delta)
        self.send(handle, QEvent.MouseButtonRelease, origin + delta)

    def test_dragging_each_side_and_corner_keeps_the_opposite_edge(self):
        directions = {
            'Left': QPoint(-45, 0), 'Right': QPoint(45, 0),
            'Top': QPoint(0, -35), 'Bottom': QPoint(0, 35),
            'TopLeft': QPoint(-45, -35), 'TopRight': QPoint(45, -35),
            'BottomLeft': QPoint(-45, 35), 'BottomRight': QPoint(45, 35),
        }
        for name, delta in directions.items():
            with self.subTest(target=name):
                self.dialog.setGeometry(300, 240, 500, 400)
                self.app.processEvents()
                original = self.dialog.geometry()
                self.drag(name, delta)
                expected = QRect(original)
                if 'Left' in name:
                    expected.setLeft(original.left() - 45)
                if 'Right' in name:
                    expected.setRight(original.right() + 45)
                if 'Top' in name:
                    expected.setTop(original.top() - 35)
                if 'Bottom' in name:
                    expected.setBottom(original.bottom() + 35)
                self.assertEqual(self.dialog.geometry(), expected)
                self.assertIsNone(self.adapter.handles[name]._drag)
                self.assertIsNone(QWidget.mouseGrabber())
        self.assertEqual(self.dialog.windowFlags(), self.original_flags)
        self.assertEqual(self.dialog.windowTitle(), 'Método racional')

    def test_shrinking_and_growing_respect_limits_and_fixed_opposite_corner(self):
        original = self.dialog.geometry()
        self.drag('TopLeft', QPoint(1000, 1000))
        small = self.dialog.geometry()
        self.assertEqual(small.size(), QSize(250, 180))
        self.assertEqual(small.bottomRight(), original.bottomRight())
        self.drag('TopLeft', QPoint(-2000, -2000))
        large = self.dialog.geometry()
        self.assertEqual(large.size(), QSize(850, 700))
        self.assertEqual(large.bottomRight(), original.bottomRight())
        self.drag('BottomRight', QPoint(-2000, -2000))
        self.assertEqual(self.dialog.size(), QSize(250, 180))
        self.assertEqual(self.dialog.geometry().topLeft(), large.topLeft())

    def test_native_resize_is_used_when_available(self):
        self.adapter._start_system_resize.return_value = True
        original = self.dialog.geometry()
        self.drag('BottomRight', QPoint(60, 40))
        self.adapter._start_system_resize.assert_called_once_with(Qt.RightEdge | Qt.BottomEdge)
        self.assertEqual(self.dialog.geometry(), original)
        self.assertIsNone(QWidget.mouseGrabber())

    def reflow_minimum(self):
        class ReflowMinimum(QObject):
            def __init__(self, dialog):
                super().__init__(dialog)
                self.dialog = dialog
                self.timer = QTimer(self)
                self.timer.setSingleShot(True)
                self.timer.timeout.connect(self.apply)
                dialog.installEventFilter(self)

            def apply(self):
                self.dialog.setMinimumHeight(270 if self.dialog.width() < 400 else 180)

            def eventFilter(self, watched, event):
                if event.type() == QEvent.Resize:
                    self.timer.start(0)
                return False

        return ReflowMinimum(self.dialog)

    def test_quick_top_left_release_keeps_corner_when_reflow_raises_minimum(self):
        reflow = self.reflow_minimum()
        before = self.dialog.geometry()
        handle = self.adapter.handles['TopLeft']
        origin = handle.mapToGlobal(handle.rect().center())
        self.send(handle, QEvent.MouseButtonPress, origin)
        self.send(handle, QEvent.MouseButtonRelease, origin + QPoint(200, 350))
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(self.dialog.size(), QSize(300, 270))
        self.assertEqual(self.dialog.geometry().bottomRight(), before.bottomRight())
        self.assertIsNone(handle._pending_anchor)
        self.assertFalse(reflow.timer.isActive())

    def test_pending_anchor_does_not_override_a_later_move_resize_or_drag(self):
        reflow = self.reflow_minimum()
        self.adapter.layout_updated()
        for action in ('move', 'resize', 'drag'):
            with self.subTest(action=action):
                self.dialog.setMinimumHeight(180)
                self.dialog.setGeometry(300, 240, 500, 400)
                self.app.processEvents()
                handle = self.adapter.handles['TopLeft']
                origin = handle.mapToGlobal(handle.rect().center())
                self.send(handle, QEvent.MouseButtonPress, origin)
                self.send(handle, QEvent.MouseButtonRelease, origin + QPoint(200, 350), flush=False)
                if action == 'move':
                    self.dialog.setGeometry(150, 100, 300, 300)
                elif action == 'resize':
                    self.dialog.resize(300, 350)
                else:
                    other = self.adapter.handles['BottomRight']
                    point = other.mapToGlobal(other.rect().center())
                    self.send(other, QEvent.MouseButtonPress, point, flush=False)
                    self.send(other, QEvent.MouseButtonRelease, point + QPoint(50, 150), flush=False)
                wanted = self.dialog.geometry()
                for _ in range(3):
                    self.app.processEvents()
                self.adapter.layout_updated()
                self.assertEqual(self.dialog.geometry(), wanted)
                self.assertIsNone(handle._pending_anchor)
        self.assertFalse(reflow.timer.isActive())

    def test_explicit_reflow_notification_handles_multiple_queued_layout_passes(self):
        self.adapter.layout_updated()
        before = self.dialog.geometry()
        handle = self.adapter.handles['TopLeft']
        origin = handle.mapToGlobal(handle.rect().center())
        self.send(handle, QEvent.MouseButtonPress, origin)
        self.send(handle, QEvent.MouseButtonRelease, origin + QPoint(200, 350))
        # A responsive controller can queue its work behind descendant layout
        # events. The anchor must not be consumed by an earlier zero timer.
        self.app.processEvents()
        self.assertIsNotNone(handle._pending_anchor)
        self.dialog.setMinimumHeight(270)
        self.adapter.layout_updated()
        self.app.processEvents()
        self.assertEqual(self.dialog.size(), QSize(300, 270))
        self.assertEqual(self.dialog.geometry().bottomRight(), before.bottomRight())
        self.assertIsNone(handle._pending_anchor)

    def test_targets_follow_size_and_do_not_cover_content_or_take_focus(self):
        clicked = Mock()
        self.button.clicked.connect(clicked)
        self.dialog.resize(630, 460)
        self.app.processEvents()
        for name, handle in self.adapter.handles.items():
            self.assertTrue(self.dialog.rect().contains(handle.geometry()), name)
            self.assertFalse(handle.geometry().intersects(self.button.geometry()), name)
            self.assertEqual(handle.focusPolicy(), Qt.NoFocus)
        self.assertEqual(self.adapter.handles['Right'].geometry().right(), self.dialog.width() - 1)
        self.assertEqual(self.adapter.handles['Bottom'].geometry().bottom(), self.dialog.height() - 1)
        self.assertEqual(self.adapter.handles['Left'].cursor().shape(), Qt.SizeHorCursor)
        self.assertEqual(self.adapter.handles['Top'].cursor().shape(), Qt.SizeVerCursor)
        self.assertEqual(self.adapter.handles['TopLeft'].cursor().shape(), Qt.SizeFDiagCursor)
        self.assertEqual(self.adapter.handles['TopRight'].cursor().shape(), Qt.SizeBDiagCursor)
        QTest.mouseClick(self.button, Qt.LeftButton)
        clicked.assert_called_once()

    def test_hide_cancels_active_drag_and_maximize_hides_targets(self):
        handle = self.adapter.handles['Left']
        origin = handle.mapToGlobal(handle.rect().center())
        self.send(handle, QEvent.MouseButtonPress, origin)
        self.assertIsNotNone(handle._drag)
        self.dialog.hide()
        self.app.processEvents()
        self.assertIsNone(handle._drag)
        self.assertIsNone(QWidget.mouseGrabber())
        self.dialog.showMaximized()
        self.app.processEvents()
        self.assertTrue(all(not handle.isVisible() for handle in self.adapter.handles.values()))
        self.dialog.showNormal()
        self.app.processEvents()
        self.assertTrue(all(handle.isVisible() for handle in self.adapter.handles.values()))

    def test_installation_is_idempotent_and_dispose_removes_all_targets(self):
        self.assertIs(install_dialog_edge_resize(self.dialog), self.adapter)
        self.assertEqual(len([w for w in self.dialog.findChildren(QWidget)
                              if w.objectName().startswith('HidroCAUMAXResize')]), 8)
        handles = list(self.adapter.handles.values())
        self.adapter.dispose()
        self.adapter.dispose()
        self.assertEqual(self.adapter.handles, {})
        self.assertFalse(any(w.objectName().startswith('HidroCAUMAXResize')
                             for w in self.dialog.findChildren(QWidget)))
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertTrue(all(sip.isdeleted(handle) for handle in handles))
        self.adapter = install_dialog_edge_resize(self.dialog)
        self.assertEqual(len(self.adapter.handles), 8)

    def test_corner_only_mode_keeps_the_four_diagonal_targets(self):
        old = self.adapter
        self.adapter = install_dialog_edge_resize(self.dialog, corners_only=True)
        self.assertTrue(old._disposed)
        self.assertEqual(set(self.adapter.handles),
                         {'TopLeft', 'TopRight', 'BottomLeft', 'BottomRight'})
        self.assertIs(install_dialog_edge_resize(self.dialog, corners_only=True), self.adapter)
        self.adapter._start_system_resize = Mock(return_value=False)
        original = self.dialog.size()
        self.drag('BottomRight', QPoint(60, 40))
        self.assertEqual(self.dialog.size(), original + QSize(60, 40))

    def test_destroyed_dialog_also_destroys_adapter_and_targets(self):
        handles = list(self.adapter.handles.values())
        sip.delete(self.dialog)
        self.assertTrue(sip.isdeleted(self.adapter))
        self.assertTrue(all(sip.isdeleted(handle) for handle in handles))


if __name__ == '__main__':
    unittest.main()
