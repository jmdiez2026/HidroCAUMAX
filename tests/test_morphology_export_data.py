"""Excel data follow the active morphology metric and keep labels editable."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from caumax_consulta.chart_workbook import export_workbook
from caumax_consulta.morphology_export_data import workbook_dataset
from caumax_consulta.morphology_geomorphons import GEOMORPHONS
from caumax_consulta.pfafstetter import METRICS, MODE


def viewer(mode, metric, headers, rows, *, data=None, field=None, analysis=None, relative=False):
    def item(text):
        return SimpleNamespace(text=lambda: text)

    table = SimpleNamespace(rowCount=lambda: len(rows), columnCount=lambda: len(headers),
                            horizontalHeaderItem=lambda i: item(headers[i]),
                            item=lambda row, col: item(rows[row][col]))
    return SimpleNamespace(data=data or SimpleNamespace(), table=table, field=field, analysis=analysis,
                           mode=SimpleNamespace(currentText=lambda: mode),
                           plot_metric=SimpleNamespace(currentText=lambda: metric),
                           relative=SimpleNamespace(isChecked=lambda: relative))


class MorphologyExportDataTests(unittest.TestCase):
    def test_histograms_keep_interval_labels_and_use_active_area_metric(self):
        for mode, unit in (('Altitud', 'm'), ('Pendiente D8', '%'), ('TRI de Riley', 'm')):
            with self.subTest(mode=mode):
                field = SimpleNamespace(name=mode, unit=unit, area=(125.1234, 500.2), valid_m2=625.3234)
                columns = (f'Intervalo ({unit})', 'Área (ha)', '% válido')
                displayed = (('0,1 – 1,8', '0,013', '20,01'), ('1,8 – 3,9', '0,050', '79,99'))
                headers, rows, (chart,) = workbook_dataset(viewer(mode, 'Área (m²)', columns, displayed,
                                                                    field=field))
                self.assertEqual(headers, (*columns, 'Área (m²)'))
                self.assertEqual(rows[0], (displayed[0][0], 125.1234 / 1e4, 100 * 125.1234 / 625.3234, 125.1234))
                self.assertEqual((chart.kind, chart.x_title, chart.y_title), ('bar', f'{mode} ({unit})', 'Área (m²)'))
                self.assertEqual((chart.series[0].x_column, chart.series[0].y_column), (0, 3))

    def test_geomorphons_link_existing_percentage_column_with_text_categories(self):
        chart_view = viewer(GEOMORPHONS, '% válido', ('Forma del relieve', 'Área (ha)', '% válido'),
                            (('01 · Cresta', '0,013', '11,11'), ('02 · Valle', '0,100', '88,89')),
                            field=SimpleNamespace(area=(125., 1000.), valid_m2=1125.))
        headers, rows, (chart,) = workbook_dataset(chart_view)
        self.assertEqual(len(headers), 3)
        self.assertEqual(rows[0][0], '01 · Cresta')
        self.assertEqual(rows[0][2], 100 * 125. / 1125.)
        self.assertEqual((chart.kind, chart.series[0].y_column), ('bar', 2))

    def test_pfafstetter_keeps_codes_and_graphs_percentage_of_the_basin(self):
        data = SimpleNamespace(area=250.5, official=SimpleNamespace(rows=(SimpleNamespace(inside_m2=110.35,
                                                                                         length_m=16.78655),)))
        dialog = viewer(MODE, METRICS[1], ('Río y código', 'Subcuenca', 'Área (ha)', 'Cauce (m)'),
                        (('Arroyo\n00100', '000206', '0,011', '16,79'),), data=data)
        dataset = workbook_dataset(dialog)
        _, rows, (chart,) = dataset
        self.assertEqual(rows, (('Arroyo\n00100', '000206', 110.35 / 1e4, 16.78655, 1, 100 * 110.35 / 250.5),))
        self.assertEqual((chart.kind, chart.series[0].x_column, chart.series[0].y_column), ('bar', 4, 5))
        with TemporaryDirectory() as folder:
            target = Path(folder) / 'Pfafstetter.xlsx'
            export_workbook(target, *dataset)
            with ZipFile(target) as book:
                sheet = ET.fromstring(book.read('xl/worksheets/sheet1.xml'))
                plot = ET.fromstring(book.read('xl/charts/chart1.xml'))
            self.assertEqual(sheet.find(".//{*}c[@r='B2']/{*}is/{*}t").text, '000206')
            self.assertEqual(plot.find('.//{*}barChart/{*}ser/{*}cat//{*}f').text, 'Datos!$E$2:$E$2')
            self.assertEqual(plot.find('.//{*}barChart/{*}ser/{*}val//{*}f').text, 'Datos!$F$2:$F$2')

    def test_dimension_series_starts_after_the_general_indicators(self):
        data = SimpleNamespace(dimensions=(('Superficie', 'km²', .185852123, ''),),
                               sections=((14.349123, 112.4321), (156.83, 106.65009)))
        dialog = viewer('Dimensiones', 'Anchura (km)', ('Indicador', 'Valor', 'Unidad'),
                        (('Superficie', '0,186', 'km²'), ('Anchura a 14,35 m', '112,432', 'm'),
                         ('Anchura a 156,83 m', '106,65', 'm')), data=data)
        headers, rows, (chart,) = workbook_dataset(dialog)
        self.assertEqual(headers[-2:], ('Distancia longitudinal (m)', 'Anchura (km)'))
        self.assertEqual(rows[0], ('Superficie', .185852123, 'km²', None, None))
        self.assertEqual(rows[1], ('Anchura a 14,35 m', 112.4321, 'm', 14.349123, 112.4321 / 1000))
        self.assertEqual((chart.series[0].first_row, chart.series[0].x_column, chart.series[0].y_column), (1, 3, 4))

    def test_hypsometry_uses_the_same_units_as_the_visible_curve(self):
        fraction, heights = [0., .3333312, 1.], [150.25, 115.567891, 100.25]
        curve = dict(fraction=fraction, elevation_m=heights, area_km2=.0154321, valid_count=8)
        analysis = SimpleNamespace(diagnostics={'hypsometric_curve': curve})
        for relative in (False, True):
            with self.subTest(relative=relative):
                dialog = viewer('Hipsometría', '', ('Superficie superior (%)', 'Cota (m)'),
                                (('0', '150,25'), ('33,33', '115,57'), ('100', '100,25')),
                                analysis=analysis, relative=relative)
                headers, rows, (chart,) = workbook_dataset(dialog)
                self.assertEqual(rows[1][:2], (100 * fraction[1], heights[1]))
                if relative:
                    self.assertEqual(headers[2], 'Cota relativa (%)')
                    self.assertAlmostEqual(rows[1][2], 100 * (heights[1] - heights[2]) / (heights[0] - heights[2]))
                    self.assertEqual((chart.series[0].x_column, chart.series[0].y_column), (0, 2))
                else:
                    self.assertEqual(headers[2], 'Superficie acumulada (m²)')
                    self.assertAlmostEqual(rows[-1][2], 15432.1)
                    self.assertEqual((chart.series[0].x_column, chart.series[0].y_column), (2, 1))
