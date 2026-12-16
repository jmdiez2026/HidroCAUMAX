"""Métricas de validación por incendio para clasificadores de áreas quemadas."""
import numpy as np

def binary_metrics(predicted, reference, valid_mask=None):
    """Pixel metrics against an independent binary reference (True=burned)."""
    pred = np.asarray(predicted)
    ref = np.asarray(reference)
    if pred.ndim != 2 or pred.shape != ref.shape:
        raise ValueError("Predicción y referencia deben ser matrices 2D de igual forma.")
    valid = np.ones(pred.shape, dtype=bool) if valid_mask is None else np.asarray(valid_mask, dtype=bool)
    if valid.shape != pred.shape or not valid.any():
        raise ValueError("La máscara de validación debe coincidir y contener píxeles.")
    if not np.isin(pred[valid], [0, 1]).all() or not np.isin(ref[valid], [0, 1]).all():
        raise ValueError('La predicción y referencia deben ser binarias dentro de la máscara válida.')
    pred, ref = pred.astype(bool), ref.astype(bool)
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


def threshold_metrics(classes, reference):
    """Compare every binary threshold without choosing a fitted threshold.

    Reference 0/1 cells must be independently assessed; NaN means not assessed.
    Classes -1 (NoData) and -2 (excluded) are never treated as unburned.
    """
    classes, reference = np.asarray(classes), np.asarray(reference)
    if classes.ndim != 2 or classes.shape != reference.shape:
        raise ValueError('Clasificación y referencia deben compartir una malla 2D.')
    if not np.isin(classes, [-2, -1, 0, 1, 2, 3, 4]).all():
        raise ValueError('La clasificación contiene códigos desconocidos.')
    observed = np.isfinite(reference)
    if not np.isin(reference[observed], [0, 1]).all():
        raise ValueError('La referencia debe contener solo 0, 1 o NoData.')
    valid = (classes >= 0) & observed
    if not valid.any():
        raise ValueError('No hay píxeles válidos comunes con la referencia.')
    return dict(reference_cells=int(observed.sum()), evaluated_cells=int(valid.sum()),
                excluded_reference_cells=int((observed & ~valid).sum()),
                thresholds={str(t): binary_metrics(classes >= t, reference, valid)
                            for t in (1, 2, 3, 4)})
