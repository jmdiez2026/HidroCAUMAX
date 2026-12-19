from types import SimpleNamespace
import subprocess
import unittest
from unittest.mock import patch
from caumax_consulta import dem_hydrology


class GrassFlagTests(unittest.TestCase):
    def test_old_and_new_flags_are_detected_without_starting_session(self):
        for help_text,expected in ((b'usage: grass --tmp-location CRS --exec', '--tmp-location'),
                (b'usage: grass --tmp-project CRS --exec', '--tmp-project'),
                (b'--tmp-location deprecated; --tmp-project CRS','--tmp-project')):
            with self.subTest(help_text=help_text),patch.object(dem_hydrology.subprocess,'run',
                   return_value=SimpleNamespace(stdout=help_text)) as probe:
                self.assertEqual(dem_hydrology._grass_temporary_flag(['grass'],env={},cwd='.'),expected)
                self.assertEqual(probe.call_args.args[0],['grass','--help'])
    def test_probe_timeout_keeps_previous_invocation(self):
        with patch.object(dem_hydrology.subprocess,'run',side_effect=subprocess.TimeoutExpired('grass',8)):
            self.assertEqual(dem_hydrology._grass_temporary_flag(['grass'],env={},cwd='.'),'--tmp-project')

if __name__=='__main__':
    unittest.main()
