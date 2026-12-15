"""Pin an analysis window independently of its originating CAUMAX dialog."""
from pathlib import Path

from qgis.PyQt.QtCore import QSettings, QSize, Qt, pyqtSlot
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QToolButton


class AnalysisPinButton(QToolButton):
    """The host may be temporarily hidden by the map picker. Only closing counts."""

    def __init__(self, parent, dialog, source, kind, *, default=True):
        super().__init__(parent)
        self._dialog = dialog
        self._key = 'HidroCAUMAX/analysisPinned/' + kind
        self.setObjectName('HidroCAUMAXAnalysisPin')
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(28, 25)
        self.setIconSize(QSize(19, 19))
        assets = Path(__file__).with_name('assets')
        icon = QIcon()
        icon.addFile(str(assets / 'analysis_pin.svg'), QSize(), QIcon.Normal, QIcon.On)
        icon.addFile(str(assets / 'analysis_unpin.svg'), QSize(), QIcon.Normal, QIcon.Off)
        self.setIcon(icon)
        self.setStyleSheet(
            'QToolButton {background: #f5f8fa; border: 1px solid #9daeb8; border-radius: 4px;}'
            'QToolButton:hover {background: #dcefff;}'
            'QToolButton:checked {background: #146448; border-color: #104c38;}'
            'QToolButton:checked:hover {background: #197c58;}'
            'QToolButton:focus {border: 2px solid #2788c4;}')
        self.setChecked(QSettings().value(self._key, default, type=bool))
        self._apply(self.isChecked())
        self.toggled.connect(self._remember)
        # Bound slots are disconnected with this button. They also work after
        # loading a saved project, which replaces the query-specific signals.
        if source is not None:
            source.finished.connect(self._source_closed)
            source.destroyed.connect(self._source_closed)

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
