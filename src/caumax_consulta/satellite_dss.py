"""Prepare and verify distributed precipitation intervals for HEC-HMS."""
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import re

import numpy as np
from osgeo import gdal, ogr, osr

from .satellite_output import _mask
from .satellite_palettes import RADAR_PPI, RADAR_RAIN

HMS_STEPS = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60, 120, 180, 240, 360, 720, 1440)

PRODUCTS = {
    'radar_fusion_10m': (10, 'depth'), 'radar_fusion_15m': (15, 'depth'),
    'opera_rate': (15, 'rate'), 'opera_acrr': (60, 'depth'),
    'h40b': (10, 'rate'),
    'euradclim_1h': (60, 'depth'), 'euradclim_24h': (1440, 'depth'),
    'aemet_rn1': (60, 'class'), 'aemet_rnn': (360, 'class'),
    'aemet_ppi': (10, 'reflectivity'),
}
_MONTHS = 'JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split()
_NODATA = -9999.


@dataclass(frozen=True)
class Options:
    basin: str
    event: str
    grid: str = 'native'
    size: int = 0
    multiplier: int = 1
    rate_after: bool = False
    missing: str = 'strict'
    classes: str = 'lower'
    reference: str = ''
    zr_a: float = 200.
    zr_b: float = 1.6
    include_buffer: bool = True
    control_minutes: int = 0


def _check(cancel):
    if cancel():
        raise InterruptedError()


def _utc(text):
    return datetime.strptime(text, '%Y-%m-%dT%H:%MZ')


def raster_path(root, row):
    key = row.get('raster')
    if not key:
        return None
    root = Path(root).resolve()
    path = (root / key).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('La secuencia contiene una ruta de ráster no válida.')
    return path if path.is_file() else None


def _open(path):
    ds = gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    if ds is None:
        raise ValueError('No se puede abrir el GeoTIFF de la secuencia.')
    return ds


def product_for(root, frames):
    for row in frames:
        path = raster_path(root, row)
        if path is not None:
            ds = _open(path)
            return ds.GetMetadataItem('PRODUCT_ID') or ''
    return ''


def plan(frames, product, multiplier=1, rate_after=False):
    """Select non-overlapping windows and preserve expected missing intervals."""
    if not frames or type(multiplier) is not int or multiplier < 1:
        raise ValueError('Selecciona el tramo y un intervalo válido.')
    minutes, kind = PRODUCTS[product]
    delta = timedelta(minutes=minutes)
    items = {_utc(row['day']): row for row in frames}
    first, last = min(items), max(items)
    last_position = (last - first) // delta
    if last_position >= 8192:
        raise ValueError('El tramo abarca demasiados intervalos sin observaciones. Exporta episodios separados.')
    scheduled = [first + i * delta for i in range(last_position + 1)]
    ignored = len(items.keys() - set(scheduled))
    if kind in ('rate', 'reflectivity') and ignored:
        raise ValueError('Las horas de intensidad no corresponden al intervalo del producto.')
    if len(scheduled) % multiplier:
        raise ValueError('El tramo termina con un intervalo de salida incompleto. Ajusta el tramo o el paso.')
    after = rate_after and kind in ('rate', 'reflectivity')
    start = first if after else first - delta
    groups = []
    for pos in range(0, len(scheduled), multiplier):
        times = scheduled[pos:pos + multiplier]
        groups.append((start + pos * delta, start + (pos + multiplier) * delta,
                       [(instant, items.get(instant)) for instant in times]))
    return groups, ignored


def _pathname_date(stamp, end=False):
    if end and stamp.hour == stamp.minute == 0:
        stamp -= timedelta(days=1)
        time = '2400'
    else:
        time = f'{stamp.hour:02d}{stamp.minute:02d}'
    return f'{stamp.day:02d}{_MONTHS[stamp.month - 1]}{stamp.year:04d}:{time}'


def name_part(s):
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9._-]{0,47}', s):
        raise ValueError('Usa de 1 a 48 caracteres en cuenca y evento. Se admiten A–Z, 0–9, punto, guion y guion bajo.')
    return s


def _geometry(box, gt):
    x, dx, _, y, _, dy = gt
    width, height = box
    return x, y + height * dy, x + width * dx, y


