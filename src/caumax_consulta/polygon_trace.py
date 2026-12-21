"""Snap to and follow a closed polygon in image coordinates."""

from math import dist, fsum, isfinite


_EPS = 1e-9  # Image pixels, independent of the interactive snap tolerance.


def _point(pair):
    x, y = pair
    x, y = float(x), float(y)
    if not (isfinite(x) and isfinite(y)):
        raise ValueError('Non-finite coordinates')
    return x, y


def _ring(vertices):
    # Keep repeated vertices so edge indices refer to the original polygon.
    points = [_point(p) for p in vertices]
    if len(points) < 3:
        return []
    x, y = points[0]
    other = next((p for p in points if p != points[0]), None)
    if other is None:
        return []
    dx, dy = other[0] - x, other[1] - y
    if all((px - x) * dy == (py - y) * dx for px, py in points):
        return []
    return points


def snap_edge(vertices, point, tolerance):
    """Return (distance, snapped point, edge index) or None outside tolerance.

    Index i identifies the segment from vertex i to the next, wrapping around
    at the last vertex. Prefer exact corners within a quarter of the radius.
    """
    try:
        radius = float(tolerance)
        if not isfinite(radius) or radius < 0:
            return None
        point = _point(point)
        ring = _ring(vertices)
    except (TypeError, ValueError, OverflowError):
        return None

    edge = corner = None
    for i, a in enumerate(ring):
        b = ring[(i + 1) % len(ring)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length_squared = dx * dx + dy * dy
        if not length_squared:
            continue
        distance = dist(point, a)
        if distance <= radius / 4 and (corner is None or distance < corner[0]):
            corner = distance, a, i
        t = ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length_squared
        if t <= 0:
            projection = a
        elif t >= 1:
            projection = b
        else:
            projection = a[0] + t * dx, a[1] + t * dy
        distance = dist(point, projection)
        if distance <= radius and (edge is None or distance < edge[0]):
            edge = distance, projection, i
    return corner or edge


def _line_hits(ring, origin, ux, uy):
    """Intersections along a unit direction, including collinear intervals."""
    x, y = origin

    def along(p):
        return (p[0] - x) * ux + (p[1] - y) * uy

    def side(p):
        offset = (p[1] - y) * ux - (p[0] - x) * uy
        return 0. if abs(offset) <= _EPS else offset

    offsets = [side(p) for p in ring]
    for i, a in enumerate(ring):
        j = (i + 1) % len(ring)
        b = ring[j]
        sa, sb = offsets[i], offsets[j]
        if a == b or sa * sb > 0:
            continue
        if sa == sb == 0:
            left, right = sorted((a, b), key=along)
            yield along(left), along(right), False, left, i
            continue
        if sa == 0:
            p = a
        elif sb == 0:
            p = b
        else:
            t = sa / (sa - sb)
            p = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        # Half-open counting gives one crossing at a through vertex, and
        # zero or two at a tangent. Keep non-counting hits for boundary tests.
        at = along(p)
        yield at, at, (sa > 0) != (sb > 0), p, i


def inside_edge(vertices, point):
    """Return whether a point is strictly inside the ring (even/odd fill)."""
    try:
        ring, point = _ring(vertices), _point(point)
    except (TypeError, ValueError, OverflowError):
        return False
    inside = False
    for left, right, crosses, _, _ in _line_hits(ring, point, 1., 0.):
        if left <= _EPS and right >= -_EPS:
            return False
        if left > _EPS and crosses:
            inside = not inside
    return inside


def edge_crossing(vertices, start_point, end_point):
    """Return the first change of side as a snap, ignoring endpoint touches.

    If the stroke follows the boundary before switching sides, use the first
    contact. Tangencies and runs along the same side do not count.
    """
    try:
        ring = _ring(vertices)
        a, b = _point(start_point), _point(end_point)
    except (TypeError, ValueError, OverflowError):
        return None
    length = dist(a, b)
    if length <= _EPS:
        return None
    hits = sorted(_line_hits(ring, a, (b[0] - a[0]) / length, (b[1] - a[1]) / length))
    k = 0
    while k < len(hits):
        left, right, crosses, p, i = hits[k]
        k += 1
        # Count a shared vertex or contiguous overlap as one encounter.
        while k < len(hits) and hits[k][0] <= right + _EPS:
            right = max(right, hits[k][1])
            crosses ^= hits[k][2]
            k += 1
        if crosses and left > _EPS and right < length - _EPS:
            return 0., p, i
    return None


def _length(path):
    return fsum(dist(a, b) for a, b in zip(path, path[1:]))


def trace_edge(vertices, start, end, long_way=False):
    """Walk between two snaps, excluding start, by the shorter arc by default.

    On equal lengths follow the polygon's vertex order. Set long_way to use
    the complementary arc in either case.
    """
    if start is None or end is None:
        return []
    try:
        ring = _ring(vertices)
        _, a, i = start
        _, b, j = end
        a, b = _point(a), _point(b)
    except (TypeError, ValueError, OverflowError):
        return []
    if not all(isinstance(k, int) and 0 <= k < len(ring) for k in (i, j)) or a == b:
        return []
    if i == j and not long_way:
        return [b]

    # Split the ring immediately after the start edge and at the end edge.
    ordered = ring[i + 1:] + ring[:i + 1]
    if i == j:
        # The complementary arc on a single edge visits every vertex.
        if dist(ring[i], a) < dist(ring[i], b):
            ordered.reverse()
        path = [a, *ordered, b]
    else:
        split = (j - i) % len(ring)
        forward = [a, *ordered[:split], b]
        backward = [a, *reversed(ordered[split:]), b]
        take_forward = _length(forward) <= _length(backward)
        path = forward if take_forward != long_way else backward
    return [q for p, q in zip(path, path[1:]) if p != q]
