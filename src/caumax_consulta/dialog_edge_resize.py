"""Mouse resize targets inside a dialog's reserved outer margin.

Keep the native frame and let the window system perform the drag where it is
supported. The geometry fallback also works on Qt platforms without native
interactive resizing. The caller owns the dialog's minimum size and reserves
``margin`` pixels around its contents; this adapter never changes the controls.
"""

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from qgis.PyQt.QtWidgets import QWidget


_OWNER_ATTRIBUTE = '_hidrocaumax_edge_resize'
_TARGETS = (
    ('Left', Qt.LeftEdge, Qt.SizeHorCursor),
    ('Right', Qt.RightEdge, Qt.SizeHorCursor),
    ('Top', Qt.TopEdge, Qt.SizeVerCursor),
    ('Bottom', Qt.BottomEdge, Qt.SizeVerCursor),
    ('TopLeft', Qt.TopEdge | Qt.LeftEdge, Qt.SizeFDiagCursor),
    ('TopRight', Qt.TopEdge | Qt.RightEdge, Qt.SizeBDiagCursor),
    ('BottomLeft', Qt.BottomEdge | Qt.LeftEdge, Qt.SizeBDiagCursor),
    ('BottomRight', Qt.BottomEdge | Qt.RightEdge, Qt.SizeFDiagCursor),
)


class _EdgeHandle(QWidget):
    def __init__(self, owner, name, edges, cursor):
        super().__init__(owner.dialog)
        self.owner = owner
        self.edges = Qt.Edges(edges)
        self._drag = None
        self._pending_anchor = None
        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.timeout.connect(self._settle_anchor)
        self.setObjectName('HidroCAUMAXResize' + name)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(cursor)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setStyleSheet('background: transparent; border: 0px;')

    def mousePressEvent(self, event):
        if (event.button() != Qt.LeftButton or self.owner._disposed
                or self.owner.dialog.isMaximized()
                or self.owner.dialog.isFullScreen()):
            event.ignore()
            return
        self.owner._cancel_pending_anchors()
        if not self.owner._start_system_resize(self.edges):
            layout = self.owner.dialog.layout()
            if layout is not None:
                layout.activate()
            self._drag = (QPoint(event.globalPos()), QRect(self.owner.dialog.geometry()))
            self.grabMouse()
        event.accept()

    def _resize_to(self, point):
        if self._drag is None or self.owner._disposed:
            return
        origin, geometry = self._drag
        delta = point - origin
        dialog = self.owner.dialog
        minimum, maximum = dialog.minimumSize(), dialog.maximumSize()
        x, y, width, height = geometry.getRect()
        if self.edges & (Qt.LeftEdge | Qt.RightEdge):
            proposed = width + (-delta.x() if self.edges & Qt.LeftEdge else delta.x())
            width = max(max(1, minimum.width()), min(maximum.width(), proposed))
            if self.edges & Qt.LeftEdge:
                x = geometry.x() + geometry.width() - width
        if self.edges & (Qt.TopEdge | Qt.BottomEdge):
            proposed = height + (-delta.y() if self.edges & Qt.TopEdge else delta.y())
            height = max(max(1, minimum.height()), min(maximum.height(), proposed))
            if self.edges & Qt.TopEdge:
                y = geometry.y() + geometry.height() - height
        dialog.setGeometry(x, y, width, height)

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            if event.buttons() & Qt.LeftButton:
                self._resize_to(event.globalPos())
            else:
                self.cancel_drag()
            event.accept()
        else:
            event.ignore()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            drag = self._drag
            self._resize_to(event.globalPos())
            requested = QRect(self.owner.dialog.geometry())
            self.cancel_drag()
            if drag is not None and self.edges & (Qt.LeftEdge | Qt.TopEdge):
                # Responsive contents may raise the minimum in their queued
                # layout pass. Re-anchor once after that pass, including a
                # fast release without a preceding mouse-move event.
                self._pending_anchor = (drag[1], requested)
                if not self.owner._layout_notifications:
                    self._settle_timer.start(0)
            event.accept()
        else:
            event.ignore()

    def cancel_drag(self):
        self._drag = None
        self.cancel_pending_anchor()
        if QWidget.mouseGrabber() is self:
            self.releaseMouse()

    def cancel_pending_anchor(self):
        self._pending_anchor = None
        self._settle_timer.stop()

    def _settle_anchor(self):
        pending, self._pending_anchor = self._pending_anchor, None
        if pending is None or self.owner._disposed:
            return
        original, requested = pending
        dialog = self.owner.dialog
        current = dialog.geometry()
        expected = requested.size().expandedTo(dialog.minimumSize()).boundedTo(dialog.maximumSize())
        # A later move, resize or drag belongs to the user. Only compensate
        # Qt's minimum-size expansion at the unchanged requested position.
        if current.topLeft() != requested.topLeft() or current.size() != expected:
            return
        x = original.x() + original.width() - current.width() if self.edges & Qt.LeftEdge else current.x()
        y = original.y() + original.height() - current.height() if self.edges & Qt.TopEdge else current.y()
        if current.topLeft() != QPoint(x, y):
            dialog.setGeometry(x, y, current.width(), current.height())

    def event(self, event):
        if event.type() in (QEvent.Hide, QEvent.UngrabMouse):
            self.cancel_drag()
        return super().event(event)


