"""Portable HidroMET annual maximum daily rainfall fits, in millimetres.

The file carries fitted parameters. No observations are refitted and no network
access or scientific Python packages are needed in QGIS.
"""
import json
import math
from pathlib import Path
from statistics import NormalDist


_MODELS = ('gumbel', 'sqrt_et_max', 'log_pearson_iii')
_HEADER = dict(schema='HidroMET-Pd', version=1, variable='annual_max_daily_precipitation',
               unit='mm', method='L-moments')
_MAX_BYTES = 1024 * 1024


def _number(value, label, *, positive=False):
    if type(value) not in (int, float):
        raise ValueError(f'HidroMET · {label} no válido.')
    try:
        value = float(value)
    except OverflowError as error:
        raise ValueError(f'HidroMET · {label} fuera de rango.') from error
    if not math.isfinite(value) or (positive and value <= 0):
        raise ValueError(f'HidroMET · {label} fuera de rango.')
    return value


def _period(value):
    years = _number(value, 'periodo de retorno')
    if not 2 <= years <= 500:
        raise ValueError('HidroMET · El periodo de retorno debe estar entre 2 y 500 años.')
    return years


def _gamma_cdf(a, x):
    """Regularized lower incomplete gamma P(a,x), DLMF §§8.7 and 8.9."""
    if x <= 0:
        return 0.
    log_weight = a * math.log(x) - x - math.lgamma(a)
    if x < a + 1:
        # Positive power series, with the factor 1/a outside the sum.
        term = total = 1.
        for n in range(1, 2001):
            term *= x / (a + n)
            total += term
            if term <= 2e-15 * total:
                return total * math.exp(log_weight - math.log(a))
    else:
        # Evaluate the continued fraction for the smaller upper tail by
        # successive convergents. Rescale at every step to avoid overflow.
        prev_num, num = 0., 1.
        prev_den, den = 1., x + 1 - a
        for n in range(1, 2001):
            b, c = x + 1 - a + 2 * n, n * (a - n)
            next_num = b * num + c * prev_num
            next_den = b * den + c * prev_den
            if abs(next_num * den - num * next_den) <= 2e-15 * abs(num * next_den):
                return 1. - math.exp(log_weight) * (next_num / next_den)
            prev_num, num = num / next_den, next_num / next_den
            prev_den, den = den / next_den, 1.
    raise ValueError('HidroMET · No converge el cálculo de Log-Pearson III.')


def _pearson_factor(skew, p):
    """Standardized Pearson III quantile for either sign of skewness."""
    if abs(skew) <= .02:
        # Inverse-gamma expansion around the normal limit. Using signed
        # 1/sqrt(shape) avoids subtracting two nearly equal large numbers.
        z = NormalDist().inv_cdf(p)
        h = skew / 2.
        return (z + h * (z*z - 1.) / 3. + h**2 * (z**3 - 7.*z) / 36.
                - h**3 * (3.*z**4 + 7.*z*z - 16.) / 810.
                + h**4 * (9.*z**5 + 256.*z**3 - 433.*z) / 38880.)
    root = 2. / abs(skew)
    shape = root * root
    if not shape:
        raise ValueError('HidroMET · Asimetría de Log-Pearson III fuera de rango.')
    target = p if skew > 0 else 1. - p
    # By Cantelli's inequality, 24 standard deviations covers p <= 0.998.
    lo, hi = 0., shape + 24. * root
    for _ in range(64):
        x = (lo + hi) / 2.
        if x == lo or x == hi:
            break
        if _gamma_cdf(shape, x) < target:
            lo = x
        else:
            hi = x
    return ((lo + hi) / 2. - shape) * (skew / 2.)


def _sqrt_quantile(k, alpha, reduced):
    # F(x) = exp[-k (1+w) exp(-w)], w = sqrt(alpha*x). Invert on w>=0.
    target = math.log(k) + reduced
    if target <= 0:
        return 0.  # Point mass exp(-k) at zero.
    lo, hi = 0., 2. * (target + 1.)
    for _ in range(64):
        w = (lo + hi) / 2.
        if w - math.log1p(w) < target:
            lo = w
        else:
            hi = w
    return ((lo + hi) / 2.)**2 / alpha


def quantiles(package, period):
    """Evaluate a validated package at T with no intermediate rounding."""
    years = _period(period)
    reduced = -math.log(-math.log1p(-1. / years))
    try:
        models = package['distributions']
        g, s, lp = (models[key] for key in _MODELS)
        location = _number(g['location'], 'parámetro de posición de Gumbel')
        scale = _number(g['scale'], 'parámetro de escala de Gumbel', positive=True)
        k = _number(s['k'], 'k de SQRT-ET máx', positive=True)
        alpha = _number(s['alpha'], 'α de SQRT-ET máx', positive=True)
        mean = _number(lp['mean'], 'promedio logarítmico')
        sigma = _number(lp['sigma'], 'parámetro σ de Log-Pearson III', positive=True)
        skew = _number(lp['skew'], 'coeficiente de asimetría')
        if lp['log_base'] != 'e' or lp['normal'] is not (skew == 0):
            raise ValueError('HidroMET · Base logarítmica o rama de Log-Pearson III no válida.')
        values = (location + scale * reduced, _sqrt_quantile(k, alpha, reduced),
                  math.exp(mean + sigma * _pearson_factor(skew, 1. - 1. / years)))
    except (KeyError, TypeError) as error:
        raise ValueError('HidroMET · Faltan parámetros de las distribuciones.') from error
    except ArithmeticError as error:
        raise ValueError('HidroMET · Parámetros de precipitación fuera de rango.') from error
    if not all(math.isfinite(v) and v >= 0 for v in values) or not math.isfinite(sum(values)):
        raise ValueError('HidroMET · Se obtiene una precipitación no válida.')
    return dict(zip(_MODELS, values), max=max(values), mean=math.fsum(values) / 3., min=min(values))


