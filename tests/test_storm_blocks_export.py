"""Both storm exports retain the accepted numbers and the displayed figures."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from qgis.PyQt.QtCore import QRectF, QSettings, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage
from qgis.PyQt.QtWidgets import QApplication, QWidget

from caumax_consulta import storm_blocks_export as exporter
from caumax_consulta.storm_blocks import calculate_storm, REFERENCE_IMPLEMENTATION_URL, SOURCE_URL


class _Plot(QWidget):
    def __init__(self, color, caption, parent):
        super().__init__(parent)
        self.color, self.caption = color, caption
        self.rectangles = []
        self.resize(600, 300)

    def paint_to(self, painter, rect):
        self.rectangles.append(QRectF(rect))
        painter.fillRect(rect, QColor(self.color))
        painter.setPen(Qt.black)
        painter.drawText(rect, Qt.AlignCenter, self.caption)


class _Widget(QWidget):
    export_requested = pyqtSignal()

    def __init__(self, result):
        super().__init__()
        self.result = result
        self.idf_plot = _Plot('#207caa', 'Curva IDF conservada', self)
        self.block_plot = _Plot('#4b9dc1', 'Pluviograma conservado', self)

    def snapshot(self):
        return {'ordinate': 'intensity', 'show_accumulated': True, 'grid': True,
                'idf_style': {'color': '#207caa', 'width': 2, 'line_style': 'dashed'}}


class StormBlocksExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.folder = Path(self.temporary.name)
        self.result = calculate_storm({
            'area_km2': 15.93123456789123, 'precipitation_mm': 89.64567890123,
            'concentration_time_h': 3.70123456789, 'torrentiality': 9.9123456789012,
            'return_period': 100,
        }, block_count=10, block_minutes=3)

    def tearDown(self):
        self.temporary.cleanup()

    @staticmethod
    def xml(book, name):
        return ET.fromstring(book.read(name))

    @staticmethod
    def value(sheet, address):
        return float(sheet.find(f".//{{*}}c[@r='{address}']/{{*}}v").text)

    def test_xlsx_contains_both_exact_tables_and_native_charts_linked_to_their_own_sheets(self):
        path = self.folder / 'IDF y Pluviograma.xlsx'
        with patch('caumax_consulta.storm_blocks.calculate_storm', side_effect=AssertionError('No recalcular')):
            exporter.export_storm_workbook(path, self.result)
        with ZipFile(path) as book:
            # Every part must be complete XML, including relationships and styles.
            for name in book.namelist():
                self.xml(book, name)
            workbook = self.xml(book, 'xl/workbook.xml')
            self.assertEqual([item.get('name') for item in workbook.findall('.//{*}sheet')],
                             ['Curva IDF', 'Aguacero'])
            idf = self.xml(book, 'xl/worksheets/sheet1.xml')
            storm = self.xml(book, 'xl/worksheets/sheet2.xml')
            for index, point in enumerate(self.result.idf, 36):
                self.assertEqual(self.value(idf, f'A{index}'), point.duration_minutes)
                self.assertEqual(self.value(idf, f'B{index}'), point.factor)
                self.assertEqual(self.value(idf, f'C{index}'), point.intensity_mm_h)
                self.assertEqual(self.value(idf, f'D{index}'), point.depth_mm)
            self.assertEqual(self.value(idf, 'F36'), self.result.tc_point.duration_minutes)
            self.assertEqual(self.value(idf, 'G36'), self.result.tc_point.intensity_mm_h)
            self.assertEqual(self.value(idf, 'I36'), self.result.duration_minutes)
            self.assertEqual(self.value(idf, 'J36'), self.result.average_intensity_mm_h)
            for index, block in enumerate(self.result.blocks, 36):
                for column, value in zip('BCDEF', (block.start_minutes, block.end_minutes, block.depth_mm,
                                                  block.intensity_mm_h, block.cumulative_mm)):
                    self.assertEqual(self.value(storm, f'{column}{index}'), value)
            text = ''.join(node.text or '' for node in idf.findall('.//{*}t'))
            self.assertIn(str(self.result.inputs.precipitation_mm).replace('.', ','), text)
            self.assertIn(SOURCE_URL, text)
            self.assertIn(REFERENCE_IMPLEMENTATION_URL, text)
            chart1 = self.xml(book, 'xl/charts/chart1.xml')
            formulas = [node.text for node in chart1.findall('.//{*}f')]
            self.assertIn(f"'Curva IDF'!$C$36:$C${35 + len(self.result.idf)}", formulas)
            self.assertIn("'Curva IDF'!$F$36:$F$36", formulas)
            self.assertIn("'Curva IDF'!$I$36:$I$36", formulas)
            self.assertEqual(chart1.find('.//{*}logBase').get('val'), '10')
            chart2 = self.xml(book, 'xl/charts/chart2.xml')
            self.assertEqual(chart2.find('.//{*}barChart/{*}ser/{*}val/{*}numRef/{*}f').text,
                             "'Aguacero'!$E$36:$E$45")
            self.assertEqual(chart2.find('.//{*}lineChart/{*}ser/{*}val/{*}numRef/{*}f').text,
                             "'Aguacero'!$F$36:$F$45")
            self.assertTrue(any(axis.find('{*}axPos').get('val') == 'r'
                                for axis in chart2.findall('.//{*}valAx')))
            self.assertFalse(any(name.startswith('xl/media/') for name in book.namelist()))

    def test_chart_controls_and_uniform_blocks_survive_without_inventing_increment_indices(self):
        result = calculate_storm(self.result.inputs, pattern='uniform')
        path = self.folder / 'uniforme.xlsx'
        exporter.export_storm_workbook(path, result, {
            'ordinate': 'precipitation', 'show_accumulated': False, 'grid': False, 'labels': True,
            'idf_style': {'color': '#123456', 'width': 3, 'line_style': 'dotted'},
            'block_style': {'color': '#abcdef', 'width': 2, 'line_style': 'solid'},
        })
        with ZipFile(path) as book:
            storm = self.xml(book, 'xl/worksheets/sheet2.xml')
            self.assertIsNone(storm.find(".//{*}c[@r='G36']"))
            self.assertIsNone(storm.find(".//{*}c[@r='H36']"))
            chart1 = self.xml(book, 'xl/charts/chart1.xml')
            self.assertEqual(chart1.find('.//{*}scatterChart/{*}ser/{*}spPr/{*}ln/{*}solidFill/{*}srgbClr').get('val'),
                             '123456')
            self.assertEqual(chart1.find('.//{*}prstDash').get('val'), 'dot')
            chart2 = self.xml(book, 'xl/charts/chart2.xml')
            self.assertIsNone(chart2.find('.//{*}lineChart'))
            self.assertIsNone(chart2.find('.//{*}majorGridlines'))
            self.assertEqual(chart2.find('.//{*}barChart/{*}ser/{*}val/{*}numRef/{*}f').text,
                             "'Aguacero'!$D$36:$D$45")
            self.assertEqual(chart2.find('.//{*}barChart/{*}ser/{*}spPr/{*}solidFill/{*}srgbClr').get('val'),
                             'ABCDEF')
            self.assertEqual(chart2.find('.//{*}showVal').get('val'), '1')

    def test_failed_export_leaves_existing_file_and_no_partial_files(self):
        path = self.folder / 'conservar.xlsx'
        path.write_bytes(b'exportacion anterior')
        invalid = replace(self.result, blocks=(replace(self.result.blocks[0], depth_mm=float('nan')),))
        with self.assertRaises(ValueError):
            exporter.export_storm_workbook(path, invalid)
        self.assertEqual(path.read_bytes(), b'exportacion anterior')
        self.assertEqual([item.name for item in self.folder.iterdir()], ['conservar.xlsx'])

    def test_png_svg_pdf_contain_both_painters_without_mutating_current_plot_sizes(self):
        widget = _Widget(self.result)
        originals = (widget.idf_plot.size(), widget.block_plot.size())
        try:
            for extension in ('.png', '.svg', '.pdf'):
                path = self.folder / ('graficas' + extension)
                exporter.export_storm_figure(path, self.result, (widget.idf_plot, widget.block_plot))
                self.assertGreater(path.stat().st_size, 1000)
                self.assertEqual((widget.idf_plot.size(), widget.block_plot.size()), originals)
            image = QImage(str(self.folder / 'graficas.png'))
            self.assertEqual((image.width(), image.height()), (1600, 536))
            self.assertEqual(image.pixelColor(300, 400).name(), '#207caa')
            self.assertEqual(image.pixelColor(1100, 400).name(), '#4b9dc1')
            svg = (self.folder / 'graficas.svg').read_text()
            self.assertIn('Curva IDF conservada', svg)
            self.assertIn('Pluviograma conservado', svg)
            self.assertEqual((self.folder / 'graficas.pdf').read_bytes()[:5], b'%PDF-')
            for plot in (widget.idf_plot, widget.block_plot):
                self.assertEqual(len(plot.rectangles), 3)
                self.assertTrue(all(abs(rect.width() / rect.height() - 2) < 1e-12 for rect in plot.rectangles))
            self.assertIs(widget.result, self.result)
        finally:
            widget.close()
            widget.deleteLater()

    def test_button_export_adds_extension_remembers_folder_and_uses_latest_complete_result(self):
        widget = _Widget(self.result)
        controller = exporter.StormBlocksExportController(widget)
        settings = QSettings(str(self.folder / 'export.ini'), QSettings.IniFormat)
        latest = calculate_storm(replace(self.result.inputs, precipitation_mm=99.123456789), pattern='late')

        def choose(*args):
            # A background update while the native file chooser is open must
            # not export a stale model or launch another chooser recursively.
            widget.result = latest
            widget.export_requested.emit()
            return str(self.folder / 'nuevo'), exporter._FILTERS[0][0]

        try:
            with patch.object(exporter, 'QSettings', return_value=settings), \
                    patch.object(exporter.QFileDialog, 'getSaveFileName', side_effect=choose) as chooser, \
                    patch.object(exporter.QMessageBox, 'warning') as warning:
                widget.export_requested.emit()
                chooser.assert_called_once()
                warning.assert_not_called()
            self.assertTrue((self.folder / 'nuevo.xlsx').is_file())
            self.assertEqual(settings.value(exporter._DIRECTORY_KEY), str(self.folder))
            with ZipFile(self.folder / 'nuevo.xlsx') as book:
                storm = self.xml(book, 'xl/worksheets/sheet2.xml')
                self.assertEqual(self.value(storm, 'D36'), latest.blocks[0].depth_mm)
            with patch.object(exporter.QFileDialog, 'getSaveFileName', return_value=('', '')) as chooser, \
                    patch.object(exporter, 'export_storm_workbook') as write:
                widget.export_requested.emit()
                write.assert_not_called()
                chooser.assert_called_once()
            controller.dispose()
            with patch.object(exporter.QFileDialog, 'getSaveFileName') as chooser:
                widget.export_requested.emit()
                chooser.assert_not_called()
        finally:
            controller.dispose()
            widget.close()
            widget.deleteLater()

    def test_button_reports_io_error_and_does_not_replace_remembered_directory(self):
        widget = _Widget(self.result)
        controller = exporter.StormBlocksExportController(widget)
        settings = QSettings(str(self.folder / 'export.ini'), QSettings.IniFormat)
        settings.setValue(exporter._DIRECTORY_KEY, str(self.folder))
        try:
            with patch.object(exporter, 'QSettings', return_value=settings), \
                    patch.object(exporter.QFileDialog, 'getSaveFileName', return_value=(
                        str(self.folder / 'inexistente' / 'salida.xlsx'), exporter._FILTERS[0][0])), \
                    patch.object(exporter.QMessageBox, 'warning') as warning:
                widget.export_requested.emit()
                warning.assert_called_once()
            self.assertEqual(settings.value(exporter._DIRECTORY_KEY), str(self.folder))
            self.assertFalse(controller._busy)
        finally:
            controller.dispose()
            widget.close()
            widget.deleteLater()


if __name__ == '__main__':
    unittest.main()
