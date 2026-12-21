"""Geometry of the satellite polygon editor, independent of Qt and QGIS."""
import unittest

from caumax_consulta.polygon_trace import edge_crossing, inside_edge, snap_edge, trace_edge


BOX = [(0, 0), (12, 0), (12, 8), (0, 8)]


class PolygonTraceTests(unittest.TestCase):
    def test_project_to_segment_including_tolerance_limit_and_closing_edge(self):
        self.assertEqual(snap_edge(BOX, [4, -2], 2), (2, (4, 0), 0))
        self.assertIsNone(snap_edge(BOX, (4, -2), 1.99))
        self.assertEqual(snap_edge(BOX, (-1, 3), 1), (1, (0, 3), 3))
        self.assertIsNone(snap_edge(BOX, (6, 4), 3))
        self.assertIsNone(snap_edge(BOX, (-1, -1), 1))  # beyond both segments

    def test_diagonal_projection_and_exact_corner_preference(self):
        triangle = [[0, 0], [8, 8], [0, 8]]
        distance, point, index = snap_edge(triangle, [5, 3], 2)
        self.assertAlmostEqual(distance, 2 ** .5)
        self.assertEqual((point, index), ((4, 4), 0))
        distance, point, index = snap_edge(BOX, (11.75, .25), 2)
        self.assertEqual((distance, point, index), (.125 ** .5, (12, 0), 1))
        self.assertEqual(snap_edge(BOX, (11, .2), 2)[1:], ((11, 0), 0))
        self.assertEqual(snap_edge(BOX, (0, 8), 0), (0, (0, 8), 3))

    def check_walk(self, vertices, first, last, via):
        a = snap_edge(vertices, first, 0)
        b = snap_edge(vertices, last, 0)
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertEqual(trace_edge(vertices, a, b), [*via, last])
        self.assertEqual(trace_edge(vertices, b, a), [*reversed(via), first])

    def test_same_edge_and_coincident_points(self):
        self.check_walk(BOX, (1, 0), (11, 0), [])
        self.check_walk(BOX, (0, 7), (0, 1), [])
        self.check_walk(BOX, (0, 0), (12, 0), [])
        a = snap_edge(BOX, (0, 0), 1)
        self.assertEqual(trace_edge(BOX, a, a), [])
        self.assertEqual(trace_edge(BOX, a, (0, (0, 0), 3)), [])

    def test_shortest_arc_in_both_directions_across_closure(self):
        for ring in (BOX, BOX[::-1], BOX + [BOX[0]]):
            with self.subTest(ring=ring):
                self.check_walk(ring, (2, 0), (0, 3), [(0, 0)])
                self.check_walk(ring, (4, 8), (3, 0), [(0, 8), (0, 0)])
                self.check_walk(ring, (12, 2), (6, 8), [(12, 8)])

    def test_shorter_distance_can_have_more_vertices(self):
        dense = [(0, 0), (2, 0), (4, 0), (6, 0), (8, 0), (10, 0)] + BOX[1:]
        self.check_walk(dense, (0, 1), (12, 2), dense[:7])
        self.assertEqual(trace_edge(BOX, snap_edge(BOX, (6, 0), 0), snap_edge(BOX, (6, 8), 0)),
                         [(12, 0), (12, 8), (6, 8)])

    def test_repeated_points_keep_source_indices_and_emit_each_corner_once(self):
        ring = [[0, 0], [0, 0], [12, 0], [12, 8], [0, 8], [0, 8], [0, 0]]
        self.assertEqual(snap_edge(ring, (-1, 5), 1), (1, (0, 5), 5))
        self.check_walk(ring, (2, 8), (1, 0), [(0, 8), (0, 0)])
        self.check_walk(ring, (0, 8), (0, 0), [])
        self.check_walk(ring, (0, 0), (4, 8), [(0, 8)])

    def test_complementary_arc_on_same_edge_and_opposite_edges(self):
        a = snap_edge(BOX, (3, 0), 0)
        b = snap_edge(BOX, (9, 0), 0)
        self.assertEqual(trace_edge(BOX, a, b, long_way=True),
                         [(0, 0), (0, 8), (12, 8), (12, 0), (9, 0)])
        self.assertEqual(trace_edge(BOX, b, a, long_way=True),
                         [(12, 0), (12, 8), (0, 8), (0, 0), (3, 0)])
        c = snap_edge(BOX, (4, 8), 0)
        self.assertEqual(trace_edge(BOX, a, c, long_way=True), [(12, 0), (12, 8), (4, 8)])
        d = snap_edge(BOX, (9, 8), 0)
        self.assertEqual(trace_edge(BOX, a, d, long_way=True), [(0, 0), (0, 8), (9, 8)])
        self.assertEqual(trace_edge(BOX, a, a, long_way=True), [])

    def test_inside_excludes_border_and_concave_notch(self):
        ring = [(0, 0), (4, 0), (4, 3), (7, 3), (7, 8), (0, 8)]
        for points in (ring, ring[::-1], ring + [ring[0]]):
            for p in ([1, 3], (2, 2), (6, 4)):
                self.assertTrue(inside_edge(points, p))
            for p in ((5, 1), (0, 7), (3, 0), (4, 3), (5, 3), (10, 4), (-1, 3)):
                self.assertFalse(inside_edge(points, p))

    def test_first_true_crossing_even_when_both_ends_outside(self):
        a = edge_crossing(BOX, [-3, 2], [15, 2])
        b = edge_crossing(BOX, [15, 2], [-3, 2])
        self.assertEqual(a, (0., (0, 2), 3))
        self.assertEqual(b, (0., (12, 2), 1))
        self.assertEqual(trace_edge(BOX, a, b), [(0, 0), (12, 0), (12, 2)])
        self.assertEqual(edge_crossing(BOX, (2, 2), (2, 9)), (0., (2, 8), 2))
        self.assertEqual(edge_crossing(BOX, (0, 2), (15, 2)), b)

    def test_crossing_vertex_versus_tangent_and_repeated_corner(self):
        for ring in (BOX, BOX[::-1], [BOX[0], *BOX, BOX[0]]):
            hit = edge_crossing(ring, (-2, -2), (3, 3))
            self.assertEqual(hit[:2], (0., (0, 0)))
            self.assertEqual(trace_edge(ring, hit, snap_edge(ring, (4, 0), 0)), [(4, 0)])
            for first, last in (((-2, 2), (2, -2)), ((2, -2), (-2, 2)),
                                ((-1, 0), (13, 0)), ((0, 2), (4, 2)), ((3, 1), (3, 8)),
                                ((3, 2), (3, 2)), ((2, 3), (3, 4)), ((-1, 0), (-1, 8))):
                self.assertIsNone(edge_crossing(ring, first, last))

    def test_skip_tangent_before_actual_cut(self):
        ring = [(0, 2), (2, 0), (4, 2), (6, 2), (6, -1), (8, -1), (8, 4), (0, 4)]
        self.assertEqual(edge_crossing(ring, (-1, 0), (10, 0)), (0., (6, 0), 3))
        self.assertEqual(edge_crossing(ring, (7, 0), (12, 0)), (0., (8, 0), 5))

    def test_overlap_only_counts_when_stroke_changes_sides(self):
        ring = [(0, 0), (4, 0), (4, 3), (5, 3), (7, 3), (7, 8), (0, 8)]
        self.assertEqual(edge_crossing(ring, (2, 3), (9, 3))[1], (4, 3))
        self.assertEqual(edge_crossing(ring, (9, 3), (2, 3))[1], (7, 3))
        self.assertIsNone(edge_crossing(ring, (2, 3), (6, 3)))
        self.assertIsNone(edge_crossing(ring, (6, 3), (9, 3)))

    def test_no_trace_for_missing_or_degenerate_inputs(self):
        a, b = (0, (0, 0), 0), (0, (1, 0), 1)
        for ring in ([], BOX[:2], [(1, 1)] * 4, [(1, 1), (2, 2), (3, 3)],
                     BOX + [[float('nan'), 0]], BOX + [[1]]):
            with self.subTest(ring=ring):
                self.assertIsNone(snap_edge(ring, (1, 1), 2))
                self.assertEqual(trace_edge(ring, a, b), [])
                self.assertFalse(inside_edge(ring, (1, 1)))
                self.assertIsNone(edge_crossing(ring, (-2, 2), (20, 2)))
        self.assertIsNone(snap_edge(BOX, (0, 0), -1))
        self.assertIsNone(snap_edge(BOX, (0, float('inf')), 1))
        self.assertEqual(trace_edge(BOX, a, None), [])
        self.assertEqual(trace_edge(BOX, a, (1, (1, 0), len(BOX))), [])
