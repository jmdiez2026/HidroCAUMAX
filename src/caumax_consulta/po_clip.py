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


EXPORT_FILENAME = 'CONSULTA_Umbral Po Cuenca.tif'
BUFFER_DISTANCE_M = 1000
IMPROVED_BUFFER_DISTANCE_M = 500
BUFFER_METADATA = 'HIDROCAUMAX_BUFFER_M'
CLIP_PATH_PROPERTY = 'HidroCAUMAX/hydrology_clip_path'
BUFFER_BAND_PROPERTY = 'HidroCAUMAX/hydrology_buffer_band'
CLIP_VIEW_FILES_PROPERTY = 'HidroCAUMAX/hydrology_clip_view_files'


def crop_buffer_metres(dataset):
    """Keep recognising the buffer on GeoTIFFs created by earlier versions."""
    try:
        return max(0, int(dataset.GetMetadataItem(BUFFER_METADATA) or 0))
    except ValueError:
        return 0


def suggested_po_export_filename(analysis, query):
    """Select the default P₀ GeoTIFF name without changing the saved raster.

    IC-5.2 uses the actual accepted basin outlet; the SNCZI consultation
    retains its existing default filename. This is a filename suggestion only.
    """
    if getattr(query, 'source_kind', 'caumax_raster') != 'rational':
        return EXPORT_FILENAME
    try:
        x, y = float(analysis.outlet_x), float(analysis.outlet_y)
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        raise ValueError('No están disponibles las coordenadas del cierre racional.') from error
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError('Las coordenadas del cierre racional deben ser finitas.')
    return (
        f'IC-5.2 Método Racional_Umbral Po_X{round(x)}_Y{round(y)}.tif'
    )
PD_EXPORT_FILENAME = 'CONSULTA_Pd-T CEDEX.tif'


def suggested_pd_export_filename(analysis, query):
    """Suggest a coordinate-based Pd-T name only for the rational method.

    The literal IC suffix before .tif is part of the requested filename.
    Quantile/period selection still uses the real CEDEX raster, unchanged.
    """
    if getattr(query, 'source_kind', 'caumax_raster') != 'rational':
        return PD_EXPORT_FILENAME
    try:
        x, y = float(analysis.outlet_x), float(analysis.outlet_y)
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        raise ValueError('No están disponibles las coordenadas del cierre racional.') from error
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError('Las coordenadas del cierre racional deben ser finitas.')
    return f'IC-5.2 Método Racional_Pd-T_X{round(x)}_Y{round(y)}IC.tif'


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
    if kind not in ('po', 'pd'):
        raise ValueError('Tipo de capa hidrológica no reconocido.')
    label = 'P₀' if kind == 'po' else 'Pd-T CEDEX'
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
                warpOptions=['CUTLINE_ALL_TOUCHED=TRUE'] if buffer_metres and buffer_all_touched else None,
                dstNodata=-9999., outputType=gdal.GDT_Float64,
                creationOptions=['TILED=YES', 'COMPRESS=LZW'],
                callback=lambda *_: not cancelled())
            result = gdal.Warp(str(temporary), src, options=options)
            if result is None:
                raise InterruptedError('No se ha completado el recorte ' + label + '.')
            result.GetRasterBand(1).SetNoDataValue(-9999.)
            result.SetMetadataItem('HIDROCAUMAX_PRODUCT', 'PO_BASIN_CLIP' if kind == 'po' else 'PD_BASIN_CLIP')
            result.SetMetadataItem('HIDROCAUMAX_SOURCE', source)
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


def export_po_clip(source_path, destination, *, expected_sha256=None):
    """Copy the generated raster to the user export folder, never overwrite."""
    source = Path(source_path)
    destination = Path(destination)
    if not source.is_file() or source.is_symlink():
        raise ValueError('Primero genera un recorte válido de la capa P₀.')
    if destination.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('La exportación P₀ debe ser GeoTIFF.')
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
            if os.name == 'nt':
                os.rename(staging, destination)
                return destination
        os.link(staging, destination)
        return destination
    finally:
        staging.unlink(missing_ok=True)


