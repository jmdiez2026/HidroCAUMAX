"""Sampled contour geometry, safety bounds and reuse across view transforms."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QImage, QPainter

from caumax_consulta import morphology_contours as contours
from caumax_consulta.morphology_charts import paint_layers
from caumax_consulta.morphology_relief import Terrain


def terrain(heights):
    return Terrain((410000., 4413000., 410144., 4413096.), heights, None)


class MorphologyContourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def test_interpolation_from_centres_with_zero_based_decimal_spacing(self):
        z = np.tile(np.arange(12, dtype=np.float32) * .5 - 2.75, (8, 1))
        result = contours.build_contours(terrain(z), .5)
        self.assertEqual(result.interval, .5)
        self.assertEqual(set(result.labels), {-2.5, 0., 2.5})
        self.assertEqual(len(result.major), 3)
        self.assertEqual(len(result.minor), 8)
        locations = sorted(line.first().x() for line in result.major + result.minor)
        np.testing.assert_allclose(locations, np.arange(1, 12) / 12, atol=1e-6)
        for line in result.major + result.minor:
            self.assertAlmostEqual(line.boundingRect().height(), 1.)
            self.assertAlmostEqual(line.boundingRect().width(), 0.)

    def test_nodata_hole_splits_the_line_without_altering_sample(self):
        z = np.tile(np.arange(6, dtype=np.float32) * 10 + 5, (8, 1))
        z[3:5, 2:4] = np.nan
        original = z.copy()
        result = contours.build_contours(terrain(z), 30)
        self.assertFalse(result.major)
        self.assertEqual(len(result.minor), 2)
        sections = sorted((line.boundingRect().top(), line.boundingRect().bottom())
                          for line in result.minor)
        np.testing.assert_allclose(sections, [(0, 3/8), (5/8, 1)])
        np.testing.assert_equal(z, original)

    def test_map_and_perspective_use_the_contour_terrain_extent(self):
        display = terrain(np.tile(np.arange(6) * 10 + 5, (8, 1)))
        lines = contours.build_contours(display, 30)
        self.assertEqual(lines.extent, display.extent)
        # The visual terrain extends asymmetrically beyond the active basin.
        # Its 30 m contour runs at easting 410072, from northing 4413096
        # down to 4413000. At 2 px/m this gives x=136 and y=16..208.
        extent = (410024., 4413024., 410084., 4413084.)
        field = SimpleNamespace(name='Altitud', area=[3600.], image=np.ones((2, 2), np.uint8))
        for perspective in (False, True):
            with self.subTest(perspective=perspective):
                original = None if perspective else Terrain(extent, None, None)
                data = SimpleNamespace(extent=extent, terrain=original, outline=(), outlet=extent[:2])
                image = QImage(240, 240, QImage.Format_ARGB32)
                image.fill(Qt.transparent)
                painter = QPainter(image)
                try:
                    paint_layers(painter, QRectF(40, 40, 120, 120), data, field, False, False, -1,
                                 None, contours=lines, perspective=perspective)
                finally:
                    painter.end()
                for y in (20, 200):
                    self.assertGreater(image.pixelColor(136, y).alpha(), 0)
                    self.assertEqual(image.pixelColor(100, y).alpha(), 0)
                for y in (8, 216):
                    self.assertEqual(image.pixelColor(136, y).alpha(), 0)

    def test_scaled_and_translated_drawing_and_painter_state(self):
        z = np.tile(np.arange(6) * 10 + 5, (8, 1))
        result = contours.build_contours(terrain(z), 10)
        canvas = QImage(500, 300, QImage.Format_ARGB32)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        try:
            painter.scale(2, 2)
            before = painter.transform(), painter.pen(), painter.brush(), painter.font()
            contours.draw_contours(painter, QRectF(20, 10, 180, 120), result)
            self.assertEqual(before, (painter.transform(), painter.pen(), painter.brush(), painter.font()))
        finally:
            painter.end()
        for x in (100, 160, 220, 280, 340):
            self.assertGreater(canvas.pixelColor(x, 50).alpha(), 0)
            self.assertEqual(canvas.pixelColor(x + 10, 50).alpha(), 0)
            self.assertEqual(canvas.pixelColor(x, 5).alpha(), 0)
        self.assertGreater(canvas.pixelColor(340, 50).alpha(), canvas.pixelColor(220, 50).alpha())

    def test_opt_in_labels_draw_over_the_basin_in_plan_and_perspective(self):
        z = np.tile(np.arange(12) * 10 + 5, (8, 1))
        paths = contours.build_contours(terrain(z), 10, show_labels=False)
        rect = QRectF(30, 30, 360, 240)

        def draw(visible, perspective):
            paths.show_labels = visible
            image = QImage(420, 300, QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            try:
                contours.draw_contours(painter, rect, paths, basin_rect=rect, perspective=perspective)
            finally:
                painter.end()
            return image

        for perspective in (False, True):
            with self.subTest(perspective=perspective):
                plain = draw(False, perspective)
                labelled = draw(True, perspective)
                self.assertNotEqual(plain, labelled)
                self.assertEqual(plain, draw(False, perspective))
                self.assertEqual(plain.pixelColor(180, 90), labelled.pixelColor(180, 90))

    def test_invalid_empty_and_expensive_requests_are_explained_before_gdal(self):
        low = terrain(np.array([[5., 8.], [6., 9.]]))
        noisy = terrain(np.indices((100, 100)).sum(axis=0) % 2 * 100.)
        with patch.object(contours.gdal, 'ContourGenerateEx') as generate:
            for step in (0, -1, float('nan'), float('inf')):
                with self.assertRaisesRegex(ValueError, 'positiva'):
                    contours.build_contours(low, step)
            with self.assertRaisesRegex(ValueError, 'No hay curvas'):
                contours.build_contours(low, 10)
            with self.assertRaisesRegex(ValueError, 'No hay curvas'):
                contours.build_contours(terrain(np.full((3, 5), 4.)), 1)
            with self.assertRaisesRegex(ValueError, 'válidas'):
                contours.build_contours(terrain(np.full((3, 5), np.nan)), 1)
            with self.assertRaisesRegex(ValueError, '150'):
                contours.build_contours(low, .01)
            with self.assertRaisesRegex(ValueError, 'Aumenta la equidistancia'):
                contours.build_contours(noisy, 1)
            generate.assert_not_called()


if __name__ == '__main__':
    unittest.main()
