"""GDAL view that masks the fringe without changing the exported TIFF."""
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

from osgeo import gdal, ogr, osr


def buffer_view_identity(path):
    """Identify a generated VRT independently of caches GDAL writes on close."""
    limit = 64 * 1024
    try:
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            return None
        contents = raw.decode('utf-8-sig')
        if '<!' in contents:
            return None
        root = ET.fromstring(contents)
    except (OSError, UnicodeDecodeError, ET.ParseError):
        return None
    bands = root.findall('VRTRasterBand')
    if (root.tag != 'VRTDataset' or len(bands) != 2 or bands[1].get('band') != '2'
            or bands[1].findtext('ColorInterp') != 'Alpha'):
        return None
    for band in bands:
        for histogram in band.findall('Histograms'):
            band.remove(histogram)
        # GDAL may omit an empty unit when it saves cached statistics.
        for unit in band.findall('UnitType'):
            if not unit.text:
                band.remove(unit)
        for metadata in band.findall('Metadata'):
            if metadata.get('domain'):
                continue
            for entry in metadata.findall('MDI'):
                if entry.get('key', '').startswith('STATISTICS_'):
                    metadata.remove(entry)
            if not len(metadata):
                band.remove(metadata)
    # The alpha source's optional properties are derived from its GeoTIFF.
    # Source filenames, bands, windows and other VRT settings remain checked.
    for source in bands[1].findall('SimpleSource') + bands[1].findall('ComplexSource'):
        for properties in source.findall('SourceProperties'):
            source.remove(properties)
    for element in root.iter():
        if element.text and not element.text.strip():
            element.text = None
        if element.tail and not element.tail.strip():
            element.tail = None
    xml = ET.canonicalize(ET.tostring(root, encoding='unicode'))
    return sha256(xml.encode('utf-8')).hexdigest()


def _rasterize_basin_mask(mask, geometry_wkb, basin_crs_wkt, *, all_touched=False):
    from .po_clip import _reference

    basin_crs = _reference(basin_crs_wkt, 'divisoria activa')
    raster_crs = _reference(mask.GetProjectionRef(), 'recorte hidrológico')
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
    mask.GetRasterBand(1).Fill(0)
    options = ['ALL_TOUCHED=TRUE'] if all_touched else []
    if gdal.RasterizeLayer(mask, [1], layer, burn_values=[255], options=options) != 0:
        raise ValueError('No se pudo rasterizar la divisoria del recorte.')


def basin_cell_mask(grid, geometry_wkb, basin_crs_wkt, *, all_touched=False):
    """Use the same cell centres for reference values and for hiding the buffer."""
    height, width = grid.valid.shape
    mask = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Byte)
    if mask is None:
        raise ValueError('No se pudo crear la máscara de la divisoria.')
    mask.SetGeoTransform(grid.transform)
    mask.SetProjection(grid.crs_wkt)
    _rasterize_basin_mask(mask, geometry_wkb, basin_crs_wkt, all_touched=all_touched)
    cells = mask.ReadAsArray()
    if cells is None:
        raise ValueError('No se pudieron leer las celdas dentro de la divisoria.')
    return cells != 0


def build_buffer_view(path, geometry_wkb, basin_crs_wkt, *, all_touched=False):
    from .boundary_layers import storage_directory

    source = gdal.Open(str(path), gdal.GA_ReadOnly)
    if source is None or source.RasterCount != 1:
        raise ValueError('No se pudo leer el GeoTIFF del recorte con franja.')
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
        mask.SetProjection(source.GetProjectionRef())
        _rasterize_basin_mask(mask, geometry_wkb, basin_crs_wkt, all_touched=all_touched)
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
        unit = band.GetUnitType()
        if unit:
            data.SetUnitType(unit)
        view.GetRasterBand(2).SetColorInterpretation(gdal.GCI_AlphaBand)
        view.FlushCache()
        return view_path, mask_path
    except Exception:
        view = mask = None
        view_path.unlink(missing_ok=True)
        mask_path.unlink(missing_ok=True)
        raise
