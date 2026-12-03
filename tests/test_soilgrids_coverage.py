import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import soilgrids_coverage


class SoilGridsCoverageTests(unittest.TestCase):
    def test_native_subset_preserves_values_and_nodata(self):
        crs = osr.SpatialReference()
        crs.ImportFromProj4('+proj=igh +datum=WGS84 +units=m +no_defs')
        outline = ogr.CreateGeometryFromWkt(
            'POLYGON ((435760 4636260, 436480 4636260, 436480 4636990, '
            '435760 4636990, 435760 4636260))')
        analysis = SimpleNamespace(geometry_wkb=outline.ExportToWkb(), crs_wkt=crs.ExportToWkt())
        raw = np.arange(100, 164, dtype=np.int16).reshape((8, 8))
        raw[1, 1] = -32768
        raw[2, 2] = 0
        mosaic = gdal.GetDriverByName('MEM').Create('', 8, 8, 1, gdal.GDT_Int16)
        mosaic.SetProjection(crs.ExportToWkt())
        mosaic.SetGeoTransform((435500, 250, 0, 4637250, 0, -250))
        band = mosaic.GetRasterBand(1)
        band.SetNoDataValue(-32768)
        band.WriteArray(raw)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'soil.tif'
            with patch.object(gdal, 'OpenEx', return_value=mosaic) as open_mosaic:
                self.assertEqual(soilgrids_coverage.download_soilgrids_coverage(
                    analysis, 'clay', path), path)
            self.assertEqual(open_mosaic.call_args.args[0],
                '/vsicurl/https://files.isric.org/soilgrids/latest/data/clay/clay_0-5cm_mean.vrt')
            subset = gdal.Open(str(path))
            self.assertEqual(subset.GetGeoTransform(), (435750, 250, 0, 4637000, 0, -250))
            self.assertEqual(subset.GetRasterBand(1).GetNoDataValue(), -32768)
            self.assertEqual(subset.GetRasterBand(1).GetUnitType(), 'g/kg')
            np.testing.assert_array_equal(subset.ReadAsArray(), raw[1:4, 1:4])
            subset = None

    def test_cancellation_and_unrecognized_fractions_never_request_the_service(self):
        fetch = soilgrids_coverage.download_soilgrids_coverage
        with patch.object(gdal, 'OpenEx') as open_mosaic:
            with self.assertRaises(ValueError):
                fetch(None, 'sand.map', 'unused.tif')
            with self.assertRaises(InterruptedError):
                fetch(None, 'sand', 'unused.tif', cancelled=lambda: True)
            open_mosaic.assert_not_called()


if __name__ == '__main__':
    unittest.main()
