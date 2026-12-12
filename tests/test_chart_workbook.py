"""Verify that spreadsheet charts retain editable worksheet references."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.chart_workbook import Chart, Series, export_workbook, _column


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
                sheet = ET.fromstring(book.read('xl/worksheets/sheet1.xml'))
                self.assertEqual(sheet.find(".//{*}c[@r='B3']/{*}v").text, '55.125')
                self.assertEqual(sheet.find(".//{*}c[@r='A1']/{*}is/{*}t").text, self.headers[0])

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
