"""Clark workbook contents and safe publication without desktop Excel."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from caumax_consulta import clark_xls
from caumax_consulta.clark_engine import Event, solve

try:
    from openpyxl import load_workbook
except ImportError:
    load_workbook = None


@unittest.skipIf(load_workbook is None, 'openpyxl is optional')
class ClarkWorkbookTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'episodio.xlsx'
        self.start = datetime(2026, 12, 20, 23, 59)
        self.event = Event(self.start, self.start+timedelta(minutes=5), 60,
                           (90, 210), (18., 12.))

    def workbook(self, methods=('clark', 'modclark_ki')):
        self.result = solve(self.event, 1e6, 1., .25, 5.125, methods,
                            distances=[0, 1000], cell_areas=[250000, 750000],
                            po_cells=[0, 20])
        clark_xls.write_xlsx(self.path, self.result)
        book = load_workbook(self.path)
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames, ['Pluviograma', 'Escorrentía', 'Hidrogramas'])
        return book.worksheets

    def assert_links(self, sheet, columns, last, scatter=False):
        self.assertEqual(len(sheet._charts), 1)
        chart = sheet._charts[0]
        self.assertEqual(len(chart.series), len(columns))
        for series, column in zip(chart.series, columns):
            x, y = (series.xVal, series.yVal) if scatter else (series.cat, series.val)
            self.assertEqual(x.numRef.f, f"'{sheet.title}'!$C$21:$C${last}")
            self.assertEqual(y.numRef.f, f"'{sheet.title}'!${column}$21:${column}${last}")

    def test_irregular_input_and_resampled_rain_are_distinct(self):
        rain, runoff, _ = self.workbook()
        self.assert_links(rain, 'E', 22)
        self.assertEqual(rain['B21'].value, self.start+timedelta(seconds=90))
        self.assertEqual(rain['B22'].value, self.start+timedelta(seconds=210))
        self.assertEqual([rain[c].value for c in ('D21','E21','D22','E22')], [1.5, 18, 2, 12])
        self.assertEqual(rain['F21'].value, '=E21')
        self.assertEqual(rain['F22'].value, '=F21+E22')
        self.assertEqual(rain['G22'].value, '=E22*60/D22')
        self.assertEqual(rain['F5'].value, '=SUM(E21:E22)')
        self.assertEqual([runoff[f'D{r}'].value for r in range(21,26)], [12, 9, 6, 3, 0])
        self.assertEqual(runoff['B21'].value, self.start+timedelta(minutes=1))
        self.assertEqual(runoff['E22'].value, '=E21+D22')

    def test_clark_formulas_and_distributed_cell_losses(self):
        _, runoff, _ = self.workbook()
        self.assert_links(runoff, 'DGK', 25)
        self.assertEqual(runoff['F21'].value, 5.125)
        self.assertEqual(runoff['F22'].value, '=$F$21')
        self.assertEqual(runoff['H22'].value, '=IF(E22>F22,(E22-F22)^2/(E22+4*F22),0)')
        self.assertEqual(runoff['G21'].value, '=H21')
        self.assertEqual(runoff['G22'].value, '=MAX(0,H22-H21)')
        self.assertEqual(runoff['I22'].value, '=MAX(0,D22-G22)')
        # The impervious quarter contributes even when rain < the 15 mm mean.
        self.assertEqual(runoff['J21'].value, 15)
        self.assertEqual(runoff['K21'].value, 3)
        for i, depth in enumerate(self.result['methods']['modclark_ki']['excess_mm']):
            self.assertAlmostEqual(runoff[f'K{21+i}'].value, depth)
        self.assertEqual(runoff['L22'].value, '=L21+K22')
        self.assertEqual(runoff['M22'].value, '=MAX(0,D22-K22)')
        self.assertEqual(runoff['J9'].value, '=SUM(G21:G25)')
        self.assertEqual(runoff['J13'].value, '=SUM(K21:K25)')

    def test_hydrographs_include_origin_then_all_interval_starts(self):
        _, _, hydro = self.workbook()
        self.assert_links(hydro, 'DG', 26, scatter=True)
        self.assertEqual(hydro['B21'].value, self.start)
        self.assertEqual([hydro[f'{c}21'].value for c in 'ACDEFGHI'], [0]*8)
        self.assertGreater(hydro['G22'].value, 0)
        for i in range(5):
            row = 22+i
            self.assertEqual(hydro[f'B{row}'].value, self.start+timedelta(minutes=i))
            self.assertAlmostEqual(hydro[f'C{row}'].value, i/60)
            for key, q, arrival in [('clark','D','F'), ('modclark_ki','G','I')]:
                values = self.result['methods'][key]
                self.assertAlmostEqual(hydro[f'{q}{row}'].value, values['q'][i])
                self.assertAlmostEqual(hydro[f'{arrival}{row}'].value, values['arrival'][i])
        self.assertEqual(hydro['E22'].value, '=E21+D22*60')
        self.assertEqual(hydro['H26'].value, '=H25+G26*60')
        self.assertEqual(hydro['G5'].value, '=MAX(D22:D26)')
        self.assertEqual(hydro['G9'].value, '=MAX(G22:G26)')

    def test_single_method_has_no_phantom_series(self):
        for method in ('clark', 'modclark_ki'):
            with self.subTest(method=method):
                _, runoff, hydro = self.workbook((method,))
                self.assert_links(runoff, 'DG', 25)
                self.assert_links(hydro, 'D', 26, scatter=True)
                self.assertEqual(runoff['G13'].value, '=SUM(I21:I25)')
                self.assertEqual(hydro['E9'].value, '=E26')


class ClarkXlsPublicationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.destination = Path(folder.name)/'cálculo anterior.xls'
        self.destination.write_bytes(b'previous')

    def check_failure(self, error, payload, cancel_after_conversion=False):
        def convert(source, output):
            output.write_bytes(payload)

        with patch.object(clark_xls, 'write_xlsx', side_effect=lambda path, *_: path), \
                patch.object(clark_xls.chart_workbook, '_convert_xls', side_effect=convert) as converter:
            with self.assertRaises(error):
                clark_xls.export_xls(self.destination, {},
                                     cancelled=lambda: cancel_after_conversion and converter.called)
            converter.assert_called_once()
        self.assertEqual(self.destination.read_bytes(), b'previous')
        self.assertEqual(list(self.destination.parent.iterdir()), [self.destination])

    def test_rejects_mislabeled_zip_without_replacing_existing_xls(self):
        self.check_failure(OSError, b'PK\x03\x04not-an-xls')

    def test_cancel_after_conversion_preserves_existing_xls(self):
        self.check_failure(InterruptedError, bytes.fromhex('D0CF11E0A1B11AE1'), True)
