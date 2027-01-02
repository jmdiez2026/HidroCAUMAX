"""Both canvases feed the same outlet task and keep the live QGIS project usable."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from osgeo import ogr, osr
from qgis.PyQt.QtCore import QDate, QEvent, QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel, QMainWindow, QPushButton, QStyle, QStyleOptionComboBox, QTextBrowser
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY,
                       QgsProject, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapCanvas, QgsMapToolPan

from caumax_consulta import free_basin_dialog as picker
from caumax_consulta.continuous_d8_outlet import OutletSuggestion
from caumax_consulta.free_basin_project_map import google_basemap
from caumax_consulta.supervised_outlet import Network, ReviewSession


class ProjectMapPickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject.instance()
        self.previous_crs = self.project.crs()
        self.main = QMainWindow()
        self.canvas = QgsMapCanvas(self.main)
        self.main.setCentralWidget(self.canvas)
        self.main.resize(960, 680)
        self.main.show()
        self.working = QgsCoordinateReferenceSystem('EPSG:25830')
        self.viewport = QgsCoordinateReferenceSystem('EPSG:3857')
        self.canvas.setDestinationCrs(self.viewport)
        self.to_view = QgsCoordinateTransform(self.working, self.viewport, self.project)
        self.outlet = QgsPointXY(400500, 4600500)
        self.canvas.setExtent(self.to_view.transformBoundingBox(QgsRectangle(400000, 4600000, 401000, 4601000)))
        self.initial_tool = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.initial_tool)
        self.bridge = QgsLayerTreeMapCanvasBridge(self.project.layerTreeRoot(), self.canvas)
        self.bridge.setAutoSetupOnFirstLayer(False)
        self.iface = SimpleNamespace(mainWindow=lambda: self.main, mapCanvas=lambda: self.canvas)
        self.dialog = picker.FreeBasinDialog(self.iface, Mock(), project_canvas=True)
        self.dialog.d8_source.setCurrentIndex(self.dialog.d8_source.findData('supervised'))
        with patch.object(picker.ProjectPickerLayers,'set_classification'):
            self.dialog.show()
            self.app.processEvents()

    def tearDown(self):
        if not self.dialog._disposed:
            self.dialog.close()
        self.bridge.deleteLater()
        self.main.close()
        self.main.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_click_on_main_map_uses_original_coordinates_and_preserves_pan_tool(self):
        d = self.dialog
        self.assertIs(d.canvas, self.canvas)
        self.assertFalse(d.findChildren(QgsMapCanvas))
        self.assertFalse(d.isModal())
        self.assertEqual(self.project.crs(), self.previous_crs)
        self.assertEqual(self.canvas.mapSettings().destinationCrs(), self.viewport)
        self.assertIs(self.canvas.mapTool(),d._pan_tool)
        d.pick_button.click()
        pos = d._pick_tool.toCanvasCoordinates(self.to_view.transform(self.outlet))
        exact = QgsCoordinateTransform(self.viewport, self.working, self.project).transform(
            d._pick_tool.toMapCoordinates(pos))
        with (TemporaryDirectory() as folder,
              patch.object(picker, 'results_directory', return_value=Path(folder)),
              patch.object(picker.QgsApplication, 'taskManager', return_value=Mock()) as manager):
            QTest.mouseClick(self.canvas.viewport(), Qt.RightButton, pos=pos)
            self.assertIsNone(d._task)
            QTest.mousePress(self.canvas.viewport(), Qt.LeftButton, pos=pos)
            QTest.mouseRelease(self.canvas.viewport(), Qt.LeftButton, pos=pos+QPoint(40, 0))
            self.assertIsNone(d._task)
            QTest.mouseClick(self.canvas.viewport(), Qt.LeftButton, pos=pos)
            task = d._task
            self.assertIsNotNone(task, d.status.text())
            self.assertAlmostEqual(task.x, exact.x(), places=6)
            self.assertAlmostEqual(task.y, exact.y(), places=6)
            self.assertAlmostEqual(d._marker.center().x(), self.to_view.transform(exact).x(), places=6)
            self.assertIs(self.canvas.mapTool(), d._pan_tool)
            manager.return_value.addTask.assert_called_once_with(task)
            d.cancel_button.click()
            task.finished(False)
            self.assertIs(self.canvas.mapTool(), d._pick_tool)
        d.close()
        self.assertIs(self.canvas.mapTool(), self.initial_tool)
        self.assertIsNone(d._marker)

    def test_keeps_qgis_tool_selected_by_user_and_can_rearm(self):
        d = self.dialog
        d.pick_button.click()
        current = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(current)
        self.assertIn('Con el ratón', d.status.text())
        d._click(self.to_view.transform(self.outlet), Qt.LeftButton)
        self.assertIsNone(d._task)
        d.pick_button.click()
        self.assertIs(self.canvas.mapTool(), d._pick_tool)
        d.close()
        self.assertIs(self.canvas.mapTool(), current)

    def test_project_controls_and_escape_from_dialog_and_map(self):
        d = self.dialog
        self.assertEqual([d.background.itemText(i) for i in range(d.background.count())],
                         ['Capas de GIS', 'Google Satellite', 'Google Terrain', 'Google Hybrid', 'Google Road',
                          'Relieve sombreado · Topónimos IGN', 'Sentinel-2 · Color verdadero'])
        self.assertEqual(d.classification.currentText(), 'No')
        self.assertEqual(d.classification.currentData(), ())
        with patch('caumax_consulta.free_basin_project_map.classification_layer') as load:
            d._apply_classification(d._classification_generation)
        load.assert_not_called()
        self.assertEqual([d.d8_source.itemData(i) for i in range(d.d8_source.count())],
                         ['supervised', 'mdd25', 'mdt5'])
        self.assertEqual(d.d8_source.accessibleName(), 'MDT de base')
        self.assertIn('MDT de base', [label.text() for label in d.source_row.findChildren(QLabel)])
        self.assertEqual(d.d8_source.height(), round(d.d8_source.sizeHint().height() * .95))
        self.assertEqual(d.locality.field.width(),96)
        self.assertIsNone(d.open_file)
        self.main.menuBar().addMenu('Proyecto')
        self.main.addToolBar('QGIS').addAction('Acercar')
        self.app.processEvents()
        d._align_project_dialog()
        available = self.main.screen().availableGeometry()
        self.assertEqual(d.frameGeometry().top(), max(self.main.mapToGlobal(QPoint()).y(), available.top()))
        self.assertEqual(d.frameGeometry().right(), min(self.main.frameGeometry().right(), available.right()))
        self.assertLess(d.frameGeometry().top(), self.canvas.viewport().mapToGlobal(QPoint()).y())
        self.assertFalse(d.attribution.isVisible())
        labels = [label.text() for label in d.findChildren(QLabel)]
        self.assertIn('<b>Paso 1.</b>', labels)
        self.assertIn('<b>Paso 2.</b>', labels)
        self.assertIn('Localiza en el mapa principal de QGIS el sector de estudio.', labels)
        self.assertEqual(d.point_button.text(), 'SHP punto')
        instruction = next(text for text in labels if text.startswith('Ubica el punto de cierre'))
        pan_hint = 'Desplazamiento activo. Pulsa el botón "Con el ratón" para marcar el cierre'
        self.assertEqual(instruction.splitlines(), [
            'Ubica el punto de cierre con el ratón, por las coordenadas o cargando shape-punto.',
            pan_hint,
        ])
        self.assertTrue(d.status.isHidden())
        overview = next(button for button in d.findChildren(QPushButton) if button.text() == 'Vista inicial')
        self.assertFalse(overview.icon().isNull())
        with patch.object(d, '_frame') as frame:
            overview.click()
        frame.assert_called_once_with(QgsRectangle(*picker.PENINSULA), self.working)
        d.pick_button.click()
        self.assertNotIn(pan_hint, d._outlet_step.text())
        QTest.keyClick(d,Qt.Key_Escape)
        self.assertIs(self.canvas.mapTool(),d._pan_tool)
        self.assertIn(pan_hint, d._outlet_step.text())
        self.assertTrue(d.isVisible())
        d.pick_button.click()
        QTest.keyClick(self.canvas.viewport(),Qt.Key_Escape)
        self.assertIs(self.canvas.mapTool(),d._pan_tool)
        self.assertTrue(d.isVisible())

    def test_project_dropdowns_show_the_complete_selection_on_one_row(self):
        d = self.dialog
        QTest.qWait(150)
        short_widths = [box.width() for box in (d.background, d.classification)]
        screen = self.main.screen().availableGeometry()
        top = max(screen.top(), self.main.mapToGlobal(QPoint()).y())
        right = min(screen.right(), self.main.frameGeometry().right())
        epsg = next(label for label in d.findChildren(QLabel)
                    if label.text() == 'EPSG:25830-ETRS89/UTM30N')

        def verify_row():
            self.assertEqual(d.width(), d.layout().minimumSize().width())
            y = d.background.mapTo(d, d.background.rect().center()).y()
            for widget in (d.background, d.classification, d.locality, epsg):
                position = widget.mapTo(d, QPoint())
                self.assertLessEqual(position.y(), y)
                self.assertLess(y, position.y() + widget.height())
                self.assertLessEqual(position.x() + widget.width(), d.width())
            for box in (d.background, d.classification):
                option = QStyleOptionComboBox()
                box.initStyleOption(option)
                field = box.style().subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, box)
                metrics = box.fontMetrics()
                self.assertGreaterEqual(field.width(), metrics.horizontalAdvance(box.currentText()))
                self.assertGreaterEqual(box.view().minimumWidth(),
                                        max(metrics.horizontalAdvance(box.itemText(i)) for i in range(box.count())))

        verify_row()
        with (patch.object(d._project_map, 'change_background'),
              patch.object(d._project_map, 'set_classification')):
            d.background.setCurrentIndex(d.background.findData('ign_hillshade'))
            d.classification.setCurrentIndex(d.classification.findText('Ríos y Cuencas'))
            QTest.qWait(150)
            self.assertGreater(d.background.width(), short_widths[0])
            self.assertGreater(d.classification.width(), short_widths[1])
            verify_row()
            d.background.setCurrentIndex(0)
            d.classification.setCurrentIndex(d.classification.findText('No'))
            QTest.qWait(150)
            self.assertEqual([box.width() for box in (d.background, d.classification)], short_widths)
        self.assertEqual((d.frameGeometry().top(), d.frameGeometry().right()), (top, right))
        buttons = (d.pick_button, d.coord_button, d.point_button)
        self.assertEqual({button.height() for button in buttons}, {d.pick_button.height()})
        self.assertTrue(all(button.height() >= button.iconSize().height() for button in buttons))

    def test_project_dialog_refits_optional_rows_and_follows_qgis_move_and_resize(self):
        d = self.dialog
        screen = self.main.screen().availableGeometry()
        self.main.move(screen.left() + 70, screen.top() + 75)
        self.main.resize(screen.width() - 115, min(470, screen.height() // 2))
        QTest.qWait(125)
        original_size = d.size()
        original_view = QgsRectangle(self.canvas.extent())
        original_right = d.frameGeometry().right()
        self.assertEqual(d.frameGeometry().top(), self.main.mapToGlobal(QPoint()).y())
        self.assertEqual(original_right, self.main.frameGeometry().right())

        d.coord_button.click()
        QTest.qWait(125)
        self.assertTrue(d.coordinates.isVisible())
        self.assertGreater(d.height(), original_size.height())
        self.assertEqual(d.frameGeometry().right(), original_right)
        self.assertEqual(self.canvas.extent(), original_view)
        d.pan_button.click()
        QTest.qWait(125)
        self.assertEqual(d.size(), original_size)

        space_left = original_right - screen.left() - d.frameGeometry().width() + 1
        self.assertGreater(space_left, 0)
        shift = min(45, space_left)
        self.main.resize(self.main.width() - shift, self.main.height())
        QTest.qWait(125)
        self.assertEqual(d.frameGeometry().right(), original_right - shift)
        self.main.move(screen.right() - 100, screen.bottom() - 45)
        QTest.qWait(125)
        self.assertEqual(d.frameGeometry().bottomRight(), screen.bottomRight())
        self.assertTrue(screen.contains(d.frameGeometry()))

    def test_project_dialog_aligns_using_the_visible_native_frames(self):
        d = self.dialog
        screen = self.main.screen().availableGeometry()

        def visible_frame(widget):
            rectangle = widget.frameGeometry()
            return (rectangle.adjusted(7, 3, -4, -1) if widget is d
                    else rectangle.adjusted(8, -5, -11, -5))

        with patch.object(picker, '_visible_frame', side_effect=visible_frame):
            self.main.move(screen.left() + 70, screen.top() + 75)
            self.main.resize(screen.width() - 115, min(470, screen.height() // 2))
            QTest.qWait(125)
            frame = visible_frame(d)
        self.assertEqual(frame.right(), visible_frame(self.main).right())
        self.assertEqual(frame.top(), self.main.mapToGlobal(QPoint()).y())
        self.assertTrue(screen.contains(frame))

    def test_drainage_choices_show_icons_and_open_the_illustrated_guide(self):
        d = self.dialog
        self.assertTrue(all(not d.d8_source.itemIcon(i).isNull() for i in range(d.d8_source.count())))
        self.assertFalse(d.d8_help.icon().isNull())
        opened = []
        with patch('caumax_consulta.outlet_drainage_help.DrainageHelpDialog.exec_',
                   new=lambda guide: opened.append(guide)):
            d.d8_help.click()
        self.assertEqual(len(opened), 1)
        document = opened[0].findChild(QTextBrowser)
        for label in ('Supervisado', 'Oficial MITECO', 'Cuencas pequeñas, a partir de MDT05', 'Resolución MDT'):
            self.assertIn(label, document.toPlainText())
        self.assertIn('<table', document.toHtml())
        self.assertIn('Hasta 50 km²', document.toPlainText())
        self.assertEqual(d.d8_source.currentData(), 'supervised')
        self.assertEqual(d.d8_source.itemText(d.d8_source.findData('mdt5')), 'Cuencas pequeñas, a partir de MDT05')

    def test_sentinel_background_finds_and_selects_dated_images_without_moving_qgis(self):
        d = self.dialog
        canvas = self.canvas
        QTest.qWait(150)
        original = (QgsRectangle(canvas.extent()), QgsPointXY(canvas.center()), canvas.scale(),
                    canvas.rotation(), canvas.mapSettings().destinationCrs())
        frame = d.frameGeometry()
        self.assertFalse(d.sentinel_date_row.isVisible())
        with (patch.object(d._project_map, 'change_background') as background,
              patch.object(d._project_map, 'select_sentinel_image', create=True) as select):
            d.background.setCurrentIndex(d.background.findData(picker.SENTINEL_KEY))
            self.assertTrue(d.sentinel_date_row.isVisible())
            self.assertTrue(d.sentinel_date.calendarPopup())
            self.assertEqual(d.sentinel_date.date(), QDate.currentDate().addDays(-1))
            self.assertEqual((d.sentinel_days.minimum(), d.sentinel_days.maximum()), (1, 90))
            self.assertEqual(d.sentinel_days.value(), 15)
            self.assertFalse(d.sentinel_images.isEnabled())
            self.assertEqual(background.call_args.args,
                             ('Sentinel-2 · Color verdadero', picker.SENTINEL_KEY))
            self.assertEqual(background.call_args.kwargs['date'], d.sentinel_date.date().toString(Qt.ISODate))
            self.assertEqual(background.call_args.kwargs['sentinel_days'], 15)
            first = background.call_args.kwargs['sentinel_status']
            first_catalog = background.call_args.kwargs['sentinel_catalog']
            first('catalog', 'Buscando escenas en el mapa actual.')
            self.assertIn('Buscando', d.sentinel_notice.text())
            first_catalog([], None)
            first('unavailable', 'Sin escenas Sentinel-2 en las fechas de búsqueda.')
            self.assertEqual(d.sentinel_notice.text(), 'Imagen no disponible')
            self.assertIn('Sin escenas', d.sentinel_notice.toolTip())
            self.assertEqual(d.background.currentData(), picker.SENTINEL_KEY)

            d.sentinel_date.setDate(QDate(2025, 6, 9))
            self.assertEqual(background.call_args.kwargs['date'], '2025-06-09')
            self.assertEqual(background.call_args.kwargs['sentinel_days'], 15)
            current = background.call_args.kwargs['sentinel_status']
            current_catalog = background.call_args.kwargs['sentinel_catalog']
            first('ready', 'Respuesta obsoleta.')
            first_catalog(['2025-06-06'], '2025-06-06')
            self.assertIn('Buscando', d.sentinel_notice.text())
            self.assertEqual(d.sentinel_images.count(), 0)
            current_catalog(['2025-06-05', '2025-06-09', '2025-06-07'], '2025-06-07')
            current('loading', 'Cargando imagen.')
            self.assertIn('Cargando', d.sentinel_notice.text())
            self.assertEqual([d.sentinel_images.itemData(i) for i in range(d.sentinel_images.count())],
                             ['2025-06-09', '2025-06-07', '2025-06-05'])
            self.assertEqual(d.sentinel_images.currentText(), '07/06/2025')
            self.assertTrue(d.sentinel_images.isEnabled())
            select.assert_not_called()
            count = background.call_count
            d.sentinel_images.setCurrentIndex(0)
            select.assert_called_once_with('2025-06-09')
            self.assertEqual(background.call_count, count)

            d.sentinel_days.setValue(7)
            self.assertEqual(background.call_args.kwargs['date'], '2025-06-09')
            self.assertEqual(background.call_args.kwargs['sentinel_days'], 7)
            self.assertFalse(d.sentinel_images.isEnabled())
            current_catalog(['2025-06-05'], '2025-06-05')
            self.assertEqual(d.sentinel_images.currentData(), '2025-06-09')
            current = background.call_args.kwargs['sentinel_status']
            current_catalog = background.call_args.kwargs['sentinel_catalog']
            current_catalog(['2025-06-07', '2025-06-09'], '2025-06-09')
            current('ready', 'Imagen del 9 de junio.')
            self.assertEqual(d.sentinel_notice.text(), 'Imagen disponible')
            self.assertIn('9 de junio', d.sentinel_notice.toolTip())
            self.assertEqual(d.sentinel_images.currentText(), '09/06/2025')
            select.assert_called_once_with('2025-06-09')
            self.assertEqual(d.attribution.text(), '')
            self.assertFalse(d.attribution.isVisible())
            self.assertGreater(d.sentinel_date_row.y(), d.background.y())
            QTest.qWait(150)
            self.assertEqual((d.frameGeometry().top(), d.frameGeometry().right()),
                             (frame.top(), frame.right()))

            d.background.setCurrentIndex(0)
            self.assertFalse(d.sentinel_date_row.isVisible())
            background.assert_called_with('Capas de GIS', None)
            count = background.call_count
            current_catalog(['2025-06-09'], '2025-06-09')
            self.assertEqual(d.sentinel_images.count(), 0)
            d.sentinel_date.setDate(QDate(2025, 6, 10))
            d.sentinel_days.setValue(30)
            self.assertEqual(background.call_count, count)
        self.assertEqual((canvas.extent(), canvas.center(), canvas.scale(), canvas.rotation(),
                          canvas.mapSettings().destinationCrs()), original)

    def test_retaining_the_grid_requires_the_mdt05_mode_and_a_calculated_five_metre_grid(self):
        d = self.dialog
        basin = SimpleNamespace(analysis=SimpleNamespace(
            cell_width=5., cell_height=5., diagnostics={'dem_hydrology': {}}))
        original = self.canvas.extent()
        with patch('caumax_consulta.watershed_layers.map_layers') as reference_layers:
            d.show_reference(basin)
            self.assertEqual(self.canvas.extent(), original)
            self.assertFalse(d.keep_grid.isVisible())
            self.assertFalse(d.keep_grid.isChecked())
            d.d8_source.setCurrentIndex(d.d8_source.findData('mdt5'))
            self.assertTrue(d.keep_grid.isVisible())
            d.show_reference(basin)
            self.assertTrue(d.keep_grid.isChecked())
            d.d8_source.setCurrentIndex(d.d8_source.findData('mdd25'))
            self.assertFalse(d.keep_grid.isVisible())
            self.assertFalse(d.keep_grid.isChecked())

            d.d8_source.setCurrentIndex(d.d8_source.findData('mdt5'))
            basin.analysis.diagnostics['dem_hydrology']['precomputed_d8'] = True
            d.show_reference(basin)
            self.assertFalse(d.keep_grid.isVisible())
            basin.analysis.diagnostics['dem_hydrology'].clear()
            basin.analysis.cell_width = basin.analysis.cell_height = 25.
            d.show_reference(basin)
            self.assertFalse(d.keep_grid.isVisible())
        reference_layers.assert_not_called()

    def test_external_shp_marks_the_outlet_without_registering_layers_or_moving_the_map(self):
        d = self.dialog
        previous_layers = set(self.project.mapLayers())
        original_extent = self.canvas.extent()
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'cierres.shp'
            dataset = ogr.GetDriverByName('ESRI Shapefile').CreateDataSource(str(path))
            crs = osr.SpatialReference()
            crs.ImportFromEPSG(25830)
            points = dataset.CreateLayer(path.stem, crs, ogr.wkbPoint)
            feature = ogr.Feature(points.GetLayerDefn())
            feature.SetGeometry(ogr.CreateGeometryFromWkt('POINT (400500 4600500)'))
            self.assertEqual(points.CreateFeature(feature), ogr.OGRERR_NONE)
            dataset = None

            d.point_button.click()
            with patch.object(picker.QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
                d.points.open_file.click()
            for _ in range(80):
                if d.delineate_button.isEnabled():
                    break
                QTest.qWait(30)
            self.assertTrue(d.delineate_button.isEnabled(), d.status.text())
            self.assertTrue(d._marker.isVisible())
            self.assertEqual(d._marker.center(), self.to_view.transform(self.outlet))
            self.assertEqual(self.canvas.extent(), original_extent)
            self.assertEqual(set(self.project.mapLayers()), previous_layers)
            self.assertIsNone(self.project.layerTreeRoot().findGroup('HidroCAUMAX · Referencias del cierre'))
            with patch.object(d, '_start') as start:
                d.delineate_button.click()
            start.assert_called_once_with(self.outlet)
            self.assertEqual(self.canvas.extent(), original_extent)
            d.close()
            self.assertIsNone(d._marker)
            self.assertTrue(path.is_file())
            self.assertEqual(set(self.project.mapLayers()), previous_layers)
    def test_classification_visibility_retains_project_layers(self):
        d = self.dialog
        root = self.project.layerTreeRoot()
        def layer(key):
            return QgsVectorLayer('LineString?crs=EPSG:25830',key,'memory')
        with patch('caumax_consulta.free_basin_project_map.classification_layer',side_effect=layer):
            d._project_map.set_classification(('basins','rivers'))
            group = root.findGroup('HidroCAUMAX · Clasificación Cuencas')
            self.addCleanup(self.project.removeMapLayers,[n.layerId() for n in group.findLayers()])
            self.assertEqual([n.name() for n in group.findLayers()],['rivers','basins'])
            d._project_map.set_classification(('basins',))
            self.assertEqual([n.name() for n in group.findLayers() if n.isVisible()],['basins'])
            d._project_map.set_classification(())
            self.assertFalse(any(n.isVisible() for n in group.findLayers()))

    def test_publishing_hides_the_picker_and_returns_to_pan_only_on_success(self):
        d = self.dialog
        d.pick_button.click()
        d._set_tool(d._pan_tool)  # The worker switches to pan while computing.
        result = Mock()
        d.on_result.side_effect = ValueError('Cuenca truncada')
        d._open_result(result)
        self.assertTrue(d.isVisible())
        self.assertIn('Cuenca truncada', d.status.text())
        self.assertIs(self.canvas.mapTool(), d._pick_tool)
        d.on_result.reset_mock(side_effect=True)
        d._open_result(result)
        d.on_result.assert_called_once_with(result)
        self.assertIs(self.canvas.mapTool(),d._pan_tool)
        self.assertFalse(d.isVisible())
        self.assertFalse(d._disposed)
        d.show()
        self.assertTrue(d.isVisible())
        self.assertEqual(d.status.text(), '')
        self.assertFalse(d.status.isVisible())
        d.pick_button.click()
        self.assertTrue(d.status.isVisible())

    def test_manual_coordinates_use_working_crs_and_locate_in_qgis(self):
        d = self.dialog
        d.coord_button.click()
        d.x_field.setText('400500,3')
        d.y_field.setText('4600500,5')
        d.zoom_button.click()
        expected = self.to_view.transform(QgsPointXY(400500.3, 4600500.5))
        self.assertAlmostEqual(self.canvas.extent().center().x(), expected.x(), delta=1)
        self.assertEqual(d._marker.center(), expected)
        with patch.object(d, '_start') as start:
            d.delineate_button.click()
        start.assert_called_once_with(QgsPointXY(400500.3, 4600500.5))
        self.canvas.setDestinationCrs(self.working)
        self.assertEqual(d._marker.center(), QgsPointXY(400500.3, 4600500.5))

    def test_supervised_review_uses_main_map_and_resumes_the_same_task(self):
        d = self.dialog
        start = (400517., 4600500.)
        north, east, down = (400517., 4600525.), (400542., 4600500.), (400517., 4600475.)
        network = Network((400519., 4600500.), start, 25.,
                          {north: 26000., east: 30000., start: 60000., down: 62000.},
                          {north: start, east: start, start: down}, 0, self.working.toWkt())
        task = SimpleNamespace(x=network.original[0], y=network.original[1], network=network,
                               session=ReviewSession(), isCanceled=lambda: False)
        d._task = task
        d.progress.setValue(67)
        d._set_tool(d._pan_tool)
        original = self.canvas.extent()
        d._completed(task, False)
        review = d._supervised_review
        self.assertIsNotNone(review)
        self.assertIs(review.canvas, self.canvas)
        self.assertFalse(review.findChildren(QgsMapCanvas))
        self.assertFalse(review.isModal())
        self.assertFalse(d.methods.isEnabled())
        self.assertTrue(d.progress.isVisible())
        self.assertEqual(d.progress.value(), 67)
        self.assertEqual(review.marker_outlet.center(), self.to_view.transform(QgsPointXY(*start)))
        review.branch.setCurrentIndex(0)
        review.up.click()
        self.assertEqual(review.point, east)
        review.down.click()
        self.assertEqual(review.point, start)
        review.down.click()
        self.assertEqual(review.point, down)
        self.assertEqual(self.canvas.extent(), original)
        with patch.object(d, '_start') as resume:
            review.confirm.click()
        self.assertEqual(task.session.chosen, down)
        resume.assert_called_once_with(QgsPointXY(*network.original), resume=task)
        self.assertIsNone(d._supervised_review)
        self.assertIsNone(review.streams.scene())
        self.assertTrue(d.methods.isEnabled())
        self.assertTrue(d.progress.isHidden())

    def test_official_outlet_review_draws_and_cleans_graphics_on_main_map(self):
        d = self.dialog
        suggestion = OutletSuggestion(400530., 4600500., 30., 3500000.)
        task = SimpleNamespace(x=self.outlet.x(), y=self.outlet.y(), result=None)
        d._show_review(task, suggestion, 6250.)
        self.assertEqual(d._marker.center(), self.to_view.transform(self.outlet))
        marker, line = d._comparison
        self.assertEqual(marker.center(), self.to_view.transform(QgsPointXY(suggestion.x, suggestion.y)))
        self.assertIs(line.scene(), self.canvas.scene())
        self.canvas.setDestinationCrs(self.working)
        self.assertEqual(marker.center(), QgsPointXY(suggestion.x, suggestion.y))
        self.assertEqual(d._marker.center(), self.outlet)
        with patch.object(d, '_start') as resume:
            d.use_channel_button.click()
        self.assertEqual(resume.call_args.args[0], QgsPointXY(suggestion.x, suggestion.y))
        self.assertFalse(resume.call_args.kwargs['suggest_outlet'])
        self.assertIsNone(marker.scene())
        self.assertIsNone(line.scene())

    def test_dialog_keeps_user_layers_and_reuses_visible_google_terrain(self):
        d = self.dialog
        root = self.project.layerTreeRoot()
        terrain = google_basemap('Google Terrain', 'p')
        user_layer = QgsVectorLayer('LineString?crs=EPSG:25830', 'Mis capas', 'memory')
        terrain_id, user_id = terrain.id(), user_layer.id()
        self.project.addMapLayers([terrain, user_layer])
        self.addCleanup(self.project.removeMapLayers, [terrain_id, user_id])
        d.background.setCurrentIndex(d.background.findData('p'))
        self.assertIsNone(d._project_map.basemap_id)
        self.assertTrue(root.findLayer(terrain_id).isVisible())
        with patch('caumax_consulta.free_basin_project_map.relief_layer',
                   return_value=QgsVectorLayer('Point?crs=EPSG:25830','Relieve','memory')):
            d.background.setCurrentIndex(d.background.findData('ign_hillshade'))
        self.assertFalse(root.findLayer(terrain_id).isVisible())
        self.assertTrue(root.findLayer(user_id).isVisible())
        d.close()
        self.assertTrue(root.findLayer(terrain_id).isVisible())
        self.assertIs(self.project.mapLayer(user_id), user_layer)

    def test_temporary_terrain_fallback_displays_relief_and_restores_project_choices(self):
        dialog = self.dialog
        root = self.project.layerTreeRoot()
        satellite = google_basemap('Google Satellite', 's')
        self.project.addMapLayer(satellite)
        self.addCleanup(self.project.removeMapLayer, satellite.id())
        dialog.background.setCurrentIndex(dialog.background.findData('p'))
        terrain_choice_width = dialog.background.width()
        picker = dialog._project_map
        terrain_id = picker.basemap_id
        terrain = self.project.mapLayer(terrain_id)
        relief = QgsVectorLayer('Point?crs=EPSG:25830', 'Relieve sombreado · Topónimos IGN', 'memory')
        relief_id = relief.id()
        extent = QgsRectangle(self.canvas.extent())

        picker._use_relief(terrain, relief)
        self.assertEqual(self.canvas.extent(), extent)
        self.assertEqual(dialog.background.currentData(), 'ign_hillshade')
        self.assertGreater(dialog.background.width(), terrain_choice_width)
        self.assertIsNone(self.project.mapLayer(terrain_id))
        self.assertTrue(root.findLayer(relief_id).isVisible())
        self.assertFalse(root.findLayer(satellite.id()).isVisible())

        dialog.close()
        self.assertIsNone(self.project.mapLayer(relief_id))
        self.assertTrue(root.findLayer(satellite.id()).isVisible())


if __name__ == '__main__':
    unittest.main()
