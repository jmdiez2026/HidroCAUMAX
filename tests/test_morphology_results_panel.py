"""The free-basin results pane can fold without losing selection or sizing."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel, QPushButton

import test_morphology_link as fixture
from caumax_consulta.pfafstetter import MODE


class MorphologyResultsPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.MorphologyLinkTests.setUpClass()

    def setUp(self):
        self.viewer = fixture.MorphologyLinkTests()
        self.addCleanup(self.viewer.doCleanups)
        self.viewer.setUp()

    def test_only_free_basin_can_fold_results(self):
        for basin in self.viewer.dialogs:
            with self.subTest(source=basin.query.source_kind):
                dialog = self.viewer.open_viewer(basin)
                self.assertFalse(hasattr(dialog, 'results_toggle'))
                self.assertEqual([box.text() for box in dialog.terrain_resolution_checks.values()],
                                 ['25 × 25 m', '5 × 5 m', '2 × 2 m'])
                self.assertGreater(dialog.interval.y(), dialog.mode.y())
                self.assertEqual(dialog.highlight_transparency.width(), 104)
                self.assertTrue(dialog.highlight_percentage.isVisible())
                self.assertTrue(dialog.title.isVisible())
                self.assertTrue(dialog.csv.isVisible())
                self.assertTrue(dialog.reset.isVisible())
                self.assertTrue(dialog.pick.isVisible())
                self.assertEqual(dialog.pdf.text(), 'Informe morfológico (PDF)')
                self.assertEqual([dialog.mode.itemText(i) for i in range(dialog.mode.count())],
                                 ['Dimensiones', 'Altitud', 'TRI de Riley', 'Pendiente D8',
                                  'Hipsometría', MODE, 'Geomorphons'])
                self.assertTrue(dialog.table.isVisible())
                dialog.close()

    def test_free_basin_places_terrain_and_map_controls_above_analysis_options(self):
        f = self.viewer.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        d = self.viewer.open_viewer(f.make_dialog())
        self.addCleanup(d.close)
        d.resize(1060,790)
        f.app.processEvents()
        self.assertEqual(d.width(), 1060)
        self.assertEqual([d.mode.itemText(i) for i in range(9)],
                         [MODE, 'Altimetría', 'Hipsometría', 'Pendiente', 'TRI', 'TPI',
                          'Geomorphons', 'Dirección flujo D8', 'Acumulación flujo'])
        self.assertEqual(d.mode.findText('Dimensiones'), -1)

        def find_visible(widget_type, text):
            return next(widget for widget in d.findChildren(widget_type)
                        if widget.isVisible() and widget.text() == text)

        def verify_row(*widgets):
            centres = [w.geometry().center().y() for w in widgets]
            self.assertLessEqual(max(centres)-min(centres),2)
            for left,right in zip(widgets,widgets[1:]):
                self.assertLess(left.geometry().right(),right.geometry().left())
            self.assertTrue(all(w.isVisible() and w.parent() is d for w in widgets))

        terrain = find_visible(QLabel, 'Resolución MDT')
        intervals = find_visible(QLabel, 'Intervalo')
        view = find_visible(QLabel, 'Vista')
        background = find_visible(QLabel, 'Fondo')
        transparency = find_visible(QLabel, 'Transparencia')
        zoom_in, zoom_out, fit = (find_visible(QPushButton, text) for text in ('+', '−', 'Encajar'))
        verify_row(terrain, *d.terrain_resolution_checks.values(), d.show_contours, intervals,
                   d.contour_interval, d.contour_labels, d.show_buffer, d.buffer_width, d.results_toggle)
        self.assertEqual([box.text() for box in d.terrain_resolution_checks.values()],
                         ['25x25 m', '5x5 m', '2x2 m'])
        self.assertEqual(d.results_toggle.text(), 'Resultados')
        verify_row(view, d.view, d.mode, background, d.background, transparency, d.highlight_transparency,
                   d.rotate, zoom_in, zoom_out, fit, d.export_excel, d.save_image, d.pdf)
        self.assertEqual(d.pdf.geometry().right(), d.results_toggle.geometry().right())
        self.assertIs(transparency.buddy(), d.highlight_transparency)
        self.assertLess(d.highlight_transparency.width(),104)
        self.assertLess(terrain.geometry().bottom(), d.view.y())
        analysis_y = d.plot_metric.mapTo(d, QPoint()).y()
        self.assertLess(d.view.geometry().bottom(), analysis_y)
        self.assertLess(analysis_y + d.plot_metric.height(), d.split.y())
        self.assertEqual(len([box for box in d.terrain_resolution_checks.values() if box.isChecked()]), 1)

        labels = [label.text() for label in d.findChildren(QLabel) if label.isVisible()]
        self.assertFalse(any(text.startswith(('Morfología    ·', 'Relieve activo')) for text in labels))
        self.assertNotIn('85 %', labels)
        d.highlight_transparency.setValue(75)
        self.assertAlmostEqual(d.highlight_opacity, .25)
        self.assertFalse(any(label.text() == '75 %' and label.isVisible() for label in d.findChildren(QLabel)))

        visible_buttons = {button.text() for button in d.findChildren(QPushButton) if button.isVisible()}
        self.assertFalse({'Exportar CSV', 'Mostrar todo', 'Cerrar', 'Seleccionar en QGIS'} & visible_buttons)
        self.assertEqual(d.pdf.text(), 'Informe PDF')
        self.assertTrue(d.qgis.isVisible())
        actions = d.qgis, d.export_excel, d.save_image, d.pdf, d.results_toggle
        for action in actions:
            native_height = QPushButton.sizeHint(action).height()
            self.assertEqual(action.height(), round(.8 * native_height), action.text())

    def test_raster_title_and_background_fit_when_switching_directly_from_altitude(self):
        from qgis.PyQt import sip
        from qgis.PyQt.QtWidgets import QStyle, QStylePainter
        from qgis.core import QgsRasterLayer
        from caumax_consulta.morphology_raster_view import RASTER_MODE

        f = self.viewer.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        basin = f.make_dialog()
        d = self.viewer.open_viewer(basin)
        panel = basin.terrain_raster_panel
        layer = QgsRasterLayer(str(f.dem), 'Pendiente D8', 'gdal')
        self.addCleanup(sip.delete, layer)
        state = dict(layer=layer, title=layer.name())
        self.enterContext(patch.object(panel, 'raster_3d_data', return_value=state))
        self.addCleanup(d.close)
        d.show_terrain_raster(panel)
        self.viewer.show_map(d, '2d', 'basin')
        d.resize(1060, 715)
        d.select_mode('Altitud')
        self.assertEqual(d.mode.toolTip(), 'Altimetría')
        d.mode.setCurrentText(RASTER_MODE)
        f.app.processEvents()
        fondo = next(w for w in d.findChildren(QLabel) if w.text() == 'Fondo')
        self.assertEqual(d.width(), 1060)
        self.assertLess(d.mode.geometry().right(), fondo.x())
        self.assertLess(fondo.geometry().right(), d.background.x())
        self.assertEqual(d.mode.currentText(), RASTER_MODE)

        def painted_text(combo):
            with patch.object(QStylePainter, 'drawControl') as draw:
                combo.grab()
            return next(option.currentText for control, option in
                        (call.args for call in draw.call_args_list) if control == QStyle.CE_ComboBoxLabel)

        self.assertTrue(painted_text(d.mode).startswith('Ráster'))
        self.assertTrue(painted_text(d.background).startswith('Relieve'))
        self.assertEqual(d.mode.toolTip(), f'{RASTER_MODE} · Pendiente D8')
        state['title'] = 'Sombreado multidireccional'
        panel.raster_3d_changed.emit()
        f.app.processEvents()
        self.assertEqual(d.mode.toolTip(), f'{RASTER_MODE} · {state["title"]}')
        self.assertEqual(d.mode.currentText(), RASTER_MODE)
        self.assertEqual(d.width(), 1060)
        d.resize(1240, d.height())
        f.app.processEvents()
        self.assertEqual(painted_text(d.mode), RASTER_MODE)
        self.assertEqual(painted_text(d.background), 'Relieve de la cuenca')

    def test_fold_preserves_width_and_map_selection_even_after_manual_resize(self):
        f = self.viewer.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        dialog = self.viewer.open_viewer(f.make_dialog())
        self.addCleanup(dialog.close)
        dialog.resize(1340, 860)
        f.app.processEvents()
        toggle = dialog.results_toggle
        parts = dialog.table, dialog.statistics_box, dialog.interpretation.panel
        self.assertTrue(toggle.isChecked())
        self.assertTrue(all(w.isVisible() for w in parts))
        sizes = dialog.split.sizes()
        widths = dialog.map.width(), dialog.chart.width()
        dialog.select_row(1)
        QTest.mouseClick(toggle, Qt.LeftButton)
        f.app.processEvents()
        self.assertFalse(toggle.isChecked())
        self.assertFalse(any(w.isVisible() for w in parts))
        self.assertEqual(dialog.split.sizes(), [dialog.split.width(), 0])
        self.assertGreater(dialog.map.width(), widths[0])
        self.assertGreater(dialog.chart.width(), widths[1])
        self.assertEqual(dialog.selected, 1)
        self.viewer.click_cell(dialog, 2, 2)
        selected = int(dialog.field.image[2, 2]) - 1
        self.assertEqual(dialog.selected, selected)
        toggle.click()
        f.app.processEvents()
        self.assertEqual(dialog.split.sizes(), sizes)
        self.assertTrue(all(w.isVisible() for w in parts))
        self.assertTrue(dialog.table.item(selected, 0).isSelected())

        dialog.split.moveSplitter(sizes[0] - 100, 1)
        manual_width = dialog.table.width()
        self.assertGreater(manual_width, sizes[1])
        toggle.click()
        dialog.resize(1450, 860)
        dialog.mode.setCurrentText('Hipsometría')
        f.app.processEvents()
        self.assertFalse(any(w.isVisible() for w in parts))
        toggle.click()
        f.app.processEvents()
        self.assertEqual(dialog.table.width(), manual_width)
        self.assertTrue(all(w.isVisible() for w in parts))
