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

    def test_xlsx_has_two_tables_and_two_editable_charts_on_one_sheet(self):
        path = self.folder / 'IDF-Pluviograma Sintético.xlsx'
        with patch('caumax_consulta.storm_blocks.calculate_storm', side_effect=AssertionError('No recalcular')):
            exporter.export_storm_workbook(path, self.result)
        with ZipFile(path) as book:
            for name in book.namelist():
                self.xml(book, name)
            document = self.xml(book, 'xl/workbook.xml')
            self.assertEqual([item.get('name') for item in document.findall('.//{*}sheet')],
                             ['IDF y Pluviograma'])
            self.assertNotIn('xl/worksheets/sheet2.xml', book.namelist())
            sheet = self.xml(book, 'xl/worksheets/sheet1.xml')
            for index, point in enumerate(self.result.idf, 36):
                self.assertEqual(self.value(sheet, f'A{index}'), point.duration_minutes)
                self.assertEqual(self.value(sheet, f'B{index}'), point.factor)
                self.assertEqual(self.value(sheet, f'C{index}'), point.intensity_mm_h)
                self.assertEqual(self.value(sheet, f'D{index}'), point.depth_mm)
            self.assertEqual(self.value(sheet, 'F36'), self.result.tc_point.duration_minutes)
            self.assertEqual(self.value(sheet, 'G36'), self.result.tc_point.intensity_mm_h)
            for index, block in enumerate(self.result.blocks, 36):
                for column, value in (('L', block.index), ('M', block.start_minutes),
                                      ('N', block.end_minutes), ('O', block.depth_mm),
                                      ('P', block.intensity_mm_h), ('Q', block.cumulative_mm)):
                    self.assertEqual(self.value(sheet, f'{column}{index}'), value)
            text = ''.join(node.text or '' for node in sheet.findall('.//{*}t'))
            self.assertIn(str(self.result.inputs.precipitation_mm).replace('.', ','), text)
            self.assertIn(SOURCE_URL, text)
            self.assertIn(REFERENCE_IMPLEMENTATION_URL, text)
            chart1 = self.xml(book, 'xl/charts/chart1.xml')
            chart2 = self.xml(book, 'xl/charts/chart2.xml')
            formulas1 = [node.text for node in chart1.findall('.//{*}f')]
            formulas2 = [node.text for node in chart2.findall('.//{*}f')]
            self.assertIn(f"'IDF y Pluviograma'!$C$36:$C${35 + len(self.result.idf)}", formulas1)
            self.assertIn("'IDF y Pluviograma'!$F$36:$F$36", formulas1)
            self.assertIn(f"'IDF y Pluviograma'!$E$36:$E${35 + len(self.result.idf)}", formulas1)
            self.assertEqual(self.value(sheet, 'B6'), 0)
            self.assertIn('$B$6', sheet.find(".//{*}c[@r='E36']/{*}f").text)
            self.assertEqual({node.get('sqref') for node in sheet.findall('.//{*}dataValidation')},
                             {'O6', 'B6'})
            self.assertIn("'IDF y Pluviograma'!$O$36:$O$45", formulas2)
            self.assertIn("'IDF y Pluviograma'!$AB$36:$AB$46", formulas2)
            self.assertIn("'IDF y Pluviograma'!$Y$36:$Y$45", formulas2)
            self.assertEqual(chart1.find('.//{*}logBase').get('val'), '10')
            self.assertEqual(len(chart2.findall('.//{*}scatterChart')), 1)
            self.assertEqual(len(chart2.findall('.//{*}barChart')), 1)
            drawing = self.xml(book, 'xl/drawings/drawing1.xml')
            self.assertEqual(len(drawing.findall('.//{*}graphicFrame')), 2)
            self.assertFalse(any(name.startswith('xl/media/') for name in book.namelist()))

    def test_style_settings_and_uniform_blocks_preserve_editable_values(self):
        result = calculate_storm(self.result.inputs, pattern='uniform')
        path = self.folder / 'uniforme.xlsx'
        exporter.export_storm_workbook(path, result, {
            'ordinate': 'precipitation', 'show_accumulated': False, 'grid': False, 'labels': True,
            'idf_style': {'color': '#123456', 'width': 3, 'line_style': 'dotted'},
            'block_style': {'color': '#abcdef', 'width': 2, 'line_style': 'solid'},
        })
        with ZipFile(path) as book:
            sheet = self.xml(book, 'xl/worksheets/sheet1.xml')
            self.assertEqual(self.value(sheet, 'O36'), result.blocks[0].depth_mm)
            self.assertEqual(self.value(sheet, 'P36'), result.blocks[0].intensity_mm_h)
            for address in ('L5', 'N5', 'L6', 'M6'):
                self.assertIsNone(sheet.find(f".//{{*}}c[@r='{address}']"))
            self.assertIsNone(sheet.find(".//{*}c[@r='R36']"))
            self.assertIsNone(sheet.find(".//{*}c[@r='S36']"))
            chart1 = self.xml(book, 'xl/charts/chart1.xml')
            self.assertEqual(chart1.find('.//{*}scatterChart/{*}ser/{*}spPr/{*}ln/{*}solidFill/{*}srgbClr').get('val'),
                             '123456')
            self.assertEqual(chart1.find('.//{*}prstDash').get('val'), 'dot')
            chart2 = self.xml(book, 'xl/charts/chart2.xml')
            self.assertEqual(len(chart2.findall('.//{*}scatterChart')), 0)
            self.assertIsNone(chart2.find('.//{*}majorGridlines'))
            self.assertEqual(chart2.find('.//{*}barChart/{*}ser/{*}val/{*}numRef/{*}f').text,
                             "'IDF y Pluviograma'!$O$36:$O$45")
            self.assertEqual(chart2.find('.//{*}barChart/{*}ser/{*}spPr/{*}solidFill/{*}srgbClr').get('val'),
                             'ABCDEF')
            self.assertEqual(chart2.find('.//{*}showVal').get('val'), '1')

    def test_excel_copies_the_effective_threshold_once_for_each_moisture_condition(self):
        path = self.folder / 'humedad.xlsx'
        rainfall = self.result.total_depth_mm
        for key, title, factor in (('normal', 'Normal Po-II', 1.0),
                                   ('dry', 'Suelo seco Po -I', 2.4191),
                                   ('wet', 'Suelo húmedo Po-III', 0.4417)):
            with self.subTest(condition=key):
                threshold = 8.27 * factor
                exporter.export_storm_workbook(path, self.result, {
                    'runoff_threshold_mm': threshold, 'antecedent_moisture': key,
                    'show_scs_runoff': True,
                })
                with ZipFile(path) as book:
                    sheet = self.xml(book, 'xl/worksheets/sheet1.xml')
                for address, expected in (('L5', 'Humedad Antecedente'), ('N5', title),
                                          ('L6', 'Po aplicado (mm)')):
                    self.assertEqual(sheet.find(f".//{{*}}c[@r='{address}']//{{*}}t").text, expected)
                self.assertEqual(self.value(sheet, 'M6'), threshold)
                self.assertAlmostEqual(self.value(sheet, 'S6'), rainfall)
                runoff = max(0., rainfall - threshold) ** 2 / (rainfall + 4 * threshold)
                self.assertAlmostEqual(self.value(sheet, 'U6'), runoff)
                self.assertAlmostEqual(self.value(sheet, 'W6'), runoff / rainfall)
                self.assertIn('$M$6', sheet.find(".//{*}c[@r='R45']/{*}f").text)

    def test_runoff_excel_uses_live_formulas_dashed_curves_sparse_points_and_selector(self):
        from caumax_consulta.runoff_comparison import storm_runoff
        data = storm_runoff(self.result.blocks, 18.27)
        path = self.folder / 'escorrentia.xlsx'
        for coefficient in (False, True):
            with self.subTest(coefficient=coefficient):
                exporter.export_storm_workbook(path, self.result, {
                    'runoff_threshold_mm': 18.27, 'show_scs_runoff': True,
                    'show_accumulated': True, 'show_runoff_coefficient': coefficient,
                    'selected_interval': 2, 'labels': False,
                })
                with ZipFile(path) as book:
                    for part in book.namelist():
                        self.xml(book, part)
                    sheet = self.xml(book, 'xl/worksheets/sheet1.xml')
                    self.assertEqual(sheet.find(".//{*}c[@r='N5']//{*}t").text, 'Normal Po-II')
                    self.assertEqual(self.value(sheet, 'M6'), 18.27)
                    self.assertEqual(self.value(sheet, 'O6'), 3)
                    self.assertAlmostEqual(self.value(sheet, 'U6'), data.total_mm)
                    self.assertAlmostEqual(self.value(sheet, 'W6'), data.event_coefficient)
                    self.assertAlmostEqual(self.value(sheet, 'Q6'), data.onset_minutes)
                    for i, block in enumerate(self.result.blocks):
                        r = 36 + i
                        for column, value in (('R', data.cumulative_mm[i]),
                                              ('S', data.incremental_mm[i]),
                                              ('T', data.interval_coefficients[i])):
                            self.assertAlmostEqual(self.value(sheet, f'{column}{r}'), value)
                            self.assertIsNotNone(sheet.find(f".//{{*}}c[@r='{column}{r}']/{{*}}f"))
                        self.assertIn('$O$6', sheet.find(f".//{{*}}c[@r='Y{r}']/{{*}}f").text)
                    self.assertEqual(sheet.find('.//{*}dataValidation').get('sqref'), 'O6')
                    self.assertEqual(sheet.find('.//{*}conditionalFormatting').get('sqref'), 'L36:V45')
                    self.assertIsNotNone(sheet.find(".//{*}c[@r='AA46']/{*}f"))
                    self.assertIsNotNone(sheet.find(".//{*}c[@r='AB46']/{*}f"))
                    self.assertIsNotNone(sheet.find(".//{*}c[@r='AC46']/{*}f"))
                    chart = self.xml(book, 'xl/charts/chart2.xml')
                    scatter = chart.find('.//{*}scatterChart')
                    series = {ser.find('{*}tx/{*}v').text: ser for ser in scatter.findall('{*}ser')}
                    po = series['Umbral de escorrentía (Po)']
                    self.assertEqual(po.find('.//{*}symbol').get('val'), 'circle')
                    self.assertIn('$M$36:$M$45', po.find('{*}xVal/{*}numRef/{*}f').text)
                    self.assertEqual(len(po.findall('{*}yVal/{*}numRef/{*}numCache/{*}pt')),
                                     int(data.onset_index is not None))
                    bars = chart.findall('.//{*}barChart/{*}ser')
                    self.assertEqual(len(bars), 3)
                    for series_bar in bars[:2]:
                        self.assertEqual(series_bar.find('{*}dLbls/{*}showVal').get('val'), '1')
                    self.assertIsNone(bars[2].find('{*}dLbls'))
                    if coefficient:
                        ci = series['Coeficiente de escorrentía (Ci)']
                        self.assertIsNotNone(ci.find('{*}spPr/{*}ln/{*}noFill'))
                        self.assertEqual(ci.find('.//{*}symbol').get('val'), 'circle')
                        self.assertNotIn('Precipitación acumulada', series)
                        self.assertNotIn('Escorrentía acumulada', series)
                    else:
                        for label, column in (('Precipitación acumulada', 'AB'), ('Escorrentía acumulada', 'AC')):
                            self.assertEqual(series[label].find('.//{*}prstDash').get('val'), 'dash')
                            self.assertIn(f'${column}$36:${column}$46',
                                          series[label].find('{*}yVal/{*}numRef/{*}f').text)
                        self.assertNotIn('Coeficiente de escorrentía (Ci)', series)

    def test_excel_axes_and_selection_follow_only_the_visible_series(self):
        path = self.folder / 'ejes.xlsx'
        for ordinate, rain, runoff, ci, source in (
                ('precipitation', True, False, False, 'O'),
                ('precipitation', False, True, False, 'S'),
                ('precipitation', False, True, True, 'S'),
                ('precipitation', False, False, True, None),
                ('precipitation', False, False, False, None),
                ('intensity', True, True, False, 'P'),
                ('intensity', True, False, False, 'P'),
                ('intensity', False, True, False, 'Z'),
                ('intensity', False, True, True, 'Z'),
                ('intensity', False, False, True, None)):
            with self.subTest(ordinate=ordinate, rain=rain, runoff=runoff, ci=ci):
                exporter.export_storm_workbook(path, self.result, {
                    'runoff_threshold_mm': 8.27, 'selected_interval': 9,
                    'ordinate': ordinate, 'show_precipitation': rain, 'show_scs_runoff': runoff,
                    'show_accumulated': True, 'show_runoff_coefficient': ci,
                })
                with ZipFile(path) as book:
                    sheet = self.xml(book, 'xl/worksheets/sheet1.xml')
                    chart = self.xml(book, 'xl/charts/chart2.xml')
                axes = {a.find('{*}axPos').get('val'): a for a in chart.findall('.//{*}valAx')}
                for side in ('l', 'r'):
                    self.assertIsNone(axes[side].find('{*}scaling/{*}max'))
                    self.assertEqual(axes[side].find('{*}scaling/{*}min').get('val'), '0')
                for col in ('O', 'P', 'Q', 'R', 'S', 'T'):
                    self.assertIsNotNone(sheet.find(f".//{{*}}c[@r='{col}45']/{{*}}v"))
                selection = sheet.find(".//{*}c[@r='Y45']/{*}f").text
                series = {s.find('{*}tx/{*}v').text: s for s in chart.findall('.//{*}ser')}
                self.assertEqual('Precipitación acumulada' in series, rain and not ci)
                self.assertEqual('Escorrentía (Ei)' in series, runoff)
                self.assertEqual('Escorrentía acumulada' in series, runoff and not ci)
                self.assertEqual('Coeficiente de escorrentía (Ci)' in series, ci)
                if source:
                    self.assertEqual(selection, f'IF(L45=$O$6,{source}45,NA())')
                    self.assertEqual(self.value(sheet, 'Y45'), self.value(sheet, source + '45'))
                else:
                    self.assertEqual(selection, 'NA()')
                    self.assertIsNone(series['Intervalo seleccionado'].find('{*}val//{*}pt'))
                    self.assertIsNotNone(axes['l'].find('{*}delete'))
                    if not ci:
                        self.assertIsNotNone(axes['r'].find('{*}delete'))
                if source == 'S':
                    self.assertIn('Escorrentía por bloque (mm)', ''.join(axes['l'].itertext()))
                    self.assertNotIn('Precipitación (Pi)', series)
                if source == 'Z':
                    self.assertIn('Intensidad de escorrentía (mm/h)', ''.join(axes['l'].itertext()))
                    self.assertNotIn('Intensidad (Ii)', series)

    def test_runoff_bars_use_hourly_rates_only_in_the_hyetograph(self):
        from caumax_consulta.runoff_comparison import storm_runoff
        path = self.folder / 'hietograma.xlsx'
        result = calculate_storm(self.result.inputs, block_count=7, block_minutes=45.48)
        runoff = storm_runoff(result.blocks, 42.13)
        self.assertGreater(runoff.total_mm, 0)
        for ordinate, factor in (('precipitation', 1.), ('intensity', 60 / 45.48)):
            with self.subTest(ordinate=ordinate):
                exporter.export_storm_workbook(path, result, {
                    'runoff_threshold_mm': 42.13, 'show_scs_runoff': True,
                    'ordinate': ordinate, 'show_accumulated': True,
                })
                with ZipFile(path) as book:
                    sheet = self.xml(book, 'xl/worksheets/sheet1.xml')
                    chart = self.xml(book, 'xl/charts/chart2.xml')
                series = {s.find('{*}tx/{*}v').text: s for s in chart.findall('.//{*}ser')}
                bars = series['Escorrentía (Ei)']
                self.assertEqual(bars.find('{*}spPr/{*}solidFill/{*}srgbClr').get('val'), 'EF6B64')
                self.assertIn('$Z$36:$Z$42', bars.find('{*}val/{*}numRef/{*}f').text)
                cached = {int(pt.get('idx')): float(pt.find('{*}v').text)
                          for pt in bars.findall('{*}val/{*}numRef/{*}numCache/{*}pt')}
                for i, ei in enumerate(runoff.incremental_mm):
                    r = 36 + i
                    self.assertAlmostEqual(self.value(sheet, f'S{r}'), ei)
                    self.assertAlmostEqual(self.value(sheet, f'AC{r + 1}'), runoff.cumulative_mm[i])
                    self.assertAlmostEqual(cached.get(i, 0.), ei * factor)
                    if ei > 0:
                        self.assertAlmostEqual(self.value(sheet, f'Z{r}'), ei * factor)
                        formula = sheet.find(f".//{{*}}c[@r='Z{r}']/{{*}}f").text
                        self.assertEqual(f'S{r}*60/(N{r}-M{r})' in formula, ordinate == 'intensity')
                self.assertIn('$AC$36:$AC$43',
                              series['Escorrentía acumulada'].find('{*}yVal/{*}numRef/{*}f').text)

    def test_actual_xls_extension_requires_a_valid_converted_binary(self):
        path = self.folder / 'aguacero.xls'
        signature = bytes.fromhex('D0CF11E0A1B11AE1')

        def convert(source, destination):
            self.assertTrue(source.is_file())
            with ZipFile(source) as book:
                self.assertIn('xl/charts/chart2.xml', book.namelist())
            destination.write_bytes(signature + b'fixture')

        with patch.object(exporter.workbook, '_convert_xls', side_effect=convert) as conversion:
            exporter.export_storm_workbook(path, self.result)
            conversion.assert_called_once()
        self.assertEqual(path.read_bytes(), signature + b'fixture')

    def test_interactive_xlsm_and_xls_use_explicit_excel_conversion_only(self):
        for suffix, config in (('.xlsm', {}), ('.xls', {'excel_click_link': True})):
            with self.subTest(suffix=suffix):
                path = self.folder / ('interactivo' + suffix)

                def convert(source, destination, idf_count, storm_count):
                    self.assertEqual((idf_count, storm_count),
                                     (len(self.result.idf), len(self.result.blocks)))
                    with ZipFile(source) as book:
                        self.assertIn('xl/charts/chart2.xml', book.namelist())
                    destination.write_bytes(b'converted fixture')

                with patch.object(exporter.excel_interaction, 'export_interactive_excel',
                                  side_effect=convert) as conversion:
                    exporter.export_storm_workbook(path, self.result, config)
                    conversion.assert_called_once()
                self.assertEqual(path.read_bytes(), b'converted fixture')
                with patch.object(exporter.excel_interaction, 'export_interactive_excel',
                                  side_effect=OSError('Excel no disponible')):
                    with self.assertRaises(OSError):
                        exporter.export_storm_workbook(path, self.result, config)
                self.assertEqual(path.read_bytes(), b'converted fixture')

    def test_excel_events_use_only_local_sheet_selectors_and_respect_existing_security(self):
        module = exporter.excel_interaction
        code = module._module_code(len(self.result.idf), len(self.result.blocks))
        self.assertIn('Range("B6").Value2', code)
        self.assertIn('Range("O6").Value2', code)
        self.assertIn('Application.Goto', code)
        self.assertIn('Watched.GetChartElement', module._CHART_CLASS)
        self.assertIn('Workbook_SheetSelectionChange', module._WORKBOOK_EVENTS)
        self.assertIn('AutomationSecurity = 3', module._CREATE_INTERACTIVE)
        self.assertNotIn('AccessVBOM', module._CREATE_INTERACTIVE)
        with patch.object(module, 'excel_powershell', return_value=None):
            self.assertFalse(any(ext == '.xlsm' for _, ext in exporter._export_filters()))
            with self.assertRaisesRegex(ValueError, 'Excel de escritorio'):
                module.export_interactive_excel(self.folder / 'source.xlsx',
                    self.folder / 'destination.xlsm', 10, 10)
        with patch.object(module, 'excel_powershell', return_value='excel-powershell'):
            self.assertEqual(exporter._export_filters()[0][1], '.xlsm')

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
                storm = self.xml(book, 'xl/worksheets/sheet1.xml')
                self.assertEqual(self.value(storm, 'O36'), latest.blocks[0].depth_mm)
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
