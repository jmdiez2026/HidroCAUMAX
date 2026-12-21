"""GeoTIFF de umbral de escorrentía elegido por el usuario."""
from math import isfinite


def read_external(analysis, path, cancelled, progress):
    from osgeo import gdal, osr
    from .basin_hydrology import basin_raster_mean
    ds = gdal.OpenEx(path, gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    if ds is None:
        raise ValueError('No se puede leer el GeoTIFF seleccionado.')
    if ds.RasterCount != 1 or gdal.DataTypeIsComplex(ds.GetRasterBand(1).DataType):
        raise ValueError('Seleccione un GeoTIFF de una banda con el umbral P₀ en mm.')
    crs = ds.GetSpatialRef()
    expected = osr.SpatialReference()
    expected.ImportFromEPSG(25830)
    if crs is None or not crs.IsSame(expected):
        raise ValueError('El ráster debe estar en ETRS89 / UTM zona 30N (EPSG:25830).')
    gt = ds.GetGeoTransform()
    if not all(map(isfinite, gt)) or gt[1] <= 0 or gt[5] >= 0 or gt[2] or gt[4]:
        raise ValueError('Se requiere una malla sin rotación con el norte arriba.')
    ds = None
    result = basin_raster_mean(analysis, path, statistics=True, cancelled=cancelled, progress=progress)
    if result.get('mean_mm') is None:
        raise ValueError('No hay valores válidos de P₀ en la cuenca. Compruebe la cobertura y los datos del TIFF.')
    return result
