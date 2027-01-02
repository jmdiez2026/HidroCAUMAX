"""Check relief image filtering and picking across perspective densities."""
import unittest

import numpy as np
from qgis.PyQt.QtGui import QImage

from caumax_consulta.morphology_relief import Perspective, Terrain, camera_pose, image, shade


def pixels(raster):
    rgba = raster.convertToFormat(QImage.Format_RGBA8888)
    buffer = rgba.constBits()
    buffer.setsize(rgba.width()*rgba.height()*4)
    return np.frombuffer(buffer, np.uint8).reshape(rgba.height(), rgba.width(), 4).copy()


class MorphologyPerspectiveTests(unittest.TestCase):
    def setUp(self):
        rows, cols = np.indices((24, 32), dtype=np.float32)
        heights = rows*1.5+cols*.25
        bounds = (400000., 4600000., 400320., 4600240.)
        self.terrain = Terrain(bounds, heights, shade(heights, 10, 10))

    def test_texture_edge_filters_color_and_preserves_transparency(self):
        mesh = Perspective(self.terrain, self.terrain.extent, 15, resolution=420)
        left, top, width, height = mesh.clip
        surface = mesh.dest[0]-top, mesh.dest[1]-left
        opaque = np.array([[[0, 0, 0, 255], [255, 255, 255, 255]]]*2, dtype=np.uint8)
        result = pixels(mesh.render(image(opaque)))
        self.assertEqual(result.shape, (height, width, 4))
        red = result[surface][:, 0]
        self.assertTrue(np.any(red == 0))
        self.assertTrue(np.any(red == 255))
        self.assertGreater(np.count_nonzero((red > 32) & (red < 223)), 20)

        color = np.array([29, 105, 173])
        transparent = np.array([[[29, 105, 173, 255], [255, 0, 255, 0]]]*2, dtype=np.uint8)
        surface_colors = pixels(mesh.render(image(transparent)))[surface]
        alpha = surface_colors[:, 3]
        transition = (alpha >= 64) & (alpha <= 191)
        self.assertGreater(np.count_nonzero(transition), 20)
        # The partly transparent surface keeps the color of the opaque texel.
        # Account for rounding during Qt's conversion from premultiplied RGBA.
        self.assertLessEqual(np.abs(surface_colors[transition, :3].astype(int)-color).max(), 3)

    def test_picking_preserves_ground_coordinates_at_different_densities(self):
        texture = image(self.terrain.pixels)
        sizes = []
        for resolution in (270, 640):
            with self.subTest(resolution=resolution):
                mesh = Perspective(self.terrain, self.terrain.extent, 26, resolution=resolution)
                left, top, width, height = mesh.clip
                sizes.append(width)
                target = (.45, .55)
                distance = (mesh.uv[0]-target[0])**2+(mesh.uv[1]-target[1])**2
                nearest = np.argmin(distance)
                row, col = mesh.dest[0][nearest]-top, mesh.dest[1][nearest]-left
                point = mesh.locate(float(col)+.5, float(row)+.5)
                self.assertIsNotNone(point)
                np.testing.assert_allclose(point, target, atol=.02)
                rendered = pixels(mesh.render(texture))
                self.assertEqual(mesh.locate(float(col)+.5, float(row)+.5), point)
                self.assertIsNone(mesh.locate(-1, 0))
                self.assertIsNone(mesh.locate(width, height))

                ground = np.zeros((height, width), dtype=bool)
                ground[mesh.dest[0]-top, mesh.dest[1]-left] = True
                wall = np.argwhere(~ground & (rendered[:, :, 3] == 255))
                self.assertGreater(len(wall), 0)
                y, x = wall[len(wall)//2]
                self.assertIsNone(mesh.locate(float(x)+.5, float(y)+.5))
        self.assertGreater(sizes[1], 2*sizes[0])

    def test_concave_terrain_has_brown_cut_walls_with_empty_gaps(self):
        bounds = (0., 0., 640., 640.)
        heights = np.full((64, 64), np.nan, np.float32)
        heights[6:23, 6:58] = 30.
        heights[38:58, 6:58] = 0.
        heights[6:58, 6:20] = np.linspace(30., 0., 52)[:, None]
        surface = np.broadcast_to(np.array([20, 55, 98, 255], np.uint8), heights.shape + (4,))
        terrain = Terrain(bounds, heights, surface)

        for angle in (0, 25, 175):
            with self.subTest(angle=angle):
                continuous = Perspective(terrain, bounds, angle, resolution=440, tilt=40)
                mesh = Perspective(terrain, bounds, angle, resolution=440, tilt=40, cut_walls=True)
                left, top, width, height = mesh.clip
                result = pixels(mesh.render(image(surface)))
                ground = np.zeros((height, width), dtype=bool)
                ground[mesh.dest[0]-top, mesh.dest[1]-left] = True
                walls = ~ground & (result[:, :, 3] == 255)
                self.assertGreater(np.count_nonzero(walls), 500)
                brown = result[walls, :3]
                self.assertTrue(np.all((brown[:, 0] > brown[:, 1]) & (brown[:, 1] > brown[:, 2])))
                np.testing.assert_array_equal(result[ground], np.broadcast_to(surface[0, 0], result[ground].shape))

                old_ground = np.zeros((440, 440), dtype=bool)
                old_ground[continuous.dest] = True
                gap = old_ground[top:top+height, left:left+width] & ~ground
                self.assertGreater(np.count_nonzero(gap & walls), 100)
                self.assertGreater(np.count_nonzero(gap & (result[:, :, 3] == 0)), 30)
                y, x = np.argwhere(gap & walls)[0]
                self.assertIsNone(mesh.locate(x, y))

    def test_passing_the_zenith_keeps_screen_orientation_and_ground_coordinates(self):
        poses = []
        for inclination in (89.99,90.01):
            angle,tilt,roll = camera_pose(34.,inclination,27.)
            mesh = Perspective(self.terrain,self.terrain.extent,angle,resolution=360,tilt=tilt)
            left,top,w,h = mesh.clip
            cos,sin = np.cos(np.radians(roll)),np.sin(np.radians(roll))
            points = []
            for u,v in ((.22,.24),(.64,.3),(.45,.75)):
                index = np.argmin((mesh.uv[0]-u)**2+(mesh.uv[1]-v)**2)
                row,col = mesh.dest[0][index]-top,mesh.dest[1][index]-left
                np.testing.assert_allclose(mesh.locate(col+.5,row+.5),(u,v),atol=.015)
                x,y = col+.5-w/2,row+.5-h/2
                points.append((cos*x-sin*y,sin*x+cos*y))
            poses.append(points)
        np.testing.assert_allclose(poses[0],poses[1],atol=2.)
