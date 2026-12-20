# -*- coding: utf-8 -*-
"""Pure hydraulic-jump utilities used by Tool 13.

This module deliberately has no QGIS imports so the momentum formulation can be
unit-tested outside QGIS. Geometry-specific root finding remains in
``hydraulic_tool.py`` because it needs the sampled cross-section solver.
"""

from __future__ import annotations

import math

GRAVITY = 9.80665


def wetted_centroid_depth(result):
    """Return centroid depth below free surface for a wetted-section polygon."""
    wet = list((result or {}).get("wet") or [])
    if len(wet) < 3:
        area = max(0.0, float((result or {}).get("area", 0.0)))
        width = max(1e-9, float((result or {}).get("top_width", 0.0)))
        return 0.5 * area / width
    polygon = [(float(x), float(z)) for x, z in wet]
    if polygon[0] != polygon[-1]:
        polygon.append(polygon[0])
    twice_area = 0.0
    centroid_z_numerator = 0.0
    for (x0, z0), (x1, z1) in zip(polygon[:-1], polygon[1:]):
        cross = x0 * z1 - x1 * z0
        twice_area += cross
        centroid_z_numerator += (z0 + z1) * cross
    if abs(twice_area) <= 1e-12:
        area = max(0.0, float((result or {}).get("area", 0.0)))
        width = max(1e-9, float((result or {}).get("top_width", 0.0)))
        return 0.5 * area / width
    centroid_z = centroid_z_numerator / (3.0 * twice_area)
    return max(0.0, float((result or {}).get("water_level", 0.0)) - centroid_z)


def momentum_function(result, discharge, gravity=GRAVITY):
    """Specific-force/momentum function M [m³] for an arbitrary section."""
    area = max(1e-12, float((result or {}).get("area", 0.0)))
    hydrostatic = area * wetted_centroid_depth(result)
    dynamic = float(discharge) ** 2 / (float(gravity) * area)
    return hydrostatic + dynamic


def classify_jump(froude):
    """USBR-style qualitative classification from upstream Froude number."""
    froude = float(froude)
    if froude < 1.0:
        return "sin resalto"
    if froude < 1.7:
        return "ondular"
    if froude < 2.5:
        return "débil"
    if froude < 4.5:
        return "oscilante"
    if froude < 9.0:
        return "estable"
    return "fuerte"


def rectangular_conjugate_depth(y1, froude1):
    """Analytical Bélanger result, used only as a validation/reference utility."""
    y1 = float(y1)
    froude1 = float(froude1)
    if y1 <= 0.0 or froude1 <= 0.0:
        raise ValueError("y1 and Froude must be positive")
    return 0.5 * y1 * (math.sqrt(1.0 + 8.0 * froude1 * froude1) - 1.0)


def jump_energy_loss(pre_depth, pre_velocity, post_depth, post_velocity, gravity=GRAVITY):
    """Specific-energy loss across the rapidly varied zone [m]."""
    e1 = float(pre_depth) + float(pre_velocity) ** 2 / (2.0 * float(gravity))
    e2 = float(post_depth) + float(post_velocity) ** 2 / (2.0 * float(gravity))
    return max(0.0, e1 - e2)
