"""Movable minimized captions for the two Windows dialogs of one basin."""
import ctypes
from ctypes import wintypes

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QStyle, QToolButton


def _work(point):
    screen = QApplication.screenAt(point) or QApplication.primaryScreen()
    return screen.availableGeometry()


def _clamp(point, size, work):
    return QPoint(max(work.left(), min(point.x(), work.right() + 1 - size.width())),
                  max(work.top(), min(point.y(), work.bottom() + 1 - size.height())))


def _above(frame, size):
    """Align the lower edge with the caption. Keep window buttons accessible."""
    work = _work(frame.center())
    x = frame.left() + (frame.width() - size.width()) // 2
    y = frame.top() - size.height()
    if y < work.top():
        if frame.left() - size.width() >= work.left():
            x, y = frame.left() - size.width(), frame.top()
        elif frame.right() + size.width() <= work.right():
            x, y = frame.right() + 1, frame.top()
        elif frame.bottom() + size.height() <= work.bottom():
            y = frame.bottom() + 1
        else:
            x, y = frame.left(), work.top()
    return _clamp(QPoint(x, y), size, work)


def _align_native_icon(target, bar):
    """Keep the Windows icon underneath its owned tool, in actual screen pixels.

    Ownerless analysis windows can have only a taskbar entry, with no icon
    on the desktop. Never move a taskbar entry or touch the restored frame.
    """
    user = ctypes.windll.user32
    handle = wintypes.HWND(int(target.winId()))
    icon, cover = wintypes.RECT(), wintypes.RECT()
    if (not user.IsIconic(handle)
            or not user.GetWindowRect(handle, ctypes.byref(icon))
            or icon.left <= -32000 or icon.top <= -32000
            or not user.GetWindowRect(wintypes.HWND(int(bar.winId())), ctypes.byref(cover))):
        return
    x = (cover.left + cover.right - (icon.right - icon.left)) // 2
    y = cover.bottom - (icon.bottom - icon.top)
    if (x, y) != (icon.left, icon.top) and user.IsIconic(handle):
        # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER
        user.SetWindowPos(handle, None, x, y, 0, 0, 0x0215)


def restore_dialog(dialog):
    """Preserve the maximized state if the user minimized a maximized dialog."""
    if dialog.isMinimized():
        dialog.setWindowState(dialog.windowState() & ~Qt.WindowMinimized)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


