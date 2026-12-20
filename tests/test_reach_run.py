import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import reach_run, taudem_runtime
from caumax_consulta.reach_sources import ReachSource
from caumax_consulta.reach_terrain import crossing_sections


class PrepareReachTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root/'tramo'
        self.folder.mkdir()
        self.dem = self.root/'valle.tif'
        self.crs = osr.SpatialReference()
        self.crs.ImportFromEPSG(25830)
        ds = gdal.GetDriverByName('GTiff').Create(str(self.dem), 201, 201, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((500000, 5, 0, 4601005, 0, -5))
        ds.SetProjection(self.crs.ExportToWkt())
        y, x = np.indices((201, 201))
        ds.GetRasterBand(1).WriteArray(100 + np.abs(y-100) - .02*x)
        ds = None
        self.x, self.y = self.start = (500502.5, 4600502.5)
        self.end = (self.x+80, self.y)
        self.peak = ReachSource('T=10', self.start, 5.)
        self.hydro = ReachSource('ModClark', self.start, 5., (0., 4., 5., 1.), 5.,
                                 datetime.datetime(2026, 12, 20))
        self.steps = []

    def prepare(self, **kwargs):
        args = dict(source=self.peak, lines=[[self.start, self.end]], length=50., end=None,
                    width=30., spacing=20., manning=.035, dem=[self.dem], folder=self.folder,
                    progress=self.steps.append)
        args.update(kwargs)
        data = reach_run.prepare_reach(**args)
        self.assertEqual(self.steps, sorted(self.steps))
        self.assertEqual((self.steps[0], self.steps[-1]), (0, 100))
        self.assertEqual(set(self.folder.iterdir()), {data['axis'], data['cuts'], data['dem']})
        return data

    def test_permanent_reach_along_directed_lines_and_3d_sections(self):
        data = self.prepare()
        self.assertIs(data['source'], self.peak)
        self.assertIsNone(data['result'])
        self.assertEqual(data['warnings'], [])
        self.assertEqual((data['width'], data['manning']), (30, .035))
        ds = ogr.Open(str(data['axis']))
        self.assertEqual(ds.GetLayerCount(), 1)
        layer = ds.GetLayer()
        self.assertTrue(layer.GetSpatialRef().IsSame(self.crs))
        self.assertEqual(layer.GetFeatureCount(), 1)
        feature = layer.GetNextFeature()
        self.assertEqual(feature.GetGeometryRef().GetPoints(), [self.start, (self.x+50, self.y)])
        self.assertEqual((feature['long_m'], feature['qp_m3s']), (50, 5))
        feature = layer = ds = None
        ds = ogr.Open(str(data['cuts']))
        layer = ds.GetLayer()
        self.assertEqual(layer.GetFeatureCount(), 4)
        for i, feature in enumerate(layer):
            section = data['sections'][i]
            self.assertEqual(feature['st'], i)
            self.assertAlmostEqual(feature['dist_m'], section.station)
            self.assertEqual(feature.GetGeometryRef().GetPoints(),
                             [(x, y, z) for (x, y), (_, z) in zip(section.coords, section.points)])
        feature = layer = ds = None
        with self.assertRaises(FileExistsError):
            self.prepare()

    def test_picked_end_and_full_interval_inflows(self):
        data = self.prepare(source=self.hydro, length=None, end=(self.end[0], self.y+10))
        self.assertEqual(data['path'][-1], self.end)
        self.assertTrue(any('10.0 m' in w for w in data['warnings']))
        result = data['result']
        self.assertEqual(result['stage'].shape, (5, 5))
        np.testing.assert_array_equal(result['times'], [0, 5, 10, 15, 20])
        np.testing.assert_array_equal(result['inflow'], [0, 0, 4, 5, 1])
        self.assertAlmostEqual(result['volume_in'], 50.)
        self.assertAlmostEqual(result['balance_error'], 0.)

    def test_adjusted_transient_cuts_are_resampled(self):
        corner = [self.start, (self.x+20, self.y), (self.x+20, self.y+20)]
        data = self.prepare(lines=[corner], source=self.hydro, length=40., width=50.)
        self.assertTrue(any('reorientaron' in w for w in data['warnings']))
        self.assertFalse(crossing_sections(data['sections']))
        first = data['sections'][0]
        self.assertAlmostEqual(first.points[-1][0], 50.)
        self.assertLess(first.coords[0][0], self.x)
        x, y = first.coords[0]
        self.assertAlmostEqual(first.points[0][1], 98 + (y-self.y)/5 - .004*(x-self.x), places=5)

    def test_warn_about_permanent_cut_crossings_without_changing_orientation(self):
        corner = [self.start, (self.x+20, self.y), (self.x+20, self.y+20)]
        data = self.prepare(lines=[corner], length=40., width=50.)
        self.assertIn('ST0', data['warnings'][0])
        self.assertTrue(crossing_sections(data['sections']))

    def test_refuse_folded_cuts_before_transient_calculation(self):
        bend = [self.start, (self.x+20, self.y), (self.x+20, self.y+20), (self.x, self.y+20)]
        with patch.object(reach_run, 'solve_unsteady') as solver:
            with self.assertRaisesRegex(ValueError, 'cruzan'):
                self.prepare(lines=[bend], source=self.hydro, length=60., width=50.)
            solver.assert_not_called()
        self.assertFalse(list(self.folder.iterdir()))

    def test_preflight_guards_before_any_download(self):
        with patch.object(reach_run, 'prepare_dem') as crop:
            for args in (dict(length=None), dict(end=self.end), dict(length=-1),
                         dict(lines=None, length=20000., spacing=200.),
                         dict(lines=None, length=None, end=self.start),
                         dict(width=0.), dict(manning=-1.), dict(spacing=0.), dict(lines=[]),
                         dict(source=ReachSource('Sin paso', self.start, 2., (2.,)))):
                with self.subTest(**args), self.assertRaises(ValueError):
                    self.prepare(**args)
            crop.assert_not_called()
        self.assertFalse(list(self.folder.iterdir()))

    def test_cancel_during_solver_leaves_no_files(self):
        with self.assertRaises(InterruptedError):
            self.prepare(source=self.hydro, cancelled=lambda: bool(self.steps) and self.steps[-1] > 45)
        self.assertFalse(list(self.folder.iterdir()))

    def test_publication_conflict_leaves_external_file_untouched(self):
        target = self.folder/'eje.gpkg'
        def intervene(p):
            if p > 90 and not target.exists():
                target.write_bytes(b'otro')
        with self.assertRaises(FileExistsError):
            self.prepare(progress=intervene)
        self.assertEqual(list(self.folder.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b'otro')

    def test_sector_includes_all_directions_or_both_points(self):
        corners, pad = reach_run._sector(self.start, 1300., None, 110.)
        self.assertEqual(corners, [(self.x-1300, self.y-1300), (self.x+1300, self.y+1300)])
        self.assertGreaterEqual(pad, 110.)
        self.assertEqual(reach_run._sector(self.start, None, self.end, 110.)[0],
                         [self.start, self.end])

    @unittest.skipUnless(taudem_runtime._windows_x64() and
                         (Path(taudem_runtime.__file__).parent / 'vendor' /
                          taudem_runtime.BUNDLE_NAME).is_file(), 'Requiere TauDEM integrado')
    def test_native_d8_valley_then_crop_only_final_axis(self):
        with patch.object(taudem_runtime, '_default_cache', return_value=self.root/'motor'):
            data = self.prepare(lines=None, length=None, end=self.end)
        self.assertEqual((data['path'][0], data['path'][-1]), (self.start, self.end))
        ds = gdal.Open(str(data['dem']))
        self.assertEqual((ds.RasterXSize, ds.RasterYSize), (27, 11))
        ds = None
