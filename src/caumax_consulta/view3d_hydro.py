"""Independent, single-outlet D8 model for the offline viewer.

The active polygon is the lateral boundary, not a new delineation. Priority
Flood from its outlet gives minimum spill levels. Steepest descent on those
levels and flood parents on flats define an acyclic D8 tree. No elevation in
the original DEM, exported profile or QGIS analysis is ever filled or edited.
"""
from collections import deque
import csv
from heapq import heappop, heappush
import math
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

from . import basin
from .dem_hydrology import _flow_accumulation_data
from .drainage_threshold import INITIAL_BASIN_FRACTION


_METHOD = ('D8 de Vista 3D sobre el MDT de 5 m, restringido a la divisoria activa. '
           'Priority-Flood desde el cierre, descenso de mayor pendiente y encaminamiento '
           'de zonas llanas hacia el cierre. Perfil con las cotas originales del MDT.')
_STEP = 5
_CELL = _STEP * _STEP


def _check(cancel):
    if cancel():
        raise InterruptedError('Preparación del drenaje 3D cancelada.')


def _inputs(dem_path, polygon_wkb, outlet_xy, cancel, step=_STEP):
    dataset = basin._open_raster(dem_path, 'MDT de Vista 3D')
    gt, crs = basin._aligned(dataset, dataset)
    target = osr.SpatialReference()
    target.ImportFromEPSG(25830)
    target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    if not crs.IsSame(target) or (gt[1], gt[5]) != (step, -step):
        raise ValueError(f'Vista 3D necesita un MDT de {step:g} × {step:g} m en EPSG:25830.')
    w, h = dataset.RasterXSize, dataset.RasterYSize
    if w * h > 20_000_000:
        raise ValueError('El MDT supera el máximo de 20 millones de píxeles de Vista 3D.')
    polygon = ogr.CreateGeometryFromWkb(bytes(polygon_wkb))
    if (polygon is None or polygon.IsEmpty() or
            ogr.GT_Flatten(polygon.GetGeometryType()) not in (ogr.wkbPolygon, ogr.wkbMultiPolygon)):
        raise ValueError('Se necesita una divisoria poligonal para modelizar el drenaje.')
    xmin, xmax, ymin, ymax = polygon.GetEnvelope()
    if (xmin < gt[0] - 1e-5 or xmax > gt[0] + w * step + 1e-5 or
            ymin < gt[3] - h * step - 1e-5 or ymax > gt[3] + 1e-5):
        raise ValueError(f'El MDT de {step:g} m no cubre toda la divisoria activa.')

    source = (ogr.GetDriverByName('MEM') or ogr.GetDriverByName('Memory')).CreateDataSource('')
    layer = source.CreateLayer('divisoria', crs, ogr.wkbUnknown)
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(polygon)
    raster = gdal.GetDriverByName('MEM').Create('', w, h, 1, gdal.GDT_Byte)
    raster.SetGeoTransform(gt)
    raster.SetProjection(dataset.GetProjection())
    if (layer.CreateFeature(feature) != 0 or
            gdal.RasterizeLayer(raster, [1], layer, burn_values=[1]) != 0):
        raise ValueError('No se pudo rasterizar la divisoria de Vista 3D.')
    mask = raster.ReadAsArray().astype(bool)
    if np.count_nonzero(mask) < 2:
        raise ValueError(f'La divisoria debe incluir al menos dos centros de celda de {step:g} m.')
    _check(cancel)
    band = dataset.GetRasterBand(1)
    heights = basin._read(band)
    invalid = ~np.isfinite(heights)
    if band.GetNoDataValue() is not None:
        invalid |= heights == band.GetNoDataValue()
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        invalid |= basin._read(band.GetMaskBand()) == 0
    if np.any(mask & invalid):
        raise ValueError(f'Faltan cotas de {step:g} m dentro de la divisoria. Revisa la cobertura del MDT.')

    # A boundary vertex on another grid can be just outside a centre-based mask.
    x, y = map(float, outlet_xy)
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError('Las coordenadas de cierre de Vista 3D no son válidas.')
    col, row = (x - gt[0]) / step - .5, (gt[3] - y) / step - .5
    candidates = ((math.hypot(i - row, j - col), (i, j))
                  for i in range(max(0, round(row)-2), min(h, round(row)+3))
                  for j in range(max(0, round(col)-2), min(w, round(col)+3)) if mask[i, j])
    distance, outlet = min(candidates, default=(math.inf, None))
    if distance > 2:
        raise ValueError(f'El cierre no está en la divisoria de Vista 3D ni a menos de {2*step:g} m de ella.')
    return heights, gt, crs, mask, outlet


