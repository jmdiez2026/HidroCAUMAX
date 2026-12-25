"""Synthetic checks of the real-data audit, not an empirical SIOSE claim."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import numpy as np
from osgeo import gdal,ogr,osr
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from check_siose_real import verify_result
from caumax_consulta.internal_po import compute_internal_po
from caumax_consulta.siose_ar import make_cover
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.crop_edit import _prepare_edited_clip, read_edit_grid
from caumax_consulta.po_clip import clip_po_to_basin


class AuditTests(unittest.TestCase):
    def test_real_audit_accepts_consistent_partial_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            ref=osr.SpatialReference();ref.ImportFromEPSG(25830)
            geom=ogr.CreateGeometryFromWkt('POLYGON ((400010 4500010,400030 4500010,400030 4500030,400010 4500030,400010 4500010))')
            analysis=SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),crs_wkt=ref.ExportToWkt(),
                    area_m2=400.,cell_width=5.,cell_height=5.)
            # One half contains a 60/40 mixed polygon; the other is unobserved.
            part=ogr.CreateGeometryFromWkt('POLYGON ((400010 4500010,400020 4500010,400020 4500030,400010 4500030,400010 4500010))')
            a,b=(210,(31,)),(231,(31,))
            inv=({'p':(bytes(part.ExportToWkb()),200.)},{'p':[(a,.6),(b,.4)]},{a:120.,b:80.},400.)
            cover=make_cover(inv,{a:'21100-cereales-R',b:'22110'},analysis.crs_wkt)
            for name,val in [('dem',100),('soil',3)]:
                ds=gdal.GetDriverByName('GTiff').Create(str(folder/(name+'.tif')),8,8,1,gdal.GDT_Float32)
                ds.SetGeoTransform((400000,5,0,4500040,0,-5));ds.SetProjection(ref.ExportToWkt())
                ds.GetRasterBand(1).Fill(val);ds=None
            target=folder/'po.tif'
            result=compute_internal_po(analysis,folder/'dem.tif',folder/'soil.tif',cover,target)
            summary=verify_result(analysis,target,result)
            self.assertEqual(summary['status'],'incomplete_coverage')
            self.assertAlmostEqual(summary['mean_mm'],16.)
            self.assertAlmostEqual(summary['valid_fraction'],.5)
            self.assertAlmostEqual(summary['diagnostic_m2']['3'],200.)
            clip = folder / 'recorte.tif'
            edited = folder / 'editado.tif'
            clip_po_to_basin(target, analysis.geometry_wkb, analysis.crs_wkt, clip,
                            kind='po_internal', buffer_all_touched=True)
            fingerprint = basin_fingerprint(analysis)
            grid = read_edit_grid(clip, target, 'po_internal', fingerprint)
            first, second = (tuple(map(int, cell)) for cell in np.argwhere(grid.valid)[:2])
            stats, _ = _prepare_edited_clip(analysis, grid, {first: 26.}, edited,
                                            cancelled=lambda: False, progress=lambda _: None)
            reviewed = read_edit_grid(edited, target, 'po_internal', fingerprint,
                                      expected_sha256=stats['edited_clip_sha256'])
            self.assertEqual(reviewed.physical(*first), 26.)
            self.assertEqual(reviewed.physical(*second), grid.physical(*second))
            self.assertAlmostEqual(stats['mean_mm'], 17.25)
            result['rows'][0]['area_km2']*=2
            with self.assertRaisesRegex(ValueError,'Balance'):
                verify_result(analysis,target,result)
if __name__=='__main__':
    unittest.main()
