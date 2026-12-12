"""Original HidroMet logo, real link activation and reversible QLabel setup."""

from hashlib import sha256
from pathlib import Path
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, Qt, QUrl
from qgis.PyQt.QtGui import QFont, QImage, QMouseEvent, QTextCharFormat, QTextDocument
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QLabel, QLineEdit
from qgis.core import QgsApplication

from caumax_consulta import rational_precipitation_link as link


class RationalPrecipitationLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.label = QLabel('Precipitación (mm)')
        self.label.setFont(QFont('DejaVu Sans', 10))
        self.label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.label.resize(900, 70)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        if not sip.isdeleted(self.label):
            self.label.close()
            sip.delete(self.label)

    def fragments(self, html):
        document = QTextDocument()
        document.setHtml(html)
        fragments = []
        block = document.begin()
        while block.isValid():
            item = block.begin()
            while not item.atEnd():
                fragment = item.fragment()
                fragments.append((fragment.text(), fragment.charFormat()))
                item += 1
            block = block.next()
        return document, fragments

    def test_exact_url_replacement_logo_and_inline_rich_text_install_without_navigation(self):
        image = QImage(str(link.LOGO_PATH))
        self.assertFalse(image.isNull())
        self.assertEqual((image.width(), image.height()), (46, 48))
        rgba = image.convertToFormat(QImage.Format_RGBA8888)
        data = rgba.constBits().asstring(rgba.bytesPerLine() * rgba.height())
        self.assertEqual(sha256(data).hexdigest(),
                         '9199754ecf743341ecdb99c7e683cb9527fbaf7c44c6cbac1e18e9553364ecfe')
        with patch.object(link.QDesktopServices, 'openUrl') as opened:
            controller = link.install_precipitation_link(self.label)
            self.assertIs(link.install_precipitation_link(self.label), controller)
            self.app.processEvents()
            opened.assert_not_called()
        self.assertEqual(self.label.text(), controller.html)
        self.assertTrue(self.label.wordWrap())
        self.assertEqual(self.label.alignment(), Qt.AlignLeft | Qt.AlignVCenter)
        self.assertFalse(self.label.openExternalLinks())
        self.assertTrue(self.label.textInteractionFlags() & Qt.LinksAccessibleByMouse)
        self.assertTrue(self.label.textInteractionFlags() & Qt.LinksAccessibleByKeyboard)
        document, fragments = self.fragments(controller.html)
        self.assertEqual(document.toPlainText().count(
            'Precipitación: Pd-T (mm) [CEDEX] Serie histórica HidroMET'), 1)
        annotation = [fmt for text, fmt in fragments if '[CEDEX]' in text]
        self.assertEqual(len(annotation), 1)
        self.assertFalse(annotation[0].fontItalic())
        self.assertEqual(annotation[0].fontWeight(), QFont.Normal)
        self.assertEqual(annotation[0].foreground().color().name(), '#000000')
        self.assertFalse(annotation[0].isAnchor())
        links = [(text, fmt) for text, fmt in fragments if fmt.isAnchor()]
        self.assertEqual([text for text, fmt in links if not fmt.isImageFormat()], ['HidroMET'])
        self.assertTrue(all(fmt.anchorHref() == 'https://hidromet-esp.streamlit.app' for _, fmt in links))
        text_link = next(fmt for _, fmt in links if not fmt.isImageFormat())
        self.assertTrue(text_link.fontUnderline())
        for text, fmt in fragments:
            if text.strip() and not fmt.isImageFormat():
                self.assertEqual(fmt.foreground().color().name(), '#000000')
                self.assertEqual(fmt.fontWeight(), QFont.Normal)
        images = [fmt.toImageFormat() for _, fmt in links if fmt.isImageFormat()]
        self.assertEqual(len(images), 1)
        self.assertEqual(text_link.verticalAlignment(), QTextCharFormat.AlignNormal)
        self.assertEqual(images[0].verticalAlignment(), QTextCharFormat.AlignTop)
        self.assertEqual((images[0].width(), images[0].height()), (19, 20))
        self.assertEqual(Path(QUrl(images[0].name()).toLocalFile()), link.LOGO_PATH.resolve())

    def test_icon_scales_both_displayed_dimensions_and_detaches_on_dispose(self):
        field = QLineEdit('80.76')
        self.addCleanup(field.close)
        field.resize(100, 21)
        field.show()
        controller = link.install_precipitation_link(self.label, field)
        # The previous 19 × 20 px logo in a 22 px cell becomes 17 × 18 px.
        for height, size in ((21, (16, 17)), (22, (17, 18)), (27, (21, 22)),
                             (28, (22, 22)), (19, (14, 15)), (22, (17, 18))):
            field.resize(100, height)
            self.app.processEvents()
            _, fragments = self.fragments(self.label.text())
            image = next(fmt.toImageFormat() for _, fmt in fragments if fmt.isImageFormat())
            self.assertEqual((image.width(), image.height()), size)
            self.assertEqual(field.text(), '80.76')
        controller.dispose()
        field.resize(100, 31)
        self.app.processEvents()
        self.assertEqual(self.label.text(), 'Precipitación (mm)')

    def test_real_mouse_and_keyboard_activation_open_only_the_exact_qurl(self):
        link.install_precipitation_link(self.label)
        hovered = []
        self.label.linkHovered.connect(hovered.append)
        self.label.show()
        self.assertTrue(QTest.qWaitForWindowExposed(self.label))
        self.app.processEvents()
        target = None
        # Exercise QLabel's hit-testing without moving the system cursor,
        # which may remain over a different Windows desktop application.
        for y in range(4, self.label.height(), 4):
            for x in range(4, self.label.width(), 8):
                QApplication.sendEvent(self.label, QMouseEvent(
                    QEvent.MouseMove, QPointF(x, y), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
                if hovered and hovered[-1] == link.HIDROMET_ESP_URL:
                    target = QPoint(x, y)
                    break
            if target is not None:
                break
        self.assertIsNotNone(target)
        with patch.object(link.QDesktopServices, 'openUrl', return_value=True) as opened:
            QTest.mouseClick(self.label, Qt.LeftButton, pos=target)
            opened.assert_called_once_with(QUrl('https://hidromet-esp.streamlit.app'))
            opened.reset_mock()
            self.label.clearFocus()
            self.label.setFocus(Qt.TabFocusReason)
            # Qt first focuses the label, then Tab selects its first anchor.
            QTest.keyClick(self.label, Qt.Key_Tab)
            QTest.keyClick(self.label, Qt.Key_Return)
            opened.assert_called_once_with(QUrl('https://hidromet-esp.streamlit.app'))

    def test_dispose_restores_all_attributes_and_preserves_unrelated_signal_handlers(self):
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.label.setOpenExternalLinks(True)
        self.label.setToolTip('Original tooltip')
        self.label.setCursor(Qt.CrossCursor)
        self.label.setFocusPolicy(Qt.NoFocus)
        self.label.setAccessibleName('Original name')
        self.label.setAccessibleDescription('Original description')
        original_format = self.label.textFormat()
        outside = Mock()
        self.label.linkActivated.connect(outside)
        controller = link.install_precipitation_link(self.label)
        self.label.linkHovered.emit(link.HIDROMET_ESP_URL)
        self.assertEqual(self.label.cursor().shape(), Qt.PointingHandCursor)
        with patch.object(link.QDesktopServices, 'openUrl') as opened:
            controller.dispose()
            controller.dispose()
            self.label.linkActivated.emit(link.HIDROMET_ESP_URL)
            opened.assert_not_called()
        outside.assert_called_once_with(link.HIDROMET_ESP_URL)
        self.assertEqual(self.label.text(), 'Precipitación (mm)')
        self.assertEqual(self.label.textFormat(), original_format)
        self.assertEqual(self.label.alignment(), Qt.AlignLeft | Qt.AlignTop)
        self.assertEqual(self.label.textInteractionFlags(), Qt.TextSelectableByMouse)
        self.assertTrue(self.label.openExternalLinks())
        self.assertEqual(self.label.toolTip(), 'Original tooltip')
        self.assertEqual(self.label.cursor().shape(), Qt.CrossCursor)
        self.assertTrue(self.label.testAttribute(Qt.WA_SetCursor))
        self.assertFalse(self.label.wordWrap())
        self.assertEqual(self.label.focusPolicy(), Qt.NoFocus)
        self.assertEqual(self.label.accessibleName(), 'Original name')
        self.assertEqual(self.label.accessibleDescription(), 'Original description')

    def test_inherited_cursor_unrelated_text_and_deleted_label_are_safe(self):
        self.assertFalse(self.label.testAttribute(Qt.WA_SetCursor))
        controller = link.install_precipitation_link(self.label)
        self.label.linkHovered.emit(link.HIDROMET_ESP_URL)
        self.label.linkHovered.emit('')
        self.assertFalse(self.label.testAttribute(Qt.WA_SetCursor))
        self.label.setText('A later owner replaced this text')
        controller.dispose()
        self.assertEqual(self.label.text(), 'A later owner replaced this text')
        controller = link.install_precipitation_link(self.label)
        with patch.object(link.QDesktopServices, 'openUrl') as opened:
            self.label.linkActivated.emit('https://example.invalid/')
            opened.assert_not_called()
            sip.delete(self.label)
            controller._activate(link.HIDROMET_ESP_URL)
            controller.dispose()
            opened.assert_not_called()


if __name__ == '__main__':
    unittest.main()