def _directions(heights, mask, outlet, cancel, progress):
    """Traverse each centre once. Outside sentinel cells prevent row wrapping."""
    rows, cols = mask.shape
    stride = cols + 2
    count = int(mask.sum())
    # Typed views avoid creating NumPy scalar objects at every D8 neighbour.
    values = np.full((rows + 2, stride), np.inf, dtype=np.float64)
    values[1:-1, 1:-1][mask] = heights[mask]
    z = memoryview(values.ravel())
    state = np.full((rows + 2, stride), 255, dtype=np.uint8)
    state[1:-1, 1:-1][mask] = 0
    flow = memoryview(state.ravel())
    start = (outlet[0] + 1) * stride + outlet[1] + 1
    flow[start] = 255
    neighbours = [(dr * stride + dc, code, (code << 4 if code < 16 else code >> 4),
                   1. / math.hypot(dc, dr)) for dc, dr, code in basin.DIRECTIONS]
    queue = [(z[start], start)]
    flats = deque()
    seen = 0
    while queue or flats:
        if seen % 8192 == 0:
            _check(cancel)
            progress(100 * seen / count)
        if flats:
            cell = flats.popleft()
            level = z[cell]
        else:
            level, cell = heappop(queue)
        seen += 1
        best = 0.
        for offset, toward_cell, away, weight in neighbours:
            near = cell + offset
            other = z[near]
            if not flow[near]:
                flow[near] = toward_cell
                if other > level:
                    heappush(queue, (other, near))
                else:
                    z[near] = level
                    flats.append(near)
            elif other < level:
                # Any strictly lower spill level has already been processed.
                slope = (level - other) * weight
                if slope > best:
                    best = slope
                    flow[cell] = away
    if seen != count:
        raise ValueError('La divisoria contiene zonas desconectadas del cierre en la malla de 5 m.')
    directions = state[1:-1, 1:-1].copy()
    directions[directions == 255] = 0
    return directions


