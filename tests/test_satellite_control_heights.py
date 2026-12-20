"""Verify the compact statistics controls with the active QGIS theme."""
import unittest
from types import SimpleNamespace

from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QMainWindow, QPushButton

from caumax_consulta.satellite_dialog import SatelliteDialog


class SatelliteControlHeights(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()

    def test_only_statistics_fields_and_export_are_compact(self):
        window = QMainWindow()
        self.addCleanup(window.close)
        dialog = SatelliteDialog(SimpleNamespace(mainWindow=lambda: window))
        self.addCleanup(dialog.close)
        self.addCleanup(dialog.dispose)
        dialog.zone.addItems(['Cuenca', 'Cuenca y buffer'])
        dialog.balance.show()
        dialog.show()
        self.app.processEvents()

        # Reference controls inherit the same font, stylesheet and DPI.
        card = dialog.balance
        zone = QComboBox(card)
        zone.addItem('Cuenca')
        tolerance = QDoubleSpinBox(card)
        tolerance.setDecimals(3)
        export = QPushButton('Exportar CSV', card)
        export.setAutoDefault(False)
        for field, reference in ((dialog.zone, zone), (dialog.tolerance, tolerance),
                                 (dialog.export, export)):
            with self.subTest(field=type(field).__name__):
                reference.ensurePolished()
                normal = max(reference.minimumHeight(), reference.sizeHint().height())
                self.assertEqual(field.height(), round(normal * .9))
                self.assertEqual(field.font(), reference.font())
        check = QCheckBox('Resaltar zona', card)
        self.assertEqual(dialog.emphasize.height(), check.sizeHint().height())
