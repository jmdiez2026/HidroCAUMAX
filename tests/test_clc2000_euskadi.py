"""Exercise the EPSG:25830 regional CLC2000 ZIP without a network or user cache."""

import hashlib
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from osgeo import ogr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from caumax_consulta import clc2000_euskadi as source
from caumax_consulta.internal_po_rules import resolve_rule


class EuskadiCLCTests(unittest.TestCase):
    extent = (531000, 4744000, 531100, 4744100)

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = folder / 'cache' / 'euskadi.zip'
        self.enterContext(patch.object(source, '_cache_path', return_value=self.cache))
        # As in the official archive there is no PRJ and two adjacent uses
        # can have the same generic CLC family but a different SNCZI threshold.
        stem = folder / source._STEM
        dataset = ogr.GetDriverByName('ESRI Shapefile').CreateDataSource(str(stem.with_suffix('.shp')))
        layer = dataset.CreateLayer(stem.name, geom_type=ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn('CODE_00', ogr.OFTString))
        for index, code in enumerate(('32311', '32312', '99999', '31120')):
            x = self.extent[0] + index * 50
            geometry = ogr.CreateGeometryFromWkt(
                f'POLYGON (({x} 4744000,{x+50} 4744000,{x+50} 4744100,{x} 4744100,{x} 4744000))')
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetField('CODE_00', code)
            feature.SetGeometry(geometry)
            self.assertEqual(layer.CreateFeature(feature), 0)
        feature = layer = dataset = None
        buf = BytesIO()
        with ZipFile(buf, 'w', compression=ZIP_DEFLATED) as archive:
            for suffix in ('.shp', '.dbf', '.shx'):
                archive.write(stem.with_suffix(suffix), stem.name + suffix)
        self.data = buf.getvalue()
        self.enterContext(patch.object(source, '_SHA256', hashlib.sha256(self.data).hexdigest()))
        self.download = self.enterContext(patch.object(source, 'urlopen', return_value=BytesIO(self.data)))

    def test_reads_five_digit_uses_once_and_retains_source(self):
        result = source.fetch_euskadi_clc(self.extent)
        self.assertEqual(result['crs']['properties']['name'], 'EPSG:25830')
        self.assertIn('Gobierno Vasco', result['source']['attribution'])
        self.assertIn('CC BY 3.0', result['source']['attribution'])
        codes = sorted(f['properties']['clc_code'] for f in result['features'])
        self.assertEqual(codes, ['32311', '32312'])
        self.assertEqual([resolve_rule(code).flat.values[2] for code in codes], [22, 14])
        self.assertEqual(self.cache.read_bytes(), self.data)
        self.assertEqual(source.fetch_euskadi_clc(self.extent), result)
        self.download.assert_called_once()

    def test_outside_region_does_not_download(self):
        self.assertIsNone(source.fetch_euskadi_clc((357000, 4600000, 362000, 4604000)))
        self.download.assert_not_called()

    def test_partial_extent_keeps_real_polygons_but_excludes_no_data(self):
        result = source.fetch_euskadi_clc((531055, 4700000, 531145, 4744100))
        self.assertEqual([f['properties']['clc_code'] for f in result['features']], ['32312'])
        self.assertIsNone(source.fetch_euskadi_clc((531110, 4744001, 531140, 4744099)))
        self.assertIsNone(source.fetch_euskadi_clc((540000, 4744000, 540100, 4744100)))

    def test_replaces_bad_cache_only_after_successful_validation(self):
        self.cache.parent.mkdir()
        self.cache.write_bytes(b'old')
        self.download.return_value = BytesIO(self.data[:-8])
        self.assertIsNone(source.fetch_euskadi_clc(self.extent))
        self.assertEqual(self.cache.read_bytes(), b'old')
        self.download.return_value = BytesIO(self.data)
        self.assertTrue(source.fetch_euskadi_clc(self.extent))
        self.assertEqual(self.cache.read_bytes(), self.data)

    def test_unavailable_network_or_oversized_download_falls_back(self):
        with patch.object(source, '_MAX_BYTES', 16):
            self.assertIsNone(source.fetch_euskadi_clc(self.extent))
        self.download.side_effect = TimeoutError()
        self.assertIsNone(source.fetch_euskadi_clc(self.extent))
        self.assertFalse(self.cache.exists())

    def test_no_writable_cache_still_serves_current_request(self):
        self.cache.parent.write_bytes(b'not a directory')
        self.assertTrue(source.fetch_euskadi_clc(self.extent))

    def test_cancel_during_download_or_processing(self):
        with self.assertRaises(InterruptedError):
            source.fetch_euskadi_clc(self.extent, lambda: self.download.called)
        self.assertFalse(self.cache.exists())
        self.download.return_value = BytesIO(self.data)
        with self.assertRaises(InterruptedError):
            source.fetch_euskadi_clc(self.extent, self.cache.exists)