def _streams(flow, counts, threshold, cancel, step=_STEP):
    """Compact tree of channel cells. Every downstream cell has a higher count."""
    cols = flow.shape[1]
    offsets = np.zeros(256, dtype=np.int32)
    for dc, dr, code in basin.DIRECTIONS:
        offsets[code] = -dc - dr * cols
    cells = np.flatnonzero(counts.ravel() >= threshold)
    ordered = np.argsort(counts.ravel()[cells])
    end = int(ordered[-1])
    target = np.searchsorted(cells, cells + offsets[flow.ravel()[cells]])
    degree = np.bincount(target[ordered[:-1]], minlength=cells.size)
    highest = np.zeros(len(cells), dtype=np.uint8)
    repeated = np.zeros(len(cells), dtype=bool)
    order = np.ones(len(cells), dtype=np.uint8)
    distances = np.zeros(len(cells))
    for k, i in enumerate(ordered):
        if k % 8192 == 0:
            _check(cancel)
        if highest[i]:
            order[i] = highest[i] + int(repeated[i])
        if i != end:
            j = target[i]
            if highest[j] == order[i]:
                repeated[j] = True
            elif highest[j] < order[i]:
                highest[j], repeated[j] = order[i], False
    diagonal = np.isin(flow.ravel()[cells], (2, 8, 32, 128))
    steps = np.where(diagonal, math.sqrt(2) * step, float(step))
    steps[end] = 0.
    for i in ordered[-2::-1]:
        distances[i] = distances[target[i]] + steps[i]
    path = []
    i = int(distances.argmax())
    while True:
        path.append(int(cells[i]))
        if i == end:
            break
        i = target[i]
    orders = np.zeros_like(flow)
    orders.ravel()[cells] = order
    # Links start at every head and every branch junction except the outlet.
    starts = np.flatnonzero(degree != 1)
    links = {int(i): k for k, i in enumerate(starts[starts != end])}
    segments = []
    for i, link in links.items():
        _check(cancel)
        j = target[i]
        segment = [int(cells[i]), int(cells[j])]
        while j != end and degree[j] == 1:
            j = target[j]
            segment.append(int(cells[j]))
        segments.append((link, links.get(j, -1), int(order[i]),
                         float(distances[i] - distances[j]), segment))
    return orders, path, segments


def _write_raster(path, data, gt, crs, mask):
    byte = data.dtype == np.uint8
    raster = gdal.GetDriverByName('GTiff').Create(
        str(path), data.shape[1], data.shape[0], 1, gdal.GDT_Byte if byte else gdal.GDT_UInt32,
        options=['TILED=YES', 'COMPRESS=DEFLATE'])
    if raster is None:
        raise OSError('No se pudo crear ' + path.name)
    raster.SetGeoTransform(gt)
    raster.SetProjection(crs.ExportToWkt())
    raster.SetMetadataItem('METHOD', _METHOD.replace('5 m', f'{gt[1]:g} m'))
    band = raster.GetRasterBand(1)
    band.SetDescription('Dirección D8 Esri (0 = cierre)' if byte else 'Celdas aportantes, incluida la propia')
    band.SetNoDataValue(255 if byte else 0)
    if band.WriteArray(np.where(mask, data, np.uint8(255)) if byte else data) != 0:
        raise OSError('No se pudo escribir ' + path.name)
    raster.FlushCache()
    band = raster = None


def _lines(path, name, crs, fields, records, z=False):
    gpkg = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
    if gpkg is None:
        raise OSError('No se pudo crear ' + path.name)
    layer = gpkg.CreateLayer(name, crs, ogr.wkbLineString25D if z else ogr.wkbLineString)
    for field, kind in fields:
        if layer.CreateField(ogr.FieldDefn(field, kind)) != 0:
            raise OSError('No se pudo crear el campo ' + field)
    for coords, attrs in records:
        geometry = ogr.Geometry(layer.GetGeomType())
        for point in coords:
            if z:
                geometry.AddPoint(*point)
            else:
                geometry.AddPoint_2D(*point)
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(geometry)
        for k, value in enumerate(attrs):
            feature.SetField(k, value)
        if layer.CreateFeature(feature) != 0:
            raise OSError('No se pudo guardar un tramo de ' + name)
    feature = layer = None
    gpkg.FlushCache()
    gpkg = None


