"""Selection and validation of a local P₀ raster without any project data."""
import gc
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import QgsApplication
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox

from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
from caumax_consulta.external_po import read_external


class ExternalPoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)
        cls.app.initQgis()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        outline = ogr.CreateGeometryFromWkt(
            'POLYGON ((500000 4500000,500020 4500000,500020 4500020,500000 4500020,500000 4500000))')
        self.basin = SimpleNamespace(geometry_wkb=bytes(outline.ExportToWkb()), crs_wkt=crs.ExportToWkt(),
                                     area_m2=400., cell_width=25., cell_height=25.)

    def raster(self, name, epsg=25830, bands=1, empty=False, rotation=0):
        path = str(self.folder / name)
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(epsg)
        ds = gdal.GetDriverByName('GTiff').Create(path, 2, 2, bands, gdal.GDT_Float32)
        ds.SetProjection(crs.ExportToWkt())
        ds.SetGeoTransform((500000, 10, rotation, 4500020, 0, -10))
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteArray(np.full((2, 2), -9999) if empty else np.array([[0, 10], [20, -9999]]))
        band = ds = None
        return path

    def test_incompatible_inputs(self):
        for name, options in [('crs', dict(epsg=25831)), ('bands', dict(bands=3)),
                              ('empty', dict(empty=True)), ('rotation', dict(rotation=1))]:
            with self.subTest(case=name):
                path = self.raster(name + '.tif', **options)
                with self.assertRaises(ValueError):
                    read_external(self.basin, path, lambda: False, lambda _: None)

    def test_selector_cancel_invalid_valid_restore_switch(self):
        w = BasinHydrologyWidget()
        self.addCleanup(w.deleteLater)
        w.enable_internal_po()
        w.set_analysis(self.basin)
        w.set_po_source('miteco500', user=True)
        check = w.po_source_checks['external']

        def select(path):
            with patch.object(QFileDialog, 'getOpenFileName', return_value=(path, '')):
                check.click()
                for _ in range(500):
                    if w._external_task is None:
                        break
                    QTest.qWait(20)
                self.assertIsNone(w._external_task)

        with patch.object(QMessageBox, 'warning') as warning:
            select('')
            warning.assert_not_called()
            self.assertEqual(w.selected_po_source(), 'miteco500')
            select(self.raster('wrong.tif', epsg=25831))
            warning.assert_called_once()
            self.assertEqual(w.selected_po_source(), 'miteco500')
            self.assertFalse(check.isChecked())
            path = self.raster('umbral.tif')
            select(path)
            warning.assert_called_once()
        state = w.snapshot()
        self.assertEqual(state['po_source'], 'external')
        result = state['p0_result']
        # The zero is valid, while the NoData cell contributes no area.
        self.assertAlmostEqual(result['mean_mm'], 10.)
        self.assertAlmostEqual(result['valid_fraction'], .75)
        self.assertEqual(result['source_path'], path)
        w.set_analysis(self.basin, state=state)
        self.assertTrue(check.isChecked())
        self.assertEqual(w.external_po_path, path)
        # The completed worker may retain an exception traceback with a GDAL handle.
        QTest.qWait(50)
        gc.collect()
        w.po_source_checks['adr100'].click()
        self.assertEqual(w.selected_po_source(), 'adr100')
        self.assertIsNone(w.snapshot()['p0_result'])

