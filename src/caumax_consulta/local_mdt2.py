"""Prepare native local DEM sheets for basin refinement and hydraulic reaches."""
import math
import os
from pathlib import Path
import tempfile

import numpy as np
from osgeo import gdal

from .dem_provider import (
    MAX_CELLS, _aligned_grid, _bounds, _check, _open_raster, _reference,
    _transform_bounds, _valid_values,
)


_STEP = 2.0
_BLOCK = 512
_NODATA = float('nan')
_CREATE_OPTIONS = ['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=3', 'BIGTIFF=IF_SAFER']


class LocalMdt2CoverageError(ValueError):
    """The valid MDT02 elevations do not cover the required target grid."""


def _blocks(width, height):
    for row in range(0, height, _BLOCK):
        for col in range(0, width, _BLOCK):
            yield col, row, min(_BLOCK, width-col), min(_BLOCK, height-row)


def _source_info(source, target, aligned, step=_STEP):
    dataset = _open_raster(source)
    return _window_info(dataset, target, aligned, step)


def _window_info(dataset, target, aligned, step):
    """Native pixel window for a local file or a bounded remote read."""
    try:
        reference = _reference(dataset.GetProjection(), metric=True)
        transform = dataset.GetGeoTransform(can_return_null=True)
        if (not transform or not all(math.isfinite(value) for value in transform)
                or transform[2] != 0 or transform[4] != 0
                or not math.isclose(transform[1], step, abs_tol=1e-6, rel_tol=0)
                or not math.isclose(transform[5], -step, abs_tol=1e-6, rel_tol=0)):
            raise ValueError(f'Se necesita una malla nativa de {step:g} × {step:g} m orientada al norte.')
        band = dataset.GetRasterBand(1)
        if band.DataType == gdal.GDT_Unknown or gdal.DataTypeIsComplex(band.DataType):
            raise ValueError('El MDT debe tener una única banda de elevación numérica real.')
        scale, offset = band.GetScale(), band.GetOffset()
        scale = 1.0 if scale is None else scale
        offset = 0.0 if offset is None else offset
        if not math.isfinite(scale) or not math.isfinite(offset) or scale == 0:
            raise ValueError('La escala o el desplazamiento de las cotas del MDT no es válido.')

        xmin, ymin, xmax, ymax = _transform_bounds(aligned, target, reference)
        left = max(0, math.floor((xmin-transform[0])/transform[1])-2)
        top = max(0, math.floor((ymax-transform[3])/transform[5])-2)
        right = min(dataset.RasterXSize, math.ceil((xmax-transform[0])/transform[1])+2)
        bottom = min(dataset.RasterYSize, math.ceil((ymin-transform[3])/transform[5])+2)
        width, height = right-left, bottom-top
        if width <= 0 or height <= 0:
            return None
        if width*height > MAX_CELLS:
            raise ValueError('La ventana de la hoja de MDT02 supera el tamaño de cálculo admitido.')
        return reference, transform, (left, top, width, height), scale, offset
    finally:
        dataset = None


def _new_raster(path, width, height, reference, transform):
    dataset = gdal.GetDriverByName('GTiff').Create(
        str(path), width, height, 1, gdal.GDT_Float64, options=_CREATE_OPTIONS)
    if dataset is None:
        raise ValueError('No se puede crear el GeoTIFF del MDT02.')
    dataset.SetProjection(reference.ExportToWkt())
    dataset.SetGeoTransform(transform)
    dataset.GetRasterBand(1).SetNoDataValue(_NODATA)
    return dataset


def _materialize_source(source, info, staged, cancelled, progress):
    """Normalize source masks, NoData and physical heights on bounded blocks."""
    reference, transform, (left, top, width, height), scale, offset = info
    x, xstep, _, y, _, ystep = transform
    source_ds = _open_raster(source)
    staged_ds = _new_raster(
        staged, width, height, reference, (x+left*xstep, xstep, 0, y+top*ystep, 0, ystep))
    band = source_ds.GetRasterBand(1)
    mask = None if band.GetMaskFlags() & gdal.GMF_ALL_VALID else band.GetMaskBand()
    staging_band = staged_ds.GetRasterBand(1)
    nodata = band.GetNoDataValue()
    completed = 0
    try:
        for col, row, cols, rows in _blocks(width, height):
            _check(cancelled)
            values = band.ReadAsArray(left+col, top+row, cols, rows)
            if values is None:
                raise ValueError('No se pueden leer las cotas de la hoja MDT02.')
            valid = _valid_values(values, nodata)
            if mask is not None:
                inside = mask.ReadAsArray(left+col, top+row, cols, rows)
                if inside is None:
                    raise ValueError('No se puede leer la máscara de la hoja MDT02.')
                valid &= inside != 0
            physical = np.full(values.shape, _NODATA)
            with np.errstate(over='ignore', invalid='ignore'):
                physical[valid] = values[valid].astype(np.float64)*scale+offset
            physical[~np.isfinite(physical)] = _NODATA
            if staging_band.WriteArray(physical, col, row) != gdal.CE_None:
                raise ValueError('No se pueden preparar las cotas de la hoja MDT02.')
            completed += cols*rows
            progress(completed/(width*height))
        if staged_ds.FlushCache() not in (None, gdal.CE_None):
            raise ValueError('No se puede guardar la hoja MDT02 preparada.')
    finally:
        staging_band = mask = band = staged_ds = source_ds = None


