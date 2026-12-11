"""CEDEX catalogue, Ccc mathematics, explicit selection and editable basin crop."""
import math
import os
import json
import shutil
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import gdal, ogr, osr
from qgis.PyQt.QtWidgets import QDialog, QLineEdit
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsProject, QgsApplication
from test_rational_basin import _app

from caumax_consulta import climate_cedex as cc
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.climate_cedex_panel import ClimateAlternativesTask, ClimateCedexPanel, OWNER
from caumax_consulta.crop_edit import prepare_edited_clip, read_edit_grid
from caumax_consulta.po_clip import clip_po_to_basin
from caumax_consulta.rational_climate import RationalClimateAdjustment, corrected_precipitation, validate_climate_selection


class ClimateCedexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.ref = osr.SpatialReference()
        self.ref.ImportFromEPSG(25830)
        self.ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.project = QgsProject.instance()
        self.project.clear()
        self.addCleanup(self.project.clear)

    def raster(self, name, values, unit='%', gt=(0, 500, 0, 1000, 0, -500)):
        path = self.folder / (name + '.tif')
        values = np.asarray(values, dtype=np.float64)
        ds = gdal.GetDriverByName('GTiff').Create(str(path), values.shape[1], values.shape[0],
                                               1, gdal.GDT_Float64)
        ds.SetProjection(self.ref.ExportToWkt())
        ds.SetGeoTransform(gt)
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999.)
        band.SetUnitType(unit)
        band.WriteArray(values)
        band = ds = None
        return path

    def basin(self, bounds=(0, 500, 750, 1000)):
        x0, y0, x1, y1 = bounds
        geom = ogr.CreateGeometryFromWkt(
            f'POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')
        return SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),
            crs_wkt=self.ref.ExportToWkt(), area_m2=geom.GetArea(), cell_width=25, cell_height=25)

    def selection(self, analysis, factor=1.2, period=100):
        return dict(factor=factor, period=period, rcp='RCP4.5', horizon='2011-2040',
                    fingerprint=basin_fingerprint(analysis), valid_fraction=1.,
                    sources=[str(self.folder / ('source' + str(t) + '.asc'))
                             for t, _ in cc.period_anchors(period)], edited=False)

    def factor_grid(self, values=((-10, 20),)):
        src = self.raster('official', values)
        path = cc.factor_raster([(str(src), 1.)], self.folder / 'factor.tif',
                               period=100, rcp='RCP4.5', horizon='2011-2040')
        return src, path

    def test_exact_catalogue_keys_and_log_period_interpolation(self):
        names = {cc.cedex_filename(s, h, t) for s in cc.SCENARIOS
                 for h in cc.HORIZONS for t in cc.PERIODS}
        self.assertEqual(len(names), 24)
        self.assertIn('asr45202010', names)
        self.assertIn('asr8520801_3', names)
        self.assertEqual(cc.period_anchors(100), ((100, 1.),))
        anchors = cc.period_anchors(math.sqrt(1000.))
        self.assertEqual([t for t, _ in anchors], [10, 100])
        self.assertAlmostEqual(anchors[0][1], .5)
        self.assertAlmostEqual(anchors[1][1], .5)
        for t in (2, 5, 1001, float('nan')):
            with self.assertRaises(ValueError):
                cc.period_anchors(t)

    def test_percent_and_weighted_intersection(self):
        analysis = self.basin()
        source, path = self.factor_grid()
        before = source.read_bytes()
        result = cc.factor_statistics(analysis, path)
        self.assertAlmostEqual(result['factor'], (0.9*250000 + 1.2*125000)/375000)
        self.assertAlmostEqual(result['valid_fraction'], 1.)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(cc.percent_factor(-10), .9)
        self.assertEqual(cc.percent_factor(0), 1.)
        with self.assertRaises(ValueError):
            cc.percent_factor(-100)

    def test_all_24_real_official_layers_calculate_with_network_blocked(self):
        cache = self.folder / 'unused-online-cache'
        seen = set()
        with patch('urllib.request.urlopen', side_effect=AssertionError('Network forbidden')), \
             patch('socket.create_connection', side_effect=AssertionError('Network forbidden')):
            for rcp in cc.SCENARIOS:
                for horizon in cc.HORIZONS:
                    for period in cc.