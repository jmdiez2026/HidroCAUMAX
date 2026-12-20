"""SIOSE AR cache checks using real OGR unions and local WFS snapshots."""
from collections import OrderedDict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from osgeo import ogr, osr
from caumax_consulta import siose_layers as layers, siose_wfs as wfs
from caumax_consulta.siose_controls import _coverage_status


def rectangle(x0, y0, x1, y1):
    return ogr.CreateGeometryFromWkt(
        f'POLYGON (({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')


def inventory(*polygons, area=100.):
    return ({str(i): (bytes(g.ExportToWkb()), g.GetArea())
             for i, g in enumerate(polygons)}, {}, {}, area)


class CoverageReuseTests(unittest.TestCase):
    def setUp(self):
        cache = patch.object(layers, '_coverage_areas', OrderedDict())
        cache.start()
        self.addCleanup(cache.stop)

    def test_worker_validation_and_label_share_exact_union(self):
        half = rectangle(0, 0, 5, 10)
        pair = inventory(half, half), None
        with patch.object(layers, '_union_area', wraps=layers._union_area) as union:
            self.assertFalse(layers.covers_request(pair, 0))
            self.assertIn('50.0 %', _coverage_status(pair[0]))
            self.assertEqual(layers.coverage_percent(pair[0]), 50.)
            self.assertEqual(union.call_count, 1)
            # Same identifiers, areas and counts. Only the second WKB changes.
            pair[0][0]['1'] = bytes(rectangle(5, 0, 10, 10).ExportToWkb()), 50.
            self.assertTrue(layers.covers_request(pair, 0))
            self.assertIn('100.0 %', _coverage_status(pair[0]))
            self.assertEqual(union.call_count, 2)

    def test_buffer_has_its_own_denominator_and_threshold(self):
        polygon = rectangle(0, 0, 10, 10)
        inside = inventory(polygon)
        self.assertTrue(layers.covers_request((inside, None), 0))
        self.assertFalse(layers.covers_request((inside, inventory(polygon, area=102.)), 500))
        self.assertTrue(layers.covers_request((inside, inventory(polygon, area=101.)), 500))
        self.assertIsNone(layers.coverage_percent(inventory(polygon, area=0.)))

    def test_transient_union_error_is_not_cached(self):
        inv = inventory(rectangle(0, 0, 10, 10))
        with patch.object(layers, '_union_area', side_effect=RuntimeError('GEOS')):
            self.assertIsNone(layers.coverage_percent(inv))
        self.assertEqual(layers.coverage_percent(inv), 100.)
        for index in range(20):
            layers.coverage_percent(inventory(rectangle(index, 0, index+10, 10)))
        self.assertLessEqual(len(layers._coverage_areas), 8)

    def test_larger_extent_checks_its_own_snapshot_before_downloading(self):
        basin = rectangle(345000, 4717000, 345100, 4717100)
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        analysis = SimpleNamespace(geometry_wkb=bytes(basin.ExportToWkb()),
                                   area_m2=basin.GetArea(), crs_wkt=ref.ExportToWkt())
        extent = layers.expanded(analysis, 200)
        footprint = wfs._request_geometry(extent).Buffer(.0001)
        features = {'p': dict(wkb=bytes(footprint.ExportToWkb()).hex(), parts=[[312, 1.]])}
        with TemporaryDirectory() as tmp, patch.object(layers, '_last_pair', None):
            root = Path(tmp)
            old = root / 'previous.json'
            old.write_text(json.dumps(dict(format=wfs.FORMAT, paging_revision=wfs.PAGING_REVISION,
                                            bounds=wfs.bounds_for(analysis), features=features)), encoding='utf-8')
            content = old.read_bytes()
            # Prepare a previously downloaded, complete 200 m snapshot.
            with patch.object(wfs, '_collect_pages', return_value=features), patch.object(
                    wfs, '_enrich', side_effect=lambda a, r, *args: dict(r, auxiliary_revision=1)):
                expected = wfs.fetch(extent, root)
            self.assertTrue(wfs.current_paging_cache(old, analysis=analysis))
            self.assertFalse(wfs.current_paging_cache(old, analysis=extent))
            with patch.object(wfs, 'urlopen', side_effect=AssertionError('unexpected network request')), \
                    patch.object(wfs, 'fetch', wraps=wfs.fetch) as lookup:
                path, pair = layers.wfs_pair(analysis, 200, root, lambda: False, lambda _: None,
                                             previous=old, upgrade=True)
            self.assertEqual(path, expected)
            self.assertTrue(layers.covers_request(pair, 200))
            self.assertFalse(lookup.call_args.kwargs['force_refresh'])
            self.assertEqual(old.read_bytes(), content)

    def test_nonfinite_or_smaller_saved_bounds_fail_the_inventory_check(self):
        actual = (40., -5., 41., -4.)
        self.assertFalse(wfs._contains_bounds((float('nan'), -5., 41., -4.), actual))
        self.assertFalse(wfs._contains_bounds((40., -5., 41., -4.01), actual))
        self.assertTrue(wfs._contains_bounds((40., -5., 41., -4.-1e-8), actual))
