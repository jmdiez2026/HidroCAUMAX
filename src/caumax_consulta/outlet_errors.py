"""Shared signal for a reviewable outlet choice instead of a guessed basin."""
from copy import deepcopy


class OutletSelectionRequired(ValueError):
    """Keep the original point and native raster context for manual review."""

    def __init__(self, message, selection_context=None):
        super().__init__(str(message))
        self.selection_context = deepcopy(dict(selection_context or {}))


class IncompleteD8Coverage(ValueError):
    """The raster cannot certify that all upstream cells were traversed."""

    def __init__(self, message, x, y):
        super().__init__(f'{message} X {x:.2f} · Y {y:.2f} (SRC de la red D8).')
        self.x, self.y = x, y