def _crs(wkt):
    spatial = osr.SpatialReference()
    if not wkt or spatial.ImportFromWkt(wkt):
        raise ValueError('La malla de lluvia no tiene un sistema de referencia válido.')
    spatial.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return spatial


def _grid(ds, options, basin_wkb):
    source = _crs(ds.GetProjection())
    gt = ds.GetGeoTransform(can_return_null=True)
    if gt is None or not all(math.isfinite(x) for x in gt) or gt[1] <= 0 or gt[5] != -gt[1] or gt[2] or gt[4]:
        raise ValueError('La malla de Satélite debe estar orientada al norte y tener celdas cuadradas.')
    span = (ds.RasterXSize, ds.RasterYSize)
    grid = dict(width=span[0], height=span[1], gt=gt, wkt=ds.GetProjection())
    if options.grid == 'reference':
        ref = _open(options.reference)
        target = _crs(ref.GetProjection())
        origin = ref.GetGeoTransform()
        x0, dx, rx, y0, ry, dy = origin
        if (dx <= 0 or dy != -dx or rx or ry):
            raise ValueError('El GeoTIFF de referencia debe tener celdas cuadradas y estar orientado al norte.')
        if not target.IsProjected() or abs(target.GetLinearUnits() - 1) > 1e-8:
            raise ValueError('La malla de referencia debe usar una proyección en metros.')
    elif options.grid == 'shg':
        target = osr.SpatialReference()
        target.ImportFromEPSG(5070)
        target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        x0, y0 = 0., 0.
        dx = options.size or gt[1]
    elif options.grid == 'native':
        target = source
        x0, y0 = gt[0], gt[3]
        dx = options.size or gt[1]
    else:
        raise ValueError('Malla de exportación desconocida.')
    if not target.IsProjected() or abs(target.GetLinearUnits() - 1) > 1e-8 or not math.isfinite(dx) or dx <= 0:
        raise ValueError('La malla DSS debe usar celdas de tamaño positivo en metros.')
    if options.grid == 'native' and dx == gt[1]:
        out = grid
    else:
        west, south, east, north = _geometry(span, gt)
        if not source.IsSame(target):
            transform = osr.CoordinateTransformation(source, target)
            west, south, east, north = transform.TransformBounds(west, south, east, north, 21)
        lx = x0 + math.floor((west - x0) / dx + 1e-9) * dx
        ly = y0 + math.floor((south - y0) / dx + 1e-9) * dx
        cols = math.ceil((east - lx) / dx - 1e-9)
        rows = math.ceil((north - ly) / dx - 1e-9)
        if not 0 < cols * rows <= 12_000_000 or max(cols, rows) > 8192:
            raise ValueError('La malla DSS es demasiado grande. Aumenta el tamaño de celda.')
        out = dict(width=cols, height=rows, gt=(lx, dx, 0., ly + rows * dx, 0., -dx),
                   wkt=target.ExportToWkt())
    basin = ogr.CreateGeometryFromWkb(basin_wkb)
    if basin is None or basin.IsEmpty():
        raise ValueError('La colección no contiene una divisoria válida.')
    if not source.IsSame(target) and basin.Transform(osr.CoordinateTransformation(source, target)) != 0:
        raise ValueError('No se pudo transformar la divisoria a la malla DSS.')
    mask, coarse = _mask(bytes(basin.ExportToWkb()), out)
    if not mask.any():
        raise ValueError('El recorte no cubre la cuenca en la malla DSS.')
    return grid, out, mask, coarse


