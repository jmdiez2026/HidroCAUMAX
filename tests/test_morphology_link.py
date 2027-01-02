"""Exercise linked map and chart selection in real QGIS basin dialogs."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QDate, QEvent, QObject, QPointF, QRectF, QTimer, Qt, pyqtSignal
from qgis.core import QgsPointXY, QgsRectangle
from qgis.gui import QgsMapMouseEvent, QgsMapToolPan, QgsRubberBand
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest

import test_drainage_dialog as fixture
from caumax_consulta.morphology_relief import Terrain, sample
from caumax_consulta.pfafstetter import MODE, Official
from caumax_consulta.pfafstetter_data import PfafstetterRecord


PINK_HIGHLIGHT = QColor('#ffd1e1')


class _MorphologyReply(QObject):
    status_changed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, parent, context):
        super().__init__(parent)
        self.result_text = 'Interpretación de prueba\n' + context['summary']
        self.status_text = ''
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.finished)
        self.timer.start(0)

    def cancel(self):
        self.timer.stop()


class MorphologyLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        f = self.fixture = fixture.DrainageDialogTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        f.query = replace(f.query,source_kind='rational')
        self.dialogs = (f.dialog,f.make_dialog())
        # Load both lazy subclasses before mocking their base, and keep the panel requests offline.
        self.enterContext(patch('caumax_consulta.basin_runoff_interpretation.BasinRunoffRequest', _MorphologyReply))
        self.enterContext(patch('caumax_consulta.hypsometry_interpretation.HypsometryRequest', _MorphologyReply))
        reply = patch('caumax_consulta.morphology_ai.MorphologyRequest', side_effect=_MorphologyReply)
        self.ai_request = reply.start()
        self.addCleanup(reply.stop)

    def wait(self,d):
        for _ in range(250):
            QTest.qWait(20)
            if d.task is None and (d.link is None or not d.link.timer.isActive()):
                self.assertIsNotNone(d.data,d.status.text())
                return
        self.fail(d.status.text())

    def open_viewer(self,basin):
        basin.show()
        basin._auto_hydrology_timer.stop()
        basin._refresh_flow_animation_button()
        self.assertTrue(basin.morphology_button.isEnabled())
        basin.morphology_button.click()
        d = basin._morphology_dialog
        self.wait(d)
        d.mode.setCurrentText('Altitud')
        self.show_map(d, '2d', 'plain')
        return d

    def show_map(self, d, view, background):
        d.view.setCurrentIndex(d.view.findData(view))
        d.background.setCurrentIndex(d.background.findData(background))

    def wait_for_interpretation(self, d, *labels):
        for _ in range(160):
            QTest.qWait(20)
            text = d.interpretation.answer.toPlainText()
            if text.startswith('Interpretación de prueba') and all(label in text for label in labels):
                return text
        self.fail(d.interpretation.answer.toPlainText())

    def test_view_background_date_and_one_kilometre_buffer_are_visual(self):
        basin = self.dialogs[0]
        d = self.open_viewer(basin)
        canvas = basin.iface.mapCanvas()
        original_extent = QgsRectangle(canvas.extent())
        original_analysis = d.analysis
        original_statistics = d.statistics
        original_dem = d.display_terrain
        self.assertEqual(d.buffer_width.value(), 1.)
        self.assertFalse(d.buffer_width.isEnabled())
        self.assertEqual({d.background.itemData(i) for i in range(d.background.count())},
                         {'plain', 'basin', 'area', 'satellite', 'google_relief', 'sentinel', 'multidirectional'})
        self.show_map(d, '2d', 'area')
        self.assertIs(d.map_terrain, original_dem)
        self.show_map(d, '2d', 'basin')
        clipped = d.map_terrain
        self.assertLess(np.count_nonzero(clipped.pixels[..., 3]),
                        np.count_nonzero(original_dem.pixels[..., 3]))

        west, south, east, north = d.data.extent
        wide_extent = (west-1400, south-1400, east+1400, north+1400)
        heights = np.full((120, 120), 120., dtype=np.float32)
        wide = Terrain(wide_extent, heights, np.full((*heights.shape, 4), 255, dtype=np.uint8))
        outcome = SimpleNamespace(terrain=wide)
        with patch('caumax_consulta.morphology_display_terrain.prepare_display_terrain',
                   return_value=outcome) as prepare, patch(
                       'caumax_consulta.morphology_dialog.QgsApplication.taskManager'):
            d.show_buffer.click()
            task = d._buffer_task
            self.assertTrue(d.buffer_width.isEnabled())
            self.assertEqual(d.buffer_distance, 1000)
            self.assertIsNotNone(task)
            self.assertTrue(task.run(), task.error)
            task.finished(True)
        self.assertEqual(prepare.call_args.kwargs['buffer_m'], 1000)
        cropped_buffer = d.map_terrain
        self.assertEqual(cropped_buffer.extent, wide_extent)
        self.assertGreater(np.count_nonzero(cropped_buffer.pixels[...,3]),
                           np.count_nonzero(clipped.pixels[...,3]))
        self.assertEqual(int(cropped_buffer.pixels[0,0,3]), 0)
        self.assertIs(d.display_terrain, original_dem)
        self.assertIs(d.analysis, original_analysis)
        self.assertEqual(d.statistics, original_statistics)
        self.assertEqual(canvas.extent(), original_extent)

        with patch('caumax_consulta.morphology_background.BackgroundLoader.request'):
            d.background.setCurrentIndex(d.background.findData('sentinel'))
            self.assertTrue(d.sentinel_date.isVisible())
            d.sentinel_date.setDate(QDate(2025, 7, 1))
            d.view.setCurrentIndex(d.view.findData('3d'))
            self.assertEqual(d.background.currentData(), 'sentinel')
            self.assertEqual(d.background_date, '2025-07-01')
            d.background.setCurrentIndex(d.background.findData('multidirectional'))
            self.assertFalse(d.sentinel_date.isVisible())
        self.assertFalse(d.map.grab().isNull())
        d.show_buffer.click()
        self.assertEqual(d.buffer_distance, 0)
        self.assertIs(d.display_terrain, original_dem)
        self.assertEqual(canvas.extent(), original_extent)
        d.close()

    def position(self,d,row,col):
        """Project the centre of one of the nine known fixture cells."""
        view = d.map
        view.grab()
        west,_,_,north = d.data.extent
        x,y = west+25*(col+.5),north-25*(row+.5)
        if d.view.currentData()=='3d':
            target,mesh = view.target,view.mesh
            self.assertIsNotNone(target)
            w,s,e,n = d.data.terrain.extent
            distance = (mesh.uv[0]-(x-w)/(e-w))**2+(mesh.uv[1]-(n-y)/(n-s))**2
            i = np.argmin(distance)
            self.assertLess(distance[i],.001)
            top,left = mesh.dest[0][i],mesh.dest[1][i]
            sx,sy,width,height = mesh.clip
            pos = target.topLeft()+QPointF((left-sx+.5)*target.width()/width,
                                           (top-sy+.5)*target.height()/height)
        else:
            scale,(cx,cy) = view.frame()
            pos = QRectF(view.rect()).center()+QPointF((x-cx)*scale,(cy-y)*scale)
        self.assertTrue(view.rect().contains(pos.toPoint()))
        return pos.toPoint()

    def click_cell(self,d,row,col):
        QTest.mouseClick(d.map,Qt.LeftButton,pos=self.position(d,row,col))
        self.assertTrue(d.table.selectedItems())

    def sample_classification(self,d):
        x,y,xx,yy = d.data.extent
        def piece(left,right,code,at_outlet):
            ring = ((left,y),(right,y),(right,yy),(left,yy),(left,y))
            return PfafstetterRecord('Río de prueba','A1004',code,2.,(right-left)*(yy-y),
                                     0.,at_outlet,((ring,),),())
        d.data.official = d.official = Official(rows=(piece(x,x+25,'A10041',False),
                                                    piece(x+25,xx,'A10042',True)),
                                              principal='Duero · A1004',subbasin='Río de prueba · A10042')
        d.official.prepare()

    def test_geomorphons_from_both_dialogs_and_qgis(self):
        for basin in self.dialogs:
            with self.subTest(method=basin.query.source_kind):
                d = self.open_viewer(basin)
                d.mode.setCurrentText('Geomorphons')
                self.wait(d)
                forms = d.data.geomorphons
                self.assertEqual(len(forms.area),10)
                self.assertEqual(forms.valid_m2,d.data.area)
                self.assertEqual(d.table.rowCount(),10)
                self.assertFalse(d.interval.isVisible())
                for view, background in (('2d','plain'),('3d','basin')):
                    self.show_map(d, view, background)
                    self.click_cell(d,1,1)
                    self.assertEqual(d.selected,int(forms.image[1,1])-1)
                    d.chart.grab()
                    index = (d.selected+1)%10
                    point = d.chart.hit.points[index].toPoint()
                    d.hint(d.chart,d.chart.mapToGlobal(point),index)
                    self.assertEqual(d.active_row,index)
                    d.preview_row(None)
                    QTest.mouseClick(d.chart,Qt.LeftButton,pos=point)
                    self.assertEqual(d.table.currentRow(),index)
                canvas = basin.iface.mapCanvas()
                d.qgis.click()
                d.pick.click()
                picker = canvas.mapTool()
                self.assertIs(picker,d.link.picker)
                west,_,_,north = d.data.extent
                pixel = picker.toCanvasCoordinates(QgsPointXY(west+37.5,north-37.5))
                press = QgsMapMouseEvent(canvas,QEvent.MouseButtonPress,pixel,Qt.LeftButton,Qt.LeftButton)
                picker.canvasPressEvent(press)
                event = QgsMapMouseEvent(canvas,QEvent.MouseButtonRelease,pixel,Qt.LeftButton)
                picker.canvasReleaseEvent(event)
                self.assertEqual(d.selected,int(forms.image[1,1])-1)
                self.wait(d)
                self.assertIn(d.table.item(d.selected,0).text(),
                              self.fixture.project.mapLayer(d.link.layer_id).name())
                d.close()
                self.assertIsNot(canvas.mapTool(),picker)
                basin.close()

    def test_map_to_table_and_table_to_map_in_both_methods(self):
        for basin in self.dialogs:
            with self.subTest(method=basin.query.source_kind):
                d = self.open_viewer(basin)
                self.assertEqual(d.highlight_transparency.value(),15)
                self.assertEqual(d.highlight_percentage.text(),'15 %')
                self.assertAlmostEqual(d.highlight_opacity,.85)
                self.assertEqual(int(d.table.item(0,1).textAlignment()),int(Qt.AlignRight|Qt.AlignVCenter))
                d.highlight_transparency.setValue(0)
                d.interval.setValue(2.)
                self.wait(d)
                self.assertEqual(d.table.rowCount(),6)
                self.assertEqual(d.field.area.sum(),d.analysis.area_m2)
                for view, background in (('2d','plain'),('3d','basin')):
                    self.show_map(d, view, background)
                    if view=='3d':
                        d.rotate.click()
                    d.map.zoom_by(1)
                    self.click_cell(d,0,2)  # 108 m, on the second bin's lower edge.
                    self.assertEqual(d.selected,1)
                    self.assertEqual(d.table.currentRow(),1)
                    self.assertIn('108',d.legend.text())
                    d.table.selectRow(5)
                    self.assertEqual(d.selected,5)
                    point = self.position(d,2,1)  # 117 m
                    rendered = d.map.grab().toImage()
                    self.assertEqual(rendered.pixelColor(point*rendered.devicePixelRatio()),
                                     PINK_HIGHLIGHT)
                    d.map.fit()
                self.show_map(d, '2d', 'basin')
                d.mode.setCurrentText('Hipsometría')
                self.click_cell(d,0,0)
                self.assertEqual(d.selected,d.table.currentRow())
                z = d.analysis.diagnostics['hypsometric_curve']['elevation_m'][d.selected]
                self.assertTrue(106 <= z < 108)
                d.table.selectRow(100)
                self.assertEqual(d.selected,100)
                d.mode.setCurrentText('Dimensiones')
                self.click_cell(d,0,2)
                offset = len(d.data.dimensions)
                self.assertGreaterEqual(d.selected,0)
                self.assertEqual(d.table.currentRow(),offset+d.selected)
                d.table.selectRow(offset+7)
                self.assertEqual(d.selected,7)
                d.table.selectRow(1)
                self.assertEqual((d.selected,d.dimension_row),(-1,1))
                self.sample_classification(d)
                d.mode.setCurrentText(MODE)
                self.assertEqual(d.mode.findText('Red D8'),-1)
                self.assertFalse(d.threshold.isVisible())
                self.assertIn('A10042',d.status.text())
                self.click_cell(d,0,0)
                self.assertEqual(d.selected,0)
                self.click_cell(d,1,1)
                self.assertEqual(d.selected,1)
                self.assertEqual(d.table.currentRow(),1)
                d.close()
                basin.close()

    def test_linked_layer_refreshes_after_width_and_contour_changes(self):
        def snapshot(layer):
            ds = gdal.Open(layer.source())
            return layer.source(),ds.GetRasterBand(1).Checksum()

        for basin in self.dialogs:
            with self.subTest(method=basin.query.source_kind):
                d = self.open_viewer(basin)
                self.assertFalse(d.show_contours.isChecked())
                self.assertIsNone(d.contour_labels)
                d.qgis.click()
                self.assertIsNotNone(d.link,d.status.text())
                layer = self.fixture.project.mapLayer(d.link.layer_id)
                automatic = snapshot(layer)
                d.interval.setValue(2.)
                self.wait(d)
                fixed = snapshot(layer)
                self.assertNotEqual(automatic[0],fixed[0])
                self.assertNotEqual(automatic[1],fixed[1])
                d.contour_interval.setValue(2.5)
                d.show_contours.setChecked(True)
                self.wait(d)
                self.assertEqual(d.contours.interval,2.5)
                first = snapshot(layer)
                self.assertNotEqual(fixed[1],first[1])
                self.assertIn('2,5 m',layer.name())
                d.contour_interval.setValue(4.)
                self.wait(d)
                self.assertNotEqual(first[1],snapshot(layer)[1])
                self.assertIn('4 m',layer.name())
                d.show_contours.setChecked(False)
                self.wait(d)
                self.assertEqual(snapshot(layer),fixed)
                self.assertEqual(layer.id(),d.link.layer_id)
                self.sample_classification(d)
                d.mode.setCurrentText(MODE)
                d.table.selectRow(0)
                self.wait(d)
                self.assertIn('A10041',layer.name())
                marked = snapshot(layer)
                d.table.selectRow(1)
                self.wait(d)
                self.assertIn('A10042',layer.name())
                self.assertNotEqual(marked[1],snapshot(layer)[1])
                self.assertEqual(layer.id(),d.link.layer_id)
                d.close()
                basin.close()

    def test_free_contours_follow_basin_relief_until_edited_and_reuse_lines_for_labels(self):
        from caumax_consulta.contour_levels import suggest_contour_interval

        f = self.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        basin = f.make_dialog()
        d = self.open_viewer(basin)
        self.addCleanup(d.close)
        self.assertTrue(d.show_contours.isChecked())
        self.assertTrue(d.contour_labels.isEnabled())
        self.assertFalse(d.contour_labels.isChecked())
        self.assertFalse(d.contours.show_labels)
        self.assertEqual(d.contours.interval, suggest_contour_interval(112., 118.))
        layer = f.project.mapLayer(d.link.layer_id)
        self.wait(d)
        original_source = layer.source()
        lines = d.contours
        with patch('caumax_consulta.morphology_dialog.build_contours') as generate:
            d.contour_labels.click()
            self.wait(d)
            self.assertTrue(d.contours.show_labels)
            self.assertIs(d.contours, lines)
            self.assertNotEqual(layer.source(), original_source)
            d.contour_labels.click()
            self.wait(d)
            self.assertEqual(layer.source(), original_source)
            generate.assert_not_called()
        preference = basin.hypsometry_widget.distribution.outlet_minimum_check
        preference.click()
        self.wait(d)
        self.assertEqual(d.contour_interval.value(), suggest_contour_interval(106., 118.))
        d.contour_interval.setValue(2.5)
        d.contour_labels.click()
        d.show_contours.click()
        self.assertFalse(d.contour_labels.isEnabled())
        self.assertIsNone(d.contours)
        preference.click()
        self.wait(d)
        self.assertEqual(d.contour_interval.value(), 2.5)
        d.show_contours.click()
        for action in (d.show_hypsometry, d.show_altitude, d.prepare_general_open):
            action()
            self.show_map(d, '2d', 'basin')
            self.assertTrue(d.contours.show_labels)
            self.assertEqual(d.contours.interval, 2.5)
            self.assertEqual(d.contour_interval.value(), 2.5)

    def test_selected_raster_cells_replace_the_full_drape_on_both_views(self):
        from qgis.PyQt import sip
        from qgis.core import QgsPalettedRasterRenderer, QgsRasterLayer
        from caumax_consulta.terrain_distribution import RasterData
        from caumax_consulta.terrain_raster_style import category_palette

        f = self.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        basin = f.make_dialog()
        d = self.open_viewer(basin)
        layer = QgsRasterLayer(str(f.directions), 'Dirección D8', 'gdal')
        self.addCleanup(sip.delete, layer)
        palette = category_palette('direction')
        colors = {code: QColor(color) for code, _, color in palette}
        layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, [
            QgsPalettedRasterRenderer.Class(code, colors[code], name) for code, name, _ in palette]))
        cells = gdal.Open(str(f.directions)).ReadAsArray()[1:4, 1:4]
        data = RasterData('direction', '', d.data.extent, cells, np.ones_like(cells, bool), None, 0, 128, 625.)
        state = dict(layer=layer, data=data, title=layer.name())
        panel = basin.terrain_raster_panel
        self.enterContext(patch.object(panel, 'raster_3d_data', return_value=state))
        self.addCleanup(d.close)
        d.show_terrain_raster(panel)

        def display(code, transparency=0, layer_opacity=1.):
            state.update(selection=(code, code, True) if code is not None else None,
                         selection_color=colors.get(code))
            layer.renderer().setOpacity(layer_opacity)
            d.highlight_transparency.setValue(transparency)
            panel.raster_3d_changed.emit()
            image = d.map.grab().toImage()
            return tuple(image.pixelColor(point * image.devicePixelRatio()) for point in points)

        for camera in ('2d', '3d'):
            with self.subTest(camera=camera):
                self.show_map(d, camera, 'basin')
                f.app.processEvents()
                points = self.position(d, 0, 0), self.position(d, 2, 2)
                full = display(None)
                ground = display(2, 100)
                self.assertNotEqual(full, ground)
                filtered = d.map.cache
                self.assertEqual(display(2), (colors[2], ground[1]))
                self.assertEqual(display(32), (ground[0], colors[32]))
                blended, other = display(2, 50, .5)
                self.assertEqual(other, ground[1])
                for actual, color, base in zip(blended.getRgb(), colors[2].getRgb(), ground[0].getRgb()):
                    self.assertAlmostEqual(actual, .25 * color + .75 * base, delta=1)
                self.assertEqual(display(2, layer_opacity=0.), ground)
                if camera == '3d':
                    self.assertIsNotNone(filtered)
                    self.assertIs(d.map.cache, filtered)
                self.assertEqual([data.value_at(*d.map._ground_at(point)[:2]) for point in points], [2, 32])
                self.assertEqual(display(None), full)

    def test_free_contour_editor_resizes_for_units_decimals_and_spin_arrows(self):
        from qgis.PyQt.QtWidgets import QDoubleSpinBox, QStyle, QStyleOptionSpinBox

        f = self.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        d = self.open_viewer(f.make_dialog())
        self.addCleanup(d.close)
        d.show_contours.setChecked(False)
        spin = d.contour_interval
        for value in (1., 2.5, 99999.999, .001, 10.):
            with self.subTest(value=value):
                spin.setValue(value)
                f.app.processEvents()
                self.assertTrue(spin.text().endswith(' m'))
                self.assertGreaterEqual(spin.lineEdit().width(), spin.fontMetrics().horizontalAdvance(spin.text())+4)
                if value == 1.:
                    self.assertLess(spin.width(), QDoubleSpinBox.sizeHint(spin).width())
                option = QStyleOptionSpinBox()
                spin.initStyleOption(option)
                for arrow in (QStyle.SC_SpinBoxUp, QStyle.SC_SpinBoxDown):
                    area = spin.style().subControlRect(QStyle.CC_SpinBox, option, arrow, spin)
                    self.assertFalse(area.isEmpty())
                    self.assertTrue(spin.rect().contains(area))
                    self.assertFalse(spin.lineEdit().geometry().intersects(area))

    def test_free_altitude_reference_changes_classes_and_curve_but_not_terrain(self):
        from caumax_consulta.morphology_export_data import workbook_dataset
        from caumax_consulta.morphology_threshold import threshold_result

        f = self.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        basin = f.make_dialog()
        d = self.open_viewer(basin)
        preference = basin.hypsometry_widget.distribution.outlet_minimum_check
        self.assertTrue(preference.isChecked())
        d.interval.setValue(5.)
        self.wait(d)
        original = d.data
        self.assertEqual(d.field.edges.tolist(), [112., 117., 118.])
        self.assertEqual(d.field.area.tolist(), [7*625., 2*625.])
        self.assertEqual(threshold_result(original, 'Altitud', 112).percent, 100.)
        self.assertEqual(original.origin, original.outlet)
        self.assertAlmostEqual(original.dimensions[2][2], original.dimensions[3][2])
        d.mode.setCurrentText('Dimensiones')
        self.assertIn('eje desde el cierre', d.legend.text())
        self.assertIn('112.00 m', d.status.text())
        self.assertIn('coinciden', d.table.item(2, 0).toolTip())
        d.mode.setCurrentText('Hipsometría')
        self.assertEqual(workbook_dataset(d)[1][-1][1], 112.)
        self.show_map(d, '3d', 'basin')
        self.assertFalse(d.map.grab().isNull())
        preference.click()
        self.wait(d)
        self.assertIsNone(d.data.outlet_hypsometry)
        self.assertEqual(d.mode.currentText(), 'Hipsometría')
        self.assertEqual(workbook_dataset(d)[1][-1][1], 106.)
        self.assertEqual(threshold_result(d.data, 'Hipsometría', 112).area_m2, 5*625.)
        self.assertFalse(d.map.grab().isNull())
        self.assertEqual(d.data.origin, (500037.5, 4699962.5))
        self.assertNotAlmostEqual(d.data.dimensions[2][2], d.data.dimensions[3][2])
        d.mode.setCurrentText('Dimensiones')
        self.assertIn('eje desde el mínimo', d.legend.text())
        self.assertIn('106.00 m', d.status.text())
        d.mode.setCurrentText('Altitud')
        self.assertEqual(d.field.edges.tolist(), [106., 111., 116., 118.])
        self.assertEqual(d.field.area.tolist(), [3*625.] * 3)
        np.testing.assert_array_equal(d.data.elevations, original.elevations)
        np.testing.assert_array_equal(d.data.terrain.heights, original.terrain.heights)
        for field, before in zip(d.data.distributions[1:], original.distributions[1:]):
            self.assertEqual(field.statistics, before.statistics)
            np.testing.assert_array_equal(field.image, before.image)
        self.assertEqual(d.data.course, original.course)
        d.interval.setValue(3.)
        self.wait(d)
        self.assertEqual(d.field.edges.tolist(), [106., 109., 112., 115., 118.])
        d.hide()
        preference.click()
        self.assertIsNone(d.task)
        d.show()
        d.sync()
        self.wait(d)
        self.assertEqual(d.field.edges.tolist(), [112., 115., 118.])

    def test_automatic_interpretation_statistics_and_independent_widths(self):
        f = self.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        for basin in (*self.dialogs, f.make_dialog()):
            with self.subTest(method=basin.query.source_kind):
                d = self.open_viewer(basin)
                self.assertTrue(d.statistics_box.isVisible())
                self.assertTrue(d.interpretation.panel.isVisible())
                self.assertEqual(d.interval.singleStep(), 1.)
                self.assertEqual(d.contour_interval.singleStep(), 1.)
                self.assertLess(d.table.y(), d.statistics_box.y())
                self.assertLess(d.statistics_box.y(), d.interpretation.panel.y())
                self.assertEqual(d.table.width(), d.interpretation.panel.width())
                self.assertGreater(d.split.sizes()[0], d.split.sizes()[1])
                self.assertGreaterEqual(d.chart.height(), 200)
                self.assertEqual(set(d._hidrocaumax_edge_resize.handles), {
                    'Left', 'Right', 'Top', 'Bottom',
                    'TopLeft', 'TopRight', 'BottomLeft', 'BottomRight',
                })
                labels = ('Media', 'Mediana', 'Mínimo', 'Máximo', 'Percentil 90', 'Percentil 25')
                self.assertEqual(tuple(label for label, _, _ in d.statistics), labels)
                self.wait_for_interpretation(d, 'Altitud', '12 intervalos', 'Percentil 90', 'Percentil 25')
                elevations = d.statistics
                d.interval.setValue(2.)
                self.wait(d)
                d.plot_metric.setCurrentText('Área (m²)')
                self.assertEqual(d.statistics, elevations)
                intervals = '3 intervalos' if d._free_basin else '6 intervalos'
                self.wait_for_interpretation(d, 'Altitud · Área (m²)', intervals, 'amplitud 2 m')
                calls = self.ai_request.call_count
                d.table.selectRow(1)
                QTest.qWait(650)
                self.assertEqual(self.ai_request.call_count, calls)
                for name,width,unit in [('Pendiente D8',.5,'%'),('TRI de Riley',.25,'m')]:
                    d.mode.setCurrentText(name)
                    self.assertEqual(d.interval.value(),0.)
                    self.assertEqual(d.interval.suffix().strip(),unit)
                    d.interval.setValue(width)
                    self.wait(d)
                    self.assertEqual(d.field.width,width)
                    self.assertEqual(d.interval.singleStep(), 1.)
                    self.assertTrue(all(stat[-1] == unit for stat in d.statistics))
                    self.click_cell(d,0,0)
                    self.assertEqual(d.selected,0)
                self.wait_for_interpretation(d, 'TRI de Riley', 'amplitud 0,25 m')
                d.mode.setCurrentText('Hipsometría')
                self.assertEqual(d.statistics, elevations)
                d.mode.setCurrentText('Dimensiones')
                self.assertIn('anchura',d.statistics_box.title())
                d.plot_metric.setCurrentText('Anchura (km)')
                self.assertTrue(all(stat[-1] == 'km' for stat in d.statistics))
                self.sample_classification(d)
                d.mode.setCurrentText(MODE)
                self.assertFalse(d.statistics_box.isVisible())
                self.assertTrue(d.show_contours.isVisible())
                d.contour_interval.setValue(3.)
                d.contour_interval.stepUp()
                d.show_contours.setChecked(True)
                self.assertEqual(d.contours.interval, 4.)
                d.show_contours.setChecked(False)
                d.mode.setCurrentText('Altitud')
                self.assertEqual(d.interval.value(),2.)
                self.assertEqual(d.plot_metric.currentText(),'Área (m²)')
                d.automatic.click()
                self.wait(d)
                self.assertEqual(d.table.rowCount(),12)
                self.wait_for_interpretation(d, '12 intervalos', 'amplitud automática')
                d.close()
                basin.close()

    def test_graph_clicks_hover_and_curve_rows_share_the_painted_geometry(self):
        for basin in self.dialogs:
            with self.subTest(method=basin.query.source_kind):
                d = self.open_viewer(basin)
                d.highlight_transparency.setValue(0)
                d.interval.setValue(2.)
                self.wait(d)
                self.sample_classification(d)
                for mode in ('Altitud','TRI de Riley','Pendiente D8',MODE,'Dimensiones','Hipsometría'):
                    d.mode.setCurrentText(mode)
                    d.chart.grab()
                    hit = d.chart.hit
                    self.assertIsNotNone(hit,mode)
                    pos = hit.points[len(hit.points)//2].toPoint()
                    i = hit.index(pos)
                    self.assertIsNotNone(i)
                    row = i+(len(d.data.dimensions) if mode=='Dimensiones' else 0)
                    QTest.mouseClick(d.chart,Qt.LeftButton,pos=pos)
                    self.assertEqual(d.selected,i)
                    self.assertEqual(d.table.currentRow(),row)
                    self.assertEqual(d.chart.row_at(pos),row)
                    if mode=='Altitud':
                        self.assertEqual(d.map.row_at(self.position(d,1,1)),row)
                        with patch('caumax_consulta.morphology_dialog.QToolTip.showText') as show:
                            d.hint(d.chart,pos,row)
                            self.assertIn(d.table.item(row,0).text(),show.call_args.args[1])
                        self.click_cell(d,0,0)
                        self.assertEqual(d.selected,0)
                        image = d.chart.grab().toImage()
                        centre = d.chart.hit.points[0]
                        pixel = QPointF(centre.x(),(centre.y()+d.chart.hit.rect.bottom())/2).toPoint()
                        self.assertEqual(image.pixelColor(pixel*image.devicePixelRatio()), PINK_HIGHLIGHT)
                    if mode=='Hipsometría':
                        d.relative.click()
                        d.chart.grab()
                        self.assertEqual(d.selected,i)
                        self.assertIsNotNone(d.chart.hit)
                d.close()
                basin.close()

    def test_free_basin_selection_stays_linked_without_reframing_qgis(self):
        f = self.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        basin = f.make_dialog()
        canvas = f.canvas
        canvas.resize(540, 420)
        canvas.setExtent(QgsRectangle(f.query.x-190, f.query.y-120,
                                      f.query.x+160, f.query.y+130))
        canvas.setRotation(13)
        canvas.show()
        previous_tool = QgsMapToolPan(canvas)
        canvas.setMapTool(previous_tool)
        def qgis_view():
            return (QgsRectangle(canvas.extent()), QgsPointXY(canvas.center()),
                    canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs())

        def visible_bands():
            return [band.asGeometry().asWkt() for band in canvas.scene().items()
                    if isinstance(band, QgsRubberBand) and band.isVisible()]

        view = qgis_view()
        bands = visible_bands()
        d = self.open_viewer(basin)
        # Isolate the class fill: a default contour crosses the sample at (2, 1).
        d.show_contours.setChecked(False)
        d.interval.setValue(2.)
        self.wait(d)
        self.assertIsNotNone(d.link, d.status.text())
        picker = canvas.mapTool()
        self.assertIs(picker, d.link.picker)
        self.assertTrue(d.pick.isChecked())
        layer = f.project.mapLayer(d.link.layer_id)
        self.assertIsNotNone(layer)
        yellow = QColor('#fff3a8')
        self.assertEqual(QColor(d.highlight_color), yellow)
        slider = d.highlight_transparency
        self.assertEqual((slider.minimum(), slider.maximum(), slider.value()), (0, 100, 85))
        self.assertAlmostEqual(d.highlight_opacity,.15)
        for column, values in ((1, d.field.area/1e4), (2, 100*d.field.area/d.field.valid_m2)):
            self.assertEqual(int(d.table.horizontalHeaderItem(column).textAlignment()),int(Qt.AlignCenter))
            for row, value in enumerate(values):
                digits = 3 if column == 1 else 2
                item = d.table.item(row,column)
                self.assertEqual(item.text(),f'{value:.{digits}f}'.replace('.', ','))
                self.assertEqual(int(item.textAlignment()),int(Qt.AlignCenter))
        slider.setValue(0)
        self.wait(d)
        self.assertEqual(qgis_view(), view)
        self.assertEqual(visible_bands(), bands)

        def coordinates(row, col):
            west, _, _, north = d.data.extent
            return west+25*(col+.5), north-25*(row+.5)

        def layer_color(row, col):
            x, y = coordinates(row, col)
            raster = gdal.Open(layer.source())
            west, dx, _, north, _, dy = raster.GetGeoTransform()
            pixel = raster.ReadAsArray(int((x-west)/dx), int((y-north)/dy), 1, 1)
            return QColor(*(int(channel) for channel in pixel[:3, 0, 0]))

        def chart_color(index):
            chart = d.chart.grab().toImage()
            top = d.chart.hit.points[index]
            bar = QPointF(top.x(), (top.y()+d.chart.hit.rect.bottom())/2).toPoint()
            return chart.pixelColor(bar*chart.devicePixelRatio())

        def map_color(row, col):
            point = self.position(d, row, col)
            preview = d.map.grab().toImage()
            return preview.pixelColor(point*preview.devicePixelRatio())

        def assert_linked(row, col):
            self.wait(d)
            index = int(d.field.image[row, col])-1
            self.assertEqual(d.selected, index)
            self.assertEqual(d.table.currentRow(), index)
            self.assertEqual(chart_color(index), yellow)
            self.assertEqual(layer_color(row, col), yellow)
            self.assertEqual(qgis_view(), view)
            self.assertEqual(visible_bands(), bands)

        def colors_at(row, col):
            return map_color(row, col), chart_color(int(d.field.image[row, col])-1), layer_color(row, col)

        def assert_half_highlight(blended, underlying):
            for actual, base, tint in zip(blended.getRgb(), underlying.getRgb(), yellow.getRgb()):
                self.assertAlmostEqual(actual, (base+tint)/2, delta=1)

        original_colors = colors_at(2, 1)
        other_colors = colors_at(0, 0)
        x, y = coordinates(0, 0)
        pixel = picker.toCanvasCoordinates(QgsPointXY(x, y))
        self.assertTrue(canvas.viewport().rect().contains(pixel))
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, pos=pixel)
        assert_linked(0, 0)

        for camera, background, cell in [('2d', 'plain', (0, 2)), ('3d', 'basin', (1, 2))]:
            with self.subTest(camera=camera):
                self.show_map(d, camera, background)
                if camera == '3d':
                    d.clear_highlight()
                    self.wait(d)
                    original = colors_at(*cell)
                self.click_cell(d, *cell)
                assert_linked(*cell)
                self.assertEqual(map_color(*cell), yellow)
                if camera == '3d':
                    slider.setValue(100)
                    self.wait(d)
                    self.assertEqual(colors_at(*cell), original)
                    self.assertEqual(d.selected, int(d.field.image[cell])-1)
                    slider.setValue(0)
                    self.assertEqual(map_color(*cell), yellow)

        self.show_map(d, '2d', 'plain')
        d.chart.grab()
        self.assertEqual(d.field.image[2, 1], 3)
        QTest.mouseClick(d.chart, Qt.LeftButton, pos=d.chart.hit.points[2].toPoint())
        assert_linked(2, 1)
        self.assertEqual(map_color(2, 1), yellow)
        self.assertEqual(colors_at(0, 0), other_colors)

        slider.setValue(50)
        self.wait(d)
        for surface, blended, underlying in zip(('mapa 2D', 'gráfica', 'ráster QGIS'),
                                                 colors_at(2, 1), original_colors):
            with self.subTest(surface=surface):
                assert_half_highlight(blended, underlying)
        self.assertEqual(colors_at(0, 0), other_colors)
        self.assertEqual(qgis_view(), view)

        slider.setValue(100)
        self.wait(d)
        self.assertEqual(d.selected, 2)
        self.assertTrue(d.table.item(2, 0).isSelected())
        self.assertEqual(colors_at(2, 1), original_colors)
        self.assertEqual(colors_at(0, 0), other_colors)
        self.assertEqual(qgis_view(), view)
        slider.setValue(0)
        assert_linked(2, 1)
        self.assertEqual(map_color(2, 1), yellow)

        drag_start = picker.toCanvasCoordinates(QgsPointXY(*coordinates(2, 1)))
        self.assertGreater((pixel-drag_start).manhattanLength(), 10)
        QTest.mousePress(canvas.viewport(), Qt.LeftButton, pos=drag_start)
        QTest.mouseMove(canvas.viewport(), pixel)
        QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, pos=pixel)
        assert_linked(2, 1)

        d.clear_highlight()
        self.wait(d)
        self.assertEqual(d.selected, -1)
        self.assertFalse(d.table.selectedItems())
        self.assertEqual(colors_at(2, 1), original_colors)
        self.assertEqual(qgis_view(), view)
        self.assertEqual(visible_bands(), bands)

        d.pick.click()
        self.assertIs(canvas.mapTool(), previous_tool)
        d.pick.click()
        self.assertIs(canvas.mapTool(), d.link.picker)
        QTest.keyClick(canvas.viewport(), Qt.Key_Escape)
        self.assertIs(canvas.mapTool(), previous_tool)
        self.assertFalse(d.pick.isChecked())
        self.assertTrue(d.isVisible())
        d.pick.click()
        self.assertIs(canvas.mapTool(), d.link.picker)
        QTest.keyClick(d, Qt.Key_Escape)
        self.assertTrue(d.isVisible())
        self.assertFalse(d.pick.isChecked())
        self.assertIs(canvas.mapTool(), previous_tool)
        self.assertEqual(qgis_view(), view)
        d.pick.click()
        self.assertIs(canvas.mapTool(), d.link.picker)
        d.hide()
        self.assertIs(canvas.mapTool(), previous_tool)
        d.show()
        self.assertIs(canvas.mapTool(), d.link.picker)
        d.close()
        self.assertIs(canvas.mapTool(), previous_tool)

    def test_qgis_visibility_toggle_restores_latest_selection_in_each_method(self):
        f = self.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        canvas = f.canvas
        canvas.resize(540, 420)
        canvas.setExtent(QgsRectangle(f.query.x-190, f.query.y-120,
                                      f.query.x+160, f.query.y+130))
        canvas.setRotation(13)
        canvas.show()
        tree = f.project.layerTreeRoot()

        def qgis_view():
            return (QgsRectangle(canvas.extent()), QgsPointXY(canvas.center()),
                    canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs())

        for basin in (*self.dialogs, f.make_dialog()):
            with self.subTest(method=basin.query.source_kind):
                original_view = qgis_view()
                d = self.open_viewer(basin)
                d.interval.setValue(2.)
                self.wait(d)
                if basin.query.source_kind != 'free_basin':
                    d.qgis.click()
                self.assertIsNotNone(d.link, d.status.text())
                layer_id = d.link.layer_id
                layer = f.project.mapLayer(layer_id)
                node = tree.findLayer(layer_id)
                self.assertTrue(node.isVisible())
                was_picking = d.pick.isChecked()
                self.click_cell(d, 0, 0)
                self.wait(d)
                self.assertIn(d.table.item(0, 0).text(), layer.name())
                self.assertEqual(qgis_view(), original_view)

                d.qgis.click()
                self.assertFalse(node.isVisible())
                self.assertFalse(d.pick.isChecked())
                self.assertEqual(qgis_view(), original_view)
                d.chart.grab()
                last = d.table.rowCount()-1
                QTest.mouseClick(d.chart, Qt.LeftButton, pos=d.chart.hit.points[last].toPoint())
                self.wait(d)
                self.assertEqual(d.selected, last)
                self.assertFalse(node.isVisible())

                d.qgis.click()
                self.wait(d)
                self.assertTrue(node.isVisible())
                self.assertEqual(d.pick.isChecked(), was_picking)
                self.assertEqual(d.link.layer_id, layer_id)
                self.assertIs(f.project.mapLayer(layer_id), layer)
                self.assertIn(d.table.item(last, 0).text(), layer.name())
                self.assertEqual(qgis_view(), original_view)
                d.close()
                basin.close()

    def test_visual_mdt_is_loaded_on_request_without_recomputing_the_basin(self):
        f = self.fixture
        f.query = replace(f.query, flow=None, period=None, source_kind='free_basin')
        visual_path = f.folder/'visual-5m.tif'
        dem = gdal.Translate(str(visual_path), f.query.dem_path, xRes=5, yRes=5,
                             resampleAlg='bilinear')
        fine = sample(dem, (0, 0, dem.RasterXSize, dem.RasterYSize))
        dem = None
        success = SimpleNamespace(terrain=fine, path=visual_path, resolution=5, provider='IGN de prueba')
        canvas = f.canvas
        canvas.resize(540, 420)
        canvas.setExtent(QgsRectangle(f.query.x-190, f.query.y-120,
                                      f.query.x+160, f.query.y+130))
        canvas.setRotation(13)
        canvas.show()

        def qgis_view():
            return (QgsRectangle(canvas.extent()), QgsPointXY(canvas.center()),
                    canvas.scale(), canvas.rotation(), canvas.mapSettings().destinationCrs())

        for basin in (*self.dialogs, f.make_dialog()):
            with self.subTest(method=basin.query.source_kind), patch(
                    'caumax_consulta.morphology_display_terrain.prepare_display_terrain',
                    side_effect=(success, ValueError('Sin cobertura de prueba a 2 m'))) as prepare:
                original_view = qgis_view()
                d = self.open_viewer(basin)
                checks = d.terrain_resolution_checks
                self.assertEqual(set(checks), {25, 5, 2})
                self.assertTrue(all(box.isVisible() for box in checks.values()))
                self.assertTrue(checks[25].isChecked())
                self.assertIsNone(d._terrain_task)
                prepare.assert_not_called()
                self.show_map(d, '2d', 'basin')
                if d.link is None:
                    d.qgis.click()
                if not d.pick.isChecked():
                    d.pick.click()
                picker = canvas.mapTool()
                self.assertIs(picker, d.link.picker)
                layer = f.project.mapLayer(d.link.layer_id)
                d.interval.setValue(2.)
                self.wait(d)
                self.click_cell(d, 0, 2)
                self.wait(d)
                low_row, high_row = (0, 2) if d._free_basin else (1, 5)
                self.assertEqual(d.selected, low_row)
                d.map.grab()
                original_terrain = d.data.terrain
                original_field = d.field
                original_size = d.map.base.size()
                original_analysis = d.analysis
                original_statistics = d.statistics
                d.show_contours.setChecked(True)
                self.assertEqual(d.contours.extent, original_terrain.extent)

                def complete(resolution, expected):
                    with patch('caumax_consulta.morphology_dialog.QgsApplication.taskManager') as manager:
                        current_terrain = d._display_terrain
                        checks[resolution].click()
                        task = d._terrain_task
                        self.assertIsNotNone(task)
                        self.assertIs(d._display_terrain, current_terrain)
                        manager.return_value.addTask.assert_called_once_with(task)
                        self.assertEqual(task.run(), expected)
                        task.finished(expected)
                    self.wait(d)
                    self.assertIsNone(d._terrain_task)

                complete(5, True)
                self.assertIs(d._display_terrain, fine)
                self.assertTrue(checks[5].isChecked())
                d.map.grab()
                self.assertGreater(d.map.base.width(), original_size.width())
                self.assertIs(d.analysis, original_analysis)
                self.assertIs(basin.analysis, original_analysis)
                self.assertIs(d.data.terrain, original_terrain)
                self.assertIs(d.field, original_field)
                self.assertEqual(d.statistics, original_statistics)
                self.assertEqual(d.contours.extent, fine.extent)
                self.wait_for_interpretation(d, 'MDT visual 5 m', 'Percentil 90')
                self.assertEqual(d.selected, low_row)
                self.assertEqual(d.table.currentRow(), low_row)
                self.assertEqual(d.link.layer_id, layer.id())
                self.assertIs(canvas.mapTool(), picker)
                self.assertEqual(qgis_view(), original_view)

                complete(2, False)
                self.assertIs(d._display_terrain, fine)
                self.assertTrue(checks[5].isChecked())
                self.assertFalse(checks[2].isChecked())
                west, _, _, north = d.data.extent
                pixel = picker.toCanvasCoordinates(QgsPointXY(west+37.5,north-62.5))
                QTest.mouseClick(canvas.viewport(), Qt.LeftButton, pos=pixel)
                self.assertEqual(d.selected, high_row)
                self.assertEqual(d.table.currentRow(), high_row)

                checks[25].click()
                self.wait(d)
                self.assertIsNone(d._terrain_task)
                self.assertTrue(checks[25].isChecked())
                self.assertEqual([call.args[1] for call in prepare.call_args_list], [5, 2])
                d.map.grab()
                self.assertEqual(d.map.base.size(), original_size)
                self.assertEqual(qgis_view(), original_view)
                d.close()
                basin.close()

    def test_width_errors_keep_the_active_selection_and_valid_contours(self):
        d = self.open_viewer(self.dialogs[0])
        d.table.selectRow(0)
        d.interval.setValue(.001)
        self.assertIn('4096',d.status.text())
        self.assertEqual(d.interval.value(),0)
        self.assertEqual(d.selected,0)
        d.show_contours.click()
        self.assertIsNotNone(d.contours)
        old = d.contours
        d.contour_interval.setValue(.001)
        self.assertIn('150',d.status.text())
        self.assertIs(d.contours,old)
        self.assertEqual(d.contour_interval.value(),old.interval)
        d.contour_interval.setValue(4.)
        self.assertNotIn('150 curvas',d.status.text())
        self.assertEqual(d.selected,0)
        d.close()
        self.dialogs[0].close()

    def test_hypsometry_uses_cumulative_elevations_even_with_one_histogram_bin(self):
        d = self.open_viewer(self.dialogs[0])
        d.highlight_transparency.setValue(0)
        d.interval.setValue(100.)
        self.wait(d)
        self.assertEqual(len(d.field.area),1)
        d.mode.setCurrentText('Hipsometría')
        d.table.selectRow(100)
        self.assertEqual(d.selected,100)
        for row,col,above in [(0,0,False),(2,0,True),(2,2,True)]:
            point = self.position(d,row,col)
            rendered = d.map.grab().toImage()
            self.assertEqual(rendered.pixelColor(point*rendered.devicePixelRatio()) == PINK_HIGHLIGHT, above)
        self.click_cell(d,2,2)
        self.assertEqual(d.analysis.diagnostics['hypsometric_curve']['elevation_m'][d.selected],118.)
        d.close()
        self.dialogs[0].close()
