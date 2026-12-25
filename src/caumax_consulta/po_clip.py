"""Lossless-grid Po clipping to the current computed watershed polygon.

Never edits the native CAUMAX Po raster or any other official source. The
clipped GeoTIFF has the original pixel alignment and NoData outside the basin.
"""
import math
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

from osgeo import gdal, ogr, osr
from qgis.core import QgsTask
from .map_canvas import register_layer


PO_EXPORT_FILENAME = 'Umbral Escorrentia Po.tif'
BUFFER_DISTANCE_M = 1000
IMPROVED_BUFFER_DISTANCE_M = 500


def reference_crop_buffer(cell_width, cell_height, *, fine=False):
    """Metres for reference-layer crops; fine rule uses the coarser cell axis."""
    from math import isfinite
    size = max(float(cell_width), float(cell_height))
    if not all(isfinite(float(v)) and float(v) > 0 for v in (cell_width, cell_height)):
        raise ValueError("Resolucion de MDT no valida.")
    if fine and size < 2 - 1e-6:
        return 10
    if fine and abs(size - 2) <= 1e-6:
        return 20
    if size < 500 - 1e-6:
        return IMPROVED_BUFFER_DISTANCE_M
    if all(abs(float(v) - 500) < 1e-6 for v in (cell_width, cell_height)):
        return BUFFER_DISTANCE_M
    return 0
BUFFER_METADATA = 'HIDROCAUMAX_BUFFER_M'
CLIP_PATH_PROPERTY = 'HidroCAUMAX/hydrology_clip_path'
BUFFER_BAND_PROPERTY = 'HidroCAUMAX/hydrology_buffer_band'
BUFFER_METRES_PROPERTY = 'HidroCAUMAX/hydrology_buffer_metres'
CLIP_VIEW_FILES_PROPERTY = 'HidroCAUMAX/hydrology_clip_view_files'
K_RENDERER_METADATA = 'HIDROCAUMAX_K_RENDERER_XML'
PO_KINDS = ('po', 'po500', 'po_internal')
SOIL_METHOD_METADATA = 'HIDROCAUMAX_SOIL_METHOD'
SOIL_METHOD_PROPERTY = 'HidroCAUMAX/soil_method'


def internal_po_layer_name(land_cover, method):
    soil = {'igme': 'IGME', 'hysogs': 'HYSOGs'}.get(method)
    return 'HidroCAUMAX · Umbral Po interno ' + land_cover + (f'-{soil}' if soil else '')


def po_filename_for_grid(filename, raster_path):
    """Include the pixel size for published and computed P₀ grids."""
    try:
        dataset = gdal.Open(str(raster_path), gdal.GA_ReadOnly)
    except RuntimeError:
        return filename
    if dataset is None:
        return filename
    reference = dataset.GetSpatialRef()
    transform = dataset.GetGeoTransform(can_return_null=True)
    if reference is None or not reference.IsProjected() or transform is None:
        return filename
    units = reference.GetLinearUnits()
    width = math.hypot(transform[1], transform[4]) * units
    height = math.hypot(transform[2], transform[5]) * units
    internal = dataset.GetMetadataItem('HIDROCAUMAX_PRODUCT') in ('INTERNAL_PO', 'PO_INTERNAL_CLIP')
    for metres in ((0.5, 2, 5, 25, 500) if internal else (100, 500)):
        if all(math.isclose(side, metres, rel_tol=0, abs_tol=1e-6) for side in (width, height)):
            path = Path(filename)
            suffix = f'_{metres}x{metres}'
            stem = path.stem.removesuffix('_100x100').removesuffix('_500x500')
            return path.with_name(stem + suffix + path.suffix).name
    return filename


def crop_buffer_metres(dataset):
    """Keep recognising the buffer on GeoTIFFs created by earlier versions."""
    try:
        return max(0, int(dataset.GetMetadataItem(BUFFER_METADATA) or 0))
    except ValueError:
        return 0


def suggested_pd_export_filename(period):
    """Name the export using the return period of the clipped raster."""
    return f'Pd-T{period:d}.tif'


def _reference(wkt, label):
    reference = osr.SpatialReference()
    if not wkt or reference.ImportFromWkt(str(wkt)) != 0:
        raise ValueError('CRS no válido: ' + label)
    reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return reference


def basin_clip_fingerprint(geometry_wkb, basin_crs_wkt):
    """Same identity as basin_hydrology.basin_fingerprint, without QGIS I/O."""
    digest = hashlib.sha256()
    for part in (bytes(geometry_wkb), str(basin_crs_wkt).encode('utf-8')):
        digest.update(len(part).to_bytes(8, 'big'))
        digest.update(part)
    return digest.hexdigest()


