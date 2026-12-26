"""Thresholds on native terrain cells, with a mask at the viewer's sampling."""
from dataclasses import dataclass
import math
from tempfile import TemporaryFile
from zlib import crc32

import numpy as np

from .basin import _check_cancel


# The map holds at most 1,000 × 1,000 samples. Keep larger search arrays on
# temporary storage so successive queries only page in the binary search path.
_MEMORY_LIMIT = 8 * 1024**2


def _index(values, cancelled):
    if values.nbytes <= _MEMORY_LIMIT:
        return values
    with TemporaryFile() as stream:
        step = max(1, _MEMORY_LIMIT // values.itemsize)
        for start in range(0, len(values), step):
            _check_cancel(cancelled)
            values[start:start+step].tofile(stream)
        return np.memmap(stream, dtype=values.dtype, mode='r', shape=values.shape)


@dataclass(frozen=True)
class ThresholdSamples:
    grid: np.ndarray
    cell_area: float
    signature: tuple
    weights: np.ndarray = None
    ordered: np.ndarray = None
    cumulative: np.ndarray = None

    @staticmethod
    def key(valid, values, mass, cell_area, stride):
        # A recalculation may read a changed raster or a new outline with the
        # same area, extrema and dimensions. Key the original, unsorted data.
        return (valid.shape, stride, cell_area, crc32(np.ascontiguousarray(valid)),
                crc32(values), None if mass is None else crc32(mass))

    @classmethod
    def build(cls, small, show, cell_area, weights, stride, values, mass, signature, cancelled):
        """Consume the disposable native arrays after computing statistics.

        Weighted samples are already sorted for their area quantiles. The
        display image and this raw-value grid must sample identical centres.
        """
        grid = np.where(show, small, np.nan)
        if stride == 1:
            return cls(grid, cell_area, signature, weights)
        cumulative = None
        if mass is None:
            values.sort()
        else:
            cumulative = _index(np.cumsum(mass, dtype=float), cancelled)
        return cls(grid, cell_area, signature, ordered=_index(values, cancelled), cumulative=cumulative)

    def area(self, mask, value, operator):
        if self.ordered is None:
            if self.weights is None:
                return np.count_nonzero(mask) * self.cell_area
            return self.weights[mask].sum(dtype=float)

        side = 'left' if operator in ('>=', '<') else 'right'
        pos = self.ordered.searchsorted(value, side=side)
        above = operator in ('>=', '>')
        if self.cumulative is None:
            return (len(self.ordered)-pos if above else pos) * self.cell_area
        before = self.cumulative[pos-1] if pos else 0.
        return self.cumulative[-1]-before if above else before


@dataclass(frozen=True)
class ThresholdResult:
    mask: np.ndarray
    area_m2: float
    valid_m2: float
    value: float
    unit: str

    @property
    def area_ha(self):
        return self.area_m2 / 1e4

    @property
    def percent(self):
        return 100 * self.area_m2 / self.valid_m2


def threshold_result(data, mode, value, operator='>='):
    """Compare native observations, independently of class width and chart units."""
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('El umbral debe ser un número finito.') from None
    if not math.isfinite(value):
        raise ValueError('El umbral debe ser un número finito.')
    operator = {'≥': '>=', '≤': '<='}.get(operator, operator)
    compare = {'>=': np.greater_equal, '>': np.greater, '<=': np.less_equal, '<': np.less}.get(operator)
    if compare is None:
        raise ValueError('Comparación de umbral no reconocida.')
    name = 'Altitud' if mode == 'Hipsometría' else mode
    field = next((f for f in getattr(data, 'distributions', ()) if f.name == name), None)
    if (getattr(field, 'samples', None) is None or not math.isfinite(field.valid_m2)
            or field.valid_m2 <= 0):
        raise ValueError(f'No hay datos válidos para aplicar el umbral en {mode}.')
    samples = field.samples
    mask = compare(samples.grid, value)
    area = float(samples.area(mask, value, operator))
    return ThresholdResult(mask, min(area, field.valid_m2), field.valid_m2, value, field.unit)
