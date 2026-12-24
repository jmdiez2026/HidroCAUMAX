"""Conservative rainfall disaggregation on a grid nested in native OPERA cells."""
from dataclasses import dataclass
from datetime import timedelta
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
from osgeo import gdal, ogr
from qgis.PyQt.QtCore import Qt

from . import satellite_dss as dss, satellite_opera as opera, satellite_output as output, satellite_sequence
from .satellite_radar import QUIET

_LABEL = 'AEMET + OPERA'
_CREDIT = 'Radar © AEMET · Mosaico OPERA © EUMETNET, CC BY 4.0'
_MINUTE = timedelta(minutes=1)
_OPERA_STEP = 15
_AEMET_STEP = 10
_WINDOW = 30


@dataclass(frozen=True)
class Options:
    minutes: int = 10
    metres: int = 500
    fallback: bool = False
    opera_undetect_zero: bool = False
    zr_a: float = 200.
    zr_b: float = 1.6


def windows(frames):
    """Align UTC intervals, interpreting each timestamp as an interval end."""
    stamps = {dss._utc(frame['day']): frame for frame in frames}
    if not stamps:
        return [], 0
    start = min(stamps) - _AEMET_STEP * _MINUTE
    offset = start.minute % _WINDOW
    if offset:
        start += (_WINDOW - offset) * _MINUTE
    count = (max(stamps) - start) // (_WINDOW * _MINUTE)
    periods = []
    used = set()
    for i in range(count):
        lower = start + i * _WINDOW * _MINUTE
        keys = [lower + end * _MINUTE for end in (10, 20, 30)]
        periods.append((lower, [stamps.get(end) for end in keys]))
        used.update(keys)
    skipped = len(stamps.keys() - used)
    return periods, skipped


def distribute(weights, opera_depth, subdivision, fallback):
    """Distribute one parent-cell depth over the fine grid and time slices."""
    n, height, width = weights.shape
    cols, rows = width // subdivision, height // subdivision
    tiles = weights.reshape(n, rows, subdivision, cols, subdivision)
    axes = (0, 2, 4)
    finite = np.isfinite(tiles)
    total = np.where(finite, tiles, 0.).sum(axis=axes, dtype=np.float64)
    valid = np.isfinite(opera_depth) & (opera_depth >= 0)
    dry = valid & (opera_depth == 0)
    usable = valid & ~dry & finite.all(axis=axes) & (total > 0)
    unresolved = valid & ~dry & ~usable
    extra = (None, slice(None), None, slice(None), None)
    factor = np.divide(opera_depth * subdivision**2, total,
                       out=np.zeros_like(total), where=usable)
    data = np.where(usable[extra], tiles * factor[extra], np.nan)
    data = np.where(dry[extra], 0., data)
    if fallback:
        data = np.where(unresolved[extra], (opera_depth / n)[extra], data)
    result = data.reshape(weights.shape).astype(np.float32)
    restored = result.reshape(n, rows, subdivision, cols, subdivision).sum(axis=axes, dtype=np.float64)
    verify = valid & np.isfinite(restored)
    if not np.allclose(restored[verify] / subdivision**2, opera_depth[verify], rtol=2e-6, atol=1e-6):
        raise ValueError('Falló la comprobación de conservación de lluvia de OPERA.')
    return result, dict(faltan_opera=int((~valid).sum()), sin_patron_aemet=int(unresolved.sum()),
                        reparto_uniforme=int(unresolved.sum()) if fallback else 0,
                        eco_aemet_con_opera_cero=int((dry & (total > 0)).sum()))


def fuse_window(weights, rates, subdivision, options):
    depths = np.asarray(rates, dtype=np.float64) * (_OPERA_STEP / 60.)
    if options.minutes == 10:
        return distribute(weights, depths[0] + depths[1], subdivision, options.fallback)
    # The middle ten-minute slot crosses the quarter hour at its midpoint.
    # Treat a scan as constant over its ten minutes and integrate the exact
    # five-minute overlap. Each individual fifteen-minute OPERA total is kept.
    results, counts = [], []
    for pattern, depth in zip((weights[0] + .5 * weights[1], .5 * weights[1] + weights[2]), depths):
        values, count = distribute(pattern[None], depth, subdivision, options.fallback)
        results.append(values[0])
        counts.append(count)
    return np.stack(results), {key: counts[0][key] + counts[1][key] for key in counts[0]}


