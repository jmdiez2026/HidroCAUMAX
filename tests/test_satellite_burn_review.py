"""Pruebas de independencia entre clasificación automática y supervisada."""
import unittest
import numpy as np
from caumax_consulta.satellite_burn_review import (
    BurnReview, CONFIRMED, CORRECTED, EXCLUDED, NO_DATA, UNTOUCHED,
)

class BurnReviewTests(unittest.TestCase):
    def setUp(self):
        self.initial = np.array([[0, 1, 2], [3, 4, NO_DATA]], dtype=np.int8)
        self.review = BurnReview(self.initial)

    def test_confirm_keeps_classes_and_marks_them_confirmed(self):
        self.review.confirm(np.array([[False, True, False], [False, False, False]]))
        self.assertEqual(self.review.reviewed[0, 1], 1)
        self.assertEqual(self.review.status[0, 1], CONFIRMED)
        self.assertEqual(self.review.automatic.tolist(), self.initial.tolist())

    def test_assignment_changes_only_reviewed_copy(self):
        mask = np.array([[False, False, True], [False, False, False]])
        self.review.assign(mask, 4)
        self.assertEqual(self.review.reviewed[0, 2], 4)
        self.assertEqual(self.review.automatic[0, 2], 2)
        self.assertEqual(self.review.status[0, 2], CORRECTED)

    def test_exclude_and_revert_are_audited(self):
        mask = np.array([[False, False, False], [False, True, False]])
        self.review.assign(mask, EXCLUDED)
        self.assertEqual(self.review.reviewed[1, 1], EXCLUDED)
        self.review.revert(mask)
        self.assertEqual(self.review.reviewed[1, 1], 4)
        self.assertEqual(self.review.status[1, 1], UNTOUCHED)
        self.assertEqual([x["action"] for x in self.review.history], ["assign", "revert"])

    def test_invalid_shapes_classes_and_empty_selection_are_rejected(self):
        with self.assertRaises(ValueError): self.review.confirm(np.ones((1, 1), bool))
        with self.assertRaises(ValueError): self.review.assign(np.ones((2, 3), bool), 5)
        with self.assertRaises(ValueError): self.review.assign(np.zeros((2, 3), bool), 1)

    def test_snapshot_is_independent_and_original_is_read_only(self):
        snapshot = self.review.snapshot()
        snapshot["reviewed"][0, 0] = 4
        self.assertEqual(self.review.reviewed[0, 0], 0)
        with self.assertRaises(ValueError): self.review.automatic[0, 0] = 4


    def test_cannot_reclassify_missing_observations(self):
        self.review.assign(np.ones(self.initial.shape, bool), 4)
        self.assertEqual(self.review.reviewed[1, 2], NO_DATA)
        self.assertEqual(self.review.status[1, 2], UNTOUCHED)


    def test_every_whole_class_transition_preserves_other_pixels_and_original(self):
        sources = (0, 2, 3, 4, EXCLUDED)
        for source in sources:
            for target in sources:
                if source == target:
                    continue
                with self.subTest(source=source, target=target):
                    review = BurnReview(self.initial)
                    review.assign(review.class_mask(4), EXCLUDED) if source == EXCLUDED else None
                    before = review.reviewed.copy()
                    mask = review.class_mask(source)
                    self.assertTrue(mask.any())
                    if source == 2:
                        self.assertEqual(mask.sum(), 2)
                    review.assign(mask, target)
                    np.testing.assert_array_equal(review.reviewed[mask], target)
                    np.testing.assert_array_equal(review.reviewed[~mask], before[~mask])
                    np.testing.assert_array_equal(review.automatic, self.initial)
                    self.assertEqual(review.reviewed[1, 2], NO_DATA)
                    self.assertEqual(review.history[-1]['pixels'], int(mask.sum()))

    def test_class_mask_uses_current_review_and_never_nodata(self):
        review = self.review
        review.assign(review.class_mask(2), 3)
        mask = review.class_mask(3)
        self.assertEqual(mask.sum(), 3)
        review.revert(mask)
        np.testing.assert_array_equal(review.reviewed, self.initial)
        with self.assertRaises(ValueError):
            review.class_mask(NO_DATA)
