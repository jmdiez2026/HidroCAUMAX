import tempfile
import unittest
from pathlib import Path

import numpy as np
from osgeo import gdal, osr

from caumax_consulta.reach_frames import NODATA, ReachGrid
from caumax_consulta.reach_terrain import Section


def section(s, left, right, bed=10.):
    """Test coordinates in column, row indices at centres of 5 m pixels."""
    a = np.array(left)*[5., -5.]+[500002.5, 4600097.5]
    b = np.array(right)*[5., -5.]+[500002.5, 4600097.5]
    center = tuple(.5*(a+b))
    width = np.linalg.norm(a-b)
    return Section(s, center, ((0., bed+2), (width/2, bed), (width, bed+2)),
                   (tuple(a), center, tuple(b)))


class ReachGridTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name)/'sector.tif'
        self.z = np.full((20, 20), 10., dtype=np.float32)
        self.sections = [section(0., (2, 4), (2, 16)), section(30., (8, 4), (8, 16)),
                         section(70., (16, 4), (16, 16))]

    def terrain(self, crs=25830, step=5):
        ds = gdal.GetDriverByName('GTiff').Create(str(self.source), 20, 20, 1, gdal.GDT_Float32)
        reference = osr.SpatialReference()
        reference.ImportFromEPSG(crs)
        ds.SetProjection(reference.ExportToWkt())
        ds.SetGeoTransform((500000., step, 0., 4600100., 0., -step))
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999.)
        band.WriteArray(self.z)
        band = ds = None

    def test_interpolates_by_station_clips_and_reuses_geometry_after_file_closed(self):
        self.z[10, 5] = 9.
        self.terrain()
        grid = ReachGrid(self.source, self.sections)
        self.source.unlink()
        self.assertFalse(grid.warnings)
        self.assertEqual(grid.transform, (500000.,5.,0.,4600100.,0.,-5.))
        self.assertIn('25830', grid.projection)
        result = grid.frame([11., 13., 12.], [-1., 3., 2.])
        for values in result.values():
            self.assertEqual(values.shape, self.z.shape)
            self.assertEqual(values.dtype, np.float32)
            self.assertEqual((values != NODATA).sum(), 15*13)
            self.assertTrue((values[:, :2] == NODATA).all())
            self.assertTrue((values[:, 17:] == NODATA).all())
        np.testing.assert_allclose(result['depth'][10, [2,5,8,12,16]], [1.,3.,3.,2.5,2.])
        np.testing.assert_allclose(result['velocity'][10, [2,5,8,12,16]], [-1.,1.,3.,2.5,2.])
        for dry in grid.frame([10.,10.,10.], [0.,0.,0.]).values():
            self.assertTrue((dry == NODATA).all())

    def test_levee_requires_overtopping_and_nodata_cannot_convey_flow(self):
        self.z[7,:] = 13.
        self.z[12,:] = NODATA
        self.terrain()
        grid = ReachGrid(self.source, self.sections)
        for level in [12., 13., 14.]:
            outputs = grid.frame([level]*3, [1.]*3)
            for values in outputs.values():
                self.assertNotEqual(values[11,7], NODATA)
                self.assertEqual(values[6,7] != NODATA, level > 13.)
                self.assertEqual(values[7,7] != NODATA, level > 13.)
                self.assertTrue((values[12:, :] == NODATA).all())

    def test_turning_cuts_share_one_water_level_per_interpolated_section(self):
        self.terrain()
        cuts = [section(0., (2,4), (2,16)), section(70., (18,8), (14,16))]
        grid = ReachGrid(self.source, cuts)
        frame = grid.frame([11.,13.], [0.,4.])
        # Halfway endpoints are (10,6) and (8,16).
        for col,row in ((10,6), (9,11), (8,16)):
            self.assertAlmostEqual(frame['depth'][row,col], 2.)
            self.assertAlmostEqual(frame['velocity'][row,col], 2.)
        self.assertEqual(frame['depth'][5,10], NODATA)
        self.assertEqual(frame['depth'][16,15], NODATA)

    def test_upstream_and_return_limbs_do_not_shortcut_through_dry_gap(self):
        self.terrain()
        cuts = [section(0., (2,2), (2,4)), section(40., (12,2), (10,4)),
                section(80., (12,16), (10,14)), section(120., (2,16), (2,14))]
        grid = ReachGrid(self.source, cuts)
        frame = grid.frame([11.,11.,14.,14.], [1.,1.,3.,3.])
        self.assertEqual(frame['depth'][3,5], 1.)
        self.assertEqual(frame['depth'][15,5], 4.)
        self.assertTrue((frame['depth'][5:14,5] == NODATA).all())

    def test_intersecting_limbs_exclude_ambiguous_pixels_and_banks_clip_to_dem(self):
        self.terrain()
        # A closed loop followed by a second passage through its northern side.
        cuts = [section(0., (2,2), (4,4)), section(50., (16,2), (14,4)),
                section(100., (16,16), (14,14)), section(150., (2,16), (4,14)),
                section(200., (2,2), (4,4)), section(250., (16,2), (14,4))]
        grid = ReachGrid(self.source, cuts)
        self.assertIn('solapadas', ' '.join(grid.warnings))
        frame = grid.frame([11.,11.,12.,12.,14.,14.], [1.]*6)
        self.assertEqual(frame['depth'][3,8], NODATA)
        self.assertEqual(frame['depth'][15,8], 2.)
        grid = ReachGrid(self.source, [section(0., (2,-3), (2,11)),
                                       section(30., (8,-3), (8,11))])
        self.assertIn('recorte', ' '.join(grid.warnings))
        frame = grid.frame([11.,11.], [1.,1.])
        self.assertEqual(frame['depth'][0,4], 1.)
        self.assertEqual(frame['depth'][-1,4], NODATA)

    def test_warnings_and_invalid_inputs(self):
        self.terrain()
        grid = ReachGrid(self.source, [section(0., (2,1.5), (2,2.5)),
                                       section(4., (2.8,1.5), (2.8,2.5))])
        self.assertTrue(grid.warnings)
        for args in (([11.], [1.,2.]), ([np.nan, 12.], [1.,1.])):
            with self.assertRaises(ValueError):
                grid.frame(*args)
        with self.assertRaises(ValueError):
            ReachGrid(self.source, self.sections[::-1])
        self.terrain(step=25)
        with self.assertRaisesRegex(ValueError, '5 × 5'):
            ReachGrid(self.source, self.sections)
        self.terrain(crs=4326)
        with self.assertRaisesRegex(ValueError, '25830'):
            ReachGrid(self.source, self.sections)
