"""Native calculation paths round-trip without using the user's QSettings."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QSettings
from qgis.PyQt.QtWidgets import QComboBox, QDialog, QLineEdit
from qgis.core import QgsApplication

from caumax_consulta import project_calculation_settings as settings


class CalculationSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.ini = QSettings(str(self.folder/'private.ini'), QSettings.IniFormat)
        self.ini.setFallbacksEnabled(False)
        self.enterContext(patch.object(settings, '_settings', return_value=self.ini))
        native = self.native = ModuleType('caumax.layers')
        native._defaultLayerPaths = {'RIVERS': 'rios.gpkg'}
        for name in settings.LAYER_KEYS:
            key = 'i1id' if name == 'I1ID' else name
            setattr(native, name, key)
            native._defaultLayerPaths[key] = str(self.folder / 'default' / (key + '.tif'))
        native._layerPaths = native._defaultLayerPaths.copy()
        native._layers = {k: object() for k in native._layerPaths}
        native.getLayerPath = native._layerPaths.__getitem__

        class Chooser(QDialog):
            def __init__(self):
                super().__init__()
                self.layerbuttons = {}
                self.txtBasinSize = QLineEdit('4', self)
                for key in native._layerPaths:
                    combo = QComboBox(self)
                    combo.setEditable(True)
                    combo.setCurrentText('borrador')
                    self.layerbuttons[key] = None, combo

            def _setCurrentLayerFromPath(self, combo, path):
                combo.setCurrentText(path)

        native.LayersDialog = Chooser
        self.dialog = Chooser()
        self.addCleanup(sip.delete, self.dialog)
        rational = ModuleType('caumax.rationalmethoddialog')
        rational.RationalMethodDialog = type('RationalMethodDialog', (QDialog,), {})
        self.rational = rational.RationalMethodDialog()
        self.rational.basinCalc = object()
        self.addCleanup(sip.delete, self.rational)
        self.enterContext(patch.dict(sys.modules, {native.__name__: native, rational.__name__: rational}))

    def test_only_effective_overrides_travel_and_moved_files_keep_their_roles(self):
        self.assertEqual(settings.capture_settings(), dict(minimum_basin_km2=10., layers={}))
        self.ini.setValue('/caumax/basinsize', '2.5')
        self.ini.setValue('/other/key', 'do not change')
        self.native._layerPaths['RIVERS'] = 'another.gpkg'
        selected = {}
        for name in settings.LAYER_KEYS:
            path = self.folder / name / 'data.tif'
            path.parent.mkdir()
            path.write_bytes(name.encode())
            self.native._layerPaths[getattr(self.native, name)] = selected[name] = str(path)
        captured = json.loads(json.dumps(settings.capture_settings()))
        self.assertEqual(captured, dict(minimum_basin_km2=2.5, layers=selected))
        for name, old in selected.items():
            dest = self.folder / 'new' / name / 'data.tif'
            dest.parent.mkdir(parents=True)
            Path(old).rename(dest)
            captured['layers'][name] = str(dest)
        self.assertTrue(settings.restore_settings(captured))
        self.assertEqual(settings.capture_settings(), captured)
        self.assertEqual(self.dialog.txtBasinSize.text(), '2.5')
        self.assertIsNone(self.rational.basinCalc)
        for name, path in captured['layers'].items():
            key = getattr(self.native, name)
            self.assertEqual(self.dialog.layerbuttons[key][1].currentText(), path)
            self.assertEqual(self.ini.value('/caumax/' + key), path)
            self.assertNotIn(key, self.native._layers)
        self.assertEqual(self.ini.value('/other/key'), 'do not change')
        self.assertIn('RIVERS', self.native._layers)
        self.assertEqual(self.native._layerPaths['RIVERS'], 'another.gpkg')

    def test_absent_keys_use_destination_defaults_and_clear_prior_preferences(self):
        self.native._layerPaths['RAIN_10'] = 'old.tif'
        self.ini.setValue('/caumax/RAIN_10', 'old.tif')
        self.ini.setValue('/caumax/basinsize', 4.)
        values = dict(minimum_basin_km2=10, layers={})
        self.assertTrue(settings.restore_settings(values))
        self.assertEqual(self.native._layerPaths, self.native._defaultLayerPaths)
        self.assertFalse(self.ini.contains('/caumax/RAIN_10'))
        self.assertEqual(self.ini.value('/caumax/basinsize'), 10.)
        self.assertEqual(self.dialog.txtBasinSize.text(), '10')
        self.assertEqual(settings.capture_settings(), values)

    def test_invalid_or_unrelocated_paths_do_not_change_settings(self):
        before = self.native._layerPaths.copy()
        values = dict(minimum_basin_km2=2., layers={'MDT': 'data/mdt.tif'})
        self.assertEqual(settings.validate_settings(values), values)
        for path in ('data/mdt.tif', str(self.folder / 'missing.tif')):
            with self.assertRaises(ValueError):
                settings.restore_settings(dict(values, layers={'MDT': path}))
        for invalid in (
                None, [], {'minimum_basin_km2': 10}, dict(values, other='abc'),
                *(dict(values, minimum_basin_km2=x) for x in
                  (True, 0, '10', .9, float('inf'), float('nan'), 10**400)),
                dict(values, layers={'Q_10': 'data/custom.tif'}),
                *(dict(values, layers={'P0': x}) for x in
                  ('', '..\\\\a.tif', '../outside.tif', 'https://host/file.tif', '//server/f.tif',
                   r'\\\\server\\share\\a.tif', 'C:relative.tif', '/vsicurl/host', 'a.tif|x=1', None))):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                settings.validate_settings(invalid)
        self.assertEqual(self.native._layerPaths, before)
        self.assertFalse(self.ini.allKeys())
        self.assertIsNotNone(self.rational.basinCalc)

    def test_legacy_or_disabled_plugin_does_not_change_any_setting(self):
        with patch.object(settings, '_native', return_value=None):
            self.assertEqual(settings.capture_settings(), {})
            self.assertFalse(settings.restore_settings(dict(layers={}, minimum_basin_km2=1)))
        self.assertFalse(settings.restore_settings({}))
        self.assertEqual(self.ini.allKeys(), [])

    def test_settings_write_error_rolls_back_before_mutating_native_layer_cache(self):
        original = self.native._layerPaths.copy()
        self.ini.setValue('/caumax/basinsize', 3.5)
        self.ini.setValue('/caumax/MDT', 'old.tif')
        with patch.object(self.ini, 'status', return_value=QSettings.AccessError):
            with self.assertRaises(OSError):
                settings.restore_settings(dict(layers={}, minimum_basin_km2=10))
        self.assertEqual(self.ini.value('/caumax/basinsize'), 3.5)
        self.assertEqual(self.ini.value('/caumax/MDT'), 'old.tif')
        self.assertEqual(self.native._layerPaths, original)
        self.assertIn('MDT', self.native._layers)
        self.assertIsNotNone(self.rational.basinCalc)

    def test_real_caumax_dialog_uses_private_ini_and_native_defaults(self):
        path = Path(os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE', ''))/'layers.py'
        if not path.is_file():
            self.skipTest('No se ha indicado el CAUMAX nativo.')
        spec = importlib.util.spec_from_file_location('caumax.layers', path)
        native = importlib.util.module_from_spec(spec)
        self.enterContext(patch.dict(sys.modules, {'caumax.layers': native}))
        with patch('qgis.PyQt.QtCore.QSettings', return_value=self.ini):
            spec.loader.exec_module(native)
        native.iface = SimpleNamespace(mainWindow=lambda: None)
        dialog = native.LayersDialog()
        self.addCleanup(sip.delete, dialog)
        dialog.show()
        self.app.processEvents()
        custom = self.folder/'torrencialidad.tif'
        custom.touch()
        values = dict(layers={'I1ID': str(custom)}, minimum_basin_km2=1.5)
        self.assertTrue(settings.restore_settings(values))
        self.assertEqual(dialog.txtBasinSize.text(), '1.5')
        self.assertEqual(dialog.comboI1Id.currentText(), str(custom))
        self.assertEqual(native.getLayerPath(native.I1ID), str(custom))
        self.assertEqual(settings.capture_settings(), values)
        self.assertTrue(settings.restore_settings(dict(layers={}, minimum_basin_km2=10)))
        self.assertEqual(dialog.comboI1Id.currentText(), native._defaultLayerPaths[native.I1ID])
        self.assertTrue(native.usesOnlyDefaultLayers())
