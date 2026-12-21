"""Independent, non-destructive editor for existing P0 and Pd basin crops."""
from copy import deepcopy
from dataclasses import dataclass, field, replace
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import tempfile

import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsTask

from .basin_hydrology import MAX_CANDIDATE_CELLS, basin_fingerprint, basin_raster_mean
from .po_clip import PO_KINDS, clipped_raster_sha256, crop_buffer_metres, inspect_clipped_raster


_POLYGON_TAG = 'HIDROCAUMAX_PO_POLYGON_HISTORY'
_MAX_POLYGON_JSON = 16 * 1024**2


def _polygon_grid(grid):
    """Bind the outlines to their pixel coordinates, irrespective of file relocation."""
    return dict(kind=grid.kind, basin=grid.fingerprint, shape=list(grid.raw.shape),
                transform=list(grid.transform), mask=sha256(np.packbits(grid.valid)).hexdigest())


def _polygon_metadata(grid):
    if grid.kind not in PO_KINDS:
        return None
    if not isinstance(grid.polygon_history, dict):
        raise ValueError('Historial de polígonos de P₀ no válido.')
    if not grid.polygon_history:
        return None
    try:
        data = dict(version=1, grid=_polygon_grid(grid), history=grid.polygon_history)
        text = json.dumps(data, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError('Historial de polígonos de P₀ no válido.') from error
    if len(text) > _MAX_POLYGON_JSON:
        raise ValueError('El historial de polígonos de P₀ supera 16 MiB.')
    return text


def _read_polygon_metadata(crop, grid):
    if grid.kind not in PO_KINDS or crop.GetMetadataItem('HIDROCAUMAX_EDITED') != '1':
        return {}
    text = crop.GetMetadataItem(_POLYGON_TAG)
    if text is None:
        return {}
    if len(text) > _MAX_POLYGON_JSON or len(text.encode('utf-8')) > _MAX_POLYGON_JSON:
        raise ValueError('El historial de polígonos de P₀ supera 16 MiB.')
    try:
        data = json.loads(text)
        if (not isinstance(data, dict) or data.get('version') != 1
                or not isinstance(data.get('history'), dict) or not isinstance(data.get('grid'), dict)):
            raise ValueError
    except (ValueError, RecursionError) as error:
        raise ValueError('Historial de polígonos de P₀ no válido.') from error
    # A warped crop may inherit TIFF metadata from a different buffer.
    return data['history'] if data['grid'] == _polygon_grid(grid) else {}


def _stamp(path):
    stat = Path(path).stat()
    return f'{stat.st_size}:{stat.st_mtime_ns}'


def _source_stamp(path):
    """Track data, external masks and metadata that changes physical values."""
    data_stamp = _stamp(path)
    mask = Path(str(path) + '.msk')
    mask_stamp = _stamp(mask) if mask.is_file() else None
    dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
    if dataset is None or dataset.RasterCount != 1:
        raise ValueError('La fuente original no es un ráster monobanda válido.')
    band = dataset.GetRasterBand(1)
    # A PAM .aux.xml can set these values. Ignore cached display statistics.
    stamp = (data_stamp, mask_stamp, dataset.GetGeoTransform(), dataset.GetProjectionRef(),
             dataset.RasterXSize, dataset.RasterYSize, band.GetNoDataValue(),
             band.GetScale(), band.GetOffset(), band.GetUnitType(), band.GetMaskFlags())
    return sha256(repr(stamp).encode('utf-8')).hexdigest()


def _valid(band, raw, x=0, y=0):
    valid = np.isfinite(raw)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        valid &= raw != nodata
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        mask = band.GetMaskBand().ReadAsArray(x, y, raw.shape[1], raw.shape[0])
        if mask is None or mask.shape != raw.shape:
            raise ValueError('No se puede comprobar la máscara de validez del ráster.')
        valid &= mask != 0
    return valid


def _same_crs(a, b):
    left, right = osr.SpatialReference(), osr.SpatialReference()
    if left.ImportFromWkt(a) != 0 or right.ImportFromWkt(b) != 0:
        return False
    return bool(left.IsSame(right))


@dataclass
class EditGrid:
    path: Path
    source: Path
    source_text: str
    kind: str
    fingerprint: str
    transform: tuple
    origin: tuple
    scale: float
    offset: float
    nodata: float
    raw: np.ndarray
    original: np.ndarray
    valid: np.ndarray
    source_stamp: str
    crop_stamp: str
    crs_wkt: str = ''
    buffered: bool = False
    polygon_history: dict = field(default_factory=dict)

    def physical(self, row, col):
        return float(self.raw[row, col]) * self.scale + self.offset


def _edit_limit(kind):
    if kind != 'po_internal':
        return MAX_CANDIDATE_CELLS
    # Po statistics are computed in blocks, but the edit surface is resident.
    # Leave room for the previous crop, the new one and a verification copy
    # when an edited buffer is resized, as well as GDAL and the QGIS canvas.
    from .dem_hydrology import MAX_RASTER_CELLS, _available_memory
    available = _available_memory()
    if available is None:
        return MAX_CANDIDATE_CELLS
    return min(MAX_RASTER_CELLS, int(available * .55 / 96))


def read_edit_grid(path, source, kind, fingerprint, *, expected_sha256=None):
    """Validate crop provenance, native grid, masks and original physical units."""
    source_text = str(source)
    path = inspect_clipped_raster(path, kind, source_text, fingerprint=fingerprint)
    source = Path(source)
    if path.resolve() == source.resolve() or not source.is_file():
        raise ValueError('El ráster original no está disponible para verificar la edición.')
    src = crop = None
    source_stamp, crop_stamp = _source_stamp(source), _stamp(path)
    if expected_sha256 is not None and clipped_raster_sha256(path) != expected_sha256:
        raise ValueError('El TIFF editado ha cambiado y no coincide con los estadísticos guardados.')
    try:
        src = gdal.Open(str(source), gdal.GA_ReadOnly)
        crop = gdal.Open(str(path), gdal.GA_ReadOnly)
        if src is None or crop is None or src.RasterCount != 1 or crop.RasterCount != 1:
            raise ValueError('La fuente o el recorte no es un ráster monobanda válido.')
        if crop.GetMetadataItem('HIDROCAUMAX_EDITED') == '1':
            if crop.GetMetadataItem('HIDROCAUMAX_EDIT_SOURCE_STAMP') != source_stamp:
                raise ValueError('La fuente original ha cambiado desde la edición anterior.')
        gt, ct = tuple(src.GetGeoTransform()), tuple(crop.GetGeoTransform())
        if (gt[1] <= 0 or gt[5] >= 0 or gt[2] != 0 or gt[4] != 0
                or any(not math.isclose(gt[i], ct[i], rel_tol=0, abs_tol=1e-8)
                       for i in (1, 2, 4, 5))
                or not _same_crs(src.GetProjectionRef(), crop.GetProjectionRef())):
            raise ValueError('El recorte no conserva la malla y CRS de la fuente original.')
        colf, rowf = (ct[0]-gt[0])/gt[1], (ct[3]-gt[3])/gt[5]
        col, row = round(colf), round(rowf)
        width, height = crop.RasterXSize, crop.RasterYSize
        if (not math.isclose(colf, col, abs_tol=1e-7, rel_tol=0)
                or not math.isclose(rowf, row, abs_tol=1e-7, rel_tol=0)
                or col < 0 or row < 0 or col+width > src.RasterXSize
                or row+height > src.RasterYSize or width*height > _edit_limit(kind)):
            raise ValueError('El recorte está desalineado o supera el límite de edición.')
        source_band, band = src.GetRasterBand(1), crop.GetRasterBand(1)
        if band.DataType != gdal.GDT_Float64:
            raise ValueError('Solo se editan recortes GeoTIFF Float64 de HidroCAUMAX.')
        unit = (source_band.GetUnitType() or '').strip().lower()
        if kind == 'r':
            from .basin_erosivity import R_BAND_UNITS
            allowed = R_BAND_UNITS
        else:
            allowed = (('1', 'ratio', 'dimensionless', 'adimensional', 'i1/id', 'i1id')
                       if kind in ('k', 'ccc') else
                       ('mm', 'millimeter', 'millimeters', 'millimetre', 'millimetres'))
        if unit and unit not in allowed:
            raise ValueError('La fuente no está expresada en la unidad del recorte.')
        scale = source_band.GetScale()
        offset = source_band.GetOffset()
        scale = 1. if scale is None else float(scale)
        offset = 0. if offset is None else float(offset)
        if not math.isfinite(scale) or scale == 0 or not math.isfinite(offset):
            raise ValueError('El factor de escala de la fuente no permite editar sus valores.')
        raw = band.ReadAsArray()
        original = source_band.ReadAsArray(col, row, width, height)
        if raw is None or original is None:
            raise ValueError('No se pueden leer las celdas del recorte.')
        raw = np.asarray(raw, dtype=np.float64)
        original = np.asarray(original, dtype=np.float64)
        visible = _valid(band, raw)
        valid = (visible & _valid(source_band, original, col, row)
                 & np.isfinite(raw*scale+offset) & (raw*scale+offset >= 0)
                 & np.isfinite(original*scale+offset) & (original*scale+offset >= 0))
        if kind in ('k', 'ccc'):
            valid &= (raw*scale+offset > 0) & (original*scale+offset > 0)
        if not np.any(valid):
            raise ValueError('No hay celdas válidas para editar.')
        if crop.GetMetadataItem('HIDROCAUMAX_EDITED') != '1' and np.any(raw[valid] != original[valid]):
            raise ValueError('Los valores del recorte no coinciden con la fuente original.')
        nodata = band.GetNoDataValue()
        if nodata is None:
            raise ValueError('Falta el valor NoData del recorte.')
        if _source_stamp(source) != source_stamp or _stamp(path) != crop_stamp:
            raise ValueError('Los archivos han cambiado durante la lectura.')
        grid = EditGrid(path, source, source_text, kind, fingerprint, ct, (row,col), scale,
                        offset, float(nodata), raw, original, valid, source_stamp, crop_stamp,
                        crop.GetProjectionRef(), crop_buffer_metres(crop) > 0)
        grid.polygon_history = _read_polygon_metadata(crop, grid)
        return grid
    finally:
        src = crop = None


def inspect_edited_clip(path, kind, source, fingerprint, *, expected_sha256=None):
    return _inspect_edited_grid(path, kind, source, fingerprint,
                                expected_sha256=expected_sha256).path


def _inspect_edited_grid(path, kind, source, fingerprint, *, expected_sha256=None):
    grid = read_edit_grid(path, source, kind, fingerprint, expected_sha256=expected_sha256)
    path = grid.path
    dataset = gdal.Open(str(path),gdal.GA_ReadOnly)
    try:
        if dataset is None or dataset.GetMetadataItem('HIDROCAUMAX_EDITED') != '1':
            raise ValueError('El TIFF no corresponde a una copia editada de HidroCAUMAX.')
    finally:
        dataset = None
    if _stamp(path) != grid.crop_stamp:
        raise ValueError('El TIFF editado ha cambiado durante la verificación.')
    return grid


def prepare_edited_clip(analysis, grid, edits, destination, *,
                        cancelled=lambda:False, progress=lambda pct:None):
    """Recalculate using native-grid exact intersection weights, then copy TIFF.

    The centre-masked clip is only the editing surface. Unedited boundary cells
    remain in the original weighted calculation, even if not displayed in it.
    """
    stats, _ = _prepare_edited_clip(analysis, grid, edits, destination,
                                    cancelled=cancelled, progress=progress)
    return stats


def transplant_internal_po_edits(analysis, previous_grid, new_grid, destination, *,
                                 cancelled=lambda: False, progress=lambda value: None):
    """Keep edits in the common footprint of two internal Po clips.

    Both origins may move on a buffer resize. Use cell coordinates on the
    georeferenced grid, never offsets relative to the old source file.
    Return (stats, rows), or None without creating a file for an unchanged crop.
    """
    if cancelled():
        raise InterruptedError('Edición cancelada.')
    old, new = previous_grid, new_grid
    a, b = old.transform, new.transform
    if (old.kind != 'po_internal' or new.kind != old.kind
            or old.fingerprint != new.fingerprint or new.fingerprint != basin_fingerprint(analysis)
            or not _same_crs(old.crs_wkt, new.crs_wkt)
            or any(not math.isclose(a[i], b[i], rel_tol=0, abs_tol=1e-8) for i in (1, 2, 4, 5))):
        raise ValueError('Solo se pueden mantener ediciones en la misma cuenca y malla del Po interno.')
    rowf, colf = (a[3] - b[3]) / b[5], (a[0] - b[0]) / b[1]
    dy, dx = round(rowf), round(colf)
    if abs(rowf - dy) > 1e-7 or abs(colf - dx) > 1e-7:
        raise ValueError('Las celdas del nuevo recorte de Po no están alineadas.')
    if _source_stamp(old.source) != old.source_stamp or _stamp(old.path) != old.crop_stamp:
        raise ValueError('Los archivos de la edición anterior han cambiado.')
    edits = {}
    height, width = new.valid.shape
    for i, (row, col) in enumerate(zip(*np.nonzero(old.valid & (old.raw != old.original)))):
        if i % 1024 == 0 and cancelled():
            raise InterruptedError('Edición cancelada.')
        y, x = int(row) + dy, int(col) + dx
        if 0 <= y < height and 0 <= x < width and new.valid[y, x]:
            value = old.physical(row, col)
            if new.physical(y, x) != value:
                edits[y, x] = value
    if not edits:
        return None
    rows = []
    # Only the overlapping edited cells move. Outlines use the previous crop's coordinates.
    stats, _ = _prepare_edited_clip(analysis, replace(new, polygon_history={}), edits, destination,
                                    cancelled=cancelled,
                                    progress=progress, internal_rows=rows)
    return stats, rows


def _prepare_edited_clip(analysis, grid, edits, destination, *, cancelled, progress,
                         keep_grid=False, internal_rows=None):
    target = Path(destination)
    if (target.exists() or target.is_symlink() or not target.parent.is_dir()
            or target.suffix.lower() not in ('.tif', '.tiff')
            or target.resolve() in (grid.path.resolve(), grid.source.resolve())):
        raise ValueError('La edición requiere un GeoTIFF nuevo.')
    if (grid.fingerprint != basin_fingerprint(analysis)
            or _source_stamp(grid.source) != grid.source_stamp or _stamp(grid.path) != grid.crop_stamp):
        raise ValueError('La cuenca o las fuentes han cambiado durante la edición.')
    if not edits:
        raise ValueError('No se han modificado celdas.')
    if cancelled():
        raise InterruptedError('Edición cancelada.')
    polygons = _polygon_metadata(grid)
    values = grid.raw.copy()
    for (row, col), value in edits.items():
        value = float(value)
        if (not 0 <= row < values.shape[0] or not 0 <= col < values.shape[1]
                or not grid.valid[row,col] or not math.isfinite(value) or value < 0
                or (grid.kind in ('k', 'ccc') and value == 0)):
            raise ValueError('Solo se permiten valores finitos no negativos en celdas válidas.')
        # A polygon can change its history while retaining the current P₀.
        # Avoid rounding an unchanged stored value through its scale and offset.
        if grid.kind in PO_KINDS and value == grid.physical(row, col):
            continue
        raw = (value-grid.offset)/grid.scale
        if not math.isfinite(raw) or raw == grid.nodata:
            raise ValueError('El valor introducido no se puede representar en este ráster.')
        values[row,col] = raw
    changed = grid.valid & (values != grid.original)
    rows, cols = np.nonzero(changed)
    y0,x0 = grid.origin
    overrides = {(y0+int(y),x0+int(x)): float(values[y,x])*grid.scale+grid.offset
                 for y,x in zip(rows,cols)}
    if grid.kind == 'po_internal':
        from .internal_po import internal_po_statistics
        computed = internal_po_statistics(analysis, grid.source_text, overrides=overrides,
            cancelled=cancelled, progress=lambda pct: progress(pct*.9))
        stats = computed['stats']
    else:
        stats = basin_raster_mean(analysis, grid.source_text, statistics=grid.kind != 'k',
            profile=grid.kind=='pd', value_overrides=overrides, cancelled=cancelled,
            allow_buffer_overrides=grid.buffered,
            physical_unit=('ratio' if grid.kind in ('k', 'ccc') else
                           'erosivity' if grid.kind == 'r' else 'mm'),
            progress=lambda pct: progress(pct*.9))
    if stats['status'] not in ('ok','partial') or stats['mean_mm'] is None:
        raise ValueError('No se ha podido recalcular la edición: ' + '; '.join(stats['notes']))
    if cancelled():
        raise InterruptedError('Edición cancelada.')
    # GDAL Warp can leave data in cells excluded by the source's external
    # mask. The edited TIFF must keep those cells invalid on its own.
    values[~grid.valid] = grid.nodata
    # Write and validate a private staging file. A destination created while
    # statistics are running must never be overwritten, even on cancellation.
    handle, staging_name = tempfile.mkstemp(prefix='.hc-edit-', suffix='.tif', dir=target.parent)
    os.close(handle)
    staging = Path(staging_name)
    src = out = band = mask = None
    previous_mask_setting = gdal.GetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK')
    try:
        gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', 'YES')
        src = gdal.Open(str(grid.path), gdal.GA_ReadOnly)
        out = gdal.GetDriverByName('GTiff').CreateCopy(str(staging),src,
            options=['TILED=YES','COMPRESS=LZW'])
        if out is None:
            raise ValueError('No se ha podido crear la copia editada.')
        band = out.GetRasterBand(1)
        if band.WriteArray(values) not in (0,None):
            raise ValueError('No se han podido escribir los valores editados.')
        if band.GetMaskFlags() & gdal.GMF_PER_DATASET:
            mask = band.GetMaskBand()
            if mask.WriteArray(grid.valid.astype(np.uint8) * 255) not in (0, None):
                raise ValueError('No se ha podido conservar la máscara del TIFF editado.')
            mask = None
        band.SetScale(grid.scale)
        band.SetOffset(grid.offset)
        if grid.kind == 'r':
            from .basin_erosivity import R_BAND_UNIT
            band.SetUnitType(R_BAND_UNIT)
        else:
            band.SetUnitType('1' if grid.kind in ('k', 'ccc') else 'mm')
        # CreateCopy can carry cached statistics from the unedited crop.
        # QGIS must calculate its rendering range from the new values.
        for key in list(band.GetMetadata()):
            if key.startswith('STATISTICS_'):
                band.SetMetadataItem(key, None)
        out.SetMetadataItem('HIDROCAUMAX_EDITED','1')
        out.SetMetadataItem('HIDROCAUMAX_EDIT_SOURCE_STAMP',grid.source_stamp)
        # CreateCopy also inherits the old value when the user has cleared the list.
        if grid.kind in PO_KINDS and out.SetMetadataItem(_POLYGON_TAG, polygons) not in (0, None):
            raise ValueError('No se pudo guardar el historial de polígonos de P₀.')
        out.FlushCache()
        band = out = src = None
        # The final TIFF is published alone. Never validate against a temporary PAM sidecar.
        if polygons is not None:
            Path(str(staging) + '.aux.xml').unlink(missing_ok=True)
        saved_grid = _inspect_edited_grid(staging, grid.kind, grid.source_text, grid.fingerprint)
        if polygons is not None and not saved_grid.polygon_history:
            raise ValueError('El TIFF editado no conserva los polígonos de P₀.')
        if keep_grid:
            saved_grid.path = target
        else:
            saved_grid = None
        if (_source_stamp(grid.source) != grid.source_stamp or _stamp(grid.path) != grid.crop_stamp):
            raise ValueError('Los archivos han cambiado durante el cálculo.')
        if cancelled():
            raise InterruptedError('Edición cancelada.')
        if grid.kind == 'po_internal':
            stats['notes'].append(f'Po interno editado en {len(overrides)} celdas. La tabla y los estadísticos solo incluyen la superficie dentro de la cuenca.')
        else:
            stats['notes'].append(f'Edición de {len(overrides)} celdas válidas sobre copia del recorte; ponderación por intersección exacta con la malla original. Fuente oficial intacta.')
        stats['edited_clip_path'] = str(target.absolute())
        stats['edited_clip_sha256'] = clipped_raster_sha256(staging)
        progress(100)
        if cancelled():
            raise InterruptedError('Edición cancelada.')
        if os.name == 'nt':
            # Windows rename is atomic and refuses an existing destination.
            os.rename(staging, target)
        else:
            os.link(staging, target)
        if grid.kind == 'po_internal' and internal_rows is not None:
            internal_rows.extend(computed['rows'])
        return stats, saved_grid
    finally:
        mask = band = out = src = None
        gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', previous_mask_setting)
        for file in (staging, Path(str(staging) + '.aux.xml'), Path(str(staging) + '.msk')):
            file.unlink(missing_ok=True)


class CropEditTask(QgsTask):
    def __init__(self, analysis, grid, edits, destination, period, callback, *, keep_grid=False):
        super().__init__('HidroCAUMAX: edición de ráster hidrológico',QgsTask.CanCancel)
        self.analysis, self.edits = analysis, dict(edits)
        self.grid = (replace(grid, polygon_history=deepcopy(grid.polygon_history))
                     if isinstance(grid, EditGrid) and grid.kind in PO_KINDS else grid)
        self.path, self.period, self.callback = Path(destination), period, callback
        self.keep_grid = keep_grid
        self.internal_po_rows = [] if grid.kind == 'po_internal' else None
        self.result = None
        self.saved_grid = None
        self.error = ''

    def run(self):
        try:
            self.result, self.saved_grid = _prepare_edited_clip(
                self.analysis, self.grid, self.edits, self.path,
                cancelled=self.isCanceled, progress=self.setProgress, keep_grid=self.keep_grid,
                internal_rows=self.internal_po_rows)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self,success):
        self.callback(self,success)

    def discard_result(self):
        """Remove only a file successfully created by this task."""
        self.saved_grid = None
        self.internal_po_rows = None
        if self.result is not None:
            for file in (self.path, Path(str(self.path) + '.aux.xml'), Path(str(self.path) + '.msk')):
                file.unlink(missing_ok=True)
            self.result = None