def clip_po_to_basin(source_path, geometry_wkb, basin_crs_wkt, destination,
                     *, cancelled=lambda: False, kind='po', buffer_metres=0, buffer_all_touched=False):
    """Clip Po to active watershed without changing pixel centres or values.

    A source-aligned window and a vector cutline retain the native raster grid.
    A buffered crop can retain every pixel intersected by the expanded polygon.
    """
    if kind not in ('po', 'po500', 'po_internal', 'pd', 'k', 'r', 'ccc'):
        raise ValueError('Tipo de capa hidrológica no reconocido.')
    label = {'po': 'P₀', 'po500': 'P₀ MITECO 500 m', 'po_internal': 'P₀ interno HidroCAUMAX', 'pd': 'Pd-T CEDEX', 'k': 'K (I1/Id)', 'r': 'R-USLE', 'ccc': 'Ccc CEDEX'}[kind]
    if cancelled():
        raise InterruptedError(f'Recorte {label} cancelado.')
    source = str(source_path or '').split('|', 1)[0]
    target = Path(destination)
    if not source or not Path(source).is_file():
        raise ValueError('No se encuentra el ráster ' + label + ' utilizado en la consulta.')
    if target.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('El recorte ' + label + ' requiere un archivo GeoTIFF.')
    if not target.parent.is_dir() or target.exists() or target.is_symlink():
        raise ValueError('El archivo de destino ya existe o su carpeta no está disponible.')
    if Path(source).resolve() == target.resolve():
        raise ValueError('El ráster original ' + label + ' no se puede sobrescribir.')

    src = gdal.Open(source, gdal.GA_ReadOnly)
    if src is None or src.RasterCount != 1:
        raise ValueError('El ráster ' + label + ' de origen no es válido.')
    transform = src.GetGeoTransform()
    if (len(transform) != 6 or transform[1] <= 0 or transform[5] >= 0
            or transform[2] != 0 or transform[4] != 0
            or not all(math.isfinite(v) for v in transform)):
        raise ValueError('El ráster ' + label + ' debe tener celdas ortogonales georreferenciadas.')
    source_wkt = src.GetProjectionRef()
    source_crs = _reference(source_wkt, 'ráster ' + label)
    basin_crs = _reference(basin_crs_wkt, 'divisoria activa')
    geom = ogr.CreateGeometryFromWkb(bytes(geometry_wkb))
    if (geom is None or geom.IsEmpty() or not geom.IsValid()
            or ogr.GT_Flatten(geom.GetGeometryType()) not in
            (ogr.wkbPolygon, ogr.wkbMultiPolygon)):
        raise ValueError('La divisoria activa no es un polígono válido.')
    if buffer_metres:
        if not basin_crs.IsProjected() or basin_crs.GetLinearUnits() <= 0:
            raise ValueError('La franja del recorte requiere una divisoria en un CRS proyectado.')
        geom = geom.Buffer(buffer_metres / basin_crs.GetLinearUnits(), 16)
        if geom is None or geom.IsEmpty() or not geom.IsValid():
            raise ValueError('No se pudo construir la franja alrededor de la divisoria.')
    if not basin_crs.IsSame(source_crs):
        if geom.Transform(osr.CoordinateTransformation(basin_crs, source_crs)) != 0:
            raise ValueError('No se ha podido reproyectar la divisoria al CRS de P₀.')
    inverse = gdal.InvGeoTransform(transform)
    if inverse is None:
        raise ValueError('El ráster ' + label + ' no tiene una transformación inversa válida.')
    xmin, xmax, ymin, ymax = geom.GetEnvelope()
    corners = [gdal.ApplyGeoTransform(inverse, x, y)
               for x in (xmin, xmax) for y in (ymin, ymax)]
    left = max(0, math.floor(min(p[0] for p in corners)))
    right = min(src.RasterXSize, math.ceil(max(p[0] for p in corners)))
    top = max(0, math.floor(min(p[1] for p in corners)))
    bottom = min(src.RasterYSize, math.ceil(max(p[1] for p in corners)))
    if left >= right or top >= bottom:
        raise ValueError('La divisoria no intersecta la cobertura de ' + label + '.')
    width, height = right - left, bottom - top
    xmin_out = transform[0] + left * transform[1]
    xmax_out = transform[0] + right * transform[1]
    ymax_out = transform[3] + top * transform[5]
    ymin_out = transform[3] + bottom * transform[5]
    temporary = target.parent / ('.' + target.stem + '_' + uuid4().hex + '.tif')
    try:
        with tempfile.TemporaryDirectory(prefix='hc-po-cutline-') as folder:
            cutline = Path(folder) / 'cuenca.gpkg'
            vector = ogr.GetDriverByName('GPKG').CreateDataSource(str(cutline))
            if vector is None:
                raise ValueError('No se pudo crear la máscara temporal de ' + label + '.')
            lyr = vector.CreateLayer('mascara', srs=source_crs,
                                     geom_type=ogr.wkbMultiPolygon)
            if lyr is None:
                raise ValueError('No se pudo preparar la máscara vectorial.')
            feature = ogr.Feature(lyr.GetLayerDefn())
            if ogr.GT_Flatten(geom.GetGeometryType()) == ogr.wkbPolygon:
                geom = ogr.ForceToMultiPolygon(geom)
            feature.SetGeometry(geom)
            if lyr.CreateFeature(feature) != 0:
                raise ValueError('No se pudo generar la divisoria de recorte.')
            feature = lyr = vector = None
            if cancelled():
                raise InterruptedError(f'Recorte {label} cancelado.')
            options = gdal.WarpOptions(
                format='GTiff', outputBounds=(xmin_out, ymin_out, xmax_out, ymax_out),
                width=width, height=height, dstSRS=source_wkt, resampleAlg='near',
                cutlineDSName=str(cutline), cutlineLayer='mascara',
                warpOptions=['CUTLINE_ALL_TOUCHED=TRUE'] if kind == 'ccc' or (buffer_all_touched and (buffer_metres or kind in PO_KINDS)) else None,
                dstNodata=-9999., outputType=gdal.GDT_Float64,
                creationOptions=['TILED=YES', 'COMPRESS=LZW'],
                callback=lambda *_: not cancelled())
            result = gdal.Warp(str(temporary), src, options=options)
            if result is None:
                raise InterruptedError('No se ha completado el recorte ' + label + '.')
            result.GetRasterBand(1).SetNoDataValue(-9999.)
            if kind == 'ccc':
                result.GetRasterBand(1).SetUnitType('1')
                for key in ('HIDROCAUMAX_CCC_T', 'HIDROCAUMAX_CCC_RCP',
                            'HIDROCAUMAX_CCC_HORIZON', 'HIDROCAUMAX_CCC_SOURCES',
                            'HIDROCAUMAX_CCC_WEIGHTS', 'HIDROCAUMAX_CCC_DATA_BASIS', 'HIDROCAUMAX_CCC_COVERAGE', 'HIDROCAUMAX_CCC_NOTICE'):
                    value = src.GetMetadataItem(key)
                    if value is not None:
                        result.SetMetadataItem(key, value)
            result.SetMetadataItem('HIDROCAUMAX_PRODUCT', {'po': 'PO_BASIN_CLIP', 'po500': 'PO_BASIN_CLIP', 'po_internal': 'PO_INTERNAL_CLIP', 'pd': 'PD_BASIN_CLIP', 'k': 'K_BASIN_CLIP', 'r': 'R_BASIN_CLIP', 'ccc': 'CCC_BASIN_CLIP'}[kind])
            result.SetMetadataItem('HIDROCAUMAX_SOURCE', source)
            if kind == 'po_internal' and (method := src.GetMetadataItem(SOIL_METHOD_METADATA)):
                result.SetMetadataItem(SOIL_METHOD_METADATA, method)
            result.SetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT',
                                   basin_clip_fingerprint(geometry_wkb, basin_crs_wkt))
            if buffer_metres:
                result.SetMetadataItem(BUFFER_METADATA, str(buffer_metres))
            result.FlushCache()
            result = None
        if cancelled():
            raise InterruptedError(f'Recorte {label} cancelado.')
        verified = gdal.Open(str(temporary), gdal.GA_ReadOnly)
        if verified is None or (verified.RasterXSize, verified.RasterYSize) != (width, height):
            raise ValueError('El TIFF recortado de ' + label + ' no se ha podido validar.')
        expected_transform = (xmin_out, transform[1], 0., ymax_out, 0., transform[5])
        if any(not math.isclose(x, y, rel_tol=0, abs_tol=1e-7)
               for x, y in zip(verified.GetGeoTransform(), expected_transform)):
            raise ValueError('El recorte ha alterado la alineación del original de ' + label + '.')
        verified = None
        os.replace(str(temporary), str(target))
        return target
    finally:
        src = None
        temporary.unlink(missing_ok=True)


