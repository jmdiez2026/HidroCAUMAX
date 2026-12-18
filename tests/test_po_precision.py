"""Numerical invariants of the two internally generated Po rasters."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import math
import unittest

import numpy as np
from osgeo import gdal, ogr, osr
from caumax_consulta.basin_hydrology import basin_raster_mean
from caumax_consulta.internal_po import compute_internal_po, internal_po_statistics
from caumax_consulta.siose_ar import make_cover


def rectangle(x0, y0, x1, y1):
    return ogr.CreateGeometryFromWkt(f'POLYGON (({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')


def wkb(shape):
    return bytes(shape.ExportToWkb())


class TestPoPrecision(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(25830)
        self.wkt = srs.ExportToWkt()
        self.basin = rectangle(10.2, 10.1, 29.8, 29.9)

    def inputs(self, step, group=3, grade=0):
        n = max(3, math.ceil(50 / step))
        paths = []
        for name, value in [('dem', 100), ('soil', group)]:
            path = self.folder / (name + '_' + str(step) + '.tif')
            ds = gdal.GetDriverByName('GTiff').Create(str(path), n, n, 1, gdal.GDT_Float64)
            ds.SetGeoTransform((0, step, 0, n*step, 0, -step))
            ds.SetProjection(self.wkt)
            if name == 'dem':
                ds.GetRasterBand(1).WriteArray(np.tile(value + np.arange(n)*step*grade/100, (n,1)))
            else:
                ds.GetRasterBand(1).Fill(value)
            ds = None
            paths.append(path)
        analysis = SimpleNamespace(geometry_wkb=wkb(self.basin), crs_wkt=self.wkt,
            area_m2=self.basin.GetArea(), cell_width=step, cell_height=step)
        return analysis, *paths

    def cover(self, pieces, extras=()):
        features = lambda seq: [SimpleNamespace(geometry_wkb=wkb(shape), po_code=key)
                                for shape,key in seq]
        return SimpleNamespace(features=features(pieces), buffered_features=features(extras), crs_wkt=self.wkt)

    def compute(self, inputs, cover, name='test', **kwargs):
        path = self.folder / (name + '.tif')
        result = compute_internal_po(*inputs, cover, path, **kwargs)
        direct = basin_raster_mean(inputs[0], path, statistics=True)
        self.assertAlmostEqual(result['stats']['valid_area_m2'], direct['valid_area_m2'], places=5)
        if result['stats']['mean_mm'] is not None:
            self.assertAlmostEqual(result['stats']['mean_mm'], direct['mean_mm'], places=5)
            self.assertAlmostEqual(sum(r['area_km2'] for r in result['rows'])*1e6,
                                   result['stats']['valid_area_m2'], places=6)
        rebuilt = internal_po_statistics(inputs[0], path)
        self.assertEqual(result['rows'], rebuilt['rows'])
        self.assertEqual(result['stats'], rebuilt['stats'])
        return path, result

    def test_subpixel_strips_all_mdt_resolutions_and_siose(self):
        # The 0.1 m strip misses every centre at 500,25,5,2 and 0.5 m.
        pieces = [(rectangle(10.2,10.1,17.1,29.9),'11200'),
                  (rectangle(17.1,10.1,17.2,29.9),'11100'),
                  (rectangle(17.2,10.1,29.8,29.9),'11200')]
        clc = self.cover(pieces)
        keys = {'11200':(101,()), '11100':(102,())}
        shapes, vals, areas = {}, {}, {}
        for i,(shape,code) in enumerate(pieces):
            shapes[str(i)] = (wkb(shape),shape.GetArea())
            vals[str(i)] = [(keys[code],1.)]
            areas[keys[code]] = areas.get(keys[code],0.) + shape.GetArea()
        siose = make_cover((shapes,vals,areas,self.basin.GetArea()),
                           {v:k for k,v in keys.items()},self.wkt)
        expected = 8 - 7*.1/19.6
        for step in (500,25,5,2,.5):
            with self.subTest(step=step):
                inputs = self.inputs(step)
                p,c = self.compute(inputs,clc,'clc_'+str(step))
                q,s = self.compute(inputs,siose,'siose_'+str(step))
                self.assertAlmostEqual(c['stats']['mean_mm'],expected,places=9)
                self.assertAlmostEqual(sum(r['area_km2'] for r in c['rows'] if r['code']=='11100')*1e6,1.98)
                self.assertEqual(c['rows'],s['rows'])
                np.testing.assert_array_equal(gdal.Open(str(p)).ReadAsArray(),gdal.Open(str(q)).ReadAsArray())

    def test_nested_siose_mosaic_and_spatial_boundary(self):
        left = rectangle(10.2,10.1,20.,29.9)
        right = rectangle(20.,10.1,29.8,29.9)
        a,b = (101,()), (102,())
        areas = {a:left.GetArea()*.25,b:left.GetArea()*.75+right.GetArea()}
        cover = make_cover(({'left':(wkb(left),left.GetArea()),'right':(wkb(right),right.GetArea())},
                            {'left':[(a,.25),(b,.75)],'right':[(b,1.)]},
                            areas,self.basin.GetArea()),{a:'11100',b:'11200'},self.wkt)
        expected = 1*.125 + 8*.875
        for step in (500,25,5,2):
            _,out=self.compute(self.inputs(step),cover,'nested_'+str(step))
            self.assertAlmostEqual(out['stats']['mean_mm'],expected,places=9)
            percent={r['code']:r['percent'] for r in out['rows']}
            self.assertAlmostEqual(percent['11100'],12.5)
            self.assertAlmostEqual(percent['11200'],87.5)

    def test_context_never_changes_basin_and_respects_buffer(self):
        inputs = self.inputs(2)
        cover = self.cover([(self.basin,'11100')], [(rectangle(0,0,50,50),'11200')])
        _, a = self.compute(inputs,cover,'unbuffered')
        path,b = self.compute(inputs,cover,'buffered',buffer_metres=5)
        self.assertEqual(a['rows'],b['rows'])
        self.assertEqual(a['stats']['mean_mm'],b['stats']['mean_mm'])
        ds = gdal.Open(str(path))
        grid=ds.ReadAsArray()
        self.assertIn(8.,grid)
        self.assertIn(-9999.,grid)  # Rectangular corners outside rounded buffer.
        self.assertTrue(np.all(np.isin(grid,(-9999.,1.,8.))))
        ds = None

    def test_missing_and_zero_are_distinct(self):
        inputs = self.inputs(2)
        cover = self.cover([(rectangle(10.2,10.1,20.1,29.9),'51110'),
                            (rectangle(20.3,10.1,29.8,29.9),'11100')])
        path,result = self.compute(inputs,cover)
        raw=gdal.Open(str(path)).ReadAsArray()
        self.assertIn(-9999.,raw)
        self.assertIn(0.,raw)
        self.assertIn(1.,raw)
        self.assertEqual(result['stats']['status'],'partial')
        self.assertLess(result['stats']['valid_fraction'],1.)

    def test_overlap_with_compensating_gap_rejected(self):
        inputs=self.inputs(25)
        cover=self.cover([(rectangle(10.2,10.1,19.8,29.9),'11100'),
                          (rectangle(18.8,10.1,28.8,29.9),'11200')])
        with self.assertRaisesRegex(ValueError,'solapados'):
            compute_internal_po(*inputs,cover,self.folder/'conflict.tif')
        self.assertFalse((self.folder/'conflict.tif').exists())

    def test_duplicates_same_use_not_double_counted(self):
        _,out=self.compute(self.inputs(5),self.cover([(self.basin,'11100'),(self.basin,'11100')]))
        self.assertAlmostEqual(out['stats']['mean_mm'],1.)
        self.assertEqual(len(out['rows']),1)
        self.assertAlmostEqual(out['rows'][0]['percent'],100.)

    def test_slope_boundary_and_groups(self):
        # 21100 ordinary cereals: SNCZI flat and steep (R) profiles.
        for grade,values in ((2.99,(34,21,14,12)),(3.,(29,17,10,8)),(3.01,(29,17,10,8))):
            for group,expected in enumerate(values,1):
                with self.subTest(grade=grade,group=group):
                    _,out=self.compute(self.inputs(5,group,grade),self.cover([(self.basin,'21100')]),
                                       f'slope_{grade}_{group}')
                    self.assertAlmostEqual(out['stats']['mean_mm'],expected)
                    self.assertEqual({r['group'] for r in out['rows']},{'ABCD'[group-1]})

    def test_igme_mask_fringe_is_not_a_gap(self):
        from caumax_consulta.igme_hydrogeology import HydrogeologyFeature, HydrogeologyResult
        from caumax_consulta.igme_hydrogeology_source import IGME_SOURCE_ID
        # A narrow basin that contains no MDT pixel centre at 25 m.
        self.basin = rectangle(10.2,10.1,10.4,29.9)
        analysis,dem,soil = self.inputs(25,1)
        f = HydrogeologyFeature('C-MA','Permeabilidad muy alta','',wkb(self.basin),'MUY ALTA')
        igme = HydrogeologyResult((),'',(f,),(),self.wkt,self.basin.GetArea()/1e6,0,0,IGME_SOURCE_ID)
        cover = self.cover([(self.basin,'11200')])
        _,a = self.compute((analysis,dem,soil),cover,'hysogs')
        _,b = self.compute((analysis,dem,igme),cover,'igme',soil_method='igme')
        self.assertEqual(a['rows'],b['rows'])
        self.assertEqual(b['stats']['status'],'ok')
        self.assertAlmostEqual(b['stats']['mean_mm'],24.)

    def test_historical_zero_warned(self):
        _,out=self.compute(self.inputs(5),self.cover([(self.basin,'21220')]))
        self.assertEqual(out['stats']['mean_mm'],0.)
        self.assertTrue(any('BOE-A-2018-7489' in n for n in out['notes']))


if __name__ == '__main__':
    unittest.main()
