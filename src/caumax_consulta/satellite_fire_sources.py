"""Fuentes auxiliares para contrastar incendios forestales.

No todas las fuentes tienen resolución de píxel. Los focos térmicos son
evidencia contextual y nunca etiquetas directas de celdas de 20 m.
"""
import csv
from datetime import date
from io import StringIO
import json
from urllib.parse import quote
from urllib.request import Request, urlopen

SOURCES = (
    dict(id="sentinel2", name="Copernicus Sentinel-2 L2A", role="spectral",
         url="https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/S2L2A.html",
         resolution="10–20 m", access="Earth Search COG público"),
    dict(id="firms_viirs", name="NASA FIRMS VIIRS", role="thermal_context",
         url="https://firms.modaps.eosdis.nasa.gov/api/area/",
         resolution="375–750 m aprox.", access="API key gratuita requerida"),
    dict(id="firms_modis", name="NASA FIRMS MODIS", role="thermal_context",
         url="https://firms.modaps.eosdis.nasa.gov/api/area/",
         resolution="1 km aprox.", access="API key gratuita requerida"),
    dict(id="effis", name="Copernicus EFFIS", role="burnt_area_reference",
         url="https://forest-fire.emergency.copernicus.eu/",
         resolution="producto regional", access="servicios y descargas públicas; comprobar licencia y fecha"),
    dict(id="clms", name="Copernicus CLMS Burnt Area", role="burnt_area_reference",
         url="https://land.copernicus.eu/en/products/vegetation/burnt-area-v4-daily-300m",
         resolution="300 m", access="descarga pública"),
    dict(id="landsat_hls", name="NASA HLS", role="spectral_reference",
         url="https://hls.gsfc.nasa.gov/algorithms/", resolution="30 m",
         access="archivo público"),
    dict(id="sentinel1", name="Copernicus Sentinel-1", role="radar_context",
         url="https://dataspace.copernicus.eu/", resolution="dependiente del producto",
         access="catálogo Copernicus"),
    dict(id="miteco_egif", name="MITECO EGIF", role="perimeter_reference",
         url="https://www.miteco.gob.es/es/biodiversidad/temas/incendios-forestales/estadisticas-datos.html",
         resolution="estadística/perímetros disponibles", access="descarga pública según producto"),
    dict(id="copernicus_ems", name="Copernicus EMS", role="perimeter_reference",
         url="https://mapping.emergency.copernicus.eu/", resolution="variable",
         access="cartografía de activaciones"),
)

def _check_date(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Fecha FIRMS no válida.")
    return value

def fetch_firms_day(bbox, day, api_key, *, source="VIIRS_NOAA20_NRT", timeout=20):
    """Fetch one FIRMS CSV day. Returns point records; never rasterizes coarse points.

    bbox must be WGS84 west,south,east,north. API key can be supplied by the
    user at runtime and must never be written to project files or logs.
    """
    if not isinstance(api_key, str) or not api_key.strip() or len(api_key) > 256:
        raise ValueError("Configura una clave API de NASA FIRMS para consultar focos térmicos.")
    day = _check_date(day)
    if not isinstance(bbox, (tuple, list)) or len(bbox) != 4:
        raise ValueError("El área FIRMS debe ser una caja WGS84 de cuatro coordenadas.")
    west, south, east, north = map(float, bbox)
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("La caja WGS84 FIRMS no es válida.")
    allowed = {"VIIRS_SNPP_NRT", "VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT", "MODIS_NRT"}
    if source not in allowed:
        raise ValueError("Sensor FIRMS no permitido.")
    url = ("https://firms.modaps.eosdis.nasa.gov/api/area/csv/" + quote(api_key.strip(), safe="") +
           "/" + source + "/" + ",".join(map(str, (west, south, east, north))) + "/1/" + day)
    request = Request(url, headers={"User-Agent": "HidroCAUMAX QGIS", "Accept": "text/csv"})
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = response.read(4 * 1024 * 1024 + 1)
    except OSError as error:
        raise ValueError("No se pudo consultar NASA FIRMS: " + str(error)) from error
    if len(payload) > 4 * 1024 * 1024:
        raise ValueError("La respuesta FIRMS supera el límite de seguridad.")
    text = payload.decode("utf-8-sig")
    if text.lstrip().startswith("{") or "Invalid MAP_KEY" in text:
        raise ValueError("NASA FIRMS rechazó la clave o los parámetros de consulta.")
    rows = []
    for row in csv.DictReader(StringIO(text)):
        try:
            lat, lon = float(row["latitude"]), float(row["longitude"])
            confidence = row.get("confidence", "")
            rows.append(dict(latitude=lat, longitude=lon, confidence=confidence,
                             frp=float(row.get("frp") or 0), acq_date=row.get("acq_date"),
                             acq_time=row.get("acq_time"), satellite=row.get("satellite"),
                             instrument=row.get("instrument"), source=source))
        except (KeyError, TypeError, ValueError):
            continue
    return rows

def source_manifest(*, date_before, date_after, queried=(), unavailable=()):
    """JSON-safe provenance record for the sources actually queried."""
    return dict(date_before=date_before, date_after=date_after,
                sources=list(SOURCES), queried=list(queried), unavailable=list(unavailable),
                note="Focos térmicos y mapas regionales son evidencia contextual; no etiquetas de píxel.")
