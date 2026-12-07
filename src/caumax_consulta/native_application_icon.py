"""Keep the original QGIS application icon when CAUMAX assigns its own."""

from pathlib import Path
import sys

from qgis.PyQt.QtCore import QEvent, QObject, QTimer
from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsApplication


class NativeApplicationIcon(QObject):
    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._restore)

    def start(self):
        self._window.installEventFilter(self)
        self._restore()

    def stop(self):
        self._timer.stop()
        self._window.removeEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.ApplicationWindowIconChange, QEvent.WindowIconChange):
            self._timer.start(0)
        return False

    def _restore(self):
        source = getattr(sys.modules.get('caumax'), '__file__', None)
        if not source:
            return
        caumax_icon = QIcon(str(Path(source).parent / 'resources' / 'cedex_icon.png'))
        caumax_image = caumax_icon.pixmap(32).toImage()
        if caumax_image.isNull():
            return
        restore_app = QgsApplication.windowIcon().pixmap(32).toImage() == caumax_image
        restore_window = self._window.windowIcon().pixmap(32).toImage() == caumax_image
        if not (restore_app or restore_window):
            return

        qgis_icon = QIcon(QgsApplication.appIconPath())
        if qgis_icon.pixmap(32).isNull():
            qgis_icon = QIcon(':/images/icons/qgis-icon-60x60.png')
        if qgis_icon.pixmap(32).isNull():
            return
        if restore_app:
            QgsApplication.setWindowIcon(qgis_icon)
        # An inherited icon already follows the application change.
        if restore_window and self._window.windowIcon().pixmap(32).toImage() == caumax_image:
            self._window.setWindowIcon(qgis_icon)
