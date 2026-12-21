import configparser
from pathlib import Path
import unittest

from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QLabel, QPushButton, QScrollArea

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
        self.assertIn(metadata['author'], self.dialog.author_label.text())
        self.assertIn('mailto:' + metadata['email'], self.dialog.author_label.text())
        self.assertIn(metadata['category'],
                      [label.text() for label in self.dialog.findChildren(QLabel)])
        self.assertFalse(self.dialog.windowIcon().isNull())

    def test_bold_description_preserves_intro_and_adds_second_paragraph(self):
        label = self.dialog.description_label
        self.assertTrue(label.font().bold())
        introduction, capabilities = label.text().split('\n\n')
        self.assertEqual(introduction.splitlines(), [
            'Herramientas complementarias para el plugin oficial CAUMAX v3.0 espaciales y temporales.',
            'Consulta de Mapas de Caudales Máximos en régimen Natural del SNCZI (Qci-n).',
            'Aplicación del Método Racional Modificado IC-5.2 (Qp-T).',
        ])
        self.assertEqual(capabilities, (
            'Determinación de rásteres de Umbral de escorrentía Po con base en CLC o SIOSE-AR, '
            'junto con grupos hidrológicos HYSOGs o IGME-permeabilidad. '
            'Descarga y comparación de imágenes satelitales: reclasificación automática y supervisada, '
            'delimitación zonas incendiadas, ajuste del umbral de escorrentía. '
            'Hidrograma de Clark y ModClark con base en umbral Po.'
        ))

    def test_only_the_public_name_and_requested_details_are_displayed(self):
        labels = [label.text() for label in self.dialog.findChildren(QLabel) if label.text()]
        self.assertEqual(self.dialog.name_label.text(), 'HidroCAUMAX v.1.0')
        self.assertEqual(len(labels), 6)
        for hidden in ('Versión instalada', 'Versión estable en GitHub', 'Etiquetas',
                       'Página web', 'Seguimiento de errores', 'Repositorio de código'):
            self.assertFalse(any(hidden in text for text in labels))
        self.assertTrue(self.dialog.author_label.openExternalLinks())

    def test_affiliation_logos_match_the_header_logo_height(self):
        self.dialog.show()
        self.app.processEvents()
        logos = {label.accessibleName(): label for label in self.dialog.findChildren(QLabel)
                 if label.accessibleName()}
        gea = logos['GEA']
        uva = logos['Universidad de Valladolid']
        self.assertEqual(gea.pixmap().height(), logos['HidroCAUMAX'].pixmap().height())
        self.assertEqual(uva.pixmap().height(), gea.pixmap().height())
        self.assertLess(gea.geometry().right(), uva.geometry().left())
        self.assertEqual(gea.geometry().bottom(), uva.geometry().bottom())

    def test_compact_dialog_has_a_scroll_area_and_visible_close_button(self):
        self.dialog.show()
        self.app.processEvents()
        self.assertLessEqual(self.dialog.width(), self.dialog.screen().availableGeometry().width())
        self.assertLessEqual(self.dialog.height(), self.dialog.screen().availableGeometry().height())
        scroll = self.dialog.findChild(QScrollArea)
        self.assertTrue(scroll.isVisible())
        if self.dialog.height() < self.dialog.screen().availableGeometry().height() - 48:
            self.assertFalse(scroll.verticalScrollBar().isVisible())
            label = self.dialog.description_label
            self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
        close, = self.dialog.findChildren(QPushButton)
        self.assertEqual(close.text(), 'Cerrar')
        self.assertTrue(close.isVisible())
