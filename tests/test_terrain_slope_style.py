"""Verify that the native QGIS classes and relief legend share the slope palette."""

import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
from osgeo import gdal, osr
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPoint, QRectF
from qgis.PyQt.QtGui import QColor, QImage, QPainter
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QWidget
from qgis.core import QgsApplication, QgsProject, QgsRectangle, QgsRasterLayer
from qgis.gui import QgsMapCanvas

from caumax_consulta.delineation_cleanup import TERRAIN_RASTER_OWNER
from caumax_consulta.morphology_raster_view import RasterDrape, draw_raster_legend, legend_colors, raster_style_key
from caumax_consulta.terrain_distribution import DistributionRow, RasterData
from caumax_consulta.terrain_raster_hover import TerrainRasterHover, _selection_renderer
from caumax_consulta.terrain_slope_style import apply_slope_style, slope_gradient, slope_interval_colors


class TerrainSlopeStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = str(Path(folder.name) / 'slope.tif')
        # Float64 distinguishes a class break from its previous representable value.
        values = np.array([[-1., 0., math.nextafter(5., -math.inf), 5., 20., 50., 51., -9999.]])
        dataset = gdal.GetDriverByName('GTiff').Create(path, values.shape[1], 1, 1, gdal.GDT_Float64)
        dataset.SetGeoTransform((100., 1., 0., 200., 0., -1.))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        dataset.SetProjection(crs.ExportToWkt())
        dataset.GetRasterBand(1).SetNoDataValue(-9999.)
        dataset.GetRasterBand(1).WriteArray(values)
        dataset = None
        self.layer = QgsRasterLayer(path, 'Pendiente', 'gdal')
        self.addCleanup(sip.delete, self.layer)
        self.assertTrue(self.layer.isValid())
        self.rows = tuple(DistributionRow(f'{low} – {high}', 1., 100 / 3, low, high)
                          for low, high in ((0., 5.), (5., 20.), (20., 50.)))
        self.colors = slope_interval_colors(self.rows)

    def test_native_renderer_colors_half_open_classes_and_preserves_layer_opacity(self):
        layer = self.layer
        layer.renderer().setOpacity(.42)
        old_key = raster_style_key(layer)
        apply_slope_style(layer, self.rows, self.colors)
        renderer = layer.renderer()
        self.assertEqual(renderer.opacity(), .42)
        self.assertNotEqual(raster_style_key(layer), old_key)
        renderer.setOpacity(1.)
        block = renderer.block(1, QgsRectangle(layer.extent()), 8, 1)
        pixel = block.image().copy().pixelColor
        self.assertEqual([pixel(i, 0).alpha() for i in (0, 6, 7)], [0, 0, 0])
        self.assertEqual([pixel(i, 0).name() for i in range(1, 6)],
                         [self.colors[i].name() for i in (0, 0, 1, 2, 2)])

    def test_legend_draws_the_same_stepped_colors_with_their_native_widths(self):
        apply_slope_style(self.layer, self.rows, self.colors)
        categorical, entries = legend_colors(self.layer.renderer())
        self.assertFalse(categorical)
        self.assertEqual(tuple(color for _, color, _ in entries), self.colors)
        self.assertEqual(tuple(label for _, _, label in entries), tuple(row.label for row in self.rows))
        picture = QImage(320, 40, QImage.Format_RGB32)
        picture.fill(QColor('white'))
        painter = QPainter(picture)
        try:
            draw_raster_legend(painter, QRectF(0, 0, 320, 40), dict(layer=self.layer, unit='%'))
        finally:
            painter.end()
        # The legend stretches the widths [5, 15, 30] over its 304 px bar.
        for index, positions in enumerate(((15, 34), (45, 122), (134, 303))):
            for x in positions:
                self.assertEqual(picture.pixelColor(x, 10), self.colors[index])

    def test_selected_class_retains_its_color_without_painting_an_adjacent_class(self):
        color = self.colors[1]
        renderer = _selection_renderer(self.layer.dataProvider(), (5., 20., False), False, color)
        block = renderer.block(1, QgsRectangle(self.layer.extent()), 8, 1)
        image = block.image().copy()
        self.assertEqual(image.pixelColor(3, 0), color)
        self.assertEqual([image.pixelColor(i, 0).alpha() for i in (2, 4)], [0, 0])

    def test_flat_view_visibly_emphasizes_only_the_class_even_over_its_opaque_color(self):
        bounds = (100., 199., 102., 200.)
        values = np.array([[5., 20.]])
        data = RasterData('slope', '%', bounds, values, np.ones_like(values, dtype=bool), None, 5., 20., 1.)
        selected, neighbor = self.colors[1:]
        image = QImage(100, 50, QImage.Format_RGB32)
        image.fill(selected)
        painter = QPainter(image)
        try:
            painter.fillRect(QRectF(50, 0, 50, 50), neighbor)
            RasterDrape().flat_highlight(painter, QRectF(0, 0, 100, 50), data,
                                        (5., 20., False), selected, .64, emphasize=True)
        finally:
            painter.end()
        accent = image.pixelColor(25, 25)
        self.assertNotEqual(accent, selected)
        self.assertGreater(accent.green(), accent.red())
        self.assertEqual(image.pixelColor(75, 25), neighbor)

    def test_flat_slope_is_green_and_the_largest_class_is_red_in_either_unit(self):
        flat = (DistributionRow('0', 1., 100., 0., 0.),)
        green, = slope_interval_colors(flat)
        self.assertGreater(green.green(), green.red())
        for unit in ('%', '°'):
            colors = slope_interval_colors(self.rows, unit=unit)
            self.assertEqual(colors[0], green)
            self.assertGreater(colors[-1].red(), colors[-1].green())
            self.assertEqual(len(set(color.name() for color in colors)), len(self.rows))

    def test_provisional_gradient_spreads_colors_by_physical_angle(self):
        stops = slope_gradient(2000.)
        angles = [math.atan(value / 100.) for value, _ in stops]
        self.assertEqual(stops[-1][0], 2000.)
        np.testing.assert_allclose(np.diff(angles), angles[-1] / (len(angles) - 1))
        degree_stops = slope_gradient(math.degrees(angles[-1]), unit='°')
        np.testing.assert_allclose(np.degrees(angles), [value for value, _ in degree_stops])
        self.assertEqual([color for _, color in degree_stops], [color for _, color in stops])
        for maximum in (0., float('inf'), float('nan'), math.ulp(0.)):
            positions = [value for value, _ in slope_gradient(maximum)]
            self.assertTrue(all(math.isfinite(value) for value in positions))
            self.assertTrue(all(a < b for a, b in zip(positions, positions[1:])))

    def test_map_slope_pin_and_visibility_keep_the_selection_local_to_the_visible_raster(self):
        project = QgsProject.instance()
        group = project.layerTreeRoot().addGroup('Pendiente de prueba')
        self.addCleanup(project.layerTreeRoot().removeChildNode, group)
        layer = self.layer.clone()
        layer.setCustomProperty(TERRAIN_RASTER_OWNER, 'slope')
        apply_slope_style(layer, self.rows, self.colors)
        project.addMapLayer(layer, False)
        self.addCleanup(project.removeMapLayer, layer.id())
        node = group.addLayer(layer)
        canvas = QgsMapCanvas()
        self.addCleanup(canvas.close)
        canvas.resize(500, 300)
        canvas.setDestinationCrs(layer.crs())
        canvas.setExtent(QgsRectangle(98., 197., 110., 202.))
        canvas.show()
        owner = QWidget()
        self.addCleanup(owner.close)
        owner.show()
        owner._distribution = object()
        owner.active_raster_node = lambda: node
        clicks = []
        owner._distribution_point = lambda point, source, pin=False: clicks.append((point, source, pin))
        hover = TerrainRasterHover(owner, SimpleNamespace(mapCanvas=lambda: canvas))
        self.addCleanup(hover.dispose)
        cleared = []

        def clear():
            cleared.append(True)
            hover.clear()

        owner._clear_distribution_selection = clear
        self.app.processEvents()
        settings = canvas.mapSettings()
        pixel = settings.mapToPixel().transform(102.5, 199.5)
        old_view = (canvas.extent(), canvas.scale(), canvas.rotation(), settings.destinationCrs())
        self.assertTrue(hover.has_visible_slope())
        hover._position = QPoint(0, 0)
        hover._timer.start()
        hover.pin_at(QPoint(round(pixel.x()), round(pixel.y())))
        self.assertFalse(hover._timer.isActive())
        point, source, pinned = clicks[0]
        self.assertAlmostEqual(point.x(), 102.5, delta=canvas.mapUnitsPerPixel())
        self.assertAlmostEqual(point.y(), 199.5, delta=canvas.mapUnitsPerPixel())
        self.assertEqual((source, pinned), ('map', True))

        layer.renderer().setOpacity(.42)
        hover.show(node, (5., 20., False), False, color=self.colors[1])
        overlay = project.mapLayer(hover._overlay_id)
        self.assertEqual(overlay.blendMode(), QPainter.CompositionMode_HardLight)
        self.assertEqual(layer.renderer().opacity(), .42)
        self.assertAlmostEqual(overlay.renderer().opacity(), .64 * .42)
        layer.renderer().setOpacity(.5)
        hover.sync_source_opacity()
        self.assertAlmostEqual(overlay.renderer().opacity(), .32)
        group.setItemVisibilityChecked(False)
        QTest.qWait(20)
        self.assertEqual(cleared, [True])
        self.assertIsNone(hover._overlay_id)
        self.assertFalse(hover.has_visible_slope())
        self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation(),
                          canvas.mapSettings().destinationCrs()), old_view)
