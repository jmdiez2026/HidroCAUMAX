"""GDAL view that masks the fringe without changing the exported TIFF."""
from pathlib import Path
from uuid import uuid4

from osgeo import gdal, ogr, osr


def build_buffer_view(path, geometry_wkb, basin_crs_wkt):
    from .boundary_layers import storage_directory
    from .po_clip import _reference

    source = gdal.Open(str(path), gdal.GA_ReadOnly)
    if source is None or source.RasterCount != 1:
        raise ValueError('No se pudo leer el GeoTIFF del recorte con franja.')
    projection = source.GetProjectionRef()
    basin_crs = _reference(basin_crs_wkt, 'divisoria activa')
    raster_crs = _reference(projection, 'recorte hidrológico')
    geometry = ogr.CreateGeometryFromWkb(bytes(geometry_wkb))
    if geometry is None or geometry.IsEmpty() or not geometry.IsValid():
        raise ValueError('La divisoria de la vista del recorte no es válida.')
    if not basin_crs.IsSame(raster_crs):
        if geometry.Transform(osr.CoordinateTransformation(basin_crs, raster_crs)) != 0:
            raise ValueError('No se pudo proyectar la máscara de la divisoria en el recorte.')
    vector = ogr.GetDriverByName('Memory').CreateDataSource('')
    layer = vector.CreateLayer('divisoria', srs=raster_crs)
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(geometry)
    if layer.CreateFeature(feature) != 0:
        raise ValueError('No se pudo preparar la máscara de visualización.')
    folder = Path(storage_directory()) / 'vistas_recortes'
    folder.mkdir(parents=True, exist_ok=True)
    stem = 'vista_' + uuid4().hex
    mask_path, view_path = folder / (stem + '_alfa.tif'), folder / (stem + '.vrt')
    mask = view = None
    try:
        mask = gdal.GetDriverByName('GTiff').Create(
            str(mask_path), source.RasterXSize, source.RasterYSize, 1, gdal.GDT_Byte,
            options=['COMPRESS=LZW'])
        if mask is None:
            raise ValueError('No se pudo crear la máscara de visualización del recorte.')
        mask.SetGeoTransform(source.GetGeoTransform())
        mask.SetProjection(projection)
        mask.GetRasterBand(1).Fill(0)
        if gdal.RasterizeLayer(mask, [1], layer, burn_values=[255]) != 0:
            raise ValueError('No se pudo rasterizar la divisoria para la vista de QGIS.')
        mask = None
        view = gdal.BuildVRT(str(view_path), [str(Path(path).absolute()), str(mask_path)],
                            options=gdal.BuildVRTOptions(separate=True))
        if view is None or view.RasterCount != 2:
            raise ValueError('No se pudo preparar la vista de la capa con franja.')
        band = source.GetRasterBand(1)
        data = view.GetRasterBand(1)
        if band.GetScale() is not None:
            data.SetScale(band.GetScale())
        if band.GetOffset() is not None:
            data.SetOffset(band.GetOffset())
        data.SetUnitType(band.GetUnitType())
        view.GetRasterBand(2).SetColorInterpretation(gdal.GCI_AlphaBand)
        view.FlushCache()
        return view_path, mask_path
    except Exception:
        view = mask = None
        view_path.unlink(missing_ok=True)
        mask_path.unlink(missing_ok=True)
        raise
