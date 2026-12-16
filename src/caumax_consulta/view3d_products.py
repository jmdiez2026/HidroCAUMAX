"""Independent time series for the rainfall and soil-moisture overlays."""
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from threading import Event
from time import monotonic

import numpy as np

from . import satellite_rainfall, satellite_ssm


IDS = {'h40b': 'h40b', 'ssm': 's1_ssm'}
FOLDERS = {'h40b': 'Meteosat', 'ssm': 'Sentinel1'}
SOURCE = {'h40b': 'H SAF H40B · Copyright EUMETSAT',
          'ssm': 'Copernicus Land · Sentinel-1 SSM Europa'}
SERVICE = {'h40b': 'https://view.eumetsat.int/',
           'ssm': 'https://stac.dataspace.copernicus.eu/v1/collections/' + satellite_ssm._COLLECTION}
UNITS = {'h40b': 'mm/h', 'ssm': '%'}
_TIMEOUT = 15.
_ERRORS = (ValueError, RuntimeError, OSError, HTTPException, IndexError, KeyError, TypeError)


def _recent(key, stamp, now):
    if key == 'h40b':
        last = datetime.strptime(stamp, '%Y-%m-%dT%H:%MZ').replace(tzinfo=timezone.utc)
        return timedelta() <= now - last < timedelta(minutes=40)
    last = datetime.strptime(stamp, '%Y-%m-%d').date()
    return timedelta() <= now.date() - last < timedelta(days=2)


def _latest(key, grid, bounds, now, reachable, stopped, result, cached):
    """Keep distinct acquisitions, including two H40B times on the same UTC day."""
    provider = satellite_rainfall if key == 'h40b' else satellite_ssm
    product = IDS[key]
    if not reachable(SERVICE[key], stopped):
        return
    today = now.date()
    # SSM releases can lag months behind acquisition. The provider returns a
    # single catalogue page for a year. Never substitute today's date.
    start = today - timedelta(days=1 if key == 'h40b' else 364)
    scenes = provider.search(product, bounds, start.isoformat(), today.isoformat(), None, stopped)
    # SSM is a daily mosaic over Europe. The newest published file may
    # have no measurement at this particular location.
    for scene in scenes[:3 if key == 'h40b' else 5]:
        if stopped():
            return
        try:
            values = cached.get(scene['date'])
            if values is None:
                values = provider.fetch(product, scene, grid, False, stopped, lambda _: None)
        except ValueError as exc:
            if 'sin datos válidos' in str(exc) or 'No hay observaciones válidas' in str(exc):
                continue
            raise
        if not stopped() and np.isfinite(values).any():
            result[scene['date']] = values
        if len(result) == 2:
            break


def supplement(grid, bounds, observations, project, cancel, reachable, warnings):
    """Optional fallbacks with a shared time budget and no GUI/file access.

    The provider's socket may take longer to time out. Pass only a private
    event to workers so they can never call a disposed QgsTask or modify a
    completed view. Keep the last successful pair on an unavailable service.
    """
    now = datetime.now(timezone.utc)
    wanted = [key for key, rows in observations.items() if key not in project
              and (not rows or not _recent(key, max(rows), now))
              and (key != 'ssm' or satellite_ssm.available_credentials())]
    if not wanted:
        return {}
    pool = ThreadPoolExecutor(max_workers=len(wanted), thread_name_prefix='Vista3D')
    stop = Event()
    results = {key: {} for key in wanted}
    try:
        deadline = monotonic() + _TIMEOUT
        jobs = {pool.submit(_latest, key, grid, bounds, now, reachable, stop.is_set,
                            results[key], observations[key]): key
                for key in wanted}
        pending = set(jobs)
        while pending and monotonic() < deadline:
            if cancel():
                raise InterruptedError('Preparación de imágenes cancelada.')
            _, pending = wait(pending, timeout=.1)
        stop.set()
        updates = {}
        for job, key in jobs.items():
            if job.done():
                try:
                    job.result()
                except _ERRORS:
                    # Do not publish external error strings or credentials in the HTML.
                    warnings.append(SOURCE[key] + ' · Consulta no disponible.')
            else:
                warnings.append(SOURCE[key] + ' · Tiempo de espera agotado.')
            if results[key]:
                combined = {**observations[key], **results[key]}
                keep = sorted(combined)[-2:]
                if any(combined[d] is not observations[key].get(d) for d in keep):
                    updates[key] = {d: combined[d] for d in keep}
        return updates
    finally:
        stop.set()
        pool.shutdown(wait=False)
