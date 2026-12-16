"""Offline GIS checks for the CLC2000 mosaic and auxiliary SIOSE overlay."""

from dataclasses import replace
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from osgeo import ogr, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import clc2000_refinement as refine
from caumax_consulta.clc2000 import CLCFeature, _crop_from_records, _not_cancelled


def _rect(left, right, bottom=0, top=100):
    # Cross the kilometre tile boundary to check candidate deduplication.
    x, x2 = 419950 + left, 419950 + right
    y, y2 = 4170000 + bottom, 4170000 + top
    return ogr.CreateGeometryFromWkt(
        f'POLYGON (({x} {y},{x2} {y},{x2} {y2},{x} {y2},{x} {y}))')


def _feature(code, shape, inferred=''):
    return CLCFeature(code[:3], code, bytes(shape.ExportToWkb()),
                      code if len(code) == 5 else '', inferred)


def _row(oid, code, shape):
    return dict(type='Feature', properties=dict(OBJECTID=oid, CODE=code),
                geometry=json.loads(shape.ExportToJson()) if shape else None)


def _page(*rows, **options):
    return dict(type='FeatureCollection', features=list(rows),
                crs=dict(properties=dict(name='EPSG:25830')), **options)


class CLCRefinementTests(unittest.TestCase):
    bounds = (419950.4, 4170000.2, 420049.8, 4170099.1)

    def setUp(self):
        self.crs = osr.SpatialReference()
        self.crs.ImportFromEPSG(25830)
        self.crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.basin = _rect(0, 100)
        self.fringe = _rect(100, 120)
        self.base = self.crop(('222', _rect(0, 120)))
        self.query = self.enterContext(patch.object(refine, '_query'))

    def crop(self, *parts):
        records = [(code[:3], code, geom, code if len(code) == 5 else '', '')
                   for code, geom in parts]
        return _crop_from_records(records, self.crs, self.basin, self.fringe, _not_cancelled)

    def assert_partition(self, features, expected):
        """Check both total area and footprint so gaps cannot cancel overlaps."""
        shapes = [ogr.CreateGeometryFromWkb(f.geometry_wkb) for f in features]
        self.assertAlmostEqual(sum(g.GetArea() for g in shapes), expected.GetArea())
        union = ogr.Geometry(ogr.wkbMultiPolygon)
        for geom in shapes:
            self.assertTrue(geom.IsValid())
            for part in geom if geom.GetGeometryName() == 'MULTIPOLYGON' else (geom,):
                union.AddGeometry(part)
        self.assertTrue(union.UnionCascaded().SymDifference(expected).IsEmpty())
        return {f.po_code: geom.GetArea() for f, geom in zip(features, shapes)}

    def test_242_classifies_the_whole_polygon_by_intersected_area(self):
        item = _feature('242', self.basin)
        # A long irrigated field touches only a narrow strip at the eastern edge.
        records = [('CHLsc', _rect(-80, 55)), ('LOLsc', _rect(55, 95)),
                   ('CHLrr', _rect(95, 800))]
        self.assertEqual(list(refine._split([item], records, _not_cancelled)),
                         [replace(item, inferred_code='24213')])

    def test_242_skips_gaps_single_fields_and_overlaps(self):
        item = _feature('242', self.basin)
        for records in (
            [('CHLsc', _rect(0, 30)), ('CHLrr', _rect(30, 60))],
            [('CHLsc', self.basin)],
            # The overlap is concealed by an equal gap in the gross area.
            [('CHLsc', _rect(0, 60)), ('CHLrr', _rect(50, 90))],
        ):
            with self.subTest(labels=[r[0] for r in records]):
                self.assertEqual(list(refine._split([item], records, _not_cancelled)), [item])

    def test_243_keeps_natural_cover_inside_the_agricultural_mosaic(self):
        dry, irrigated = _feature('243', _rect(0, 200)), _feature('243', _rect(200, 400))
        # A shrubland polygon straddles the boundary between two 2 ha mosaics.
        records = [('CHLsc', _rect(0, 120)), ('MTR', _rect(120, 280)), ('CHLrr', _rect(280, 400))]
        self.assertEqual(list(refine._split([dry, irrigated], records, _not_cancelled)),
                         [replace(dry, inferred_code='24310'), replace(irrigated, inferred_code='24320')])

    def test_243_rejects_competing_crops_inside_one_mosaic(self):
        item = _feature('243', _rect(0, 200))
        records = [('CHLsc', _rect(0, 60)), ('CHLrr', _rect(60, 120)), ('MTR', _rect(120, 200))]
        self.assertEqual(list(refine._split([item], records, _not_cancelled)), [item])

    def test_222_unions_same_subtype_and_keeps_unclassified_parts(self):
        records = [('LFNsc', _rect(-20, 32)), ('LFNsc', _rect(25, 40)),
                   ('LFNrr', _rect(40, 65)), ('LFCrr', _rect(65, 80)),
                   ('PST', _rect(80, 90)), ('LFNrr', _rect(100, 110))]
        parts = list(refine._split(self.base.features, records, _not_cancelled))
        self.assertEqual(self.assert_partition(parts, self.basin),
                         {'22210': 4000, '22220': 2500, '22221': 1500, '222': 2000})
        self.assertTrue(all(f.code == '222' and not f.national_code for f in parts))

    def test_conflicting_subtypes_do_not_overwrite_the_original(self):
        records = [('LFNsc', _rect(0, 55)), ('LFCrr', _rect(45, 100))]
        self.assertEqual(tuple(refine._split(self.base.features, records, _not_cancelled)),
                         self.base.features)

    def test_only_unresolved_polygons_are_modified_and_buffer_is_excluded_from_evidence(self):
        base = self.crop(('22210', _rect(0, 20)), ('222', _rect(20, 120)))
        self.query.return_value = _page(_row(1, 'LFNrr', _rect(0, 65)),
                                        _row(2, 'LFCrr', self.fringe))
        result = refine.refine_siose(base, self.bounds, self.crs, self.crs, _not_cancelled)
        self.assertEqual(self.assert_partition(result.features, self.basin),
                         {'22210': 2000, '22220': 4500, '222': 3500})
        self.assertEqual(self.assert_partition(result.buffered_features, self.fringe),
                         {'22221': 2000})
        self.assertEqual(result.features[0], base.features[0])
        self.assertEqual(result.rows, base.rows)
        evidence = refine.provenance(result)
        self.assertEqual(evidence['percent'], {'clc5': 20, 'siose': 45, 'clc3': 35})
        self.assertEqual(evidence['codes']['siose'], ['22220'])
        self.assertIn('SIOSE 2005', evidence['attribution'])

    def test_detailed_crop_needs_no_query_and_existing_estimates_are_preserved(self):
        base = self.crop(('22210', _rect(0, 120)))
        self.assertIs(refine.refine_siose(base, self.bounds, self.crs, self.crs, _not_cancelled), base)
        self.query.assert_not_called()
        item = _feature('222', self.basin, inferred='22210')
        self.assertEqual(list(refine._split([item], [('LFNrr', self.basin)], _not_cancelled)), [item])

    def test_mosaic_fills_holes_and_both_sides_of_the_regional_boundary(self):
        region = _rect(15, 80).Difference(_rect(25, 35, 40, 60))
        detail = self.crop(('31110', region), ('24310', _rect(90, 110)))
        result = refine.mosaic(self.base, detail, _not_cancelled)
        self.assertEqual(self.assert_partition(result.features, self.basin),
                         {'31110': 6300, '24310': 1000, '222': 2700})
        self.assertEqual(self.assert_partition(result.buffered_features, self.fringe),
                         {'24310': 1000, '222': 1000})
        self.assertEqual(result.uncovered_km2, 0)
        self.assertEqual({row.code: row.percent for row in result.rows},
                         {'311': 63, '243': 10, '222': 27})

    def test_mosaic_rejects_lost_coverage_and_conflicting_detail(self):
        detail = self.crop(('31110', _rect(0, 40)))
        # Simulate an oversized polygon union cutting a strip out of the base.
        with patch.object(refine, '_union', return_value=_rect(0, 41)):
            with self.assertRaisesRegex(ValueError, 'cobertura'):
                refine.mosaic(self.base, detail, _not_cancelled)
        overlapping = detail.features + (_feature('31120', _rect(30, 60)),)
        with self.assertRaisesRegex(ValueError, 'solapados'):
            refine.mosaic(self.base, replace(detail, features=overlapping), _not_cancelled)

    def test_pages_advance_by_raw_count_including_rows_without_polygons(self):
        self.query.side_effect = [
            _page(_row(1, ' CHLsc ', _rect(0, 40)), _row(2, 'CHLsc', None),
                  exceededTransferLimit=True),
            _page(_row(4, '', self.basin), properties=dict(exceededTransferLimit=True)),
            _page(_row(9, 'PRD', _rect(40, 100))),
        ]
        rows = list(refine._siose_records(self.bounds, self.crs, self.crs, _not_cancelled))
        self.assertEqual([(code, shape.GetArea()) for code, shape in rows],
                         [('CHLsc', 4000), ('PRD', 6000)])
        params = [call.args[1] for call in self.query.call_args_list]
        self.assertEqual([p['resultOffset'] for p in params], [0, 2, 3])
        for request in params:
            self.assertEqual(request['geometry'], '419950,4170000,420050,4170100')
            self.assertEqual(request['orderByFields'], 'OBJECTID')
            self.assertEqual(request['outSR'], 25830)

    def test_failed_or_invalid_queries_discard_partial_results(self):
        first = _page(_row(7, 'LFNsc', self.basin), exceededTransferLimit=True)
        for last in (OSError('offline'), _page(exceededTransferLimit=True),
                     _page(_row(7, 'PRD', self.basin)), _page(_row(3, 'CHLrr', self.basin)),
                     dict(_page(), crs={'properties': {'name': 'EPSG:4326'}})):
            with self.subTest(last=last):
                self.query.side_effect = [first, last]
                result = refine.refine_siose(self.base, self.bounds, self.crs, self.crs, _not_cancelled)
                self.assertEqual(result.features, self.base.features)
                self.assertEqual(result.buffered_features, self.base.buffered_features)
                self.assertEqual(result.rows, self.base.rows)
                self.assertIn('sin detalle', result.source_name)

    def test_cancellation_stops_pagination_and_propagates_through_overlay(self):
        self.query.return_value = _page(_row(1, 'LFNsc', self.basin), exceededTransferLimit=True)

        def stop():
            return True

        with self.assertRaises(InterruptedError):
            refine.refine_siose(self.base, self.bounds, self.crs, self.crs, stop)
        self.assertLessEqual(self.query.call_count, 1)
        with self.assertRaises(InterruptedError):
            list(refine._split(self.base.features, [('LFNsc', self.basin)], stop))
        with self.assertRaises(InterruptedError):
            refine.mosaic(self.base, self.crop(('24310', self.basin)), stop)
