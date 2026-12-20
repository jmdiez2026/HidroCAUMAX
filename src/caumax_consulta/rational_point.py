"""Export the selected IC-5.2 study point independently of basin delineation."""
import math
from pathlib import Path
from qgis.PyQt.QtCore import QVariant, QStandardPaths
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
from qgis.core import (QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)


def write_point(path, x, y, crs):
    path = Path(path)
    if path.suffix.lower() != '.gpkg':
        path = Path(str(path) + '.gpkg')
    if not crs.isValid() or not all(map(math.isfinite, (x, y))):
        raise ValueError('Comprueba las coordenadas y el sistema de referencia del punto.')
    if path.exists() or path.is_symlink():
        raise ValueError('El archivo ya existe. Elige otro nombre para conservar sus capas.')
    layer = QgsVectorLayer('Point', 'punto_estudio', 'memory')
    layer.setCrs(crs)
    provider = layer.dataProvider()
    if not provider.addAttributes([QgsField('X', QVariant.Double), QgsField('Y', QVariant.Double),
                                   QgsField('SRC', QVariant.String)]):
        raise ValueError('No se pudieron crear los campos del punto.')
    layer.updateFields()
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
    feature.setAttributes([x, y, crs.authid()])
    if not provider.addFeature(feature):
        raise ValueError('No se pudo crear el punto de estudio.')
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = 'GPKG'
    options.layerName = 'punto_estudio'
    result = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, str(path), QgsProject.instance().transformContext(), options)
    if result[0] != QgsVectorFileWriter.NoError:
        raise OSError(result[1] or 'No se pudo guardar el punto de estudio.')
    return path


def save_point(parent, read_point):
    try:
        x, y, crs = read_point()
        folder = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        destination, _ = QFileDialog.getSaveFileName(
            parent, 'Guardar punto', str(Path(folder) / 'punto_estudio.gpkg'),
            'GeoPackage (*.gpkg)', options=QFileDialog.DontConfirmOverwrite)
        if destination:
            write_point(destination, x, y, crs)
    except (ValueError, OSError, RuntimeError) as error:
        QMessageBox.warning(parent, 'Guardar punto', str(error))