def clipped_raster_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def export_clipped_raster(source_path, destination, *, label, expected_sha256=None, renderer_xml=None):
    """Copy the generated raster to the user export folder, never overwrite."""
    source = Path(source_path)
    destination = Path(destination)
    if not source.is_file() or source.is_symlink():
        raise ValueError(f'Primero genera un recorte válido de la capa {label}.')
    if destination.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError(f'La exportación {label} debe ser GeoTIFF.')
    if not destination.parent.is_dir() or destination.exists() or destination.is_symlink():
        raise ValueError('Ya existe el GeoTIFF de destino o la carpeta no está disponible.')
    handle, staging = tempfile.mkstemp(prefix='.po-export-', suffix='.tif',
                                        dir=str(destination.parent))
    os.close(handle)
    staging = Path(staging)
    try:
        shutil.copyfile(source, staging)
        if expected_sha256 is not None:
            if clipped_raster_sha256(staging) != expected_sha256:
                raise ValueError('El TIFF editado ha cambiado y no coincide con los estadísticos guardados.')
        if renderer_xml:
            _store_k_renderer(staging, renderer_xml)
        if os.name == 'nt':
            # Windows rename is atomic and refuses an existing destination.
            os.rename(staging, destination)
        else:
            os.link(staging, destination)
        return destination
    finally:
        staging.unlink(missing_ok=True)


