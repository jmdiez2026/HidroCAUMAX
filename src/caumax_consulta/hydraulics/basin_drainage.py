"""Build Tool 13's directed axes from the exact cells of a delineated basin."""
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal, ogr

from .. import basin
from ..crop_buffer_view import _rasterize_basin_mask
from ..dem_hydrology import _flow_accumulation_data
from ..drainage_threshold import recommended_threshold
from ..free_basin_products import _feature, _layer, _streams
from ..grid import cell_at_point


def build_network(analysis, dem, directions, directory, cancelled, progress):
    basin._check_cancel(cancelled)
    flow = basin._open_raster(directions, 'direcciones D8')
    terrain = basin._open_raster(dem, 'MDT')
    try:
        transform, crs = basin._aligned(flow, terrain, same_dimensions=False)
        x, dx, _, y, _, dy = transform
        cols, rows = flow.RasterXSize, flow.RasterYSize
        outlet = cell_at_point(analysis.outlet_x, analysis.outlet_y, x, y + rows * dy,
                               x + cols * dx, y, cols, rows)
        if (analysis.touches_boundary or outlet.width != analysis.cell_width
                or outlet.height != analysis.cell_height
                or math.dist((outlet.x, outlet.y), (analysis.outlet_x, analysis.outlet_y)) > 1e-6):
            raise ValueError('El cierre y la resolución no corresponden a una divisoria D8 completa.')
        band = flow.GetRasterBand(1)
        mask, window, count, edge, main_path, _ = basin._visit_upstream(
            band, outlet.row, outlet.col, cancelled,
            lambda n: progress(min(35., 35. * n / max(1, analysis.cell_count))),
            path_cell_size=(outlet.width, outlet.height))
        col, row, width, height = window
        if (edge or count != analysis.cell_count or len(main_path) < 2
                or col + width > terrain.RasterXSize or row + height > terrain.RasterYSize):
            raise ValueError('El MDT y las direcciones D8 no reproducen la cuenca guardada.')
        local = (x + col * dx, dx, 0., y + row * dy, 0., dy)
        outline = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Byte)
        outline.SetGeoTransform(local)
        outline.SetProjection(crs.ExportToWkt())
        _rasterize_basin_mask(outline, analysis.geometry_wkb, analysis.crs_wkt)
        inside = mask != 0
        if not np.array_equal(outline.ReadAsArray() != 0, inside):
            raise ValueError('La divisoria no coincide con las celdas que aportan al cierre en el D8.')
        data = basin._read(band, *window)
        band = None
        outline = None
    finally:
        flow = terrain = None

    counts = _flow_accumulation_data(data, inside, cancelled, lambda fraction: progress(35. + 55. * fraction))
    closure = (outlet.row - row, outlet.col - col)
    threshold = round(recommended_threshold(analysis.area_m2, -dx * dy) / (-dx * dy))
    # Store every axis in the downstream direction. The uninterrupted main
    # course lets Tool 13 place sections across successive confluences.
    points = [(local[0] + (c - col + .5) * dx, local[3] + (r - row + .5) * dy)
              for r, c, _ in reversed(main_path)]
    course = set(points)
    target = Path(directory) / 'red_d8_cuenca.gpkg'
    with TemporaryDirectory(dir=directory, prefix='.d8_hidraulica_') as temporary:
        staged = Path(temporary) / target.name
        dataset = ogr.GetDriverByName('GPKG').CreateDataSource(str(staged))
        if dataset is None:
            raise OSError('No se pudo crear la red D8 para Hidráulica.')
        network = None
        try:
            network = _layer(dataset, 'red_d8', crs, ogr.wkbLineString, ('principal',))
            main = ogr.Geometry(ogr.wkbLineString)
            for px, py in points:
                main.AddPoint_2D(px, py)
            _feature(network, main, 1)
            for line, _ in _streams(data, counts, threshold, closure, local, cancelled):
                branch = [(p[0], p[1]) for p in line.GetPoints()]
                join = next((i for i, point in enumerate(branch) if point in course), len(branch))
                if join == 0:
                    continue
                tributary = ogr.Geometry(ogr.wkbLineString)
                for px, py in branch[:join + 1]:
                    tributary.AddPoint_2D(px, py)
                _feature(network, tributary, 0)
            if network.SyncToDisk() != ogr.OGRERR_NONE:
                raise OSError('No se pudo guardar la red D8 para Hidráulica.')
        finally:
            network = dataset = None
        basin._check_cancel(cancelled)
        staged.rename(target)
    progress(100.)
    return target
