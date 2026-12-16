"""Pruebas de signo y umbrales del dNBR."""
import numpy as np
from caumax_consulta.satellite_fire_severity import dnbr, severity


def test_dnbr_uses_before_minus_after():
    assert np.isclose(dnbr(0.70, -0.10), 0.80)
    assert np.isclose(dnbr(-0.10, 0.70), -0.80)


def test_severity_thresholds_and_missing():
    values = np.array([np.nan, -0.30, -0.20, 0.0, 0.15, 0.35, 0.55, 0.80])
    assert severity(values).tolist() == [-1, 0, 1, 2, 3, 4, 5, 6]


def test_no_automatic_p0_inference():
    # La clasificación es espectral: no deriva umbrales hidrológicos.
    assert severity(dnbr(0.65, -0.15)).item() == 6
