"""Offline tests of ICV polygon coverage and the SNCZI Po calculation."""

from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from osgeo import ogr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

import test_internal_po as raster_fixtures
from caumax_consulta import clc2000_source as source, clc2000_wms_vectors
from caumax_consulta.clc2000 import clip_basin
from caumax_consulta.internal_po_rules import options_for, resolve_rule


class CLC2000DetailTests(unittest.TestCase):
    def setUp(self):
        case = self.case = raster_fixtures.InternalPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.origin = (700100, 4400100)
        case.configure(5)
        self.wfs = self.enterContext(patch.object(source, 'urlopen', return_value=BytesIO()))
        self.ign = self.enterContext(patch.object(source, 'fetch_clc2000'))
        self.enterContext(patch.object(clc2000_wms_vectors, 'fetch_historical_wms_vectors',
                                       side_effect=AssertionError('Unexpected WMS fallback')))

    def feature(self, bounds, **properties):
        geometry = ogr.CreateGeometryFromWkb(self.case.box(*bounds))
        return dict(type='Feature', geometry=json.loads(geometry.ExportToJson()), properties=properties)

    def inventory(self, margin=0):
        left, right = -margin, 6 + margin
        features = [
            self.feature((left, left, 3, right), code00_3='323', code00_5='32311'),
            self.feature((3, left, right, right), code00_3='323', code00_5='32312'),
        ]
        return dict(type='FeatureCollection', features=features, numberMatched=len(features),
                    crs=dict(type='name', properties=dict(name='urn:ogc:def:crs:EPSG::25830')))

    def reply(self, document):
        self.wfs.return_value = BytesIO(json.dumps(document).encode())

    def crop(self, **kwargs):
        self.ign.return_value = dict(type='FeatureCollection', source=dict(name='IGN'),
                                     features=[self.feature((-2, -2, 8, 8), clc_code='312')])
        return clip_basin(self.case.analysis.geometry_wkb, self.case.wkt, **kwargs)

    def assert_fallback(self, buffer_m=0):
        result = self.crop(buffer_m=buffer_m)
        self.ign.assert_called_once()
        self.assertEqual(result.source_name, 'IGN')
        self.assertEqual([(r.code, r.percent) for r in result.rows], [('312', 100.)])
        if buffer_m:
            self.assertEqual({f.code for f in result.buffered_features}, {'312'})

    def test_complete_detail_keeps_subtypes_and_computes_two_thresholds(self):
        self.reply(self.inventory(margin=2))
        crop = self.case.uses = self.crop(buffer_m=5)
        self.ign.assert_not_called()
        self.wfs.assert_called_once()
        query = parse_qs(urlsplit(self.wfs.call_args.args[0].full_url).query)
        self.assertEqual(query['request'], ['GetFeature'])
        self.assertEqual(query['typename'], ['clc2000'])
        self.assertEqual(query['bbox'], ['700000,4400000,701000,4401000,EPSG:25830'])
        self.assertEqual((crop.source_name, crop.source_url, crop.attribution),
                         (source.ICV_NAME, source.ICV_DATASET_URL, source.ICV_ATTRIBUTION))
        self.assertEqual([(r.code, r.percent) for r in crop.rows], [('323', 100.)])
        for features in (crop.features, crop.buffered_features):
            self.assertEqual({f.national_code for f in features}, {'32311', '32312'})
        po = self.case.compute()
        self.assertEqual([(r['group'], r['code'], r['po'], r['percent']) for r in po['rows']],
                         [('C', '32311', 22, 50.), ('C', '32312', 14, 50.)])
        self.assertAlmostEqual(po['stats']['mean_mm'], 18.)

    def test_outside_region_skips_wfs(self):
        self.case.origin = (360000, 4600000)
        self.case.configure(5)
        self.assert_fallback()
        self.wfs.assert_not_called()

    def test_invalid_or_incomplete_wfs_results_are_discarded(self):
        for reason in ('truncated', 'missing feature', 'missing subtype', 'wrong class', 'wrong CRS'):
            with self.subTest(reason=reason):
                self.ign.reset_mock()
                document = self.inventory()
                if reason == 'missing feature':
                    document['numberMatched'] += 1
                elif reason == 'missing subtype':
                    del document['features'][0]['properties']['code00_5']
                elif reason == 'wrong class':
                    document['features'][0]['properties']['code00_3'] = '324'
                elif reason == 'wrong CRS':
                    document['crs']['properties']['name'] = 'urn:ogc:def:crs:EPSG::4326'
                self.reply(document)
                if reason == 'truncated':
                    self.wfs.return_value.truncate(70)
                self.assert_fallback()

    def test_network_failure_tries_national_inventory(self):
        self.wfs.side_effect = TimeoutError()
        self.assert_fallback()
        self.wfs.assert_called_once()

    def test_partial_basin_coverage_rejects_complete_wfs_response(self):
        document = self.inventory()
        document['features'].pop()
        document['numberMatched'] = 1
        self.reply(document)
        self.assert_fallback()

    def test_complete_basin_but_partial_buffer_also_requires_fallback(self):
        self.reply(self.inventory(margin=1))
        self.assert_fallback(buffer_m=10)

    def test_cancellation_during_download_does_not_contact_ign(self):
        self.reply(self.inventory())
        with self.assertRaises(InterruptedError):
            self.crop(cancelled=lambda: self.wfs.called)
        self.wfs.assert_called_once()
        self.ign.assert_not_called()

    def test_explicit_local_source_skips_online_inventories(self):
        path = self.case.folder / 'local.geojson'
        path.write_text(json.dumps(self.inventory()), encoding='utf-8')
        result = self.crop(source_path=path)
        self.assertEqual({f.national_code for f in result.features}, {'32311', '32312'})
        self.wfs.assert_not_called()
        self.ign.assert_not_called()

    def test_intermediate_pasture_class_reports_assumption_until_explicit_choice(self):
        options = options_for('32120')
        self.assertEqual([o.code for o in options], ['32122', '32121'])
        default = resolve_rule('32120')
        self.assertEqual(default.code, '32122')
        self.assertIn('Se supone', default.note)
        self.assertIn('32120', default.note)
        for option in options:
            selected = resolve_rule('32120', {'32120': option.key})
            self.assertEqual(selected, option)
            self.assertFalse(selected.note)
