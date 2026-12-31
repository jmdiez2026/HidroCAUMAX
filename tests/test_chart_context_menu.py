"""Verify the chart menu through its Qt actions."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QImage
from qgis.PyQt.QtWidgets import QApplication, QGraphicsView, QLabel
from qgis.core import QgsApplication

from caumax_consulta.chart_export import ChartExport, QFileDialog
from caumax_consulta.chart_workbook import Chart, Series


class ChartContextMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.plot = QLabel('Gráfico de prueba')
        self.plot.setAlignment(Qt.AlignCenter)
        headers = ('Tiempo (h)', 'Área (km²)')
        self.wrapper = ChartExport(
            self.plot, lambda: (headers, [(0., 0.), (1., 9.5)],
                                (Chart('Tiempo–área', *headers, (Series('Área', 0, 1),)),)),
            'Tiempo–área')
        self.wrapper.resize(320, 180)
        self.wrapper.show()
        self.app.processEvents()
        self.addCleanup(self.wrapper.close)

    def actions(self):
        menu = self.wrapper.menu.build_menu()
        self.addCleanup(menu.close)
        return {action.text(): action for action in menu.actions()}

    def test_menu_copies_and_saves_the_plot_at_triple_resolution(self):
        actions = self.actions()
        self.assertEqual(list(actions), ['Guardar imagen', 'Copiar', 'Exportar XLS', 'Zoom/Desplazar'])
        self.assertFalse(actions['Exportar XLS'].isEnabled())
        actions['Copiar'].trigger()
        clipboard = QApplication.clipboard()
        copied = clipboard.image()
        self.assertTrue(clipboard.mimeData().hasFormat('image/png'))
        self.assertEqual((copied.width(), copied.height()), (3 * self.plot.width(), 3 * self.plot.height()))
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'imagen'
            with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), 'Imagen PNG (*.png)')):
                actions['Guardar imagen'].trigger()
            saved = QImage(str(path.with_suffix('.png')))
            self.assertEqual(saved.convertToFormat(copied.format()), copied)

    def test_export_action_writes_a_chart_linked_to_the_native_values(self):
        self.wrapper.set_available(True)
        action = self.actions()['Exportar XLS']
        self.assertTrue(action.isEnabled())
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'tiempo-area.xlsx'
            with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), 'Libro de Excel (*.xlsx)')):
                action.trigger()
            task = self.wrapper.workbook._task
            self.assertTrue(task.waitForFinished(5000))
            self.app.processEvents()
            with ZipFile(path) as book:
                sheet = book.read('xl/worksheets/sheet1.xml')
                self.assertIn(b'<c r="B3"><v>9.5</v>', sheet)
                chart = book.read('xl/charts/chart1.xml')
                self.assertIn(b'Datos!$A$2:$A$3', chart)
                self.assertIn(b'Datos!$B$2:$B$3', chart)

    def test_navigation_opens_a_fitted_zoomable_pannable_view(self):
        readings = []

        def verify_dialog():
            dialog = self.app.activeModalWidget()
            view = dialog.findChild(QGraphicsView)
            scale = view.transform().m11()
            view.zoom(1)
            readings.extend((view.dragMode(), scale, view.transform().m11()))
            dialog.reject()

        QTimer.singleShot(0, verify_dialog)
        self.actions()['Zoom/Desplazar'].trigger()
        mode, before, after = readings
        self.assertEqual(mode, QGraphicsView.ScrollHandDrag)
        self.assertGreater(before, 0)
        self.assertAlmostEqual(after, before * 1.25)
