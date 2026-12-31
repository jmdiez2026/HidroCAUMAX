"""Create independent 3D views, without changing the open basin or map."""
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import tempfile
from uuid import uuid4

from osgeo import gdal, ogr, osr

from . import view3d_dem, view3d_hydro, view3d_imagery, view3d_scene


@dataclass(frozen=True)
class Request:
    title: str
    polygon: bytes            # active analysis outline, ETRS89 / UTM 30N
    outlet: tuple
    resolution: float
    dem_path: str
    candidates: tuple = ()
    drainage: object = None
    images: tuple = ()
    online: bool = True
    view_resolution: float = 5.
    use_outlet_minimum: bool = False


def _feature(layer, shape, values):
    f = ogr.Feature(layer.GetLayerDefn())
    f.SetGeometry(shape)
    for name, value in values.items():
        if value is not None:
            f.SetField(name, value)
    if layer.CreateFeature(f) != 0:
        raise OSError('No se pudo copiar la capa ' + layer.GetName())


def _boundary(path, polygon, request, outlet):
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(25830)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    dst = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
    layer = dst.CreateLayer('divisoria', crs, polygon.GetGeometryType())
    attributes = dict(AREA_KM2=polygon.GetArea()/1e6, RES_M=request.resolution,
                      X_CIERRE=request.outlet[0], Y_CIERRE=request.outlet[1])
    for name in attributes:
        layer.CreateField(ogr.FieldDefn(name, ogr.OFTReal))
    _feature(layer, polygon, attributes)
    layer = dst.CreateLayer('cierre', crs, ogr.wkbPoint)
    layer.CreateField(ogr.FieldDefn('origen', ogr.OFTString))
    for label, point in (('Análisis', request.outlet), (f'MDT {request.view_resolution:g} m', outlet)):
        geom = ogr.Geometry(ogr.wkbPoint)
        geom.AddPoint_2D(*point)
        _feature(layer, geom, {'origen': label})
    layer = dst = None


def _copy_network(path, snapshot, cancel):
    """Preserve the active network separately, including Z values and attributes."""
    if not snapshot:
        return False
    rows = snapshot.get('features')
    if rows is not None and not rows:
        return False  # A clipped network may be empty even if the source still exists.
    if rows is None:
        source = snapshot.get('network_path')
        if not source or not Path(source).is_file():
            return False
        ds = gdal.VectorTranslate(str(path), str(source), format='GPKG')
        if ds is None:
            raise OSError('No se pudo copiar la red de drenaje activa.')
        ds = None
        return True
    from .drainage_layers import _snapshot_fields
    types = {'int': ogr.OFTInteger, 'int64': ogr.OFTInteger64, 'real': ogr.OFTReal, 'str': ogr.OFTString}
    src = osr.SpatialReference()
    if src.ImportFromWkt(snapshot['network_crs_wkt']) != 0:
        raise ValueError('Falta el sistema de referencia de la red de drenaje.')
    dst = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
    layer = dst.CreateLayer('red_activa', src, ogr.wkbUnknown, options=['FID=hc_fid'])
    for field in _snapshot_fields(snapshot):
        if layer.CreateField(ogr.FieldDefn(field['name'], types[field['type']])) != 0:
            raise OSError('No se pudo guardar un atributo de la red activa.')
    layer.StartTransaction()
    try:
        for i, record in enumerate(rows):
            if i % 256 == 0 and cancel():
                raise InterruptedError()
            _feature(layer, ogr.CreateGeometryFromWkb(bytes(record['wkb'])), record['attributes'])
        if layer.CommitTransaction() != 0:
            raise OSError('No se pudo guardar la red activa.')
    except Exception:
        layer.RollbackTransaction()
        raise
    finally:
        layer = dst = None
    return True


def _vertices(geometry):
    # Only for camera framing. The GeoPackage always keeps the complete polygon.
    if geometry.GetPointCount():
        for i in range(geometry.GetPointCount()):
            yield geometry.GetPoint_2D(i)
    for i in range(geometry.GetGeometryCount()):
        yield from _vertices(geometry.GetGeometryRef(i))


def generate(request, root, cancel=lambda: False, progress=lambda value, text: None):
    """Build in a private folder, then publish the complete scene in one rename."""
    def stage(start, span, text):
        def report(value):
            if cancel():
                raise InterruptedError()
            progress(min(100, start+int(value*span/100)), text)
        report(0)
        return report

    stage(0, 0, 'Preparando la divisoria…')
    root = Path(root)
    root.mkdir(exist_ok=True, parents=True)
    polygon = ogr.CreateGeometryFromWkb(request.polygon)
    if (polygon is None or polygon.IsEmpty() or not polygon.IsValid() or
            ogr.GT_Flatten(polygon.GetGeometryType()) not in (ogr.wkbPolygon, ogr.wkbMultiPolygon)):
        raise ValueError('La Vista 3D necesita una divisoria poligonal válida.')
    minx, maxx, miny, maxy = polygon.GetEnvelope()
    name = datetime.now().strftime('Cuenca_%Y%m%d_%H%M%S_') + uuid4().hex[:6]
    dest = root / name
    with tempfile.TemporaryDirectory(dir=root, prefix='.preparando-') as tmp:
        folder = Path(tmp) / 'vista'
        folder.mkdir()
        dem = view3d_dem.prepare_dem(
            folder / f'MDT_{request.view_resolution:g}m.tif', None, request.dem_path, (minx, miny, maxx, maxy),
            cancelled=cancel, progress=stage(0, 22, f'Preparando el MDT de {request.view_resolution:g} × {request.view_resolution:g} m…'),
            candidates=request.candidates, cache_dir=root / 'Cache' / 'MDT', online=request.online, step=request.view_resolution)
        ds = gdal.Open(str(dem))
        grid = dict(width=ds.RasterXSize, height=ds.RasterYSize, gt=ds.GetGeoTransform(),
                    wkt=ds.GetProjection())
        ds = None
        hydro = view3d_hydro.build_hydrology(
            dem, request.polygon, request.outlet, folder, cancel,
            stage(22, 24, f'Calculando la red D8 y el perfil longitudinal a {request.view_resolution:g} m…'), step=request.view_resolution)
        _boundary(folder / 'Divisoria.gpkg', polygon, request, hydro['outlet'])
        copied = _copy_network(folder / 'Drenaje_original.gpkg', request.drainage, cancel)
        imagery = view3d_imagery.prepare(
            grid, folder, cancel, stage(46, 34, 'Preparando la ortofoto y las imágenes de satélite…'),
            files=request.images, online=request.online, cache=root / 'Cache' / 'Imagenes')
        outline = list(_vertices(polygon.SimplifyPreserveTopology(request.view_resolution/2)))
        if not outline:
            raise ValueError('La divisoria no tiene vértices para encuadrar la cuenca.')
        metrics = view3d_scene.write_scene(
            folder / 'Vista_3D.html', dem, hydro, imagery, request.title, outline, polygon.GetArea(),
            cancel, stage(80, 19, 'Generando el visor 3D sin conexión…'),
            use_outlet_minimum=request.use_outlet_minimum)
        metrics.update(originalResolution=request.resolution, originalNetwork=copied,
                       originalOutlet=request.outlet, crs='EPSG:25830', pixelSizeMetres=request.view_resolution)
        (folder / 'Vista_3D.json').write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2, allow_nan=False, default=lambda n: n.item()),
            encoding='utf-8')
        stage(100, 0, 'Abriendo la Vista 3D…')
        folder.rename(dest)
    return dest / 'Vista_3D.html'