def _nested(source_grid, native, metres):
    g = native.GetGeoTransform()
    if (g[1], g[2], g[4], g[5]) != (2000., 0., 0., -2000.):
        raise ValueError('Se requiere el producto RATE nativo de OPERA de 2 × 2 km.')
    srs, dest = dss._crs(source_grid['wkt']), dss._crs(native.GetProjection())
    from osgeo import osr
    transform = osr.CoordinateTransformation(srs, dest)
    bounds = dss._geometry((source_grid['width'], source_grid['height']), source_grid['gt'])
    west, south, east, north = transform.TransformBounds(*bounds, 21)
    left = max(0, math.floor((west - g[0]) / 2000))
    right = min(native.RasterXSize, math.ceil((east - g[0]) / 2000))
    top = max(0, math.floor((g[3] - north) / 2000))
    bottom = min(native.RasterYSize, math.ceil((g[3] - south) / 2000))
    cols, rows = right - left, bottom - top
    scale = 2000 // metres
    if min(cols, rows) <= 0 or cols * rows * scale**2 > 12_000_000 or max(cols, rows) * scale > 8192:
        raise ValueError('La malla de combinación queda fuera de OPERA o es demasiado grande.')
    grid = dict(width=cols * scale, height=rows * scale, wkt=native.GetProjection(),
                gt=(g[0]+left*2000, metres, 0., g[3]-top*2000, 0., -metres))
    signature = (g, native.GetProjection(), native.RasterXSize, native.RasterYSize)
    return (left, top, cols, rows), grid, scale, transform, signature


def _rate(native, window, zero):
    band = native.GetRasterBand(1)
    data = band.ReadAsArray(*window).astype(np.float32)
    if zero and (band.GetMetadataItem('undetect') or '').lower() == 'nan':
        nodata = band.GetNoDataValue()
        # The published COG encodes undetect separately from its fill value.
        if nodata is not None and math.isfinite(nodata):
            data[np.isnan(data)] = 0.
    data[(data == band.GetNoDataValue()) | ~np.isfinite(data) | (data < 0)] = np.nan
    return data


def _ppi(root, row, source, grid, options):
    path = dss.raster_path(root, row) if row else None
    if not path:
        return np.full((grid['height'], grid['width']), np.nan, dtype=np.float32)
    ds = dss._open(path)
    if (ds.GetMetadataItem('PRODUCT_ID') != 'aemet_ppi' or ds.GetMetadataItem('DATE_UTC') != row['day']
            or (ds.RasterXSize, ds.RasterYSize) != (source['width'], source['height'])
            or ds.GetGeoTransform() != tuple(source['gt'])
            or not dss._crs(ds.GetProjection()).IsSame(dss._crs(source['wkt']))):
        raise ValueError('El GeoTIFF PPI no coincide con la fecha o malla de la secuencia AEMET.')
    method = dss.Options('CUENCA', 'LLUVIA', classes='midpoint', zr_a=options.zr_a, zr_b=options.zr_b)
    weights = dss._values(ds, 'reflectivity', 10., method)
    rgba = ds.ReadAsArray()
    quiet = (rgba[3] == 100) & (rgba[:3] == np.array(QUIET)[:, None, None]).all(axis=0)
    weights[quiet] = 0.
    driver = gdal.GetDriverByName('MEM')

    def raster(g):
        result = driver.Create('', g['width'], g['height'], 1, gdal.GDT_Float32)
        result.SetProjection(g['wkt'])
        result.SetGeoTransform(g['gt'])
        result.GetRasterBand(1).SetNoDataValue(float('nan'))
        return result

    src, dst = raster(source), raster(grid)
    src.GetRasterBand(1).WriteArray(weights)
    dst.GetRasterBand(1).Fill(float('nan'))
    if gdal.ReprojectImage(src, dst, source['wkt'], grid['wkt'], gdal.GRA_NearestNeighbour):
        raise ValueError('No se pudo transferir el patrón de AEMET a la malla de OPERA.')
    return dst.ReadAsArray()


