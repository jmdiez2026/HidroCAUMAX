"""Round-trip the simple rainfall workbook with the QGIS Excel libraries."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    import xlrd
    import xlwt
except ImportError:
    xlrd = xlwt = None

from caumax_consulta.clark_rain_import import read_rain_xls
from caumax_consulta.clark_xls import export_rain_xls


@unittest.skipUnless(xlrd and xlwt, 'These binary XLS tests require xlrd and xlwt.')
class RainImportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='hc-rain-import-')
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'Precipitación real.xls'

    def _write(self, *rows, extra_sheet=False):
        book = xlwt.Workbook()
        sheet = book.add_sheet('Pluviograma')
        if extra_sheet:
            book.add_sheet('Escorrentía')
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                if value is not None:
                    sheet.write(i, j, value)
        book.save(str(self.path))

    def test_roundtrip_midnight_dry_intervals_and_precision(self):
        start = datetime(2026, 12, 31, 23, 55)
        ends = tuple(300. * i for i in range(1, 186))
        depths = [0., 0.123456789012345, 3.141592653589793, 0., 0.2] * 37
        export_rain_xls(self.path, (start, ends, depths))
        self.assertEqual(read_rain_xls(self.path), (start, ends, depths))

    def test_short_final_interval_and_fractional_seconds(self):
        start = datetime(2026, 10, 19, 0, 20)
        ends = (1., 1_428.505, 2_857.010, 2_898.784129)
        depths = [0., 5., 10.321, 0.]
        export_rain_xls(self.path, (start, ends, depths))
        imported_start, imported_ends, imported_depths = read_rain_xls(self.path)
        self.assertEqual(imported_start, start)
        self.assertEqual(imported_depths, depths)
        self.assertEqual(len(imported_ends), len(ends))
        for expected, actual in zip(ends, imported_ends):
            self.assertAlmostEqual(expected, actual, delta=1e-6)

    def test_text_timestamp_and_decimal_comma(self):
        self._write(('Fecha y hora', 'Precipitación (mm)'), ('28/02/2024 23:59', None),
                    ('29/02/2024 00:01:30,5', '0,004'))
        self.assertEqual(read_rain_xls(self.path), (datetime(2024, 2, 28, 23, 59), (150.5,), [0.004]))

    def test_invalid_depths_and_dates_report_row(self):
        header = ('Fecha y hora', 'Precipitación (mm)')
        start = ('19/10/2026 00:20', None)
        end = ('19/10/2026 00:25', 0.)
        for value in (None, True, -0.5, 'nan', 'inf', 'n/d'):
            with self.subTest(depth=value):
                self._write(header, start, (end[0], value))
                with self.assertRaisesRegex(ValueError, 'Fila 3'):
                    read_rain_xls(self.path)
        for value in (start[0], '19/10/2026 00:19', '19/10/2026 00:20:00.5', '31/02/2026 00:25', None):
            with self.subTest(date=value):
                self._write(header, start, (value, 1.))
                with self.assertRaisesRegex(ValueError, 'Fila 3'):
                    read_rain_xls(self.path)
        for origin in ((start[0], 0.), ('19/10/2026 00:20:01', None)):
            self._write(header, origin, end)
            with self.assertRaisesRegex(ValueError, 'Fila 2'):
                read_rain_xls(self.path)

    def test_other_workbooks_are_rejected(self):
        header = ('Fecha y hora', 'Precipitación (mm)')
        start = ('19/10/2026 00:20', None)
        end = ('19/10/2026 00:25', 1.)
        self._write(header, start, end, extra_sheet=True)
        with self.assertRaisesRegex(ValueError, 'una sola hoja'):
            read_rain_xls(self.path)
        for rows in [(header, start), (('Fecha y hora', 'Caudal'), start, end), (header, start, (*end, 9.))]:
            self._write(*rows)
            with self.assertRaises(ValueError):
                read_rain_xls(self.path)
        self.path.write_bytes(b'Not an Excel file')
        with self.assertRaises(ValueError):
            read_rain_xls(self.path)
