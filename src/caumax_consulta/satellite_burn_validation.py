"""Métricas de validación por incendio para clasificadores de áreas quemadas."""
import numpy as np

def binary_metrics(predicted, reference, valid_mask=None):
    """Pixel metrics against an independent binary reference (True=burned)."""
    pred = np.asarray(predicted, dtype=bool)
    ref = np.asarray(reference, dtype=bool)
    if pred.ndim != 2 or pred.shape != ref.shape:
        raise ValueError("Predicción y referencia deben ser matrices 2D de igual forma.")
    valid = np.ones(pred.shape, dtype=bool) if valid_mask is None else np.asarray(valid_mask, dtype=bool)
    if valid.shape != pred.shape or not valid.any():
        raise ValueError("La máscara de validación debe coincidir y contener píxeles.")
    tp = int(np.count_nonzero(valid & pred & ref))
    fp = int(np.count_nonzero(valid & pred & ~ref))
    fn = int(np.count_nonzero(valid & ~pred & ref))
    tn = int(np.count_nonzero(valid & ~pred & ~ref))
    div = lambda a, b: float(a / b) if b else None
    return dict(tp=tp, fp=fp, fn=fn, tn=tn, precision=div(tp, tp+fp),
                recall=div(tp, tp+fn), f1=div(2*tp, 2*tp+fp+fn),
                iou=div(tp, tp+fp+fn), specificity=div(tn, tn+fp),
                evaluated_pixels=int(valid.sum()))

def probability_metrics(probability, reference, valid_mask=None):
    """Brier score for genuinely calibrated probabilities in [0,1]."""
    p = np.asarray(probability, dtype=np.float64)
    y = np.asarray(reference, dtype=np.float64)
    if p.ndim != 2 or p.shape != y.shape:
        raise ValueError("Probabilidad y referencia deben ser matrices 2D de igual forma.")
    valid = np.isfinite(p) & np.isfinite(y)
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        if mask.shape != p.shape:
            raise ValueError("La máscara debe coincidir con la malla.")
        valid &= mask
    if not valid.any() or np.any((p[valid] < 0) | (p[valid] > 1)) or np.any((y[valid] != 0) & (y[valid] != 1)):
        raise ValueError("Se requieren probabilidades [0,1] y referencias binarias válidas.")
    return dict(brier=float(np.mean((p[valid] - y[valid]) ** 2)),
                evaluated_pixels=int(valid.sum()), prevalence=float(y[valid].mean()))
