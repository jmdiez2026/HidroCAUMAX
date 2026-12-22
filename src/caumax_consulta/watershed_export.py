"""Build and save the already computed basin and its query attributes."""

import math
import os
from pathlib import Path

from qgis.PyQt.QtCore import QStandardPaths, QVariant
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransformContext, QgsFeature,
    QgsField, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
    QgsWkbTypes,
)

from .metrics import shape_metrics


_SHAPEFILE_SUFFIXES = frozenset((
    ".shp", ".shx", ".dbf", ".prj", ".cpg", ".qix", ".sbn", ".sbx",
    ".fbn", ".fbx", ".ain", ".aih", ".ixs", ".mxs", ".xml", ".idm",
    ".ind", ".qpj", ".qml", ".shp.xml", ".shp.aux.xml", ".dbf.aux.xml",
))


def _double_field(name, precision=10):
    return QgsField(name, QVariant.Double, "", 32, precision)


def basin_origin(query):
    source = getattr(query, 'source_kind', 'caumax_raster')
    return {'free_basin': 'de cierre libre', 'rational': 'Método racional'}.get(source, 'CAUMAX')


def outlet_cell(result, query):
    """Keep the original CAUMAX cell, or locate the free outlet on its active DEM."""
    if getattr(query, 'source_kind', '') != 'free_basin':
        return getattr(query, 'cell', None)
    from .basin import _geotransform, _open_raster
    from .grid import cell_at_point

    # Free projects deliberately have no query.cell. A missing or replaced
    # raster must not prevent export of the saved geometry or invent a row.
    path = Path(str(getattr(query, 'dem_path', '') or ''))
    try:
        if not path.is_file():
            return None
        dem = _open_raster(path, 'MDT')
        x0, dx, _, y0, _, dy = _geotransform(dem, 'MDT')
        cols, rows = dem.RasterXSize, dem.RasterYSize
        if (QgsCoordinateReferenceSystem.fromWkt(dem.GetProjection()) !=
                QgsCoordinateReferenceSystem.fromWkt(result.crs_wkt)
                or not math.isclose(dx, result.cell_width)
                or not math.isclose(-dy, result.cell_height)):
            return None
        cell = cell_at_point(result.outlet_x, result.outlet_y, x0, y0 + rows * dy,
                             x0 + cols * dx, y0, cols, rows)
        if math.hypot(cell.x - result.outlet_x, cell.y - result.outlet_y) < 1e-6:
            return cell
    except (OSError, RuntimeError, ValueError):
        return None


def make_layer(result, query):
    """Return one memory MultiPolygon with values from result and query.

    The basin geometry, area, perimeter, closure, and resolution are never
    recomputed here. Its geometric area is only checked against the reported
    cell area to catch accidental export of the polygonized background.
    """
    crs = QgsCoordinateReferenceSystem.fromWkt(result.crs_wkt)
    if not crs.isValid():
        raise ValueError("La cuenca no tiene un sistema de referencia válido.")
    geometry = QgsGeometry()
    geometry.fromWkb(bytes(result.geometry_wkb))
    if (geometry.isNull() or geometry.isEmpty() or
            QgsWkbTypes.geometryType(geometry.wkbType()) != QgsWkbTypes.PolygonGeometry):
        raise ValueError("La geometría de la cuenca debe ser poligonal y no estar vacía.")
    if not geometry.isMultipart():
        if not geometry.convertToMultiType():
            raise ValueError("No se ha podido preparar la geometría multipolígono.")
    if not geometry.isGeosValid():
        raise ValueError("La geometría calculada de la cuenca no es válida.")
    try:
        area = float(result.area_m2)
        perimeter = float(result.perimeter_m)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("La superficie y el perímetro de la cuenca no son válidos.") from error
    if not math.isfinite(area) or not math.isfinite(perimeter) or area <= 0 or perimeter <= 0:
        raise ValueError("La superficie y el perímetro deben ser positivos y finitos.")
    if not math.isclose(geometry.area(), area, rel_tol=1e-8, abs_tol=1e-4):
        raise ValueError("La superficie de la geometría no coincide con la cuenca calculada.")
    free = getattr(query, 'source_kind', '') == 'free_basin'
    cell = outlet_cell(result, query)
    if cell is None and not free:
        raise ValueError("No se conocen la fila y la columna de la celda consultada.")
    metrics = shape_metrics(area, perimeter)
    rational = getattr(query, 'source_kind', 'caumax_raster') == 'rational'
    title = 'Cuenca ' + basin_origin(query)
    if not free:
        title += ' · ' + ('T pendiente' if query.period is None else 'T = %s años' % query.period)
    layer = QgsVectorLayer("MultiPolygon", title, "memory")
    if not layer.isValid():
        raise ValueError("No se ha podido crear la capa de la cuenca.")
    layer.setCrs(crs)
    fields = [
        _double_field("Q_M3S", 15), _double_field("T_ANOS"),
        _double_field("X_CIERRE"), _double_field("Y_CIERRE"),
        _double_field("AREA_KM2"), _double_field("PERIM_KM"),
        _double_field("KC_GRAV"), _double_field("IC_CIRC"),
        QgsField("FILA_MDT" if rational or free else "FILA_Q", QVariant.LongLong, "", 20),
        QgsField("COL_MDT" if rational or free else "COL_Q", QVariant.LongLong, "", 20),
        QgsField("N_CELDAS", QVariant.LongLong, "", 20),
        _double_field("RES_X_M"), _double_field("RES_Y_M"),
    ]
    if rational:
        fields.extend([QgsField('ORIGEN', QVariant.String, '', 24),
                       QgsField('ESTADO_Q', QVariant.String, '', 16)])
    elif free:
        fields.extend([QgsField('ORIGEN', QVariant.String, '', 24),
                       _double_field('X_CLIC'), _double_field('Y_CLIC')])
    provider = layer.dataProvider()
    if not provider.addAttributes(fields):
        raise ValueError("No se han podido crear los atributos de la cuenca.")
    layer.updateFields()
    feature = QgsFeature(layer.fields())
    feature.setGeometry(geometry)
    attributes = [
        query.flow, query.period, result.outlet_x, result.outlet_y,
        area / 1e6, perimeter / 1000, metrics.compactness, metrics.circularity,
        int(cell.row) + 1 if cell else None, int(cell.col) + 1 if cell else None,
        int(result.cell_count),
        result.cell_width, result.cell_height,
    ]
    if rational:
        attributes.extend(['Metodo racional', 'pendiente' if query.flow is None else 'calculado'])
    elif free:
        attributes.extend(['Cierre libre', query.x, query.y])
    feature.setAttributes(attributes)
    added, _ = provider.addFeatures([feature])
    if not added:
        raise ValueError("No se ha podido añadir la geometría a la capa de la cuenca.")
    layer.updateExtents()
    return layer


