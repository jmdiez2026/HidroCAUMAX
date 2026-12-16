"""Clasificación orientativa de severidad por diferencia normalizada NBR.

No confundir severidad espectral con severidad del suelo ni con P0.
Las fechas deben corresponder a antes (A) y después (B) del incendio.
"""
import numpy as np

# Límites de referencia USGS, valores dNBR sin multiplicar por 1000.
CLASSES = (
    ("Regeneración alta", -float("inf"), -0.25),
    ("Regeneración baja", -0.25, -0.10),
    ("Sin cambio apreciable", -0.10, 0.10),
    ("Severidad baja", 0.10, 0.27),
    ("Severidad moderada-baja", 0.27, 0.44),
    ("Severidad moderada-alta", 0.44, 0.66),
    ("Severidad alta", 0.66, float("inf")),
)


def dnbr(nbr_antes, nbr_despues):
    """dNBR convencional = NBR antes - NBR después; NaN se conserva."""
    return np.asarray(nbr_antes, dtype=float) - np.asarray(nbr_despues, dtype=float)


def severity(dnbr_values):
    """Códigos 0..6 según CLASSES; -1 para valores no finitos.

    Los intervalos son [límite inferior, límite superior), salvo el último.
    Los umbrales son orientativos y requieren validación local.
    """
    values = np.asarray(dnbr_values, dtype=float)
    codes = np.full(values.shape, -1, dtype=np.int8)
    valid = np.isfinite(values)
    for code, (_, lower, upper) in enumerate(CLASSES):
        codes[valid & (values >= lower) & (values < upper)] = code
    return codes
