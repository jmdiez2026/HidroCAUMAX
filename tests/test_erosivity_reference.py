"""Reference publication uses continuous R values and preserves existing maps."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import numpy as np
from osgeo import gdal

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_map_services as fixture
from qgis.core import QgsRasterLayer
from qgis.PyQt.QtGui import QColor
from caumax_consulta import map_services as maps
from caumax_consulta.erosivity_source import apply_erosivity_style, BLUE_COLORS
from caumax_consulta import erosivity_source as source


class ErosivityReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.ReferenceLayerTests.setUpClass()

    def setUp(self):
        self.fixture = fixture.ReferenceLayerTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.project = self.fixture.project
        self.addCleanup(patch.stopall)
        patch.object(source, '_cache_folder', return_value=Path(self.fixture.temp.name) / 'r-cache').start()

    def test_catalogue_requests_numeric_wcs_and_puts_r_after_optional_local_references(self):
        self.assertIs(maps.REFERENCE_SERVICES[-1], maps.R_SERVICE)
        self.assertEqual(maps.R_SERVICE.identifier, 'INES__FactorR')
        report = maps.load_reference_layers(self.project, services=(maps.R_SERVICE,),
                                            layer_factory=self.fixture.layer_factory)
        self.assertEqual((report.added, report.failed), (1, 0))
        uri, _, provider, _ = self.fixture.requests[-1]
        self.assertEqual(provider, 'gdal')
        descriptor = ET.parse(uri).getroot()
        self.assertEqual(descriptor.findtext('CoverageName'), 'INES__FactorR')
        self.assertEqual(descriptor.findtext('BandType'), 'Float32')
        self.assertEqual(descriptor.findtext('NoDataValue'), '0')
        self.assertNotIn('Niveles', descriptor.findtext('CoverageName'))
        group = self.project.layerTreeRoot().findGroup(maps.ROOT_TITLE)
        r_node = group.children()[-1]
        identifier = r_node.layerId()
        r_node.setItemVisibilityChecked(True)
        # Deliberately complete LUCAS later: R must still be the final layer.
        local = maps._lucas_texture(self.fixture.path)
        maps.load_reference_layers(self.project, services=(local,))
        self.assertEqual(group.children()[-1].layerId(), identifier)
        self.assertTrue(r_node.isVisible())
        self.assertIs(r_node.parent(), group)
        self.assertIn('Ministerio para la Transición Ecológica', r_node.layer().attribution())
        self.assertIn('10²', r_node.layer().metadata().abstract())
        self.assertEqual(r_node.layer().renderer().type(), 'singlebandpseudocolor')
        repeated = maps.load_reference_layers(self.project, services=(maps.R_SERVICE,),
                                              layer_factory=self.fixture.layer_factory)
        self.assertEqual((repeated.added, repeated.existing), (0, 1))
        self.assertTrue(r_node.isVisible())

    def test_actual_r_extrema_make_a_light_to_dark_blue_continuous_ramp_without_io(self):
        path = Path(self.fixture.path)
        original = path.read_bytes()
        layer = QgsRasterLayer(str(path), 'R de la cuenca', 'gdal')
        with patch.object(layer.dataProvider(), 'bandStatistics', side_effect=AssertionError('No raster statistics in UI')):
            apply_erosivity_style(layer, limits=(17.25, 421.5))
        renderer = layer.renderer()
        self.assertEqual((renderer.classificationMin(), renderer.classificationMax()), (17.25, 421.5))
        colors = renderer.shader().rasterShaderFunction()
        items = colors.colorRampItemList()
        self.assertEqual((items[0].value, items[-1].value), (17.25, 421.5))
        self.assertEqual((items[0].color.name(), items[-1].color.name()), (BLUE_COLORS[0], BLUE_COLORS[-1]))
        self.assertGreater(items[0].color.lightness(), items[-1].color.lightness())
        self.assertTrue(colors.legendSettings().useContinuousLegend())
        self.assertEqual(path.read_bytes(), original)

    def test_constant_valid_zero_r_uses_one_real_value_and_does_not_invent_classes(self):
        layer = QgsRasterLayer(self.fixture.path, 'R uniforme', 'gdal')
        apply_erosivity_style(layer, limits=(0, 0))
        colors = layer.renderer().shader().rasterShaderFunction()
        self.assertEqual(len(colors.colorRampItemList()), 1)
        self.assertEqual(colors.colorRampItemList()[0].value, 0)
        self.assertFalse(colors.legendSettings().useContinuousLegend())

    def test_wcs_descriptor_is_not_mistaken_for_a_local_basin_tiff(self):
        path = source.reference_descriptor()
        layer = QgsRasterLayer(self.fixture.path, 'R', 'gdal')
        layer.setCustomProperty(maps.SERVICE_PROPERTY, source.SOURCE_SERVICE_ID)
        layer.setCustomProperty(maps.LAYER_PROPERTY, source.SOURCE_LAYER_ID)
        layer.setCustomProperty('HidroCAUMAX/r_source_product', source.SOURCE_PRODUCT)
        self.project.addMapLayer(layer)
        with patch.object(layer, 'source', return_value=str(path)):
            self.assertEqual(source.source_path({}, self.project), '')

    def test_initial_private_qml_disables_automatic_contrast_before_blue_sampling(self):
        descriptor = source.reference_descriptor()
        default = descriptor.with_suffix('.qml')
        self.assertTrue(default.is_file())
        # Exercise QGIS's standard sidecar loading using an offline raster,
        # rather than making an ordinary unit test contact the WCS service.
        local = Path(self.fixture.path)
        local.with_suffix('.qml').write_bytes(default.read_bytes())
        layer = QgsRasterLayer(str(local), 'R numérico INES', 'gdal')
        self.assertTrue(layer.isValid())
        self.assertEqual(int(layer.renderer().contrastEnhancement().contrastEnhancementAlgorithm()), 0)
        apply_erosivity_style(layer, limits=(1, 400.5))
        self.assertEqual(layer.renderer().type(), 'singlebandpseudocolor')
        self.assertEqual(layer.renderer().classificationMax(), 400.5)

    def test_nodata_zero_is_transparent_and_r_above_255_keeps_its_real_value(self):
        path = Path(self.fixture.temp.name) / 'continuous_r.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), 2, 1, 1, gdal.GDT_Float32)
        dataset.SetProjection(source._reference().ExportToWkt())
        dataset.SetGeoTransform((400000, 25, 0, 4500000, 0, -25))
        dataset.GetRasterBand(1).SetNoDataValue(0)
        dataset.GetRasterBand(1).WriteArray(np.array([[0, 400.5]], dtype=np.float32))
        dataset = None
        layer = QgsRasterLayer(str(path), 'R numérico', 'gdal')
        apply_erosivity_style(layer, limits=(0, 400.5))
        data = layer.dataProvider().block(1, layer.extent(), 2, 1)
        self.assertEqual(data.value(0, 1), 400.5)
        self.assertTrue(data.isNoData(0, 0))
        rendered = layer.renderer().block(1, layer.extent(), 2, 1)
        self.assertEqual(QColor.fromRgba(rendered.color(0, 0)).alpha(), 0)
        self.assertEqual(QColor.fromRgba(rendered.color(0, 1)).name(), BLUE_COLORS[-1])

    def test_sampled_range_excludes_all_real_mosaic_sentinels_and_keeps_blue_precision(self):
        path = Path(self.fixture.temp.name) / 'mosaic_r.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), 6, 1, 1, gdal.GDT_Float32)
        dataset.SetProjection(source._reference().ExportToWkt())
        dataset.SetGeoTransform((400000, 25, 0, 4500000, 0, -25))
        dataset.GetRasterBand(1).SetNoDataValue(0)
        values = np.array([[0, -3, -3.4028230607370965e38, np.nan, 17.25, 783.7035]], dtype=np.float32)
        dataset.GetRasterBand(1).WriteArray(values)
        dataset = None
        layer = QgsRasterLayer(str(path), 'R numérico INES', 'gdal')
        # This is the same bounded statistics path used by the national WCS.
        # Its range used to fail because the mosaic's extra NoData was negative.
        apply_erosivity_style(layer)
        low, high = layer.customProperty('HidroCAUMAX/r_display_range')
        self.assertEqual(low, 17.25)
        self.assertEqual(high, float(values[0, 5]))
        rendered = layer.renderer().block(1, layer.extent(), 6, 1)
        for column in range(4):
            self.assertEqual(QColor.fromRgba(rendered.color(0, column)).alpha(), 0)
        self.assertEqual(QColor.fromRgba(rendered.color(0, 4)).name(), BLUE_COLORS[0])
        self.assertEqual(QColor.fromRgba(rendered.color(0, 5)).name(), BLUE_COLORS[-1])
        count = len(layer.dataProvider().userNoDataValues(1))
        apply_erosivity_style(layer, limits=(low, high))
        self.assertEqual(len(layer.dataProvider().userNoDataValues(1)), count)


if __name__ == '__main__':
    unittest.main()
