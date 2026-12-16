"""Prepare an independent native MDT05 for the offline viewer, outside QGIS UI."""
import math
from pathlib import Path
import shutil
import tempfile

import numpy as np
from osgeo import gdal

from . import dem_provider as provider

_STEP = 5
_MARGIN = 500
_MAX_SIDE = 8192
_MAX_CELLS = 20_000_000


def _window(bounds, west=0., north=0., size=None):
    """Integer window aligned to the source pixel edges, keeping the whole basin."""
    xmin, ymin, xmax, ymax = bounds
    x, y = math.floor((xmin - west) / _STEP), math.floor((north - ymax) / _STEP)
    right, bottom = math.ceil((xmax - west) / _STEP), math.ceil((north - ymin) / _STEP)
    width, height = right - x, bottom - y
    pad = _MARGIN // _STEP
    if size is not None:
        pad = min(pad, x, y, size[0] - right, size[1] - bottom)
        if pad < 0:
            return None
    while pad >= 0:
        cols, rows = width + 2 * pad, height + 2 * pad
        if max(cols, rows) <= _MAX_SIDE and cols * rows <= _MAX_CELLS:
            return (x - pad, y - pad, cols, rows), pad
        pad -= 1
    raise ValueError('La cuenca a 5 × 5 m supera el límite de la Vista 3D '
                     '(8192 píxeles por lado o 20 millones de celdas). Selecciona un tamaño de celda superior a 5 × 5 m o una cuenca menor.')


def _paths(analysis, query, candidates, cache_dir):
    """Prefer the current and portable project grids. Only reuse official caches across projects."""
    current = getattr(query, 'dem_path', query if isinstance(query, (str, Path)) else None)
    if isinstance(query, dict):
        current = query.get('dem_path')
    for item in (current, getattr(analysis, 'dem_path', None), *candidates):
        if item:
            yield Path(str(item).split('|', 1)[0]), False
    if cache_dir:
        for path in Path(cache_dir).glob('MDT05_*.tif'):
            yield path, True
    variants = Path(tempfile.gettempdir()) / 'HidroCAUMAX' / 'dem_variants'
    for path in variants.glob('*/resolution_5/extent_*/mdt.tif'):
        yield path, True


def _copy_native(source, path, bounds, target, cache_only, cancelled):
    """Copy the original samples in strips. Never upsample, fill holes, or relabel another CRS."""
    try:
        ds = provider._open_raster(source)
    except (FileNotFoundError, PermissionError):
        return None  # Another consultation may have just released a temporary cache.
    gt = ds.GetGeoTransform()
    if gt[1:3] != (_STEP, 0.) or gt[4:] != (0., -_STEP):
        return None
    metadata = ds.GetMetadata()
    if float(metadata.get('MDT_NATIVE_RESOLUTION_M', _STEP)) != _STEP:
        return None
    info = provider._COLLECTION.fullmatch(metadata.get('MDT_COLLECTION', ''))
    official = (metadata.get('MDT_PROVIDER') == provider.PROVIDER and info is not None
                and float(info.group(2)) == _STEP)
    if cache_only and not official:
        return None
    crs = provider._reference(ds.GetProjection(), metric=True)
    if not crs.IsSame(target) and not crs.IsSame(provider._epsg(3042)):
        return None
    selection = _window(bounds, gt[0], gt[3], (ds.RasterXSize, ds.RasterYSize))
    if not selection:
        return None
    (x, y, width, height), pad = selection
    band = ds.GetRasterBand(1)
    if band.GetUnitType().lower() not in ('', 'm', 'metre', 'meter', 'meters', 'metres', 'metros'):
        return None
    mask = None if band.GetMaskFlags() & gdal.GMF_ALL_VALID else band.GetMaskBand()
    scale = band.GetScale()
    if scale is None:
        scale = 1.
    offset = band.GetOffset() or 0.
    if not math.isfinite(offset) or not math.isfinite(scale) or scale <= 0 or gdal.DataTypeIsComplex(band.DataType):
        return None
    keep_float32 = band.DataType == gdal.GDT_Float32 and scale == 1 and not offset
    dtype = gdal.GDT_Float32 if keep_float32 else gdal.GDT_Float64
    # A missing pixel in the optional margin need not spoil an otherwise complete basin.
    for trim in ((0, pad) if pad else (0,)):
        col, row, cols, rows = x + trim, y + trim, width - 2*trim, height - 2*trim
        result = gdal.GetDriverByName('GTiff').Create(str(path), cols, rows, 1, dtype,
            options=['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=3'])
        if result is None:
            raise OSError('No se pudo crear el MDT de la Vista 3D.')
        out = result.GetRasterBand(1)
        try:
            result.SetProjection(target.ExportToWkt())
            result.SetGeoTransform((gt[0] + col*_STEP, _STEP, 0., gt[3] - row*_STEP, 0., -_STEP))
            for key in ('MDT_PROVIDER', 'MDT_COLLECTION', 'MDT_SOURCE_URL'):
                if key in metadata:
                    result.SetMetadataItem(key, metadata[key])
            result.SetMetadataItem('MDT_NATIVE_RESOLUTION_M', str(_STEP))
            result.SetMetadataItem('MDT_VALID_PIXEL_FRACTION', '1')
            out.SetUnitType('m')
            for r in range(0, rows, 256):
                provider._check(cancelled)
                window = col, row + r, cols, min(256, rows-r)
                data = band.ReadAsArray(*window)
                if data is None or not provider._valid_values(data, band.GetNoDataValue()).all():
                    break
                if mask is not None:
                    valid = mask.ReadAsArray(*window)
                    if valid is None or not valid.all():
                        break
                if scale != 1. or offset:
                    data = data.astype(np.float64) * scale + offset
                    if not np.isfinite(data).all():
                        break
                if out.WriteArray(data, 0, r) != 0:
                    raise OSError('Error al escribir las cotas del MDT de la Vista 3D.')
            else:
                if result.FlushCache() not in (0, None):
                    raise OSError('No se pudo completar el MDT de la Vista 3D.')
                return official
        finally:
            out = result = None
    return None


