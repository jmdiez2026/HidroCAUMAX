"""Pd/T plots compare independent sources without changing the calculation."""
from copy import deepcopy
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QImage, QTextDocument
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsApplication

from caumax_consulta import basin_hydrology_widget as hydro
from caumax_consulta.chart_workbook import write_xlsx
from caumax_consulta.quantile_graphics import plot_curve_point
from test_basin_hydrology_widget import saved_state


class RainfallComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.plot = hydro._PrecipitationPlots(None)
        self.plot.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(self.plot.deleteLater)
        self.addCleanup(self.plot.close)
        self.plot.state = saved_state((32.8, 42.8, 50.6, 61.07, 77.87, 99.67),
                                      rainfall_overrides={'25': 64.33, '100': 180.25},
                                      input_period=100., input_precipitation=77.87)
        self.plot.resize(570, 230)
        self.plot.show()
        self.app.processEvents()

    def toggle(self, key):
        box = next(rect for rect, name in self.plot.legend_items() if name == key)
        QTest.mouseClick(self.plot, Qt.LeftButton, pos=box.center().toPoint())
        self.app.processEvents()

    def test_both_graphs_have_both_origins_and_keep_the_same_query(self):
        original = deepcopy(self.plot.state)
        _, known, forward, inverse = hydro._precipitation_plot_inputs(original)
        self.assertIn((100., 77.87), known)
        self.assertNotIn((100., 180.25), known)
        self.assertEqual(forward['flow'], 77.87)
        self.assertAlmostEqual(inverse['solutions'][0]['period'], 100.)
        layout = self.plot.plot_layout()
        image = self.plot.grab().toImage()
        for panel in (0, 1):
            cedex = plot_curve_point(layout, 100, 77.87, panel).toPoint()
            external = plot_curve_point(layout, 100, 180.25, panel).toPoint()
            self.assertEqual(image.pixelColor(cedex).name(), '#147eb5')
            self.assertEqual(image.pixelColor(external).name(), '#b22263')
            QTest.mouseClick(self.plot, Qt.LeftButton, pos=external)
            self.assertEqual(self.plot.selected, (100., 180.25))
        self.toggle('external')
        self.assertEqual(self.plot.hidden_series, {'external'})
        self.assertIsNone(self.plot.selected)
        self.assertLess(self.plot.plot_layout()['qmax'], layout['qmax'])
        self.toggle('cedex')
        self.assertEqual(self.plot.hidden_series, {'cedex', 'external'})
        self.assertLess(self.plot.plot_layout()['qmax'], 32.8)
        self.toggle('external')
        self.assertEqual(self.plot.plot_layout()['qmax'], layout['qmax'])
        # A hidden CEDEX line cannot be picked.
        QTest.mouseClick(self.plot, Qt.LeftButton, pos=cedex)
        self.assertIsNone(self.plot.selected)
        self.toggle('cedex')
        self.assertEqual(original, self.plot.state)
        self.assertFalse(self.plot.hidden_series)

    def test_cedex_curve_keeps_its_scale_and_selection_without_a_legend_item(self):
        plot = hydro._PrecipitationPlots(None, show_cedex_legend=False)
        self.addCleanup(plot.deleteLater)
        self.addCleanup(plot.close)
        plot.setAttribute(Qt.WA_DontShowOnScreen)
        plot.resize(570, 230)
        plot.show()
        means = (32.8, 42.8, 50.6, 61.07, 77.87, 99.67)
        for overrides in ({}, {'25': 64.33}):
            with self.subTest(overrides=overrides):
                plot.state = saved_state(means, rainfall_overrides=overrides,
                                         input_period=100., input_precipitation=77.87)
                self.app.processEvents()
                items = plot.legend_items()
                self.assertEqual([key for _, key in items], ['external'] if overrides else [])
                layout = plot.plot_layout()
                self.assertEqual(layout['legend'] > 0, bool(overrides))
                self.assertGreaterEqual(layout['qmax'], means[-1])
                image = plot._render_image(scale=3)
                for panel in (0, 1):
                    point = plot_curve_point(layout, 5., means[1], panel)
                    self.assertEqual(image.pixelColor((point * 3).toPoint()).name(), '#147eb5')
                    QTest.mouseClick(plot, Qt.LeftButton, pos=point.toPoint())
                    self.assertIsNotNone(plot.selected)
                    period, pd = plot.selected
                    self.assertAlmostEqual(period, 5., delta=.12)
                    self.assertAlmostEqual(pd, means[1], delta=.15)
                if overrides:
                    QTest.mouseClick(plot, Qt.LeftButton, pos=items[0][0].center().toPoint())
                    self.assertEqual(plot.hidden_series, {'external'})
                    self.assertEqual(plot.plot_layout()['qmax'], layout['qmax'])

    def test_free_basin_queries_and_plots_use_two_independent_rainfall_series(self):
        panel = hydro.BasinHydrologyWidget(free_basin=True)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        reference = (42., 55., 61., 73., 92., 111.)
        external = {'5': 45., '25': 95., '100': 133.}
        state = saved_state(reference, rainfall_overrides=external,
                            input_period=10., input_precipitation=73.)
        state['rainfall_results']['10']['statistics'] = dict(
            median_mm=60., min_mm=54., max_mm=70., stddev_mm=3.)
        panel.restore(state)

        def result_line(label, source):
            document = QTextDocument()
            document.setHtml(label.toolTip())
            return next((line for line in document.toPlainText().splitlines()
                         if source.lower() in line.lower()), '')

        self.assertEqual(result_line(panel.forward_label, 'CEDEX'),
                         'Pd-CEDEX · Pd(T10) = 61,00 mm')
        self.assertEqual(result_line(panel.forward_label, 'Externo'),
                         'Pd-Externo · Pd(T10) = 66,53 mm')
        self.assertEqual(result_line(panel.inverse_label, 'CEDEX'), 'Pd-CEDEX · T = 25 años')
        self.assertEqual(result_line(panel.inverse_label, 'Externo'), 'Pd-Externo · T = 12 años')
        self.assertEqual(panel.snapshot()['rainfall_results'], state['rainfall_results'])
        self.assertEqual(panel.snapshot()['rainfall_overrides'], external)

        plot = panel.plots
        plot.resize(640, 230)
        scale = 3
        image, layout = plot._render_image(scale), plot.plot_layout()
        self.assertEqual(len(layout['axes']), 1)
        for low, high, color in ((73., 92., '#147eb5'), (95., 133., '#b22263')):
            # Sample the interior of the log-scaled T25–T100 segment.
            # Several samples let the dashed external line have gaps.
            points = [(plot_curve_point(layout, 25.*math.pow(4., fraction),
                                        low + fraction*(high-low), 0)*scale).toPoint()
                      for fraction in (.25, .375, .5, .625, .75)]
            colors = {image.pixelColor(point.x()+dx, point.y()+dy).name() for point in points
                      for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
            self.assertIn(color, colors)

        panel.period_spin.setValue(2.)
        panel.precipitation_spin.setValue(42.)
        self.assertIn('42,00 mm', result_line(panel.forward_label, 'CEDEX'))
        self.assertIn('2 años', result_line(panel.inverse_label, 'CEDEX'))
        self.assertEqual(result_line(panel.forward_label, 'Externo'), 'Pd-Externo · Pd sin estimación')
        self.assertEqual(result_line(panel.inverse_label, 'Externo'), 'Pd-Externo · T sin estimación')

        panel.restore(saved_state((None,) * 6, rainfall_overrides=external,
                                  input_period=25., input_precipitation=95.))
        self.assertTrue(panel.period_spin.isEnabled())
        self.assertTrue(panel.precipitation_spin.isEnabled())
        self.assertIn('95,00 mm', result_line(panel.forward_label, 'Externo'))
        self.assertIn('25 años', result_line(panel.inverse_label, 'Externo'))
        self.assertFalse(result_line(panel.forward_label, 'CEDEX'))
        self.assertFalse(result_line(panel.inverse_label, 'CEDEX'))
        self.assertEqual([key for _, key in plot.legend_items()], ['external'])

    def test_reference_queries_ignore_the_low_external_pd_without_altering_model_inputs(self):
        state = saved_state((32.76, 42.76, 50.52, 61., 77.79, 99.55),
                            input_period=20., input_precipitation=31.57, extrapolate=True)
        panel = hydro.BasinHydrologyWidget()
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        panel.setAttribute(Qt.WA_DontShowOnScreen)
        panel.show()
        for rational in (True, False):
            with self.subTest(rational=rational):
                panel.set_rational_precipitation_style(rational)
                panel.restore(state)
                self.assertTrue(panel.reference_notice.isHidden())
                before = panel.forward_label.text(), panel.inverse_label.text()
                panel._edit_rainfall({10: 25.})
                self.assertFalse(panel.reference_notice.isHidden())
                self.assertIn('solo los rásteres del CEDEX', panel.reference_notice.text())
                self.assertIn('no se aplican al Método Racional', panel.reference_notice.text())
                self.assertEqual(before, (panel.forward_label.text(), panel.inverse_label.text()))
                self.assertNotIn('T posibles', panel.inverse_label.text())
                _, _, forward, inverse = hydro._precipitation_plot_inputs(panel.plots.state)
                self.assertAlmostEqual(forward['flow'], 58.447813956396)
                self.assertEqual(inverse['status'], 'unique')
                self.assertAlmostEqual(inverse['solutions'][0]['period'], 1.7933916139576613)
                self.assertTrue(inverse['extrapolated'])
                self.assertIn('referencia', hydro.describe_precipitation_estimates(panel.snapshot())['method_note'])
                self.assertAlmostEqual(hydro.estimate_precipitation_input(panel.snapshot(), 20.)['mean_mm'],
                                       52.23294870517708)
                panel.restore(dict(panel.snapshot(), extrapolate=False))
                panel.period_spin.setValue(10)
                panel.precipitation_spin.setValue(50.52)
                self.assertIn('50,52', panel.forward_label.text())
                self.assertIn('10', panel.inverse_label.text())
                self.assertEqual(hydro.estimate_precipitation_input(panel.snapshot(), 10.)['mean_mm'], 25.)
                panel._edit_rainfall({100: 0., 10: None})
                self.assertFalse(panel.reference_notice.isHidden())
                panel._edit_rainfall({100: None})
                self.assertTrue(panel.reference_notice.isHidden())
                self.assertEqual(hydro.estimate_precipitation_input(panel.snapshot(), 10.)['mean_mm'], 50.52)

    def test_external_only_remains_visible_and_exportable_without_reference(self):
        panel = hydro.BasinHydrologyWidget()
        self.addCleanup(panel.deleteLater)
        panel.restore(saved_state((None,) * 6, rainfall_overrides={'5': 22.}))
        self.assertFalse(panel.period_spin.isEnabled())
        self.assertFalse(panel.precipitation_spin.isEnabled())
        self.assertIn('Sin datos del CEDEX', panel.reference_notice.text())
        self.assertIn('no disponible', panel.forward_label.text())
        self.assertEqual(tuple(panel.plots.export_dataset()[1]), ((5., 22.),))
        self.assertEqual(hydro.estimate_precipitation_input(panel.snapshot(), 5.)['mean_mm'], 22.)
        panel.restore(saved_state())
        self.assertTrue(panel.period_spin.isEnabled())
        self.assertTrue(panel.precipitation_spin.isEnabled())
        self.assertTrue(panel.reference_notice.isHidden())

    def test_legend_fits_at_narrow_and_wide_sizes_and_restores_sources(self):
        for width in (256, 340, 580, 950):
            self.plot.resize(width, self.plot.heightForWidth(width))
            self.app.processEvents()
            items = self.plot.legend_items()
            self.assertEqual([key for _, key in items], ['cedex', 'external'])
            self.assertLess(items[0][0].right(), items[1][0].left())
            for rect, key in items:
                self.assertGreaterEqual(rect.left(), 0)
                self.assertLessEqual(rect.right(), width)
                self.assertLess(rect.bottom(), self.plot.plot_layout()['axes'][0].top())
                self.toggle(key)
                self.assertIn(key, self.plot.hidden_series)
                self.toggle(key)
                self.assertNotIn(key, self.plot.hidden_series)
        self.toggle('external')
        self.plot.state = saved_state()
        self.assertEqual([key for _, key in self.plot.legend_items()], ['cedex'])
        self.plot.state = saved_state(rainfall_overrides={'2': 0.})
        self.assertFalse(self.plot.hidden_series)
        self.assertEqual(len(self.plot.legend_items()), 2)

    def test_manual_points_and_read_only_exports_keep_separate_sources(self):
        query = dict(input_period=25., input_flow=64.33, cedex=((2., 32.8), (25., 61.07)),
                     external=((25., 64.33), (100., 82.25)))
        self.plot.state = hydro.PrecipitationPlotInputs(
            query, query['cedex'], dict(flow=61.07),
            dict(solutions=[dict(period=25.)], intervals=[]))
        headers, rows, charts = self.plot.export_dataset()
        self.assertEqual(headers[2:], ('Pd-CEDEX (mm)', 'Pd-Externo (mm)'))
        self.assertEqual(rows[1], (25., 64.33, 61.07, 64.33))
        self.assertIsNone(rows[2][2])
        self.assertIsNone(rows[0][3])
        self.toggle('cedex')
        self.assertEqual(self.plot.export_dataset(), (headers, rows, charts))
        png = hydro.render_precipitation_plots(self.plot.state)
        self.assertFalse(QImage.fromData(png).isNull())
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'pd.xlsx'
            write_xlsx(path, headers, rows, charts)
            with ZipFile(path) as book:
                for index in (1, 2):
                    content = book.read(f'xl/charts/chart{index}.xml')
                    self.assertEqual(content.count(b'<c:ser>'), 2)
                    for column in (b'C', b'D'):
                        self.assertIn(b'Datos!$' + column + b'$2:', content)

    def test_edit_hidden_series_and_reactivate_with_latest_values(self):
        panel = hydro.BasinHydrologyWidget()
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        panel.setAttribute(Qt.WA_DontShowOnScreen)
        panel.restore(self.plot.state)
        panel.resize(620, 1040)
        panel.show()
        self.app.processEvents()
        self.plot = panel.plots
        self.toggle('cedex')
        self.toggle('external')
        panel.rainfall_table.setCurrentCell(4, 4)
        self.app.clipboard().setText('271,52')
        QTest.keyClick(panel.rainfall_table, Qt.Key_V, Qt.ControlModifier)
        self.app.processEvents()
        self.assertEqual(self.plot.hidden_series, {'cedex', 'external'})
        self.assertEqual(len(self.plot.legend_items()), 2)
        self.assertEqual(hydro.estimate_precipitation_input(panel.snapshot(), 100.)['mean_mm'], 271.52)
        self.toggle('external')
        layout = self.plot.plot_layout()
        self.assertGreater(layout['qmax'], 271.52)
        for index in (0, 1):
            point = plot_curve_point(layout, 100., 271.52, index).toPoint()
            QTest.mouseClick(self.plot, Qt.LeftButton, pos=point)
            self.assertEqual(self.plot.selected, (100., 271.52))
        self.toggle('cedex')
        self.assertFalse(self.plot.hidden_series)
