"""Portable regression tests for the Windows result-folder relocation."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' if (ROOT / 'src').exists() else ROOT))

from caumax_consulta import results_migration as migration
from caumax_consulta import storage_layout as layout


class StorageV134Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.profile = self.base / 'old_qgis_profile' / 'HidroCAUMAX'
        self.plugin = self.base / 'old_plugin'
        self.target = self.base / 'Cdrive' / 'HidroCAUMAX'

    def write(self, name, data=b'file'):
        name.parent.mkdir(parents=True, exist_ok=True)
        name.write_bytes(data)
        return name

    def migrate(self, **kwargs):
        return migration.run_migration(old_profile=self.profile,
                plugin_root=self.plugin, destination_root=self.target, **kwargs)

    def test_windows_default_is_exactly_c_hidrocaumax(self):
        with patch.object(layout.os, 'name', 'nt'):
            self.assertEqual(str(layout.results_root()).replace('\\', '/'),
                             'C:/HidroCAUMAX')

    def test_preinstall_sources_survive_verified_copy(self):
        old = self.write(self.plugin/'ResolucionMejorada'/'mdt_25.tif', b'\x11' * 8192)
        gpkg = self.write(self.profile/'Capas_Generadas'/'cuenca.gpkg', b'GPKG')
        pdf = self.write(self.profile/'Informes'/'cuenca.pdf', b'PDF')
        source_po = self.write(self.plugin/'ResolucionMejorada'/
            'Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif', b'INPUT')
        report = self.migrate()
        self.assertTrue(report['ok'])
        self.assertEqual(report['copied'], 3)
        self.assertEqual((self.target/'ResolucionMejorada'/'mdt_25.tif').read_bytes(), old.read_bytes())
        self.assertEqual((self.target/'Capas_Generadas'/'cuenca.gpkg').read_bytes(), gpkg.read_bytes())
        self.assertEqual((self.target/'Informes'/'cuenca.pdf').read_bytes(), pdf.read_bytes())
        self.assertFalse((self.target/'ResolucionMejorada'/source_po.name).exists())
        self.assertTrue(all(path.is_file() for path in (old,gpkg,pdf,source_po)))
        again = self.migrate()
        self.assertTrue(again['ok'])
        self.assertEqual(again['copied'], 0)
        self.assertEqual(again['identical'], 3)

    def test_conflict_never_overwrites_or_deletes(self):
        current = self.write(self.plugin/'ResolucionMejorada'/'D8.tif',b'NEW')
        old = self.write(self.profile/'ResolucionMejorada'/'D8.tif',b'OLD')
        report = self.migrate()
        self.assertFalse(report['ok'])
        self.assertEqual(len(report['conflicts']),1)
        self.assertEqual((self.target/'ResolucionMejorada'/'D8.tif').read_bytes(),b'NEW')
        self.assertEqual(current.read_bytes(),b'NEW')
        self.assertEqual(old.read_bytes(),b'OLD')

    def test_cancellation_keeps_sources(self):
        old = self.write(self.plugin/'ResolucionMejorada'/'raster.tif', b'X'*100)
        report = self.migrate(cancelled=lambda: True)
        self.assertTrue(report['cancelled'])
        self.assertTrue(old.is_file())
        self.assertFalse((self.target/'ResolucionMejorada'/'raster.tif').exists())

    def test_only_the_target_namespace_may_be_created(self):
        with patch.object(layout, 'results_root', return_value=self.target):
            for bad in ('..','../Windows','C:/Windows','folder\\other',''):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    layout.results_directory(bad)


if __name__ == '__main__':
    unittest.main()
