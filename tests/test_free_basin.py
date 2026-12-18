import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from caumax_consulta.free_basin import build_free_basin, free_basin_bounds

class FreeBasinTests(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        self.option = SimpleNamespace(available=True, resolution_m=25.)
        self.full = SimpleNamespace(analysis=SimpleNamespace(touches_boundary=False))
        self.clipped = SimpleNamespace(analysis=SimpleNamespace(touches_boundary=True))

    def test_exact_outlet_and_expansion(self):
        with patch('caumax_consulta.free_basin.discover_resolutions', return_value=[self.option]) as discover, \
             patch('caumax_consulta.free_basin.download_dem', side_effect=lambda o,b,c,p,**kw:p) as download, \
             patch('caumax_consulta.free_basin.analyze_dem', side_effect=[self.clipped,self.full]) as analyze:
            result = build_free_basin(400123.4, 4600123.6, self.cache.name)
            self.assertIs(result,self.full)
            self.assertEqual(download.call_count,2)
            self.assertEqual(discover.call_args.kwargs['resolutions'], (25.,))
            for call in analyze.call_args_list:
                self.assertEqual(call.args[1:3],(400123.4,4600123.6))
                self.assertFalse(call.kwargs['snap_enabled'])
            self.assertEqual(download.call_args_list[1].args[1],free_basin_bounds(400123.4,4600123.6,1))

    def test_truncated_result_never_returns(self):
        with patch('caumax_consulta.free_basin.discover_resolutions', return_value=[self.option]), \
             patch('caumax_consulta.free_basin.download_dem', side_effect=lambda o,b,c,p,**kw:p), \
             patch('caumax_consulta.free_basin.analyze_dem', return_value=self.clipped) as analyze:
            with self.assertRaisesRegex(ValueError,'truncada'):
                build_free_basin(400123,4600123,self.cache.name)
            self.assertEqual(analyze.call_count,5)

    def test_cancel_before_network(self):
        with patch('caumax_consulta.free_basin.discover_resolutions') as discover:
            with self.assertRaises(InterruptedError):
                build_free_basin(400123,4600123,self.cache.name,cancelled=lambda:True)
            discover.assert_not_called()

    def test_unavailable_source(self):
        with patch('caumax_consulta.free_basin.discover_resolutions', return_value=[]), \
             patch('caumax_consulta.free_basin.download_dem') as download:
            with self.assertRaisesRegex(ValueError,'MDT25'):
                build_free_basin(400123,4600123,self.cache.name)
            download.assert_not_called()
