"""Whole-DEM drainage for the hydraulic tools, without a predefined outlet."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import ogr

from .. import basin, dem_hydrology, taudem_engine


THRESHOLD_CELLS = 1000
# basin.DIRECTIONS describes neighbours flowing *into* a target.
_DOWNSTREAM = {code: (-dy, -dx) for dx, dy, code in basin.DIRECTIONS}


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Generación de la red de drenaje cancelada.')


def _reaches(directions, counts, transform, cancelled, progress):
    """Emit each stream edge once, from headwaters/junctions to the next node."""
    height, width = counts.shape
    incoming = np.zeros(counts.shape, dtype=np.uint8)
    # Count only tributaries above threshold. NoData has accumulation zero.
    # Work in strips to avoid several full-size scratch arrays.
    strip = max(1, 262144 // width)
    for top in range(0, height, strip):
        _check(cancelled)
        stop = min(height, top + strip)
        for code, (dy, dx) in _DOWNSTREAM.items():
            a, b = max(top, -dy), min(stop, height - dy)
            c, d = max(0, -dx), min(width, width - dx)
            if a < b and c < d:
                incoming[a+dy:b+dy, c+dx:d+dx] += (
                    (directions[a:b, c:d] == code) & (counts[a:b, c:d] >= THRESHOLD_CELLS))
        progress(70 + 8 * stop // height)

    x0, sx, _, y0, _, sy = transform
    for top in range(0, height, strip):
        _check(cancelled)
        stop = min(height, top + strip)
        starts = np.nonzero((counts[top:stop] >= THRESHOLD_CELLS) & (incoming[top:stop] != 1))
        for row, col in zip(*starts):
            _check(cancelled)
            y, x = top + int(row), int(col)
            start = int(counts[y, x])
            line = ogr.Geometry(ogr.wkbLineString)
            line.AddPoint_2D(x0 + (x + .5) * sx, y0 + (y + .5) * sy)
            while True:
                offset = _DOWNSTREAM.get(int(directions[y, x]))
                if offset is None:
                    break
                yy, xx = y + offset[0], x + offset[1]
                if not (0 <= yy < height and 0 <= xx < width) or not counts[yy, xx]:
                    break
                if counts[yy, xx] <= counts[y, x]:
                    raise ValueError('La acumulación no aumenta en el sentido de flujo D8.')
                y, x = yy, xx
                line.AddPoint_2D(x0 + (x + .5) * sx, y0 + (y + .5) * sy)
                if line.GetPointCount() % 1024 == 0:
                    _check(cancelled)
                if incoming[y, x] != 1:
                    break
            if line.GetPointCount() > 1:
                yield line, start, int(counts[y, x])
        progress(78 + 21 * stop // height)


def _write(path, directions, counts, transform, crs, cancelled, progress):
    driver = ogr.GetDriverByName('ESRI Shapefile')
    dataset = driver.CreateDataSource(str(path)) if driver else None
    if dataset is None:
        raise OSError('No se pudo crear el archivo de la red de drenaje.')
    layer = feature = None
    try:
        layer = dataset.CreateLayer(path.stem, crs, ogr.wkbLineString, options=['ENCODING=UTF-8'])
        if layer is None:
            raise OSError('No se pudo crear la capa de drenaje.')
        for name in ('tramo', 'cel_ini', 'cel_fin', 'long_m', 'area_km2'):
            kind = ogr.OFTReal if name in ('long_m', 'area_km2') else ogr.OFTInteger
            if layer.CreateField(ogr.FieldDefn(name, kind)) != ogr.OGRERR_NONE:
                raise OSError('No se pudo crear el campo ' + name)
        cell_km2 = abs(transform[1] * transform[5]) / 1e6
        reaches = _reaches(directions, counts, transform, cancelled, progress)
        for number, (line, start, end) in enumerate(reaches, 1):
            feature = ogr.Feature(layer.GetLayerDefn())
            for i, value in enumerate((number, start, end, line.Length(), end * cell_km2)):
                feature.SetField(i, value)
            feature.SetGeometry(line)
            if layer.CreateFeature(feature) != ogr.OGRERR_NONE:
                raise OSError('No se pudo guardar un tramo de la red de drenaje.')
            feature = None
        _check(cancelled)
        if not layer.GetFeatureCount():
            raise ValueError('El MDT no contiene tramos conectados con al menos '
                             f'{THRESHOLD_CELLS} celdas aportantes. Amplíe el sector.')
        if layer.SyncToDisk() != ogr.OGRERR_NONE:
            raise OSError('No se pudo completar la escritura de la red de drenaje.')
    finally:
        feature = layer = dataset = None


def generate(dem_path: str, folder: str, cancelled, progress) -> str:
    """Write a downstream-oriented shapefile in a fresh output directory."""
    _check(cancelled)
    progress(0)
    target = Path(folder) / 'red_d8.shp'
    # TauDEM requires a short private path on Windows, even for long output paths.
    with TemporaryDirectory(prefix='red_', dir=dem_hydrology._runtime_folder()) as cache:
        result = taudem_engine.prepare_d8(
            dem_path, cache, cancelled=cancelled,
            progress=lambda _, percent: progress(min(29, int(percent))))
        _check(cancelled)
        progress(30)
        counts, _, _ = dem_hydrology._accumulation(
            result.caumax_d8_path, cancelled, lambda fraction: progress(30 + int(40 * fraction)))
        _check(cancelled)
        source = basin._open_raster(result.caumax_d8_path, 'direcciones de drenaje')
        try:
            transform = basin._geotransform(source, 'direcciones de drenaje')
            crs = basin._spatial_reference(source, 'direcciones de drenaje')
            directions = basin._read(source.GetRasterBand(1))
        finally:
            source = None
    # Keep incomplete shapefile components out of the selected directory.
    with TemporaryDirectory(prefix='.red_', dir=folder) as staging:
        _write(Path(staging) / target.name, directions, counts, transform, crs, cancelled, progress)
        _check(cancelled)
        for part in sorted(Path(staging).iterdir(), key=lambda p: p.suffix == '.shp'):
            part.replace(target.parent / part.name)
    progress(100)
    return str(target)
