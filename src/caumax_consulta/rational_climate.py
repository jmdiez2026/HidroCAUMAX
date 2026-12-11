"""A single, explicit, basin-bound climate adjustment of the native rational flow.

The native Pd and FRA are authoritative and are never scaled in-place. The
corrected direct-period field is derived once from their product. A custom
period keeps CAUMAX's existing frequency fitting and uses the selected scalar
in its temporary rainfall series.
"""
import math
from pathlib import PureWindowsPath, Path

from .climate_cedex import SCENARIOS, HORIZONS, period_anchors, coverage_notice


def validate_climate_selection(record):
    """JSON-compatible provenance for the one selected CEDEX alternative."""
    if not isinstance(record, dict):
        raise ValueError('Selecciona una única alternativa Ccc válida.')
    names = ('factor', 'period', 'rcp', 'horizon', 'fingerprint', 'valid_fraction', 'sources')
    if not all(name in record for name in names):
        raise ValueError('La alternativa Ccc no contiene sus datos de procedencia.')
    try:
        if any(isinstance(record[name], bool) for name in ('factor', 'period', 'valid_fraction')):
            raise ValueError('Valores booleanos no válidos.')
        factor, period, fraction = (float(record[name]) for name in
                                    ('factor', 'period', 'valid_fraction'))
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('El coeficiente Ccc, T o su cobertura no son números válidos.') from error
    if (not math.isfinite(factor) or factor <= 0 or not math.isfinite(fraction)
            or not 0 < fraction <= 1):
        raise ValueError('El coeficiente Ccc o su cobertura no son válidos.')
    anchors = period_anchors(period)
    if period > 500:
        raise ValueError('El Método racional admite T hasta 500 años.')
    if record['rcp'] not in SCENARIOS or record['horizon'] not in HORIZONS:
        raise ValueError('Escenario u horizonte CEDEX no válido.')
    fingerprint = record['fingerprint']
    if (not isinstance(fingerprint, str) or len(fingerprint) != 64
            or any(c not in '0123456789abcdef' for c in fingerprint)):
        raise ValueError('La alternativa Ccc no identifica la cuenca activa.')
    sources = record['sources']
    if (not isinstance(sources, (list, tuple)) or len(sources) != len(anchors)
            or any(not isinstance(s, str) or not s or len(s) > 4096 or
                   '\x00' in s or not (Path(s).is_absolute() or PureWindowsPath(s).is_absolute())
                   for s in sources)):
        raise ValueError('No se han identificado las fuentes CEDEX originales.')
    if type(record.get('edited', False)) is not bool:
        raise ValueError('La marca de edición Ccc no es válida.')
    result = dict(factor=factor, period=period, rcp=record['rcp'],
                horizon=record['horizon'], fingerprint=fingerprint,
                valid_fraction=fraction, sources=list(sources),
                edited=record.get('edited', False))
    if 'data_basis' in record:
        spatial = record['data_basis'] == 'official_mean_spatial_extension'
        if record['data_basis'] not in ('official_mean_complete', 'official_mean_spatial_extension'):
            raise ValueError('Procedencia climática no reconocida.')
        try:
            portions = [record[k] for k in ('significant_fraction', 'non_significant_fraction')]
            if any(isinstance(v, bool) for v in portions):
                raise ValueError('Cobertura booleana.')
            significant, extra = map(float, portions)
            estimated = float(record['estimated_fraction']) if spatial else 0.
            if (not all(math.isfinite(v) and 0 <= v <= 1 for v in (significant, extra, estimated))
                    or not math.isclose(significant + extra + estimated, fraction, rel_tol=0, abs_tol=1e-8)):
                raise ValueError('Coberturas incoherentes.')
            references = record['significant_sources']
            if (not isinstance(references, (list, tuple)) or len(references) != len(anchors)
                    or any(not isinstance(s, str) or not s or len(s) > 4096 or '\x00' in s
                           or not (Path(s).is_absolute() or PureWindowsPath(s).is_absolute()) for s in references)):
                raise ValueError('Fuentes significativas ausentes.')
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise ValueError('La cobertura climática completa no contiene una procedencia válida.') from error
        result.update(data_basis=record['data_basis'], significant_fraction=significant,
                      non_significant_fraction=extra, significant_sources=list(references))
        if spatial:
            try:
                official = float(record['official_fraction'])
                methods = record['spatial_methods']
                rmse, distance = (float(record[k]) for k in ('spatial_cv_rmse_percent', 'spatial_max_distance_km'))
                sources_official = record['official_sources']
                if (isinstance(record['estim