"""Inline, accessible HidroMet ESP link in the native precipitation label."""

from html import escape
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QCursor, QDesktopServices


HIDROMET_ESP_URL = 'https://hidromet-esp.streamlit.app'
HIDROMET_NAME = 'HidroMET'
HIDROMET_LINK_TEXT = 'Serie histórica ' + HIDROMET_NAME
RAINFALL_QUANTILE = 'Precipitación: Pd-T (mm)'
RAINFALL_LABEL = RAINFALL_QUANTILE + ' [CEDEX] ' + HIDROMET_LINK_TEXT
LOGO_PATH = Path(__file__).parent / 'icons' / 'hidromet_esp.png'
_ATTRIBUTE = '_hidrocaumax_precipitation_link'
_TOOLTIP = ('Abrir HidroMET en el navegador para estimar la serie histórica. '
            'Activa «HidroMET» o el logotipo con el ratón, o usa Tab e Intro.')


def _label_html(cell_height=24, provider='CEDEX'):
    # Scale both displayed dimensions from the cell, never from a previous resize.
    base_height = max(1, round(cell_height * .90))
    base_width = max(1, round(base_height * 46 / 48))
    icon_height = max(1, round(base_height * .90))
    icon_width = max(1, round(base_width * .90))
    source = QUrl.fromLocalFile(str(LOGO_PATH.resolve())).toString(QUrl.FullyEncoded)
    target = escape(HIDROMET_ESP_URL, quote=True)
    # Qt's inline "middle" shifts the text baseline. Align the image to the line
    # box and let QLabel vertically center the whole line like its neighbours.
    return (
        f'<span style="font-weight: normal; color: #000000;">{RAINFALL_QUANTILE} '
        '<span style="font-style: normal; font-weight: normal; color: #000000;">'
        f'[{escape(provider)}] Serie histórica</span> '
        f'<a href="{target}" style="color: #000000; text-decoration: underline;">{HIDROMET_NAME}</a></span> '
        f'<a href="{target}"><img src="{escape(source, quote=True)}" '
        f'width="{icon_width}" height="{icon_height}" style="vertical-align: top;" '
        f'alt="Logo de {HIDROMET_NAME}" /></a>'
    )


class PrecipitationLink(QObject):
    def __init__(self, label, field=None):
        super().__init__(label)
        self.label = label
        self.field = field
        self.source = 'CEDEX'
        self.html = _label_html(max(1, field.height()) if field is not None else 24)
        self._disposed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._match_cell_height)
        self._original = dict(
            text=label.text(), text_format=label.textFormat(),
            flags=label.textInteractionFlags(), external=label.openExternalLinks(),
            tooltip=label.toolTip(), cursor=QCursor(label.cursor()),
            explicit_cursor=label.testAttribute(Qt.WA_SetCursor),
            wrap=label.wordWrap(), focus=label.focusPolicy(), alignment=label.alignment(),
            accessible_name=label.accessibleName(),
            accessible_description=label.accessibleDescription(),
        )
        label.setTextFormat(Qt.RichText)
        label.setAlignment((label.alignment() & ~Qt.AlignVertical_Mask) | Qt.AlignVCenter)
        label.setWordWrap(True)
        label.setTextInteractionFlags(self._original['flags'] |
                                      Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        label.setFocusPolicy(Qt.StrongFocus)
        # An explicit handler keeps activation testable and never opens a page
        # while installing or refreshing the presentation.
        label.setOpenExternalLinks(False)
        label.setToolTip(_TOOLTIP)
        label.setAccessibleName(RAINFALL_LABEL)
        label.setAccessibleDescription(_TOOLTIP + ' ' + HIDROMET_ESP_URL)
        label.linkActivated.connect(self._activate)
        label.linkHovered.connect(self._hover)
        label.setText(self.html)
        if field is not None:
            field.installEventFilter(self)
            self._timer.start(0)

    def set_source(self, source):
        if self.source != source:
            self.source = source
            self.label.setAccessibleName(RAINFALL_LABEL.replace('[CEDEX]', f'[{source}]'))
            self._match_cell_height()

    def _match_cell_height(self):
        if (self._disposed or sip.isdeleted(self.label)
                or (self.field is not None and sip.isdeleted(self.field))):
            return
        html = _label_html(max(1, self.field.height()) if self.field is not None else 24, self.source)
        if html != self.html:
            previous, self.html = self.html, html
            if self.label.text() == previous:
                self.label.setText(html)

    def eventFilter(self, watched, event):
        if (not self._disposed and watched is self.field
                and event.type() in (QEvent.Resize, QEvent.Show, QEvent.FontChange, QEvent.StyleChange)):
            self._timer.start(0)
        return False

    def _activate(self, target):
        if (not self._disposed and not sip.isdeleted(self.label)
                and str(target) == HIDROMET_ESP_URL):
            QDesktopServices.openUrl(QUrl(HIDROMET_ESP_URL))

    def _hover(self, target):
        if self._disposed or sip.isdeleted(self.label):
            return
        if str(target) == HIDROMET_ESP_URL:
            self.label.setCursor(Qt.PointingHandCursor)
        elif self._original['explicit_cursor']:
            self.label.setCursor(self._original['cursor'])
        else:
            self.label.unsetCursor()
            # QLabel's rich-text cursor handler can immediately set Arrow
            # again on CursorChange. Preserve the original inherited state.
            self.label.setAttribute(Qt.WA_SetCursor, False)

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        if sip.isdeleted(self.label):
            return
        self._timer.stop()
        if self.field is not None and not sip.isdeleted(self.field):
            self.field.removeEventFilter(self)
        label = self.label
        if sip.isdeleted(label):
            return
        for signal, slot in ((label.linkActivated, self._activate),
                             (label.linkHovered, self._hover)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        original = self._original
        if label.text() == self.html:
            label.setText(original['text'])
        label.setTextFormat(original['text_format'])
        label.setTextInteractionFlags(original['flags'])
        label.setOpenExternalLinks(original['external'])
        label.setToolTip(original['tooltip'])
        label.setWordWrap(original['wrap'])
        label.setAlignment(original['alignment'])
        label.setFocusPolicy(original['focus'])
        label.setAccessibleName(original['accessible_name'])
        label.setAccessibleDescription(original['accessible_description'])
        if original['explicit_cursor']:
            label.setCursor(original['cursor'])
        else:
            label.unsetCursor()
            label.setAttribute(Qt.WA_SetCursor, False)
        if getattr(label, _ATTRIBUTE, None) is self:
            delattr(label, _ATTRIBUTE)


def install_precipitation_link(label, field=None):
    """Install once; return the HTML and a reversible label-owned controller."""
    controller = getattr(label, _ATTRIBUTE, None)
    if controller is None or controller._disposed:
        controller = PrecipitationLink(label, field)
        setattr(label, _ATTRIBUTE, controller)
    return controller
