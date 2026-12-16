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


    def test_invalid_binary_cells_are_not_cast_to_burned(self):
        with self.assertRaises(ValueError):
            binary_metrics([[1, -9999]], [[1, 0]])
        self.assertEqual(binary_metrics([[1, -9999]], [[1, 0]], [[True, False]])["tp"], 1)


    def test_thresholds_exclude_nodata_and_excluded(self):
        from caumax_consulta.satellite_burn_validation import threshold_metrics
        m = threshold_metrics([[4, 2, -1, -2, 0]], [[1, 0, 1, 1, 0]])
        self.assertEqual(m["evaluated_cells"], 3)
        self.assertEqual(m["excluded_reference_cells"], 2)
        self.assertEqual(m["thresholds"]["3"]["iou"], 1.)
        self.assertEqual(m["thresholds"]["2"]["fp"], 1)