def export_po_clip(source_path, destination, *, expected_sha256=None):
    return export_clipped_raster(source_path, destination, label='P₀', expected_sha256=expected_sha256)


def export_pd_clip(source_path, destination, *, expected_sha256=None):
    """Export a completed CEDEX rainfall GeoTIFF without changing its cells."""
    return export_po_clip(source_path, destination, expected_sha256=expected_sha256)


def inspect_clipped_raster(path, kind, source_path, *, fingerprint=None):
    """Check a saved clipped TIFF before restoring it, without modifying it.

    A JSON path is a reference, never proof that the original file still
    exists or that it is the product produced by HidroCAUMAX.
    """
    if kind not in ('po', 'po500', 'po_internal', 'pd', 'k', 'r', 'ccc'):
        raise ValueError('Tipo de recorte desconocido.')
    file = Path(path)
    if (file.suffix.lower() not in ('.tif', '.tiff')
            or not file.is_file() or file.is_symlink()):
        raise FileNotFoundError('El ráster recortado no se encuentra: ' + str(file))
    dataset = gdal.Open(str(file), gdal.GA_ReadOnly)
    try:
        if dataset is None or dataset.RasterCount != 1:
            raise ValueError('El ráster recortado guardado no es válido.')
        product = {'po': 'PO_BASIN_CLIP', 'po500': 'PO_BASIN_CLIP', 'po_internal': 'PO_INTERNAL_CLIP', 'pd': 'PD_BASIN_CLIP', 'k': 'K_BASIN_CLIP', 'r': 'R_BASIN_CLIP', 'ccc': 'CCC_BASIN_CLIP'}[kind]
        if dataset.GetMetadataItem('HIDROCAUMAX_PRODUCT') != product:
            raise ValueError('El TIFF guardado no corresponde al recorte solicitado.')
        if dataset.GetMetadataItem('HIDROCAUMAX_SOURCE') != str(source_path):
            raise ValueError('El recorte no procede del ráster original indicado.')
        if (fingerprint is not None
                and dataset.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT') != fingerprint):
            raise ValueError('El ráster recortado pertenece a otra divisoria.')
        if dataset.RasterXSize < 1 or dataset.RasterYSize < 1:
            raise ValueError('El recorte guardado carece de datos espaciales.')
    finally:
        dataset = None
    return file


def retain_latest_clip(project, kind, layer_id):
    """Keep the latest plugin-owned preview of this hydrological product."""
    project.removeMapLayers([
        layer.id() for layer in project.mapLayers().values()
        if layer.id() != layer_id and layer.customProperty('HidroCAUMAX/hydrology_clipped') == kind
        and (kind not in PO_KINDS or not removable_clip(layer))
    ])


def clip_layer_path(layer):
    return Path(layer.customProperty(CLIP_PATH_PROPERTY) or layer.source().split('|', 1)[0])


def removable_clip(layer):
    """Only detach the same provider we published, never a reassigned or open editor."""
    views = layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])
    expected = Path(views[0]) if views else clip_layer_path(layer)
    if Path(layer.source().split('|', 1)[0]) != expected:
        return 'La capa ha cambiado de origen. Se conserva en QGIS.'
    provider = layer.dataProvider()
    if layer.isEditable() or (provider is not None and provider.isEditable()):
        return 'Finaliza la edición del ráster antes de retirar el recorte.'
    return ''


def track_portable_po_crops(dialog, bundle, layers, project):
    """Only claim disposable copies extracted into this portable project's own folder.

    The saved map may provide a materialised two-band TIFF instead of the
    on-the-fly VRT, or the latter may have been reconstructed before the map.
    In both cases the calculation, the original archive and exports stay intact.
    """
    from .generated_cleanup import _plain_file, register_dataset

    root = bundle.folder.resolve() / 'datos'
    for path, file in bundle.po_previews:
        if (not _plain_file(file) or file.resolve().parent.parent != root
                or file.suffix.lower() not in ('.tif', '.tiff')):
            continue
        register_dataset(file, project)
        dialog._retirable_crops.setdefault(path, {}).update(tracked_crop_files(file, None, project))
    for info, layer in zip(bundle.map_data['layers'], layers):
        kind = info['properties'].get('HidroCAUMAX/hydrology_clipped')
        if kind not in PO_KINDS or not info.get('clip_path'):
            continue
        path, view = Path(info['clip_path']), Path(info['path'])
        if (path == view or (path, view) not in bundle.po_previews
                or clip_layer_path(layer) != path):
            continue
        if Path(layer.source().split('|', 1)[0]) == view:
            layer.setCustomProperty(CLIP_VIEW_FILES_PROPERTY, [str(view)])