def _values(ds, kind, minutes, options):
    if kind in ('rate', 'depth'):
        if ds.RasterCount != 1:
            raise ValueError('El producto de lluvia numérico debe tener una sola banda.')
        band = ds.GetRasterBand(1)
        raw = band.ReadAsArray().astype(np.float32)
        raw[(raw == band.GetNoDataValue()) | ~np.isfinite(raw) | (raw < 0)] = np.nan
        if kind == 'rate':
            raw *= minutes / 60.
        return raw
    if ds.RasterCount != 4:
        raise ValueError('El mapa regional de AEMET debe contener las cuatro bandas RGBA.')
    rgba = ds.ReadAsArray()
    code = (rgba[0].astype(np.uint32) << 16) | (rgba[1].astype(np.uint32) << 8) | rgba[2]
    result = np.full(code.shape, np.nan, dtype=np.float32)
    scale = RADAR_PPI if kind == 'reflectivity' else RADAR_RAIN
    for i, (low, color) in enumerate(scale):
        high = scale[i + 1][0] if i + 1 < len(scale) else low
        value = (low + high) / 2 if options.classes == 'midpoint' else low
        if kind == 'reflectivity':
            value = (10. ** (value / 10.) / options.zr_a) ** (1. / options.zr_b) * minutes / 60.
        result[(code == int(color, 16)) & (rgba[3] == 255)] = value
    return result


def _align(values, source, target):
    if source == target:
        return values
    mem = gdal.GetDriverByName('MEM')

    def raster(grid):
        ds = mem.Create('', grid['width'], grid['height'], 1, gdal.GDT_Float32)
        ds.SetProjection(grid['wkt'])
        ds.SetGeoTransform(grid['gt'])
        return ds

    src, dst = raster(source), raster(target)
    # A separate validity warp keeps a partially missing source footprint
    # from being renormalized into a complete target observation.
    sb, db = src.GetRasterBand(1), dst.GetRasterBand(1)
    valid = np.isfinite(values)
    sb.WriteArray(valid.astype(np.float32))
    db.Fill(0)
    if gdal.ReprojectImage(src, dst, source['wkt'], target['wkt'], gdal.GRA_Average):
        raise ValueError('No se pudo transferir la cobertura a la malla DSS.')
    covered = db.ReadAsArray() >= .99999
    sb.WriteArray(np.where(valid, values, 0.).astype(np.float32))
    db.Fill(0)
    if gdal.ReprojectImage(src, dst, source['wkt'], target['wkt'], gdal.GRA_Average):
        raise ValueError('No se pudo transferir la lámina a la malla DSS.')
    output = db.ReadAsArray()
    output[~covered] = np.nan
    return output


def _load(root, row, instant, product, minutes, kind, source, options):
    path = raster_path(root, row) if row is not None else None
    if path is None:
        return None
    ds = _open(path)
    if (ds.GetMetadataItem('PRODUCT_ID') != product or
            ds.GetMetadataItem('DATE_UTC') != instant.strftime('%Y-%m-%dT%H:%MZ')):
        raise ValueError('El producto o la hora UTC de un GeoTIFF no coincide con la colección.')
    if ((ds.RasterXSize, ds.RasterYSize) != (source['width'], source['height']) or
            ds.GetGeoTransform() != source['gt'] or not _crs(ds.GetProjection()).IsSame(_crs(source['wkt']))):
        raise ValueError('Los GeoTIFF de la secuencia deben corresponder a una única malla.')
    return _values(ds, kind, minutes, options)


