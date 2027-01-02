"""Verify compact raster controls and the chart's click and hover entry points."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from osgeo import gdal
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QPushButton, QToolButton, QWidget
from qgis.core import QgsApplication, QgsLayerTreeModel, QgsProject, QgsRectangle
from qgis.gui import QgsLayerTreeView, QgsMapCanvas

from caumax_consulta.course_terrain_widget import CourseTerrainWidget
from caumax_consulta.terrain_distribution import DistributionRow
from caumax_consulta.terrain_raster_panel import TerrainRasterPanel
from caumax_consulta.terrain_raster_style import raster_class_colors, raster_palettes


class TerrainRasterControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.panel = TerrainRasterPanel(interactive=True)
        self.widget = self.panel.distribution_widget
        self.addCleanup(self.panel.close)
        self.addCleanup(self.panel.dispose)
        self.panel.setEnabled(True)
        self.panel.show()

    def show_distribution(self):
        self.widget.set_distribution(
            'Pendiente D8', '%', ((0., 10., None, .2, 60.), (10., 20., None, .1, 40.)),
            interval=10., raster_key='slope')
        self.panel._distribution_area.show()
        self.widget.show()

    def test_only_the_interactive_panel_omits_hillshade_and_flow_accumulation(self):
        ordinary = TerrainRasterPanel()
        self.addCleanup(ordinary.close)
        self.addCleanup(ordinary.dispose)
        self.assertIn('hillshade', ordinary.checkboxes)
        self.assertIn('accumulation', ordinary.checkboxes)
        self.assertEqual(tuple(self.panel.checkboxes),
                         tuple(key for key in ordinary.checkboxes if key not in ('hillshade', 'accumulation')))
        ordinary.set_context(object(), 'dem.tif', 'd8.tif')
        self.assertFalse(ordinary.activate_raster('tpi'))
        self.assertFalse(ordinary.checkboxes['tpi'].isChecked())

    def test_viewer_uses_the_same_checks_and_chooser_even_while_products_are_pending(self):
        panel = self.panel
        self.assertFalse(panel.activate_raster('tpi'))
        panel.set_context(object(), 'dem.tif', 'd8.tif')
        self.assertFalse(panel.activate_raster('hillshade'))
        self.assertFalse(panel.activate_raster('accumulation'))
        panel.suspend(True)
        self.assertFalse(panel.activate_raster('direction'))
        panel.suspend(False)
        self.assertIsNone(panel.active_raster_key)
        self.assertFalse(panel._checked_keys())
        events, tasks = [], []
        panel.raster_3d_changed.connect(lambda: events.append(panel.active_raster_key))
        manager = SimpleNamespace(addTask=tasks.append)
        with patch.multiple('caumax_consulta.terrain_raster_panel',
                            results_directory=lambda *args, **kwargs: '.',
                            QgsApplication=SimpleNamespace(taskManager=lambda: manager)):
            for key in ('tpi', 'geomorphons', 'direction', 'tpi', 'tpi'):
                self.assertTrue(panel.activate_raster(key))
                self.assertTrue(panel.checkboxes[key].isChecked())
                self.assertEqual(panel.active_raster.currentData(), key)
                self.assertEqual(panel.active_raster_key, key)
                self.assertEqual(events[-1], key)
                self.assertIsNone(panel.raster_3d_data())
            self.assertEqual([task.key for task in tasks], ['tpi'])
            panel.active_raster.setCurrentIndex(panel.active_raster.findData('geomorphons'))
            self.assertEqual(events[-1], 'geomorphons')
            # A failed previous request leaves the newer choice intact.
            tasks[0].finished(False)
            self.assertEqual(panel.active_raster_key, 'geomorphons')
            tasks[1].finished(False)
            self.assertEqual(events[-1], 'direction')
            tasks[2].finished(False)
            self.assertIsNone(events[-1])
            self.assertIsNone(panel.active_raster_key)
            self.assertFalse(panel._checked_keys())
            self.assertEqual([task.key for task in tasks], ['tpi', 'geomorphons', 'direction'])

    def test_viewer_activates_only_the_latest_requested_layer_and_restores_visibility(self):
        self.app.initQgis()
        panel = self.panel
        panel._project = QgsProject()
        model = QgsLayerTreeModel(panel._project.layerTreeRoot())
        tree = QgsLayerTreeView()
        tree.setModel(model)
        self.addCleanup(tree.close)
        canvas = QgsMapCanvas()
        self.addCleanup(canvas.close)
        canvas.setExtent(QgsRectangle(350000, 4620000, 352000, 4621000))
        canvas.setRotation(12)
        bounds = canvas.extent(), canvas.scale(), canvas.rotation()
        focused = []

        def focus(layer):
            focused.append(layer.id())
            tree.setCurrentLayer(layer)
            canvas.setExtent(layer.extent())  # Simulate another active-layer listener.

        panel._iface = SimpleNamespace(mapCanvas=lambda: canvas, setActiveLayer=focus)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = str(Path(folder.name) / 'raster.tif')
        dataset = gdal.GetDriverByName('GTiff').Create(path, 3, 3, 1, gdal.GDT_Float32)
        dataset.SetGeoTransform((10, 5, 0, 30, 0, -5))
        dataset.GetRasterBand(1).Fill(1)
        dataset = None
        panel.set_context(SimpleNamespace(cell_width=5, cell_height=5), path, path)
        self.addCleanup(panel.clear)

        def finish(key):
            task = panel._task
            self.assertEqual(task.key, key)
            task.result = path, 0., 2., 2.
            task.finished(True)

        manager = SimpleNamespace(addTask=lambda task: 1)
        with patch.multiple('caumax_consulta.terrain_raster_panel',
                            results_directory=lambda *args, **kwargs: folder.name,
                            QgsApplication=SimpleNamespace(taskManager=lambda: manager)):
            panel.activate_raster('tpi')
            panel.activate_raster('tri')
            panel.activate_raster('tpi')
            finish('tpi')
            first = panel.active_raster_node()
            self.assertEqual(focused, [first.layerId()])
            finish('tri')
            self.assertIs(tree.currentLayer(), first.layer())
            self.assertEqual(focused, [first.layerId()])

            second = panel._node('tri')
            second.setItemVisibilityChecked(False)
            panel._group.setItemVisibilityChecked(False)
            panel.activate_raster('tri')
            self.assertTrue(second.isVisible())
            self.assertIs(tree.currentLayer(), second.layer())
            self.assertIs(panel._group.children()[0], second)
            second.setItemVisibilityChecked(False)
            panel.activate_raster('tri')
            self.assertTrue(second.isVisible())
            self.assertEqual(focused, [first.layerId(), second.layerId(), second.layerId()])
            self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation()), bounds)

            panel.activate_raster('direction')
            panel.cancel_map_activation()
            finish('direction')
            self.assertEqual(panel.active_raster_key, 'direction')
            self.assertTrue(panel.checkboxes['direction'].isChecked())
            panel.activate_raster('geomorphons')
            panel.active_raster.setCurrentIndex(panel.active_raster.findData('tpi'))
            panel.active_raster.setCurrentIndex(panel.active_raster.findData('geomorphons'))
            finish('geomorphons')
            self.assertEqual(len(focused), 3)

    def test_action_controls_fit_and_read_left_to_right(self):
        panel, widget = self.panel, self.widget
        self.assertTrue(panel.slope_units.isVisible())
        self.assertIsNone(panel.export_button)
        self.assertFalse(any(button.text().startswith('Exportar ráster')
                             for button in panel.findChildren(QPushButton)))
        self.show_distribution()

        amplitude = widget.amplitude_spin
        self.assertIs(widget.amplitude_label.buddy(), amplitude)
        self.assertEqual(amplitude.accessibleName(), 'Amplitud del intervalo')
        self.assertEqual(widget.automatic_check.text(), 'Auto')
        self.assertEqual(widget.automatic_check.accessibleName(), 'Amplitud automática')
        self.assertEqual(panel.transparency_label.text(), 'Transp.')
        self.assertEqual(panel.transparency_label.accessibleName(), 'Transparencia')
        self.assertIs(panel.transparency_label.buddy(), panel.transparency_slider)
        self.assertEqual(panel.ramp_button.text(), 'Rampa')
        self.assertFalse(panel.ramp_button.icon().isNull())
        controls = (panel.slope_units, widget.amplitude_label, amplitude, widget.automatic_check,
                    panel.transparency_label, panel.transparency_slider)
        for width in (320, 380, 400, 420, 690):
            with self.subTest(width=width):
                panel.resize(width, 560)
                self.app.processEvents()
                rectangles = [control.rect().translated(control.mapTo(panel._row, QPoint()))
                              for control in controls]
                self.assertTrue(all(panel._row.rect().contains(rect) for rect in rectangles))
                for left, right in zip(rectangles, rectangles[1:]):
                    if left.bottom() >= right.top():
                        self.assertLess(left.right(), right.left())
                        self.assertLessEqual(abs(left.center().y() - right.center().y()), 2)
                    else:
                        self.assertGreater(right.top(), left.bottom())
                self.assertLessEqual(abs(rectangles[-2].center().y() - rectangles[-1].center().y()), 2)
                if width >= 400:
                    centers = [rect.center().y() for rect in rectangles]
                    self.assertLessEqual(max(centers) - min(centers), 2)

        panel.resize(400, 560)
        widget.set_amplitude(.5)
        QTest.qWait(20)
        self.assertEqual(amplitude.text(), '0,5 %')
        compact_width = amplitude.width()
        self.assertLess(compact_width, 62)
        self.assertGreaterEqual(amplitude.lineEdit().width(),
                                amplitude.fontMetrics().horizontalAdvance(amplitude.text()) + 2)

        widget.set_distribution('Acumulación flujo', 'celdas', ((0., 10., None, .3, 100.),),
                                interval=10., raster_key='accumulation')
        amplitude.selectAll()
        QTest.keyClicks(amplitude.lineEdit(), '1234567.875')
        QTest.keyClick(amplitude.lineEdit(), Qt.Key_Return)
        QTest.qWait(20)
        self.assertEqual(amplitude.value(), 1234567.875)
        self.assertEqual(amplitude.text(), '1234567,875 celdas')
        self.assertGreater(amplitude.width(), compact_width)
        self.assertGreaterEqual(amplitude.lineEdit().width(),
                                amplitude.fontMetrics().horizontalAdvance(amplitude.text()) + 2)
        for control in controls:
            self.assertTrue(panel._row.rect().contains(control.rect().translated(control.mapTo(panel._row, QPoint()))))

        panel.resize(380, 560)
        widget.set_distribution('Dirección flujo D8', '', ((1., 1., 'Este', .3, 100.),), categorical=True)
        self.app.processEvents()
        self.assertFalse(widget.amplitude_controls.isVisible())
        self.assertLessEqual(abs(panel.slope_units.geometry().center().y()
                                 - panel.transparency_slider.geometry().center().y()), 2)
        widget.set_amplitude(0.)
        self.show_distribution()
        self.app.processEvents()
        self.assertTrue(widget.amplitude_controls.isVisible())
        self.assertTrue(panel._row.rect().contains(panel.transparency_slider.geometry()))

    def test_change_ramp_updates_one_pinned_class_and_preserves_chart_table_state(self):
        panel, widget = self.panel, self.widget
        self.show_distribution()
        key = 'slope'
        layer = SimpleNamespace(id=lambda: 'slope-layer')
        node = SimpleNamespace(layer=lambda: layer)
        intervals = tuple(DistributionRow(f'{i}–{i+1}', .04, 4., i, i+1) for i in range(25))
        colors = raster_class_colors(key, intervals, unit='%')
        result = SimpleNamespace(rows=intervals, data=SimpleNamespace(unit='%'), categorical=False)
        panel._active_key, panel._distribution = key, result
        panel._distribution_layer_id, panel._distribution_colors = layer.id(), colors
        widget.set_distribution('Pendiente', '%', ((row.low, row.high, row.label, row.area_km2, row.percent)
                                                    for row in intervals), raster_key=key, colors=colors)
        widget.set_amplitude(.5)
        widget.table_button.click()
        table = widget.table
        self.app.processEvents()
        with patch.object(panel, 'active_raster_node', return_value=node), patch.object(
                panel._raster_hover, 'show') as mask, patch(
                'caumax_consulta.terrain_raster_panel.apply_raster_style') as style:
            panel._sync_ramp_choices()
            self.assertTrue(panel.ramp_button.isEnabled())
            actions = panel.ramp_button.menu().actions()
            self.assertEqual([action.text() for action in actions], [row[1] for row in raster_palettes(key)])
            self.assertTrue(actions[0].isChecked())
            self.assertTrue(all(not action.icon().isNull() for action in actions))
            panel._select_distribution(5, 'chart', pin=True)
            table.selectRow(5)
            scrollbar = table.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())
            scroll = scrollbar.value()
            self.assertGreater(scroll, 0)
            row = table.item(5, 0)
            rows_before = widget.rows
            palette = actions[1].data()
            actions[1].trigger()

            expected = raster_class_colors(key, intervals, unit='%', palette=palette)
            self.assertNotEqual(expected, colors)
            style.assert_called_once_with(layer, intervals, expected, categorical=False)
            mask.assert_called_with(node, (5, 6, False), False, color=expected[5])
            self.assertEqual(panel._pinned_index, 5)
            self.assertEqual(widget.active_index, 5)
            self.assertEqual(widget.color_for_index(5), expected[5].name())
            self.assertEqual(row.icon().pixmap(12, 12).toImage().pixelColor(5, 5), expected[5])
            self.assertEqual(row.background().color().name(), expected[5].name())
            self.assertTrue(row.isSelected())
            self.assertIs(table.item(5, 0), row)
            self.assertIs(widget.rows, rows_before)
            self.assertEqual(scrollbar.value(), scroll)
            self.assertEqual(widget.amplitude_spin.value(), .5)
            self.assertEqual(panel.raster_3d_data()['selection_color'], expected[5])

            panel._active_key = 'tri'
            panel._sync_ramp_choices()
            self.assertEqual(panel._ramp_actions.checkedAction().data(), 'default')
            panel._active_key = 'slope'
            panel._sync_ramp_choices()
            self.assertEqual(panel._ramp_actions.checkedAction().data(), palette)

    def test_viewer_uses_profile_button_geometry_and_compact_table_control(self):
        self.show_distribution()
        widget = self.widget
        profile_parent = QWidget()
        self.addCleanup(profile_parent.close)
        profile = CourseTerrainWidget(profile_parent, free_basin=True)
        button = self.panel.view_3d_button
        self.assertIs(button.parentWidget(), widget.plot)
        self.assertIs(button, widget.view_3d_button)
        self.assertEqual(button.text(), profile.view_3d_button.text())

        for width in (320, 380, 470, 680, 1090, 1450):
            with self.subTest(width=width):
                self.panel.resize(width, 560)
                self.app.processEvents()
                profile.plot.resize(widget.plot.width(), profile.plot.height())
                profile.plot.compact = widget.plot.width() < 500
                profile.plot.place_viewer_button()
                self.assertEqual(button.size(), profile.view_3d_button.size())
                self.assertEqual(button.font().pixelSize(), profile.view_3d_button.font().pixelSize())
                self.assertEqual(button.styleSheet(), profile.view_3d_button.styleSheet())
                self.assertEqual(button.x() + button.width(), widget.plot.width() - 3)
                self.assertEqual(button.y(), 3)
                self.assertLess(button.geometry().bottom(), widget.plot.chart_rect().top())
                title_right = widget.plot.width() - widget.chart_title_right_inset
                self.assertLess(title_right, button.x())

        table_button = widget.table_button
        self.assertEqual(table_button.text(), 'Tabla de resultados')
        previous_height = round(.9 * QToolButton.sizeHint(table_button).height())
        self.assertEqual(table_button.height(), round(.9 * previous_height))
        table_button.click()
        self.assertTrue(widget.table.isVisible())

    def test_chart_export_is_available_from_menu_and_area_columns_are_copyable(self):
        self.show_distribution()
        widget = self.widget
        self.assertFalse(any(button.text() == 'Exportar XLS' for button in widget.findChildren(QPushButton)))
        menu = widget.chart_menu.build_menu()
        self.addCleanup(menu.deleteLater)
        export = next(action for action in menu.actions() if action.text() == 'Exportar XLS')
        self.assertTrue(export.isEnabled())

        widget.table_button.click()
        table = widget.table
        for column, heading in ((1, 'Área (km²)'), (2, 'Área (%)')):
            header = table.horizontalHeaderItem(column)
            self.assertEqual(header.text(), heading)
            self.assertEqual(header.textAlignment(), int(Qt.AlignCenter))
            for row in range(table.rowCount()):
                self.assertEqual(table.item(row, column).textAlignment(), int(Qt.AlignCenter))
        table.selectRow(0)
        QTest.keyClick(table, Qt.Key_C, Qt.ControlModifier)
        expected = '\t'.join(table.item(0, column).text() for column in range(table.columnCount()))
        self.assertEqual(self.app.clipboard().text(), expected)

    def test_slope_range_control_and_off_chart_hover_or_pin(self):
        panel, widget = self.panel, self.widget
        panel.resize(400, 560)
        self.show_distribution()
        rows = ((0., 50., None, .5952, 59.52), (50., 100., None, .35, 35.),
                (100., 150., None, .05, 5.), (150., 780., None, .0048, .48))
        widget.set_distribution('Pendiente D8', '%', rows, raster_key='slope')
        panel._distribution = SimpleNamespace(
            rows=tuple(SimpleNamespace(low=row[0], high=row[1], code=None) for row in rows),
            categorical=False)
        self.app.processEvents()
        self.assertTrue(widget.full_range_check.isVisible())
        self.assertFalse(widget.full_range_check.isChecked())
        self.assertEqual(widget.range_caption.text(), 'Hasta 150 % · 99,52 % del área')
        self.assertLess(widget.full_range_check.mapTo(widget, QPoint()).y(), widget.plot.mapTo(widget, QPoint()).y())
        ramp = panel.ramp_button
        self.assertIs(ramp.parentWidget(), widget._range_controls)
        self.assertTrue(ramp.isVisible())
        self.assertLess(widget.range_caption.geometry().right(), ramp.geometry().left())
        self.assertLessEqual(abs(ramp.geometry().center().y() - widget.range_caption.geometry().center().y()), 2)

        panel._select_distribution(3, 'qgis')
        self.assertFalse(widget.full_range)
        self.assertFalse(widget.full_range_check.isChecked())
        self.assertIn('fuera del gráfico', widget.range_caption.text())
        panel._select_distribution(None, 'qgis')
        self.assertEqual(widget.range_caption.text(), 'Hasta 150 % · 99,52 % del área')

        widget.full_range_check.click()
        self.assertTrue(widget.full_range)
        self.assertEqual(widget.range_caption.text(), '')
        self.assertTrue(ramp.isVisible())
        widget.full_range_check.click()
        self.assertFalse(widget.full_range)
        panel._select_distribution(3, 'qgis', pin=True)
        self.assertTrue(widget.full_range)
        self.assertTrue(widget.full_range_check.isChecked())
        self.assertEqual(widget.active_index, 3)
        self.assertEqual(widget.range_caption.text(), '')

        for key, unit, values, category in (
                ('tri', 'm', rows, False),
                ('slope', '%', ((0., 10., None, .3, 100.),), False),
                ('direction', '', ((1., 1., 'Este', .3, 100.),), True)):
            with self.subTest(key=key):
                widget.set_distribution(key, unit, values, raster_key=key, categorical=category)
                self.app.processEvents()
                self.assertFalse(widget.full_range_check.isVisible())
                self.assertFalse(widget.range_caption.isVisible())
                self.assertFalse(widget.full_range)
                self.assertTrue(ramp.isVisible())
                self.assertEqual(ramp.geometry().right(), widget._range_controls.contentsRect().right())

    def test_graph_and_table_clicks_emit_pins_separately_from_previews(self):
        panel, widget = self.panel, self.widget
        panel.resize(420, 560)
        self.show_distribution()
        self.app.processEvents()
        clicked, hovered = [], []
        widget.interval_clicked.connect(clicked.append)
        widget.interval_hovered.connect(hovered.append)

        chart = widget.plot.chart_rect()
        point = chart.center().toPoint()
        point.setX(round(chart.left() + .75 * chart.width()))
        QTest.mouseClick(widget.plot, Qt.LeftButton, pos=point)
        self.assertEqual(clicked, [1])
        self.assertEqual(hovered, [])

        widget.table_button.click()
        item = widget.table.item(0, 0)
        point = widget.table.visualItemRect(item).center()
        QTest.mouseClick(widget.table.viewport(), Qt.LeftButton, pos=point)
        self.assertEqual(clicked, [1, 0])
        self.assertEqual(hovered, [])
