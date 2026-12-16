"""National CLC codes must survive clipping, vector edits, export and Po."""
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from osgeo import gdal, ogr

import test_internal_po as raster_fixtures
from caumax_consulta import clc2000_source
from caumax_consulta.clc2000 import CLCFeature, clip_basin, clipped_edition
from caumax_consulta.clc2000_controller import _prepare_layer, _write_layer
from caumax_consulta.clc2000_refinement import provenance
from caumax_consulta.internal_po_controller import _InternalPoTask, _clc_digest


class InternalPoCLCTests(unittest.TestCase):
    def setUp(self):
        self.case = raster_fixtures.InternalPoTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def geopackage(self, records, *, national_field=None, include_common=True):
        path = self.case.folder / ((national_field or 'source') + '.gpkg')
        dataset = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
        layer = dataset.CreateLayer('CLC2000', self.case.crs, ogr.wkbPolygon)
        if include_common:
            layer.CreateField(ogr.FieldDefn('CODE_00', ogr.OFTInteger))
        if national_field:
            layer.CreateField(ogr.FieldDefn(national_field, ogr.OFTString))
        for code, bounds in records:
            feature = ogr.Feature(layer.GetLayerDefn())
            if include_common:
                feature.SetField('CODE_00', int(code[:3] if national_field else code))
            if national_field:
                feature.SetField(national_field, code)
            feature.SetGeometry(ogr.CreateGeometryFromWkb(self.case.box(*bounds)))
            self.assertEqual(layer.CreateFeature(feature), ogr.OGRERR_NONE)
        layer = dataset = None
        return path

    def crop(self, path=None, buffer_m=0):
        case = self.case
        return clip_basin(case.analysis.geometry_wkb, case.wkt, source_path=path, buffer_m=buffer_m)

    def test_national_code_as_only_code_field(self):
        for field in ('CLC_NAC', 'CODE_5', 'code_00_5'):
            with self.subTest(field=field):
                source = self.geopackage([('14220', self.case.land)], national_field=field,
                                         include_common=False)
                crop = self.crop(source)
                self.assertEqual([(r.code, r.percent) for r in crop.rows], [('142',100.)])
                self.assertEqual(crop.features[0].national_code, '14220')

    def test_overlapping_subtypes_are_refused_but_equal_duplicates_count_only_once(self):
        case = self.case
        left = CLCFeature('142', '', case.box(0,0,3,6), '14210')
        right = CLCFeature('142', '', case.box(3,0,6,6), '14220')
        valid = clipped_edition([left, left, right], case.analysis.geometry_wkb, case.wkt)
        self.assertEqual([(r.code, r.percent) for r in valid.rows], [('142',100.)])
        self.assertEqual(provenance(valid)['percent'], {'clc5': 100.})
        conflict = replace(right, geometry_wkb=case.box(2,0,6,6))
        with self.assertRaisesRegex(ValueError, 'solapados'):
            clipped_edition([left, conflict], case.analysis.geometry_wkb, case.wkt)

    def test_subtypes_of_one_european_group_are_distinct_after_export_and_reimport(self):
        source = self.geopackage([('14210', (0,0,3,6)), ('14220', (3,0,6,6))],
                                 national_field='CODE_5')
        result = self.crop(source)
        self.assertEqual([(r.code, r.percent) for r in result.rows], [('142', 100.)])
        self.assertEqual(sorted(f.national_code for f in result.features), ['14210', '14220'])
        layer = _prepare_layer(result.features, result.crs_wkt, 'CLC2000')
        for extension in ('.shp', '.gpkg'):
            with self.subTest(extension=extension):
                path = self.case.folder / ('saved' + extension)
                _write_layer(layer, path)
                self.case.uses = self.crop(path)
                computed = self.case.compute(self.case.folder / (extension[1:] + '.tif'))
                self.assertEqual([(r['code'], r['po'], r['percent']) for r in computed['rows']],
                                 [('14210',18,50.), ('14220',14,50.)])
                self.assertEqual(computed['stats']['mean_mm'], 16.)

    def test_estimates_and_inventory_remain_distinct_in_export_and_edits(self):
        case = self.case
        left = CLCFeature('311', '', case.box(0,0,3,6), national_code='31110')
        right = CLCFeature('311', '', case.box(3,0,6,6), inferred_code='31150')
        crop = clipped_edition([left, right], case.analysis.geometry_wkb, case.wkt)
        layer = _prepare_layer(crop.features, crop.crs_wkt, 'CLC2000')
        for extension in ('.gpkg', '.shp'):
            with self.subTest(extension=extension):
                path = case.folder / ('mixed' + extension)
                _write_layer(layer, path)
                case.uses = self.crop(path)
                info = provenance(case.uses)
                self.assertEqual(info['percent'], {'clc5': 50., 'siose': 50.})
                self.assertEqual(info['codes'], {'clc5': ['31110'], 'siose': ['31150']})
                computed = case.compute(case.folder / (extension[1:] + '.tif'))
                self.assertEqual(computed['stats']['mean_mm'], (31. + 22.) / 2)
        original = replace(crop, features=(left, replace(right, national_code='31150', inferred_code='')))
        self.assertNotEqual(_clc_digest(original), _clc_digest(crop))
        modified = clipped_edition([left, replace(right, code='211')], case.analysis.geometry_wkb, case.wkt)
        self.assertEqual(modified.features[1].inferred_code, '')
        self.assertEqual(provenance(modified)['percent'], {'clc5': 50., 'clc3': 50.})

    def test_edited_european_code_invalidates_previous_national_subtype(self):
        case = self.case
        source = self.geopackage([('14220', case.land)])
        clip = self.crop(source)
        self.assertEqual(clip.features[0].national_code, '14220')
        new_code = replace(clip.features[0], code='312', name='Coníferas')
        case.uses = clipped_edition([new_code], case.analysis.geometry_wkb, case.wkt)
        self.assertEqual(case.uses.features[0].national_code, '')
        self.assertNotEqual(_clc_digest(clip), _clc_digest(case.uses))
        self.assertEqual(case.compute()['stats']['mean_mm'], 31.)
        other = replace(clip, features=(replace(clip.features[0], national_code='14210'),))
        self.assertNotEqual(_clc_digest(clip), _clc_digest(other))

    def test_service_keeps_five_digit_code_from_geojson(self):
        case = self.case
        geometry = json.loads(ogr.CreateGeometryFromWkb(case.analysis.geometry_wkb).ExportToJson())
        ids = {'objectIds': [1]}
        features = {'type':'FeatureCollection', 'features': [
            {'type':'Feature', 'geometry':geometry, 'properties':{'OBJECTID':1, 'CODE_00':24330}}]}
        service = ('Test', 'local', 'code_00', '', '')
        with (patch.object(clc2000_source, '_SERVICES', (service,)),
              patch.object(clc2000_source, '_query', side_effect=[ids, features])):
            case.uses = self.crop()
        self.assertEqual(case.uses.features[0].national_code, '24330')
        self.assertEqual(case.compute()['stats']['mean_mm'], 22.)

    def test_extended_context_preserves_in_basin_clc_edits_and_restricts_stats(self):
        case = self.case
        case.configure(500, boundary=(2,2,4,4))
        source = self.geopackage([('14220', (0,0,6,6))])
        original = self.crop(source, 500)
        edit = CLCFeature('312', 'Coníferas', case.analysis.geometry_wkb, '31200')
        edited = replace(original, features=(edit,))
        info = dict(buffer_metres=1000, overrides={}, notes=[], rows=[])
        task = _InternalPoTask(None, case.analysis, case.dem, case.soil, edited,
                               source, info, case.folder, replace_view=True, previous=None)
        self.assertTrue(task.run(), task.error)
        self.assertEqual(task.stats['mean_mm'], 31.)
        self.assertEqual([(r['code'],r['percent']) for r in task.info['rows']], [('31200',100.)])
        clip = gdal.Open(str(task.clip))
        self.assertEqual(clip.ReadAsArray()[2,2], 31)
        self.assertEqual(clip.ReadAsArray()[2,0], 14)
        clip = None
        task.discard()
        for path in (task.path, task.path.with_suffix('.classes.tif'), task.clip):
            self.assertFalse(path.exists())
        self.assertTrue(source.is_file())
