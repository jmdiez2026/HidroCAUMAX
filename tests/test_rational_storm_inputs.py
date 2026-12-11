"""Read the basic runoff threshold from accepted rational inputs."""

from types import SimpleNamespace
import unittest

from caumax_consulta.rational_storm_inputs import (
    runoff_context_from_effective_inputs, saved_native_runoff_context,
)


class RationalStormInputsTests(unittest.TestCase):
    def test_runoff_uses_basic_po_not_corrected_po_prime(self):
        inputs = {
            'txtCFactor': 0.31,
            'txtP0': 18.22,
            'txtCorrectedP0': 18.37,
        }

        self.assertEqual(runoff_context_from_effective_inputs(inputs), {
            'coefficient': 0.31,
            'threshold_mm': 18.22,
        })

    def test_saved_context_reads_basic_po_only_for_matching_accepted_run(self):
        inputs = {
            'txtCFactor': 0.31,
            'txtP0': 18.22,
            'txtCorrectedP0': 18.37,
        }
        query = SimpleNamespace(rational_context={
            'flow_result': {'inputs': inputs, 'period': 100.0},
        })

        self.assertEqual(saved_native_runoff_context(query, period=100.0), {
            'coefficient': 0.31,
            'threshold_mm': 18.22,
        })
        self.assertIsNone(saved_native_runoff_context(query, period=25.0))


if __name__ == '__main__':
    unittest.main()
