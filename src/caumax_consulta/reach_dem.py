"""Prepare the native 5 m terrain only after choosing the downstream reach."""
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from . import dem_provider
from .local_mdt2 import prepare_local_mdt2


_STEP = 5.


def _reach_bounds(path, margin):
    """Include every bend and both banks, then align outwards to the MDT05 grid."""
    try:
        xy = [(float(x), float(y)) for x, y in path]
        margin = float(margin)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('Revise las coordenadas del cauce y el margen de las secciones.') from error
    if (len(xy) < 2 or all(point == xy[0] for point in xy)
            or not all(math.isfinite(x) and math.isfinite(y) for x, y in xy)):
        raise ValueError('Seleccione un tramo de cauce de longitud positiva en EPSG:25830.')
    if not math.isfinite(margin) or margin <= 0:
        raise ValueError('El margen del recorte debe ser positivo y finito.')
    xs, ys = zip(*xy)
    envelope = (min(xs)-margin, min(ys)-margin, max(xs)+margin, max(ys)+margin)
    bounds, _, _ = dem_provider._aligned_grid(dem_provider._bounds(envelope), _STEP)
    return bounds


def prepare_dem(path, margin, output_path, source=None, cancelled=lambda:False, progress=lambda _:None):
    """Crop a selected centreline in EPSG:25830 with a lateral margin in metres.

    Both providers validate every output cell, including the margin needed by
    the transverse sections. No coarser terrain is accepted or upsampled.
    Local sources may be a single GeoTIFF or adjacent sheets.
    """
    dem_provider._check(cancelled)
    bounds = _reach_bounds(path, margin)
    target = dem_provider._epsg(25830).ExportToWkt()
    destination = Path(output_path).expanduser().absolute()
    if destination.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('El destino del MDT del tramo debe ser un GeoTIFF.')
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f'Ya existe el MDT de destino: {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    progress(0)
    with TemporaryDirectory(prefix='.tramo_', dir=destination.parent) as folder:
        staged = Path(folder) / 'mdt05.tif'
        if source:
            prepare_local_mdt2(source, bounds, target, staged, cancelled=cancelled,
                               progress=lambda value: progress(.99*value), step=_STEP)
        else:
            options = dem_provider.discover_resolutions(
                bounds, target, cancelled=cancelled, progress=lambda value: progress(.10*value),
                resolutions=(_STEP,))
            dem_provider._check(cancelled)
            native = next((opt for opt in options if opt.resolution_m == _STEP), None)
            if native is None or not native.available:
                reason = native.status if native is not None else 'Sin colección de 5 m.'
                raise ValueError('No se pudo obtener el MDT de 5 m del IGN para este tramo. '
                                 + reason + ' Seleccione un GeoTIFF local de 5 m.')
            dem_provider.download_dem(native, bounds, target, staged, cancelled=cancelled,
                                      progress=lambda value: progress(10+.89*value))
        dem_provider._check(cancelled)
        # Atomic publication without replacing files created during a download.
        if os.name == 'nt':
            os.rename(staged, destination)
        else:
            os.link(staged, destination)
    progress(100)
    return destination
