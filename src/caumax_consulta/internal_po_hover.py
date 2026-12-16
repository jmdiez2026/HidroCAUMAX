"""Identify the visible internal Po cell without taking over the map tool."""
from html import escape
import json
import math
from pathlib import Path

from osgeo import gdal
from .po_clip import BUFFER_BAND_PROPERTY, CLIP_VIEW_FILES_PROPERTY, clip_layer_path


def _open_tiff(path):
    return gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])


def open_classes(source_path, fingerprint):
    """Read the class index only if it belongs to this calculation and basin."""
    path = Path(source_path)
    classes = path.with_suffix('.classes.tif')
    if not path.is_file() or not classes.is_file():
        raise ValueError('Faltan los archivos del Po interno.')
    src = _open_tiff(path)
    index = _open_tiff(classes)
    if (src is None or index is None or not fingerprint
            or not src.GetMetadataItem('HIDROCAUMAX_PO_ID')
            or src.GetMetadataItem('HIDROCAUMAX_PO_ID') != index.GetMetadataItem('HIDROCAUMAX_PO_ID')
            or any(ds.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT') != fingerprint
                   for ds in (src, index))
            or src.GetGeoTransform() != index.GetGeoTransform()
            or src.GetProjectionRef() != index.GetProjectionRef()
            or (src.RasterXSize, src.RasterYSize) != (index.RasterXSize, index.RasterYSize)):
        raise ValueError('El índice de clases no pertenece a esta cuenca y malla del Po interno.')
    labels = json.loads(index.GetMetadataItem('HIDROCAUMAX_PO_CLASSES') or '[]')
    if not isinstance(labels, list) or not labels or labels[0] is not None:
        raise ValueError('La tabla de clases del Po interno no es válida.')
    return index, labels


def _number(value, places):
    return f'{value:.{places}f}'.rstrip('0').rstrip('.').replace('.', ',')


def _lines(label, value, area_m2, rows, outside):
    lines = [f'Grupo hidrológico {label["group"]} · Po = {_number(value, 3)} mm',
             f'Uso del suelo · {label["code"]} · {label["description"]}']
    details = []
    if label['slope'] != '—':
        details.append('Pendiente ' + label['slope'])
    if label['tillage'] != '—':
        details.append('Laboreo ' + label['tillage'])
    if details:
        lines.append(' · '.join(details))
    lines.append(f'Superficie de la celda · {_number(area_m2, 3)} m²')
    if outside:
        lines.append('Franja exterior · Fuera del cálculo de la cuenca')
    else:
        keys = ('group', 'code', 'description', 'slope', 'tillage')
        row = next((r for r in rows if r['po'] == value and all(r[k] == label[k] for k in keys)), None)
        if row:
            area = (_number(row['area_km2'], 6) + ' km²' if row['area_km2'] >= .001
                    else _number(row['area_km2'] * 1e6, 2) + ' m²')
            percent = _number(row['percent'], 3) if row['percent'] >= .001 else '< 0,001'
            lines.append(f'Superficie de esta clase en la cuenca · {area} ({percent} %)')
    return lines


def cell_lines(layer, point, state):
    """Sample Po from the live clip, including edits, and class from the source grid."""
    fingerprint = layer.customProperty('HidroCAUMAX/hydrology_basin_fingerprint', '')
    if (not fingerprint or not layer.extent().contains(point)
            or state and state.get('basin_fingerprint') != fingerprint):
        return []
    views = layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])
    clip = clip_layer_path(layer)
    path = Path(layer.source().split('|', 1)[0])
    portable = not views and path != clip and layer.customProperty('HidroCAUMAX/project_original_id', '')
    if not portable and path != (Path(views[0]) if views else clip):
        return []
    # Exporting changes the saved edit path, while QGIS keeps displaying
    # the original working copy. Verify its provenance instead of its name.
    if not clip.is_absolute() or str(clip).startswith(('//', '\\', '/vsi')) or not clip.is_file():
        return []
    displayed = _open_tiff(clip)
    if displayed is None or displayed.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT') != fingerprint:
        return []
    source = displayed.GetMetadataItem('HIDROCAUMAX_SOURCE')
    if not source:
        return []
    if state:
        stats = state.get('po_internal_result') or {}
        if (source != str(stats.get('source_path'))
                or (displayed.GetMetadataItem('HIDROCAUMAX_EDITED') == '1') != bool(stats.get('edited_clip_path'))):
            return []
    else:
        # Without the calculation dialog, read only the local sibling GeoTIFFs.
        # Never follow an arbitrary path supplied by a raster metadata tag.
        original = Path(source)
        if (original.parent != clip.parent or original.suffix.lower() not in ('.tif', '.tiff')
                or original.is_symlink() or original.with_suffix('.classes.tif').is_symlink()
                or not original.with_suffix('.classes.tif').is_file()):
            return []
    if portable:
        # A portable project materialises the two-band VRT as a separate GeoTIFF.
        # Its referenced working clip must have exactly the same grid.
        view = _open_tiff(path)
        if (view is None or view.RasterCount != 2 or view.GetGeoTransform() != displayed.GetGeoTransform()
                or view.GetProjectionRef() != displayed.GetProjectionRef()
                or (view.RasterXSize, view.RasterYSize) != (displayed.RasterXSize, displayed.RasterYSize)):
            return []
    provider = layer.dataProvider()
    alpha = int(layer.customProperty(BUFFER_BAND_PROPERTY, 0))
    outside = False
    if alpha:
        mask, valid = provider.sample(point, alpha)
        outside = not valid or not mask
        if outside and layer.renderer().alphaBand() == alpha:
            return []
    value, valid = provider.sample(point, 1)
    if not valid or not math.isfinite(value) or value < 0:
        return []
    index, labels = open_classes(source, fingerprint)
    gt = index.GetGeoTransform()
    x, y = gdal.ApplyGeoTransform(gdal.InvGeoTransform(gt), point.x(), point.y())
    if not (0 <= x < index.RasterXSize and 0 <= y < index.RasterYSize):
        return []
    cell = index.GetRasterBand(1).ReadAsArray(int(x), int(y), 1, 1)
    if cell is None or not 0 < int(cell[0, 0]) < len(labels):
        return []
    label = labels[int(cell[0, 0])]
    rows = ((state or {}).get('po_internal_info') or {}).get('rows', ())
    if label.get('parts'):
        # A coarse cell can contain several SNCZI thresholds. Identify the
        # polygon under the pointer independently of the displayed cell mean.
        from osgeo import ogr
        position = ogr.Geometry(ogr.wkbPoint)
        position.AddPoint_2D(point.x(), point.y())
        for component, fraction, wkb in label['parts']:
            if ogr.CreateGeometryFromWkb(bytes.fromhex(wkb)).Intersects(position):
                part = labels[component]
                lines = _lines(part, part['po'], abs(gt[1] * gt[5]), rows, outside)
                lines[0] = f"Grupo hidrológico {part['group']} · Po de la celda = {_number(value, 3)} mm"
                lines.insert(2, f"Po SNCZI del uso · {_number(part['po'], 3)} mm "
                             f"({_number(fraction * 100, 2)} % de la parte de cuenca en la celda)")
                return lines
        return []
    return _lines(label, value, abs(gt[1] * gt[5]), rows, outside)


def _cell_tip(layer, point, state):
    """HTML version for callers predating the common map tooltip."""
    lines = [escape(line) for line in cell_lines(layer, point, state)]
    if lines:
        lines[0] = '<b>' + lines[0] + '</b>'
    return '<br>'.join(lines)
