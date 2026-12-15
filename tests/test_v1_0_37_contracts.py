"""Dependency-free checks for the IC-5.2 application storage contract."""
from pathlib import Path
import ast
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'src' / 'caumax_consulta'


class V137Contracts(unittest.TestCase):
    def source(self, name):
        return (PLUGIN / name).read_text(encoding='utf-8')

    def test_application_path_and_snzi_folders_are_separate(self):
        contents = self.source('consultation_paths.py')
        self.assertIn("APPLICATIONS_FOLDER = 'IC-5.2 Aplicaciones'", contents)
        self.assertIn("CONSULTATION_FOLDER = 'ConsultaMapasMaximos'", contents)
        self.assertIn("def application_directory(", contents)
        self.assertIn("def default_application_path(", contents)
        self.assertIn("IC-5.2 Método Racional_X{round(x)}_Y{round(y)}.hidrocuenca", contents)

    def test_button_and_choosers_use_ic52_paths_only_for_rational(self):
        contents = self.source('basin_dialog.py')
        self.assertIn("'Guardar APLICACIÓN' if is_rational_query(query)", contents)
        self.assertIn("'Guardar Aplicación' if is_rational_query(self.query)", contents)
        self.assertIn("default_application_path(self.analysis)", contents)
        self.assertIn("if is_rational_query(self.query)", contents)
        self.assertIn("else default_consultation_path()", contents)
        self.assertIn("application_directory() if is_rational_query(self.query)", contents)

    def test_migration_retains_originals_on_collision(self):
        contents = self.source('application_storage.py')
        for fragment in ("LEGACY_FOLDER = 'Proyectos'",
                         "APPLICATIONS_FOLDER = 'IC-5.2 Aplicaciones'",
                         "if not _same_contents(source, target):",
                         "old.rename(new)", "source.unlink()",
                         "raise OSError(", "destination.open('xb')"):
            self.assertIn(fragment, contents)
        self.assertNotIn('shutil.rmtree', contents)

    def test_windows_installer_creates_new_root_and_renames_old_folder(self):
        installer = (ROOT / 'packaging/windows/installer.nsi').read_text(encoding='utf-8')
        backslash = chr(92)
        self.assertIn(r'StrCpy $ResultsPath "C:\HidroCAUMAX"', installer)
        origin = '$ResultsPath' + backslash + 'Proyectos'
        target = '$ResultsPath' + backslash + 'IC-5.2 Aplicaciones'
        self.assertIn('Rename "' + origin + '" "' + target + '"', installer)
        self.assertIn('CreateDirectory "' + target + '"', installer)
        self.assertIn("IfFileExists \"" + target + backslash + '.\" applications_merge_pending', installer)
        self.assertNotIn('RMDir /r "' + origin, installer)

    def test_migration_of_older_profile_projects_targets_new_folder(self):
        migrated = self.source('results_migration.py')
        self.assertIn("'IC-5.2 Aplicaciones' if name == 'Proyectos'", migrated)
        native = self.source('native_plugin.py')
        self.assertIn('from .consultation_paths import application_directory', native)

    def test_all_changed_python_modules_parse(self):
        for name in ('application_storage.py', 'consultation_paths.py',
                     'results_migration.py', 'basin_dialog.py', 'native_plugin.py'):
            ast.parse(self.source(name))

if __name__ == '__main__':
    unittest.main()
