"""CEDEX SQRT-R climate-quantile factors, with explicit raster provenance.

CEDEX maps are changes in *percent*, not dimensionless coefficients. Only
the active basin's exact polygon and verified rasters may produce a factor.
The original CEDEX rasters and native CAUMAX calculator are never modified.
"""
import math
import os
import tempfile
from urllib.request import urlopen
from pathlib import Path

import numpy as np
from osgeo import gdal, osr

SCENARIOS = ('RCP4.5', 'RCP8.5')
HORIZONS = ('2011-2040', '2041-2070', '2071-2100')
PERIODS = (10, 100, 500, 1000)
_YEARS = dict(zip(HORIZONS, ('2020', '2050', '2080')))
_EXTENSIONS = {'.asc', '.tif', '.tiff', '.grd', '.img'}
_RCP = {'RCP4.5': '45', 'RCP8.5': '85'}


def period_anchors(period):
    """CEDEX T anchors; interpolate in ln(T), never extrapolate below T=10."""
    period = float(period)
    if not math.isfinite(period) or period < PERIODS[0] or period > PERIODS[-1]:
        raise ValueError('CEDEX no permite calcular Ccc para T fuera de 10–1000 años.')
    for anchor in PERIODS:
        if math.isclose(period, anchor, rel_tol=0, abs_tol=1e-10):
            return ((anchor, 1.0),)
    for lower, upper in zip(PERIODS, PERIODS[1:]):
        if lower < period < upper:
            fraction = (math.log(period) - math.log(lower)) / (math.log(upper) - math.log(lower))
            return ((lower, 1.0 - fraction), (upper, fraction))
    raise ValueError('Periodo de retorno CEDEX no reconocido.')


def percent_factor(change_percent):
    """Convert percent change to a strictly positive precipitation multiplier."""
    value = float(change_percent)
    factor = 1.0 + value / 100.0
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError('La tasa CEDEX debe ser finita y superior a −100 %.')
    return factor


def raster_key(rcp, horizon, period):
    if rcp not in SCENARIOS or horizon not in HORIZONS or period not in PERIODS:
        raise ValueError('Combinación CEDEX no reconocida.')
    return rcp, horizon, period


def cedex_filename(rcp, horizon, period):
    """Official CEDEX SQRT-R alpha=.10 mean-significant ASCII stem.

    Filenames ending with i are all-mean rates, and those ending with 1 or 9
    are percentiles. They are NOT substituted for the significant mean.
    """
    raster_key(rcp, horizon, period)
    return 'asr' + _RCP[rcp] + _YEARS[horizon] + ('1_3' if period == 1000 else str(period))


def discover_rasters(folder):
    """Locate only unambiguous original SQRT-R significant-mean rasters."""
    folder = Path(folder)
    if not folder.is_dir():
        return {}
    found = {}
    files = (path for path in folder.rglob('*')
             if path.is_file() and path.suffix.lower() in _EXTENSIONS)
    matches = {}
    for file in files:
        stem = file.stem.lower()
        for scenario in SCENARIOS:
            for horizon in HORIZONS:
                for period in PERIODS:
                    key = (scenario, horizon, period)
                    if stem == cedex_filename(*key):
                        matches.setdefault(key, []).append(file)
    for key, candidates in matches.items():
        if len(candidates) == 1:  # no guessing when formats/paths collide
            found[key] = str(candidates[0].resolve())
    return found


def source_pair(mapping, rcp, horizon, period):
    anchors = period_anchors(period)
    sources = []
    for period_anchor, weight in anchors:
        key = raster_key(rcp, horizon, period_anchor)
        filename = mapping.get(key)
        if not filename or not Path(filename).is_file():
            raise ValueError(f'Falta el ráster CEDEX significativo {rcp}, {horizon}, T={period_anchor}.')
        sources.append((str(Path(filename).resolve()), weight))
    return sources


def basin_climate_mean(analysis, source, cancelled=lambda: False):
    from .basin_hydrology import basin_raster_mean
    record = basin_raster_mean(analysis, source, statistics=True,
                               physical_unit='climate_percent', cancelled=cancelled)
    if record.get('status') not in ('ok', 'partial') or record.get('mean_mm') is None:
        raise ValueError('; '.join(record.get('notes', ())) or 'Sin cobertura CEDEX sobre la cuenca.')
    record = dict(record)
    record['delta_percent'] = record.pop('mean_mm')
    record['factor'] = percent_factor(record['delta_percent'])
    return record


