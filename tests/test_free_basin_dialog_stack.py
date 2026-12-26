"""Delineation hands its column to the analysis without reframing QGIS."""

import unittest
from unittest.mock import patch

from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsRectangle
from qgis.PyQt.QtCore import QRect
from qgis.PyQt.QtGui import QScreen
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel

from caumax_consulta import free_basin, free_basin_products
from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.caumax_bridge import NativeQuery
from caumax_consulta.free_basin_dialog import ProjectPickerLayers, SENTINEL_KEY
from caumax_consulta.native_dialog_resize import _visible_frame

import test_free_basin_chain as fixtures


class FreeBasinDialogTransitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.FreeBasinChain.setUpClass()
        cls.app = fixtures.FreeBasinChain.app

    def setUp(self):
        fixture = fixtures.FreeBasinChain()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.plugin, self.window, held = fixture._free_analysis_plugin()
        self.addCleanup(lambda: fixture.project.removeMapLayers(list(set(fixture.project.mapLayers()) - held)))
        self.addCleanup(self.window.close)
        self.addCleanup(self.plugin._close_dialogs)
        self.canvas = self.plugin.iface.mapCanvas()
        self.window.setCentralWidget(self.canvas)

        screen = self.app.primaryScreen()
        # Give the native dialogs desktop-sized space even under offscreen Qt,
        # and reserve a strip at the bottom to exercise the taskbar limit.
        self.work = screen.availableGeometry().adjusted(0, 0, 0, -37)
        self.work.setWidth(max(1280, self.work.width()))
        self.enterContext(patch.object(QScreen, 'availableGeometry', lambda _: QRect(self.work)))
        self.window.resize(min(1080, self.work.width() - 20), self.work.height() - 120)
        self.window.move(self.work.left() + 10, self.work.top() + 26)
        self.window.show()
        self.app.processEvents()

        viewport = QgsCoordinateReferenceSystem('EPSG:3857')
        self.canvas.setDestinationCrs(viewport)
        transform = QgsCoordinateTransform(fixture.crs, viewport, fixture.project)
        extent = transform.transformBoundingBox(QgsRectangle(399000, 4648000, 401000, 4651000))
        self.canvas.setExtent(extent)
        self.canvas.setRotation(19.)
        self.canvas.freeze(True)
        self.app.processEvents()
        self.map_view = self._map_view()

        source = fixture.source
        self.query = NativeQuery(None, None, *fixture.click, fixture.crs, source.directions_path,
                                 source.dem_path, 'Cierre libre', source_kind='free_basin')
        self.enterContext(patch.object(ProjectPickerLayers, 'set_classification'))
        self.enterContext(patch('caumax_consulta.storage_layout.results_root', return_value=fixture.directory))
        self.enterContext(patch('caumax_consulta.free_basin_files.results_root', return_value=fixture.directory))

    def _map_view(self):
        return (QgsRectangle(self.canvas.extent()), QgsPointXY(self.canvas.center()), self.canvas.scale(),
                self.canvas.rotation(), self.canvas.mapSettings().destinationCrs())

    def _open_analysis(self):
        with patch.object(BasinDialog, '_start'):
            return self.plugin._show_free_analysis(self.query, picker_background=True)

    def _open_picker(self):
        self.assertTrue(self.plugin._open_free_basin())
        return self.plugin._free_basin_picker

    def test_success_replaces_picker_preserves_background_and_reopens_for_new_outlet(self):
        f = self.fixture
        picker = self._open_picker()
        self.assertFalse(picker.analysis_button.isEnabled())
        self.assertEqual(picker.analysis_button.text(), 'Análisis Cuenca')
        self.assertEqual(picker.clear_delineation_button.text(), 'Borrar')
        label = next(w for w in picker.methods.findChildren(QLabel) if w.text() == 'Punto de\ncierre')
        self.assertFalse(label.font().bold())
        self.assertEqual(label.palette().windowText().color().name(), '#000000')
        picker.background.setCurrentIndex(picker.background.findData('s'))
        picker.pick_button.click()
        picker._mark(QgsPointXY(*f.click))
        QTest.qWait(120)
        background = picker._project_map.basemap_id
        self.assertTrue(f.project.layerTreeRoot().findLayer(background).isVisible())
        source = _visible_frame(picker)
        clear = picker.clear_delineation_button.geometry()
        resume = picker.analysis_button.geometry()
        self.assertGreater(resume.left(), clear.right())
        self.assertEqual(resume.center().y(), clear.center().y())
        self.assertEqual(source.right(), min(_visible_frame(self.window).right(), self.work.right()))
        self.assertLess(_visible_frame(self.window).bottom(), self.work.bottom())
        product = free_basin_products.build_layers(f.source, f.directory)
        picker._open_result(product)
        analysis = self.plugin._active_free_basin()
        self.assertIsNotNone(analysis, picker.status.text())
        f._wait(analysis)
        self.assertTrue(analysis.isVisible())
        self.assertFalse(picker.isVisible())
        self.assertFalse(picker._disposed)
        self.assertIs(self.canvas.mapTool(), picker._pan_tool)
        self.assertFalse(picker._marker.isVisible())
        expected = QRect(source)
        expected.setBottom(self.work.bottom())
        self.assertEqual(_visible_frame(analysis), expected)
        self.assertEqual(self._map_view(), self.map_view)
        self.assertTrue(f.project.layerTreeRoot().findLayer(background).isVisible())
        self.assertTrue(any(layer.source().split('|')[0] == str(product.path)
                            for layer in f.project.mapLayers().values()))

        with patch.object(free_basin, 'build_free_basin', return_value=f.grid(5)) as build:
            analysis.resolution_checkboxes['5'].click()
            f._wait(analysis)
            self.assertEqual(analysis.analysis.cell_width, 5.)
            analysis.contour_transparency.setValue(67)
            analysis.cell_grid_check.setChecked(True)
            f._wait(analysis)
            active = analysis.analysis
            layers = set(f.project.mapLayers())
            analysis.close_button.click()
            QTest.qWait(100)
            self.assertFalse(analysis.isVisible())
            self.assertIs(self._open_picker(), picker)
            QTest.qWait(100)
            self.assertTrue(picker.analysis_button.isEnabled())
            picker.analysis_button.click()
            QTest.qWait(100)
            self.assertIs(self.plugin._active_free_basin(), analysis)
            self.assertTrue(analysis.isVisible())
            self.assertFalse(picker.isVisible())
            self.assertIs(analysis.analysis, active)
            self.assertEqual(analysis._active_resolution_key, '5')
            self.assertEqual(analysis.contour_transparency.value(), 67)
            self.assertTrue(analysis.cell_grid_check.isChecked())
            self.assertEqual(set(f.project.mapLayers()), layers)
            self.assertEqual(self._map_view(), self.map_view)
            build.assert_called_once()

        analysis.new_selection_button.click()
        QTest.qWait(100)
        self.assertIsNone(self.plugin._active_free_basin())
        self.assertIs(self.plugin._free_basin_picker, picker)
        self.assertTrue(picker.isVisible())
        self.assertFalse(picker.analysis_button.isEnabled())
        self.assertIsNone(picker._marker)
        self.assertIs(self.canvas.mapTool(), picker._pan_tool)
        self.assertEqual(picker._project_map.basemap_id, background)
        self.assertTrue(f.project.layerTreeRoot().findLayer(background).isVisible())
        self.assertFalse(any(layer.source().split('|')[0] == str(product.path)
                             for layer in f.project.mapLayers().values()))
        self.assertEqual(self._map_view(), self.map_view)

    def test_clear_button_forgets_the_closed_analysis(self):
        f = self.fixture
        picker = self._open_picker()
        picker._open_result(free_basin_products.build_layers(f.source, f.directory))
        analysis = self.plugin._active_free_basin()
        f._wait(analysis)
        analysis.close_button.click()
        self.assertIs(self._open_picker(), picker)
        self.assertTrue(picker.analysis_button.isEnabled())
        picker.clear_delineation_button.click()
        QTest.qWait(100)
        self.assertIsNone(self.plugin._active_free_basin())
        self.assertTrue(picker.isVisible())
        self.assertFalse(picker.analysis_button.isEnabled())
        picker.analysis_button.click()
        self.assertIsNone(self.plugin._active_free_basin())
        self.assertEqual(self._map_view(), self.map_view)

    def test_project_change_releases_the_hidden_analysis_and_picker(self):
        f = self.fixture
        picker = self._open_picker()
        picker._open_result(free_basin_products.build_layers(f.source, f.directory))
        analysis = self.plugin._active_free_basin()
        f._wait(analysis)
        analysis.close_button.click()
        self.assertFalse(analysis.isVisible())
        self.assertFalse(picker.isVisible())
        self.assertIs(self.plugin._active_free_basin(), analysis)
        f.project.aboutToBeCleared.emit()
        QTest.qWait(100)
        self.assertIsNone(self.plugin._active_free_basin())
        self.assertIsNone(self.plugin._free_basin_picker)
        self.assertFalse(self._open_picker().analysis_button.isEnabled())

    def test_opening_picker_later_does_not_move_or_resize_existing_analysis(self):
        analysis = self._open_analysis()
        QTest.qWait(100)
        original = _visible_frame(analysis)
        self.assertEqual(original.bottom(), self.work.bottom())
        self.assertTrue(analysis.isVisible())
        picker = self._open_picker()
        with patch.object(picker._project_map, 'change_background'):
            picker.background.setCurrentIndex(picker.background.findData(SENTINEL_KEY))
            QTest.qWait(100)
            self.assertTrue(picker.sentinel_date_row.isVisible())
            self.assertEqual(_visible_frame(analysis), original)

        picker.close()
        QTest.qWait(80)
        self.assertTrue(analysis.isVisible())
        self.assertEqual(_visible_frame(analysis), original)
        self.assertEqual(self._map_view(), self.map_view)
