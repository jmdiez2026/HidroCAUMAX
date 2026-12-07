"""Hide the stable-version display row in HidroCAUMAX's QGIS plugin card."""

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, QTimer
from qgis.PyQt.QtGui import QTextTable
from qgis.PyQt.QtWidgets import QApplication, QDialog, QTextBrowser

try:
    from qgis.PyQt.QtWebKitWidgets import QWebView
except ImportError:
    QWebView = None


_TITLE = 'HidroCAUMAX v.1.0'


class PluginManagerCard(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._view = self._changed = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._compact)

    def start(self):
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            for dialog in app.topLevelWidgets():
                if dialog.isVisible():
                    self._watch(dialog)

    def stop(self):
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._disconnect_view()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Show:
            self._watch(watched)
        return False

    def _watch(self, dialog):
        if (not isinstance(dialog, QDialog)
                or dialog.metaObject().className() != 'QgsPluginManager'):
            return
        view = dialog.findChild(QTextBrowser, 'wvDetails')
        if view is None and QWebView is not None:
            view = dialog.findChild(QWebView, 'wvDetails')
        if view is None or view is self._view:
            return
        if isinstance(view, QTextBrowser):
            changed = view.document().contentsChanged
        else:
            changed = view.loadFinished
        self._disconnect_view()
        self._view, self._changed = view, changed
        changed.connect(self._queue)
        self._queue()

    def _disconnect_view(self):
        self._timer.stop()
        if self._view is not None and not sip.isdeleted(self._view):
            try:
                self._changed.disconnect(self._queue)
            except (RuntimeError, TypeError):
                pass
        self._view = self._changed = None

    def _queue(self, *_):
        self._timer.start(0)

    def _compact(self):
        view = self._view
        if view is None or sip.isdeleted(view):
            return
        label = QCoreApplication.translate('QgsPluginManager', 'Available version (stable)')
        labels = {label, 'Available version (stable)'}
        if isinstance(view, QTextBrowser):
            document = view.document()
            if not any(line.strip() == _TITLE for line in document.toPlainText().splitlines()):
                return
            for table in document.rootFrame().childFrames():
                if isinstance(table, QTextTable):
                    for row in range(table.rows()):
                        cursor = table.cellAt(row, 0).firstCursorPosition()
                        if cursor.block().text().strip() in labels:
                            table.removeRows(row, 1)
                            return
        else:
            frame = view.page().mainFrame()
            if frame.findFirstElement('h1').toPlainText().strip() != _TITLE:
                return
            rows = frame.findAllElements('tr')
            for index in range(rows.count()):
                row = rows.at(index)
                if row.findFirst('td.key').toPlainText().strip() in labels:
                    row.removeFromDocument()
                    return