def prepare(root, manifest, frames, options, directory, cancel, progress):
    product = product_for(root, frames)
    if product not in PRODUCTS:
        raise ValueError('Selecciona una secuencia de precipitación compatible con HEC-DSS.')
    minutes, kind = PRODUCTS[product]
    if options.missing not in ('strict', 'keep', 'zero') or options.classes not in ('lower', 'midpoint'):
        raise ValueError('Configuración de valores ausentes o clases no válida.')
    if kind == 'reflectivity' and (not math.isfinite(options.zr_a) or not math.isfinite(options.zr_b) or
                                    options.zr_a <= 0 or options.zr_b <= 0):
        raise ValueError('Introduce coeficientes positivos para la relación Z–R.')
    basin, event = name_part(options.basin), name_part(options.event)
    basin_wkb = bytes.fromhex(manifest.get('basin', ''))
    if not basin_wkb:
        raise ValueError('Falta la divisoria en la secuencia. Vuelve a prepararla desde Satélite.')
    path = next(p for row in frames if (p := raster_path(root, row)) is not None)
    source, target, basin_mask, coarse = _grid(_open(path), options, basin_wkb)
    # Version 1 archives written by HidroCAUMAX include the frozen source grid.
    frozen = manifest.get('grid', {})
    if not frozen or tuple(frozen['gt']) != source['gt'] or not _crs(frozen['wkt']).IsSame(_crs(source['wkt'])):
        raise ValueError('La divisoria guardada y la malla de los rásteres no coinciden.')
    groups, ignored = plan(frames, product, options.multiplier, options.rate_after)
    step = minutes * options.multiplier
    control = options.control_minutes or step
    if control not in HMS_STEPS or step % control:
        raise ValueError('El paso de Control Specifications debe dividir el intervalo de lluvia.')
    reference = _crs(target['wkt'])
    shg = osr.SpatialReference()
    shg.ImportFromEPSG(5070)
    aligned = all(abs(v / target['gt'][1] - round(v / target['gt'][1])) < 1e-7
                  for v in (target['gt'][0], target['gt'][3]))
    is_shg = bool(reference.IsSame(shg) and aligned)
    identifier = reference.GetAuthorityCode(None)
    a = 'SHG' if is_shg else ('EPSG' + identifier if identifier and identifier.isdigit() else 'MALLA-METRICA')
    projection = reference.ExportToWkt(['FORMAT=WKT1_ESRI'])
    family = f'/{a}/{basin}/PRECIPITATION///{event}/'
    rows = []
    missing_times = []
    size = int(basin_mask.sum())
    any_real = False
    for i, (start, end, samples) in enumerate(groups, 1):
        _check(cancel)
        shape = (target['height'], target['width'])
        total = np.zeros(shape, dtype=np.float32)
        complete = np.ones(shape, dtype=bool)
        some = np.zeros(shape, dtype=bool)
        for instant, row in samples:
            values = _load(root, row, instant, product, minutes, kind, source, options)
            if values is None:
                missing_times.append(instant.isoformat(timespec='minutes') + 'Z')
                complete.fill(False)
                continue
            values = _align(values, source, target)
            valid = np.isfinite(values)
            some |= valid
            complete &= valid
            total += np.where(valid, values, 0.)
        misses = int(np.count_nonzero(basin_mask & ~complete))
        if misses and options.missing == 'strict':
            raise ValueError(f'El intervalo que termina el {end:%d/%m/%Y %H:%M} UTC tiene '
                             f'{misses} de {size} celdas de cuenca sin cobertura completa. '
                             'Revisa los archivos o cambia el tratamiento de los datos ausentes.')
        any_real |= bool(np.any(some & basin_mask))
        valid = (complete | basin_mask) if options.missing == 'zero' else complete
        if not options.include_buffer:
            valid &= basin_mask
        mean = float(total[valid & basin_mask].mean(dtype=np.float64)) if np.any(valid & basin_mask) else None
        total[~valid] = np.nan
        filename = f'{i:04d}.npy'
        np.save(Path(directory) / filename, total, allow_pickle=False)
        start_dss, end_dss = _pathname_date(start), _pathname_date(end, True)
        pathname = f'/{a}/{basin}/PRECIPITATION/{start_dss}/{end_dss}/{event}/'
        rows.append(dict(file=filename, pathname=pathname, start=start.isoformat(timespec='minutes') + 'Z',
                         end=end.isoformat(timespec='minutes') + 'Z', start_dss=start_dss, end_dss=end_dss,
                         coverage=(size - misses) * 100 / size, filled_cells=misses if options.missing == 'zero' else 0,
                         mean=mean))
        progress(65. * i / len(groups))
    if not any_real:
        raise ValueError('No hay precipitación cuantificable dentro de la cuenca en el tramo elegido.')
    request = dict(shape=[target['height'], target['width']], gt=list(target['gt']), wkt=projection,
                   epsg=identifier or '', shg=is_shg, rows=rows, product=product, pathname=family,
                   minutes=step, control_minutes=control, missing=options.missing,
                   missing_times=missing_times, ignored=ignored, coarse=coarse,
                   method=kind, rate_after=options.rate_after, classes=options.classes,
                   zr_a=options.zr_a, zr_b=options.zr_b, include_buffer=options.include_buffer)
    if product.startswith('radar_fusion_'):
        request['fusion'] = manifest.get('fusion', {})
    return request
