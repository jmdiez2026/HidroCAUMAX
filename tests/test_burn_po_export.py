"""Round-trip checks for the two GeoTIFFs and the Spanish P₀ summary."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal, osr

from caumax_consulta.burn_po_export import save_csv, save_tif


class BurnPoExportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.crs = osr.SpatialReference()
        self.crs.ImportFromEPSG(25830)
        self.gt = (450000, 25, 0, 4600000, 0, -25)

    def raster(self, name, value):
        path = self.root / name
        ds = gdal.GetDriverByName('GTiff').Create(str(path), 2, 1, 1, gdal.GDT_Float32)
        ds.SetProjection(self.crs.ExportToWkt())
        ds.SetGeoTransform(self.gt)
        ds.SetMetadataItem('HIDROCAUMAX_PO_ID', name)
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteArray(np.array([[value, -9999]], dtype=np.float32))
        band = ds = None
        return path

    def test_rasters_are_identical_to_their_sources(self):
        for name, value in [('inicial.tif', 29.4375), ('supervisado.TIFF', 15)]:
            src = self.raster(name, value)
            dest = self.root / ('cañón_' + name)
            save_tif(src, dest)
            self.assertEqual(dest.read_bytes(), src.read_bytes())
            ds = gdal.Open(str(dest))
            self.assertTrue(ds.GetSpatialRef().IsSame(self.crs))
            self.assertEqual(ds.GetGeoTransform(), self.gt)
            self.assertEqual(ds.GetMetadataItem('HIDROCAUMAX_PO_ID'), name)
            self.assertEqual(ds.GetRasterBand(1).GetNoDataValue(), -9999)
            np.testing.assert_array_equal(ds.ReadAsArray(), [[value, -9999]])
            ds = None

    def test_no_truncation_or_partial_copies(self):
        src = self.raster('initial.tif', 18)
        dest = self.raster('other.tif', 20)
        original = dest.read_bytes()
        with self.assertRaises(FileExistsError):
            save_tif(src, dest)
        with self.assertRaises(ValueError):
            save_tif(src, src, overwrite=True)
        with patch('caumax_consulta.burn_po_export.shutil.copyfileobj',
                   side_effect=lambda src, out, **kw: out.write(src.read(1))):
            with self.assertRaises(OSError):
                save_tif(src, dest, overwrite=True)
        self.assertEqual(dest.read_bytes(), original)
        self.assertCountEqual(self.root.iterdir(), [src, dest])
        save_tif(src, dest, overwrite=True)
        self.assertEqual(dest.read_bytes(), src.read_bytes())

    def test_csv_all_zones_tolerance_and_missing_values(self):
        dest = self.root / 'resumen.csv'
        values = dict(area_ha=15, valid_ha=12, coverage_pct=80, initial_mm=34.02,
                      supervised_mm=24.51, difference_mm=-9.51, loss_ha=9, loss_pct=75,
                      stable_ha=3, stable_pct=25, gain_ha=0, gain_pct=0)
        empty = dict.fromkeys(values)
        empty.update(area_ha=3, valid_ha=0, coverage_pct=0)
        zones = {'Cuenca': Mock(), 'Zona quemada': Mock()}
        zones['Cuenca'].stats.return_value = values
        zones['Zona quemada'].stats.return_value = empty
        args = (dest, zones, 0.05, 'IGME-Permeabilidad', ['2026-07-23', '2026-09-08'])
        save_csv(*args)
        self.assertTrue(dest.read_bytes().startswith(b'\xef\xbb\xbf'))
        with dest.open(encoding='utf-8-sig', newline='') as stream:
            header, basin, burned = csv.reader(stream, delimiter=';')
        self.assertIn('P₀ inicial (mm)', header)
        self.assertEqual(basin, ['Cuenca', 'IGME-Permeabilidad', '2026-07-23', '2026-09-08',
                                 '0,05', '15', '12', '80', '34,02', '24,51', '-9,51',
                                 '9', '75', '3', '25', '0', '0'])
        self.assertEqual(burned[0], 'Zona quemada')
        self.assertEqual(burned[8:11], ['', '', ''])
        for zone in zones.values():
            zone.stats.assert_called_once_with(0.05)
        with self.assertRaises(FileExistsError):
            save_csv(*args)
        previous = dest.read_bytes()
        zones['Zona quemada'].stats.side_effect = ValueError('incomplete')
        with self.assertRaises(ValueError):
            save_csv(*args, overwrite=True)
        self.assertEqual(dest.read_bytes(), previous)
        self.assertEqual(list(self.root.iterdir()), [dest])
