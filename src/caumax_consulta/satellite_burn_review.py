"""Edición supervisada de la clasificación de áreas quemadas.

La propuesta automática permanece inmutable. Las correcciones del usuario se
guardan en una segunda matriz y en un registro de operaciones reproducible.
"""
from dataclasses import dataclass, field
import base64
import zlib
from datetime import datetime, timezone
import numpy as np

NO_DATA = -1
EXCLUDED = -2
UNTOUCHED = 0
CONFIRMED = 1
CORRECTED = 2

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
            "mask_encoding": "numpy_packbits_big_zlib_base64",
            "mask": base64.b64encode(zlib.compress(np.packbits(mask.ravel()).tobytes())).decode("ascii"),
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
        if isinstance(class_code, bool) or not isinstance(class_code, (int, np.integer)) or class_code not in (0, 1, 2, 3, 4, EXCLUDED):
            raise ValueError("La clase debe ser 0–4 o -2 (excluir/no concluyente).")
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

    def snapshot(self):
        """Return independent arrays and audit metadata for durable export."""
        return dict(automatic=self.automatic.copy(), reviewed=self.reviewed.copy(),
                    status=self.status.copy(), history=[dict(item) for item in self.history],
                    class_codes={"no_data": NO_DATA, "excluded": EXCLUDED,
                                 "very_low": 0, "low": 1, "medium": 2,
                                 "high": 3, "very_high": 4})