class DialogEdgeResize(QObject):
    """Transparent edge/corner targets; call ``dispose`` when detaching."""

    def __init__(self, dialog, margin=6, *, corners_only=False):
        super().__init__(dialog)
        self.dialog = dialog
        self.margin = max(2, int(margin))
        self.corners_only = bool(corners_only)
        self._disposed = False
        self._layout_notifications = False
        self.handles = {
            name: _EdgeHandle(self, name, edges, cursor)
            for name, edges, cursor in _TARGETS
            if not self.corners_only or name in ('TopLeft', 'TopRight', 'BottomLeft', 'BottomRight')
        }
        dialog.installEventFilter(self)
        self._layout_handles()

    def _start_system_resize(self, edges):
        if self.dialog.windowFlags() & Qt.MSWindowsFixedSizeDialogHint:
            # Keep the original frame; custom corner handles can still resize
            # a native fixed-frame dialog through the geometry fallback.
            return False
        window = self.dialog.windowHandle()
        start = getattr(window, 'startSystemResize', None)
        if start is None:
            return False
        try:
            return bool(start(edges))
        except (AttributeError, RuntimeError, TypeError):
            return False

    def _layout_handles(self):
        if self._disposed:
            return
        width, height = self.dialog.width(), self.dialog.height()
        margin = min(self.margin, width // 2, height // 2)
        rects = {
            'Left': (0, margin, margin, height - 2 * margin),
            'Right': (width - margin, margin, margin, height - 2 * margin),
            'Top': (margin, 0, width - 2 * margin, margin),
            'Bottom': (margin, height - margin, width - 2 * margin, margin),
            'TopLeft': (0, 0, margin, margin),
            'TopRight': (width - margin, 0, margin, margin),
            'BottomLeft': (0, height - margin, margin, margin),
            'BottomRight': (width - margin, height - margin, margin, margin),
        }
        visible = margin > 0 and not (self.dialog.isMaximized() or self.dialog.isFullScreen())
        for name, handle in self.handles.items():
            handle.setGeometry(*rects[name])
            handle.setVisible(visible)
            handle.raise_()

    def eventFilter(self, watched, event):
        if not self._disposed and watched is self.dialog:
            if (event.type() == QEvent.Move or
                    (event.type() == QEvent.Resize and event.spontaneous())):
                self._cancel_pending_anchors()
            if event.type() in (QEvent.Resize, QEvent.Show, QEvent.WindowStateChange,
                                QEvent.LayoutRequest, QEvent.ChildPolished):
                self._layout_handles()
            elif event.type() in (QEvent.Hide, QEvent.WindowDeactivate):
                for handle in self.handles.values():
                    handle.cancel_drag()
        return False

    def _cancel_pending_anchors(self):
        for handle in self.handles.values():
            handle.cancel_pending_anchor()

    def layout_updated(self):
        """Finish a queued responsive reflow with its final minimum size.

        Calling this after each layout pass selects explicit notifications
        instead of the default one-turn fallback. This supports layouts whose
        reflow itself is queued, without guessing how many event turns it needs.
        """
        if self._disposed:
            return
        self._layout_notifications = True
        for handle in self.handles.values():
            handle._settle_anchor()

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        if not sip.isdeleted(self.dialog):
            self.dialog.removeEventFilter(self)
            if getattr(self.dialog, _OWNER_ATTRIBUTE, None) is self:
                setattr(self.dialog, _OWNER_ATTRIBUTE, None)
        for handle in self.handles.values():
            if not sip.isdeleted(handle):
                handle.cancel_drag()
                handle.hide()
                handle.setParent(None)
                handle.deleteLater()
        self.handles.clear()
        if not sip.isdeleted(self):
            self.deleteLater()


def install_dialog_edge_resize(dialog, margin=6, *, corners_only=False):
    """Install once; the surrounding layout must reserve ``margin`` pixels."""
    existing = getattr(dialog, _OWNER_ATTRIBUTE, None)
    if existing is not None and not sip.isdeleted(existing) and not existing._disposed:
        if existing.corners_only == bool(corners_only):
            return existing
        existing.dispose()
    handler = DialogEdgeResize(dialog, margin, corners_only=corners_only)
    setattr(dialog, _OWNER_ATTRIBUTE, handler)
    return handler