def export_pd_clip(source_path, destination, *, expected_sha256=None):
    """Export a completed CEDEX rainfall GeoTIFF without changing its cells."""
    return export_po_clip(source_path, destination, expected_sha256=expected_sha256)


def inspect_clipped_raster(path, kind, source_path, *, fingerprint=None):
    """Check a saved clipped TIFF before restoring it, without modifying it.

    A JSON path is a reference, never proof that the original file still
    exists or that it is the product produced by HidroCAUMAX.
    """
    if kind not in ('po', 'pd'):
        raise ValueError('Tipo de recorte desconocido.')
    file = Path(path)
    if (file.suffix.lower() not in ('.tif', '.tiff')
            or not file.is_file() or file.is_symlink()):
        raise FileNotFoundError('El ráster recortado no se encuentra: ' + str(file))
    dataset = gdal.Open(str(file), gdal.GA_ReadOnly)
    try:
        if dataset is None or dataset.RasterCount != 1:
            raise ValueError('El ráster recortado guardado no es válido.')
        product = 'PO_BASIN_CLIP' if kind == 'po' else 'PD_BASIN_CLIP'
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
    ])


def clip_layer_path(layer):
    return Path(layer.customProperty(CLIP_PATH_PROPERTY) or layer.source().split('|', 1)[0])


def tracked_crop_files(path, layer, project):
    """Record only the exact, registered files from a newly created crop."""
    from .crop_buffer_view import buffer_view_identity
    from .generated_cleanup import _family, _plain_file, _registry

    registered = _registry(project)
    paths = (path, *layer.customProperty(CLIP_VIEW_FILES_PROPERTY, []))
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
        for name, (stamp, identity) in files.items():
            path = Path(name)
            if path.exists() and (registry.get(name) != stamp or
                                  not _matches_reviewed_file(path, stamp, identity)):
                from .crop_buffer_view import buffer_view_identity
                from .generated_cleanup import _stamp
                print('RECROP FILE CHANGED', path.suffix, path.name[-12:], registry.get(name) == stamp,
                      stamp, _stamp(path), identity, buffer_view_identity(path) if identity else None,
                      flush=True)
                if path.suffix == '.vrt' or path.name.endswith('.aux.xml'):
                    print(path.read_text(encoding='utf-8'), flush=True)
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
        renderer.setAlphaBand(-1 if visible else int(band))
        layer.triggerRepaint()


