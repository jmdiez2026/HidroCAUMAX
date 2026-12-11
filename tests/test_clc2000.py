"""Verify exact polygon areas, the display buffer and local CLC2000 input."""

from http.client import RemoteDisconnected
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from osgeo import gdal, ogr, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from caumax_consulta.clc2000 import CLC_NAMES, CLCFeature, clip_basin, clipped_edition, summarize_clip
from caumax_consulta import clc2000_source as source


def rectangle(left, bottom, right, top):
    return ogr.CreateGeometryFromWkt(
        f'POLYGON (({left} {bottom}, {right} {bottom}, {right} {top}, '
        f'{left} {top}, {left} {bottom}))')


def reference(epsg):
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(epsg)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


class CLC2000ServiceTests(unittest.TestCase):
    bounds = (500000, 4700000, 501000, 4701000)

    def test_failed_service_and_partial_download_try_next_inventory(self):
        requests = []
        geometry = json.loads(rectangle(*self.bounds).ExportToJson())

        def response(request, **_kwargs):
            url = urlsplit(request.full_url)
            parameters = parse_qs(url.query)
            requests.append((url.netloc, parameters))
            if url.netloc == 'serviciosgis2.ign.es':
                raise RemoteDisconnected('connection closed')
            if parameters.get('returnIdsOnly'):
                data = {'objectIdFieldName': 'OBJECTID', 'objectIds': [8, 3]}
            else:
                ids = [int(value) for value in parameters['objectIds'][0].split(',')]
                if url.netloc.startswith('image.') and ids == [8]:
                    ids = []
                data = {'type': 'FeatureCollection', 'features': [
                    {'type': 'Feature', 'geometry': geometry,
                     'properties': {'OBJECTID': oid, 'CODE_00': 211 if oid == 3 else '312'}}
                    for oid in ids]}
            return BytesIO(json.dumps(data).encode())

        with patch.object(source, 'urlopen', side_effect=response), patch.object(source, '_PAGE_SIZE', 1):
            result = source.fetch_clc2000(self.bounds)
        self.assertEqual(result['source']['name'], 'EEA Land')
        self.assertEqual([feature['properties']['clc_code'] for feature in result['features']], ['211', '312'])
        self.assertEqual(result['crs']['properties']['name'], 'EPSG:25830')
        self.assertEqual(len(requests), 7)
        for _host, parameters in requests:
            if not parameters.get('returnIdsOnly'):
                self.assertEqual(parameters['outFields'], ['OBJECTID,code_00'])
                self.assertEqual(parameters['outSR'], ['25830'])

    def test_all_failures_remain_distinct_from_no_coverage_and_cancel_stops(self):
        with patch.object(source, 'urlopen', side_effect=RemoteDisconnected('connection closed')) as access:
            with self.assertRaisesRegex(RuntimeError, 'IGN .*EEA Corine .*EEA Land'):
                source.fetch_clc2000(self.bounds)
            self.assertEqual(access.call_count, 3)
            with self.assertRaises(InterruptedError):
                source.fetch_clc2000(self.bounds, cancelled=lambda: True)
            self.assertEqual(access.call_count, 3)


