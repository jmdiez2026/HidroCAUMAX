"""Automatic Po corrections in the manual rational dialog."""
import math
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from osgeo import gdal, ogr, osr
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.core import QgsApplication, QgsPointXY

from caumax_consulta.rational_manual_correctors import query_correctors


class ManualCorrectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()
        cls.path = f'/vsimem/regions-{uuid4().hex}.gpkg'
        cls.addClassCleanup(gdal.Unlink, cls.path)
        ds = ogr.GetDriverByName('GPKG').CreateDataSource(cls.path)
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(25830)
        layer = ds.CreateLayer('zones', srs, ogr.wkbPolygon)
        fields = ('region', 'betamedio', 'cp0t25', 'cp0t100')
        for field in fields:
            layer.CreateField(ogr.FieldDefn(field, ogr.OFTReal))
        for i, row in enumerate(((23, .70, 1.15, 1.44), (72, 2.1, 1, 1),
                                 (43, 0, 0, 0), (12, .95, 1.14, None))):
            x = 350000 + 1000 * i
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetGeometry(ogr.CreateGeometryFromWkt(
                f'POLYGON (({x} 4678000, {x+1000} 4678000, {x+1000} 4679000, '
                f'{x} 4679000, {x} 4678000))'))
            for name, value in zip(fields, row):
                if value is not None:
                    feature.SetField(name, value)
            layer.CreateFeature(feature)
        feature = layer = ds = None

    def setUp(self):
        def path(key):
            self.assertEqual(key, 'ZONES')  # Never request the basin, DEM or drainage network.
            return self.path

        source = SimpleNamespace(ZONES='ZONES', ZONE_NAME_FIELD='region', ZONE_BETA='betamedio',
                                 CP0T25='cp0t25', CP0T100='cp0t100', getLayerPath=path)
        modules = patch.dict(sys.modules, {'caumax.layers': source})
        modules.start()
        self.addCleanup(modules.stop)

    def test_exact_centre_near_region_boundary_and_standard_period(self):
        values, notes, errors = query_correctors(QgsPointXY(350999, 4678500), 100)
        self.assertEqual(errors, {})
        self.assertEqual(values, {'beta': .70, 'ft': 1.44})
        self.assertIn('región 23', notes['beta'])
        self.assertNotIn('ln(T)', notes['ft'])
        values, _, errors = query_correctors(QgsPointXY(351001, 4678500), 25)
        self.assertEqual(errors, {})
        self.assertEqual(values, {'beta': 2.1, 'ft': 1})

    def test_intermediate_period_uses_log_weights_and_requested_fields_only(self):
        values, notes, errors = query_correctors(QgsPointXY(350100, 4678500), '30,5', keys=('ft',))
        self.assertEqual(errors, {})
        self.assertEqual(set(values), {'ft'})
        self.assertAlmostEqual(values['ft'], 1.15 + .29 * math.log(30.5 / 25) / math.log(100 / 25))
        self.assertIn('ln(T)', notes['ft'])
        self.assertEqual(query_correctors(None, None, keys=()), ({}, {}, {}))

    def test_invalid_period_or_limited_region_never_fills_ft(self):
        for period in ('-', 1, 501, 25.1):
            values, _, errors = query_correctors(QgsPointXY(351001, 4678500), period)
            self.assertEqual(values, {'beta': 2.1})
            self.assertEqual(set(errors), {'ft'})

    def test_missing_coverage_zero_or_null_recommendations(self):
        for x in (349999, 352001):
            values, notes, errors = query_correctors(QgsPointXY(x, 4678500), 100)
            self.assertEqual((values, notes), ({}, {}))
            self.assertEqual(set(errors), {'beta', 'ft'})
        values, _, errors = query_correctors(QgsPointXY(353100, 4678500), 50)
        self.assertEqual(values, {'beta': .95})
        self.assertEqual(set(errors), {'ft'})


if __name__ == '__main__':
    unittest.main()
