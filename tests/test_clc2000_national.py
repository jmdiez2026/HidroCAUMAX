"""National polygon source, tested without downloading the collection."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import ogr, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import clc2000, clc2000_national as national
from caumax_consulta.clc2000_refinement import provenance


class NationalLayerTests(unittest.TestCase):
    def setUp(self):
        self.ref = osr.SpatialReference()
        self.ref.ImportFromEPSG(25830)
        self.ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.shape = self.box(0, 100)

    @staticmethod
    def box(low, high):
        x, y = 360000 + low, 360000 + high
        return ogr.CreateGeometryFromWkt(
            f'POLYGON (({x} 4600000,{y} 4600000,{y} 4600100,{x} 4600100,{x} 4600000))')

    def test_intersection_in_ogr_axis_order(self):
        boxes = np.array([[-5.,-4.,41.,42.],[-3.,0.,40.,43.],[-8.,-6.,40.,41.]])
        self.assertEqual(list(national._intersecting(boxes, (-4.2,41.1,-3.3,41.5))), [0])
        self.assertEqual(list(national._intersecting(boxes, (-4.,41.,-3.,42.))), [0,1])

    def test_cannot_read_offset_from_another_edition(self):
        with patch.object(Path, 'read_bytes', return_value=b'POL 1.1'):
            with self.assertRaisesRegex(ValueError, 'no reconocida'):
                national._candidates('different.pol', (0,0,1,1))

    def test_uses_final_inventory_field_and_drops_unclassified(self):
        data = (ogr.GetDriverByName('MEM') or ogr.GetDriverByName('Memory')).CreateDataSource('')
        layer = data.CreateLayer('national', self.ref, ogr.wkbPolygon)
        for key in ('CODE', 'CODE_00_5', 'ID_GRAFIC'):
            layer.CreateField(ogr.FieldDefn(key, ogr.OFTString))
        for fid, code in enumerate(['32311','32122','','99999','323','A1234']):
            f = ogr.Feature(layer.GetLayerDefn())
            f.SetFID(fid)
            f.SetField('ID_GRAFIC', str(fid+1))
            f.SetField('CODE', '21100')
            f.SetField('CODE_00_5', code)
            f.SetGeometry(self.shape)
            self.assertEqual(layer.CreateFeature(f), 0)
        rows = list(national._records(layer, range(6), None, lambda: False))
        self.assertEqual([(r[0],r[3]) for r in rows], [('323','32311'),('321','32122')])
        with self.assertRaises(InterruptedError):
            list(national._records(layer, [0], None, lambda: True))

    def test_no_download_without_miramon_driver(self):
        with patch.object(national.gdal, 'GetDriverByName', return_value=None), \
                patch('caumax_consulta.clc2000_miramon.get_miramon_path') as download:
            self.assertIsNone(national.national_crop(self.ref, self.shape, self.shape, None, lambda: False))
            download.assert_not_called()

    def test_national_precedes_general_and_siose_and_preserves_partial_coverage(self):
        for end in (100, 40):
            with self.subTest(end=end):
                detail = clc2000._crop_from_records(
                    [('323','Matorral',self.box(0,end),'32311','')], self.ref, self.shape, None, lambda: False)
                base = clc2000._crop_from_records(
                    [('211','Secano',self.shape,'','')], self.ref, self.shape, None, lambda: False)
                with patch.object(national, 'national_crop', return_value=replace(detail, source_name='IGN v2')), \
                        patch.object(clc2000, '_general_crop', return_value=base) as fetch, \
                        patch('caumax_consulta.clc2000_refinement._siose_records', return_value=[]) as siose:
                    crop = clc2000.clip_basin(self.shape.ExportToWkb(), self.ref.ExportToWkt(), refine=True)
                self.assertEqual(fetch.called, end < 100)
                self.assertEqual(siose.called, end < 100)
                self.assertEqual(provenance(crop)['percent']['clc5'], end)
                self.assertAlmostEqual(crop.uncovered_km2, 0)
                self.assertEqual(crop.features[0].national_code, '32311')

    def test_autodetected_general_archive_can_use_detailed_inventory_but_user_file_is_preserved(self):
        detail = clc2000._crop_from_records(
            [('323','Matorral',self.shape,'32311','')], self.ref, self.shape, None, lambda: False)
        with patch.object(clc2000, '_local_records', return_value=[('211','Secano',self.shape,'','')]), \
                patch.object(national, 'national_crop', return_value=detail) as read:
            def crop(discovered):
                return clc2000.clip_basin(self.shape.ExportToWkb(), self.ref.ExportToWkt(),
                                          source_path='CLC2000_GPKG.ZIP', cnig_archive=discovered, refine=True)
            self.assertEqual(crop(False).features[0].po_code, '211')
            read.assert_not_called()
            self.assertEqual(crop(True).features[0].po_code, '32311')
            read.assert_called_once()
