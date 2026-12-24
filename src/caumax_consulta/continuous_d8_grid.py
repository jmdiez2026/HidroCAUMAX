"""Trace an outlet's complete upstream graph with bounded GDAL reads."""

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
import math
from numbers import Integral
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal

from .basin import DIRECTIONS, _check_cancel, _geotransform, _open_raster, _read, _spatial_reference
from .dem_hydrology import MAX_RASTER_CELLS
from .grid import Cell, cell_at_point
from .outlet_errors import IncompleteD8Coverage


NODATA = 255
_UNKNOWN = 254
_CODES = frozenset((0, *(code for _, _, code in DIRECTIONS)))
_ENCODINGS = {
    'esri': {code: code for code in _CODES},
    'taudem': dict(enumerate((0, 1, 128, 64, 32, 16, 8, 4, 2))),
}
_TILE_CACHE_BYTES = 32 * 1024**2
_NATIVE_STEPS = (5., 25.)


@dataclass(frozen=True)
class D8Basin:
    mask: np.ndarray
    directions: np.ndarray
    window: tuple
    transform: tuple
    crs_wkt: str
    outlet: Cell
    cell_count: int
    adjacent_nodata: bool


def _encoding(encoding):
    if isinstance(encoding, str):
        encoding = _ENCODINGS.get(encoding.lower())
    if (not isinstance(encoding, Mapping) or not encoding
            or any(not isinstance(key, Integral) or code not in _CODES
                   for key, code in encoding.items())):
        raise ValueError('La codificación de direcciones D8 no está reconocida.')
    return dict(encoding)


