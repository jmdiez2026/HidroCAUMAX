"""CEDEX SQRT-R climate-quantile factors, with explicit raster provenance.

CEDEX maps are changes in *percent*, not dimensionless coefficients. Only
the active basin's exact polygon and verified rasters may produce a factor.
The original CEDEX rasters and native CAUMAX calculator are never modified.
"""
import math
import hashlib
import json
import tempfile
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


# Provenance link only: calculations never request the network.
CATALOGUE = 'https://ceh.cedex.es/web/Imp_CClimatico_Pmax.htm'
BUNDLED_CATALOGUE = Path(__file__).resolve().parent / 'data' / 'climate_cedex' / 'catalogue.json'


def _bundled_records(catalogue=None):
    """Require the complete installed catalogue, never a partial online cache."""
    try:
        document = json.loads((catalogue or BUNDLED_CATALOGUE).read_text(encoding='utf-8'))
        entries = document['rasters']
        expected = {(s, h, p) for s in SCENARIOS for h in HORIZONS for p in PERIODS}
        records = {(r['rcp'], r['horizon'], r['period']): r for r in entries}
        if document['schema_version'] != 1 or len(entries) != 24 or set(records) != expected:
            raise ValueError('Se requieren las 24 combinaciones CEDEX originales.')
        return records
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError('El catálogo CEDEX incorporado falta o está incompleto. '
                         'Reinstala el paquete completo de HidroCAUMAX; no se descargan capas durante el cálculo.') from error


def _verified_file(relative, digest, catalogue=None):
    root = (catalogue or BUNDLED_CATALOGUE).parent.resolve()
    try:
        path = (root / relative).resolve()
        path.relative_to(root)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Fichero ausente o modificado: ' + str(relative))
        return path
    except (OSError, ValueError, TypeError) as error:
        raise ValueError('La capa CEDEX incorporada falta o está dañada. '
                         'Reinstala el paquete completo de HidroCAUMAX.') from error


def official_raster(folder, rcp, horizon, period, cancelled=lambda: False, *, all_mean=False):
    """Return the verified bundled layer. ``folder`` is retained for API compatibility."""
    key = raster_key(rcp, horizon, period)
    if cancelled():
        raise InterruptedError('Cálculo CEDEX cancelado.')
    catalogue = BUNDLED_CATALOGUE.parent / 'all_mean' / 'catalogue.json' if all_mean else BUNDLED_CATALOGUE
    record = _bundled_records(catalogue)[key]
    try:
        path = _verified_file(record['path'], record['sha256'], catalogue)
        for kind in ('prj', 'metadata'):
            _verified_file(record['source'][kind + '_path'], record['source'][kind + '_sha256'], catalogue)
        grid = record['grid']
    except (KeyError, TypeError) as error:
        raise ValueError('Registro CEDEX incorporado incompleto; reinstala HidroCAUMAX.') from error
    dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
    try:
        if dataset is None or dataset.RasterCount != 1 or not dataset.GetProjectionRef():
            raise ValueError('La capa CEDEX incorporada no es monobanda o carece de CRS válido.')
        reference = osr.SpatialReference()
        reference.SetFromUserInput(grid['crs'])
        reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        band = dataset.GetRasterBand(1)
        if (not dataset.GetSpatialRef().IsSame(reference)
                or dataset.RasterXSize != grid['width'] or dataset.RasterYSize != grid['height']
                or list(dataset.GetGeoTransform()) != grid['geotransform']
                or band.GetNoDataValue() != grid['nodata']
                or gdal.GetDataTypeName(band.DataType) != grid['data_type']):
            raise ValueError('La capa CEDEX incorporada no coincide con su rejilla original.')
    finally:
        dataset = None
    return str(path)


def resolve_sources(folder, cache, rcp, horizon, period, cancelled=lambda: False):
    """Use a selected original directory or the complete offline CEDEX catalogue."""
    mapping = discover_rasters(folder) if folder else {}
    if not folder:
        for anchor, _weight in period_anchors(period):
            mapping[(rcp, horizon, anchor)] = official_raster(cache, rcp, horizon, anchor, cancelled)
    return source_pair(mapping, rcp, horizon, period)


def resolve_complete_sources(rcp, horizon, period, cancelled=lambda: False):
    """Explicitly select verified official all-mean rates; never infer from a name."""
    return [(official_raster(None, rcp, horizon, anchor, cancelled, all_mean=True), weight)
            for anchor, weight in period_anchors(period)]


