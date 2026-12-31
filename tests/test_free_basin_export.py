"""Export an off-centre click without a cell from the CAUMAX drainage network."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import gdal
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsProject,
                       QgsVariantUtils, QgsVectorLayer)

from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.caumax_bridge import NativeQuery
from caumax_consulta.course_layers import CourseLayers
from caumax_consulta.smooth_export import basin_geometry, choose_export_destination, smoothed_geometry
from caumax_consulta.terrain import analyze_basin
from caumax_consulta.watershed_export import make_layer


class FreeBasinExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        crs = QgsCoordinateReferenceSystem('EPSG:25830')
        row, col = np.indices((6, 6))
        directions = np.zeros_like(row)
        directions[1:5, 1:5] = [1, 4, 16, 16]
        for name, grid, dtype in [('mdt', 100 + abs(col - 2) - row, gdal.GDT_Float32),
                                  ('d8', directions, gdal.GDT_Byte)]:
            ds = gdal.GetDriverByName('GTiff').Create(str(self.root / (name + '.tif')), 6, 6, 1, dtype)
            ds.SetProjection(crs.toWkt())
            ds.SetGeoTransform((400000., 5., 0., 4650000., 0., -5.))
            ds.GetRasterBand(1).WriteArray(grid)
            ds = None
        q = self.query = NativeQuery(None, None, 400011.75, 4649978.25, crs,
            str(self.root / 'd8.tif'), str(self.root / 'mdt.tif'), 'Cierre libre', source_kind='free_basin')
        self.analysis = analyze_basin(q.directions_path, q.dem_path, q.x, q.y)
        self.original = basin_geometry(self.analysis)

    def check_fields(self, layer):
        self.assertTrue(layer.isValid())
        feature = next(layer.getFeatures())
        self.assertEqual(feature['ORIGEN'], 'Cierre libre')
        self.assertEqual((feature['X_CLIC'], feature['Y_CLIC']), (self.query.x, self.query.y))
        self.assertEqual((feature['X_CIERRE'], feature['Y_CIERRE']), (400012.5, 4649977.5))
        self.assertEqual((feature['FILA_MDT'], feature['COL_MDT']), (5, 3))
        self.assertNotIn('FILA_Q', layer.fields().names())
        self.assertTrue(all(QgsVariantUtils.isNull(feature[k]) for k in ('Q_M3S', 'T_ANOS')))
        self.assertIsNone(self.query.cell)

    def test_project_save_sidecars(self):
        dem = gdal.Open(self.query.dem_path, gdal.GA_Update)
        dem.GetRasterBand(1).WriteArray(np.array([[95.]], dtype=np.float32), 1, 3)
        dem = None
        analysis = analyze_basin(self.query.directions_path, self.query.dem_path, self.query.x, self.query.y)
        for enabled, minimum in ((True, 96.), (False, 95.)):
            dialog = SimpleNamespace(analysis=analysis, query=self.query, preview_geometries={},
                                     hypsometry_widget=SimpleNamespace(use_outlet_minimum=enabled),
                                     smoothing_degree=SimpleNamespace(value=lambda: 1))
            directory = self.root / str(enabled)
            directory.mkdir()
            with patch('caumax_consulta.improved_storage.generated_layers_directory', return_value=directory):
                saved, errors = BasinDialog._export_consultation_layers(dialog)
            self.assertEqual(errors, [])
            self.assertEqual(len(saved), 2)
            path = next(directory.glob('Divisoria_libre_*_MDT5.shp'))
            layer = QgsVectorLayer(str(path), 'Divisoria', 'ogr')
            self.check_fields(layer)
            self.assertEqual(next(layer.getFeatures())['ZMIN_M'], minimum)

    def test_original_and_smoothed_geopackage(self):
        geometries = {'original': self.original, 'suavizada': smoothed_geometry(self.original, 2)}
        with patch('caumax_consulta.improved_storage.generated_layers_directory', return_value=self.root), \
                patch('caumax_consulta.smooth_export.QFileDialog.getSaveFileName',
                      return_value=(str(self.root / 'divide.gpkg'), 'GeoPackage (*.gpkg)')) as choose:
            layers = choose_export_destination(None, self.analysis, self.query, geometries, 2)
        self.assertIn('Divisoria_libre_', choose.call_args.args[2])
        self.assertEqual(len(layers), 2)
        for layer in layers:
            self.check_fields(layer)
            self.assertIn('cierre libre', layer.name())
            feature = next(layer.getFeatures())
            self.assertAlmostEqual(feature.geometry().area(), geometries[feature['GEOM_TIPO']].area())

    def test_missing_dem_preserves_geometry_and_native_checks(self):
        missing = replace(self.query, dem_path='')
        layer = make_layer(self.analysis, missing)
        feature = next(layer.getFeatures())
        self.assertTrue(QgsVariantUtils.isNull(feature['FILA_MDT']))
        self.assertAlmostEqual(feature.geometry().area(), self.analysis.area_m2)
        for kind, field in [('caumax_raster', 'FILA_Q'), ('rational', 'FILA_MDT')]:
            native = replace(self.query, source_kind=kind, period=10, flow=3.)
            with self.assertRaisesRegex(ValueError, 'fila y la columna'):
                make_layer(self.analysis, native)
            native = replace(native, cell=SimpleNamespace(row=20, col=8))
            layer = make_layer(self.analysis, native)
            feature = next(layer.getFeatures())
            self.assertEqual((feature[field], feature['Q_M3S'], feature['T_ANOS']), (21, 3., 10))

    def test_course_label_is_the_actual_dem_cell(self):
        controller = CourseLayers(None)
        self.addCleanup(controller.remove)
        layers = controller.update(self.analysis, self.query)
        group = QgsProject.instance().layerTreeRoot().findLayer(layers['main'].id()).parent()
        self.assertIn('celda MDT 5,3 · cierre libre', group.name())
        self.assertIn('Y=4649977.5', group.name())
