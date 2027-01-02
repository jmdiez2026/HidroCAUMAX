"""Inline AI reading and local fallback for an active basin analysis."""

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import QGroupBox, QLabel, QVBoxLayout


class BasinInterpretationPanel(QGroupBox):
    def __init__(self, parent, *, name, tooltip, request_type, waiting_text, request_delay_ms=0):
        super().__init__('Interpretación IA', parent)
        self.setAlignment(Qt.AlignHCenter)
        self.setObjectName(name)
        self.setStyleSheet(f'QGroupBox#{name} {{ font-weight: bold; }}')
        self.setToolTip(tooltip)
        self.answer = QLabel(self)
        self.answer.setTextFormat(Qt.PlainText)
        self.answer.setWordWrap(True)
        self.answer.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.answer.setStyleSheet('QLabel { background: white; color: #17202A; font-weight: normal; '
                                  'border: 1px solid #C8CDD2; padding: 5px; }')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 3, 5, 4)
        layout.addWidget(self.answer)
        self._request_type = request_type
        self._waiting_text = waiting_text
        self._request = None
        self._pending = False
        self._submit_timer = QTimer(self)
        self._submit_timer.setSingleShot(True)
        self._submit_timer.setInterval(request_delay_ms)
        self._submit_timer.timeout.connect(self._submit)
        self._set_reading()

    def _set_reading(self, context=None, local='', *, before='', after=''):
        self.stop()
        self._context = context
        self._before, self._local, self._after = before, local, after
        self._response = ''
        self._submitted = False
        self._render()
        self._schedule()

    def suspend(self, pending):
        if self._pending == pending:
            return
        self._pending = pending
        if pending:
            if self._request is not None:
                self._submitted = False
            self.stop()
        self._render()
        self._schedule()

    def _schedule(self):
        if self._context is not None and not self._pending and not self._submitted:
            self._submit_timer.start()

    def _submit(self):
        if self._context is None or self._pending or self._submitted:
            return
        self._submitted = True
        self._request = self._request_type(self, self._context)
        self._request.finished.connect(self._finished)

    def _render(self):
        reading = '\n'.join(filter(None, (self._before, self._response or self._local, self._after)))
        if not reading:
            self.answer.setText(self._waiting_text)
        elif self._pending:
            self.answer.setText('Actualizando la interpretación con la cuenca activa…')
        else:
            self.answer.setText(reading)

    def _finished(self):
        if self.sender() is not self._request:
            return
        request, self._request = self._request, None
        self._response = request.result_text
        request.deleteLater()
        self._render()

    def stop(self):
        self._submit_timer.stop()
        request, self._request = self._request, None
        if request is not None:
            request.cancel()
            request.deleteLater()