def publish_clipped_raster(path, kind='po', period=None, project=None, *,
                           register_generated=True, replace_previous=True,
                           view_geometry=None, show_buffer=True):
    """Show a generated or restored TIFF; register only newly generated files.

    A user-chosen exported GeoTIFF reopened from saved JSON must never be
    added to HidroCAUMAX's deletion registry merely by opening it.
    """
    from qgis.core import QgsProject, QgsRasterLayer
    from .generated_cleanup import register_dataset

    if kind not in ('po', 'pd') or (kind == 'pd' and period is None):
        raise ValueError('El producto ráster no está identificado.')
    name = ('HidroCAUMAX · Umbral P₀ · Recorte cuenca' if kind == 'po'
            else f'HidroCAUMAX · Precipitación Pd-T CEDEX T={int(period)} · Recorte cuenca')
    if not Path(path).is_file():
        raise ValueError('QGIS no puede abrir el ráster recortado.')
    dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
    if dataset is None:
        raise ValueError('QGIS no puede abrir el ráster recortado.')
    edited = dataset.GetMetadataItem('HIDROCAUMAX_EDITED') == '1'
    fingerprint = dataset.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT')
    buffered = crop_buffer_metres(dataset) > 0
    dataset = None
    project = project or QgsProject.instance()
    root = project.layerTreeRoot()
    # Explicit root insertion avoids QGIS' current legend insertion point
    # (often inside the native CAUMAX_CAPAS group).
    # Restoring a saved consultation must never duplicate layers that QGIS
    # already has from a previous opening or a switched resolution.
    for existing in project.mapLayers().values():
        if (isinstance(existing, QgsRasterLayer) and existing.isValid()
                and clip_layer_path(existing).resolve() == Path(path).resolve()
                and (not (buffered and view_geometry) or existing.customProperty(BUFFER_BAND_PROPERTY, 0))
                and existing.customProperty('HidroCAUMAX/hydrology_clipped') == kind
                and (kind == 'po' or
                     existing.customProperty('HidroCAUMAX/return_period') == int(period))):
            existing_node = project.layerTreeRoot().findLayer(existing.id())
            if existing_node is not None:
                if edited:
                    existing.setCustomProperty('HidroCAUMAX/hydrology_edited', True)
                if fingerprint:
                    existing.setCustomProperty('HidroCAUMAX/hydrology_basin_fingerprint', fingerprint)
                if existing_node.parent() != root:
                    old_parent = existing_node.parent()
                    moved = existing_node.clone()
                    root.insertChildNode(0, moved)
                    old_parent.removeChildNode(existing_node)
                    existing_node = moved
                existing_node.setItemVisibilityChecked(True)
                existing_node.setExpanded(False)  # Keep P₀ / Pd-T legend folded.
                set_buffer_visible(existing, show_buffer)
                existing.triggerRepaint()
                if replace_previous:
                    retain_latest_clip(project, kind, existing.id())
                return existing
    view_files = ()
    if buffered and view_geometry is not None:
        from .crop_buffer_view import build_buffer_view
        view_files = build_buffer_view(path, *view_geometry)
    layer = QgsRasterLayer(str(view_files[0] if view_files else path), name, 'gdal')
    if not layer.isValid():
        del layer
        for file in view_files:
            file.unlink(missing_ok=True)
        raise ValueError('QGIS no puede abrir el ráster recortado.')
    if view_files:
        layer.setCustomProperty(CLIP_PATH_PROPERTY, str(Path(path).absolute()))
        layer.setCustomProperty(BUFFER_BAND_PROPERTY, 2)
        layer.setCustomProperty(CLIP_VIEW_FILES_PROPERTY, [str(file.absolute()) for file in view_files])
    if edited:
        layer.setName(name + ' · Editado')
        layer.setCustomProperty('HidroCAUMAX/hydrology_edited', True)
    if kind == 'po':
        from .po_style import apply_po_style
        apply_po_style(layer)
    layer.setCustomProperty('HidroCAUMAX/hydrology_clipped', kind)
    if fingerprint:
        layer.setCustomProperty('HidroCAUMAX/hydrology_basin_fingerprint', fingerprint)
    if kind == 'pd':
        layer.setCustomProperty('HidroCAUMAX/return_period', int(period))
    set_buffer_visible(layer, show_buffer)
    project.addMapLayer(layer, False)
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
                 restore_official_for=None, buffer_metres=0, buffer_all_touched=False):
        if kind not in ('po', 'pd'):
            raise ValueError('Tipo de recorte no reconocido.')
        label = 'P₀' if kind == 'po' else 'Pd-T CEDEX'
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

    def run(self):
        try:
            if self.restore_official_for is not None:
                from .basin_hydrology import basin_raster_mean
                from .crop_edit import _source_stamp
                stamp = _source_stamp(self.source)
                self.official_stats = basin_raster_mean(
                    self.restore_official_for, self.source, statistics=True,
                    profile=self.kind == 'pd', cancelled=self.isCanceled)
                if self.official_stats['status'] not in ('ok', 'partial'):
                    raise ValueError('No se pudieron recuperar los estadísticos oficiales.')
            self.result = clip_po_to_basin(self.source, self.geometry, self.crs_wkt,
                                           self.path, cancelled=self.isCanceled, kind=self.kind,
                                           buffer_metres=self.buffer_metres,
                                           buffer_all_touched=self.buffer_all_touched)
            if self.restore_official_for is not None and _source_stamp(self.source) != stamp:
                raise ValueError('La fuente original ha cambiado durante la recuperación.')
            return not self.isCanceled()
        except InterruptedError:
            self.error = 'Recorte ' + ('P₀' if self.kind == 'po' else 'Pd-T CEDEX') + ' cancelado.'
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self.callback(self, success)
