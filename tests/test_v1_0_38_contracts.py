"""Release v1.0.38 packaging contracts for IC-5.2 application storage."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'src/caumax_consulta'


class V138ReleaseContracts(unittest.TestCase):
    def test_metadata_and_readme_match_the_release(self):
        metadata = (PLUGIN/'metadata.txt').read_text(encoding='utf-8')
        version = next(line.partition('=')[2] for line in metadata.splitlines() if line.startswith('version='))
        self.assertGreaterEqual(tuple(map(int, version.split('.'))), (1, 0, 38))
        readme = (PLUGIN/'README.md').read_text(encoding='utf-8')
        self.assertIn(f'versión técnica del paquete es **{version}**', readme)
        for marker in ('Guardar Aplicación', 'IC-5.2 Aplicaciones',
                       'IC-5.2 Método Racional_X347325_Y4682200.json'):
            self.assertIn(marker, readme)

    def test_main_readme_has_release_downloads(self):
        readme = (ROOT/'README.md').read_text(encoding='utf-8')
        metadata = (PLUGIN/'metadata.txt').read_text(encoding='utf-8')
        version = next(line.partition('=')[2] for line in metadata.splitlines() if line.startswith('version='))
        package = 'HidroCAUMAX_v' + version.replace('.', '_')
        download = '/releases/download/v' + version + '/' + package
        self.assertIn(download + '.zip', readme)
        if version in ('1.0.125', '1.0.126', '1.0.127', '1.0.128', '1.0.129', '1.0.130', '1.0.131', '1.0.132'):
            self.assertNotIn(download + '_Setup.exe', readme)
            self.assertNotIn(package + '_Setup.exe', (PLUGIN/'README.md').read_text(encoding='utf-8'))

    def test_legacy_folder_is_only_renamed_not_deleted_by_installer(self):
        installer = (ROOT/'packaging/windows/installer.nsi').read_text(encoding='utf-8')
        self.assertIn('applications_merge_pending:', installer)
        self.assertIn('applications_ready:', installer)
        self.assertIn('IC-5.2 Aplicaciones', installer)
        self.assertNotIn('RMDir /r', installer)
        self.assertNotIn('Delete "C:', installer)

    def test_documented_application_directory_and_saves(self):
        code = (PLUGIN/'basin_dialog.py').read_text(encoding='utf-8')
        self.assertIn('default_application_path(self.analysis)', code)
        self.assertIn("'Guardar Aplicación' if is_rational_query(self.query) else 'Guardar Consulta'", code)
        store = (PLUGIN/'application_storage.py').read_text(encoding='utf-8')
        self.assertIn("LEGACY_FOLDER = 'Proyectos'", store)


if __name__ == '__main__':
    unittest.main()