def _validate_metadata(data):
    station, sample = data['station'], data['sample']
    if (not isinstance(station, dict) or not isinstance(station.get('name'), str)
            or not station['name'].strip() or not isinstance(station.get('id', ''), str)):
        raise ValueError('HidroMET · Estación no válida.')
    for key, limit in (('lat', 90), ('lon', 180)):
        if key in station and abs(_number(station[key], key)) > limit:
            raise ValueError('HidroMET · Coordenadas de la estación fuera de rango.')
    n, first, last = sample['n'], sample['first_year'], sample['last_year']
    if (not all(type(v) is int for v in (n, first, last))
            or not 1 <= first <= last <= 9999 or not 4 <= n <= last - first + 1):
        raise ValueError('HidroMET · Tamaño o años de la muestra no válidos.')
    filled = sample.get('filled_years', [])
    if (not isinstance(filled, list) or len(filled) > n
            or any(type(year) is not int or not first <= year <= last for year in filled)
            or len(set(filled)) != len(filled)):
        raise ValueError('HidroMET · Años completados no válidos.')


def validate_package(package):
    """Validate metadata and numerical controls, returning an independent JSON copy."""
    if (not isinstance(package, dict) or type(package.get('version')) is not int
            or any(package.get(key) != value for key, value in _HEADER.items())):
        raise ValueError('Se necesita HidroMET-Pd v1 de precipitación máxima diaria anual en mm por L-momentos.')
    try:
        encoded = json.dumps(package, allow_nan=False, ensure_ascii=False).encode('utf-8')
        if len(encoded) > _MAX_BYTES:
            raise ValueError('Archivo demasiado grande.')
        data = json.loads(encoded)
    except (ValueError, TypeError, RecursionError) as error:
        raise ValueError('HidroMET · Contenido JSON no válido o demasiado grande.') from error
    try:
        _validate_metadata(data)
        references = data['references']
        if not isinstance(references, list):
            raise ValueError('HidroMET · Se necesita una lista de cuantiles de control.')
        if len(references) > 64:
            raise ValueError('HidroMET · El archivo supera los 64 periodos de control.')
        seen = set()
        for row in references:
            years = _period(row['period'])
            if years in seen:
                raise ValueError('HidroMET · Periodo de control repetido.')
            seen.add(years)
            computed = quantiles(data, years)
            for name in _MODELS:
                expected = _number(row[name], 'cuantil de control')
                if expected < 0 or not math.isclose(computed[name], expected, rel_tol=1e-7, abs_tol=1e-6):
                    raise ValueError(f'HidroMET · El cuantil de control de {name} para T={years:g} no coincide.')
        if not {10, 100} <= seen:
            raise ValueError('HidroMET · Faltan los cuantiles de control de 10 y 100 años.')
        # All three curves are monotone. Check the full supported interval.
        quantiles(data, 2)
        quantiles(data, 500)
        return data
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError('HidroMET · Estación, muestra o cuantiles de control incompletos.') from error


def _unique_keys(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError('HidroMET · Hay claves JSON repetidas.')
    return row


def read_hidromet_json(path, *, max_bytes=_MAX_BYTES):
    """Read bounded UTF-8 JSON with unique keys, without choosing its schema."""
    try:
        with Path(path).open('rb') as source:
            raw = source.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError(f'HidroMET · El archivo supera {max_bytes // (1024 * 1024)} MiB.')
        return json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique_keys)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError('No se pudo leer el archivo de HidroMET. Comprueba el formato JSON.') from error


def load_package(path):
    """Read one bounded, UTF-8 encoded HidroMET-Pd file."""
    return validate_package(read_hidromet_json(path))


def selected_pd(state, period):
    """Manual Pd is local to its return period. None defers to native CEDEX."""
    if not state:
        return None
    years = _period(period)
    manual = state.get('manual')
    if manual is not None and _period(state['period']) == years:
        value = _number(manual, 'valor de Pd manual')
        if value < 0:
            raise ValueError('HidroMET · La precipitación manual no puede ser negativa.')
        return value
    choice = state['choice']
    if choice == 'cedex':
        return None
    if choice not in (*_MODELS, 'max', 'mean', 'min'):
        raise ValueError('HidroMET · Selección de Pd no válida.')
    return quantiles(state['package'], years)[choice]