def _save_cache(path, cache_dir):
    """Caches contain only verified IGN downloads. Never depend on a working network to reuse one."""
    folder = Path(cache_dir)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        ds = provider._open_raster(path)
        gt = ds.GetGeoTransform()
        name = f'MDT05_{gt[0]:.0f}_{gt[3]:.0f}_{ds.RasterXSize}_{ds.RasterYSize}.tif'
        ds = None
        with tempfile.TemporaryDirectory(dir=folder, prefix='.mdt05-') as tmp:
            copy = Path(tmp) / name
            shutil.copyfile(path, copy)
            copy.replace(folder / name)
    except OSError:
        pass  # The independent GeoTIFF is still usable.


def prepare_dem(destination, analysis, query, bounds, *, cancelled=lambda: False,
                progress=lambda n: None, candidates=(), cache_dir=None, online=True):
    """Return a real 5 m GeoTIFF covering EPSG:25830 bounds (xmin,ymin,xmax,ymax).

    Only frozen paths are needed. Neither the active analysis nor its DEM is modified.
    The optional 500 m context shrinks if a full basin is already available locally.
    """
    provider._check(cancelled)
    bounds = provider._bounds(bounds)
    (x, y, cols, rows), pad = _window(bounds)
    extent = (x*_STEP, -(y+rows)*_STEP, (x+cols)*_STEP, -y*_STEP)
    target = provider._epsg(25830)
    destination = Path(destination)
    if destination.suffix.lower() not in ('.tif', '.tiff') or destination.exists():
        raise ValueError('La Vista 3D necesita un nuevo archivo GeoTIFF para el MDT de 5 m.')
    destination.parent.mkdir(exist_ok=True, parents=True)
    progress(0)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.mdt05-') as folder:
        path = Path(folder) / 'mdt.tif'
        for source, cache_only in _paths(analysis, query, candidates, cache_dir):
            provider._check(cancelled)
            if not source.is_file() or source.is_symlink():
                continue
            try:
                official = _copy_native(source, path, bounds, target, cache_only, cancelled)
            except (ValueError, RuntimeError):
                continue  # Damaged cache or an unsupported local grid.
            if official is not None:
                if cache_dir and source.parent == Path(cache_dir):
                    official = False  # Already cached.
                break
        else:
            if not online:
                raise ConnectionError('Falta el MDT de 5 m para generar esta vista sin conexión.')
            wkt = target.ExportToWkt()
            try:
                options = provider.discover_resolutions(bounds, wkt, cancelled, lambda n: progress(.1*n))
            except ConnectionError as error:
                raise ConnectionError('No hay un MDT de 5 m completo en la caché. '
                                      'Conéctate para descargarlo del IGN. ' + str(error)) from error
            option = next((o for o in options if o.resolution_m == _STEP), None)
            if not option or not option.available:
                raise ValueError('Vista 3D necesita un MDT nativo de 5 m para toda la cuenca. '
                                 + (option.status if option else 'Consulta la cobertura del IGN.'))
            try:
                provider.download_dem(option, extent, wkt, path, cancelled, lambda n: progress(10+.85*n))
            except ValueError as error:
                if not pad or 'NoData' not in str(error):
                    raise
                provider.download_dem(option, bounds, wkt, path, cancelled, lambda n: progress(95+.03*n))
            official = True
        provider._check(cancelled)
        progress(99)
        if cache_dir and official:
            _save_cache(path, cache_dir)
        provider._check(cancelled)
        path.rename(destination)
    progress(100)
    return destination