def _check_destination(destination, sources):
    if any(destination.resolve() == source.resolve()
           or (destination.exists() and destination.samefile(source)) for source in sources):
        raise ValueError('El destino no puede sustituir una hoja de origen del MDT02.')


def prepare_local_mdt2(paths, bounds, crs_wkt, destination,
                       cancelled=lambda: False, progress=lambda n: None, *,
                       provider='GeoTIFF local', attribution=None, step=_STEP):
    """Install an aligned terrain mosaic at the requested native cell size.

    With overlapping sheets the last valid source in input order takes
    precedence. A missing or masked input never erases a valid elevation.
    """
    _check(cancelled)
    if step != 5. and not 0 < step <= 2.:
        raise ValueError("Resolución nativa no admitida.")
    if isinstance(paths, (str, os.PathLike)):
        paths = (paths,)
    sources = tuple(dict.fromkeys(Path(path).expanduser().absolute() for path in paths))
    if not sources or not all(source.is_file() for source in sources):
        raise ValueError(f'Selecciona uno o varios GeoTIFF existentes del MDT de {step:g} m.')
    destination = Path(destination).expanduser().absolute()
    if destination.suffix.lower() not in ('.tif', '.tiff') or not destination.parent.is_dir():
        raise ValueError('El destino del MDT02 debe ser un GeoTIFF en una carpeta existente.')
    _check_destination(destination, sources)
    target = _reference(crs_wkt, metric=True)
    aligned, width, height = _aligned_grid(_bounds(bounds), step)
    progress(0)
    selected = []
    for source in sources:
        _check(cancelled)
        try:
            info = _source_info(source, target, aligned, step)
        except (OSError, RuntimeError, ValueError) as error:
            raise ValueError(f'Hoja MDT de {step:g} m {source.name}: {error}') from error
        if info is not None:
            selected.append((source, info))
    if not selected:
        raise LocalMdt2CoverageError(f'Las hojas MDT de {step:g} m seleccionadas no cubren la extensión solicitada.')

    with tempfile.TemporaryDirectory(prefix='.caumax_mdt02_', dir=destination.parent) as folder:
        temporary = Path(folder)/'result.tif'
        staged = Path(folder)/'source.tif'
        output = _new_raster(temporary, width, height, target, (aligned[0], step, 0, aligned[3], 0, -step))
        try:
            if output.GetRasterBand(1).Fill(_NODATA) != gdal.CE_None:
                raise ValueError('No se puede inicializar el mosaico MDT02.')
            for index, (source, info) in enumerate(selected):
                start = 90*index/len(selected)
                end = 90*(index+1)/len(selected)
                span = end-start
                _materialize_source(source, info, staged, cancelled,
                                    lambda fraction: progress(start+.5*span*fraction))

                def warp_progress(fraction, message, data):
                    if cancelled():
                        return 0
                    progress(min(end, start+.5*span*(1+fraction)))
                    return 1

                try:
                    warped = gdal.Warp(output, str(staged), resampleAlg='near', srcNodata=_NODATA,
                                       dstNodata=_NODATA, errorThreshold=0, warpMemoryLimit=32,
                                       callback=warp_progress)
                except RuntimeError as error:
                    _check(cancelled)
                    raise ValueError(f'No se puede alinear la hoja MDT02 {source.name}.') from error
                _check(cancelled)
                if not warped:
                    raise ValueError(f'No se puede alinear la hoja MDT02 {source.name}.')
                staged.unlink()
                progress(end)

            band = output.GetRasterBand(1)
            completed = 0
            try:
                for col, row, cols, rows in _blocks(width, height):
                    _check(cancelled)
                    values = band.ReadAsArray(col, row, cols, rows)
                    if values is None:
                        raise ValueError('No se pueden verificar las cotas del mosaico MDT02.')
                    if not np.isfinite(values).all():
                        raise LocalMdt2CoverageError(
                            f'Las hojas MDT de {step:g} m contienen NoData o no cubren toda la extensión solicitada. '
                            'Añade las hojas que faltan o selecciona una resolución disponible.')
                    completed += cols*rows
                    progress(90+9*completed/(width*height))
            finally:
                band = None
            output.SetMetadataItem('MDT_PROVIDER', str(provider))
            if attribution:
                output.SetMetadataItem('MDT_ATTRIBUTION', str(attribution))
            output.SetMetadataItem('MDT_NATIVE_RESOLUTION_M', str(step))
            output.SetMetadataItem('MDT_VALID_PIXEL_FRACTION', '1')
            output.SetMetadataItem('MDT_SOURCE_COUNT', str(len(selected)))
            if output.FlushCache() not in (None, gdal.CE_None):
                raise ValueError('No se puede guardar el mosaico MDT02.')
        finally:
            output = None
        _check(cancelled)
        _check_destination(destination, sources)
        os.replace(temporary, destination)
    progress(100)
    return destination
