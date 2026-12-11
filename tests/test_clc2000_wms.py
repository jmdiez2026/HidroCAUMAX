"""Verify WMS registration and project lifecycle without contacting remote services."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from osgeo import gdal, osr
from qgis.PyQt.QtCore import QCoreApplication, QSettings
from qgis.core import QgsApplication, QgsDataSourceUri, QgsOwsConnection, QgsProject, QgsRasterLayer, QgsSettings

from caumax_consulta import clc2000_wms as maps


class LocalWmsLayer(QgsRasterLayer):
    """Use a real local raster/provider and project ownership with an offline WMS URI."""
    def __init__(self, path, uri, title):
        super().__init__(path, title, 'gdal')
        self.test_uri = uri

    def providerType(self):
        return 'wms'

    def source(self):
        return self.test_uri


class LandCoverWmsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = TemporaryDirectory(prefix='hidro-clc-wms-tests-', ignore_cleanup_errors=True)
        cls.old_profile = os.environ.get('QGIS_CUSTOM_CONFIG_PATH')
        os.environ['QGIS_CUSTOM_CONFIG_PATH'] = cls.profile.name
        cls.app = QgsApplication.instance() or QgsApplication([], False, cls.profile.name)
        cls.app.initQgis()
        cls.old_org = QCoreApplication.organizationName()
        cls.old_app = QCoreApplication.applicationName()
        cls.old_format = QSettings.defaultFormat()
        probe = QSettings(QSettings.IniFormat, QSettings.UserScope, 'HidroCAUMAX-QA', 'path-probe')
        cls.old_ini_root = str(Path(probe.fileName()).parent.parent)
        QCoreApplication.setOrganizationName('HidroCAUMAX-QA')
        QCoreApplication.setApplicationName('CLC-WMS-tests')
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.profile.name)
        if not Path(QgsSettings().fileName()).resolve().is_relative_to(Path(cls.profile.name).resolve()):
            raise RuntimeError('Las pruebas WMS requieren ajustes QGIS aislados.')

    @classmethod
    def tearDownClass(cls):
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.old_ini_root)
        QSettings.setDefaultFormat(cls.old_format)
        QCoreApplication.setOrganizationName(cls.old_org)
        QCoreApplication.setApplicationName(cls.old_app)
        if cls.old_profile is None:
            os.environ.pop('QGIS_CUSTOM_CONFIG_PATH', None)
        else:
            os.environ['QGIS_CUSTOM_CONFIG_PATH'] = cls.old_profile
        cls.profile.cleanup()

    def setUp(self):
        for name in QgsOwsConnection.connectionList('WMS'):
            QgsOwsConnection.deleteConnection('WMS', name)
        self.scratch = TemporaryDirectory(prefix='hidro-clc-wms-raster-')
        self.addCleanup(self.scratch.cleanup)
        self.path = str(Path(self.scratch.name) / 'map.tif')
        dataset = gdal.GetDriverByName('GTiff').Create(self.path, 2, 2, 1, gdal.GDT_Byte)
        dataset.SetGeoTransform((0, 100, 0, 200, 0, -100))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(3857)
        dataset.SetProjection(crs.ExportToWkt())
        dataset.GetRasterBand(1).Fill(1)
        dataset = None
        self.project = QgsProject()
        self.addCleanup(self.project.clear)
        self.factory = patch.object(maps, 'QgsRasterLayer', side_effect=self.local_layer)
        self.factory.start()
        self.addCleanup(self.factory.stop)

    def local_layer(self, uri, title, provider):
        self.assertEqual(provider, 'wms')
        return LocalWmsLayer(self.path, uri, title)

    def test_connections_are_registered_in_qgis_and_reused(self):
        for historical, url in ((False, maps.CURRENT_WMS_URL), (True, maps.HISTORICAL_WMS_URL)):
            name = maps.register_land_cover_wms_connection(historical=historical)
            self.assertIn(name, QgsOwsConnection.connectionList('WMS'))
            self.assertEqual(QgsOwsConnection('WMS', name).uri().param('url'), url)
            self.assertEqual(QgsOwsConnection.selectedConnection('WMS'), name)
            self.assertEqual(maps.register_land_cover_wms_connection(historical=historical), name)
        self.assertEqual(len(QgsOwsConnection.connectionList('WMS')), 2)

    def test_connection_name_collision_preserves_the_existing_url(self):
        name = maps._spec(False)[4]
        QgsSettings().setValue(f'connections/ows/items/wms/connections/items/{name}/url',
                               'https://example.test/other-wms')
        registered = maps.register_land_cover_wms_connection()
        self.assertNotEqual(registered, name)
        self.assertEqual(QgsOwsConnection('WMS', name).uri().param('url'), 'https://example.test/other-wms')
        self.assertEqual(maps.register_land_cover_wms_connection(), registered)

    def test_uris_select_actual_and_2000_as_different_layers_without_time(self):
        for historical, url, layer_name in ((False, maps.CURRENT_WMS_URL, maps.CURRENT_LAYER_NAME),
                                            (True, maps.HISTORICAL_WMS_URL, maps.HISTORICAL_LAYER_NAME)):
            uri = parse_qs(maps._uri(historical))
            self.assertEqual(uri['url'], [url])
            self.assertEqual(uri['layers'], [layer_name])
            self.assertEqual(uri['version'], ['1.3.0'])
            self.assertEqual(uri['format'], ['image/png'])
            self.assertNotIn('time', uri)
            self.assertNotIn('TIME', uri)

    def test_repeat_reuses_layer_and_shows_hidden_parent_group(self):
        first = maps.add_land_cover_wms_layer(project=self.project)
        root = self.project.layerTreeRoot()
        node = root.findLayer(first.id())
        group = root.addGroup('Grupo oculto')
        clone = node.clone()
        root.removeChildNode(node)
        group.addChildNode(clone)
        group.setItemVisibilityChecked(False)
        clone.setItemVisibilityChecked(False)
        second = maps.add_land_cover_wms_layer(project=self.project)
        self.assertIs(first, second)
        self.assertEqual(len(self.project.mapLayers()), 1)
        self.assertTrue(clone.isVisible())

    def test_existing_matching_wms_is_reused_despite_custom_name(self):
        existing = self.local_layer(maps._uri(True), 'Nombre del usuario', 'wms')
        self.project.addMapLayer(existing)
        self.assertIs(maps.add_land_cover_wms_layer(project=self.project, historical=True), existing)
        self.assertEqual(existing.name(), 'Nombre del usuario')
        self.assertEqual(len(self.project.mapLayers()), 1)

    def test_foreign_endpoint_with_same_title_is_preserved(self):
        uri = QgsDataSourceUri()
        uri.setEncodedUri(maps._uri(False))
        uri.removeParam('url')
        uri.setParam('url', 'https://example.test/other-wms')
        foreign = self.local_layer(bytes(uri.encodedUri()).decode(), maps._spec(False)[3], 'wms')
        self.project.addMapLayer(foreign)
        actual = maps.add_land_cover_wms_layer(project=self.project)
        self.assertNotEqual(actual.id(), foreign.id())
        self.assertEqual(len(self.project.mapLayers()), 2)

    def test_invalid_remote_layer_is_not_added(self):
        with patch.object(maps, 'QgsRasterLayer', return_value=QgsRasterLayer('/absent.tif', 'fallo', 'gdal')):
            with self.assertRaisesRegex(RuntimeError, 'No se pudo abrir el WMS'):
                maps.add_land_cover_wms_layer(project=self.project)
        self.assertFalse(self.project.mapLayers())

    def test_both_maps_keep_their_edition_in_metadata(self):
        actual = maps.add_land_cover_wms_layer(project=self.project)
        historical = maps.add_land_cover_wms_layer(project=self.project, historical=True)
        self.assertEqual(len(self.project.mapLayers()), 2)
        self.assertIn('CLC2018', actual.metadata().abstract())
        self.assertIn('SIOSE AR2017', actual.metadata().abstract())
        self.assertIn('CORINE Land Cover 2000', historical.metadata().abstract())
        self.assertNotEqual(actual.id(), historical.id())


if __name__ == '__main__':
    unittest.main()