class _MinimizedBar(QFrame):
    def __init__(self, target, title, icon):
        super().__init__(target, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setObjectName('HidroCAUMAXMinimizedBar')
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.target = target
        self.manual = None
        self._drag = None
        self.setStyleSheet("""
            QFrame#HidroCAUMAXMinimizedBar {
                background: #f5faf8; border: 1px solid #197249; border-radius: 3px;
            }
            QLabel { color: #15583b; background: transparent; border: none; font-weight: bold; }
            QToolButton { background: transparent; border: none; padding: 0; margin: 0; }
            QToolButton:hover { background: #d8ede3; }
            QToolButton:checked { background: #b8e4cc; }
            QToolButton#HidroCAUMAXMinimizedClose:hover { background: #ffc9c5; }
        """)
        row = QHBoxLayout(self)
        row.setContentsMargins(7, 1, 1, 1)
        row.setSpacing(1)
        label = QLabel(title, self)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(label, 1)
        row.addSpacing(8)
        self.pin = self._button('Pin', icon, 'Fijar posición', row)
        self.pin.setCheckable(True)
        self.pin.toggled.connect(self._lock)
        self._lock(False)
        restore = self._button('Restore', self.style().standardIcon(QStyle.SP_TitleBarNormalButton),
                               'Restaurar', row)
        restore.clicked.connect(self._restore)
        if target.windowFlags() & Qt.WindowMaximizeButtonHint:
            maximize = self._button('Maximize', self.style().standardIcon(QStyle.SP_TitleBarMaxButton),
                                    'Maximizar', row)
            maximize.clicked.connect(target.showMaximized)
        close = self._button('Close', self.style().standardIcon(QStyle.SP_TitleBarCloseButton),
                             'Cerrar', row)
        close.clicked.connect(target.close)
        self.setFixedSize(self.sizeHint().expandedTo(QSize(256, 32)))

    def _button(self, name, icon, text, row):
        button = QToolButton(self)
        button.setObjectName('HidroCAUMAXMinimized' + name)
        button.setFixedSize(30, 28)
        button.setIconSize(QSize(18, 18))
        button.setIcon(icon)
        button.setToolTip(text)
        button.setAccessibleName(text)
        button.setFocusPolicy(Qt.NoFocus)
        button.setCursor(Qt.PointingHandCursor)
        row.addWidget(button)
        return button

    def _lock(self, locked):
        self._drag = None
        if locked:
            self.manual = self.pos()
        # Keep the pin independent of the analysis window's own lifetime flag.
        if self.isVisible():
            position = self.pos()
            self.setWindowFlag(Qt.WindowStaysOnTopHint, locked)
            self.place(position)
        text = 'Desfijar posición' if locked else 'Fijar posición y mantener en primer plano'
        self.pin.setToolTip(text)
        self.pin.setAccessibleName(text)
        self.setCursor(Qt.ArrowCursor if locked else Qt.OpenHandCursor)
        self.setToolTip('Doble clic para restaurar' if locked else
                        'Arrastra para mover · Doble clic para restaurar')

    def _restore(self):
        restore_dialog(self.target)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._restore()
        else:
            super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self.pin.isChecked():
            self._drag = event.globalPos() - self.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.manual = _clamp(event.globalPos() - self._drag, self.size(), _work(event.globalPos()))
            self.place(self.manual)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag is not None:
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def retire(self):
        self.hide()
        self._drag = None
        if not self.pin.isChecked():
            self.manual = None
            self.setCursor(Qt.OpenHandCursor)

    def place(self, point):
        self.move(point)
        if not self.isVisible():
            self.show()
            self.raise_()
        _align_native_icon(self.target, self)


class MinimizedPair(QObject):
    """Follow the other window until dragged. A pin survives restore/minimize."""
    def __init__(self, pin, analysis, source, kind):
        super().__init__(pin)
        self.windows = (analysis, source)
        self.names = ('Análisis de cuenca', 'Método racional' if kind == 'rational' else 'Capas de máximos')
        self.icon = pin.icon()
        self.bars = [None, None]
        self.last_frame = source.frameGeometry()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.sync)
        # Windows can finish placing its own minimized icon after WindowStateChange.
        self.settle = QTimer(self)
        self.settle.setSingleShot(True)
        self.settle.timeout.connect(self.sync)
        for window in self.windows:
            window.installEventFilter(self)
            window.destroyed.connect(self.schedule)
        self.schedule()

    def schedule(self):
        self.timer.start(0)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Show, QEvent.Hide, QEvent.WindowStateChange, QEvent.WinIdChange,
                    QEvent.Move, QEvent.Resize):
            self.schedule()
            if kind in (QEvent.Show, QEvent.WindowStateChange):
                self.settle.start(220)
        return False

    def sync(self):
        active = []
        for i, window in enumerate(self.windows):
            bar = self.bars[i]
            visible = not sip.isdeleted(window) and window.isVisible()
            if not visible or not window.isMinimized():
                if bar is not None and not sip.isdeleted(bar):
                    bar.retire()
                if visible:
                    self.last_frame = window.frameGeometry()
                continue
            if bar is None:
                bar = self.bars[i] = _MinimizedBar(window, self.names[i], self.icon)
                # The native query may outlive this analysis.
                self.destroyed.connect(bar.deleteLater)
            active.append(bar)
        if not active:
            return

        # With both minimized, retain a manual placement and stack the other
        # caption next to it. Otherwise stack at the last full-size frame.
        active.sort(key=lambda bar: bar.manual is None)
        first = active[0]
        if first.manual is None:
            pos = _above(self.last_frame, first.size())
        else:
            pos = _clamp(first.manual, first.size(), _work(first.manual))
        first.place(pos)
        if len(active) == 2:
            second = active[1]
            if second.manual is not None:
                point = _clamp(second.manual, second.size(), _work(second.manual))
            else:
                work = _work(pos)
                y = pos.y() - second.height() - 2
                if y < work.top():
                    y = pos.y() + first.height() + 2
                point = _clamp(QPoint(pos.x(), y), second.size(), work)
            second.place(point)
