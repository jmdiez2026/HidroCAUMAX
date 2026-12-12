"""Use temporary plugin roots and simulated QGIS settings, never a user profile."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from caumax_consulta import official_caumax as official


class OfficialCaumaxTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.profile = self.root / 'Perfil de prueba'
        self.plugins = self.profile / 'python' / 'plugins'
        self.hidro = self.plugins / 'caumax_consulta'
        self.hidro.mkdir(parents=True)
        self.target = self.plugins / 'caumax'
        self.toolbar = Mock()
        self.metadata = {'name': 'Mapa de Caudales Máximos. Caumax versión 3.0', 'version': '3.0'}
        self.utils = SimpleNamespace(
            HOME_PLUGIN_PATH=str(self.plugins), plugin_paths=[str(self.plugins)],
            plugins={}, available_plugins=['caumax_consulta'],
            pluginMetadata=lambda plugin, key: self.metadata[key],
            isPluginLoaded=lambda plugin: plugin in self.utils.plugins,
            loadPlugin=Mock(return_value=True), startPlugin=Mock(side_effect=self.start),
            updateAvailablePlugins=Mock(side_effect=self.refresh))
        self.values = {'/PythonPlugins/otro': False}
        self.settings = Mock()
        self.settings.contains.side_effect = self.values.__contains__
        self.settings.value.side_effect = lambda key, default, type: self.values.get(key, default)
        self.settings.setValue.side_effect = self.values.__setitem__
        self.installer = SimpleNamespace(plugins=Mock(), pluginInstaller=Mock())
        core = SimpleNamespace(
            QgsApplication=SimpleNamespace(qgisSettingsDirPath=lambda: str(self.profile)),
            QgsSettings=lambda: self.settings)
        for context in (
            patch.object(official, '_ROOT', self.hidro),
            patch.dict(sys.modules, {'qgis': SimpleNamespace(utils=self.utils, core=core),
                                     'qgis.core': core, 'pyplugin_installer.installer': self.installer}),
            patch.object(sys, 'path', [str(self.plugins)] + sys.path),
        ):
            context.start()
            self.addCleanup(context.stop)
        sys.modules.pop('caumax', None)

    def refresh(self):
        if (self.target / 'metadata.txt').is_file():
            self.utils.available_plugins.append('caumax')

    def start(self, name):
        self.utils.plugins[name] = SimpleNamespace(toolbar=self.toolbar)
        return True

    def existing(self, target=None):
        target = target or self.target
        target.mkdir(parents=True)
        for name in ('__init__.py', 'layers.py', 'rationalmethoddialog.py', 'metadata.txt'):
            (target / name).write_bytes(b'# existing')
        self.utils.available_plugins.append('caumax')

    def test_exact_official_zip_and_first_install_with_open_manager(self):
        self.assertEqual(hashlib.sha256(official._BUNDLE.read_bytes()).hexdigest(),
                         '1a0347da7647dbe72ae40e11e7aa6d73d36a082354f2ee3a0de957b27808b5cf')
        self.assertTrue(official.ensure_official_caumax())
        with zipfile.ZipFile(official._BUNDLE) as archive:
            self.assertEqual(len(archive.infolist()), 96)
            self.assertEqual(set(archive.namelist()), {
                file.relative_to(self.plugins).as_posix()
                for file in self.target.rglob('*') if file.is_file()})
            for name in archive.namelist():
                self.assertEqual(hashlib.sha256((self.plugins / name).read_bytes()).digest(),
                                 hashlib.sha256(archive.read(name)).digest(), name)
        self.assertEqual(self.values, {'/PythonPlugins/caumax': True,
                                       '/PythonPlugins/caumax_consulta': True,
                                       '/PythonPlugins/otro': False})
        self.installer.plugins.getAllInstalled.assert_called_once_with()
        self.installer.plugins.rebuild.assert_called_once_with()
        self.installer.pluginInstaller.exportPluginsToManager.assert_called_once_with()
        self.assertTrue(official.ensure_official_caumax())
        self.utils.updateAvailablePlugins.assert_called_once_with()
        self.utils.loadPlugin.assert_called_once_with('caumax')
        self.utils.startPlugin.assert_called_once_with('caumax')
        self.settings.sync.assert_called_once_with()
        self.assertEqual(self.toolbar.show.call_count, 2)

    def test_zip_manager_enables_only_newly_extracted_copies(self):
        key = '/PythonPlugins/caumax_consulta'
        metadata = self.hidro / 'metadata.txt'
        metadata.write_text('version=1.0.134')
        official.prepare_zip_activation()
        self.assertNotIn(key, self.values)
        self.values[key] = False
        official.prepare_zip_activation()
        self.assertFalse(self.values[key])
        timestamp = metadata.stat().st_mtime - 10
        os.utime(metadata, (timestamp, timestamp))
        official.prepare_zip_activation()
        self.assertTrue(self.values[key])
        self.assertFalse(self.values['/PythonPlugins/otro'])

    def test_existing_official_plugin_is_enabled_without_overwriting_or_reinstalling(self):
        self.existing()
        self.metadata['version'] = '3.5'
        self.values['/PythonPlugins/caumax'] = False
        with patch.object(official, '_BUNDLE', self.root / 'missing.zip'):
            self.assertTrue(official.ensure_official_caumax())
        self.assertTrue(self.values['/PythonPlugins/caumax'])
        self.assertEqual((self.target / '__init__.py').read_bytes(), b'# existing')
        self.assertEqual(len(list(self.target.iterdir())), 4)
        self.utils.startPlugin.assert_called_once_with('caumax')
        self.utils.updateAvailablePlugins.assert_not_called()

    def test_active_plugin_only_reshows_toolbar_without_writing_settings(self):
        self.start('caumax')
        self.values.update({'/PythonPlugins/caumax': True, '/PythonPlugins/caumax_consulta': True})
        self.assertTrue(official.ensure_official_caumax())
        self.toolbar.show.assert_called_once_with()
        self.utils.loadPlugin.assert_not_called()
        self.utils.startPlugin.assert_not_called()
        self.settings.setValue.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_already_installed_system_copy_is_not_masked_by_user_copy(self):
        system = self.root / 'system'
        self.existing(system / 'caumax')
        self.utils.plugin_paths.append(str(system))
        sys.path.insert(1, str(system))
        self.assertTrue(official.ensure_official_caumax())
        self.assertFalse(self.target.exists())
        self.utils.startPlugin.assert_called_once_with('caumax')

    def test_wrong_profile_and_development_sources_remain_untouched(self):
        with patch.object(official, '_ROOT', self.root / 'src/caumax_consulta'):
            self.assertFalse(official.ensure_official_caumax())
        self.utils.HOME_PLUGIN_PATH = str(self.root / 'other')
        self.assertFalse(official.ensure_official_caumax())
        self.utils.HOME_PLUGIN_PATH = None
        self.assertFalse(official.ensure_official_caumax())
        self.assertFalse(self.target.exists())
        self.assertFalse((self.root / 'other').exists())
        self.settings.setValue.assert_not_called()

    def test_invalid_archive_or_interrupted_extraction_leaves_no_partial_install(self):
        fake = self.root / 'altered.zip'
        fake.write_bytes(b'bad')
        with patch.object(official, '_BUNDLE', fake), self.assertRaises(official.OfficialCaumaxError):
            official.ensure_official_caumax()
        with patch.object(official.shutil, 'copyfileobj', side_effect=OSError('full')), \
                self.assertRaises(official.OfficialCaumaxError):
            official.ensure_official_caumax()
        with zipfile.ZipFile(fake, 'w') as archive:
            archive.writestr('caumax/../../outside.py', '')
        with patch.object(official, '_BUNDLE', fake), \
                patch.object(official, '_SHA256', hashlib.sha256(fake.read_bytes()).hexdigest()), \
                self.assertRaises(official.OfficialCaumaxError):
            official.ensure_official_caumax()
        self.assertEqual(list(self.plugins.iterdir()), [self.hidro])
        self.settings.setValue.assert_not_called()
        self.utils.loadPlugin.assert_not_called()

    def test_incomplete_or_incompatible_installation_is_preserved_and_not_executed(self):
        self.existing()
        for key, bad in [('version', '2.3'), ('name', 'Otro complemento')]:
            with patch.dict(self.metadata, {key: bad}), self.assertRaises(official.OfficialCaumaxError):
                official.ensure_official_caumax()
        (self.target / 'layers.py').unlink()
        with self.assertRaises(official.OfficialCaumaxError):
            official.ensure_official_caumax()
        self.assertEqual((self.target / '__init__.py').read_bytes(), b'# existing')
        self.assertFalse((self.target / 'layers.py').exists())
        self.settings.setValue.assert_not_called()
        self.utils.loadPlugin.assert_not_called()

    def test_module_shadowing_is_rejected(self):
        self.existing()
        (self.root / 'caumax.py').write_bytes(b'')
        sys.path.insert(0, str(self.root))
        with self.assertRaises(official.OfficialCaumaxError):
            official.ensure_official_caumax()
        self.utils.loadPlugin.assert_not_called()

    def test_failed_activation_does_not_persist_broken_state(self):
        self.existing()
        self.utils.startPlugin.side_effect = None
        self.utils.startPlugin.return_value = False
        with self.assertRaises(official.OfficialCaumaxError):
            official.ensure_official_caumax()
        self.settings.setValue.assert_not_called()
        self.toolbar.show.assert_not_called()
