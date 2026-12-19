import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import numpy as np
from osgeo import gdal,ogr,osr
from caumax_consulta.clark_spatial import read_travel_grid,read_po_grid,export_spatial


class SpatialTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        ref=osr.SpatialReference();ref.ImportFromEPSG(25830);self.wkt=ref.ExportToWkt()
        self.gt=(360000,20,0,4600000,0,-20)
        geom=ogr.CreateGeometryFromWkt('POLYGON ((360000 4600000,360040 4600000,360040 4599960,360000 4599960,360000 4600000))')
        self.a=SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),crs_wkt=self.wkt,
                cell_width=20,cell_height=20,cell_count=4,area_m2=1600,
                outlet_x=360030,outlet_y=4599970,diagnostics={})
    def raster(self,name,array):
        array=np.asarray(array);path=self.folder/name
        ds=gdal.GetDriverByName('GTiff').Create(str(path),array.shape[1],array.shape[0],1,gdal.GDT_Float64)
        ds.SetGeoTransform(self.gt);ds.SetProjection(self.wkt)
        ds.GetRasterBand(1).SetNoDataValue(-9999);ds.GetRasterBand(1).WriteArray(array)
        ds=None;return path
    def test_d8_distances_and_full_export(self):
        direction=self.raster('d8.tif',[[2,4],[1,0]])
        grid=read_travel_grid(direction,self.a)
        np.testing.assert_allclose(grid.distances,[[20*2**.5,20],[20,0]])
        read_po_grid(grid,self.raster('po.tif',[[10,20],[30,40]]))
        np.testing.assert_array_equal(grid.po,[[10,20],[30,40]])
        result=export_spatial(self.folder,grid,2.,4)
        self.assertTrue(result.is_file())
        ds=gdal.Open(str(self.folder/'tiempo_viaje_h.tif'));self.assertAlmostEqual(float(ds.ReadAsArray().max()),2.)
        ds=None
        ds=ogr.Open(str(result));layer=ds.GetLayer(0);self.assertAlmostEqual(sum(f.GetGeometryRef().GetArea() for f in layer),1600)
    def test_hec_schematic_is_separately_exported(self):
        from caumax_consulta.clark_spatial import schematic_hec_grid,export_hec_schematic
        grid,time=schematic_hec_grid(self.a,2.)
        self.assertEqual(grid.mask.sum(),4)
        self.assertTrue(((time[grid.mask]>0)&(time[grid.mask]<2)).all())
        path=export_hec_schematic(self.folder,self.a,2.,4)
        self.assertTrue(path.is_file())
        self.assertFalse((self.folder/'isocronas.gpkg').exists())
        self.assertTrue((self.folder/'clark_hec_tiempo_orientativo_h.tif').exists())

    def test_missing_po_rejected(self):
        grid=read_travel_grid(self.raster('d8.tif',[[2,4],[1,0]]),self.a)
        with self.assertRaisesRegex(ValueError,'75.00'):
            read_po_grid(grid,self.raster('po.tif',[[10,20],[-9999,40]]))
        read_po_grid(grid,self.folder/'po.tif',fallback_po=25)
        self.assertAlmostEqual(grid.po_coverage_pct,75.)
        self.assertEqual(grid.po[1,0],25.)
    def test_not_connected_rejected(self):
        with self.assertRaises(ValueError):
            read_travel_grid(self.raster('d8.tif',[[16,16],[1,0]]),self.a)
