import configparser
from pathlib import Path
import unittest

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QLabel

from caumax_consulta import about_dialog


class AboutDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.dialog = about_dialog.AboutDialog()
        self.addCleanup(self.dialog.deleteLater)

    def test_metadata_matches_the_qgis_plugin_details(self):
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(Path(about_dialog.__file__).with_name('metadata.txt'), encoding='utf-8-sig')
        metadata = parser['general']
        self.assertEqual(self.dialog.name_label.text(), metadata['name'])
        self.assertEqual(self.dialog.installed_version_label.text(), metadata['version'])
        self.assertEqual(self.dialog.description_label.text(), metadata['description'])
        self.assertEqual(self.dialog.about_label.text(), metadata['about'])
        self.assertIn(metadata['author'], self.dialog.author_label.text())
        self.assertIn('mailto:' + metadata['email'], self.dialog.author_label.text())
        self.assertIn('hidrologia, cuencas, caumax',
                      [label.text() for label in self.dialog.findChildren(QLabel)])
        self.assertFalse(self.dialog.windowIcon().isNull())

    def test_public_release_never_replaces_the_installed_version(self):
        installed = self.dialog.installed_version_label.text()
        self.assertEqual(self.dialog.release_version_label.text(), 'Consultando…')
        self.dialog.set_release_version('1.0.987', status='available')
        self.assertEqual(self.dialog.release_version_label.text(), '1.0.987')
        self.dialog.set_release_version('1.0.987', status='cached')
        self.assertEqual(self.dialog.release_version_label.text(), '1.0.987 (última comprobada)')
        self.dialog.set_release_version(status='unavailable')
        self.assertEqual(self.dialog.release_version_label.text(), 'Sin confirmar')
        self.assertEqual(self.dialog.installed_version_label.text(), installed)

    def test_footer_references_are_plain_text_and_author_can_still_be_contacted(self):
        labels = self.dialog.findChildren(QLabel)
        text = 'Página web · Seguimiento de errores · Repositorio de código'
        footer = next((label for label in labels if label.text() == text), None)
        self.assertIsNotNone(footer)
        self.assertEqual(footer.textFormat(), Qt.PlainText)
        self.assertFalse(footer.openExternalLinks())
        self.assertFalse(footer.textInteractionFlags() & Qt.LinksAccessibleByMouse)
        self.assertTrue(self.dialog.author_label.openExternalLinks())
