"""Reference-layer lifecycle with actual QGIS projects, trees and task threads."""
from dataclasses import replace
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from osgeo import gdal, osr
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QEventLoop, QThread, QTimer
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsDataSourceUri,
                       QgsProject, QgsRasterLayer, QgsRectangle, QgsVectorLayer, QgsLayerTreeGroup)
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapCanvas, QgsMessageBar

from caumax_consulta.delineation_cleanup import clear_delineation_layers
from caumax_consulta import map_services as maps
from caumax_consulta.po_style import PO_GRADUAL_STOPS


class ReferenceLayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'reference.tif')
        dataset = gdal.GetDriverByName('GTiff').Create(self.path, 2, 2, 1, gdal.GDT_Byte)
        dataset.SetGeoTransform((400000, 25, 0, 4500000, 0, -25))
        crs = osr.SpatialReference(); crs.ImportFromEPSG(25830)
        dataset.SetProjection(crs.ExportToWkt()); dataset.GetRasterBand(1).Fill(1)
        dataset = None
        self.project = QgsProject()
        self.project.setCrs(QgsCoordinateReferenceSystem('EPSG:4326'))
        self.addCleanup(self.project.clear)
        self.total = sum(len(service.layers) for service in maps.WMS_SERVICES)
        self.requests = []

    def layer_factory(self, uri, title, provider):
        self.requests.append((uri, title, provider, QThread.currentThread()))
        return QgsRasterLayer(self.path, title, 'gdal')

    def private_po_service(self, service):
        source = service.path
        path = Path(self.temp.name) / source.name
        shutil.copyfile(source, path)
        auxiliary = source.with_suffix(source.suffix + '.aux.xml')
        # Preserve the shipped 100 m provider statistics in its test copy.
        if service is maps.PO_SERVICE and auxiliary.is_file():
            shutil.copyfile(auxiliary, path.with_suffix(path.suffix + '.aux.xml'))
        return replace(service, path=path)

    def tearDown(self):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_bundled_po_is_last_local_offline_layer_and_kept_on_repeat(self):
        self.assertTrue(maps.PO_SERVICE.path.is_file())
        self.assertEqual([service for service in maps.REFERENCE_SERVICES
                          if isinstance(service, maps.LocalRasterServiceSpec)][-1], maps.PO_SERVICE)
        service = self.private_po_service(maps.PO_SERVICE)
        self.load()
        report = maps.load_reference_layers(self.project, services=(service,))
        self.assertEqual((report.added, report.failed), (1, 0))
        root, _ = self.groups()
        node = root.children()[-1]
        layer = node.layer()
        self.assertEqual(layer.name(), 'Po España (CLC2000) 100mx100m · AdrLBallesteros')
        self.assertEqual(layer.providerType(), 'gdal')
        self.assertEqual(layer.crs().authid(), 'EPSG:25830')
        self.assertEqual((layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()), (100, 100))
        self.assertFalse(node.isVisible())
        self.assertEqual(Path(layer.source()), service.path)
        renderer=layer.renderer()
        self.assertEqual(renderer.type(),'singlebandpseudocolor')
        self.assertEqual(layer.customProperty('HidroCAUMAX/po_true_range_mm'), [0, 152])
        low, high = layer.customProperty('HidroCAUMAX/po_display_range_mm')
        self.assertLess(0, low)
        self.assertLess(low, high)
        self.assertLess(high, 152)
        self.assertEqual((renderer.classificationMin(), renderer.classificationMax()), (low, high))
        colors=renderer.shader().rasterShaderFunction()
        self.assertEqual(len(colors.colorRampItemList()), PO_GRADUAL_STOPS)
        self.assertEqual(colors.colorRampItemList()[0].color.name(), '#f2e8d3')
        self.assertEqual(colors.colorRampItemList()[-1].color.name(), '#526c55')
        self.assertTrue(colors.legendSettings().useContinuousLegend())
        node.setItemVisibilityChecked(True)
        report = maps.load_reference_layers(self.project, services=(service,))
        self.assertEqual((report.added, report.existing), (0, 1))
        self.assertTrue(node.isVisible())
        self.assertEqual(clear_delineation_layers(self.project), 0)

    def test_caumax_po_is_an_independent_offline_reference_and_upgrades_open_groups(self):
        self.assertIn(maps.PO_CAUMAX_SERVICE, maps.REFERENCE_SERVICES)
        official_source = self.private_po_service(maps.PO_CAUMAX_SERVICE)
        fine_source = self.private_po_service(maps.PO_SERVICE)
        canvas = QgsMapCanvas()
        self.addCleanup(canvas.close)
        original_crs = QgsCoordinateReferenceSystem('EPSG:4326')
        canvas.setDestinationCrs(original_crs)
        canvas.setExtent(QgsRectangle(-4.9, 41.5, -4.5, 41.8))
        original_extent = QgsRectangle(canvas.extent())
        loader = maps.ReferenceLayerLoader(SimpleNamespace(mapCanvas=lambda: canvas),
                                           project=self.project, services=(official_source, fine_source))
        self.addCleanup(loader.dispose)
        with patch.object(maps, 'PO_CAUMAX_SERVICE', official_source):
            self.assertFalse(loader.add_bundled_po500_to_existing_group())
        self.assertFalse(self.project.layerTreeRoot().findGroup(maps.ROOT_TITLE))

        maps.load_reference_layers(self.project, services=(fine_source,))
        group = self.project.layerTreeRoot().findGroup(maps.ROOT_TITLE)
        fine = group.children()[0]
        fine.setItemVisibilityChecked(True)
        with patch.object(maps, 'PO_CAUMAX_SERVICE', official_source):
            self.assertTrue(loader.add_bundled_po500_to_existing_group())
        self.assertIs(self.project.layerTreeRoot().findGroup(maps.ROOT_TITLE), group)
        self.assertTrue(fine.itemVisibilityChecked())
        official = next(node for node in group.findLayers()
                        if node.layer().customProperty(maps.SERVICE_PROPERTY) == official_source.service_id)
        layer = official.layer()
        self.assertEqual(layer.name(), 'Po España (CLC2000) 500mx500v MITECO')
        self.assertEqual(layer.providerType(), 'gdal')
        self.assertEqual(layer.crs().authid(), 'EPSG:25830')
        self.assertEqual((layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()), (500, 500))
        self.assertEqual(Path(layer.source()), official_source.path)
        self.assertIn('CEDEX', layer.attribution())
        self.assertFalse(official.itemVisibilityChecked())
        self.assertFalse(official.isExpanded())
        with patch.object(maps, 'PO_CAUMAX_SERVICE', official_source):
            self.assertFalse(loader.add_bundled_po500_to_existing_group())
        repeated = maps.load_reference_layers(self.project, services=(official_source,))
        self.assertEqual((repeated.added, repeated.existing, repeated.failed), (0, 1, 0))
        self.assertEqual(len(group.findLayers()), 2)
        self.assertEqual(self.project.crs(), original_crs)
        self.assertEqual(canvas.mapSettings().destinationCrs(), original_crs)
        self.assertEqual(canvas.extent(), original_extent)

    def test_flood_extents_follow_aemet_exact_titles_off_and_distinct_endpoints(self):
        service = maps.FLOOD_EXTENT_SERVICE
        services = (maps.AEMET_SERVICE, service, maps.WMS_SERVICES[0])
        # Simulate a different completion order, then insert AEMET above.
        maps.load_reference_layers(self.project, services=services[1:], layer_factory=self.layer_factory)
        maps.load_reference_layers(self.project, services=services, layer_factory=self.layer_factory,
            station_factory=lambda title, cancelled: QgsVectorLayer('Point?crs=EPSG:4326', title, 'memory'))
        root, groups = self.groups()
        self.assertEqual(list(groups), ['aemet', 'snczi_extent', 'snczi'])
        self.assertEqual(groups['snczi_extent'].name(), 'Extensión zonas inundables')
        self.assertEqual([node.name() for node in groups['snczi_extent'].children()], [
            'Z.I con alta probabilidad (T=10)', 'Z.I. de inundación frecuente (T=50)',
            'Z.I. probabilidad media u ocasional (T=100)',
            'Z.I. con probabilidad baja o excepcional (T=500)'])
        self.assertFalse(any(node.isVisible() for node in root.findLayers()))
        for period, spec in zip((10, 50, 100, 500), service.layers):
            uri = QgsDataSourceUri(); uri.setEncodedUri(maps.build_wms_uri(service, spec))
            self.assertEqual(uri.param('layers'), f'Zi_laminas_q{period}')
            self.assertEqual(uri.param('styles'), f'Zi_laminas_q{period}_estilo')
            self.assertTrue(uri.param('url').endswith(f'/Zi_laminas_q{period}/wms'))

    def test_unavailable_extent_does_not_skip_other_return_period_endpoints(self):
        def factory(uri, title, provider):
            decoded = QgsDataSourceUri(); decoded.setEncodedUri(uri)
            return (QgsRasterLayer('/absent.tif', title, 'gdal')
                if decoded.param('layers') == 'Zi_laminas_q10' else self.layer_factory(uri, title, provider))
        report = maps.load_reference_layers(self.project, services=(maps.FLOOD_EXTENT_SERVICE,), layer_factory=factory)
        self.assertEqual((report.added, report.failed), (3, 1))

    def test_legacy_soilgrids_do_not_block_loading_references(self):
        self.assertNotIn('soilgrids', [service.service_id for service in maps.REFERENCE_SERVICES])
        root = self.project.layerTreeRoot().addGroup(maps.ROOT_TITLE)
        root.setCustomProperty(maps.ROOT_PROPERTY, 'v1')
        soil = root.addGroup('SoilGrids · Textura superficial (0–5 cm)')
        soil.setCustomProperty(maps.SERVICE_PROPERTY, 'soilgrids')
        legacy = QgsRasterLayer(self.path, 'Arena · 0–5 cm (g/kg)', 'gdal')
        legacy.setCustomProperty(maps.SERVICE_PROPERTY, 'soilgrids')
        legacy.setCustomProperty(maps.LAYER_PROPERTY, 'sand')
        legacy_id = legacy.id()
        self.project.addMapLayer(legacy, False)
        soil.addLayer(legacy)
        # A manually added layer with the same name is independent.
        manual = QgsRasterLayer(self.path, legacy.name(), 'gdal')
        self.project.addMapLayer(manual)
        loader = self.make_loader()
        self.assertFalse(loader.has_references)
        with patch.object(maps.QgsApplication, 'taskManager',
                          return_value=SimpleNamespace(addTask=Mock())):
            self.assertTrue(loader.toggle())
        self.assertEqual(len(loader._tasks), 1)
        for task in tuple(loader._tasks):
            self.assertTrue(task.run())
            task.finished(True)
        self.assertIsNone(self.project.mapLayer(legacy_id))
        self.assertIsNone(root.findGroup('SoilGrids · Textura superficial (0–5 cm)'))
        self.assertIs(self.project.mapLayer(manual.id()), manual)
        self.assertEqual([layer.customProperty(maps.SERVICE_PROPERTY)
                          for layer in maps.reference_layers(self.project)], ['corine', 'corine'])

    def test_hysogs_keeps_an_original_geotiff_palette(self):
        dataset = gdal.Open(self.path, gdal.GA_Update)
        band = dataset.GetRasterBand(1)
        palette = gdal.ColorTable()
        palette.SetColorEntry(1, (52, 18, 106, 255))
        palette.SetColorEntry(2, (101, 193, 230, 255))
        band.SetColorTable(palette)
        band = dataset = None

        service = maps._hysogs_original(self.path)
        report = maps.load_reference_layers(self.project, services=(service,))
        self.assertEqual((report.added, report.failed), (1, 0))
        layer = maps.soil_reference_layer(self.project, 'groups')
        self.assertIsNotNone(layer)
        self.assertEqual(maps.soil_reference_path(self.project, 'groups'), Path(self.path))
        self.assertEqual(layer.renderer().type(), 'paletted')
        classes = {int(entry.value): entry.color.getRgb()
                   for entry in maps.hysogs_style_classes(layer)}
        self.assertEqual(classes[1], (52, 18, 106, 255))
        self.assertEqual(classes[2], (101, 193, 230, 255))

    def test_lucas_local_texture_replacement_and_reload_keep_data_and_preference(self):
        loader = self.make_loader()
        loader.services = (maps.HYSOGS_SERVICE,)
        loader.layer_factory = lambda uri, title, provider: (
            QgsRasterLayer(uri, title, provider) if provider == 'gdal'
            else self.layer_factory(uri, title, provider))
        settings = {}
        qsettings = Mock()
        qsettings.setValue.side_effect = settings.__setitem__
        qsettings.value.side_effect = lambda key, default, **kwargs: settings.get(key, default)
        current_source = Path(self.path)
        replacement_source = current_source.with_name('lucas-replacement.tif')
        replacement_source.write_bytes(current_source.read_bytes())
        expected = replacement_source.read_bytes()

        def loaded_texture():
            return next(layer for layer in maps.reference_layers(self.project)
                        if layer.customProperty(maps.SERVICE_PROPERTY) == 'lucas_texture')

        maps.load_reference_layers(self.project, services=loader.services, layer_factory=loader.layer_factory)
        with patch.object(maps, 'QgsSettings', return_value=qsettings):
            self.assertTrue(loader.add_lucas_texture(current_source))
            layer = loaded_texture()
            first_id = layer.id()
            node = self.project.layerTreeRoot().findLayer(first_id)
            root, _ = self.groups()
            self.assertIs(node.parent(), root)
            self.assertFalse(node.isVisible())
            self.assertEqual(layer.name(), maps.LUCAS_TEXTURE_TITLE)
            self.assertEqual(Path(settings[maps._LUCAS_TEXTURE_SETTING]), current_source)
            self.assertIn('LUCAS', layer.metadata().abstract())
            node.setItemVisibilityChecked(True)
            self.assertTrue(loader.add_lucas_texture(current_source))
            self.assertEqual(loaded_texture().id(), first_id)
            self.assertTrue(loader.add_lucas_texture(replacement_source))
            replacement_id = loaded_texture().id()
            self.assertIsNone(self.project.mapLayer(first_id))
            self.assertTrue(self.project.layerTreeRoot().findLayer(replacement_id).isVisible())
            self.assertFalse(loader.add_lucas_texture(current_source.with_name('missing.tif')))
            self.assertEqual(loaded_texture().id(), replacement_id)
            self.assertEqual(Path(settings[maps._LUCAS_TEXTURE_SETTING]), replacement_source)
            self.assertEqual(loader.remove(), 2)
            self.assertEqual(replacement_source.read_bytes(), expected)
            with patch.object(maps.QgsApplication, 'taskManager',
                              return_value=SimpleNamespace(addTask=Mock())):
                self.assertTrue(loader.load())
            for task in tuple(loader._tasks):
                self.assertTrue(task.run())
                task.finished(True)
        restored = loaded_texture()
        self.assertEqual(Path(restored.source()), replacement_source)
        self.assertNotEqual(restored.id(), replacement_id)
        self.assertFalse(self.project.layerTreeRoot().findLayer(restored.id()).isVisible())
        self.assertEqual(replacement_source.read_bytes(), expected)

    def load(self, **kwargs):
        return maps.load_reference_layers(self.project, services=maps.WMS_SERVICES, layer_factory=self.layer_factory, **kwargs)

    def groups(self):
        root = next(group for group in self.project.layerTreeRoot().findGroups()
                    if group.customProperty(maps.ROOT_PROPERTY, '') == 'v1')
        return root, {group.customProperty(maps.SERVICE_PROPERTY): group for group in root.children()}

    def test_encoded_server_names_styles_and_nested_url_survive_uri(self):
        agro = next(service for service in maps.WMS_SERVICES if service.service_id == 'agroclima')
        spec = next(layer for layer in agro.layers if layer.layer_id == 'papadakis')
        service = replace(agro, url=agro.url + '?token=a+b&language=es')
        encoded = maps.build_wms_uri(service, spec)
        uri = QgsDataSourceUri(); uri.setEncodedUri(encoded)
        self.assertEqual(uri.param('url'), service.url)
        self.assertEqual(uri.param('layers'), 'Clasificación climáticos')
        self.assertEqual(uri.param('styles'), 'Agricultura_ClimaticosClasificacion')
        self.assertEqual(uri.param('format'), 'image/png')
        self.assertEqual(uri.param('crs'), 'EPSG:25830')
        flood = next(service for service in maps.WMS_SERVICES if service.service_id == 'snczi')
        self.assertEqual([layer.name for layer in flood.layers],
                         ['NZ.Flood.FluvialT10', 'NZ.Flood.FluvialT100', 'NZ.Flood.FluvialT500'])
        for layer in flood.layers:
            uri.setEncodedUri(maps.build_wms_uri(flood, layer))
            self.assertEqual(uri.param('styles'), '')
            self.assertIn('styles=', maps.build_wms_uri(flood, layer))
        uri.setEncodedUri(maps.build_xyz_uri(maps.GOOGLE_SERVICE))
        self.assertEqual(uri.param('type'), 'xyz')
        self.assertEqual(uri.param('url'), 'https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}')
        self.assertEqual(uri.param('zmin'), '0')
        self.assertEqual(uri.param('zmax'), '19')
        self.assertEqual(uri.param('crs'), 'EPSG:3857')

    def test_official_pfafstetter_catalogue_and_wms_parameters(self):
        service = maps.PFAFSTETTER_SERVICE
        self.assertIn(service, maps.REFERENCE_SERVICES)
        self.assertFalse(service.visible)
        self.assertEqual(service.service_id, 'pfafstetter_basins')
        expected = {
            'rios_comp_pfaf': '',
            'subcuencas_pfaf_cx': 'subcuencas_pfaf_cx_estilo',
            'subcuencas_rios_comp_pfaf': 'subcuencas_rios_comp_pfaf_estilo',
            'cuencas_rios_comp_pfaf': 'cuencas_rios_comp_pfaf_estilo',
        }
        self.assertEqual([s.layer_id for s in service.layers], list(expected))
        for layer in service.layers:
            self.assertFalse(layer.visible)
            uri = QgsDataSourceUri()
            uri.setEncodedUri(maps.build_wms_uri(service, layer))
            self.assertEqual(uri.param('url'), 'https://gis.miteco.gob.es/geoserver/agua/wms')
            self.assertEqual(uri.param('layers'), layer.layer_id)
            self.assertEqual(uri.param('styles'), expected[layer.layer_id])
            self.assertEqual(uri.param('crs'), 'EPSG:25830')
            self.assertEqual(uri.param('version'), '1.3.0')
            self.assertEqual(uri.param('format'), 'image/png')
            self.assertEqual(uri.param('transparent'), 'true')

    def test_pfafstetter_upgrade_keeps_flat_segments_and_user_visibility(self):
        old = next(s for s in maps.WMS_SERVICES if s.service_id == 'pfafstetter')
        self.assertEqual(old.layers[0].layer_id, 'river_segments')
        maps.load_reference_layers(self.project, services=(old,), layer_factory=self.layer_factory)
        segments = self.groups()[1]['pfafstetter']
        segments.setItemVisibilityChecked(True)
        service = maps.PFAFSTETTER_SERVICE
        loader = self.make_loader()
        loader.services = (old, service)
        with patch.object(maps.QgsApplication, 'taskManager') as manager:
            self.assertTrue(loader.upgrade_reference_catalogue())
            task, = loader._tasks
            manager.return_value.addTask.assert_called_once_with(task)
            self.assertTrue(task.run())
            task.finished(True)
            self.assertFalse(loader.upgrade_reference_catalogue())
        _, groups = self.groups()
        self.assertIs(groups['pfafstetter'], segments)
        self.assertTrue(segments.isVisible())
        group = groups[service.service_id]
        self.assertFalse(group.itemVisibilityChecked())
        self.assertFalse(group.isMutuallyExclusive())
        self.assertEqual([node.name() for node in group.children()], [s.title for s in service.layers])
        self.assertFalse(any(node.itemVisibilityChecked() for node in group.children()))
        group.setItemVisibilityChecked(True)
        for node in group.children()[:2]:
            node.setItemVisibilityChecked(True)
            self.assertIn('MITECO', node.layer().metadata().abstract())
        report = maps.load_reference_layers(self.project, services=loader.services,
                                            layer_factory=self.layer_factory)
        self.assertEqual((report.added, report.existing, report.failed), (0, 5, 0))
        self.assertEqual([node.isVisible() for node in group.children()], [True, True, False, False])

    def test_groups_default_visibility_repeat_and_foreign_content_are_preserved(self):
        foreign_group = self.project.layerTreeRoot().addGroup(maps.ROOT_TITLE)
        foreign = QgsVectorLayer('Point?crs=EPSG:25830', 'Capa del usuario', 'memory')
        self.project.addMapLayer(foreign, False); foreign_group.addLayer(foreign)
        original_crs = self.project.crs()
        report = self.load()
        self.assertEqual((report.added, report.existing, report.failed), (self.total, 0, 0))
        self.assertEqual(self.project.crs(), original_crs)
        root, groups = self.groups()
        self.assertIs(self.project.layerTreeRoot().children()[0], root)
        self.assertIs(self.project.layerTreeRoot().children()[-1], foreign_group)
        self.assertEqual(list(groups), [service.service_id for service in maps.WMS_SERVICES])
        self.assertTrue(all(not group.isExpanded() for group in groups.values()))
        flood = groups['snczi']
        self.assertTrue(flood.isMutuallyExclusive())
        self.assertFalse(any(node.isVisible() for node in root.findLayers()))
        self.assertEqual([node.itemVisibilityChecked() for node in flood.children()], [False, False, False])
        flood.children()[0].setItemVisibilityChecked(True)
        self.assertEqual([node.itemVisibilityChecked() for node in flood.children()], [True, False, False])
        agro = groups['agroclima']
        self.assertFalse(agro.itemVisibilityChecked())
        self.assertEqual(sum(node.itemVisibilityChecked() for node in agro.children()), 0)
        self.assertEqual(len(agro.children()), 17)
        self.assertFalse(any(node.isVisible() for node in agro.children()))
        root.setName('Mis referencias')
        agro.setItemVisibilityChecked(True)
        self.requests.clear()
        again = self.load()
        self.assertEqual((again.added, again.existing, again.failed), (0, self.total, 0))
        self.assertEqual(self.requests, [])
        self.assertEqual([node.itemVisibilityChecked() for node in flood.children()], [True, False, False])
        self.assertTrue(agro.itemVisibilityChecked())
        self.assertEqual(len(self.project.layerTreeRoot().children()), 2)
        self.assertIs(self.project.mapLayer(foreign.id()), foreign)
        self.assertEqual(clear_delineation_layers(self.project), 0)
        self.assertEqual(len(self.project.mapLayers()), self.total + 1)
        land = groups['corine']
        self.assertEqual(land.name(), 'Uso del Suelo')
        self.assertEqual([node.name() for node in land.children()],
                         ['Corine Land Cover · 1:100.000', 'SIOSE AR · 1:1.000-5.000'])
        self.assertIn('CORINE Land Cover 2018', land.children()[0].layer().metadata().abstract())
        self.assertIn('SIOSE de Alta Resolución 2017', land.children()[1].layer().metadata().abstract())
        for node in land.children():
            self.assertIn('no descarga un ráster local', node.layer().metadata().abstract())

    def test_existing_flat_corine_is_regrouped_and_siose_added_once(self):
        service = maps.WMS_SERVICES[-1]
        root = self.project.layerTreeRoot().addGroup(maps.ROOT_TITLE)
        root.setCustomProperty(maps.ROOT_PROPERTY, 'v1')
        old = QgsRasterLayer(self.path, 'Corine Land Cover · Ocupación del suelo', 'gdal')
        old.setCustomProperty(maps.SERVICE_PROPERTY, 'corine')
        old.setCustomProperty(maps.LAYER_PROPERTY, 'land_cover')
        self.project.addMapLayer(old, False)
        node = root.addLayer(old)
        node.setItemVisibilityChecked(True)
        report = maps.load_reference_layers(self.project, services=(service,), layer_factory=self.layer_factory)
        self.assertEqual((report.added, report.existing, report.failed), (1, 1, 0))
        group = root.findGroup('Uso del Suelo')
        self.assertEqual([node.name() for node in group.children()],
                         ['Corine Land Cover · 1:100.000', 'SIOSE AR · 1:1.000-5.000'])
        self.assertIs(group.children()[0].layer(), old)
        self.assertTrue(group.children()[0].isVisible())
        self.assertFalse(group.children()[1].isVisible())
        self.assertEqual(len(root.children()), 1)
        uri = QgsDataSourceUri()
        uri.setEncodedUri(maps.build_wms_uri(service, service.layers[0]))
        self.assertEqual(uri.param('layers'), 'corine2018')
        uri.setEncodedUri(maps.build_wms_uri(service, service.layers[1]))
        self.assertEqual(uri.param('layers'), maps.CURRENT_LAYER_NAME)
        self.assertEqual(uri.param('url'), maps.CURRENT_WMS_URL)
        self.assertEqual(maps.load_reference_layers(self.project, services=(service,),
            layer_factory=self.layer_factory).added, 0)


    def test_repeat_moves_existing_block_above_caumax_without_recreating_layers(self):
        self.load()
        references, groups = self.groups()
        references.setName('Referencias renombradas')
        groups['snczi'].children()[2].setItemVisibilityChecked(True)
        groups['agroclima'].setItemVisibilityChecked(True)
        original_nodes = list(references.findLayers())
        original_groups = list(references.findGroups())
        checked = [node.itemVisibilityChecked() for node in original_nodes]
        layers = dict(self.project.mapLayers())
        root = self.project.layerTreeRoot()
        # A previous installation placed the references after the official group.
        official = root.insertGroup(0, 'CAUMAX_CAPAS')
        native = []
        for name in ('Red10km2', 'Ríos'):
            layer = QgsVectorLayer('LineString?crs=EPSG:25830', name, 'memory')
            self.project.addMapLayer(layer, False); official.addLayer(layer); native.append(layer)
        result = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Resultado hidrológico', 'memory')
        self.project.addMapLayer(result)
        result.setCustomProperty('HidroCAUMAX/order_rank', 20)
        outside = QgsVectorLayer('Point?crs=EPSG:25830', 'Ajena', 'memory')
        self.project.addMapLayer(outside)
        reference_order = list(reversed(list(layers.values())))
        root.setCustomLayerOrder([result, native[0], reference_order[0], outside,
                                  native[1]] + reference_order[1:])
        root.setHasCustomLayerOrder(True)
        root_nodes = [node for node in root.children() if node is not references]
        loader = self.make_loader()
        before_extent = QgsRectangle(self.canvas.extent())
        before_crs = self.canvas.mapSettings().destinationCrs()
        self.requests.clear()
        with patch.object(maps.QgsApplication, 'taskManager') as manager:
            self.assertTrue(loader.load())
            self.assertTrue(loader.load())
        manager.assert_not_called()
        self.assertEqual(self.requests, [])
        self.assertEqual(root.children().index(references) + 1, root.children().index(official))
        self.assertEqual([node.name() for node in official.children()], ['Red10km2', 'Ríos'])
        self.assertEqual([n for n in root.children() if n is not references], root_nodes)
        self.assertEqual(references.name(), 'Referencias renombradas')
        self.assertEqual(references.findLayers(), original_nodes)
        self.assertEqual(references.findGroups(), original_groups)
        self.assertEqual([node.itemVisibilityChecked() for node in original_nodes], checked)
        self.assertTrue(groups['agroclima'].itemVisibilityChecked())
        self.assertTrue(groups['snczi'].isMutuallyExclusive())
        self.assertEqual([node.itemVisibilityChecked() for node in groups['snczi'].children()], [False, False, True])
        self.assertEqual(root.customLayerOrder(), [result] + reference_order + [native[0], outside, native[1]])
        self.assertEqual({key: self.project.mapLayer(key) for key in layers}, layers)
        self.assertEqual(self.canvas.extent(), before_extent)
        self.assertEqual(self.canvas.mapSettings().destinationCrs(), before_crs)
        self.assertEqual(self.project.crs().authid(), 'EPSG:4326')

    def test_new_block_is_above_caumax_with_collapsed_inactive_entries(self):
        root = self.project.layerTreeRoot()
        official = root.addGroup('CAUMAX_CAPAS')
        native = QgsVectorLayer('LineString?crs=EPSG:25830', 'Red10km2', 'memory')
        self.project.addMapLayer(native, False); official.addLayer(native)
        root.setCustomLayerOrder([native]); root.setHasCustomLayerOrder(True)
        self.load()
        references = root.children()[0]
        self.assertEqual(root.children(), [references, official])
        self.assertEqual(references.customProperty(maps.ROOT_PROPERTY), 'v1')
        self.assertEqual(official.children()[0].name(), 'Red10km2')
        self.assertFalse(references.isExpanded())
        self.assertTrue(references.itemVisibilityChecked())
        self.assertTrue(all(not n.isExpanded() and not n.itemVisibilityChecked() for n in references.children()))
        self.assertTrue(all(not n.isExpanded() and not n.itemVisibilityChecked() for n in references.findLayers()))
        self.assertEqual(root.customLayerOrder()[-1], native)
        self.assertEqual(len(root.customLayerOrder()), self.total + 1)

    def test_later_services_respect_the_users_expansion_of_the_reference_group(self):
        for index in range(2):
            maps.load_reference_layers(self.project, services=(maps.WMS_SERVICES[index],),
                                       layer_factory=self.layer_factory)
            group, _ = self.groups()
            if index == 0:
                self.assertFalse(group.isExpanded())
                group.setExpanded(True)
        self.assertTrue(group.isExpanded())

    def test_google_xyz_is_outside_reference_group_hidden_and_repeat_keeps_visibility(self):
        self.assertNotIn(maps.GOOGLE_SERVICE, maps.REFERENCE_SERVICES)
        services = (maps.WMS_SERVICES[0], maps.GOOGLE_SERVICE, maps.WMS_SERVICES[1])
        report = maps.load_reference_layers(self.project, services=services, layer_factory=self.layer_factory)
        self.assertEqual((report.added, report.failed), (5, 0))
        root, groups = self.groups()
        self.assertEqual(list(groups), ['snczi', 'pfafstetter'])
        google = self.project.layerTreeRoot().children()[-1]
        node = google
        self.assertFalse(google.itemVisibilityChecked())
        self.assertFalse(node.itemVisibilityChecked())
        self.assertEqual(node.layer().attribution(), '© Google y proveedores de imágenes')
        self.assertEqual(node.layer().attributionUrl(), 'https://maps.google.com')
        self.assertIn('teselas XYZ', node.layer().metadata().abstract())
        google.setItemVisibilityChecked(True); node.setItemVisibilityChecked(True)
        factory = Mock(side_effect=AssertionError('Repeated references must be reused'))
        report = maps.load_reference_layers(self.project, services=services, layer_factory=factory)
        factory.assert_not_called()
        self.assertEqual((report.added, report.existing), (0, 5))
        self.assertTrue(google.itemVisibilityChecked())
        self.assertTrue(node.itemVisibilityChecked())
        request = next(item for item in self.requests if item[1] == 'Google Satellite')
        self.assertEqual(request[2], 'wms')

    def test_requested_single_layers_are_direct_and_legacy_wrappers_migrate_without_duplicates(self):
        services=(maps.AEMET_SERVICE,maps.GOOGLE_SERVICE,maps.WMS_SERVICES[1],maps.WMS_SERVICES[-1])
        with patch.object(maps, 'FLAT_SERVICE_IDS', frozenset()):
            maps.load_reference_layers(self.project,services=services,layer_factory=self.layer_factory,
                station_factory=lambda title, cancelled: QgsVectorLayer('Point?crs=EPSG:4326', title, 'memory'))
        root, wrappers=self.groups()
        self.assertTrue(all(isinstance(n,QgsLayerTreeGroup) for n in root.children()))
        old_ids=set(self.project.mapLayers())
        wrappers['pfafstetter'].children()[0].setItemVisibilityChecked(True)
        self.assertFalse(wrappers['pfafstetter'].itemVisibilityChecked())
        report=maps.load_reference_layers(self.project,services=services,layer_factory=self.layer_factory,
                station_factory=lambda title, cancelled: QgsVectorLayer('Point?crs=EPSG:4326', title, 'memory'))
        self.assertEqual(report.added,0)
        self.assertEqual(set(self.project.mapLayers()),old_ids)
        self.assertEqual([g.name() for g in root.findGroups()], ['Uso del Suelo'])
        self.assertEqual([n.layer().name() for n in root.children() if hasattr(n,'layer')],
                         [s.layers[0].title for s in services if s.service_id not in ('google_satellite','corine')])
        self.assertTrue(all(not n.itemVisibilityChecked() and not n.isExpanded() for n in root.children()))

    def test_opening_requested_groups_collapses_children_without_changing_checks(self):
        self.load()
        _,groups=self.groups()
        for name in ('agroclima','snczi'):
            group=groups[name]
            group.setExpanded(False)
            for node in group.children(): node.setExpanded(True)
            before=[node.itemVisibilityChecked() for node in group.children()]
            group.setExpanded(True)
            self.assertTrue(all(not node.isExpanded() for node in group.children()))
            self.assertEqual([node.itemVisibilityChecked() for node in group.children()],before)
            group.children()[0].setExpanded(True)
            self.assertTrue(group.children()[0].isExpanded())

    def test_one_unavailable_service_does_not_repeat_timeouts_or_block_other_sources(self):
        def factory(uri, title, provider):
            decoded = QgsDataSourceUri(); decoded.setEncodedUri(uri)
            if 'CaractAgroClimaticas' in decoded.param('url'):
                self.requests.append((uri, title, provider, QThread.currentThread()))
                return QgsRasterLayer('/does-not-exist.tif', title, 'gdal')
            return self.layer_factory(uri, title, provider)
        report = maps.load_reference_layers(self.project, services=maps.WMS_SERVICES, layer_factory=factory)
        self.assertEqual((report.added, report.failed), (self.total - 17, 17))
        self.assertEqual(len(self.requests), self.total - 17 + 1)
        self.assertEqual({failure.service_id for failure in report.failures}, {'agroclima'})
        self.assertIn('Sin cargar: 17', report.message)
        self.assertEqual(len(self.project.mapLayers()), self.total - 17)
        retried = self.load()
        self.assertEqual((retried.added, retried.existing, retried.failed), (17, self.total - 17, 0))
        self.assertEqual(list(self.groups()[1]), [service.service_id for service in maps.WMS_SERVICES])

    def test_saved_project_restores_ownership_and_prevents_second_load(self):
        self.load()
        path = str(Path(self.temp.name) / 'references.qgs')
        self.assertTrue(self.project.write(path))
        restored = QgsProject()
        self.addCleanup(restored.clear)
        self.assertTrue(restored.read(path))
        factory = Mock(side_effect=AssertionError('Existing layers must be reused'))
        report = maps.load_reference_layers(restored, services=maps.WMS_SERVICES, layer_factory=factory)
        self.assertEqual((report.added, report.existing, report.failed), (0, self.total, 0))
        factory.assert_not_called()

    def make_loader(self):
        self.window = QMainWindow()
        self.addCleanup(sip.delete, self.window)
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        self.canvas.setExtent(QgsRectangle(1, 2, 101, 102))
        self.canvas_bridge = QgsLayerTreeMapCanvasBridge(self.project.layerTreeRoot(), self.canvas)
        self.canvas_bridge.setAutoSetupOnFirstLayer(True)
        self.bar = QgsMessageBar(self.window)
        iface = SimpleNamespace(messageBar=lambda: self.bar, mapCanvas=lambda: self.canvas,
                                layerTreeCanvasBridge=lambda: self.canvas_bridge)
        service = next(service for service in maps.WMS_SERVICES if service.service_id == 'corine')
        loader = maps.ReferenceLayerLoader(iface, services=(service,), project=self.project,
                                          layer_factory=self.layer_factory)
        self.addCleanup(loader.dispose)
        self.addCleanup(sip.delete, self.canvas_bridge)
        self.addCleanup(self.canvas.stopRendering)
        return loader

    def test_background_creation_publishes_on_gui_without_changing_the_first_map_view(self):
        loader = self.make_loader()
        extent = QgsRectangle(self.canvas.extent())
        canvas_crs = self.canvas.mapSettings().destinationCrs()
        project_crs = self.project.crs()
        loop = QEventLoop()
        loader.busy_changed.connect(lambda busy: None if busy else loop.quit())
        timer = QTimer(); timer.setSingleShot(True); timer.timeout.connect(loop.quit); timer.start(5000)
        self.assertTrue(loader.load())
        progress_item = loader._message
        self.assertIsNotNone(progress_item)
        self.assertFalse(loader.load())
        loop.exec_(); timer.stop()
        self.assertFalse(loader.busy, 'Background task did not finish')
        self.assertEqual(len(self.project.mapLayers()), 2)
        self.assertIsNot(self.requests[0][3], self.app.thread())
        self.assertIs(next(iter(self.project.mapLayers().values())).thread(), self.app.thread())
        self.assertEqual(self.canvas.extent(), extent)
        self.assertEqual(self.canvas.mapSettings().destinationCrs(), canvas_crs)
        self.assertEqual(self.project.crs(), project_crs)
        self.assertTrue(self.canvas_bridge.autoSetupOnFirstLayer())
        self.assertIn('añadidas: 2', self.bar.currentItem().text())
        self.assertNotIn(progress_item, self.bar.items())
        self.assertEqual(len(self.bar.items()), 1)

    def test_services_publish_independently_and_timeout_removes_only_our_message(self):
        loader = self.make_loader()
        loader.services = (maps.WMS_SERVICES[0], maps.WMS_SERVICES[-1])
        with patch.object(maps.QgsApplication, 'taskManager', return_value=SimpleNamespace(addTask=Mock())):
            self.assertTrue(loader.load())
        tasks = sorted(loader._tasks, key=lambda task: task.pending[0][0].service_id)
        fast, slow = tasks
        progress_item = loader._message
        self.assertTrue(fast.run())
        fast.finished(True)
        self.assertTrue(loader.busy)
        self.assertGreater(len(self.project.mapLayers()), 0)
        ids = set(self.project.mapLayers())
        other = self.bar.pushWidget(self.bar.createMessage('Otro complemento', 'Mensaje ajeno'))
        loader._timed_out()
        self.assertFalse(loader.busy)
        self.assertTrue(slow.isCanceled())
        self.assertNotIn(progress_item, self.bar.items())
        self.assertIn(other, self.bar.items())
        self.assertIn('Sin cargar:', self.bar.currentItem().text())
        self.assertEqual(set(self.project.mapLayers()), ids)
        self.assertFalse(slow.run())
        slow.finished(False)
        self.assertEqual(set(self.project.mapLayers()), ids)
        self.assertFalse(loader._retiring)

    def test_unload_or_project_clear_discards_late_task_results(self):
        for stop in ('dispose', 'clear'):
            loader = self.make_loader()
            manager = SimpleNamespace(addTask=Mock())
            with patch.object(maps.QgsApplication, 'taskManager', return_value=manager):
                self.assertTrue(loader.load())
            task = next(iter(loader._tasks))
            self.assertTrue(task.run())
            if stop == 'dispose':
                loader.dispose()
            else:
                self.project.clear()
            self.assertTrue(task.isCanceled())
            task.finished(True)
            self.assertFalse(loader.busy)
            self.assertEqual(len(self.project.mapLayers()), 0)
            loader.dispose()

    def test_toggle_load_remove_reload_preserves_local_files_and_view(self):
        loader = self.make_loader()
        extent = QgsRectangle(self.canvas.extent())
        original_file = Path(self.path).read_bytes()
        manager = SimpleNamespace(addTask=Mock())
        with patch.object(maps.QgsApplication, 'taskManager', return_value=manager):
            self.assertTrue(loader.toggle())
            self.assertTrue(loader.busy)
            for task in tuple(loader._tasks):
                self.assertTrue(task.run())
                task.finished(True)
            self.assertTrue(loader.has_references)
            first_ids = set(self.project.mapLayers())
            self.assertEqual(len(first_ids), 2)
            self.assertTrue(loader.toggle())
            self.assertFalse(loader.busy)
            self.assertFalse(loader.has_references)
            self.assertFalse(self.project.mapLayers())
            self.assertFalse(self.project.layerTreeRoot().findGroups())
            self.assertEqual(Path(self.path).read_bytes(), original_file)
            self.assertEqual(self.canvas.extent(), extent)
            self.assertTrue(loader.toggle())
            for task in tuple(loader._tasks):
                self.assertTrue(task.run())
                task.finished(True)
        self.assertTrue(loader.has_references)
        self.assertEqual(len(self.project.mapLayers()), 2)
        self.assertFalse(first_ids.intersection(self.project.mapLayers()))
        self.assertFalse(next(iter(self.project.layerTreeRoot().findLayers())).isVisible())

    def test_toggle_cancels_partial_load_and_discards_already_prepared_late_results(self):
        loader = self.make_loader()
        loader.services = (maps.WMS_SERVICES[0], maps.WMS_SERVICES[-1])
        manager = SimpleNamespace(addTask=Mock())
        with patch.object(maps.QgsApplication, 'taskManager', return_value=manager):
            loader.toggle()
        fast, slow = sorted(loader._tasks, key=lambda task: task.pending[0][0].service_id)
        self.assertTrue(fast.run())
        fast.finished(True)
        self.assertTrue(loader.has_references)
        # The slow provider has a valid result, but its GUI callback arrives later.
        self.assertTrue(slow.run())
        late_layers = [layer for _, _, layer in slow.prepared]
        progress_item = loader._message
        self.assertTrue(loader.toggle())
        self.assertTrue(slow.isCanceled())
        self.assertFalse(loader.busy)
        self.assertFalse(loader.has_references)
        self.assertFalse(self.project.mapLayers())
        self.assertNotIn(progress_item, self.bar.items())
        slow.finished(True)
        self.assertFalse(loader._retiring)
        self.assertFalse(self.project.mapLayers())
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertTrue(all(sip.isdeleted(layer) for layer in late_layers))
        with patch.object(maps.QgsApplication, 'taskManager', return_value=manager):
            self.assertTrue(loader.toggle())
            for task in tuple(loader._tasks):
                self.assertTrue(task.run())
                task.finished(True)
        self.assertEqual(len(self.project.mapLayers()), sum(len(s.layers) for s in loader.services))

    def test_retiring_request_cannot_duplicate_or_repopulate_removed_references(self):
        loader = self.make_loader()
        manager = SimpleNamespace(addTask=Mock())
        states = []
        loader.state_changed.connect(lambda: states.append((loader.busy, loader.has_references)))
        with patch.object(maps.QgsApplication, 'taskManager', return_value=manager):
            loader.toggle()
            old_task = next(iter(loader._tasks))
            loader.toggle()
            loader.toggle()  # Still blocked inside the provider: do not duplicate it.
        self.assertEqual(manager.addTask.call_count, 1)
        self.assertFalse(loader.busy)
        self.assertEqual(states[-1], (False, False))
        self.assertFalse(old_task.run())
        old_task.finished(False)
        self.assertFalse(self.project.mapLayers())
        with patch.object(maps.QgsApplication, 'taskManager', return_value=manager):
            loader.toggle()
            retry = next(iter(loader._tasks))
            self.assertIsNot(retry, old_task)
            self.assertTrue(retry.run())
            retry.finished(True)
        self.assertEqual(states[-1], (False, True))

    def test_remove_follows_ownership_after_moves_duplicates_and_renaming_preserving_foreign_content(self):
        loader = self.make_loader()
        satellite = maps.GOOGLE_SERVICE
        services = (maps.WMS_SERVICES[0], satellite)
        maps.load_reference_layers(self.project, services=services, layer_factory=self.layer_factory)
        root = self.project.layerTreeRoot()
        reference_group = next(g for g in root.findGroups() if g.customProperty(maps.ROOT_PROPERTY, '') == 'v1')
        reference_group.setName('Nombre cambiado')
        user_group = root.addGroup('Carpeta del usuario')
        owned = next(iter(self.project.mapLayers().values()))
        moved = root.findLayer(owned.id())
        user_group.addChildNode(moved.clone())
        moved.parent().removeChildNode(moved)
        owned.setName('Capa renombrada')
        duplicate = owned.clone()
        self.project.addMapLayer(duplicate, False)
        user_group.addLayer(duplicate)
        owned_ids = set(self.project.mapLayers())
        # Same title/source and partial metadata must not establish ownership.
        foreign = QgsRasterLayer(self.path, satellite.layers[0].title, 'gdal')
        foreign.setCustomProperty(maps.SERVICE_PROPERTY, 'google_satellite')
        self.project.addMapLayer(foreign, False)
        reference_group.addLayer(foreign)
        empty_foreign = root.addGroup(maps.ROOT_TITLE)
        file_bytes = Path(self.path).read_bytes()
        self.assertEqual(loader.remove(), len(owned_ids))
        self.assertEqual(set(self.project.mapLayers()), {foreign.id()})
        self.assertIs(self.project.mapLayer(foreign.id()), foreign)
        self.assertIn(reference_group, root.children())
        self.assertIn(user_group, root.children())
        self.assertIn(empty_foreign, root.children())
        self.assertEqual(reference_group.children()[0].layer(), foreign)
        self.assertEqual(Path(self.path).read_bytes(), file_bytes)
        self.assertFalse(loader.has_references)
        self.assertEqual(loader.remove(), 0)

    def test_restored_project_updates_state_and_toggle_removes_saved_references(self):
        loader = self.make_loader()
        maps.load_reference_layers(self.project, services=loader.services, layer_factory=self.layer_factory)
        path = str(Path(self.temp.name) / 'toggle-references.qgs')
        self.assertTrue(self.project.write(path))
        self.project.clear()
        self.assertFalse(loader.has_references)
        states = []
        loader.state_changed.connect(lambda: states.append(loader.has_references))
        self.assertTrue(self.project.read(path))
        self.assertTrue(loader.has_references)
        self.assertTrue(states[-1])
        factory = Mock(side_effect=AssertionError('Restored references should be removed, not loaded'))
        loader.layer_factory = factory
        self.assertTrue(loader.toggle())
        factory.assert_not_called()
        self.assertFalse(loader.has_references)
        self.assertFalse(states[-1])
        self.assertTrue(Path(path).exists())
        self.assertTrue(Path(self.path).exists())


class ReferenceMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def test_menu_command_busy_state_and_unload(self):
        for name in ('prepare_export_directory', 'preserve_exports'):
            storage = patch('caumax_consulta.improved_storage.' + name)
            storage.start(); self.addCleanup(storage.stop)
        from caumax_consulta import native_plugin as native
        window = QMainWindow()
        self.addCleanup(window.deleteLater)
        iface = SimpleNamespace(mainWindow=lambda: window, addPluginToMenu=Mock(), removePluginMenu=Mock())
        replacements = []
        for name in ('CaumaxBridge', 'RationalExportBridge', 'RationalInputsBridge',
                     'RationalLayersBridge', 'VisibleDemController', 'UpdateNotifier'):
            replacement = patch.object(native, name)
            replacement.start(); replacements.append(replacement)
            self.addCleanup(replacement.stop)
        plugin = native.NativeCaumaxPlugin(iface)
        connected_load = patch.object(plugin._map_services, 'toggle')
        toggle = connected_load.start()
        self.addCleanup(connected_load.stop)
        plugin.initGui()
        self.addCleanup(plugin.unload)
        action = plugin.reference_action
        self.assertEqual(action.text(), 'Cargar o retirar capas HidroCAUMAX')
        self.assertTrue(action.isCheckable())
        self.assertIn(unittest.mock.call('HidroCAUMAX', action), iface.addPluginToMenu.call_args_list)
        action.trigger()
        toggle.assert_called_once()
        plugin._map_services.busy_changed.emit(True)
        self.assertTrue(action.isEnabled())
        self.assertFalse(action.isChecked(), 'State must come from the project/tasks, not the emitted boolean')
        plugin._map_services.busy_changed.emit(False)
        self.assertTrue(action.isEnabled())
        plugin.unload()
        self.assertTrue(plugin._map_services._disposed)
        self.assertIn(unittest.mock.call('HidroCAUMAX', action), iface.removePluginMenu.call_args_list)


if __name__ == '__main__':
    unittest.main()
