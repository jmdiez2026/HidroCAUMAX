"""Polygon gestures and pixel coverage shared by satellite and P₀ editors.

Coordinates are fractional (column, row) from the top left of each native
raster. The two view adapters supply their own screen-to-grid transforms.
"""
import numpy as np

from .polygon_trace import edge_crossing, inside_edge, snap_edge, trace_edge


def polygon_mask(shape, points):
    """Select raster pixel centres inside the polygon (even/odd fill)."""
    mask = np.zeros(shape, dtype=bool)
    if len(points) < 3:
        return mask
    h, w = shape
    xs, ys = zip(*points)
    x0, x1 = max(0, int(np.floor(min(xs)))), min(w, int(np.ceil(max(xs))))
    y0, y1 = max(0, int(np.floor(min(ys)))), min(h, int(np.ceil(max(ys))))
    if x0 >= x1 or y0 >= y1:
        return mask
    yy, xx = np.ogrid[y0:y1, x0:x1]
    xx, yy = xx + .5, yy + .5
    inside = mask[y0:y1, x0:x1]
    for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
        # Always evaluate shared edges in the same direction. Only touch rows
        # crossed by the edge, including for a dense freehand boundary.
        if ay > by:
            ax, ay, bx, by = bx, by, ax, ay
        start = max(y0, int(np.ceil(ay - .5))) - y0
        stop = min(y1, int(np.ceil(by - .5))) - y0
        if start < stop:
            cut = ax + (yy[start:stop] - ay) * (bx-ax) / (by-ay)
            inside[start:stop] ^= xx < np.round(cut, 10)
    return mask


def _area(points):
    return abs(sum(ax * by - ay * bx for (ax, ay), (bx, by)
                   in zip(points, points[1:] + points[:1])))


class PolygonDraft:
    def __init__(self):
        self.edges = {}
        self.follow = False
        self.clear()

    def clear(self):
        self.points = []
        self.first = self.last = self.inside = None
        self.closed = False
        self.before_close = None

    def toggle(self, checked):
        self.follow = checked
        self.first = self.last = self.inside = None
        # Rejoin a boundary at an existing endpoint without moving earlier freehand points.
        if checked and self.points:
            self.last = self.nearest(self.points[-1], 1e-8)
            self.first = self.nearest(self.points[0], 1e-8)
            if len(self.points) == 1 and not self.first:
                self.inside = self.containing(self.points[0])

    def set_polygons(self, rows):
        self.edges = {row['sequence']: row['vertices'] for row in rows if row['enabled']}
        for name in ('first', 'last'):
            anchor = getattr(self, name)
            if anchor and anchor[0] not in self.edges:
                setattr(self, name, None)
        if self.inside not in self.edges:
            self.inside = None

    def nearest(self, point, tolerance):
        # At a shared vertex stay on the same ring, including when returning to the start.
        preferred = self.last or self.first
        best = None
        for seq, vertices in self.edges.items():
            snap = snap_edge(vertices, point, tolerance)
            if snap is None:
                continue
            if preferred and preferred[0] == seq:
                return seq, snap
            if best is None or snap[0] < best[1][0]:
                best = seq, snap
        return best

    def containing(self, point):
        return next((seq for seq in reversed(self.edges)
                     if inside_edge(self.edges[seq], point)), None)

    def plan(self, point, tolerance, freehand=False):
        """Return the candidate path and anchors without modifying the draft."""
        points = self.points
        if not self.follow:
            return points + [point], None, None, None, False
        if not points:
            snap = self.nearest(point, tolerance)
            # A click inside begins a crossing, unless it is on the drawn line.
            if snap and snap[1][0] <= .15 * tolerance:
                return [snap[1][1]], snap, snap, None, False
            inside = self.containing(point)
            if inside is not None:
                return [point], None, None, inside, False
            return [snap[1][1] if snap else point], snap, snap, None, False
        if self.inside is not None:
            vertices = self.edges[self.inside]
            cut = edge_crossing(vertices, points[-1], point)
            if cut:
                # Discard the interior part of the guide stroke.
                return [cut[1], point], (self.inside, cut), None, None, False
            if inside_edge(vertices, point):
                return points + [point], None, None, self.inside, False
            edge = snap_edge(vertices, point, 1e-8)
            if edge:
                anchor = (self.inside, edge)
                return [edge[1]], anchor, anchor, None, False
        snap = None
        if self.first and not self.last:
            seq = self.first[0]
            cut = edge_crossing(self.edges[seq], points[-1], point)
            if cut:
                snap = seq, cut
        if not snap and not freehand:
            snap = self.nearest(point, tolerance)
        if not snap:
            return points + [point], self.first, None, None, False
        seq, target = snap
        vertices = self.edges[seq]
        if self.last and self.last[0] == seq:
            arc = trace_edge(vertices, self.last[1], target)
            return points + arc, self.first, snap, None, False
        path = points + [target[1]]
        if self.first and self.first[0] == seq and len(points) >= 2:
            # The shortest arc can surround the reference polygon. For a
            # continuous exterior stroke keep the side that excludes its area.
            rings = [path + trace_edge(vertices, target, self.first[1], long_way=long_way)[:-1]
                     for long_way in (False, True)]
            ring = min(rings, key=_area)
            return ring, self.first, snap, None, len(ring) >= 3 and _area(ring) > 0
        return path, self.first, snap, None, False

    def append(self, point, tolerance, freehand=False):
        if self.closed or (self.points and point == self.points[-1]):
            return
        plan = self.plan(point, tolerance, freehand)
        if plan[-1]:
            self.before_close = (self.points, self.first, self.last)
        self.points, self.first, self.last, self.inside, self.closed = plan

    def resume(self):
        if self.before_close:
            self.points, self.first, self.last = self.before_close
            self.before_close = None
        self.closed = False

    def undo(self):
        if self.points:
            self.points.pop()
            self.before_close = None
            self.closed = False
            self.toggle(self.follow)
