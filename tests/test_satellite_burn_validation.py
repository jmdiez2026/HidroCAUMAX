import unittest
import numpy as np
from caumax_consulta.satellite_burn_validation import binary_metrics, probability_metrics

class BurnValidationTests(unittest.TestCase):
    def test_binary_metrics(self):
        pred = np.array([[1, 1], [0, 0]], bool)
        ref = np.array([[1, 0], [1, 0]], bool)
        m = binary_metrics(pred, ref)
        self.assertEqual((m["tp"], m["fp"], m["fn"], m["tn"]), (1, 1, 1, 1))
        self.assertEqual(m["iou"], 1/3)
        self.assertEqual(m["f1"], .5)

    def test_brier_only_accepts_calibrated_probability_range(self):
        m = probability_metrics(np.array([[.9, .1]]), np.array([[1, 0]]))
        self.assertAlmostEqual(m["brier"], .01)
        with self.assertRaises(ValueError): probability_metrics([[1.2]], [[1]])
