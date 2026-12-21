"""Reproduce the offline satellite workflow with a simulated IGN service."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr

from caumax_consulta import burn_po, clc2000, dem_provider, satellite_auto_po as auto
import test_dem_provider as terrain
import test_internal_po as hydrology


class SatelliteAutoPoTests(unittest.TestCase):
    def setUp(self):
        ign = self.ign = terrain.DemProviderTests()
        ign.setUp()
        self.addCleanup(ign.doCleanups)
        self.network = self.enterContext(patch.object(dem_provider, '_open_url', side_effect=ign.serve))
        f = self.fixture = hydrology.InternalPoTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.configure(25, width=2, height=2)
        self.area = SimpleNamespace(wkt=f.wkt, basin_polygon=f.analysis.geometry_wkb,
                                    basin_km2=.0025, polygon=f.box(-10, -10, 12, 12))
        path = f.folder / 'forest.gpkg'
        ds = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
        layer = ds.CreateLayer('forest', f.crs, ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn('CLC_NAC', ogr.OFTString))
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetField('CLC_NAC', '31200')
        feature.SetGeometry(ogr.CreateGeometryFromWkb(self.area.polygon))
        layer.CreateFeature(feature)
        feature = layer = ds = None
        self.sources = SimpleNamespace(hysogs=f.soil, clc_path=path, cnig_archive=False)
        self.progress = []

    def prepare(self, cancelled=lambda: False):
        context = auto.prepare_basin(self.area, self.sources, cancelled=cancelled,
                                     progress=self.progress.append)
        self.addCleanup(context.directory.cleanup)
        return context

    def test_snapshot_prefers_configured_clc_then_discovers_cnig(self):
        from qgis import core
        from caumax_consulta import clc2000_controller, map_services
        configured = str(self.sources.clc_path)
        archive = str(self.fixture.folder / 'CLC2000_GPKG.ZIP')
        with patch.object(core, 'QgsSettings') as settings, patch.object(core, 'QgsProject'), \
                patch.object(map_services, 'soil_reference_path', return_value=self.sources.hysogs), \
                patch.object(clc2000_controller, '_find_cnig_archive', return_value=archive) as find:
            settings.return_value.value.return_value = configured
            sources = auto.snapshot_sources()
            self.assertEqual(sources.hysogs, self.sources.hysogs)
            self.assertEqual(sources.clc_path, configured)
            self.assertFalse(sources.cnig_archive)
            find.assert_not_called()
            settings.return_value.value.return_value = configured + '.missing'
            sources = auto.snapshot_sources()
            self.assertEqual(sources.clc_path, archive)
            self.assertTrue(sources.cnig_archive)

    def test_only_the_basin_is_used_for_initial_and_post_fire_po(self):
        context = self.prepare()
        f = self.fixture
        self.assertEqual(self.progress, sorted(self.progress))
        self.assertEqual(self.progress[-1], 100)
        self.assertTrue(context.dem.is_file())
        ds = gdal.Open(str(context.dem))
        self.assertEqual((ds.RasterXSize, ds.RasterYSize), (4, 4))
        self.assertEqual(ds.GetGeoTransform(), (359975, 25, 0, 4600025, 0, -25))
        ds = None
        self.assertEqual(context.analysis.geometry_wkb, self.area.basin_polygon)
        self.assertAlmostEqual(context.clc.area_km2, self.area.basin_km2)
        self.assertEqual(context.choice, dict(active='hysogs', checked=['hysogs']))
        # Soil C, coniferous forest: 31 mm. Burn the top half (6 mm).
        result = burn_po.evaluate(
            context.analysis, context.dem, context.sources, context.clc, context.choice,
            context.overrides, np.array([[3, 4], [1, -1]], dtype=np.int8),
            dict(width=2, height=2, wkt=f.wkt, gt=f.transform),
            ['2026-07-23', '2026-09-08'], keep_rasters=True)
        self.addCleanup(result['rasters'].close)
        self.assertAlmostEqual(result['baseline']['hysogs']['mean_mm'], 31.)
        self.assertAlmostEqual(result['adjusted']['hysogs']['mean_mm'], 18.5)
        self.assertFalse(result['scenario']['approved'])
        context.directory.cleanup()
        self.assertFalse(context.dem.exists())
        self.assertTrue(result['rasters'].initial.is_file())
        self.assertTrue(result['rasters'].supervised.is_file())

    def test_missing_soil_or_large_grid_stops_before_download(self):
        with patch.object(self.sources, 'hysogs', None), self.assertRaisesRegex(ValueError, 'HYSOGs'):
            self.prepare()
        self.area.basin_polygon = self.fixture.box(0, 0, 4000, 4000)
        self.area.basin_km2 = 10000.
        with self.assertRaisesRegex(ValueError, 'demasiado grande'):
            self.prepare()
        self.network.assert_not_called()

    def test_cancel_after_download_cleans_the_mdt_and_skips_clc(self):
        paths = []
        download = dem_provider.download_dem

        def finish(*args, **kwargs):
            paths.append(download(*args, **kwargs))
            return paths[-1]

        with patch.object(dem_provider, 'download_dem', side_effect=finish), \
                patch.object(clc2000, 'clip_basin') as crop, self.assertRaises(InterruptedError):
            self.prepare(cancelled=lambda: bool(paths))
        crop.assert_not_called()
        self.assertFalse(paths[0].parent.exists())

    def test_unavailable_mdt_keeps_its_diagnostic(self):
        self.network.side_effect = ConnectionError('Sin conexión')
        with self.assertRaisesRegex(ValueError, 'MDT25.*Sin conexión'):
            self.prepare()

    def test_unrelated_local_clc_is_not_used_for_another_basin(self):
        incomplete = SimpleNamespace(features=(), area_km2=.0025, uncovered_km2=.0025)
        with patch.object(clc2000, 'clip_basin', return_value=incomplete) as clip, \
                self.assertRaisesRegex(ValueError, 'CLC2000.*no cubre'):
            self.prepare()
        self.assertEqual([call.kwargs['source_path'] for call in clip.call_args_list],
                         [self.sources.clc_path, None])
        self.assertTrue(all(call.kwargs['refine'] for call in clip.call_args_list))
