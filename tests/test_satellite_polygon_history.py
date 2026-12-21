"""Editable burn polygons coexist with raster-only reviews and later class edits."""
import base64
from copy import deepcopy
import json
import unittest
import zlib

import numpy as np

from caumax_consulta.satellite_burn_review import (
    BurnReview, CONFIRMED, CORRECTED, EXCLUDED, NO_DATA, UNTOUCHED, validate_polygon_history,
)


class PolygonHistoryTests(unittest.TestCase):
    def setUp(self):
        self.original = np.array([[0, 1, 2, NO_DATA], [3, 4, 0, 2], [2, 0, 1, 4]], np.int8)
        self.review = BurnReview(self.original)
        self.left = np.zeros_like(self.original, bool)
        self.left[:2, :3] = True
        self.right = np.zeros_like(self.original, bool)
        self.right[:, 2:] = True
        self.left_points = [(-.5, 0), (3, 0), (3, 2), (-.5, 2)]
        self.right_points = [(2, 0), (4, 0), (4, 3), (2, 3)]

    def check_review(self, expected):
        np.testing.assert_array_equal(self.review.automatic, self.original)
        np.testing.assert_array_equal(self.review.reviewed, expected)
        np.testing.assert_array_equal(self.review.status, np.where(
            self.original == NO_DATA, UNTOUCHED, np.where(expected == self.original, CONFIRMED, CORRECTED)))
        validate_polygon_history(self.review.history, self.original.shape)

    def test_overlap_and_original_sequence_survive_json(self):
        r = self.review
        self.assertEqual(r.apply_polygon(self.left, self.left_points, 'assign', 4), 6)
        self.assertEqual(len(r.history), 1)
        self.assertEqual(r.status[2, 3], UNTOUCHED)
        r.confirm_pending()
        self.assertEqual(r.apply_polygon(self.right, self.right_points, 'assign', EXCLUDED), 5)
        first, second = r.polygons()
        self.assertEqual([first['sequence'], second['sequence']], [1, 3])
        self.assertEqual(first['vertices'][0], [-.5, 0.])
        self.assertEqual(first['from_classes'], {'0': 2, '1': 1, '2': 1, '3': 1, '4': 1})
        original_log = deepcopy(r.history)
        r.edit_polygon(1, code=3)
        self.assertEqual(r.history[:3], original_log)
        self.assertEqual(r.polygons()[0]['assigned_code'], 3)
        self.check_review([[3, 3, -2, -1], [3, 3, -2, -2], [2, 0, -2, -2]])
        r.history = json.loads(json.dumps(r.history))
        r.edit_polygon(3, enabled=False)
        self.assertFalse(r.polygons()[1]['enabled'])
        self.check_review([[3, 3, 3, -1], [3, 3, 3, 2], [2, 0, 1, 4]])
        r.edit_polygon(3, enabled=True)
        self.check_review([[3, 3, -2, -1], [3, 3, -2, -2], [2, 0, -2, -2]])

    def test_legacy_baseline_and_later_class_mask_are_not_reinterpreted(self):
        r = self.review
        r.assign(r.class_mask(2), 3)
        # Older archives can lack the masks needed to replay their own history.
        r.history = [{'action': 'assign'}]
        validate_polygon_history(r.history, self.original.shape)
        r.apply_polygon(self.left, self.left_points, 'revert')
        r.confirm_pending()
        r.assign(r.class_mask(3), 4)
        r.edit_polygon(2, enabled=False)
        self.check_review([[0, 3, 3, -1], [4, 4, 0, 4], [4, 0, 4, 4]])
        r.edit_polygon(2, code=0, enabled=True)
        self.check_review([[0, 0, 0, -1], [4, 0, 0, 4], [4, 0, 4, 4]])
        self.assertEqual(r.polygons()[0]['action'], 'assign')

    def test_confirmation_and_reset_start_a_new_editable_series(self):
        r = self.review
        r.apply_polygon(self.left, self.left_points, 'confirm')
        r.confirm_pending()
        r.edit_polygon(1, code=4)
        r.reset_polygons(r.status != UNTOUCHED)
        self.assertEqual(r.polygons(), [])
        self.assertEqual(r.history[-1]['scope'], 'reset')
        np.testing.assert_array_equal(r.status, 0)
        np.testing.assert_array_equal(r.reviewed, self.original)
        r.apply_polygon(self.right, self.right_points, 'assign', 0)
        with self.assertRaises(ValueError):
            r.edit_polygon(1, enabled=True)
        r.edit_polygon(r.polygons()[0]['sequence'], enabled=False)
        self.check_review(self.original)

    def test_input_and_snapshot_are_detached(self):
        r = self.review
        r.apply_polygon(self.left, self.left_points, 'assign', 0)
        self.left_points.clear()
        r.snapshot()['history'][0]['vertices'].clear()
        r.polygons()[0]['from_classes'].clear()
        self.assertEqual(len(r.polygons()[0]['vertices']), 4)
        self.assertTrue(r.polygons()[0]['from_classes'])

    def test_bad_geometry_and_edits_do_not_change_state(self):
        r = self.review
        for points in ([], self.left_points[:2], [(1., 2.)] * 2 + [(float('nan'), 0)]):
            with self.assertRaises(ValueError):
                r.apply_polygon(self.left, points, 'assign', 3)
        self.assertFalse(r.history)
        r.apply_polygon(self.left, self.left_points, 'assign', 0)
        for changes in ({'code': True}, {'enabled': 1}, {'code': NO_DATA}, {}):
            with self.assertRaises(ValueError):
                r.edit_polygon(1, **changes)
        self.assertEqual(len(r.history), 1)

    def test_malformed_replay_is_rejected_without_partial_edits(self):
        r = self.review
        r.assign(r.class_mask(0), 2)
        r.apply_polygon(self.left, self.left_points, 'assign', 3)
        r.edit_polygon(2, enabled=False)
        oversized = base64.b64encode(zlib.compress(bytes(100000))).decode()
        for index, key, value in (
                (1, 'mask', '%%%'), (1, 'mask', oversized), (1, 'mask_shape', [4, 3]),
                (1, 'baseline', oversized), (1, 'vertices', [[0, 1]]),
                (1, 'assigned_code', 9), (1, 'pixels', 99),
                (2, 'polygon_sequence', 1), (2, 'enabled', 'false')):
            with self.subTest(field=key), self.assertRaises(ValueError):
                damaged = deepcopy(r.history)
                damaged[index][key] = value
                validate_polygon_history(damaged, self.original.shape)
        r.history[1]['mask'] = oversized
        before = r.snapshot()
        with self.assertRaises(ValueError):
            r.edit_polygon(2, enabled=True)
        self.assertEqual(r.history, before['history'])
        np.testing.assert_array_equal(r.reviewed, before['reviewed'])
        np.testing.assert_array_equal(r.status, before['status'])
