"""Verify that the native QGIS classes and relief legend share each raster palette."""

from itertools import groupby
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
from qgis.core import (QgsApplication, QgsMapLayerStyle, QgsMapRendererSequentialJob,
                       QgsProject, QgsRectangle, QgsRasterLayer)
from qgis.gui import QgsMapCanvas

from caumax_consulta.delineation_cleanup import TERRAIN_RASTER_OWNER
from caumax_consulta.morphology_raster_view import RasterDrape, draw_raster_legend, legend_colors, raster_style_key
from caumax_consulta.terrain_distribution import DistributionRow
from caumax_consulta.terrain_raster_hover import TerrainRasterHover, _selection_renderer
from caumax_consulta.terrain_raster_style import (apply_raster_style, category_palette, provisional_raster_gradient,
                                                 raster_class_colors, raster_palettes, slope_gradient)


class TerrainRasterStyleTests(unittest.TestCase):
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
        self.colors = raster_class_colors('slope', self.rows)

    def test_native_renderer_colors_half_open_classes_and_preserves_layer_opacity(self):
        layer = self.layer
        for key in ('slope', 'tri', 'tpi', 'accumulation', 'hillshade'):
            with self.subTest(key=key):
                colors = raster_class_colors(key, self.rows)
                layer.renderer().setOpacity(.42)
                old_key = raster_style_key(layer)
                apply_raster_style(layer, self.rows, colors)
                renderer = layer.renderer()
                self.assertEqual(renderer.opacity(), .42)
                self.assertNotEqual(raster_style_key(layer), old_key)
                renderer.setOpacity(1.)
                block = renderer.block(1, QgsRectangle(layer.extent()), 8, 1)
                pixel = block.image().copy().pixelColor
                self.assertEqual([pixel(i, 0).alpha() for i in (0, 6, 7)], [0, 0, 0])
                self.assertEqual([pixel(i, 0).name() for i in range(1, 6)],
                                 [colors[i].name() for i in (0, 0, 1, 2, 2)])

    def test_vertical_legend_keeps_the_stepped_colors_and_proportions(self):
        apply_raster_style(self.layer, self.rows, self.colors)
        categorical, entries = legend_colors(self.layer.renderer())
        self.assertFalse(categorical)
        self.assertEqual(tuple(color for _, color, _ in entries), self.colors)
        self.assertEqual(tuple(label for _, _, label in entries), tuple(row.label for row in self.rows))
        picture = QImage(320, 240, QImage.Format_RGB32)
        picture.fill(QColor('white'))
        with QPainter(picture) as painter:
            area = draw_raster_legend(painter, QRectF(picture.rect()),
                                      dict(layer=self.layer, title='Pendiente D8', unit='%'))
        x = round(area.left()+5)
        names = [color.name() for color in self.colors]
        pixels = [picture.pixelColor(x, y).name() for y in range(picture.height())]
        runs = [(name, len(list(run))) for name, run in groupby(pixels) if name in names]
        self.assertEqual([name for name, _ in runs], names[::-1])
        heights = np.array([height for _, height in runs])
        # The three classes occupy 30, 15 and 5 percentage points from the top down.
        np.testing.assert_allclose(heights/heights.sum(), [.6, .3, .1], atol=.02)

    def test_selected_class_retains_its_color_without_painting_an_adjacent_class(self):
        color = self.colors[1]
        renderer = _selection_renderer(self.layer.dataProvider(), (5., 20., False), False, color)
        block = renderer.block(1, QgsRectangle(self.layer.extent()), 8, 1)
        image = block.image().copy()
        self.assertEqual(image.pixelColor(3, 0), color)
        self.assertEqual([image.pixelColor(i, 0).alpha() for i in (2, 4)], [0, 0])

    def test_full_raster_view_blends_all_native_classes_over_the_terrain(self):
        apply_raster_style(self.layer, self.rows, self.colors)
        bounds = (100., 199., 108., 200.)
        relief = QColor('#a5bba6')
        image = QImage(8, 8, QImage.Format_RGB32)
        image.fill(relief)
        with QPainter(image) as painter:
            RasterDrape().paint(painter, QRectF(image.rect()), bounds, self.layer, opacity=.5)
        for column, color in zip((1, 3, 4), self.colors, strict=True):
            blended = image.pixelColor(column, 4)
            for actual, pigment, base in zip(blended.getRgb(), color.getRgb(), relief.getRgb()):
                self.assertAlmostEqual(actual, (pigment + base) / 2, delta=1)
        self.assertEqual(image.pixelColor(0, 4), relief)
        self.assertEqual(image.pixelColor(7, 4), relief)

    def test_flat_slope_is_green_and_the_largest_class_is_red_in_either_unit(self):
        flat = (DistributionRow('0', 1., 100., 0., 0.),)
        green, = raster_class_colors('slope', flat)
        self.assertGreater(green.green(), green.red())
        for unit in ('%', '°'):
            colors = raster_class_colors('slope', self.rows, unit=unit)
            self.assertEqual(colors[0], green)
            self.assertGreater(colors[-1].red(), colors[-1].green())
            self.assertEqual(len(set(color.name() for color in colors)), len(self.rows))

    def test_numeric_contrast_enhances_extremes_without_clipping_classes_or_changing_opacity(self):
        from caumax_consulta.terrain_raster_style import _PALETTES

        for key in ('slope', 'tri', 'tpi', 'accumulation'):
            samples = (np.geomspace(1., 1e6, 33) if key == 'accumulation' else
                       range(-16, 17) if key == 'tpi' else range(33))
            rows = tuple(DistributionRow('', 1., 1., v, v) for v in samples)
            for original, enhanced in zip(_PALETTES[key], raster_palettes(key), strict=True):
                with self.subTest(key=key, palette=original[0]):
                    self.assertEqual(original[:2], enhanced[:2])
                    before, after = original[2], enhanced[2]
                    self.assertEqual(before[1:-1], after[1:-1])
                    self.assertNotIn('#ffffff', after)
                    self.assertNotIn('#000000', after)
                    a, b = [QColor(stop).getRgb()[:3] for stop in (before[0], before[-1])]
                    c, d = [QColor(stop).getRgb()[:3] for stop in (after[0], after[-1])]
                    self.assertGreater(math.dist(c, d), math.dist(a, b))
                    if all(1.5 * abs(x - y) <= 255 for x, y in zip(a, b)):
                        self.assertAlmostEqual(math.dist(c, d), 1.5 * math.dist(a, b), delta=1)
                    colors = raster_class_colors(key, rows, unit='°', palette=original[0])
                    self.assertEqual(len({color.name() for color in colors}), len(rows))
                    self.assertTrue(all(color.alpha() == 255 for color in colors))

    def test_noninteractive_accumulation_keeps_its_original_gradient(self):
        from caumax_consulta.terrain_raster_panel import _style

        _style(self.layer, 'accumulation', 1., 100., 100.)
        entries = self.layer.renderer().shader().rasterShaderFunction().colorRampItemList()
        self.assertEqual([entry.color.name() for entry in entries],
                         ['#edf7ff', '#afd9f1', '#5aace0', '#207db9', '#123a78'])
        _style(self.layer, 'accumulation', 1., 100., 100., interactive_unit='celdas')
        entries = self.layer.renderer().shader().rasterShaderFunction().colorRampItemList()
        self.assertEqual(tuple(entry.color.name() for entry in entries), raster_palettes('accumulation')[0][2])

    def test_menu_swatches_match_native_ramps_and_keep_default_choices(self):
        samples = {
            'slope': (0., 25., 50., 100., 500.),
            'tri': (0., 1., 4., 9., 16.),
            'accumulation': (1., 10., 100., 1000., 10000.),
            'hillshade': (0., 63.75, 127.5, 191.25, 255.),
            'tpi': (-8., -2., 0., 2., 8.),
        }
        for key, values in samples.items():
            rows = tuple(DistributionRow('', 1., 20., v, v) for v in values)
            options = raster_palettes(key)
            self.assertEqual(options[0][0], 'default')
            self.assertEqual(len({name for name, _, _ in options}), 5)
            self.assertEqual(len({label for _, label, _ in options}), 5)
            variants = set()
            for name, label, swatches in options:
                with self.subTest(key=key, palette=name):
                    self.assertTrue(label)
                    colors = raster_class_colors(key, rows, palette=name)
                    self.assertTrue(all(c.isValid() and c.alpha() == 255 for c in colors))
                    variants.add(tuple(c.name() for c in colors))
                    self.assertEqual((colors[0], colors[-1]), (QColor(swatches[0]), QColor(swatches[-1])))
                    if name == 'default':
                        self.assertEqual(colors, raster_class_colors(key, rows))
                        self.assertEqual(colors, raster_class_colors(key, rows, palette='unknown'))
                    if key == 'tpi':
                        self.assertEqual(colors[2], QColor(swatches[2]))
                        self.assertLess(colors[2].saturation(), 20)
                        self.assertGreater(colors[2].lightness(), max(colors[1].lightness(), colors[3].lightness()))
                    elif key != 'slope':
                        levels = [c.lightness() for c in colors]
                        self.assertEqual(levels, sorted(levels, reverse=key != 'hillshade'))
                    if key != 'hillshade' or name != 'default':
                        stops = provisional_raster_gradient(key, values[0], values[-1], values[-1], palette=name)
                        self.assertEqual(tuple(color for _, color in stops), swatches)
            self.assertEqual(len(variants), 5)

    def test_alternate_palettes_keep_category_codes_across_sparse_basins(self):
        for key in ('direction', 'geomorphons'):
            categories = category_palette(key)
            self.assertEqual(len(raster_palettes(key)), 5)
            for name, _, swatches in raster_palettes(key):
                with self.subTest(key=key, palette=name):
                    palette = category_palette(key, palette=name)
                    self.assertEqual([(i, label) for i, label, _ in palette],
                                     [(i, label) for i, label, _ in categories])
                    self.assertEqual(tuple(s for _, _, s in palette), swatches)
                    self.assertEqual(len(set(swatches)), len(categories))
                    codes = [entry[0] for entry in categories]
                    rows = [DistributionRow('', 1., 25., code, code, code) for code in codes[::-3]]
                    colors = raster_class_colors(key, rows, palette=name)
                    self.assertEqual(colors, tuple(QColor(s) for s in swatches[::-3]))
                    apply_raster_style(self.layer, rows, colors, categorical=True)
                    self.assertEqual({entry.value: entry.color for entry in self.layer.renderer().classes()},
                                     dict(zip(codes[::-3], colors, strict=True)))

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

    def test_tri_accumulation_and_hillshade_use_independent_ordered_palettes(self):
        tri = raster_class_colors('tri', self.rows)
        accumulation = raster_class_colors('accumulation', self.rows)
        hillshade = raster_class_colors('hillshade', self.rows)
        self.assertNotEqual(tri, accumulation)
        self.assertGreater(tri[-1].blue(), tri[-1].red())
        self.assertGreater(accumulation[-1].blue(), accumulation[-1].red())
        self.assertLess(tri[-1].lightness(), tri[0].lightness())
        self.assertLess(accumulation[-1].lightness(), accumulation[0].lightness())
        self.assertEqual([color.red() for color in hillshade], [20, 29, 48])
        self.assertTrue(all(color.red() == color.green() == color.blue() for color in hillshade))
        extremes = [DistributionRow(str(value), 1., 50., value, value) for value in (0., 255.)]
        self.assertEqual(raster_class_colors('hillshade', extremes),
                         (QColor(18, 18, 18), QColor(237, 237, 237)))

    def test_tpi_color_is_neutral_at_zero_and_changes_for_both_sides(self):
        rows = [DistributionRow('', 1., 25., low, high)
                for low, high in ((-10., -4.), (-4., -1.), (-1., 1.), (1., 4.), (4., 10.))]
        colors = raster_class_colors('tpi', rows)
        neutral = QColor(dict(provisional_raster_gradient('tpi', -10., 10., 10.))[0.])
        self.assertEqual(colors[2], neutral)
        self.assertGreater(colors[0].blue(), colors[0].red())
        self.assertGreater(colors[-1].red(), colors[-1].blue())
        self.assertEqual(raster_class_colors('tpi', rows[:2])[0], colors[0])

    def test_category_colors_follow_original_codes_even_when_codes_are_missing(self):
        for key, chosen in (('direction', (0, 4, 16, 128)), ('geomorphons', (1, 3, 5, 10))):
            with self.subTest(key=key):
                palette = {code: (label, color) for code, label, color in category_palette(key)}
                rows = [DistributionRow(f'{code} · {palette[code][0]}', 1., 25., code, code, code)
                        for code in chosen]
                colors = raster_class_colors(key, rows)
                self.layer.renderer().setOpacity(.42)
                before = raster_style_key(self.layer)
                apply_raster_style(self.layer, rows, colors, categorical=True)
                renderer = self.layer.renderer()
                self.assertEqual(renderer.opacity(), .42)
                self.assertNotEqual(raster_style_key(self.layer), before)
                categorical, entries = legend_colors(renderer)
                self.assertTrue(categorical)
                self.assertEqual(tuple(code for code, _, _ in entries), chosen)
                self.assertEqual([color.name() for _, color, _ in entries], [palette[code][1] for code in chosen])
                self.assertEqual([label for _, _, label in entries], [row.label for row in rows])

    def test_vertical_legend_keeps_all_categories_during_qgis_selection(self):
        palette = category_palette('direction')
        rows = [DistributionRow(f'{code} · {label}', 1., 10., code, code, code)
                for code, label, _ in palette]
        colors = raster_class_colors('direction', rows)
        apply_raster_style(self.layer, rows, colors, categorical=True)
        width, height = 310, 220

        def capture(selection):
            image = QImage(width, height, QImage.Format_RGB32)
            image.fill(QColor('white'))
            with QPainter(image) as painter:
                area = draw_raster_legend(painter, QRectF(image.rect()),
                                          dict(layer=self.layer, title='Dirección D8', selection=selection))
            return image, area

        idle, idle_area = capture(None)
        selected, area = capture((4, 4, True))
        self.assertEqual(area, idle_area)
        self.assertEqual(idle, selected)
        row_height = area.height()/(len(colors)+1)
        for index, color in enumerate(colors):
            self.assertEqual(selected.pixelColor(round(area.left()+5),
                             round(area.top()+row_height*(index+1.5))), color)

    def test_qgis_canvas_renders_only_the_interval_and_restores_layer_styles(self):
        project = QgsProject.instance()
        group = project.layerTreeRoot().addGroup('Pendiente de prueba')
        self.addCleanup(project.layerTreeRoot().removeChildNode, group)
        layer = self.layer.clone()
        layer.setCustomProperty(TERRAIN_RASTER_OWNER, 'slope')
        apply_raster_style(layer, self.rows, self.colors)
        project.addMapLayer(layer, False)
        self.addCleanup(project.removeMapLayer, layer.id())
        node = group.addLayer(layer)
        sibling = layer.clone()
        project.addMapLayer(sibling, False)
        self.addCleanup(project.removeMapLayer, sibling.id())
        group.addLayer(sibling)
        canvas = QgsMapCanvas()
        self.addCleanup(canvas.close)
        canvas.resize(500, 300)
        canvas.setDestinationCrs(layer.crs())
        canvas.setCanvasColor(QColor('white'))
        canvas.setLayers([layer, sibling])
        canvas.setExtent(QgsRectangle(98., 197., 110., 202.))
        canvas.show()
        owner = QWidget()
        self.addCleanup(owner.close)
        owner.show()
        owner._disposed = False
        owner._distribution = object()
        owner._distribution_layer_id = ''
        owner.active_raster_node = lambda: node
        owner.checked_layer_ids = lambda: {layer.id(), sibling.id()}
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
        self.assertFalse(hover.has_visible_distribution())
        owner._distribution_layer_id = layer.id()
        self.assertTrue(hover.has_visible_distribution())
        hover._position = QPoint(0, 0)
        hover._timer.start()
        hover.pin_at(QPoint(round(pixel.x()), round(pixel.y())))
        self.assertFalse(hover._timer.isActive())
        point, source, pinned = clicks[0]
        self.assertAlmostEqual(point.x(), 102.5, delta=canvas.mapUnitsPerPixel())
        self.assertAlmostEqual(point.y(), 199.5, delta=canvas.mapUnitsPerPixel())
        self.assertEqual((source, pinned), ('map', True))

        def rendered_color(x):
            settings = canvas.mapSettings()
            point = settings.mapToPixel().transform(x, 199.5)
            job = QgsMapRendererSequentialJob(settings)
            job.start()
            job.waitForFinished()
            return job.renderedImage().pixelColor(round(point.x()), round(point.y()))

        layer.renderer().setOpacity(.42)
        original = QgsMapLayerStyle()
        original.readFromLayer(sibling)
        canvas.setLayerStyleOverrides({sibling.id(): original.xmlData()})
        self.assertNotEqual(rendered_color(101.5), QColor('white'))
        layer_ids = set(project.mapLayers())
        dirty = project.isDirty()
        hover.show(node, (5., 20., False), False, color=self.colors[1])
        self.assertEqual(rendered_color(101.5), QColor('white'))
        self.assertEqual(rendered_color(104.5), QColor('white'))
        self.assertNotEqual(rendered_color(103.5), QColor('white'))
        self.assertEqual(set(project.mapLayers()), layer_ids)
        self.assertEqual(project.isDirty(), dirty)
        self.assertEqual(layer.renderer().opacity(), .42)
        self.assertEqual(sibling.renderer().opacity(), 1.)
        self.assertEqual(len(legend_colors(layer.renderer())[1]), len(self.colors))
        layer.renderer().setOpacity(.5)
        hover.sync_source_opacity()
        filtered = layer.clone()
        QgsMapLayerStyle(canvas.layerStyleOverrides()[layer.id()]).writeToLayer(filtered)
        self.assertEqual(filtered.renderer().opacity(), .5)
        group.setItemVisibilityChecked(False)
        QTest.qWait(20)
        self.assertEqual(cleared, [True])
        self.assertEqual(canvas.layerStyleOverrides(), {sibling.id(): original.xmlData()})
        self.assertNotEqual(rendered_color(101.5), QColor('white'))
        ramp = layer.renderer().shader().rasterShaderFunction()
        self.assertEqual([item.value for item in ramp.colorRampItemList()],
                         [math.nextafter(value, -math.inf) for value in (0., 5., 20.)] + [50.])
        self.assertFalse(hover.has_visible_distribution())
        self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation(),
                          canvas.mapSettings().destinationCrs()), old_view)