def interpolated_raster(first, second, period, destination, cancelled=lambda: False):
    """Cell-by-cell interpolation of percent changes on the same CEDEX grid.

    NoData in either endpoint remains NoData. Both original rasters stay intact.
    """
    anchors = period_anchors(period)
    if len(anchors) != 2:
        raise ValueError('La interpolación requiere un T entre dos anclas CEDEX.')
    destination = Path(destination)
    if destination.exists() or destination.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('Se requiere un GeoTIFF nuevo para el T interpolado.')
    a = gdal.Open(str(first), gdal.GA_ReadOnly)
    b = gdal.Open(str(second), gdal.GA_ReadOnly)
    if a is None or b is None or a.RasterCount != 1 or b.RasterCount != 1:
        raise ValueError('Los dos rásteres CEDEX deben ser monobanda y legibles.')
    gt1, gt2 = a.GetGeoTransform(), b.GetGeoTransform()
    sa, sb = osr.SpatialReference(), osr.SpatialReference()
    if (sa.ImportFromWkt(a.GetProjectionRef()) != 0 or
            sb.ImportFromWkt(b.GetProjectionRef()) != 0 or not sa.IsSame(sb)
            or a.RasterXSize != b.RasterXSize or a.RasterYSize != b.RasterYSize
            or any(not math.isclose(x, y, rel_tol=0, abs_tol=1e-9) for x, y in zip(gt1, gt2))):
        raise ValueError('Los rásteres de interpolación tienen rejillas o CRS incompatibles.')
    options = ['COMPRESS=LZW', 'TILED=YES']
    output = gdal.GetDriverByName('GTiff').Create(str(destination),
                                                  a.RasterXSize, a.RasterYSize, 1,
                                                  gdal.GDT_Float64, options=options)
    if output is None:
        raise ValueError('No se pudo construir el ráster CEDEX interpolado.')
    try:
        output.SetGeoTransform(gt1)
        output.SetProjection(a.GetProjectionRef())
        out_band = output.GetRasterBand(1)
        out_band.SetNoDataValue(-9999.0)
        out_band.SetUnitType('%')
        weights = (anchors[0][1], anchors[1][1])
        for row in range(0, a.RasterYSize, 64):
            if cancelled():
                raise InterruptedError('Interpolación climática cancelada.')
            h = min(64, a.RasterYSize - row)
            block = []
            valid = np.ones((h, a.RasterXSize), dtype=bool)
            for dataset in (a, b):
                band = dataset.GetRasterBand(1)
                raw = band.ReadAsArray(0, row, a.RasterXSize, h)
                if raw is None:
                    raise ValueError('Fallo al leer una celda CEDEX.')
                raw = np.asarray(raw, dtype=np.float64)
                physical = raw * (band.GetScale() or 1.0) + (band.GetOffset() or 0.0)
                valid &= np.isfinite(physical) & (physical > -100)
                nodata = band.GetNoDataValue()
                if nodata is not None:
                    valid &= raw != nodata
                if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
                    mask = band.GetMaskBand().ReadAsArray(0, row, a.RasterXSize, h)
                    valid &= mask != 0
                block.append(physical)
            values = np.where(valid, block[0] * weights[0] + block[1] * weights[1], -9999.)
            if out_band.WriteArray(values, 0, row) != 0:
                raise ValueError('No se pudo escribir el ráster climático interpolado.')
        output.SetMetadataItem('HIDROCAUMAX_PRODUCT', 'CCC_INTERPOLATED')
        output.SetMetadataItem('HIDROCAUMAX_CCC_T', str(float(period)))
        output.SetMetadataItem('HIDROCAUMAX_CCC_SOURCES', str(first) + ' | ' + str(second))
        output.FlushCache()
    except Exception:
        output = None
        destination.unlink(missing_ok=True)
        raise
    finally:
        output = a = b = None
    return destination