def _check_new_destination(destination):
    destination = Path(os.fspath(destination))
    extension = destination.suffix.lower()
    if extension not in (".shp", ".gpkg"):
        raise ValueError("El archivo debe tener extensión .shp o .gpkg.")
    if not destination.parent.is_dir():
        raise ValueError("La carpeta de destino no existe.")
    if destination.exists() or destination.is_symlink():
        raise ValueError("El archivo ya existe. Elige otro nombre para guardar la cuenca.")
    if extension == ".shp":
        stem = destination.stem.lower()
        for sibling in destination.parent.iterdir():
            name = sibling.name.lower()
            if (name in {stem + suffix for suffix in _SHAPEFILE_SUFFIXES} or
                    (name.startswith(stem + ".") and name.endswith(".atx"))):
                raise ValueError("Ya existe un archivo auxiliar de este shapefile. Elige otro nombre.")
    elif any(Path(str(destination) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("Ya existen archivos auxiliares de este GeoPackage. Elige otro nombre.")
    return destination, extension


def write_layer(layer, destination):
    """Write SHP/GPKG in UTF-8 and return its valid saved layer.

    Existing target files and shapefile sidecars are refused. This function
    neither adds layers to the QGIS project nor transforms their coordinates.
    """
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        raise ValueError("La capa que se quiere guardar no es válida.")
    destination, extension = _check_new_destination(destination)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile" if extension == ".shp" else "GPKG"
    options.fileEncoding = "UTF-8"
    options.actionOnExistingFile = QgsVectorFileWriter.CreateOrOverwriteFile
    options.layerName = destination.stem
    options.forceMulti = True
    written = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, str(destination), QgsCoordinateTransformContext(), options
    )
    if written[0] != QgsVectorFileWriter.NoError:
        raise ValueError("No se ha podido guardar la cuenca: %s" % (written[1] or written[0]))
    actual_path = written[2] or str(destination)
    uri = actual_path
    if extension == ".gpkg":
        uri += "|layername=" + (written[3] or destination.stem)
    saved = QgsVectorLayer(uri, layer.name(), "ogr")
    if not saved.isValid():
        raise ValueError("El archivo se ha escrito, pero no se puede abrir como capa válida.")
    if saved.featureCount() != layer.featureCount():
        raise ValueError("La capa guardada no contiene todas las geometrías de la cuenca.")
    from .generated_cleanup import register_dataset
    register_dataset(actual_path)
    return saved


def suggested_filename(query):
    if getattr(query, 'source_kind', '') == 'free_basin':
        return f'cuenca_libre_X{query.x:.3f}_Y{query.y:.3f}.shp'
    origin = 'Racional' if getattr(query, 'source_kind', 'caumax_raster') == 'rational' else 'CAUMAX'
    period = '' if query.period is None else '_T%s' % format(query.period, 'g')
    return 'cuenca_' + origin + period + '.shp'


def save_result(parent, result, query):
    """Ask for a destination, save the basin, and add it to the current project."""
    from .improved_storage import generated_layers_directory
    directory = str(generated_layers_directory())
    suggested = os.path.join(directory, suggested_filename(query))
    destination, selected_filter = QFileDialog.getSaveFileName(
        parent, "Guardar cuenca CAUMAX", suggested,
        "Shapefile (*.shp);;GeoPackage (*.gpkg)",
        options=QFileDialog.DontConfirmOverwrite,
    )
    if not destination:
        return None
    if not Path(destination).suffix:
        destination += ".gpkg" if "*.gpkg" in selected_filter else ".shp"
    try:
        saved = write_layer(make_layer(result, query), destination)
        from .layer_order import add_result_layer
        if add_result_layer(saved) is None:
            raise ValueError("La cuenca se ha guardado, pero no se ha podido añadir al proyecto.")
        return saved
    except Exception as error:
        QMessageBox.critical(parent, "CAUMAX · Guardar cuenca", str(error))
        return None