class _Tiles:
    """Keep a bounded LRU of direction data. Visited blocks are stored separately."""

    def __init__(self, band, encoding, cancelled):
        self.band = band
        self.encoding = encoding
        self.cancelled = cancelled
        self.rows, self.cols = band.YSize, band.XSize
        width, height = band.GetBlockSize()
        # Cap striped and unusual native blocks. Normal COG tiles stay aligned
        # to their physical blocks to avoid re-fetching neighbouring ranges.
        self.width = min(512, width)
        self.height = 256 if height == 1 else min(512, height)
        self.capacity = max(9, _TILE_CACHE_BYTES // (self.width * self.height))
        self.cached = OrderedDict()
        self.nodata = band.GetNoDataValue()
        flags = band.GetMaskFlags()
        self.mask_band = None if flags in (gdal.GMF_ALL_VALID, gdal.GMF_NODATA) else band.GetMaskBand()

    def window(self, key):
        row, col = key
        x, y = col * self.width, row * self.height
        return x, y, min(self.width, self.cols - x), min(self.height, self.rows - y)

    def get(self, key):
        if key in self.cached:
            self.cached.move_to_end(key)
            return self.cached[key]
        _check_cancel(self.cancelled)
        window = self.window(key)
        data = _read(self.band, *window)
        valid = np.isfinite(data)
        if self.nodata is not None:
            valid &= data != self.nodata
        if self.mask_band is not None:
            valid &= _read(self.mask_band, *window) != 0
        codes = np.full(data.shape, NODATA, dtype=np.uint8)
        codes[valid] = _UNKNOWN
        for native, esri in self.encoding.items():
            codes[valid & (data == native)] = esri
        self.cached[key] = codes
        if len(self.cached) > self.capacity:
            self.cached.popitem(last=False)
        return codes


def trace_basin(source, x, y, cancelled=lambda: False, progress=lambda count: None, *,
                encoding='esri', halo=1, max_window_cells=MAX_RASTER_CELLS,
                reject_adjacent_nodata=True, expected_step=None):
    """Return the contributing cells on a native projected 5 or 25 m grid.

    ``source`` is a GDAL raster reader, including a VRT or /vsicurl/ path,
    or a reader exposing the same raster and band interfaces. The exact
    containing cell is the outlet. ``encoding`` names a supported convention
    or maps the source values explicitly to Esri D8 codes and zero for sinks.
    Cropped directions use Esri codes, zero at the outlet and 255 outside the
    basin. The returned transform covers the crop including its margin.
    ``expected_step`` can enforce one of the two supported native cell sizes.
    Directions and outlet coordinates stay on the input grid at either scale.

    The outer boundary cannot certify a basin. A neighbour with NoData may
    hide inflow and is rejected unless the caller knows the source convention
    treats it solely as exterior. NoData on the outlet is always rejected.
    ``progress`` reports contributing cells processed, without a prior total.
    """
    _check_cancel(cancelled)
    if (isinstance(halo, bool) or not isinstance(halo, Integral) or halo < 1
            or isinstance(max_window_cells, bool) or not isinstance(max_window_cells, Integral)
            or max_window_cells < 1):
        raise ValueError('El margen y el límite de celdas deben ser enteros positivos.')
    ds = source if callable(getattr(source, 'GetRasterBand', None)) else _open_raster(source, 'direcciones D8')
    if ds.RasterCount < 1 or ds.RasterXSize < 1 or ds.RasterYSize < 1:
        raise ValueError('El ráster de direcciones D8 está vacío.')
    transform = _geotransform(ds, 'direcciones D8')
    crs = _spatial_reference(ds, 'direcciones D8')
    if expected_step is not None and expected_step not in _NATIVE_STEPS:
        raise ValueError('La resolución solicitada para la red D8 debe ser 5 m o 25 m.')
    steps = _NATIVE_STEPS if expected_step is None else (expected_step,)
    if not any(all(math.isclose(size, step, abs_tol=1e-6, rel_tol=0.)
                   for size in (transform[1], -transform[5])) for step in steps):
        detail = '5 × 5 m o 25 × 25 m' if expected_step is None else f'{expected_step:g} × {expected_step:g} m'
        raise ValueError(f'La red D8 continua debe tener celdas nativas de {detail}.')
    tiles = _Tiles(ds.GetRasterBand(1), _encoding(encoding), cancelled)
    rows, cols = tiles.rows, tiles.cols
    outlet = cell_at_point(x, y, transform[0], transform[3] + rows * transform[5],
                           transform[0] + cols * transform[1], transform[3], cols, rows)
    tile_width, tile_height = tiles.width, tiles.height
    origin_row, local_row = divmod(outlet.row, tile_height)
    origin_col, local_col = divmod(outlet.col, tile_width)
    origin = origin_row, origin_col
    origin_values = tiles.get(origin)
    code = int(origin_values[local_row, local_col])
    if code == NODATA:
        raise ValueError('La celda de cierre no tiene dirección D8 (NoData).')
    if code == _UNKNOWN:
        raise ValueError('La celda de cierre tiene una dirección D8 desconocida.')
    marked = {origin: np.zeros(origin_values.shape, dtype=np.uint8)}
    marked[origin][local_row, local_col] = 1
    pending = [outlet.row * cols + outlet.col]
    count = 0
    left = right = outlet.col
    top = bottom = outlet.row
    adjacent_nodata = False
    last_key = None
    progress(0)

    while pending:
        row, col = divmod(pending.pop(), cols)
        if row in (0, rows - 1) or col in (0, cols - 1):
            raise IncompleteD8Coverage('La cuenca toca el límite de la red D8. Su área vertiente podría estar incompleta.',
                                       transform[0]+(col+.5)*transform[1], transform[3]+(row+.5)*transform[5])
        if not (left <= col <= right and top <= row <= bottom):
            left, right = min(col, left), max(col, right)
            top, bottom = min(row, top), max(row, bottom)
            if (right-left+1+2*halo) * (bottom-top+1+2*halo) > max_window_cells:
                raise ValueError(f'La ventana de la cuenca supera el límite de {max_window_cells:,} celdas.')
        count += 1
        if count % 8192 == 0:
            progress(count)
            _check_cancel(cancelled)

        tile_row, pos_row = divmod(row, tile_height)
        tile_col, pos_col = divmod(col, tile_width)
        key = tile_row, tile_col
        if key != last_key:
            values = memoryview(tiles.get(key))
            states = memoryview(marked[key])
            last_key = key
        height, width = values.shape
        for dx, dy, expected in DIRECTIONS:
            yy, xx = pos_row + dy, pos_col + dx
            if 0 <= yy < height and 0 <= xx < width:
                candidate = values[yy, xx]
                neighbour_states = states
            else:
                nr, yy = divmod(row + dy, tile_height)
                nc, xx = divmod(col + dx, tile_width)
                neighbour = nr, nc
                neighbour_values = tiles.get(neighbour)
                candidate = int(neighbour_values[yy, xx])
                if candidate == expected:
                    if neighbour not in marked:
                        marked[neighbour] = np.zeros(neighbour_values.shape, dtype=np.uint8)
                    neighbour_states = memoryview(marked[neighbour])
            if candidate != expected:
                if candidate == _UNKNOWN:
                    raise ValueError('Hay una dirección D8 desconocida junto a la cuenca.')
                if candidate == NODATA:
                    adjacent_nodata = True
                    if reject_adjacent_nodata:
                        raise IncompleteD8Coverage('La red D8 tiene celdas sin cobertura junto a la cuenca. '
                                                   'No se puede confirmar su área vertiente.',
                                                   transform[0]+(col+dx+.5)*transform[1],
                                                   transform[3]+(row+dy+.5)*transform[5])
                continue
            if neighbour_states[yy, xx]:
                raise ValueError('La red D8 contiene un ciclo en la cuenca.')
            neighbour_states[yy, xx] = 1
            pending.append((row + dy) * cols + col + dx)

    _check_cancel(cancelled)
    left, top = max(0, left-halo), max(0, top-halo)
    right, bottom = min(cols, right+halo+1), min(rows, bottom+halo+1)
    ncols, nrows = right-left, bottom-top
    if ncols * nrows > max_window_cells:
        raise ValueError(f'La ventana de la cuenca supera el límite de {max_window_cells:,} celdas.')
    crop = np.zeros((nrows, ncols), dtype=np.uint8)
    directions = np.full(crop.shape, NODATA, dtype=np.uint8)
    for key, visited in marked.items():
        _check_cancel(cancelled)
        x0, y0, width, height = tiles.window(key)
        x1, y1, x2, y2 = max(x0, left), max(y0, top), min(x0+width, right), min(y0+height, bottom)
        target = np.s_[y1-top:y2-top, x1-left:x2-left]
        block = np.s_[y1-y0:y2-y0, x1-x0:x2-x0]
        cells = visited[block]
        crop[target] = cells
        np.copyto(directions[target], tiles.get(key)[block], where=cells != 0)
    directions[outlet.row-top, outlet.col-left] = 0
    cropped_transform = (transform[0] + left * transform[1], transform[1], 0.,
                         transform[3] + top * transform[5], 0., transform[5])
    progress(count)
    _check_cancel(cancelled)
    return D8Basin(crop, directions, (left, top, ncols, nrows), cropped_transform,
                   crs.ExportToWkt(), outlet, count, adjacent_nodata)


def write_directions(path, basin, cancelled=lambda: False, *, metadata=None):
    """Save the traced D8 crop atomically, on the same grid as the DEM to come."""
    _check_cancel(cancelled)
    path = Path(path)
    rows, cols = basin.directions.shape
    with TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / path.name
        raster = gdal.GetDriverByName('GTiff').Create(
            str(staged), cols, rows, 1, gdal.GDT_Byte,
            options=['TILED=YES', 'COMPRESS=DEFLATE', 'BIGTIFF=IF_SAFER'])
        if raster is None:
            raise ValueError('No se pudo crear el recorte de direcciones D8.')
        band = None
        try:
            raster.SetGeoTransform(basin.transform)
            raster.SetProjection(basin.crs_wkt)
            if metadata:
                raster.SetMetadata(metadata)
            raster.SetMetadataItem('D8_CONVENTION', 'ESRI E1 SE2 S4 SW8 W16 NW32 N64 NE128')
            band = raster.GetRasterBand(1)
            band.SetNoDataValue(NODATA)
            for row in range(0, rows, 256):
                _check_cancel(cancelled)
                if band.WriteArray(basin.directions[row:row+256], 0, row) != gdal.CE_None:
                    raise ValueError('No se pudo escribir el recorte de direcciones D8.')
            if raster.FlushCache() not in (None, gdal.CE_None):
                raise ValueError('No se pudo guardar el recorte de direcciones D8.')
        finally:
            band = raster = None
        _check_cancel(cancelled)
        staged.replace(path)
    return path
