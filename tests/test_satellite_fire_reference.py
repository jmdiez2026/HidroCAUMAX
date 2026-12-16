import tempfile
import unittest
from pathlib import Path
import numpy as np
from osgeo import ogr, osr
from caumax_consulta.satellite_fire_reference import vector_reference

class ReferenceTests(unittest.TestCase):
    def test_survey_coverage_not_unknown_negative(self):
        with tempfile.TemporaryDirectory() as folder:
            crs = osr.SpatialReference(); crs.ImportFromEPSG(25830)
            def polygon(name, wkt):
                path = Path(folder)/name
                ds = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
                layer = ds.CreateLayer('area', crs, ogr.wkbPolygon)
                f = ogr.Feature(layer.GetLayerDefn()); f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
                layer.CreateFeature(f); ds = None
                return path
            burned = polygon('burned.gpkg', 'POLYGON ((0 0,1 0,1 2,0 2,0 0))')
            surveyed = polygon('surveyed.gpkg', 'POLYGON ((0 0,2 0,2 2,0 2,0 0))')
            grid = dict(width=3, height=2, gt=(0,1,0,2,0,-1), wkt=crs.ExportToWkt())
            result = vector_reference(burned, surveyed, grid)
            np.testing.assert_array_equal(result[:,:2], [[1,0],[1,0]])
            self.assertTrue(np.isnan(result[:,2]).all())
            with self.assertRaises(ValueError):
                vector_reference(surveyed, burned, grid)

if __name__ == '__main__':
    unittest.main()
