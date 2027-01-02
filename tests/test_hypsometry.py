"""Qt curve axes, exact HI, mode selection and self-contained rendering."""
import os
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QRectF
from qgis.PyQt.QtGui import QColor, QImage
from caumax_consulta.hypsometry import (HYPSOMETRY_HIGHLIGHT_COLOR, HypsometricWidget,
                                       _abscissa_labels, _curve_image, _ordinate_labels, _tick,
                                       curve_chart_rect, curve_plot_data, curve_plot_point,
                                       render_hypsometric_png)
from caumax_consulta.hypsometry_data import build_hypsometric_curve


def analysis(heights=(0, 0, 0, 0, 0, 0, 0, 8), hi=.125, area=8.0):
    return SimpleNamespace(values={'hypsometric': hi}, diagnostics={
        'hypsometric_curve': build_hypsometric_curve(heights, area, hi),
    })


class HypsometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def test_altimetry_amplitude_is_ninety_percent_of_the_native_height(self):
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtTest import QTest
        from qgis.PyQt.QtWidgets import QDoubleSpinBox, QStyle, QStyleOptionSpinBox
        from caumax_consulta.hypsometry_distribution_widget import HypsometryDistributionWidget

        widget = HypsometryDistributionWidget()
        self.addCleanup(widget.close)
        widget.resize(600, 400)
        widget.set_amplitude(50.)
        spin = widget.amplitude_spin
        widget.show()
        for points in (10, 14):
            font = widget.font()
            font.setPointSize(points)
            widget.setFont(font)
            self.app.processEvents()
            native = QDoubleSpinBox.sizeHint(spin)
            self.assertEqual(spin.height(), round(.9 * native.height()))
            self.assertEqual(spin.width(), native.width())
            self.assertEqual(spin.text(), '50,0 m')

        option = QStyleOptionSpinBox()
        spin.initStyleOption(option)
        for control, value in ((QStyle.SC_SpinBoxUp, 51.), (QStyle.SC_SpinBoxDown, 50.)):
            button = spin.style().subControlRect(QStyle.CC_SpinBox, option, control, spin)
            self.assertFalse(button.isEmpty())
            QTest.mouseClick(spin, Qt.LeftButton, pos=button.center())
            self.assertEqual(spin.value(), value)
        self.assertTrue(widget.outlet_minimum_check.isChecked())

    def test_free_curve_menu_copies_tables_and_the_current_graph(self):
        from qgis.PyQt.QtCore import QPoint, Qt
        from qgis.PyQt.QtGui import QContextMenuEvent
        from qgis.PyQt.QtTest import QTest
        from qgis.PyQt.QtWidgets import QDialogButtonBox, QMenu
        from caumax_consulta.hypsometry_results import HypsometryResultsDialog

        widget = HypsometricWidget(free_basin=True)
        self.addCleanup(widget.close)
        widget.resize(600, 400)
        widget.set_analysis(analysis())
        widget.show()
        self.app.processEvents()

        def menu_at(point):
            self.app.sendEvent(widget.canvas, QContextMenuEvent(QContextMenuEvent.Mouse, point,
                                                               widget.canvas.mapToGlobal(point)))
            menu = next(menu for menu in widget.canvas.findChildren(QMenu) if menu.isVisible())
            self.assertEqual([action.text() for action in menu.actions() if not action.isSeparator()],
                             ['Tabla de resultados', 'Guardar imagen', 'Copiar',
                              'Exportar XLS', 'Zoom/Desplazar'])
            return menu

        menu = menu_at(QPoint(410, 110))  # Away from the curve.
        menu.actions()[0].trigger()
        menu.close()
        self.app.processEvents()
        results = widget.findChild(HypsometryResultsDialog)
        self.assertTrue(results.isVisible())
        self.assertEqual([results.tabs.tabText(i) for i in range(results.tabs.count())], ['Absoluta', 'Adimensional'])
        copy = next(button for button in results.findChild(QDialogButtonBox).buttons()
                    if button.text() == 'Copiar tabla')
        for index, last_area, first_elevation in ((0, '8', '8'), (1, '1', '1')):
            results.tabs.setCurrentIndex(index)
            table = results.tabs.currentWidget()
            self.assertEqual((table.rowCount(), table.columnCount()), (201, 2))
            self.assertEqual(table.item(0, 1).text(), first_elevation)
            self.assertEqual(table.item(200, 0).text(), last_area)
            copy.click()
            lines = self.app.clipboard().text().splitlines()
            self.assertEqual(len(lines), 202)
            self.assertEqual(lines[0].count('\t'), 1)
            self.assertEqual(lines[1], f'0\t{first_elevation}')
        table.setCurrentCell(0, 1)
        table.setFocus()
        QTest.keyClick(table, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(self.app.clipboard().text(), '1')
        results.close()
        self.app.processEvents()

        plot = widget.canvas
        point = curve_plot_point(widget.plot_data(), plot.plot_bounds(), 5,
                                 compact=plot.compact, font_family=plot.font().family())
        QTest.mouseClick(plot, Qt.LeftButton, pos=point.toPoint())
        self.assertIsNotNone(widget.selected_elevation_m())
        images = []
        for dimensionless in (False, True):
            widget.set_dimensionless(dimensionless)
            menu = menu_at(QPoint(410, 110))
            next(action for action in menu.actions() if action.text() == 'Copiar').trigger()
            menu.close()
            mime = self.app.clipboard().mimeData()
            self.assertTrue(mime.hasImage())
            png = bytes(mime.data('image/png'))
            image = QImage.fromData(png, 'PNG')
            self.assertEqual(image.width(), 2400)
            self.assertEqual(image.dotsPerMeterX(), 11811)
            images.append(png)
        self.assertNotEqual(images[0], images[1])

    def test_flat_curve_exports_a_defined_area_with_empty_relative_altitudes(self):
        widget = HypsometricWidget(free_basin=True)
        self.addCleanup(widget.close)
        widget.set_analysis(analysis(heights=(5, 5), hi=None))
        absolute, relative = widget._workbook_sheets()
        self.assertEqual(absolute.rows[-1], (8., 5.))
        self.assertEqual(relative.rows[0], (0., None))
        self.assertEqual(relative.rows[-1], (1., None))
        self.assertIn('desnivel nulo', relative.headers[1])

    def test_double_click_margin_cancels_pending_and_removes_only_selected_layer(self):
        from unittest.mock import Mock
        from qgis.PyQt.QtCore import QPoint, Qt
        from qgis.PyQt.QtTest import QTest
        from qgis.core import QgsProject, QgsVectorLayer
        widget = HypsometricWidget()
        self.addCleanup(widget.close)
        widget.set_analysis(analysis())
        widget.resize(600, 320)
        widget.show()
        self.app.processEvents()
        widget.select_quantile(1)
        project = QgsProject.instance()
        other = QgsVectorLayer('Point', 'unrelated', 'memory')
        project.addMapLayer(other)
        self.addCleanup(project.removeMapLayer, other.id())
        layer = QgsVectorLayer('Polygon', 'selection', 'memory')
        project.addMapLayer(layer)
        layer_id = layer.id()
        widget._selection_layer = layer
        pending = Mock(generation=widget._selection_generation, result={})
        widget._selection_task = pending
        QTest.mouseDClick(widget.canvas, Qt.LeftButton, pos=QPoint(2, 2))
        pending.cancel.assert_called_once()
        widget._selection_finished(pending, True)
        self.assertIsNone(widget.selection_state()['selected_index'])
        self.assertIsNone(project.mapLayer(layer_id))
        self.assertIsNotNone(project.mapLayer(other.id()))
        self.assertTrue(widget.selection_label.isHidden())

    def test_reset_during_raster_insertion_cannot_leave_yellow_overlay(self):
        import tempfile
        from osgeo import gdal
        from qgis.core import QgsProject
        widget = HypsometricWidget()
        self.addCleanup(widget.close)
        widget.set_analysis(analysis())
        widget.select_quantile(1)
        project = QgsProject.instance()
        original = widget._add_map_overlay
        added = []
        def insert(layer, **kwargs):
            result = original(layer, **kwargs)
            added.append(layer.id())
            widget.clear_selection()
            return result
        widget._add_map_overlay = insert
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'selection.tif')
            ds = gdal.GetDriverByName('GTiff').Create(path, 3, 3, 1, gdal.GDT_Byte)
            ds.SetGeoTransform((0, 1, 0, 3, 0, -1))
            ds.SetProjection('EPSG:4326')
            ds.GetRasterBand(1).Fill(1)
            ds = None
            task = SimpleNamespace(generation=widget._selection_generation,
                                   result=dict(path=path, count=9))
            widget._selection_task = task
            widget._selection_finished(task, True)
            self.assertEqual(len(added), 1)
            self.assertIsNone(project.mapLayer(added[0]))
            self.assertIsNone(widget._selection_layer)
            self.assertIsNone(widget.selection_state()['selected_index'])

    def test_dimensional_axes_run_from_highest_cota_to_full_basin_area(self):
        data = curve_plot_data(analysis())
        self.assertTrue(data['available'])
        self.assertEqual((data['x'][0], data['x'][-1]), (0, 8))
        self.assertEqual((data['y'][0], data['y'][-1]), (8, 0))
        self.assertIn('km²', data['x_label'])
        self.assertEqual(data['y_label'], 'Altitud (m)')
        self.assertTrue(all(a <= b for a, b in zip(data['x'], data['x'][1:])))
        self.assertTrue(all(a >= b for a, b in zip(data['y'], data['y'][1:])))

    def test_dimensionless_mode_and_checkbox_preserve_the_exact_mean_based_hi(self):
        source = analysis()
        self.assertNotAlmostEqual(source.diagnostics['hypsometric_curve']['auc_approx'], .125)
        widget = HypsometricWidget()
        self.addCleanup(widget.close)
        widget.set_analysis(source)
        self.assertFalse(widget.is_dimensionless())
        self.assertIn('0,12', widget.hi_label.text())
        widget.dimensionless_check.click()
        self.assertTrue(widget.is_dimensionless())
        data = widget.plot_data()
        self.assertEqual(data['x_limits'], (0, 1))
        self.assertEqual(data['y_limits'], (0, 1))
        self.assertEqual(data['hi'], .125)
        widget.set_analysis(source)
        self.assertTrue(widget.is_dimensionless())
        widget.set_dimensionless(False)
        self.assertFalse(widget.dimensionless_check.isChecked())

    def test_flat_basin_has_a_dimensional_curve_and_undefined_relative_height(self):
        source = analysis((100, 100, 100, 100), None, 2)
        dimensional = curve_plot_data(source)
        self.assertTrue(dimensional['available'])
        self.assertTrue(all(value == 100 for value in dimensional['y']))
        self.assertEqual(dimensional['y_ticks'], (100,))
        relative = curve_plot_data(source, True)
        self.assertFalse(relative['available'])
        self.assertIn('no tiene desnivel', relative['reason'])
        self.assertIsNone(relative['hi'])

    def test_dimensional_axis_labels_and_places_both_real_extrema(self):
        data = curve_plot_data(analysis((958.75, 970, 1040, 1125.25)))
        self.assertEqual(data['y_display_limits'], (958.75, 1125.25))
        self.assertEqual((data['y_ticks'][0], data['y_ticks'][-1]), (958.75, 1125.25))
        self.assertEqual((_ordinate_labels(data)[0], _ordinate_labels(data)[-1]), ('958,75', '1125,25'))
        for width in (320, 680):
            bounds = QRectF(0, 0, width, 260)
            chart = curve_chart_rect(bounds, compact=width < 500, data=data)
            self.assertAlmostEqual(curve_plot_point(data, bounds, 0, compact=width < 500).y(), chart.top())
            self.assertAlmostEqual(curve_plot_point(data, bounds, len(data['y']) - 1,
                                                   compact=width < 500).y(), chart.bottom())

    def test_missing_legacy_distribution_is_explicit_and_does_not_read_a_dem(self):
        widget = HypsometricWidget()
        self.addCleanup(widget.close)
        widget.set_analysis(SimpleNamespace(values={'hypsometric': .4}, diagnostics={}))
        self.assertFalse(widget.plot_data()['available'])
        self.assertIn('no contiene la distribución', widget.status_label.text())
        self.assertIn('0,4', widget.hi_label.text())
        self.assertFalse(curve_plot_data(analysis((float('nan'),), None))['available'])

    def test_dimensional_integer_grid_preserves_the_exact_area_and_hi(self):
        source = analysis((970, 990, 1015, 1050, 1125), .4565, 54.25)
        before = deepcopy(source.diagnostics)
        data = curve_plot_data(source)
        self.assertEqual(data['x_ticks'], tuple(range(0, 56, 5)))
        self.assertEqual(data['x_display_limits'], (0, 55))
        self.assertEqual(data['x_limits'], (0, 54.25))
        self.assertEqual(data['x'][-1], 54.25)
        self.assertEqual(data['y_limits'], (970, 1125))
        self.assertEqual((data['y'][0], data['y'][-1]), (1125, 970))
        self.assertEqual(data['hi'], .4565)
        self.assertEqual(_tick(data['hi']), '0,46')
        self.assertEqual(source.diagnostics, before)

    def test_free_curve_fits_fractional_area_and_keeps_real_altitude_extrema(self):
        source = analysis((620.828, 730, 903.784, 1040, 1350.946), .4068, 3.1087)
        widget = HypsometricWidget(free_basin=True)
        self.addCleanup(widget.close)
        widget.set_analysis(source)

        data = widget.plot_data()
        self.assertEqual(data['x_display_limits'], (0, 3.2))
        self.assertEqual(_abscissa_labels(data), ('0,0', '0,4', '0,8', '1,2', '1,6', '2,0', '2,4', '2,8', '3,2'))
        self.assertEqual(data['x'][-1], 3.1087)
        self.assertEqual(data['y_display_limits'], (620.828, 1350.946))
        self.assertEqual((_ordinate_labels(data)[0], _ordinate_labels(data)[-1]), ('620,83', '1350,95'))
        self.assertGreater(len(data['y_ticks']), len(curve_plot_data(source)['y_ticks']))
        self.assertEqual(curve_plot_data(source)['x_display_limits'], (0, 4))
        bounds = QRectF(0, 0, 300, 240)
        chart = curve_chart_rect(bounds, compact=True, data=data)
        point = curve_plot_point(data, bounds, len(data['x']) - 1, compact=True)
        self.assertAlmostEqual((point.x() - chart.left()) / chart.width(), 3.1087 / 3.2)

        widget.set_dimensionless(True)
        relative = widget.plot_data()
        self.assertEqual(relative['x_display_limits'], (0, 1))
        self.assertEqual(relative['y_display_limits'], (0, 1))
        self.assertEqual(_abscissa_labels(relative), _ordinate_labels(relative))
        self.assertEqual(_abscissa_labels(relative)[1], '0,1')

    def test_free_curve_keeps_distinct_ticks_for_sub_square_metre_area(self):
        widget = HypsometricWidget(free_basin=True)
        self.addCleanup(widget.close)
        widget.set_analysis(analysis(area=.00000025))

        data = widget.plot_data()
        self.assertIn('(m²)', data['x_label'])
        self.assertEqual(data['x_scale'], 1e6)
        self.assertGreaterEqual(data['x_display_limits'][1], .25)
        self.assertLess(data['x_display_limits'][1], .3)
        labels = _abscissa_labels(data)
        self.assertIn('0,02', labels)
        self.assertEqual(len(labels), len(set(labels)))

    def test_free_curve_selection_uses_the_yellow_map_highlight(self):
        bounds = QRectF(0, 0, 450, 260)
        for free_basin, color in ((True, HYPSOMETRY_HIGHLIGHT_COLOR), (False, '#FDA23A')):
            with self.subTest(free_basin=free_basin):
                data = curve_plot_data(analysis(), free_basin=free_basin)
                index = len(data['x']) // 2
                selection = data['y'][index], data['x'][index] / data['area_km2']
                position = curve_plot_point(data, bounds, index).toPoint()
                rendered = _curve_image(data, 450, 260, selection=selection)
                self.assertEqual(rendered.pixelColor(position), QColor(color))

    def test_small_basin_uses_explicit_square_metres_without_duplicate_integer_ticks(self):
        for area in (.54, .0025, .00000025):
            with self.subTest(area=area):
                data = curve_plot_data(analysis(area=area))
                self.assertIn('(m²)', data['x_label'])
                self.assertEqual(data['x'][-1], area)
                self.assertEqual(data['x_scale'], 1e6)
                self.assertGreater(data['x'][-1]*data['x_scale'], 0)
                self.assertGreaterEqual(data['x_display_limits'][1], area*1e6)
                self.assertEqual(len(data['x_ticks']), len(set(data['x_ticks'])))
                self.assertTrue(all(float(value).is_integer() for value in data['x_ticks']))

    def test_dimensionless_grid_keeps_distinct_fractional_labels_with_at_most_two_decimals(self):
        data = curve_plot_data(analysis(area=.54), True)
        self.assertEqual(data['x_ticks'], tuple(i/10 for i in range(11)))
        self.assertEqual(data['x_display_limits'], (0, 1))
        self.assertEqual(data['x_scale'], 1)
        labels = [_tick(value) for value in data['x_ticks']]
        self.assertEqual(len(set(labels)), 11)
        self.assertIn('0,1', labels)
        for value in (1008.753, .4565, -.0001, 1125, None):
            text = _tick(value)
            self.assertLessEqual(len(text.split(',')[1]) if ',' in text else 0, 2)
        self.assertEqual(_tick(-.0001), '0')

    def test_png_contains_the_scientific_curve_in_both_modes(self):
        for relative in (False, True):
            with self.subTest(relative=relative):
                blob = render_hypsometric_png(analysis(), relative)
                self.assertTrue(blob.startswith(b'\x89PNG\r\n\x1a\n'))
                image = QImage.fromData(blob, 'PNG')
                self.assertEqual((image.width(), image.height()), (1280, 600))
                blue = 0
                for y in range(0, image.height(), 2):
                    for x in range(0, image.width(), 2):
                        color = image.pixelColor(x, y)
                        blue += color.red() < 50 and color.green() > 80 and color.blue() > 130
                self.assertGreater(blue, 20)


if __name__ == '__main__':
    unittest.main()
