"""Verify that spreadsheet charts retain editable worksheet references."""
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.chart_workbook import Chart, Series, Worksheet, export_sheets, export_workbook, _column

try:
    from openpyxl import load_workbook
    from PIL import Image
except ImportError:
    load_workbook = None


class ChartWorkbookTests(unittest.TestCase):
    headers = ('Período de retorno (años)', 'Pd media (mm)')
    rows = [(2, 42), (10, 55.125), (500, 101)]
    charts = (
        Chart('Pd vs. T', *headers, (Series('Pd media', 0, 1, marker='1482B4'),),
              x_log=True, x_range=(2, 500)),
        Chart('T vs. Pd', *headers[::-1], (Series('Período de retorno', 1, 0),),
              y_log=True, y_range=(2, 500)),
    )

    def assert_linked_charts(self, destination):
        with ZipFile(destination) as book:
            for index, columns in enumerate(('AB', 'BA'), 1):
                chart = ET.fromstring(book.read(f'xl/charts/chart{index}.xml'))
                formulas = [element.text for element in chart.findall('.//{*}scatterChart/{*}ser//{*}f')]
                for column in columns:
                    self.assertTrue(any(f'${column}$2:${column}$4' in formula for formula in formulas),
                                    formulas)
                self.assertEqual(len(chart.findall('.//{*}logBase')), 1)

    def test_excel_column_references_beyond_z(self):
        for index, expected in ((0, 'A'), (25, 'Z'), (26, 'AA'), (27, 'AB'),
                                (51, 'AZ'), (52, 'BA'), (16383, 'XFD')):
            self.assertEqual(_column(index), expected)
        with self.assertRaises(ValueError):
            _column(16384)

    def test_numeric_cells_and_both_charts_share_a_single_table(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Precipitación.xlsx'
            export_workbook(path, self.headers, self.rows, self.charts)
            self.assert_linked_charts(path)
            with ZipFile(path) as book:
                self.assertNotIn('xl/styles.xml', book.namelist())
                sheet = ET.fromstring(book.read('xl/worksheets/sheet1.xml'))
                self.assertEqual(sheet.find(".//{*}c[@r='B3']/{*}v").text, '55.125')
                self.assertEqual(sheet.find(".//{*}c[@r='A1']/{*}is/{*}t").text, self.headers[0])

    @unittest.skipIf(load_workbook is None, 'Validación opcional con openpyxl')
    def test_column_decimals_center_headers_and_keep_full_precision_in_cells_and_chart(self):
        headers = ('Intervalo (m)', 'Área (ha)', '% válido')
        rows = [('1100 – 1150', 1391.25, 25.360585139107254), ('1150 – 1200', 1006.3125, 18.3437008681386)]
        chart = Chart('Altitud', headers[0], headers[2], (Series('% válido', 0, 2),), kind='bar')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Altitud.xlsx'
            export_workbook(path, headers, rows, (chart,), column_decimals={1: 3, 2: 2})
            book = load_workbook(path)
            self.addCleanup(book.close)
            sheet = book.active
            for row in sheet.rows:
                self.assertIsNone(row[0].alignment.horizontal)
                self.assertEqual([cell.alignment.horizontal for cell in row[1:]], ['center', 'center'])
            self.assertEqual(sheet['B3'].number_format, '0.000')
            self.assertEqual(sheet['C2'].number_format, '0.00')
            self.assertEqual(list(sheet.values)[1:], rows)
            values = sheet._charts[0].series[0].val.numRef
            self.assertEqual(values.f, 'Datos!$C$2:$C$3')
            self.assertEqual([point.v for point in values.numCache.pt], [row[2] for row in rows])

    def test_scatter_can_start_after_text_and_general_indicators(self):
        headers = ('Indicador', 'Distancia (m)', 'Anchura (m)')
        rows = [('Indicador', None, None), ('A', 0., 2.5), ('B', 1., '—'), ('C', 2., 4.5)]
        chart = Chart('Anchuras', *headers[1:], (Series('Anchura', 1, 2, first_row=1),))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Anchuras.xlsx'
            export_workbook(path, headers, rows, (chart,))
            with ZipFile(path) as book:
                plot = ET.fromstring(book.read('xl/charts/chart1.xml'))
                series = plot.find('.//{*}scatterChart/{*}ser')
                self.assertEqual(series.find('{*}xVal//{*}f').text, 'Datos!$B$3:$B$5')
                self.assertEqual(series.find('{*}yVal//{*}f').text, 'Datos!$C$3:$C$5')
                self.assertEqual([p.get('idx') for p in series.findall('{*}yVal//{*}pt')], ['0', '2'])

    @unittest.skipIf(load_workbook is None, 'Validación opcional con openpyxl y Pillow')
    def test_categories_and_values_are_live_with_an_embedded_map_below(self):
        png = BytesIO()
        Image.new('RGBA', (1200, 600), (21, 140, 180, 203)).save(png, format='PNG')
        headers = ('Río', 'Código', 'Área (ha)')
        rows = [('A & B', '01234', 1.25), ('=Literal', '00001', 2.75)]
        chart = Chart('Áreas', headers[0], headers[2], (Series('Área', 0, 2),), kind='bar')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Morfología.xlsx'
            export_workbook(path, headers, rows, (chart,), image=(png.getvalue(), 1200, 600))
            book = load_workbook(path)
            self.addCleanup(book.close)
            sheet = book.active
            self.assertEqual((sheet['B2'].value, sheet['A3'].data_type), ('01234', 's'))
            self.assertEqual((sheet['C2'].value, sheet['C2'].data_type), (1.25, 'n'))
            plot, = sheet._charts
            image, = sheet._images
            self.assertEqual(plot.type, 'col')
            self.assertEqual(plot.series[0].cat.strRef.f, 'Datos!$A$2:$A$3')
            self.assertEqual(plot.series[0].val.numRef.f, 'Datos!$C$2:$C$3')
            self.assertEqual([p.v for p in plot.series[0].cat.strRef.strCache.pt], ['A & B', '=Literal'])
            self.assertGreater(plot.anchor._from.col, len(headers))
            self.assertEqual(image.anchor._from.col, plot.anchor._from.col)
            self.assertGreater(image.anchor._from.row, plot.anchor.to.row)
            self.assertEqual(image.anchor.ext.cx, 2 * image.anchor.ext.cy)
            self.assertEqual(image._data(), png.getvalue())

    def test_invalid_map_does_not_replace_an_existing_workbook(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Original.xlsx'
            path.write_bytes(b'Original')
            with self.assertRaisesRegex(ValueError, 'PNG'):
                export_workbook(path, self.headers, self.rows, self.charts, image=(b'', 0, 0))
            self.assertEqual(path.read_bytes(), b'Original')

    def hypsometry_sheets(self):
        absolute = Worksheet('Absoluta', ('Área (km²)', 'Altitud (m)'), [(0., 1802.), (59.97, 502.)], (
            Chart('Hipsometría absoluta', 'Área (km²)', 'Altitud (m)', (Series('Curva', 0, 1),)),))
        relative = Worksheet('Adimensional', ('Área relativa', 'Altitud relativa'), [(0., 1.), (1., 0.)], (
            Chart('Hipsometría adimensional', 'Área relativa', 'Altitud relativa', (Series('Curva', 0, 1),)),))
        return absolute, relative

    def assert_linked_sheets(self, destination):
        with ZipFile(destination) as book:
            workbook = ET.fromstring(book.read('xl/workbook.xml'))
            self.assertEqual([node.get('name') for node in workbook.findall('.//{*}sheet')],
                             ['Absoluta', 'Adimensional'])
            for index, (name, end) in enumerate((('Absoluta', 502.), ('Adimensional', 0.)), 1):
                chart = ET.fromstring(book.read(f'xl/charts/chart{index}.xml'))
                series = chart.find('.//{*}scatterChart/{*}ser')
                self.assertIsNotNone(series)
                for axis, column in (('xVal', 'A'), ('yVal', 'B')):
                    formula = series.find(f'{{*}}{axis}//{{*}}f').text.replace("'", '')
                    self.assertEqual(formula, f'{name}!${column}$2:${column}$3')
                sheet = ET.fromstring(book.read(f'xl/worksheets/sheet{index}.xml'))
                self.assertEqual(float(sheet.find(".//{*}c[@r='B3']/{*}v").text), end)

    def test_two_sheets_link_each_scatter_chart_to_its_own_table(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'Hipsometría.xlsx'
            export_sheets(target, self.hypsometry_sheets())
            self.assert_linked_sheets(target)

    @unittest.skipUnless(shutil.which('soffice'), 'LibreOffice requerido para comprobar la conversión XLS')
    def test_legacy_xls_keeps_both_hypsometry_sheets_and_their_graphs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / 'Hipsometría.xls'
            export_sheets(target, self.hypsometry_sheets())
            self.assertEqual(target.read_bytes()[:8], bytes.fromhex('D0CF11E0A1B11AE1'))
            subprocess.run(['soffice', '-env:UserInstallation=' + (root / 'verificar').as_uri(),
                            '--headless', '--convert-to', 'xlsx', '--outdir', str(root), str(target)],
                           check=True, capture_output=True, timeout=90)
            self.assert_linked_sheets(target.with_suffix('.xlsx'))

    @unittest.skipUnless(shutil.which('soffice'), 'LibreOffice requerido para comprobar la conversión XLS')
    def test_legacy_xls_keeps_live_series_after_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / 'Pd clásico.xls'
            export_workbook(target, self.headers, self.rows, self.charts)
            with target.open('rb') as binary:
                self.assertEqual(binary.read(8), bytes.fromhex('D0CF11E0A1B11AE1'))
            subprocess.run(['soffice', '-env:UserInstallation=' + (root / 'verificar').as_uri(),
                            '--headless', '--convert-to', 'xlsx', '--outdir', str(root), str(target)],
                           check=True, capture_output=True, timeout=90)
            self.assert_linked_charts(target.with_suffix('.xlsx'))


if __name__ == '__main__':
    unittest.main()
