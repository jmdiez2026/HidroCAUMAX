"""Offer a nearby D8 channel when the original click contributes very little."""

from dataclasses import dataclass
import math

import numpy as np

from .grid import cell_at_point


@dataclass(frozen=True)
class OutletSuggestion:
    x: float
    y: float
    distance_m: float
    area_m2: float


class OutletChoiceRequired(ValueError):
    def __init__(self, suggestion, original_area_m2):
        super().__init__('Hay un cauce de mayor aportación muy cerca del cierre.')
        self.suggestion = suggestion
        self.original_area_m2 = original_area_m2


def nearby_outlet(counts, transform, x, y):
    """Find the nearest distinctly larger stream cell without moving the closure.

    This is only a suggestion for very small apparent catchments. In particular,
    genuine headwaters can always keep the exact clicked cell.
    """
    rows, cols = counts.shape
    left, dx, _, top, _, dy = transform
    click = cell_at_point(x, y, left, top+rows*dy, left+cols*dx, top, cols, rows)
    selected = int(counts[click.row, click.col])
    cell_area = dx * -dy
    if selected == 0 or selected*cell_area >= 0.02e6:
        return None
    radius = 75.
    n = math.ceil(radius/dx)+1
    r0, c0 = max(0, click.row-n), max(0, click.col-n)
    window = counts[r0:click.row+n+1, c0:click.col+n+1]
    rr, cc = np.nonzero(window >= max(6*selected, math.ceil(.025e6/cell_area)))
    if not rr.size:
        return None
    xs, ys = left+(cc+c0+.5)*dx, top+(rr+r0+.5)*dy
    distances = np.hypot(xs-x, ys-y)
    index = int(np.argmin(distances))
    if distances[index] > radius:
        return None
    return OutletSuggestion(float(xs[index]), float(ys[index]), float(distances[index]),
                            float(window[rr[index], cc[index]])*cell_area)