class CLC2000Tests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix='hidrocaumax-clc-')
        self.addCleanup(scratch.cleanup)
        self.source = Path(scratch.name) / 'clc2000.gpkg'
        self.crs = reference(25830)
        self.wkt = self.crs.ExportToWkt()
        self.basin = rectangle(500000, 4700000, 501000, 4701000)
        self.wkb = bytes(self.basin.ExportToWkb())

    def create_data(self, polygons, source_crs=None):
        dataset = ogr.GetDriverByName('GPKG').CreateDataSource(str(self.source))
        styles = dataset.CreateLayer('layer_styles', geom_type=ogr.wkbNone)
        styles.CreateField(ogr.FieldDefn('description', ogr.OFTString))
        layer = dataset.CreateLayer('CLC2000', source_crs or self.crs, ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn('CODE_00', ogr.OFTString))
        layer.CreateField(ogr.FieldDefn('DESCRIPTION', ogr.OFTString))
        for geometry, code, name in polygons:
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetGeometry(geometry)
            feature.SetField('CODE_00', code)
            feature.SetField('DESCRIPTION', name)
            self.assertEqual(layer.CreateFeature(feature), ogr.OGRERR_NONE)
        dataset = None

    def test_exact_area_and_percentages_ignore_display_buffer(self):
        self.create_data([
            (rectangle(499950, 4699800, 500200, 4701200), '211', 'Secano'),
            (rectangle(500200, 4700000, 500950, 4701000), '311', 'Bosque'),
            (rectangle(501010, 4700000, 501200, 4701000), '112', 'Urbano discontinuo'),
        ])
        crop = clip_basin(self.wkb, self.wkt, buffer_m=500, source_path=self.source,
                         source_layer='CLC2000')
        self.assertAlmostEqual(crop.area_km2, 1)
        self.assertAlmostEqual(crop.uncovered_km2, .05)
        self.assertEqual([(row.code, row.name, row.percent) for row in crop.rows],
                         [('211', 'Secano', 20), ('311', 'Bosque', 75), ('', 'Sin datos', 5)])
        self.assertEqual({feature.code for feature in crop.features}, {'211', '311'})
        self.assertEqual({feature.code for feature in crop.buffered_features}, {'211', '112'})
        self.assertAlmostEqual(sum(ogr.CreateGeometryFromWkb(feature.geometry_wkb).GetArea()
                                   for feature in crop.features), 950000)
        for feature in crop.buffered_features:
            geometry = ogr.CreateGeometryFromWkb(feature.geometry_wkb)
            self.assertAlmostEqual(geometry.Intersection(self.basin).GetArea(), 0)
        self.assertEqual(summarize_clip(crop.features, self.wkb, self.wkt).rows, crop.rows)

    def test_extracts_polygons_from_cnig_style_zip_and_ignores_style_table(self):
        self.create_data([(self.basin, '211', '')])
        archive = self.source.with_suffix('.ZIP')
        with ZipFile(archive, 'w') as package:
            package.write(self.source, 'geo/CLC2000_ES.gpkg')
            package.writestr('metadata.txt', 'CLC2000')
        crop = clip_basin(self.wkb, self.wkt, source_path=archive)
        self.assertEqual([(row.code, row.percent) for row in crop.rows], [('211', 100)])

    def test_reads_layers_from_gdal_dataset_without_iteration_support(self):
        self.create_data([(self.basin, '211', '')])
        open_dataset = gdal.OpenEx

        def non_iterable_dataset(*args, **kwargs):
            dataset = open_dataset(*args, **kwargs)
            return SimpleNamespace(GetLayerCount=dataset.GetLayerCount, GetLayer=dataset.GetLayer)

        with patch('caumax_consulta.clc2000.gdal.OpenEx', side_effect=non_iterable_dataset):
            crop = clip_basin(self.wkb, self.wkt, source_path=self.source)
        self.assertEqual([(row.code, row.percent) for row in crop.rows], [('211', 100)])
        self.assertAlmostEqual(crop.uncovered_km2, 0)

    def test_reads_shapefile_field_truncated_to_ten_characters(self):
        path = self.source.with_suffix('.shp')
        dataset = ogr.GetDriverByName('ESRI Shapefile').CreateDataSource(str(path))
        layer = dataset.CreateLayer('clc2000', self.crs, ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn('CORINE_COD', ogr.OFTInteger))
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(self.basin)
        feature.SetField('CORINE_COD', 311)
        self.assertEqual(layer.CreateFeature(feature), ogr.OGRERR_NONE)
        dataset = None
        crop = clip_basin(self.wkb, self.wkt, source_path=path)
        self.assertEqual([(row.code, row.percent) for row in crop.rows], [('311', 100)])

    def test_transforms_remote_search_bounds_and_preserves_basin_crs(self):
        wgs = reference(4258)
        transform = osr.CoordinateTransformation(self.crs, wgs)
        surrounding = rectangle(499000, 4699000, 502000, 4702000)
        self.assertEqual(surrounding.Transform(transform), ogr.OGRERR_NONE)
        self.create_data([(surrounding, '211', '')], source_crs=wgs)
        crop = clip_basin(self.wkb, self.wkt, source_path=self.source)
        self.assertEqual(crop.rows[0].name, CLC_NAMES['211'])
        self.assertAlmostEqual(crop.rows[0].percent, 100)
        self.assertAlmostEqual(crop.uncovered_km2, 0)
        result_crs = osr.SpatialReference()
        result_crs.ImportFromWkt(crop.crs_wkt)
        result_crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.assertTrue(self.crs.IsSame(result_crs))
        self.assertFalse(crop.buffered_features)
        self.assertEqual(ogr.CreateGeometryFromWkb(crop.features[0].geometry_wkb).GetEnvelope(),
                         self.basin.GetEnvelope())

    def test_remote_geojson_is_clipped_and_can_report_missing_coverage(self):
        polygon = rectangle(499000, 4699000, 500500, 4702000)
        data = {'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'geometry': json.loads(polygon.ExportToJson()),
             'properties': {'clc_code': '211', 'land_use': 'Tierras de secano'}},
        ]}
        requests = []

        def fetch(bounds, *, cancelled):
            requests.append(bounds)
            return data

        with patch.dict(sys.modules, {'caumax_consulta.clc2000_source': SimpleNamespace(fetch_clc2000=fetch)}):
            crop = clip_basin(self.wkb, self.wkt)
            data['features'].clear()
            empty = clip_basin(self.wkb, self.wkt)
        self.assertEqual(requests[0], (500000, 4700000, 501000, 4701000))
        self.assertEqual([(row.name, row.percent) for row in crop.rows],
                         [('Tierras de secano', 50), ('Sin datos', 50)])
        self.assertFalse(empty.features)
        self.assertEqual([(row.name, row.percent) for row in empty.rows], [('Sin datos', 100)])

    def test_historical_wms_fallback_uses_vector_geometry_and_excludes_buffer_from_table(self):
        to_wgs84 = osr.CoordinateTransformation(self.crs, reference(4326))
        features = []
        for code, bounds in (('211', (499800, 4699800, 500250, 4701200)),
                             ('311', (500250, 4699800, 501200, 4701200))):
            polygon = rectangle(*bounds)
            self.assertEqual(polygon.Transform(to_wgs84), 0)
            features.append({'type': 'Feature', 'geometry': json.loads(polygon.ExportToJson()),
                             'properties': {'clc_code': code, 'land_use': CLC_NAMES[code]}})
        document = {'type': 'FeatureCollection', 'features': features,
                    'source': {'name': 'IGN · WMS histórico', 'url': 'https://servicios.idee.es/',
                               'attribution': 'IGN / Copernicus'}}
        with patch.object(source, 'fetch_clc2000', side_effect=RuntimeError('Servicios vectoriales caídos')), \
                patch('caumax_consulta.clc2000_wms_vectors.fetch_historical_wms_vectors',
                      return_value=document) as fallback:
            crop = clip_basin(self.wkb, self.wkt, buffer_m=100)
        fallback.assert_called_once()
        self.assertEqual(fallback.call_args.args[0], (499900, 4699900, 501100, 4701100))
        self.assertEqual(crop.source_name, 'IGN · WMS histórico')
        self.assertEqual([row.code for row in crop.rows], ['211', '311'])
        self.assertAlmostEqual(crop.rows[0].area_km2, .25, places=5)
        self.assertAlmostEqual(crop.rows[1].percent, 75, places=3)
        self.assertTrue(crop.buffered_features)
        self.assertAlmostEqual(crop.uncovered_km2, 0, places=6)

    def test_cancelled_vector_consultation_does_not_start_wms_fallback(self):
        with patch.object(source, 'fetch_clc2000', side_effect=InterruptedError), \
                patch('caumax_consulta.clc2000_wms_vectors.fetch_historical_wms_vectors') as fallback:
            with self.assertRaises(InterruptedError):
                clip_basin(self.wkb, self.wkt)
        fallback.assert_not_called()

    def test_duplicates_are_counted_once_and_conflicting_edits_are_reported(self):
        half = rectangle(500000, 4700000, 500500, 4701000)
        feature_one = CLCFeature('211', 'Secano', bytes(half.ExportToWkb()))
        feature_two = CLCFeature('311', 'Bosque', bytes(half.ExportToWkb()))
        summary = summarize_clip([feature_one, feature_one], self.wkb, self.wkt)
        self.assertAlmostEqual(summary.rows[0].percent, 50)
        with self.assertRaisesRegex(ValueError, 'solapados'):
            summarize_clip([feature_one, feature_two], self.wkb, self.wkt)

    def test_edit_export_is_clipped_to_original_boundary(self):
        new_geometry = rectangle(499000, 4699000, 500750, 4702000)
        updated = CLCFeature('311', 'Bosque', bytes(new_geometry.ExportToWkb()))
        edition = clipped_edition((updated,), self.wkb, self.wkt)
        self.assertEqual([(row.code, row.percent) for row in edition.rows], [('311', 75), ('', 25)])
        output = ogr.CreateGeometryFromWkb(edition.features[0].geometry_wkb)
        self.assertEqual(output.GetEnvelope(), (500000, 500750, 4700000, 4701000))
        self.assertFalse(edition.buffered_features)

    def test_cancelled_before_fetch(self):
        with self.assertRaises(InterruptedError):
            clip_basin(self.wkb, self.wkt, cancelled=lambda: True)


if __name__ == '__main__':
    unittest.main()