def evaluate_combination(analysis, mapping, rcp, horizon, period, cancelled=lambda: False):
    """Calculate one basin mean; interpolation precedes spatial averaging."""
    import tempfile
    sources = source_pair(mapping, rcp, horizon, period)
    if len(sources) == 1:
        result = basin_climate_mean(analysis, sources[0][0], cancelled=cancelled)
    else:
        with tempfile.TemporaryDirectory(prefix='hc-cedex-') as temp:
            path = interpolated_raster(sources[0][0], sources[1][0], period,
                                       Path(temp) / 'clima.tif', cancelled=cancelled)
            result = basin_climate_mean(analysis, str(path), cancelled=cancelled)
    result['sources'] = tuple(source for source, _ in sources)
    result['return_period'] = float(period)
    result['rcp'] = rcp
    result['horizon'] = horizon
    return result


# Exact public links from CEDEX's SQRT-R significant-mean catalogues.
CATALOGUE = 'https://ceh.cedex.es/web/Imp_CClimatico_Pmax.htm'
_DOWNLOAD_BASE = 'https://ceh.cedex.es/web/documentos/Imp_CClimatico_Pmax/'
_DOWNLOAD_FOLDERS = {
    False: 'SQRT_R/meanrelc_sig010_M4500/',
    True: 'Capas_enviadas_finales_adicionales_T1000/meanrelc_sig0.10_M4500/',
}


def _download(url, destination, cancelled):
    from urllib.parse import urlparse
    target = Path(destination)
    handle, staging_name = tempfile.mkstemp(prefix='.cedex-', dir=target.parent)
    staging = Path(staging_name)
    try:
        with os.fdopen(handle, 'wb') as stream, urlopen(url, timeout=30) as response:
            final = urlparse(response.geturl())
            if final.scheme != 'https' or final.hostname != 'ceh.cedex.es':
                raise ValueError('Descarga redirigida a un origen no autorizado.')
            total = 0
            while True:
                if cancelled():
                    raise InterruptedError('Descarga CEDEX cancelada.')
                chunk = response.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > 32 * 1024 * 1024:
                    raise ValueError('Descarga CEDEX demasiado grande.')
                stream.write(chunk)
        if not total:
            raise ValueError('El fichero CEDEX está vacío.')
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def official_raster(folder, rcp, horizon, period, cancelled=lambda: False):
    stem = cedex_filename(rcp, horizon, period)
    directory = Path(folder) / ('T1000' if period == 1000 else 'T10-500')
    directory.mkdir(parents=True, exist_ok=True)
    asc, prj = directory / (stem + '.asc'), directory / (stem + '.prj')
    base = _DOWNLOAD_BASE + _DOWNLOAD_FOLDERS[period == 1000]
    for target, remote in ((asc, stem + '.asc'), (prj, 'aSR' + stem[3:] + '.prj')):
        if not target.is_file():
            _download(base + remote, target, cancelled)
    dataset = gdal.Open(str(asc), gdal.GA_ReadOnly)
    try:
        if dataset is None or dataset.RasterCount != 1 or not dataset.GetProjectionRef():
            raise ValueError('CEDEX no ha proporcionado un ráster monobanda con CRS válido.')
    finally:
        dataset = None
    return str(asc.resolve())


def resolve_sources(folder, cache, rcp, horizon, period, cancelled=lambda: False):
    """Use a user-selected original directory or the official public catalogue."""
    mapping = discover_rasters(folder) if folder else {}
    if not folder:
        for anchor, _weight in period_anchors(period):
            mapping[(rcp, horizon, anchor)] = official_raster(cache, rcp, horizon, anchor, cancelled)
    return source_pair(mapping, rcp, horizon, period)


