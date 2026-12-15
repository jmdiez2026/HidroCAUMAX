"""Map-cell values in native coordinates, checked against rendered Qt/GDAL pixels."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import gdal, osr
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsApplication, QgsPalettedRasterRenderer, QgsPointXY, QgsRasterLayer,
                       QgsRasterTransparency, QgsSingleBandGrayRenderer)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.layer_hover_raster import raster_lines
from caumax_consulta.terrain_raster_products import PRODUCTS


class RasterReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.center = QgsPointXY(105, 195)

    def layer(self, value=4, *, name='capa', unit='', scale=None, alpha=False, metadata=None):
        path = self.folder / (name + '.tif')
        ds = gdal.GetDriverByName('GTiff').Create(str(path), 3, 2, 2 if alpha else 1, gdal.GDT_Float64)
        ds.SetGeoTransform((100., 10., 0., 200., 0., -10.))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        ds.SetProjection(crs.ExportToWkt())
        ds.SetMetadata(metadata or {})
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999.)
        band.SetUnitType(unit)
        if scale:
            band.SetScale(scale)
            band.SetOffset(30.)
        band.WriteArray(np.array([[value, -9999., 7.], [0., 1., 6.]]))
        if alpha:
            ds.GetRasterBand(2).WriteArray(np.array([[255., 255., 0.], [255., 255., 255.]]))
        band = ds = None
        layer = QgsRasterLayer(str(path), name, 'gdal')
        self.assertTrue(layer.isValid())
        renderer = QgsSingleBandGrayRenderer(layer.dataProvider(), 1)
        if alpha:
            renderer.setAlphaBand(2)
        layer.setRenderer(renderer)
        return layer

    def text(self, layer, point=None):
        lines = raster_lines(layer, point or self.center)
        self.assertLessEqual(len(lines), 3)
        self.assertTrue(all(0 < len(line) <= 55 for line in lines))
        return ' '.join(lines)

    def test_scale_offset_nodata_zero_and_fringe(self):
        layer = self.layer(12.5, scale=2., alpha=True)
        layer.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'pd')
        layer.setCustomProperty('HidroCAUMAX/return_period', 25)
        self.assertEqual(self.text(layer), 'Pd (25 años) = 55 mm')
        for x in (95, 115, 125, 130, 155):
            self.assertFalse(self.text(layer, QgsPointXY(x, 195)))
        layer.renderer().setAlphaBand(-1)
        self.assertIn('44 mm', self.text(layer, QgsPointXY(125, 195)))
        layer.renderer().setOpacity(0.)
        self.assertFalse(self.text(layer))
        self.assertFalse(raster_lines(QgsRasterLayer(), self.center))
        self.assertFalse(raster_lines(None, self.center))

    def test_rendered_transparency_and_zero_is_valid(self):
        layer = self.layer()
        layer.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'po500')
        self.assertEqual(self.text(layer, QgsPointXY(105, 185)), 'Po = 0 mm')
        transparency = QgsRasterTransparency()
        transparency.initializeTransparentPixelList(4)
        layer.renderer().setRasterTransparency(transparency)
        self.assertFalse(self.text(layer))
        self.assertIn('7 mm', self.text(layer, QgsPointXY(125, 195)))
        renderer = QgsPalettedRasterRenderer(layer.dataProvider(), 1, [
            QgsPalettedRasterRenderer.Class(4, QColor(22, 33, 55, 0), 'invisible'),
            QgsPalettedRasterRenderer.Class(7, QColor('#771122'), 'visible')])
        layer.setRenderer(renderer)
        self.assertFalse(self.text(layer))
        self.assertFalse(self.text(layer, QgsPointXY(105, 185)))
        self.assertTrue(self.text(layer, QgsPointXY(125, 195)))

    def test_all_terrain_products_and_degree_units(self):
        layer = self.layer()
        expected = {'slope': '4 %', 'tri': '4 m', 'tpi': '4 m', 'profile_curvature': '4 m⁻¹',
                    'plan_curvature': '4 m⁻¹', 'geomorphons': '4 · Hombro', 'direction': '4 · Sur',
                    'accumulation': '4 celdas aportantes', 'hillshade': 'Iluminación = 4'}
        self.assertEqual(set(expected), set(PRODUCTS))
        for key, text in expected.items():
            with self.subTest(key=key):
                layer.setCustomProperty('HidroCAUMAX/terrain_raster_product', key)
                self.assertIn(text, self.text(layer))
        slope = self.layer(2.567, unit='degree', name='renombrada')
        slope.setCustomProperty('HidroCAUMAX/terrain_raster_product', 'slope')
        self.assertIn('2,567 °', self.text(slope))

    def test_dem_shading_exposes_elevation_and_d8_encoding(self):
        layer = self.layer(2)
        layer.setCustomProperty('hidrocaumax/dem_display_role', 'hillshade')
        self.assertIn('Cota = 2 m', self.text(layer))
        layer.removeCustomProperty('hidrocaumax/dem_display_role')
        layer.setCustomProperty('HidroCAUMAX/drainage_role', 'directions')
        self.assertIn('2 · Sureste', self.text(layer))
        tau = self.layer(2, name='exportado', metadata={
            'HIDROCAUMAX_PRODUCT': 'FLOW_DIRECTION', 'FLOW_DIRECTION_ENCODING': 'TAUDEM_D8'})
        self.assertIn('2 · Noreste', self.text(tau))

    def test_hydrology_and_reference_layers(self):
        layer = self.layer(1.25)
        for key, text in (('po', '1,25 mm'), ('po_internal', '1,25 mm'), ('po500', '1,25 mm'),
                          ('k', 'I1/Id = 1,25'), ('ccc', '1,25 Cambio = 25 %'), ('r', 'R = 1,25 10²')):
            with self.subTest(key=key):
                layer.setCustomProperty('HidroCAUMAX/hydrology_clipped', key)
                self.assertIn(text, self.text(layer))
        self.assertFalse(self.text(self.layer(99999, name='q2')))
        for stem, text in (('mdt', '4 m'), ('i1id', 'I1/Id = 4'), ('p0', 'Po = 4 mm'),
                           ('dir', '4 · Sur'), ('q100', '100 años) = 4 m³/s'), ('t500', '500 años) = 4 mm')):
            with self.subTest(stem=stem):
                self.assertIn(text, self.text(self.layer(name=stem)))

    def test_hysogs_and_agroclimate_classes(self):
        layer = self.layer(13)
        layer.setCustomProperty('HidroCAUMAX/soil_basin_clip', 'groups')
        self.assertIn('Grupo hidrológico C/D', self.text(layer))
        other = self.layer(4, name='otra')
        other.setCustomProperty('HidroCAUMAX/agroclimate_basin_clip', 'temperature_mean')
        self.assertIn('4 °C', self.text(other))
        other.setCustomProperty('HidroCAUMAX/agroclimate_basin_clip', 'temperature_min')
        other.setRenderer(QgsPalettedRasterRenderer(other.dataProvider(), 1, [
            QgsPalettedRasterRenderer.Class(4, QColor('#335588'), '< -5')]))
        self.assertEqual(self.text(other), 'Clase 4 · < -5 °C')
        other.setCustomProperty('HidroCAUMAX/agroclimate_basin_clip', 'papadakis')
        self.assertNotIn('°C', self.text(other))

    def test_internal_po_materialized_view_reuses_only_verified_classes(self):
        from unittest.mock import patch
        import test_internal_po as raster_fixtures
        from caumax_consulta.crop_buffer_view import build_buffer_view
        from caumax_consulta.project_map import _raster_path

        case = raster_fixtures.InternalPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.configure(5, boundary=(1, 1, 5, 5))
        case.uses = case.clc(('211', case.land), outer=(('312', (0, 0, 6, 6)),))
        result = case.compute(buffer_metres=5)
        grid = case.edit_grid(case.target, 5)
        clip = case.target.with_suffix('.clip.tif')
        with patch('caumax_consulta.boundary_layers.storage_directory', return_value=case.folder):
            vrt, _ = build_buffer_view(clip, case.analysis.geometry_wkb, case.wkt)
        path = _raster_path(vrt, self.folder)
        layer = QgsRasterLayer(str(path), 'Po', 'gdal')
        self.assertTrue(layer.isValid())
        for key, value in (('hydrology_clipped', 'po_internal'), ('project_original_id', 'copied'),
                           ('hydrology_clip_path', str(clip)), ('hydrology_buffer_band', 2),
                           ('hydrology_basin_fingerprint', grid.fingerprint)):
            layer.setCustomProperty('HidroCAUMAX/' + key, value)
        state = dict(basin_fingerprint=grid.fingerprint, po_internal_result=result['stats'],
                     po_internal_info=dict(rows=result['rows']))
        point = QgsPointXY(case.origin[0]+7.5, case.origin[1]-7.5)
        edge = QgsPointXY(case.origin[0]+2.5, case.origin[1]-2.5)
        layer.renderer().setAlphaBand(2)
        self.assertFalse(raster_lines(layer, edge, state))
        text = ' '.join(raster_lines(layer, point, state))
        for detail in ('Grupo hidrológico C', 'Po = 14 mm', '21100', 'Pendiente < 3 %',
                       'Laboreo R/N', '25 m²', '100 %'):
            self.assertIn(detail, text)
        self.assertIn('21100', ' '.join(raster_lines(layer, point)))
        layer.renderer().setAlphaBand(-1)
        self.assertIn('Franja exterior', ' '.join(raster_lines(layer, edge, state)))
        state['basin_fingerprint'] = 'another basin'
        self.assertNotIn('21100', ' '.join(raster_lines(layer, point, state)))
