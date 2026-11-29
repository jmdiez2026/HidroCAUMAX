"""Release v1.0.38 packaging contracts for IC-5.2 application storage."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'src/caumax_consulta'


class V138ReleaseContracts(unittest.TestCase):
    def test_metadata_and_readme_match_the_release(self):
        metadata = (PLUGIN/'metadata.txt').read_text(encoding='utf-8')
        self.assertIn('version=1.0.38', metadata)
        readme = (PLUGIN/'README.md').read_text(encoding='utf-8')
        self.assertIn('versión técnica del paquete es **1.0.38**', readme)
        for marker in ('Guardar Aplicación', 'IC-5.2 Aplicaciones',
                       'IC-5.2 Método Racional_X347325_Y4682200.json'):
            self.assertIn(marker, readme)

    def test_main_readme_has_new_installer_links(self):
        readme = (ROOT/'README.md').read_text(encoding='utf-8')
        self.assertIn('HidroCAUMAX_v1_0_38_Setup.exe', readme)
        self.assertIn('HidroCAUMAX_v1_0_38.zip', readme)
        self.assertIn('/releases/download/v1.0.38/', readme)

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
        self.assertIn("'Guardar Aplicación' if is_rational_query(query)", code)
        store = (PLUGIN/'application_storage.py').read_text(encoding='utf-8')
        self.assertIn("LEGACY_FOLDER = 'Proyectos'", store)


if __name__ == '__main__':
    unittest.main()