def factor_raster(sources, destination, *, period, rcp, horizon, cancelled=lambda: False):
    """Materialize Ccc in the original CEDEX grid; NoData is never imputed."""
    if len(sources) not in (1, 2):
        raise ValueError('Se requiere uno o dos rásteres CEDEX.')
    destination = Path(destination)
    if destination.exists() or destination.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('Se requiere un GeoTIFF nuevo.')
    datasets, output = [], None
    try:
        for source, weight in sources:
            dataset = gdal.Open(str(source), gdal.GA_ReadOnly)
            if dataset is None or dataset.RasterCount != 1 or not dataset.GetProjectionRef():
                raise ValueError('Ráster CEDEX sin CRS o monobanda: ' + str(source))
            unit = (dataset.GetRasterBand(1).GetUnitType() or '').strip().lower()
            if unit and unit not in ('%', 'percent', 'percentage', 'porcentaje', 'pct'):
                raise ValueError('Se esperan tasas de cambio porcentuales CEDEX.')
            datasets.append((dataset, float(weight)))
        first = datasets[0][0]
        gt, crs = first.GetGeoTransform(), first.GetSpatialRef()
        if crs is None or gt[1] <= 0 or gt[5] >= 0 or gt[2] or gt[4]:
            raise ValueError('La rejilla CEDEX no tiene una georreferenciación ortogonal válida.')
        for other, _ in datasets:
            if (other.GetSpatialRef() is None or not crs.IsSame(other.GetSpatialRef())
                    or (other.RasterXSize, other.RasterYSize) != (first.RasterXSize, first.RasterYSize)
                    or any(not math.isclose(x, y, abs_tol=1e-9, rel_tol=0)
                           for x, y in zip(gt, other.GetGeoTransform()))):
                raise ValueError('Los periodos contiguos no comparten rejilla y CRS.')
        output = gdal.GetDriverByName('GTiff').Create(str(destination), first.RasterXSize,
            first.RasterYSize, 1, gdal.GDT_Float64, options=['COMPRESS=LZW', 'TILED=YES'])
        if output is None:
            raise ValueError('No se pudo crear Ccc.')
        output.SetGeoTransform(gt)
        output.SetProjection(first.GetProjectionRef())
        out = output.GetRasterBand(1)
        out.SetNoDataValue(-9999.)
        out.SetUnitType('1')
        for row in range(0, first.RasterYSize, 64):
            if cancelled():
                raise InterruptedError('Generación de Ccc cancelada.')
            h = min(64, first.RasterYSize - row)
            valid = np.ones((h, first.RasterXSize), dtype=bool)
            delta = np.zeros(valid.shape, dtype=np.float64)
            for dataset, weight in datasets:
                band = dataset.GetRasterBand(1)
                raw = band.ReadAsArray(0, row, first.RasterXSize, h)
                if raw is None:
                    raise ValueError('No se pudieron leer celdas CEDEX.')
                raw = np.asarray(raw, dtype=np.float64)
                scale, offset = band.GetScale(), band.GetOffset()
                physical = raw * (1.0 if scale is None else scale) + (0.0 if offset is None else offset)
                good = np.isfinite(raw) & np.isfinite(physical) & (physical > -100)
                nodata = band.GetNoDataValue()
                if nodata is not None:
                    good &= raw != nodata
                if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
                    mask = band.GetMaskBand().ReadAsArray(0, row, first.RasterXSize, h)
                    if mask is None:
                        raise ValueError('No se pudo leer la máscara CEDEX.')
                    good &= mask != 0
                valid &= good
                delta += np.where(good, physical, 0.) * weight
            if out.WriteArray(np.where(valid, 1.0 + delta / 100.0, -9999.), 0, row) not in (None, 0):
                raise ValueError('No se pudo escribir la capa Ccc.')
        for key, value in {
            'HIDROCAUMAX_PRODUCT': 'CCC_CEDEX_FACTOR',
            'HIDROCAUMAX_CCC_T': str(float(period)),
            'HIDROCAUMAX_CCC_RCP': rcp, 'HIDROCAUMAX_CCC_HORIZON': horizon,
            'HIDROCAUMAX_CCC_SOURCES': ' | '.join(str(s) for s, w in sources),
            'HIDROCAUMAX_CCC_WEIGHTS': ' | '.join(str(w) for s, w in sources),
        }.items():
            output.SetMetadataItem(key, value)
        output.FlushCache()
        out = output = None
        return destination
    except Exception:
        output = None
        destination.unlink(missing_ok=True)
        raise
    finally:
        datasets.clear()


def factor_statistics(analysis, path, cancelled=lambda: False):
    from .basin_hydrology import basin_raster_mean
    record = basin_raster_mean(analysis, str(path), statistics=True, physical_unit='ratio',
                               cancelled=cancelled)
    if record.get('status') not in ('ok', 'partial') or record.get('mean_mm') is None:
        raise ValueError('; '.join(record.get('notes', ())) or 'Sin cobertura CEDEX sobre la cuenca.')
    record = dict(record)
    record['factor'] = float(record['mean_mm'])
    record['delta_percent'] = 100.0 * (record['factor'] - 1.0)
    return record
