import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QStyle
from caumax_consulta.manual_dialog import ManualDialog, MANUAL_DIR, PDF_NAME


class ManualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QgsApplication.instance() or QgsApplication([],False)

    def test_offline_pages_match_pdf_and_open_correct_local_document(self):
        document=json.loads((MANUAL_DIR/'pages.json').read_text(encoding='utf-8'))
        self.assertEqual(hashlib.sha256((MANUAL_DIR/PDF_NAME).read_bytes()).hexdigest(),document['pdf_sha256'])
        dialog=ManualDialog(); dialog.show(); self.app.processEvents()
        self.addCleanup(dialog.close)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.pages.isEnabled())
        self.assertGreater(len(document['titles']),0)
        self.assertEqual(dialog.pages.count(),len(document['titles']))
        self.assertEqual(len(list(MANUAL_DIR.glob('page-*.png'))),len(document['titles']))
        for index, title in enumerate(document['titles']):
            self.assertTrue((MANUAL_DIR/f'page-{index+1:02d}.png').is_file())
            self.assertEqual(dialog.pages.itemText(index),f'{index+1} · {title}')
            dialog.pages.setCurrentIndex(index)
            self.assertFalse(dialog.page.pixmap().isNull())
        with patch('caumax_consulta.manual_dialog.QDesktopServices.openUrl',return_value=True) as opened:
            dialog.open_pdf.click()
        self.assertEqual(Path(opened.call_args.args[0].toLocalFile()),MANUAL_DIR/PDF_NAME)

    def test_links_in_preview_use_pdf_destinations_after_resizing_and_scrolling(self):
        document = json.loads((MANUAL_DIR/'pages.json').read_text(encoding='utf-8'))
        links = document['links']
        self.assertEqual(len(links), len(document['titles']))
        self.assertEqual([link['page'] for link in links[0]], [1])
        self.assertEqual([link['page'] for link in links[1]], list(range(2, len(links))))
        dialog = ManualDialog()
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()

        def click(link):
            page = dialog.page
            image = QStyle.alignedRect(page.layoutDirection(), page.alignment(),
                                       page.pixmap().size(), page.contentsRect())
            left, top, right, bottom = link['rect']
            point = image.topLeft() + QPoint(round(image.width() * (left + right) / 2),
                                              round(image.height() * (top + bottom) / 2))
            dialog.scroll.ensureVisible(point.x(), point.y())
            self.app.processEvents()
            QTest.mouseClick(page, Qt.LeftButton, pos=point)
            self.app.processEvents()

        click(links[0][0])
        self.assertEqual(dialog.pages.currentIndex(), 1)
        dialog.resize(640, 590)
        self.app.processEvents()
        for link in links[1]:
            with self.subTest(page=link['page']):
                dialog.pages.setCurrentIndex(1)
                self.app.processEvents()
                click(link)
                self.assertEqual(dialog.pages.currentIndex(), link['page'])
                self.assertEqual(dialog.scroll.verticalScrollBar().value(), 0)
        page, external = next((index, link) for index, entries in enumerate(links)
                              for link in entries if 'url' in link)
        dialog.pages.setCurrentIndex(page)
        self.app.processEvents()
        with patch('caumax_consulta.manual_dialog.QDesktopServices.openUrl', return_value=True) as opened:
            click(external)
        self.assertEqual(opened.call_args.args[0].toString(), external['url'])
