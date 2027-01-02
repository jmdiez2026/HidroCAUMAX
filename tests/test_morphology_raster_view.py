"""Verify that the 3D texture and selection use the native raster classes."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.core import QgsApplication, QgsPalettedRasterRenderer
from qgis.PyQt.QtCore import QRectF
from qgis.PyQt.QtGui import QColor, QImage, QPainter

from caumax_consulta import morphology_charts
from caumax_consulta.morphology_raster_view import draw_raster_legend, native_values, selection_mask
from caumax_consulta.terrain_distribution import RasterData
from caumax_consulta.terrain_raster_style import category_palette


class MorphologyRasterViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        values = np.array([[-2., 4., 128.], [0., 4., 64.]], dtype=np.float32)
        valid = np.array([[True, True, False], [True, True, True]])
        self.data = RasterData('tpi', 'm', (100., 200., 130., 220.), values, valid, None, -2., 64., 100.)

    def test_native_sampling_keeps_classes_with_different_terrain_bounds(self):
        terrain = (95., 195., 135., 225.)
        x = np.array([97., 105., 115., 125., 115., 125., 130.])
        y = np.array([215., 215., 215., 215., 205., 205., 205.])
        result = native_values(self.data, terrain, (x - 95.) / 40., (225. - y) / 30.)
        np.testing.assert_array_equal(result, [np.nan, -2., 4., np.nan, 4., 64., np.nan])
        np.testing.assert_array_equal(selection_mask(result, (4., 4., True)),
                                      [False, False, True, False, True, False, False])

    def test_interval_mask_does_not_bleed_into_the_next_bin(self):
        values = np.array([-2., 0., 2., 4., 64., np.nan])
        np.testing.assert_array_equal(selection_mask(values, (-2., 4., False)),
                                      [True, True, True, False, False, False])
        np.testing.assert_array_equal(selection_mask(values, (4., 64., True)),
                                      [False, False, False, True, True, False])

    def test_vertical_raster_keys_render_every_category_with_its_name_and_color(self):
        for key, title in (('direction', 'Dirección de Flujo D8'), ('geomorphons', 'Geomorphons')):
            with self.subTest(key=key):
                categories = category_palette(key)
                renderer = QgsPalettedRasterRenderer(None, 1, [
                    QgsPalettedRasterRenderer.Class(code, QColor(color), name)
                    for code, name, color in categories])
                raster = dict(layer=SimpleNamespace(renderer=lambda: renderer), title=title)
                image = QImage(310, 185, QImage.Format_ARGB32)
                image.fill(0)
                box = QRectF(image.rect())
                with QPainter(image) as painter, patch.object(
                        morphology_charts, '_map_key_text', wraps=morphology_charts._map_key_text) as text:
                    area = draw_raster_legend(painter, box, raster)
                self.assertTrue(box.contains(area))
                self.assertFalse(area.intersects(morphology_charts.map_key_rectangles(box)[0]))
                row_height = area.height()/(len(categories)+1)
                labels = [call.args[-1] for call in text.call_args_list]
                self.assertEqual(labels, [title, *(f'{code} · {name}' for code, name, _ in categories)])
                for index, (_, _, color) in enumerate(categories):
                    self.assertEqual(image.pixelColor(round(area.left()+5),
                                     round(area.top()+row_height*(index+1.5))), QColor(color))