def tracked_crop_files(path, layer, project, *, views_only=False):
    """Record only the exact, registered files from a newly created crop."""
    from .crop_buffer_view import buffer_view_identity
    from .generated_cleanup import _family, _plain_file, _registry

    registered = _registry(project)
    views = layer.customProperty(CLIP_VIEW_FILES_PROPERTY, []) if layer is not None else ()
    paths = views if views_only else (path, *views)
    result = {}
    for candidate in paths:
        for file in _family(Path(candidate)):
            if not _plain_file(file):
                continue
            name = str(file.resolve())
            if name in registered:
                identity = buffer_view_identity(file) if file.suffix.lower() == '.vrt' else None
                result[name] = (registered[name], identity)
    return result


def _vrt_uses_crop(path, files):
    """Keep the TIFF when a live VRT's dependencies cannot be read."""
    from .generated_cleanup import _plain_file

    pending = [path]
    checked = set()
    while pending:
        candidate = pending.pop().absolute()
        name = str(candidate.resolve())
        if name in files:
            return True
        if candidate.suffix.lower() != '.vrt' or name in checked:
            continue
        checked.add(name)
        if not _plain_file(candidate):
            return True
        dataset = gdal.Open(str(candidate), gdal.GA_ReadOnly)
        if dataset is None:
            return True
        dependencies = dataset.GetFileList()
        dataset = None
        if not dependencies:
            return True
        for dependency in dependencies:
            reference = Path(dependency)
            pending.append(reference if reference.is_absolute() else candidate.parent / reference)
    return False


def retire_crop_files(files, project):
    """Remove a checked working family once no layer uses any of its files."""
    from .generated_cleanup import _matches_reviewed_file, _protected_sources, _registry, _save_registry

    try:
        if not files or files.keys() & _protected_sources(project):
            return
        for layer in project.mapLayers().values():
            source = layer.source().split('|', 1)[0]
            clip = layer.customProperty(CLIP_PATH_PROPERTY, '')
            if any(name and str(Path(name).resolve()) in files for name in (source, clip)):
                return
            if layer.providerType() == 'gdal' and source and _vrt_uses_crop(Path(source), files):
                return
        registry = _registry(project)
        if any(registry.get(name) != stamp or Path(name).stat().st_nlink != 1
               or not _matches_reviewed_file(Path(name), stamp, identity)
               for name, (stamp, identity) in files.items() if Path(name).exists()):
            return
        # Release the view before removing the TIFFs it depends on.
        for name in sorted(files, key=lambda item: Path(item).suffix != '.vrt'):
            try:
                Path(name).unlink(missing_ok=True)
            except OSError:
                break
            registry.pop(name, None)
        _save_registry(project, registry)
    except (OSError, ValueError, RuntimeError):
        return


def discard_crop_output(path, layer=None, project=None):
    """Discard the new output of a failed or stale publication."""
    if path is None:
        return
    if layer is not None:
        files = tracked_crop_files(path, layer, project)
        project.removeMapLayer(layer.id())
        retire_crop_files(files, project)
        return
    from .generated_cleanup import _family, _plain_file
    for file in _family(Path(path)):
        if _plain_file(file):
            try:
                file.unlink(missing_ok=True)
            except OSError:
                pass


def set_buffer_visible(layer, visible):
    band = layer.customProperty(BUFFER_BAND_PROPERTY, 0)
    renderer = layer.renderer()
    if band and renderer is not None:
        # A mask-only Po view has no buffered pixels to reveal.
        has_fringe = (layer.customProperty('HidroCAUMAX/hydrology_clipped') not in PO_KINDS
                      or bool(layer.customProperty(BUFFER_METRES_PROPERTY, 0)))
        renderer.setAlphaBand(-1 if visible and has_fringe else int(band))
        layer.triggerRepaint()


def raster_renderer_xml(layer):
    """Keep the renderer, classes and transparency without a source/provider path."""
    from qgis.PyQt.QtXml import QDomDocument

    if layer is None or layer.renderer() is None:
        return ''
    document = QDomDocument('qgis')
    root = document.createElement('qgis')
    document.appendChild(root)
    pipe = document.createElement('pipe')
    root.appendChild(pipe)
    layer.renderer().writeXml(document, pipe)
    # The second band belongs only to our display VRT. The saved GeoTIFF is
    # single-band; publication reapplies its current buffer mask separately.
    pipe.firstChildElement('rasterrenderer').setAttribute('alphaBand', -1)
    return document.toString()


def _k_renderer_xml(project, source, saved):
    from qgis.core import QgsRasterLayer

    if saved:
        return saved
    if not source:
        return ''
    canonical = lambda name: os.path.normcase(os.path.realpath(str(name).split('|', 1)[0]))
    wanted = canonical(source)
    for candidate in project.mapLayers().values():
        if (isinstance(candidate, QgsRasterLayer) and candidate.isValid()
                and not candidate.customProperty('HidroCAUMAX/hydrology_clipped')
                and canonical(candidate.source()) == wanted):
            return raster_renderer_xml(candidate)
    # Loading the actual source also recovers a palette or a QML supplied by
    # CAUMAX when its layer is not currently present in the project.
    if Path(source).is_file():
        original = QgsRasterLayer(str(source), 'I1/Id original', 'gdal')
        if original.isValid():
            return raster_renderer_xml(original)
    return ''