def combine(root, manifest, frames, options, folder, cancel, progress):
    if (options.minutes not in (10, 15) or options.metres not in (250, 400, 500, 1000)
            or not all(math.isfinite(v) and v > 0 for v in (options.zr_a, options.zr_b))):
        raise ValueError('Configuración de combinación no válida.')
    if dss.product_for(root, frames) != 'aemet_ppi':
        raise ValueError('La combinación requiere una secuencia de reflectividad PPI de AEMET.')
    periods, skipped = windows(frames)
    total = len(periods) * (_WINDOW // options.minutes)
    if not 2 <= total <= satellite_sequence.MAX_FRAMES:
        raise ValueError('Selecciona uno o más bloques completos de 30 minutos, hasta 120 imágenes de salida.')
    source = manifest['grid']
    dss._check(cancel)
    scenes = opera.search('opera_rate', None, periods[0][0].date().isoformat(),
                          (periods[-1][0] + _WINDOW * _MINUTE).date().isoformat(), None, cancel)
    lookup = {dss._utc(scene['date']): scene for scene in scenes}
    times = [start + m * _MINUTE for start, _ in periods for m in (15, 30)]
    first = next((lookup[t] for t in times if t in lookup), None)
    if first is None:
        raise ValueError('No hay tomas RATE de OPERA para el tramo seleccionado.')
    product = f'radar_fusion_{options.minutes}m'
    target = Path(folder) / f'secuencia_{product}_{uuid4().hex[:8]}'
    reports, entries = [], []
    with TemporaryDirectory(dir=folder, prefix='.hc-fusion-') as tmp:
        stage = Path(tmp) / 'secuencia'
        stage.mkdir()
        with opera.open_native('opera_rate', first, cancel) as native:
            window, grid, scale, projection, signature = _nested(source, native, options.metres)
            first_rate = _rate(native, window, options.opera_undetect_zero)
        basin = ogr.CreateGeometryFromWkb(bytes.fromhex(manifest['basin']))
        if basin is None or basin.IsEmpty() or basin.Transform(projection):
            raise ValueError('No se pudo transformar el contorno de la cuenca.')
        basin_wkb = bytes(basin.ExportToWkb())
        mask, coarse = output._mask(basin_wkb, grid)
        if not mask.any():
            raise ValueError('La malla de OPERA no cubre la cuenca de esta secuencia.')
        for start, selected in periods:
            dss._check(cancel)
            rates = []
            for offset in (15, 30):
                scene = lookup.get(start + offset * _MINUTE)
                if scene is None:
                    rates.append(np.full(first_rate.shape, np.nan, dtype=np.float32))
                elif scene == first:
                    rates.append(first_rate)
                else:
                    with opera.open_native('opera_rate', scene, cancel) as native:
                        geometry = (native.GetGeoTransform(), native.GetProjection(), native.RasterXSize, native.RasterYSize)
                        if geometry != signature:
                            raise ValueError('Las tomas de OPERA no comparten la misma malla nativa.')
                        rates.append(_rate(native, window, options.opera_undetect_zero))
            weights = np.stack([_ppi(root, row, source, grid, options) for row in selected])
            values, qa = fuse_window(weights, rates, scale, options)
            reports.append(dict(fin_utc=(start + _WINDOW*_MINUTE).strftime('%Y-%m-%dT%H:%MZ'),
                                faltan_imagenes_aemet=sum(row is None or dss.raster_path(root, row) is None for row in selected),
                                faltan_imagenes_opera=sum(start + n*_MINUTE not in lookup for n in (15, 30)),
                                **qa))
            for j, data in enumerate(values, 1):
                day = (start + j * options.minutes * _MINUTE).strftime('%Y-%m-%dT%H:%MZ')
                idx = len(entries) + 1
                raster, image = f'{idx:03d}.tif', f'{idx:03d}.png'
                output._write(stage / raster, grid, data, dict(PRODUCT_ID=product, DATE_UTC=day,
                              VARIABLE=f'Lluvia en mm · {options.minutes} min', SOURCE=_CREDIT))
                preview = output._preview(data, output.palette('opera_acrr'))
                if not preview.scaled(1200, 900, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(stage / image)):
                    raise OSError('No se pudo guardar la vista de la lluvia combinada.')
                good = mask & np.isfinite(data)
                mean = float(data[good].mean(dtype=np.float64)) if good.any() else None
                entries.append(dict(day=day, image=image, raster=raster, mean=mean, low=None, high=None,
                                    coverage=100 * int(good.sum()) / int(mask.sum()), unit='mm',
                                    error='' if good.any() else 'Bloque sin datos cuantificables en la cuenca.'))
                progress(100. * idx / total)
        if all(row['mean'] is None for row in entries):
            raise ValueError('La combinación no produjo lluvia cuantificable. Amplía el buffer de AEMET o revisa los bloques.')
        diagnostic = dict(intervalo_min=options.minutes, malla_m=options.metres, tomas_fuera_de_bloque=skipped,
                          estimacion_sin_patron='uniforme' if options.fallback else 'sin datos',
                          sin_deteccion_opera_cero=options.opera_undetect_zero, coeficientes_zr=[options.zr_a, options.zr_b],
                          cuenca_menor_que_malla=coarse, bloques=reports)
        (stage / 'Control_combinacion.json').write_text(json.dumps(diagnostic, indent=2), encoding='utf-8')
        satellite_sequence.write_manifest(stage, dict(version=1, product=f'{_LABEL} · {options.minutes} min',
            product_id=product, credit=_CREDIT, cadence=f'{options.minutes} min',
            area_km2=manifest['area_km2'], basin=basin_wkb.hex(), grid=grid, frames=entries, fusion=diagnostic))
        dss._check(cancel)
        stage.rename(target)
    return target / 'secuencia.json'
