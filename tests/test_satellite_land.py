"""The satellite context can be calculated offline from a worker thread."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import satellite_land as land
from caumax_consulta.clc2000 import CLCFeature, clipped_edition
from caumax_consulta.satellite_area import StudyArea


def _box(x1, x2):
    return ogr.CreateGeometryFromWkt(
        f'POLYGON (({x1} 4700000,{x2} 4700000,{x2} 4701000,{x1} 4701000,{x1} 4700000))')


class SatelliteLandTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.ref = osr.SpatialReference()
        self.ref.ImportFromEPSG(25830)
        self.wkt = self.ref.ExportToWkt()
        basin = _box(500000, 501000)
        study = basin.Buffer(1000)
        self.area = StudyArea('study', bytes(study.ExportToWkb()), self.wkt, (), (),
                              1000, 1., study.GetArea() / 1e6, bytes(basin.ExportToWkb()))
        self.soil = self.folder / 'hysogs.tif'
        self.settings = {}
        self._patch(land, 'HYSOGS_SERVICE', SimpleNamespace(path=self.soil))
        self._patch(land, '_find_cnig_archive', lambda: None)
        self._patch(land, 'results_directory', lambda name: self.folder / name)
        self._patch(land, 'QgsSettings', lambda: SimpleNamespace(
            value=lambda name, default, **kwargs: self.settings.get(name, default)))
        from caumax_consulta import clc2000_source
        self._patch(clc2000_source, 'fetch_clc2000', self.fail)

    def _patch(self, obj, key, value):
        change = patch.object(obj, key, value)
        change.start()
        self.addCleanup(change.stop)

    def _raster(self, codes):
        ds = gdal.GetDriverByName('GTiff').Create(str(self.soil), 4, 4, 1, gdal.GDT_Byte)
        ds.SetProjection(self.wkt)
        ds.SetGeoTransform((500000, 250, 0, 4701000, 0, -250))
        ds.GetRasterBand(1).SetNoDataValue(255)
        ds.GetRasterBand(1).WriteArray(np.tile(codes, (4, 1)))
        ds = None

    def _clc(self, name, split=500250, end=501000):
        path = self.folder / 'CLC2000Recortes' / name
        path.parent.mkdir(exist_ok=True)
        ds = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
        layer = ds.CreateLayer('CLC2000', self.ref, ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn('CODIGO_CLC', ogr.OFTString))
        for code, shape in (('211', _box(500000, split)), ('312', _box(split, end))):
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetGeometry(shape)
            feature.SetField('CODIGO_CLC', code)
            self.assertEqual(layer.CreateFeature(feature), ogr.OGRERR_NONE)
        layer = ds = None
        return path

    def test_worker_clips_both_sources_to_basin_not_display_buffer(self):
        self._raster([2, 3, 3, 3])
        self._clc('CLC2000_basin_test.gpkg')
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(land.land_context, self.area).result(timeout=15)
        self.assertEqual(result, dict(cover='Bosques de coníferas', cover_pct=75.,
                                      soil='C', soil_pct=75.))

    def test_saved_local_inventory_and_dual_soil(self):
        self._raster([11, 11, 11, 4])
        self.settings[land._LOCAL_SOURCE_SETTING] = str(self._clc('local.gpkg', split=500640))
        self.assertEqual(land.land_context(self.area), dict(cover='Tierras de labor en secano',
            cover_pct=64., soil='A/D', soil_pct=75.))

    def test_absent_or_remote_sources_never_trigger_a_network_lookup(self):
        self.settings[land._LOCAL_SOURCE_SETTING] = 'https://example.invalid/inventory.gpkg'
        self.settings[land._HYSOGS_SETTING] = '/vsicurl/https://example.invalid/hysogs.tif'
        self._clc('CLC2000_buffer_test.gpkg')
        with patch.object(land, 'clip_basin', side_effect=AssertionError), \
                patch.object(land, 'summarize_hysogs', side_effect=AssertionError):
            self.assertEqual(land.land_context(self.area), {})

    def test_partial_sources_and_ties_do_not_imply_a_dominant_class(self):
        self._clc('CLC2000_basin_partial.gpkg', end=500750)
        self._clc('CLC2000_basin_equal.gpkg', split=500500)
        self._raster([3, 3, 3, 255])
        self.assertEqual(land.land_context(self.area), {})
        self._raster([3, 3, 2, 2])
        self.assertEqual(land.land_context(self.area), {})

    def test_frozen_inventory_is_used_only_on_its_own_footprint(self):
        feature = CLCFeature('312', '', self.area.basin_polygon)
        clc = clipped_edition((feature,), self.area.basin_polygon, self.wkt)
        self.assertEqual(land.land_context(self.area, clc=clc),
                         dict(cover='Bosques de coníferas', cover_pct=100.))
        other = replace(self.area, basin_polygon=bytes(_box(502000, 503000).ExportToWkb()))
        self.assertEqual(land.land_context(other, clc=clc), {})

    def test_cancellation_not_swallowed_and_missing_cover_does_not_hide_soil(self):
        self._raster([2, 3, 3, 3])
        self.assertEqual(land.land_context(self.area), dict(soil='C', soil_pct=75.))
        with self.assertRaises(InterruptedError):
            land.land_context(self.area, cancelled=lambda: True)
        with patch.object(land, 'summarize_hysogs', side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                land.land_context(self.area)
