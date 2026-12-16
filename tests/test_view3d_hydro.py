"""Synthetic, fully local checks of the 5 m single-outlet model and exported files."""
import csv
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import view3d_hydro as hydro


# Independent decoder of Esri flow from a cell to its receiver.
_NEXT = {1:(0, 1), 2:(1, 1), 4:(1, 0), 8:(1, -1), 16:(0, -1),
         32:(-1, -1), 64:(-1, 0), 128:(-1, 1)}
_WEST, _NORTH = 350000., 4620000.


def _point(row, col):
    return _WEST + 5 * (col + .5), _NORTH - 5 * (row + .5)


def _polygon(*boxes):
    value = ogr.Geometry(ogr.wkbPolygon)
    for left, top, right, bottom in boxes:
        ring = ogr.Geometry(ogr.wkbLinearRing)
        for i, j in ((left, top), (right, top), (right, bottom), (left, bottom), (left, top)):
            ring.AddPoint_2D(_WEST + i*5, _NORTH - j*5)
        value.AddGeometry(ring)
    return bytes(value.ExportToWkb())


class View3DDrainageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'origen.tif'
        self.folder = self.root / 'cuenca de ensayo'

    def make_dem(self, data, step=5., epsg=25830):
        h, w = data.shape
        self.gt = (_WEST, step, 0., _NORTH, 0., -step)
        dem = gdal.GetDriverByName('GTiff').Create(str(self.source), w, h, 1, gdal.GDT_Float64)
        dem.SetGeoTransform(self.gt)
        sr = osr.SpatialReference()
        sr.ImportFromEPSG(epsg)
        dem.SetProjection(sr.ExportToWkt())
        band = dem.GetRasterBand(1)
        band.SetNoDataValue(-9999.)
        band.WriteArray(data)
        band = dem = None

    def test_graph_around_hole_pits_and_flats_single_sink_inclusive(self):
        heights = np.full((28, 33), 750.)
        heights[0, :] = -9999  # NoData outside the polygon must not block a view.
        heights[8:15, 5:8] = 712.
        heights[4:9, 25:29] = 761.
        heights[16, 23] = 610.
        heights[21, 21] = 800.
        self.make_dem(heights)
        original = self.source.read_bytes()
        changes = []
        result = hydro.build_hydrology(
            self.source, _polygon((1, 2, 32, 27), (10, 7, 18, 19)),
            _point(26, 19), self.folder, progress=changes.append)
        self.assertEqual(changes, sorted(changes))
        self.assertEqual(changes[-1], 100)
        self.assertEqual(self.source.read_bytes(), original)
        valid = np.zeros(heights.shape, bool)
        valid[2:27, 1:32] = True
        valid[7:19, 10:18] = False
        np.testing.assert_array_equal(valid, result['mask'])
        n = int(valid.sum())
        outlet = (26, 19)
        self.assertEqual(result['outlet_rc'], outlet)
        self.assertEqual(result['outlet'], _point(*outlet))
        directions, counts = result['directions'], result['accumulation']
        self.assertEqual(counts[outlet], n)
        self.assertEqual(directions[outlet], 0)
        self.assertTrue((directions[~valid] == 0).all())
        self.assertEqual(result['threshold'], math.ceil(n * .005))
        check = np.zeros_like(counts)
        maximum = 0.
        network_length = 0.
        for start in zip(*np.nonzero(valid)):
            pos = start
            seen = set()
            length = 0.
            while True:
                self.assertNotIn(pos, seen)
                seen.add(pos)
                self.assertTrue(valid[pos])
                check[pos] += 1
                if pos == outlet:
                    break
                dr, dc = _NEXT[directions[pos]]
                length += math.hypot(dr, dc)*5
                if pos == start and counts[pos] >= result['threshold']:
                    network_length += math.hypot(dr, dc)*5
                pos = (pos[0] + dr, pos[1] + dc)
            if counts[start] >= result['threshold']:
                maximum = max(maximum, length)
        np.testing.assert_array_equal(check, counts)
        self.assertAlmostEqual(result['stream_length_m'], network_length)
        self.assertAlmostEqual(sum(math.dist(p, q) for p, q in zip(result['path'], result['path'][1:])),
                               maximum)
        np.testing.assert_array_equal(result['order'] > 0, counts >= result['threshold'])
        self.assertEqual(result['path'][-1], _point(*outlet))
        for filename, array, nodata in (('Direccion_D8_5m.tif', directions, 255),
                                        ('Acumulacion_D8_5m.tif', counts, 0)):
            ds = gdal.Open(str(self.folder / 'Hidrologia' / filename))
            self.assertEqual(ds.GetGeoTransform(), self.gt)
            self.assertEqual(ds.GetSpatialRef().GetAuthorityCode(None), '25830')
            self.assertEqual(ds.GetRasterBand(1).GetNoDataValue(), nodata)
            np.testing.assert_array_equal(ds.ReadAsArray(), np.where(valid, array, nodata))
            ds = None

    def test_link_connectivity_and_original_elevations_in_profile(self):
        rows, cols = np.indices((30, 30))
        elevations = 810. - rows + np.abs(cols - 15) * 2.5
        elevations[22, 15] = 300.
        self.make_dem(elevations)
        result = hydro.build_hydrology(self.source, _polygon((0, 0, 30, 30)),
                                        _point(29, 15), self.folder)
        network = ogr.Open(str(result['network']))
        layer = network.GetLayerByName('drenaje')
        self.assertEqual(layer.GetFeatureCount(), result['stream_count'])
        self.assertGreater(layer.GetFeatureCount(), 1)
        self.assertEqual(layer.GetSpatialRef().GetAuthorityCode(None), '25830')
        edges = {}
        for feature in layer:
            geometry = feature.GetGeometryRef()
            self.assertAlmostEqual(geometry.Length(), feature['long_m'])
            self.assertEqual(feature['umbral_m2'], result['threshold'] * 25)
            self.assertGreaterEqual(feature['strmOrder'], 1)
            edges[feature['LINKNO']] = feature['DSLINKNO'], geometry.GetPoints(), feature['strmOrder']
        self.assertEqual(len(edges), result['stream_count'])
        for downstream, coords, order in edges.values():
            if downstream == -1:
                self.assertEqual(coords[0], result['outlet'])
            else:
                self.assertEqual(coords[0], edges[downstream][1][-1])
                self.assertGreaterEqual(edges[downstream][2], order)
        layer = network = None
        folder = self.folder / 'Hidrologia'
        profile = ogr.Open(str(folder / 'Perfil_D8.gpkg'))
        line = profile.GetLayerByName('Perfil_D8').GetNextFeature()
        points = line.GetGeometryRef().GetPoints()
        self.assertEqual([p[:2] for p in points], result['path'])
        self.assertIn(300., [p[2] for p in points])
        for x, y, z in points:
            self.assertEqual(z, elevations[int((_NORTH - y)/5), int((x - _WEST)/5)])
        with (folder / 'Perfil_D8.csv').open(encoding='utf-8-sig', newline='') as stream:
            records = list(csv.reader(stream, delimiter=';'))
        self.assertEqual(len(records), 1 + len(points))
        self.assertAlmostEqual(float(records[-1][0].replace(',', '.')), line['longitud_m'], places=3)
        self.assertEqual(line['z_fin_m'], elevations[29,15])
        line = profile = None

    def test_steepest_d8_descent_with_diagonal_weight(self):
        z = np.array([[10., 9., 10.], [6., 10., 7.], [5., 7., 8.]])
        directions = hydro._directions(z, np.ones_like(z, bool), (2, 0),
                                       lambda: False, lambda _: None)
        # 4/5 > 5/(5*sqrt(2)) even though the southwest cell has the lower elevation.
        self.assertEqual(directions[1, 1], 16)
        self.assertEqual(directions[2, 0], 0)

    def test_equal_tributaries_raise_strahler_once(self):
        dirs = np.array([[2, 0, 8], [0, 4, 0], [1, 0, 16]], np.uint8)
        counts = np.array([[1, 0, 1], [0, 3, 0], [1, 6, 1]], np.uint32)
        order, path, segments = hydro._streams(dirs, counts, 1, lambda: False)
        np.testing.assert_array_equal(order, [[1,0,1],[0,2,0],[1,2,1]])
        self.assertEqual(len(segments), 5)
        self.assertEqual(path[-2:], [4,7])

    def test_two_cells_snapping_and_no_overwrite(self):
        self.make_dem(np.array([[6., 5., 3., 1.]]))
        polygon = _polygon((1, 0, 3, 1))
        result = hydro.build_hydrology(self.source, polygon, _point(0, 3), self.folder)
        self.assertEqual(result['outlet_rc'], (0, 2))
        self.assertEqual(result['stream_count'], 1)
        self.assertEqual(result['path'], [_point(0, 1), _point(0, 2)])
        before = result['network'].read_bytes()
        with self.assertRaises(FileExistsError):
            hydro.build_hydrology(self.source, polygon, _point(0, 3), self.folder)
        self.assertEqual(result['network'].read_bytes(), before)

    def test_cancel_invalid_grid_missing_heights_or_disconnected_basin(self):
        z = np.full((12, 12), 700.)
        polygon = _polygon((0, 0, 12, 12))
        point = _point(5, 6)
        self.make_dem(z)
        with self.assertRaises(InterruptedError):
            hydro.build_hydrology(self.source, polygon, point, self.folder, cancel=lambda: True)
        with self.assertRaisesRegex(ValueError, 'cierre'):
            hydro.build_hydrology(self.source, polygon, _point(17, 5), self.folder)
        disconnected = ogr.Geometry(ogr.wkbMultiPolygon)
        for rect in ((0, 0, 3, 3), (4, 4, 9, 9)):
            disconnected.AddGeometry(ogr.CreateGeometryFromWkb(_polygon(rect)))
        with self.assertRaisesRegex(ValueError, 'desconectadas'):
            hydro.build_hydrology(self.source, bytes(disconnected.ExportToWkb()), point, self.folder)
        for kw in ({'step':25}, {'epsg':3857}):
            self.make_dem(z, **kw)
            with self.assertRaisesRegex(ValueError, '5 × 5'):
                hydro.build_hydrology(self.source, polygon, point, self.folder)
        z[6, 9] = -9999
        self.make_dem(z)
        with self.assertRaisesRegex(ValueError, 'Faltan cotas'):
            hydro.build_hydrology(self.source, polygon, point, self.folder)
        self.assertFalse(self.folder.exists())

    def test_native_25_m_drains_same_grid_with_metric_lengths(self):
        heights = np.arange(100, dtype=float).reshape(10,10) + 600
        self.make_dem(heights, step=25.)
        # Polygon helper coordinates are specified on a 5 m reference grid.
        poly = _polygon((0,0,50,50))
        result = hydro.build_hydrology(self.source, poly, (_WEST+12.5,_NORTH-12.5), self.folder, step=25.)
        self.assertEqual(int(result['mask'].sum()), 100)
        self.assertEqual(int(result['accumulation'][result['outlet_rc']]), 100)
        self.assertTrue((self.folder / 'Drenaje_D8_25m.gpkg').is_file())
        self.assertIn('25 m', result['method'])
