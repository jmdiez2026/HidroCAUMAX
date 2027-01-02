"""Verify the complete raster legend and the shared altitude interval mask."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.core import QgsApplication, QgsPalettedRasterRenderer
from qgis.PyQt.QtCore import QRectF
from qgis.PyQt.QtGui import QColor, QImage, QPainter

from caumax_consulta import morphology_charts
from caumax_consulta.morphology_raster_view import draw_raster_legend, selection_mask
from caumax_consulta.terrain_raster_style import category_palette


class MorphologyRasterViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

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
