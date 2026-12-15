"""Antecedent precipitation from the NASA POWER daily point service.

PRECTOTCORR is corrected precipitation in mm/day for a 0.5° × 0.625° cell.
Recent GEOS-IT values can be revised as MERRA-2 becomes available. This is
regional context for imagery, not a local gauge or a watershed average.
https://power.larc.nasa.gov/docs/services/api/temporal/daily/
https://power.larc.nasa.gov/docs/methodology/data/sources_meteorology/
"""
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException
import json
import math
from time import monotonic
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


_API = 'https://power.larc.nasa.gov/api/temporal/daily/point'
_MAX_BYTES = 1024 * 1024
_SERIES_START = date(1981, 1, 1)


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Consulta de precipitación cancelada.')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _daily(latitude, longitude, start, end, cancelled):
    params = dict(parameters='PRECTOTCORR', community='AG', longitude=round(longitude, 3),
                  latitude=round(latitude, 3), start=start.strftime('%Y%m%d'),
                  end=end.strftime('%Y%m%d'), format='JSON')
    params['time-standard'] = 'UTC'
    request = Request(_API + '?' + urlencode(params),
                      headers={'User-Agent': 'HidroCAUMAX QGIS', 'Accept': 'application/json'})
    _check(cancelled)
    deadline = monotonic() + 25
    data = bytearray()
    try:
        with build_opener(_NoRedirect()).open(request, timeout=12) as response:
            while True:
                _check(cancelled)
                if monotonic() > deadline:
                    raise TimeoutError
                block = response.read1(32768)
                if not block:
                    break
                data.extend(block)
                if len(data) > _MAX_BYTES:
                    raise ValueError('Respuesta excesiva de NASA POWER.')
    except InterruptedError:
        raise
    except (OSError, HTTPException) as exc:
        _check(cancelled)
        raise RuntimeError('No se pudo consultar la precipitación de NASA POWER.') from exc
    _check(cancelled)
    try:
        doc = json.loads(data)
        header = doc['header']
        values = doc['properties']['parameter']['PRECTOTCORR']
        units = doc['parameters']['PRECTOTCORR']['units']
        if header['time_standard'] != 'UTC' or units != 'mm/day' or not isinstance(values, dict):
            raise ValueError
        return values, header.get('fill_value', -999)
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError('NASA POWER no devolvió precipitación diaria válida en mm/día UTC.') from exc


def _totals(day, values, missing):
    """Require each of the 30 UTC days. Missing days never count as dry."""
    amounts = []
    for offset in range(1, 31):
        value = values.get((day - timedelta(days=offset)).strftime('%Y%m%d'))
        if (type(value) not in (int, float) or value == missing
                or value < 0 or not math.isfinite(value)):
            return None
        amounts.append(value)
    # Equal accumulations should tie even when their daily fractions differ.
    return round(math.fsum(amounts[:7]), 8), round(math.fsum(amounts), 8)


def rain_context(latitude, longitude, days, cancelled=lambda: False):
    """Return mm7, mm30 and source keyed by ISO scene date, excluding that day.

    normal30 is the mean of the same 30-day windows preceding that calendar
    date in 1991–2020. percentile30 is the empirical midrank (0–100), not SPI.
    Both require all 30 years and are omitted for 29 February. A single bounded
    request serves both scenes. Inputs are WGS84 latitude and longitude.
    """
    _check(cancelled)
    try:
        latitude, longitude = float(latitude), float(longitude)
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Indica coordenadas geográficas válidas.') from exc
    try:
        if not 1 <= len(days) <= 2:
            raise ValueError
        scenes = {day: date.fromisoformat(day) for day in days}
        if any(day.isoformat() != key for key, day in scenes.items()):
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise ValueError('Indica una o dos fechas en formato AAAA-MM-DD.') from exc

    today = datetime.now(timezone.utc).date()
    references = {}
    for scene in scenes.values():
        if _SERIES_START + timedelta(days=30) <= scene <= today:
            references[scene] = (() if (scene.month, scene.day) == (2, 29) else
                                 tuple(scene.replace(year=y) for y in range(1991, 2021)))
    if not references:
        return {}
    dates = [d for scene, years in references.items() for d in (scene, *years)]
    values, missing = _daily(latitude, longitude, min(dates) - timedelta(days=30),
                             max(dates) - timedelta(days=1), cancelled)
    results = {}
    for scene, years in references.items():
        _check(cancelled)
        totals = _totals(scene, values, missing)
        if totals is None:
            continue
        row = dict(mm7=totals[0], mm30=totals[1], source='NASA POWER')
        sample = []
        for reference in years:
            _check(cancelled)
            previous = _totals(reference, values, missing)
            if previous is None:
                break
            sample.append(previous[1])
        if len(sample) == 30:
            below = sum(value < totals[1] for value in sample)
            equal = sample.count(totals[1])
            row.update(normal30=math.fsum(sample) / len(sample),
                       percentile30=100 * (below + 0.5 * equal) / len(sample))
        results[scene.isoformat()] = row
    _check(cancelled)
    return results