def _apply_k_renderer(layer, xml):
    from qgis.PyQt.QtXml import QDomDocument
    from qgis.core import QgsMapLayer

    document = QDomDocument()
    valid, *_ = document.setContent(xml)
    if (not valid or document.documentElement().tagName() != 'qgis'
            or document.elementsByTagName('rasterrenderer').count() != 1):
        raise ValueError('La simbología guardada del recorte K no es válida.')
    success, message = layer.importNamedStyle(document, QgsMapLayer.Symbology | QgsMapLayer.Rendering)
    if not success:
        raise ValueError('No se pudo recuperar la simbología original de K: ' + str(message))


def _store_k_renderer(path, xml):
    """Write presentation only into a new private/exported K file."""
    dataset = gdal.Open(str(path), gdal.GA_Update)
    try:
        if dataset is None or dataset.GetMetadataItem('HIDROCAUMAX_PRODUCT') != 'K_BASIN_CLIP':
            raise ValueError('La simbología K solo puede guardarse en su recorte generado.')
        if dataset.GetMetadataItem(K_RENDERER_METADATA) != xml:
            if dataset.SetMetadataItem(K_RENDERER_METADATA, xml) not in (0, None):
                raise ValueError('No se pudo conservar la simbología del recorte K.')
            dataset.FlushCache()
    finally:
        dataset = None


