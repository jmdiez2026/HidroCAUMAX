"""Detección preliminar de evidencia espectral de área quemada.

La puntuación es heurística, NO una probabilidad estadística calibrada.
La severidad dNBR se calcula por separado. La revisión humana debe conservarse
como producto independiente y nunca sobrescribir esta clasificación automática.
"""
import numpy as np

CLASSES = ("Probabilidad muy baja", "Probabilidad baja", "Probabilidad media",
           "Probabilidad alta", "Probabilidad muy alta")
# Keep the five original numerical codes for saved revisions and calibration.
# The operational classification and supervision use four basic display groups.
BASIC_CLASSES = ((0, "No detectado"), (2, "Poco probable"),
                 (3, "Probable"), (4, "Altamente probable"))
NO_DATA = -1
# Cortes operativos de la puntuación heurística; requieren validación local.
CUTS = (0.15, 0.30, 0.50, 0.70)

def _array(name, value, shape):
    data = np.asarray(value, dtype=np.float32)
    if data.shape != shape:
        raise ValueError(f"{name}: todas las bandas deben compartir la misma malla.")
    return data

def _ramp(values, low, high):
    result = np.full(values.shape, np.nan, dtype=np.float32)
    valid = np.isfinite(values)
    result[valid] = np.clip((values[valid] - low) / (high - low), 0., 1.)
    return result

def classify_burn_probability(nbr_before, nbr_after, *, ndvi_before=None, ndvi_after=None,
                              ndmi_before=None, ndmi_after=None, mirbi_before=None,
                              mirbi_after=None, thermal_support=None, valid_mask=None):
    """Return heuristic evidence score, five classes, validity mask and dNBR.

    NBR arrays must be co-registered and represent pre-/post-fire observations.
    Optional indices add evidence only where both dates are finite. Thermal
    support is coarse corroboration; it cannot classify a pixel by itself.
    Codes: 0 very low, 1 low, 2 medium, 3 high, 4 very high, -1 no data.
    """
    before = np.asarray(nbr_before, dtype=np.float32)
    after = np.asarray(nbr_after, dtype=np.float32)
    if before.ndim != 2 or before.shape != after.shape:
        raise ValueError("NBR antes y después deben ser matrices 2D de igual tamaño.")
    shape = before.shape
    valid = np.isfinite(before) & np.isfinite(after)
    valid &= (before >= -1) & (before <= 1) & (after >= -1) & (after <= 1)
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        if mask.shape != shape:
            raise ValueError("La máscara de validez debe coincidir con la malla NBR.")
        valid &= mask
    dnbr = before - after
    components = [(0.50, _ramp(dnbr, 0.05, 0.66))]
    optional = (
        ("NDVI", ndvi_before, ndvi_after, 0.20, 0.05, 0.35, "decrease"),
        ("NDMI", ndmi_before, ndmi_after, 0.15, 0.05, 0.35, "decrease"),
        ("MIRBI", mirbi_before, mirbi_after, 0.15, 0.05, 0.80, "increase"),
    )
    for name, first, second, weight, low, high, direction in optional:
        if (first is None) != (second is None):
            raise ValueError(f"{name}: deben proporcionarse las dos fechas.")
        if first is None:
            continue
        a, b = _array(name + " antes", first, shape), _array(name + " después", second, shape)
        # Defensive checks also protect direct callers of the classifier.
        good = np.isfinite(a) & np.isfinite(b) & (a != -9999) & (b != -9999)
        if name != "MIRBI":
            good &= (np.abs(a) <= 1) & (np.abs(b) <= 1)
        change = np.where(good, (a - b) if direction == "decrease" else (b - a), np.nan)
        components.append((weight, _ramp(change, low, high)))
    numerator = np.zeros(shape, dtype=np.float32)
    denominator = np.zeros(shape, dtype=np.float32)
    for weight, component in components:
        available = valid & np.isfinite(component)
        numerator[available] += weight * component[available]
        denominator[available] += weight
    score = np.full(shape, np.nan, dtype=np.float32)
    measured = valid & (denominator > 0)
    score[measured] = numerator[measured] / denominator[measured]
    if thermal_support is not None:
        thermal = np.asarray(thermal_support, dtype=bool)
        if thermal.shape != shape:
            raise ValueError("El apoyo térmico debe coincidir con la malla NBR.")
        score[measured & thermal] = np.minimum(1., score[measured & thermal] + .10)
    classes = np.full(shape, NO_DATA, dtype=np.int8)
    classes[measured] = np.digitize(score[measured], CUTS, right=False).astype(np.int8)
    return dict(score=score, classes=classes, valid=measured,
                dnbr=np.where(measured, dnbr, np.nan).astype(np.float32),
                class_names=CLASSES,
                score_kind="heuristic_evidence_not_calibrated_probability")
