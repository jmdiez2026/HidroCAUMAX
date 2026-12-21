"""Edición supervisada de la clasificación de áreas quemadas.

La propuesta automática permanece inmutable. Las correcciones del usuario se
guardan en una segunda matriz y en un registro de operaciones reproducible.
"""
from dataclasses import dataclass, field
from copy import deepcopy
from math import prod
from datetime import datetime, timezone
import numpy as np

from .polygon_records import polygon_vertices as _vertices, pack_bytes as _pack, unpack_bytes as _unpack

NO_DATA = -1
EXCLUDED = -2
UNTOUCHED = 0
CONFIRMED = 1
CORRECTED = 2

_CODES = (0, 1, 2, 3, 4, EXCLUDED)
_CLASS_KEYS = frozenset(str(c) for c in _CODES)
_MASK_ENCODING = "numpy_packbits_big_zlib_base64"


def _require(condition):
    if not condition:
        raise ValueError("Historial de polígonos de revisión no válido.")


def _code(value):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value not in _CODES:
        raise ValueError("La clase debe ser 0–4 o -2 (excluir/no concluyente).")
    return int(value)


def _read_mask(item, shape):
    dims = item.get('mask_shape')
    _require(isinstance(dims, list) and all(type(n) is int for n in dims)
             and dims == list(shape) and item.get('mask_encoding') == _MASK_ENCODING)
    size = prod(shape)
    packed = _unpack(item.get('mask'), (size + 7) // 8)
    mask = np.unpackbits(packed, count=size).view(bool).reshape(shape)
    _require(type(item.get('pixels')) is int and item['pixels'] > 0
             and item['pixels'] == np.count_nonzero(mask))
    return mask


def _baseline(item, shape):
    values = _unpack(item['baseline'], prod(shape)).view(np.int8).reshape(shape)
    _require(np.isin(values, (NO_DATA, *_CODES)).all())
    return values


def _polygons(history, shape=None):
    """Resolve edits at their original positions. Only decode masks on import."""
    polygons = {}
    # Bound total work too, as each small record can expand to a full raster.
    remaining = 512 * 1024**2
    for sequence, item in enumerate(history, 1):
        _require(isinstance(item, dict))
        action, scope = item.get('action'), item.get('scope')
        if not polygons and scope not in ('polygon', 'reset') and action != 'edit_polygon':
            # Legacy reviews only have raster edits. Their saved pixels form
            # the baseline when the first editable polygon is created.
            continue
        _require(type(item.get('sequence')) is int and item['sequence'] == sequence)
        if action == 'edit_polygon':
            target = item.get('polygon_sequence')
            _require(type(target) is int and target in polygons and scope is None)
            if 'assigned_code' in item:
                polygons[target].update(action='assign', assigned_code=_code(item['assigned_code']))
            if 'enabled' in item:
                _require(type(item['enabled']) is bool)
                polygons[target]['enabled'] = item['enabled']
            _require('assigned_code' in item or 'enabled' in item)
            continue
        _require(action in ('assign', 'confirm', 'revert'))
        code = _code(item.get('assigned_code')) if action == 'assign' else None
        if shape is not None:
            remaining -= (prod(shape) + 7) // 8
            if 'baseline' in item:
                remaining -= prod(shape)
            _require(remaining >= 0)
            _read_mask(item, shape)
            if 'baseline' in item:
                _require(not polygons and scope == 'polygon')
                _baseline(item, shape)
        if scope == 'reset':
            _require(action == 'revert')
            polygons.clear()
        elif scope == 'polygon':
            counts = item.get('from_classes')
            _require(isinstance(counts, dict) and all(k in _CLASS_KEYS
                     and type(v) is int and v > 0 for k, v in counts.items())
                     and sum(counts.values()) == item.get('pixels'))
            polygons[sequence] = dict(sequence=sequence, vertices=_vertices(item.get('vertices')),
                                      from_classes=dict(counts), action=action, assigned_code=code,
                                      pixels=item['pixels'], enabled=True)
    return polygons


def validate_polygon_history(history, shape):
    """Check newly replayable operations without requiring masks in legacy reviews."""
    _require(isinstance(history, list) and isinstance(shape, (tuple, list)) and len(shape) == 2
             and all(type(n) is int and n > 0 for n in shape))
    _polygons(history, shape)


@dataclass
class BurnReview:
    automatic: np.ndarray
    reviewed: np.ndarray = field(init=False)
    status: np.ndarray = field(init=False)
    history: list = field(default_factory=list, init=False)

    def __post_init__(self):
        original = np.asarray(self.automatic)
        if original.ndim != 2 or original.dtype.kind not in "iu":
            raise ValueError("La clasificación automática debe ser una matriz entera 2D.")
        if not np.isin(original, [NO_DATA, 0, 1, 2, 3, 4]).all():
            raise ValueError("La clasificación contiene códigos no reconocidos.")
        self.automatic = original.astype(np.int8, copy=True)
        self.automatic.setflags(write=False)
        self.reviewed = self.automatic.copy()
        self.status = np.zeros(original.shape, dtype=np.uint8)

    def _mask(self, mask):
        result = np.asarray(mask, dtype=bool).copy()
        if result.shape != self.automatic.shape:
            raise ValueError("La máscara de edición debe coincidir con la malla automática.")
        result &= self.automatic != NO_DATA
        if not result.any():
            raise ValueError("La selección no contiene píxeles.")
        return result

    def class_mask(self, class_code):
        """Select every pixel of a displayed class in the CURRENT supervised map.
        
        The two legacy low-evidence codes 1 and 2 have the same yellow colour.
        Missing observations are never eligible for reclassification.
        """
        if class_code not in (0, 2, 3, 4, EXCLUDED):
            raise ValueError("Seleccione una clase supervisable.")
        classes = (1, 2) if class_code == 2 else (class_code,)
        return (self.automatic != NO_DATA) & np.isin(self.reviewed, classes)

    def _record(self, action, mask, before, after):
        self.history.append({
            "sequence": len(self.history) + 1,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "pixels": int(mask.sum()),
            "mask_shape": list(mask.shape),
            "mask_encoding": _MASK_ENCODING,
            "mask": _pack(np.packbits(mask.ravel()).tobytes()),
            "assigned_code": int(after[0]) if action == "assign" else None,
            "from_classes": {str(int(k)): int(v) for k, v in zip(*np.unique(before, return_counts=True))},
            "to_classes": {str(int(k)): int(v) for k, v in zip(*np.unique(after, return_counts=True))},
        })

    def confirm(self, mask):
        mask = self._mask(mask)
        before = self.reviewed[mask].copy()
        self.status[mask] = np.where(self.reviewed[mask] == self.automatic[mask], CONFIRMED, CORRECTED)
        self._record("confirm", mask, before, self.reviewed[mask])

    def confirm_pending(self):
        """Finish a supervision operation without touching NoData or earlier edits."""
        pending = (self.automatic != NO_DATA) & (self.status == UNTOUCHED)
        if pending.any():
            self.confirm(pending)
            self.history[-1]['scope'] = 'automatic_pending'

    def assign(self, mask, class_code):
        mask = self._mask(mask)
        class_code = _code(class_code)
        before = self.reviewed[mask].copy()
        self.reviewed[mask] = class_code
        self.status[mask] = np.where(self.reviewed[mask] == self.automatic[mask], CONFIRMED, CORRECTED)
        self._record("assign", mask, before, self.reviewed[mask])

    def revert(self, mask):
        mask = self._mask(mask)
        before = self.reviewed[mask].copy()
        self.reviewed[mask] = self.automatic[mask]
        self.status[mask] = UNTOUCHED
        self._record("revert", mask, before, self.reviewed[mask])

    def apply_polygon(self, mask, vertices, action, code=None):
        """Store the exact clipped pixels and the original outline in one operation."""
        points = _vertices(vertices)
        _require(action in ('assign', 'confirm', 'revert'))
        metadata = dict(scope='polygon', vertices=points)
        if not self.polygons() and not np.array_equal(self.reviewed, self.automatic):
            metadata['baseline'] = _pack(self.reviewed.tobytes())
        if action == 'assign':
            self.assign(mask, code)
        elif action == 'confirm':
            self.confirm(mask)
        else:
            self.revert(mask)
        self.history[-1].update(metadata)
        return self.history[-1]['pixels']

    def polygons(self):
        return list(_polygons(self.history).values())

    def reset_polygons(self, mask):
        self.revert(mask)
        self.history[-1]['scope'] = 'reset'

    def edit_polygon(self, sequence, *, code=None, enabled=None):
        """Replay in drawing order so later polygons and class edits retain priority."""
        current = _polygons(self.history)
        _require(type(sequence) is int and sequence in current)
        _require(code is not None or type(enabled) is bool)
        event = dict(sequence=len(self.history) + 1, timestamp_utc=datetime.now(timezone.utc).isoformat(),
                     action='edit_polygon', polygon_sequence=sequence)
        if code is not None:
            event['assigned_code'] = _code(code)
        if enabled is not None:
            _require(type(enabled) is bool)
            event['enabled'] = enabled
        updated = _polygons([*self.history, event])
        first = next(iter(current))
        initial = self.history[first - 1]
        shape = self.automatic.shape
        base = _baseline(initial, shape) if 'baseline' in initial else self.automatic
        missing = self.automatic == NO_DATA
        _require(np.array_equal(base == NO_DATA, missing))
        # Verify the existing raster as well as building its replacement.
        # A corrupt record must never partially change the live review.
        before, after = base.copy(), base.copy()
        for item in self.history[first - 1:]:
            if item['action'] == 'edit_polygon':
                continue
            mask = _read_mask(item, shape)
            _require(not np.any(mask & missing))
            for raster, polygons in ((before, current), (after, updated)):
                operation = polygons.get(item['sequence'])
                if operation is None:
                    operation = item
                elif not operation['enabled']:
                    continue
                if operation['action'] == 'assign':
                    raster[mask] = operation['assigned_code']
                elif operation['action'] == 'revert':
                    raster[mask] = self.automatic[mask]
        _require(np.array_equal(before, self.reviewed))
        self.reviewed[:] = after
        self.status.fill(CONFIRMED)
        self.status[after != self.automatic] = CORRECTED
        self.status[missing] = UNTOUCHED
        self.history.append(event)

    def snapshot(self):
        """Return independent arrays and audit metadata for durable export."""
        return dict(automatic=self.automatic.copy(), reviewed=self.reviewed.copy(),
                    status=self.status.copy(), history=deepcopy(self.history),
                    class_codes={"no_data": NO_DATA, "excluded": EXCLUDED,
                                 "very_low": 0, "low": 1, "medium": 2,
                                 "high": 3, "very_high": 4})
