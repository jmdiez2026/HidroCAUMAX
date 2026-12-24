"""Obtain elevation only after tracing a basin on a continuous D8 grid."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal, osr

from .dem_provider import (MAX_CELLS, NODATA, _check, _epsg, _open_raster, _reference,
                           discover_resolutions, download_dem)
from .peninsula_sources import _http_settings


PROVIDER_5 = 'IGN/CNIG · MDT05 nativo · API-Coverages IDEE'
PROVIDER = 'EU-DEM v1.1 · GeoCubes Europe · elevaciones alineadas a la malla D8 de 25 m'
SOURCE_URL = 'https://aquainfra-fgi.a3s.fi/europe/eudem_3035/2016'
SOURCE_CATALOGUE = 'https://doi.org/10.23728/b2share.yf8g0-pcq10'
ATTRIBUTION = ('Uses adapted Copernicus Land Monitoring Service EU-DEM v1.1 data '
               '(European Environment Agency), provided by the Finnish Geospatial Research Institute '
               'via GeoCubes Europe, DOI 10.23728/b2share.yf8g0-pcq10.')
_BLOCK = 256
_TILE_SIZE = 1_000_000
_ORIGIN_X = 900_000
_ORIGIN_Y = 5_500_000


def _open_tile(west, north, source_crs):
    url = f'/vsicurl/{SOURCE_URL}/eudem3035_2016_{west}_{north}.tif'
    message = f'Faltan cotas de EU-DEM v1.1 en la tesela {west}, {north} de GeoCubes Europe.'
    try:
        dataset = gdal.OpenEx(url, gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    except RuntimeError as error:
        raise ValueError(message) from error
    if dataset is None:
        raise ValueError(message)
    expected = (west, 10., 0., north, 0., -10.)
    if (dataset.RasterCount != 1 or dataset.RasterXSize != 100_000 or dataset.RasterYSize != 100_000
            or not _reference(dataset.GetProjectionRef()).IsSame(source_crs)
            or not np.allclose(dataset.GetGeoTransform(), expected, rtol=0, atol=1e-8)):
        raise ValueError(f'La malla de elevaciones de GeoCubes Europe es inesperada en {west}, {north}.')
    return dataset


def _sample_tile(dataset, points, cancelled, label='EU-DEM v1.1'):
    gt = dataset.GetGeoTransform()
    cols = np.floor((points[:, 0] - gt[0]) / gt[1]).astype(np.int32)
    rows = np.floor((points[:, 1] - gt[3]) / gt[5]).astype(np.int32)
    if (cols.min() < 0 or cols.max() >= dataset.RasterXSize
            or rows.min() < 0 or rows.max() >= dataset.RasterYSize):
        raise ValueError(f'El recorte no coincide con la tesela de elevaciones {label}.')
    band = dataset.GetRasterBand(1)
    block_width, block_height = band.GetBlockSize()
    native_blocks = rows // block_height * (dataset.RasterXSize // block_width + 1) + cols // block_width
    result = np.empty(len(points), dtype=np.float32)
    nodata = band.GetNoDataValue()
    for key in np.unique(native_blocks):
        _check(cancelled)
        select = native_blocks == key
        x, y = cols[select], rows[select]
        left, top = int(x.min()), int(y.min())
        window = left, top, int(x.max()) - left + 1, int(y.max()) - top + 1
        source = band.ReadAsArray(*window)
        if source is None:
            raise ValueError(f'El servicio no completó la lectura de las cotas {label}.')
        selected = source[y - top, x - left]
        valid = np.isfinite(selected) & (selected != NODATA)
        if nodata is not None:
            valid &= selected != nodata
        if not band.GetMaskFlags() & (gdal.GMF_ALL_VALID | gdal.GMF_NODATA):
            present = band.GetMaskBand().ReadAsArray(*window)
            valid &= present is not None and (present[y - top, x - left] != 0)
        if not valid.all():
            raise ValueError(f'{label} tiene cotas ausentes en la cuenca o su borde.')
        result[select] = selected
    return result


def _read_points(x, y, operation, source_crs, cache, cancelled):
    points = np.column_stack((x, y))
    if operation is not None:
        points = np.asarray(operation.TransformPoints(points), dtype=np.float64)[:, :2]
    if not np.isfinite(points).all():
        raise ValueError('No se pudieron transformar coordenadas hacia la malla de GeoCubes Europe.')
    coordinates = np.column_stack((
        _ORIGIN_X + _TILE_SIZE * np.floor((points[:, 0] - _ORIGIN_X) / _TILE_SIZE),
        _ORIGIN_Y - _TILE_SIZE * np.floor((_ORIGIN_Y - points[:, 1]) / _TILE_SIZE),
    )).astype(np.int32)
    tiles, assignment = np.unique(coordinates, axis=0, return_inverse=True)
    result = np.empty(len(points), dtype=np.float32)
    for index, tile in enumerate(tiles):
        _check(cancelled)
        key = tuple(map(int, tile))
        if key not in cache:
            cache[key] = _open_tile(*key, source_crs)
        select = assignment == index
        result[select] = _sample_tile(cache[key], points[select], cancelled)
    return result


def _native5_option(basin, wkt, cancelled, progress):
    x, y = basin.outlet.x, basin.outlet.y
    area = x - 10, y - 10, x + 10, y + 10
    options = discover_resolutions(area, wkt, cancelled=cancelled,
                                   progress=lambda value: progress(value * .03), resolutions=(5.,))
    option = next((item for item in options if item.resolution_m == 5. and item.available), None)
    if option is None:
        reason = next((item.status for item in options if item.resolution_m == 5.), '')
        raise ValueError(f'No se ha podido obtener el MDT05 nativo en el cierre. {reason}'.rstrip())
    return option


def _read_native5(x, y, option, wkt, path, cancelled):
    half = 2.5
    bounds = float(x.min()) - half, float(y.min()) - half, float(x.max()) + half, float(y.max()) + half
    path = download_dem(option, bounds, wkt, path, cancelled=cancelled, allow_partial=True)
    dataset = _open_raster(path)
    try:
        return _sample_tile(dataset, np.column_stack((x, y)), cancelled, label='MDT05 del IGN/CNIG')
    finally:
        dataset = None
        path.unlink()


def download_basin_dem(basin, path, cancelled=lambda: False, progress=lambda value: None):
    """Materialize elevations on the exact D8 grid of ``basin``.

    ``basin.mask`` must include one empty cell at each touched side of the
    contributing extent. Outside the mask and its one-cell halo, cells stay
    NoData. On a 25 m D8 grid, read EU-DEM COG blocks by HTTP range. On a 5 m
    grid, request native MDT05 windows containing required samples. The D8
    graph is independent of these elevations and is never resampled.
    """
    _check(cancelled)
    mask = np.asarray(basin.mask)
    gt = tuple(basin.transform)
    reference = _reference(basin.crs_wkt, metric=True)
    if (mask.ndim != 2 or min(mask.shape) < 3 or mask.size > MAX_CELLS
            or not np.any(mask) or mask[0].any() or mask[-1].any()
            or mask[:, 0].any() or mask[:, -1].any()
            or len(gt) != 6 or not np.isfinite(gt).all() or gt[1] not in (5., 25.)
            or gt[2] != 0. or gt[4:] != (0., -gt[1])):
        raise ValueError('La descarga por cuenca necesita una malla de 5 o 25 m con un borde exterior de una celda.')
    step = gt[1]
    height, width = mask.shape
    padded = np.pad(mask, 1)
    destination = Path(path)
    wkt = reference.ExportToWkt()
    tiles, requests = {}, 0
    progress(0)
    native5 = _native5_option(basin, wkt, cancelled, progress) if step == 5. else None
    if native5 is None:
        source_crs = _epsg(3035)
        operation = None if reference.IsSame(source_crs) else osr.CoordinateTransformation(reference, source_crs)
    with TemporaryDirectory(dir=destination.parent) as folder:
        temporary = Path(folder) / 'elevacion.tif'
        source_path = Path(folder) / 'mdt05.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(
            str(temporary), width, height, 1, gdal.GDT_Float32,
            options=['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=3', 'BIGTIFF=IF_SAFER'])
        if dataset is None:
            raise ValueError('No se pudo crear el recorte de elevaciones.')
        band = dataset.GetRasterBand(1)
        dataset.SetProjection(wkt)
        dataset.SetGeoTransform(gt)
        band.SetNoDataValue(NODATA)
        try:
            if band.Fill(NODATA) != gdal.CE_None:
                raise ValueError('No se pudo inicializar el recorte de elevaciones.')
            with _http_settings():
                for row in range(0, height, _BLOCK):
                    for col in range(0, width, _BLOCK):
                        _check(cancelled)
                        h, w = min(_BLOCK, height - row), min(_BLOCK, width - col)
                        needed = np.zeros((h, w), dtype=bool)
                        for dr in range(3):
                            for dc in range(3):
                                needed |= padded[row + dr:row + dr + h, col + dc:col + dc + w] != 0
                        yy, xx = np.nonzero(needed)
                        if not xx.size:
                            continue
                        x = gt[0] + (col + xx + .5) * gt[1]
                        y = gt[3] + (row + yy + .5) * gt[5]
                        values = np.full((h, w), NODATA, dtype=np.float32)
                        if native5 is not None:
                            values[yy, xx] = _read_native5(x, y, native5, wkt, source_path, cancelled)
                            requests += 1
                        else:
                            values[yy, xx] = _read_points(x, y, operation, source_crs, tiles, cancelled)
                        if band.WriteArray(values, col, row) != gdal.CE_None:
                            raise ValueError('No se pudo guardar el recorte de elevaciones.')
                    progress(3 + 95 * (row + h) / height)
            if native5 is None:
                metadata = {
                    'MDT_PROVIDER': PROVIDER,
                    'MDT_ATTRIBUTION': ATTRIBUTION,
                    'MDT_SOURCE_URL': SOURCE_URL,
                    'MDT_CATALOGUE_URL': SOURCE_CATALOGUE,
                    'MDT_SOURCE_MODEL': 'EU-DEM v1.1 · Digital Surface Model',
                    'MDT_DISTRIBUTION_GRID': 'GeoCubes Europe · 10 m bilinear grid derived from EU-DEM 25 m',
                    'MDT_DOWNLOAD_TILES': str(len(tiles)),
                }
            else:
                metadata = {
                    'MDT_PROVIDER': PROVIDER_5,
                    'MDT_ATTRIBUTION': 'Obra derivada del Modelo Digital del Terreno de España (PNOA-MDT05), IGN/CNIG.',
                    'MDT_SOURCE_URL': native5.url,
                    'MDT_CATALOGUE_URL': native5.metadata_url,
                    'MDT_COLLECTION': native5.collection_id,
                    'MDT_SOURCE_MODEL': 'PNOA-MDT05 · Modelo Digital del Terreno',
                    'MDT_DOWNLOAD_TILES': str(requests),
                }
            dataset.SetMetadata(dict(metadata, MDT_SOURCE_RESOLUTION_M=f'{step:g}',
                MDT_OUTPUT_RESOLUTION_M=f'{step:g}', MDT_RESAMPLING='nearest',
                MDT_COVERAGE='basin mask and one-cell halo'))
            if dataset.FlushCache() not in (None, gdal.CE_None):
                raise ValueError('No se pudo finalizar el recorte de elevaciones.')
        finally:
            tiles.clear()
            band = dataset = None
        _check(cancelled)
        temporary.replace(destination)
    progress(100)
    return destination
