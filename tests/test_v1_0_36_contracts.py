"""Version 1.0.36 invariants for the safe installer and smoother P₀ ramp."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'src/caumax_consulta'


class V136Contracts(unittest.TestCase):
    def test_metadata_and_po_are_packaged(self):
        metadata = (PLUGIN/'metadata.txt').read_text(encoding='utf-8')
        version = next(line.partition('=')[2] for line in metadata.splitlines() if line.startswith('version='))
        self.assertGreaterEqual(tuple(map(int, version.split('.'))), (1, 0, 36))
        reference = PLUGIN / 'ResolucionMejorada'
        self.assertTrue((reference/'Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif').is_file())
        self.assertTrue((reference/'Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif.aux.xml').is_file())

    def test_installer_creates_external_results_and_never_overwrites_p0(self):
        source = (ROOT/'packaging/windows/installer.nsi').read_text(encoding='utf-8')
        self.assertIn('!else\n  StrCpy $ResultsPath "C:\\HidroCAUMAX"\n!endif', source)
        root = '$ResultsPath' + chr(92)
        for folder in ('Capas_Generadas', 'Informes', 'PoRecortes', 'PdRecortes', 'ResolucionMejorada', 'IC-5.2 Aplicaciones'):
            self.assertIn('CreateDirectory "' + root + folder + '"', source)
        for suffix in ('.tif', '.tif.aux.xml'):
            name = 'Po_Spain_CLC2000_100x100_30N_AdrLBallesteros' + suffix
            self.assertIn('IfFileExists "' + root + 'ResolucionMejorada' + chr(92) + name + '"', source)
            self.assertIn('CopyFiles /SILENT', source)
        self.assertIn('Rename "' + root[:-1] + chr(92) + 'Proyectos" "' +
                      root[:-1] + chr(92) + 'IC-5.2 Aplicaciones"', source)
        self.assertIn('IfErrors results_failed', source)
        self.assertNotIn('Selecciona el perfil de QGIS', source)
        self.assertNotIn('Otros perfiles, complementos y datos se conservan.', source)
        self.assertIn('!define HCAU_PROFILE_NAME "default"', source)
        self.assertIn('StrCpy $ProfileName "${HCAU_PROFILE_NAME}"', source)
        self.assertNotIn('RMDir /r', source)

    def test_po_render_is_continuous_automatically_stretched(self):
        code = (PLUGIN/'po_style.py').read_text(encoding='utf-8')
        for fragment in ('PO_GRADUAL_STOPS = 129', 'PO_PERCENTILES = (0.02, 0.98)',
                         'QgsColorRampShader.Continuous', 'setUseContinuousLegend(low != high)',
                         'HidroCAUMAX/po_display_range_mm', 'histogramVector'):
            self.assertIn(fragment, code)
        self.assertNotIn('CopyFiles /SILENT', code)
        source = (PLUGIN/'improved_storage.py').read_text(encoding='utf-8')
        self.assertNotIn('_copy_missing(source, export_directory() / PO_USER_FILENAME', source)

    def test_compact_four_actions_keep_texts_and_accessibility(self):
        code = (PLUGIN/'basin_dialog.py').read_text(encoding='utf-8')
        for text in ('Nueva selección', 'Ajuste Punto de Cierre', 'Borrar Delineado',
                     'Generar capas D8', 'resolution_actions.setColumnStretch(self._resolution_action_columns, 1)',
                     'padding: 2px 3px'):
            self.assertIn(text, code)


if __name__ == '__main__':
    unittest.main()