def publish_clipped_raster(path, kind='po', period=None, project=None, *,
                           register_generated=True, replace_previous=True,
                           view_geometry=None, show_buffer=True, style_limits=None,
                           view_mdt_metres=None, soil_method=None):
    """Show a generated or restored TIFF; register only newly generated files.

    A user-chosen exported GeoTIFF reopened from saved JSON must never be
    added to HidroCAUMAX's deletion registry merely by opening it.
    """
    from qgis.core import QgsProject, QgsRasterLayer
    from .generated_cleanup import register_dataset

    if kind not in ('po', 'po500', 'po_internal', 'pd', 'k', 'r', 'ccc') or (kind == 'pd' and period is None):
        raise ValueError('El producto ráster no está identificado.')
    name = ('HidroCAUMAX · Umbral P₀ · Recorte cuenca' if kind == 'po' else
            'HidroCAUMAX · Umbral P₀ MITECO 500 m · Recorte cuenca' if kind == 'po500' else
            internal_po_layer_name('CLC', soil_method) if kind == 'po_internal' else
            'HidroCAUMAX · Torrencialidad K (I1/Id) · Recorte cuenca' if kind == 'k' else
            'HidroCAUMAX · Erosividad R-USLE · Recorte cuenca' if kind == 'r' else
            'HidroCAUMAX · Ccc CEDEX · Recorte cuenca' if kind == 'ccc' else
            f'HidroCAUMAX · Precipitación Pd-T CEDEX T={int(period)} · Recorte cuenca')
    if not Path(path).is_file():
        raise ValueError('QGIS no puede abrir el ráster recortado.')
    dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
    if dataset is None:
        raise ValueError('QGIS no puede abrir el ráster recortado.')
    edited = dataset.GetMetadataItem('HIDROCAUMAX_EDITED') == '1'
    if kind == 'po_internal':
        soil_method = dataset.GetMetadataItem(SOIL_METHOD_METADATA) or soil_method
        name = internal_po_layer_name('CLC', soil_method)
    fingerprint = dataset.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT')
    buffer_metres = crop_buffer_metres(dataset)
    buffered = buffer_metres > 0
    mask_needed = bool(view_geometry is not None and (buffered or kind in PO_KINDS))
    source = dataset.GetMetadataItem('HIDROCAUMAX_SOURCE')
    saved_renderer = dataset.GetMetadataItem(K_RENDERER_METADATA) if kind == 'k' else None
    dataset = None
    project = project or QgsProject.instance()
    renderer_xml = _k_renderer_xml(project, source, saved_renderer) if kind == 'k' else ''
    root = project.layerTreeRoot()
    # Explicit root insertion avoids QGIS' current legend insertion point
    # (often inside the native CAUMAX_CAPAS group).
    # Restoring a saved consultation must never duplicate layers that QGIS
    # already has from a previous opening or a switched resolution.
    for existing in project.mapLayers().values():
        if (isinstance(existing, QgsRasterLayer) and existing.isValid()
                and clip_layer_path(existing).resolve() == Path(path).resolve()
                and (not mask_needed or existing.customProperty(BUFFER_BAND_PROPERTY, 0))
                and (view_mdt_metres is None or
                     existing.customProperty('HidroCAUMAX/po_view_mdt_metres') == float(view_mdt_metres))
                and existing.customProperty('HidroCAUMAX/hydrology_clipped') == kind
                and (kind != 'pd' or
                     existing.customProperty('HidroCAUMAX/return_period') == int(period))):
            existing_node = project.layerTreeRoot().findLayer(existing.id())
            if existing_node is not None:
                if kind == 'po_internal' and soil_method:
                    existing.setCustomProperty(SOIL_METHOD_PROPERTY, soil_method)
                    if existing.name().startswith(('HidroCAUMAX · Umbral P₀ interno',
                                                   'HidroCAUMAX · Umbral Po interno CLC')):
                        existing.setName(name + ' · Editado' if edited else name)
                if kind in PO_KINDS:
                    existing.setCustomProperty(BUFFER_METRES_PROPERTY, buffer_metres)
                if edited:
                    existing.setCustomProperty('HidroCAUMAX/hydrology_edited', True)
                if fingerprint:
                    existing.setCustomProperty('HidroCAUMAX/hydrology_basin_fingerprint', fingerprint)
                if kind in PO_KINDS:
                    from .po_layer_group import place
                    existing_node = place(project, existing)
                elif existing_node.parent() != root:
                    old_parent = existing_node.parent()
                    moved = existing_node.clone()
                    root.insertChildNode(0, moved)
                    old_parent.removeChildNode(existing_node)
                    existing_node = moved
                existing_node.setItemVisibilityChecked(True)
                existing_node.setExpanded(False)  # Keep P₀ / Pd-T legend folded.
                if renderer_xml:
                    _apply_k_renderer(existing, renderer_xml)
                elif kind == 'r':
                    from .basin_erosivity import apply_erosivity_style
                    apply_erosivity_style(existing, limits=style_limits)
                elif kind == 'ccc':
                    from .climate_cedex_style import apply_ccc_style
                    apply_ccc_style(existing)
                set_buffer_visible(existing, show_buffer)
                existing.triggerRepaint()
                if replace_previous:
                    retain_latest_clip(project, kind, existing.id())
                return existing
    if renderer_xml and not saved_renderer and register_generated:
        # Restoring a historical TIFF is read-only: its validated hash must
        # remain usable by every older saved consultation referring to it.
        _store_k_renderer(path, renderer_xml)
    view_files = ()
    if mask_needed:
        from .crop_buffer_view import build_buffer_view
        view_files = build_buffer_view(
            path, *view_geometry, all_touched=kind == 'ccc',
            mdt_cell_metres=view_mdt_metres if kind in ('po', 'po500') else None)
    layer = QgsRasterLayer(str(view_files[0] if view_files else path), name, 'gdal')
    if not layer.isValid():
        del layer
        for file in view_files:
            file.unlink(missing_ok=True)
        raise ValueError('QGIS no puede abrir el ráster recortado.')
    if kind in PO_KINDS:
        layer.setCustomProperty(BUFFER_METRES_PROPERTY, buffer_metres)
    if kind == 'po_internal' and soil_method:
        layer.setCustomProperty(SOIL_METHOD_PROPERTY, soil_method)
    if view_files:
        layer.setCustomProperty(CLIP_PATH_PROPERTY, str(Path(path).absolute()))
        layer.setCustomProperty(BUFFER_BAND_PROPERTY, 2)
        layer.setCustomProperty(CLIP_VIEW_FILES_PROPERTY, [str(file.absolute()) for file in view_files])
    if view_files and kind in ('po', 'po500') and view_mdt_metres is not None:
        layer.setCustomProperty('HidroCAUMAX/po_view_mdt_metres', float(view_mdt_metres))
        crs = layer.crs()
        from qgis.core import QgsUnitTypes
        units = QgsUnitTypes.fromUnitToUnitFactor(crs.mapUnits(), QgsUnitTypes.DistanceMeters)
        effective = max(layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()) * units
        layer.setCustomProperty('HidroCAUMAX/po_mask_cell_metres', effective)
        metadata = layer.metadata()
        metadata.setAbstract(
            f'P₀ de la malla original: {QgsRasterLayer(str(path), "", "gdal").rasterUnitsPerPixelX():g} m. '
            f'Máscara cartográfica: {effective:g} m (MDT: {view_mdt_metres:g} m). '
            'Vecino más próximo; la vista no interviene en la media ni en la exportación.')
        layer.setMetadata(metadata)
    if edited:
        layer.setName(name + ' · Editado')
        layer.setCustomProperty('HidroCAUMAX/hydrology_edited', True)
    if kind in ('po', 'po500', 'po_internal'):
        from .po_style import apply_raster_style
        apply_raster_style(layer, kind=kind)
    elif renderer_xml:
        _apply_k_renderer(layer, renderer_xml)
    elif kind == 'r':
        from .basin_erosivity import apply_erosivity_style
        apply_erosivity_style(layer, limits=style_limits)
    elif kind == 'ccc':
        from .climate_cedex_style import apply_ccc_style
        apply_ccc_style(layer)
    layer.setCustomProperty('HidroCAUMAX/hydrology_clipped', kind)
    if fingerprint:
        layer.setCustomProperty('HidroCAUMAX/hydrology_basin_fingerprint', fingerprint)
    if kind == 'pd':
        layer.setCustomProperty('HidroCAUMAX/return_period', int(period))
    set_buffer_visible(layer, show_buffer)
    register_layer(project, layer, False)
    if kind in ("po", "po500", "po_internal"):
        from .po_layer_group import insert
        node = insert(project, layer)
    else:
        node = root.insertLayer(0, layer)
    if node is None:
        project.removeMapLayer(layer.id())
        raise RuntimeError('No se pudo incorporar la capa recortada al árbol de QGIS.')
    node.setItemVisibilityChecked(True)
    node.setExpanded(False)  # User can manually expand the legend later.
    if register_generated or view_files:
        try:
            if register_generated:
                register_dataset(path, project=project)
            for file in view_files:
                register_dataset(file, project=project)
        except (OSError, RuntimeError, ValueError):
            project.removeMapLayer(layer.id())
            raise
    if replace_previous:
        retain_latest_clip(project, kind, layer.id())
    return layer