def factor_raster(sources, destination, *, period, rcp, horizon, cancelled=lambda: False,
                  data_basis='significant_mean'):
    """Materialize Ccc in the original CEDEX grid; NoData is never imputed."""
    anchors = period_anchors(period)
    if (len(sources) != len(anchors) or any(not math.isclose(float(weight), expected, abs_tol=1e-12, rel_tol=0)
            for (_, weight), (_, expected) in zip(sources, anchors))):
        raise ValueError('Fuentes o pesos incompatibles con la interpolación CEDEX.')
    destination = Path(destination)
    if destination.exists() or destination.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('Se requiere un GeoTIFF nuevo.')
    datasets, output, out = [], None, None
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
        gt, crs = first.GetGeoTransform(can_return_null=True), first.GetSpatialRef()
        if (crs is None or gt is None or not all(math.isfinite(v) for v in gt)
                or gt[1] <= 0 or gt[5] >= 0 or gt[2] or gt[4]):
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
            'HIDROCAUMAX_CCC_DATA_BASIS': data_basis,
        }.items():
            output.SetMetadataItem(key, value)
        output.FlushCache()
        out = output = None
        return destination
    except Exception:
        out = output = None
        destination.unlink(missing_ok=True)
        raise
    finally:
        datasets.clear()


def factor_statistics(analysis, path, cancelled=lambda: False):
    from .basin_hydrology import basin_raster_mean
    record = basin_raster_mean(analysis, str(path), statistics=True, physical_unit='ratio',
                               cancelled=cancelled)
    if record.get('mean_mm') is None:
        detail = '; '.join(record.get('notes', ()))
        raise ValueError('La capa CEDEX seleccionada no contiene valores válidos en esta cuenca; '
                         'no se puede obtener Ccc para esta combinación.' + (' ' + detail if detail else ''))
    if record.get('status') not in ('ok', 'partial'):
        raise ValueError('; '.join(record.get('notes', ())) or 'Sin cobertura CEDEX sobre la cuenca.')
    record = dict(record)
    record['factor'] = float(record['mean_mm'])
    record['delta_percent'] = 100.0 * (record['factor'] - 1.0)
    return record


def complete_factor_statistics(analysis, path, significant_sources, *, period, rcp, horizon,
                               cancelled=lambda: False):
    """Report exact basin coverage of complete means and their significant subset.

    A cell interpolated in ln(T) is significant here only when both official
    anchor cells pass the published mask. No spatial interpolation is performed.
    """
    from .basin_hydrology import basin_raster_mean
    record = factor_statistics(analysis, path, cancelled)
    with tempfile.TemporaryDirectory(prefix='hidrocaumax-significance-') as temporary:
        significant_path = Path(temporary) / 'significant.tif'
        factor_raster(significant_sources, significant_path, period=period, rcp=rcp,
                      horizon=horizon, cancelled=cancelled)
        significant = basin_raster_mean(analysis, str(significant_path), physical_unit='ratio',
                                       cancelled=cancelled)
    fraction = min(record['valid_fraction'], max(0., float(significant['valid_fraction'])))
    record.update(data_basis='official_mean_complete', significant_fraction=fraction,
                  non_significant_fraction=max(0., record['valid_fraction'] - fraction),
                  significant_sources=[source for source, _ in significant_sources])
    return record


def coverage_notice(record):
    """Visible provenance for official values outside the significance mask."""
    if not record or record.get('data_basis') not in ('official_mean_complete', 'official_mean_spatial_extension'):
        return ''
    fraction = float(record.get('non_significant_fraction', 0.))
    estimated = float(record.get('estimated_fraction', 0.))
    messages = []
    if fraction > 1e-8:
        area = f'{100 * fraction:.2f}'.replace('.', ',')
        messages.append(f'{area} % de la cuenca usa tasas medias oficiales no significativas (α=0,10).')
    if estimated > 1e-8:
        area = f'{100 * estimated:.2f}'.replace('.', ',')
        method = 'kriging espacial'
        if 'regression_kriging_altitude' in record.get('spatial_methods', ()):
            method += ' con altitud donde mejora la validación'
        error = f"{record['spatial_cv_rmse_percent']:.2f}".replace('.', ',')
        distance = f"{record['spatial_max_distance_km']:.1f}".replace('.', ',')
        messages.append(f'{area} % de la cuenca usa estimaciones por {method}, no datos oficiales CEDEX. '
                        f'RMSE de validación espacial: {error} puntos porcentuales de tasa de precipitación. '
                        f'Distancia máxima de apoyo del conjunto ampliado: {distance} km. '
                        'La validación no garantiza el error local ni el del caudal calculado.')
    elif messages:
        messages.append('Huecos cubiertos con datos CEDEX, sin interpolación espacial.')
    return ' '.join(messages)
