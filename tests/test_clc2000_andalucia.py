"""Verify the REDIAM polygon provider with a self-contained GeoPackage."""

import hashlib
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from osgeo import ogr, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import clc2000_andalucia as source
from caumax_consulta.internal_po_rules import resolve_rule


class AndaluciaCLCTests(unittest.TestCase):
    extent = (420000, 4170000, 420499, 4170100)

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / 'source.gpkg'
        self.cache = folder / 'cache' / path.name
        self.enterContext(patch.object(source, '_cache_path', return_value=self.cache))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(3042)
        crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        dataset = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
        dataset.CreateLayer('CLC_90', crs, ogr.wkbPolygon)
        dataset.CreateLayer('CLC_change_90_00', crs, ogr.wkbMultiPolygon)
        layer = dataset.CreateLayer('CLC_00', crs, ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn('code_00_5', ogr.OFTString))
        for i, code in enumerate(['32311', '32312', '41100', '51120', '51220', '11100']):
            x = self.extent[0] + i * 100
            geometry = ogr.CreateGeometryFromWkt(
                f'POLYGON (({x} 4170000,{x+100} 4170000,{x+100} 4170100,{x} 4170100,{x} 4170000))')
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetField('code_00_5', code)
            feature.SetGeometry(geometry)
            self.assertEqual(layer.CreateFeature(feature), 0)
        feature = layer = dataset = None
        self.data = path.read_bytes()
        self.enterContext(patch.object(source, '_SHA256', hashlib.sha256(self.data).hexdigest()))
        self.enterContext(patch.object(source, '_SIZE', len(self.data)))
        self.download = self.enterContext(patch.object(source, 'urlopen', return_value=BytesIO(self.data)))

    def test_selects_2000_polygons_in_correct_axis_order_and_keeps_wetlands_and_water(self):
        result = source.fetch_andalucia_clc(self.extent)
        codes = sorted(f['properties']['clc_code'] for f in result['features'])
        self.assertEqual(codes, ['32311', '32312', '41100', '51120', '51220'])
        self.assertEqual([resolve_rule(code).flat.values[2] for code in codes], [22, 14, 2, 0, 0])
        self.assertEqual(result['crs']['properties']['name'], 'EPSG:25830')
        self.assertIn('REDIAM', result['source']['attribution'])
        self.assertEqual(self.cache.read_bytes(), self.data)
        # A partial box still returns the intersecting part to the caller.
        partial = source.fetch_andalucia_clc((419000, 4170000, 420050, 4170100))
        self.assertEqual([f['properties']['clc_code'] for f in partial['features']], ['32311'])
        self.download.assert_called_once()

    def test_outside_andalucia_never_downloads(self):
        self.assertIsNone(source.fetch_andalucia_clc((350000, 4610000, 356000, 4620000)))
        # All three boxes are within the layer envelope but outside its footprint.
        self.assertIsNone(source.fetch_andalucia_clc((110000, 4280000, 120000, 4288000)))
        self.assertIsNone(source.fetch_andalucia_clc((390000, 4261000, 392000, 4264000)))
        self.assertIsNone(source.fetch_andalucia_clc((600000, 4200000, 610000, 4205000)))
        self.download.assert_not_called()
        self.assertTrue(source._intersects((519000, 4261000, 522000, 4264000)))
        self.assertTrue(source._intersects((498000, 3975000, 502000, 3977000)))

    def test_incomplete_or_wrong_download_does_not_replace_cache(self):
        for payload in (self.data[:-1], self.data + b'x', b'x' + self.data[1:]):
            self.download.return_value = BytesIO(payload)
            self.assertIsNone(source.fetch_andalucia_clc(self.extent))
            self.assertEqual(list(self.cache.parent.iterdir()), [])
        self.cache.write_bytes(b'old')
        self.download.side_effect = OSError('offline')
        self.assertIsNone(source.fetch_andalucia_clc(self.extent))
        self.assertEqual(self.cache.read_bytes(), b'old')

    def test_cancel_during_download_or_read(self):
        with self.assertRaises(InterruptedError):
            source.fetch_andalucia_clc(self.extent, lambda: self.download.called)
        self.assertEqual(list(self.cache.parent.iterdir()), [])
        self.download.return_value = BytesIO(self.data)
        with self.assertRaises(InterruptedError):
            source.fetch_andalucia_clc(self.extent, self.cache.exists)