class PoClipTask(QgsTask):
    """Background GDAL clipping; QGIS layer publication stays on GUI thread."""

    def __init__(self, generation, source, geometry, crs_wkt, path, callback, *, kind='po',
                 restore_official_for=None, buffer_metres=0, buffer_all_touched=False,
                 verify_po_clip_for=None):
        if kind not in ('po', 'po500', 'po_internal', 'pd', 'k', 'r', 'ccc'):
            raise ValueError('Tipo de recorte no reconocido.')
        label = {'po': 'P₀', 'po500': 'P₀ MITECO 500 m', 'po_internal': 'P₀ interno HidroCAUMAX', 'pd': 'Pd-T CEDEX', 'k': 'K (I1/Id)', 'r': 'R-USLE', 'ccc': 'Ccc CEDEX'}[kind]
        super().__init__('HidroCAUMAX: recortar ' + label + ' por la cuenca',
                         QgsTask.CanCancel)
        self.kind = kind
        self.generation = generation
        self.source = str(source)
        self.geometry = bytes(geometry)
        self.crs_wkt = str(crs_wkt)
        self.path = Path(path)
        self.callback = callback
        self.result = None
        self.error = ''
        self.restore_official_for = restore_official_for
        self.buffer_metres = buffer_metres
        self.buffer_all_touched = buffer_all_touched
        self.official_stats = None
        self.verify_po_clip_for = verify_po_clip_for

    def run(self):
        try:
            if self.restore_official_for is not None:
                from .basin_hydrology import basin_raster_mean
                from .crop_edit import _source_stamp
                stamp = _source_stamp(self.source)
                self.official_stats = basin_raster_mean(
                    self.restore_official_for, self.source, statistics=self.kind != 'k',
                    profile=self.kind == 'pd', cancelled=self.isCanceled,
                    physical_unit=('ratio' if self.kind in ('k', 'ccc') else
                                   'erosivity' if self.kind == 'r' else 'mm'))
                if self.official_stats['status'] not in ('ok', 'partial'):
                    raise ValueError('No se pudieron recuperar los estadísticos oficiales.')
            self.result = clip_po_to_basin(self.source, self.geometry, self.crs_wkt,
                                           self.path, cancelled=self.isCanceled, kind=self.kind,
                                           buffer_metres=self.buffer_metres,
                                           buffer_all_touched=self.buffer_all_touched)
            if self.restore_official_for is not None and _source_stamp(self.source) != stamp:
                raise ValueError('La fuente original ha cambiado durante la recuperación.')
            if self.verify_po_clip_for is not None:
                from .basin_hydrology import basin_raster_mean
                actual = basin_raster_mean(self.verify_po_clip_for, self.result,
                                           statistics=True, cancelled=self.isCanceled)
                expected = self.official_stats
                if expected is not None:
                    # All native border cells with a positive intersection
                    # must survive the cutline, even without any buffer.
                    for key in ('mean_mm', 'covered_area_m2', 'valid_area_m2'):
                        if actual.get(key) is None or not math.isclose(actual[key], expected[key], rel_tol=1e-7, abs_tol=1e-5):
                            raise ValueError('El recorte P₀ no reproduce el cálculo sobre las celdas originales.')
                    actual['source_path'] = self.source
                    actual['notes'] = expected['notes'] + ['Media verificada en el GeoTIFF recortado sin cambiar la malla nativa.']
                    self.official_stats = actual
                elif actual.get('mean_mm') is None:
                    raise ValueError('El recorte P₀ no contiene área válida.')
                self.clip_stats = actual
            return not self.isCanceled()
        except InterruptedError:
            self.error = 'Recorte ' + {'po': 'P₀', 'po500': 'P₀ MITECO 500 m', 'po_internal': 'P₀ interno HidroCAUMAX', 'pd': 'Pd-T CEDEX', 'k': 'K (I1/Id)', 'r': 'R-USLE', 'ccc': 'Ccc CEDEX'}[self.kind] + ' cancelado.'
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self.callback(self, success)
