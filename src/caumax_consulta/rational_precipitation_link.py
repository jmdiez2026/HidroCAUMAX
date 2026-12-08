"""Inline, accessible HidroMet ESP link in the native precipitation label."""

from html import escape
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QUrl
from qgis.PyQt.QtGui import QCursor, QDesktopServices


HIDROMET_ESP_URL = 'https://hidromet-esp.streamlit.app'
HIDROMET_LINK_TEXT = 'Estimación Serie Histórica con HidroMet ESP'
LOGO_PATH = Path(__file__).parent / 'icons' / 'hidromet_esp.png'
_ATTRIBUTE = '_hidrocaumax_precipitation_link'
_TOOLTIP = ('Abrir HidroMet ESP en el navegador para estimar la serie histórica. '
            'Activa el texto o el logotipo con el ratón, o usa Tab e Intro.')


def _label_html():
    source = QUrl.fromLocalFile(str(LOGO_PATH.resolve())).toString(QUrl.FullyEncoded)
    target = escape(HIDROMET_ESP_URL, quote=True)
    return (
        'Precipitación (mm) '
        '<span style="font-style: italic; color: #003366;">[rásteres CEDEX]</span> '
        f'<a href="{target}" style="color: #003366;">{escape(HIDROMET_LINK_TEXT)}</a> '
        f'<a href="{target}"><img src="{escape(source, quote=True)}" '
        'width="24" height="24" style="vertical-align: middle;" '
        'alt="Logo de HidroMet ESP" /></a>'
    )


class PrecipitationLink(QObject):
    def __init__(self, label):
        super().__init__(label)
        self.label = label
        self.html = _label_html()
        self._disposed = False
        self._original = dict(
            text=label.text(), text_format=label.textFormat(),
            flags=label.textInteractionFlags(), external=label.openExternalLinks(),
            tooltip=label.toolTip(), cursor=QCursor(label.cursor()),
            explicit_cursor=label.testAttribute(Qt.WA_SetCursor),
            wrap=label.wordWrap(), focus=label.focusPolicy(),
            accessible_name=label.accessibleName(),
            accessible_description=label.accessibleDescription(),
        )
        label.setTextFormat(Qt.RichText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(self._original['flags'] |
                                      Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        label.setFocusPolicy(Qt.StrongFocus)
        # An explicit handler keeps activation testable and never opens a page
        # while installing or refreshing the presentation.
        label.setOpenExternalLinks(False)
        label.setToolTip(_TOOLTIP)
        label.setAccessibleName('Precipitación (mm). Rásteres CEDEX. ' + HIDROMET_LINK_TEXT)
        label.setAccessibleDescription(_TOOLTIP + ' ' + HIDROMET_ESP_URL)
        label.linkActivated.connect(self._activate)
        label.linkHovered.connect(self._hover)
        label.setText(self.html)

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


def install_precipitation_link(label):
    """Install once; return the HTML and a reversible label-owned controller."""
    controller = getattr(label, _ATTRIBUTE, None)
    if controller is None or controller._disposed:
        controller = PrecipitationLink(label)
        setattr(label, _ATTRIBUTE, controller)
    return controller