def _write_profile(folder, xyz, crs, minimum, cancel):
    horizontal, spatial = 0., 0.
    start, end = xyz[0][2], xyz[-1][2]
    with (folder / 'Perfil_D8.csv').open('w', newline='', encoding='utf-8-sig') as file:
        writer = csv.writer(file, delimiter=';')
        writer.writerow(('Distancia_horizontal_m', 'X_ETRS89_UTM30N_m', 'Y_ETRS89_UTM30N_m',
                         'Cota_m', 'Desnivel_desde_inicio_m'))
        previous = xyz[0]
        for i, point in enumerate(xyz):
            if i % 4096 == 0:
                _check(cancel)
            horizontal += math.dist(point[:2], previous[:2])
            spatial += math.dist(point, previous)
            writer.writerow(f'{v:.3f}'.replace('.', ',') for v in (horizontal, *point, point[2] - start))
            previous = point
    fields = [('nombre', ogr.OFTString), ('sentido', ogr.OFTString), ('vertices', ogr.OFTInteger)]
    fields.extend((f, ogr.OFTReal) for f in ('longitud_m', 'long_3d_m', 'z_inicio_m', 'z_fin_m',
                                           'desnivel_m', 'pend_pct', 'umbral_m2'))
    values = ('Perfil longitudinal D8', 'Cabecera a cierre', len(xyz), horizontal, spatial,
              start, end, end - start, 100 * (end - start) / horizontal, minimum)
    _lines(folder / 'Perfil_D8.gpkg', 'Perfil_D8', crs, fields, [(xyz, values)], z=True)


def build_hydrology(dem_path, polygon_wkb, outlet_xy, folder, cancel=lambda: False,
                    progress=lambda pct: None, *, step=_STEP):
    """Build the isolated drainage outputs inside the caller's fresh staging folder.

    All returned grids match the full original GeoTIFF. Directions use standard
    Esri codes, zero at the terminal and outside the supplied boolean mask.
    """
    _check(cancel)
    heights, gt, crs, mask, outlet = _inputs(dem_path, polygon_wkb, outlet_xy, cancel, step)
    progress(5)
    flow = _directions(heights, mask, outlet, cancel, lambda p: progress(5 + .55 * p))
    counts = _flow_accumulation_data(flow, mask, cancel, lambda p: progress(60 + 25 * p))
    count = int(mask.sum())
    cell_area = step * step
    suffix = f'{step:g}m'
    if counts[outlet] != count:
        raise ValueError('El área aportante al cierre no coincide con la divisoria rasterizada.')
    threshold = math.ceil(count * INITIAL_BASIN_FRACTION)
    orders, indices, segments = _streams(flow, counts, threshold, cancel, step)
    progress(90)
    _check(cancel)
    root = Path(folder)
    network = root / f'Drenaje_D8_{suffix}.gpkg'
    water = root / 'Hidrologia'
    if network.exists() or water.exists():
        raise FileExistsError('Ya existe una exportación de drenaje en esta carpeta.')
    water.mkdir(parents=True)
    _write_raster(water / f'Direccion_D8_{suffix}.tif', flow, gt, crs, mask)
    _check(cancel)
    _write_raster(water / f'Acumulacion_D8_{suffix}.tif', counts, gt, crs, mask)
    progress(94)
    width = mask.shape[1]

    def xy(i):
        row, col = divmod(i, width)
        return gt[0] + step * (col + .5), gt[3] - step * (row + .5)

    def lines():
        # As in the supplied reference package links are stored from bottom to top.
        for link, downstream, order, length, cells in segments:
            _check(cancel)
            yield (map(xy, reversed(cells)), (link, downstream, order, length, threshold * cell_area))

    fields = [('LINKNO', ogr.OFTInteger), ('DSLINKNO', ogr.OFTInteger),
              ('strmOrder', ogr.OFTInteger), ('long_m', ogr.OFTReal), ('umbral_m2', ogr.OFTReal)]
    _lines(network, 'drenaje', crs, fields, lines())
    path = [xy(i) for i in indices]
    xyz = [(*point, float(heights.flat[i])) for point, i in zip(path, indices)]
    _write_profile(water, xyz, crs, threshold * cell_area, cancel)
    _check(cancel)
    progress(100)
    return dict(mask=mask, directions=flow, accumulation=counts, order=orders,
                outlet=path[-1], outlet_rc=outlet, path=path, threshold=threshold,
                stream_length_m=sum(row[3] for row in segments), stream_count=len(segments),
                network=network, method=_METHOD.replace("5 m", f"{step:g} m"))
