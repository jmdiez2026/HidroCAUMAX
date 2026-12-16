"""Pruebas del clasificador preliminar de evidencia de área quemada."""
import unittest
import numpy as np
from caumax_consulta.satellite_burn_classification import CLASSES, NO_DATA, classify_burn_probability

class BurnClassificationTests(unittest.TestCase):
    def test_strong_consistent_spectral_change_ranks_above_weak_change(self):
        before = np.full((2, 3), .75, np.float32)
        after = np.array([[.72, .60, .40], [.20, .10, .70]], np.float32)
        result = classify_burn_probability(before, after,
            ndvi_before=np.full((2, 3), .75),
            ndvi_after=np.array([[.73, .65, .35], [.2, .1, .74]]),
            ndmi_before=np.full((2, 3), .5),
            ndmi_after=np.array([[.49, .4, .2], [.1, .1, .49]]))
        self.assertGreater(result["score"][0, 2], result["score"][0, 0])
        self.assertEqual(len(CLASSES), 5)

    def test_no_data_mask_and_invalid_nbr_are_not_low_probability(self):
        before = np.array([[.8, np.nan], [1.2, .7]], np.float32)
        after = np.array([[.2, .3], [.1, .7]], np.float32)
        result = classify_burn_probability(before, after, valid_mask=[[True, True], [True, False]])
        self.assertEqual(result["classes"].tolist(), [[4, NO_DATA], [NO_DATA, NO_DATA]])
        self.assertTrue(np.isnan(result["score"][0, 1]))

    def test_thermal_support_only_adjusts_existing_spectral_evidence(self):
        before = np.full((1, 2), .7)
        after = np.array([[.69, .2]])
        baseline = classify_burn_probability(before, after)
        result = classify_burn_probability(before, after, thermal_support=[[True, True]])
        self.assertAlmostEqual(result["score"][0, 0], min(1., baseline["score"][0, 0] + .10))
        self.assertAlmostEqual(result["score"][0, 1], min(1., baseline["score"][0, 1] + .10))

    def test_optional_indices_need_both_dates_and_same_shape(self):
        values = np.full((2, 2), .5)
        with self.assertRaisesRegex(ValueError, "dos fechas"):
            classify_burn_probability(values, values, ndvi_before=values)
        with self.assertRaisesRegex(ValueError, "misma malla"):
            classify_burn_probability(values, values, ndmi_before=np.ones((3, 3)), ndmi_after=np.ones((3, 3)))

    def test_mirbi_increase_contributes_to_burn_evidence(self):
        nbr = np.full((1, 2), .6)
        baseline = classify_burn_probability(nbr, nbr)
        result = classify_burn_probability(nbr, nbr,
            mirbi_before=np.array([[1., 1.]]), mirbi_after=np.array([[1., 2.]]))
        self.assertGreater(result["score"][0, 1], baseline["score"][0, 1])

    def test_optional_indices_missing_pixels_are_not_fabricated(self):
        values = np.full((1, 2), .7)
        first = np.array([[.8, np.nan]])
        second = np.array([[.2, .1]])
        result = classify_burn_probability(values, np.array([[.2, .2]]), ndvi_before=first, ndvi_after=second)
        self.assertTrue(np.isfinite(result["score"]).all())
        self.assertLess(result["score"][0, 1], result["score"][0, 0])


    def test_nodata_in_optional_indices_does_not_add_false_evidence(self):
        a, b = np.array([[.8, .8]]), np.array([[.4, .4]])
        baseline = classify_burn_probability(a, b)
        actual = classify_burn_probability(a, b, ndvi_before=[[.8, .8]],
                                             ndvi_after=[[-9999, -9999]],
                                             mirbi_before=[[-9999, 2]], mirbi_after=[[2, -9999]])
        np.testing.assert_allclose(actual["score"], baseline["score"])
