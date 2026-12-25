"""Pin an analysis window independently of its originating CAUMAX dialog."""
import ctypes
from ctypes import wintypes
from pathlib import Path

from qgis.PyQt.QtCore import QEvent, QSettings, QSize, Qt, QTimer, pyqtSlot
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QApplication, QToolButton


class _TitleBarInfoEx(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('title', wintypes.RECT),
                ('state', wintypes.DWORD * 6), ('rect', wintypes.RECT * 6)]


def _place_on_caption(dialog, button):
    """Match the native minimize button in screen pixels, including on mixed-DPI desktops."""
    info = _TitleBarInfoEx()
    info.size = ctypes.sizeof(info)
    user = ctypes.windll.user32
    # WM_GETTITLEBARINFOEX, element 2 is the minimize button.
    user.SendMessageW(wintypes.HWND(int(dialog.winId())), 0x033F, 0, ctypes.byref(info))
    minimize = info.rect[2]
    width, height = minimize.right - minimize.left, minimize.bottom - minimize.top
    if width <= 0 or height <= 0 or info.state[2] & 0x18000:  # invisible or offscreen
        return False
    # SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER
    return user.SetWindowPos(wintypes.HWND(int(button.winId())), None,
                             minimize.left - width, minimize.top, width, height, 0x0214)


class AnalysisPinButton(QToolButton):
    """The host may be temporarily hidden by the map picker. Only closing counts."""

    def __init__(self, parent, dialog, source, kind, *, default=True, icon_size=19):
        native = QApplication.platformName() == 'windows'
        super().__init__(dialog if native else parent)
        self._dialog = dialog
        if native:
            # The Windows caption is outside the Qt client area. An owned tool
            # preserves the system frame, its controls and the usual snap gestures.
            dialog.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
            dialog.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
            self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
                                | Qt.WindowDoesNotAcceptFocus)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            # Do not let Qt shrink the native rectangle to the icon size on restore.
            self.setAttribute(Qt.WA_Resized)
            self.setFocusPolicy(Qt.NoFocus)
            self._caption_timer = QTimer(self)
            self._caption_timer.setSingleShot(True)
            self._caption_timer.timeout.connect(self._sync_caption)
        else:
            self.setFocusPolicy(Qt.StrongFocus)
            self.setFixedSize(28, 25)
        self._key = 'HidroCAUMAX/analysisPinned/' + kind
        self.setObjectName('HidroCAUMAXAnalysisPin')
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setIconSize(QSize(icon_size, icon_size))
        assets = Path(__file__).with_name('assets')
        icon = QIcon()
        icon.addFile(str(assets / 'analysis_pin.svg'), QSize(), QIcon.Normal, QIcon.On)
        icon.addFile(str(assets / 'analysis_unpin.svg'), QSize(), QIcon.Normal, QIcon.Off)
        self.setIcon(icon)
        self.setStyleSheet(
            'QToolButton {background: white; border: 1px solid white; padding: 0;}'
            'QToolButton:hover, QToolButton:focus {border-color: #08753e;}')
        self.setChecked(QSettings().value(self._key, default, type=bool))
        self._apply(self.isChecked())
        self.toggled.connect(self._remember)
        if native:
            dialog.installEventFilter(self)
            if source is not None and kind in ('rational', 'snczi'):
                from .minimized_dialogs import MinimizedPair
                self._pair = MinimizedPair(self, dialog, source, kind)
        # Bound slots are disconnected with this button. They also work after
        # loading a saved project, which replaces the query-specific signals.
        if source is not None:
            source.finished.connect(self._source_closed)
            source.destroyed.connect(self._source_closed)

    def eventFilter(self, watched, event):
        if watched is self._dialog:
            kind = event.type()
            if kind == QEvent.Hide:
                self._caption_timer.stop()
                self.hide()
            elif kind in (QEvent.Show, QEvent.WindowStateChange, QEvent.WinIdChange,
                          QEvent.ParentChange, QEvent.Move, QEvent.Resize):
                # On show/restore the frame isn't final until Windows returns to Qt.
                if self.isVisible() and kind in (QEvent.Move, QEvent.Resize):
                    self._sync_caption()
                else:
                    self._caption_timer.start(0)
        return super().eventFilter(watched, event)

    def _sync_caption(self):
        dialog = self._dialog
        if (not dialog.isVisible() or dialog.isMinimized() or dialog.isFullScreen()
                or dialog.testAttribute(Qt.WA_DontShowOnScreen)):
            self.hide()
            return
        if _place_on_caption(dialog, self):
            self.show()
        else:
            self.hide()

    @pyqtSlot()
    def _source_closed(self):
        if not self.isChecked() and not getattr(self._dialog, '_disposed', False):
            # reject() also emits finished when the analysis itself was hidden.
            self._dialog.reject()

    def _remember(self, pinned):
        QSettings().setValue(self._key, pinned)
        self._apply(pinned)

    def _apply(self, pinned):
        self.setAccessibleName('Fijar ventana de análisis')
        tip = ('Ventana fijada. Se mantendrá en primer plano y seguirá abierta al cerrar CAUMAX.'
               '\nPulsa para desfijarla.' if pinned else
               'Ventana sin fijar. Se cerrará al cerrar su diálogo de CAUMAX.'
               '\nPulsa para fijarla.')
        self.setToolTip(tip)
        self.setAccessibleDescription(tip)
        dialog = self._dialog
        if self.isWindow():
            # Keep the tool in the same Windows z-order band when re-pinning.
            self.setWindowFlag(Qt.WindowStaysOnTopHint, pinned)
        if bool(dialog.windowFlags() & Qt.WindowStaysOnTopHint) == pinned:
            return
        # Changing a top-level flag hides the widget and can reset its position.
        visible = dialog.isVisible()
        bounds = dialog.normalGeometry() if dialog.isMaximized() or dialog.isMinimized() else dialog.geometry()
        state = dialog.windowState()
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, pinned)
        if visible:
            if bounds.isValid():
                dialog.setGeometry(bounds)
            dialog.setWindowState(state)
            dialog.show()
            dialog.raise_()
