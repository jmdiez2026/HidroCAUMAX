"""D8-first orchestration, reading native tiles and explicit outlet review."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from osgeo import gdal

from caumax_consulta.continuous_d8 import MitecoD8, _reference, delineate
from caumax_consulta.continuous_d8_outlet import OutletChoiceRequired, nearby_outlet
from caumax_consulta.dem_hydrology import _preflight_analysis
from caumax_consulta.grid import cell_at_point
from caumax_consulta.outlet_errors import IncompleteD8Coverage
from caumax_consulta.terrain import analyze_basin


class ContinuousD8Tests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def raster(self, path, values, transform, wkt, *, datatype, nodata):
        rows, cols = values.shape
        with gdal.GetDriverByName('GTiff').Create(str(path), cols, rows, 1, datatype) as raster:
            raster.SetGeoTransform(transform)
            raster.SetProjection(wkt)
            band = raster.GetRasterBand(1)
            band.SetNoDataValue(nodata)
            band.WriteArray(values)
        return path

    def test_native_miteco_wcs_requests_only_exact_bounds(self):
        source = MitecoD8()
        west, step, _, north, _, _ = source.GetGeoTransform()
        col, row, width, height = 50, 20, 7, 9
        transform = (west+col*step, step, 0, north-row*step, 0, -step)
        path = self.raster(self.root/'respuesta.tif', np.ones((height, width), dtype=np.int32),
                           transform, source.GetProjectionRef(), datatype=gdal.GDT_Int32, nodata=2147483647)
        with patch('caumax_consulta.continuous_d8.urlopen', return_value=path.open('rb')) as fetch:
            self.assertEqual(source.ReadAsArray(col, row, width, height).shape, (height, width))
        request = fetch.call_args.args[0]
        self.assertIn('coverageId=agua__MDD25', request.full_url)
        self.assertIn('subset=E%28', request.full_url)
        self.assertIn('subset=N%28', request.full_url)

    def test_five_metre_grid_is_traced_before_requesting_elevation(self):
        step = 5
        transform = (400000, step, 0, 4650000, 0, -step)
        wkt = _reference(25830).ExportToWkt()
        directions = np.zeros((14, 14), dtype=np.uint8)
        directions[2:10, 7] = 4
        d8 = self.raster(self.root/'d8.tif', directions, transform, wkt,
                         datatype=gdal.GDT_Byte, nodata=255)
        count = []

        def download(basin, path, cancelled, progress):
            count.append(basin.cell_count)
            self.assertEqual(basin.mask.shape, (11, 3))
            self.assertEqual(basin.transform[1], 5)
            elevations = np.broadcast_to(np.linspace(200, 190, 11)[:, None], basin.mask.shape)
            return self.raster(path, elevations, basin.transform, basin.crs_wkt,
                               datatype=gdal.GDT_Float32, nodata=-9999)

        point = (400037.8, 4649948.1)
        with patch('caumax_consulta.continuous_d8_dem.download_basin_dem', side_effect=download):
            result = delineate(*point, self.root/'out', lambda: False, lambda *_: None, d8_path=d8)
        self.assertEqual(count, [9])
        self.assertEqual(result.analysis.area_m2, 225.)
        self.assertTrue(result.analysis.diagnostics['dem_hydrology']['precomputed_d8'])
        self.assertEqual((result.analysis.selected_x, result.analysis.selected_y), point)

    def test_suggests_only_a_close_stream_for_a_tiny_cell(self):
        gt = (400000, 25, 0, 4650000, 0, -25)
        x, y = 400112.5, 4649887.5
        cell = cell_at_point(x, y, 400000, 4649750, 400250, 4650000, 10, 10)
        counts = np.zeros((10, 10), dtype=np.uint32)
        counts[cell.row, cell.col] = 2
        counts[cell.row, cell.col+1] = 4
        counts[cell.row, cell.col+2] = 180
        counts[cell.row, cell.col+3] = 100000
        suggestion = nearby_outlet(counts, gt, x, y)
        self.assertEqual(suggestion.distance_m, 50)
        self.assertEqual(suggestion.area_m2, 112500)
        counts[cell.row, cell.col] = 320  # A valid tributary can be beside a much larger river.
        suggestion = nearby_outlet(counts, gt, x, y)
        self.assertEqual(suggestion.distance_m, 75)
        counts[cell.row, cell.col+3] = 350
        self.assertIsNone(nearby_outlet(counts, gt, x, y))

    def test_an_interior_direction_gap_is_detected_with_a_complete_dem(self):
        transform = (400000, 25, 0, 4650000, 0, -25)
        wkt = _reference(25830).ExportToWkt()
        values = np.zeros((16, 16), dtype=np.uint8)
        values[2:11, 6] = 4
        values[7, 6] = 255
        directions = self.raster(self.root/'corte.tif', values, transform, wkt,
                                 datatype=gdal.GDT_Byte, nodata=255)
        dem = self.raster(self.root/'cotas.tif', np.ones(values.shape), transform, wkt,
                          datatype=gdal.GDT_Float32, nodata=-9999)
        cell = cell_at_point(400162.5, 4649712.5, 400000, 4649600, 400400, 4650000, 16, 16)
        old = analyze_basin(directions, dem, cell.x, cell.y)
        self.assertEqual(old.cell_count, 4)
        self.assertFalse(old.touches_boundary)
        self.assertEqual(old.diagnostics['tri_excluded_cells'], 0)
        with self.assertRaisesRegex(IncompleteD8Coverage, 'truncado.*400162'):
            _preflight_analysis(directions, cell, lambda: False, require_direction_halo=True)

    def test_an_outlet_proposal_does_not_download_the_dem_until_chosen(self):
        transform = (400000, 25, 0, 4650000, 0, -25)
        wkt = _reference(25830).ExportToWkt()
        values = np.zeros((80, 80), dtype=np.uint8)
        values[2:45, 37] = 4
        d8 = self.raster(self.root/'rapido.tif', values, transform, wkt,
                         datatype=gdal.GDT_Byte, nodata=255)
        x, y = 400887.5, 4648912.5
        with patch('caumax_consulta.continuous_d8_dem.download_basin_dem') as download:
            with self.assertRaises(OutletChoiceRequired) as choice:
                delineate(x, y, self.root/'test', lambda: False, lambda *_: None,
                          d8_path=d8, suggest_outlet=True)
            download.assert_not_called()
        self.assertGreaterEqual(choice.exception.suggestion.area_m2, .025e6)
