"""Retire only previous HidroCAUMAX downloads of the just published product."""
import json
from pathlib import Path
import re

from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QTimer
from qgis.core import Qgis, QgsMessageLog

from .generated_cleanup import _family, _matches_reviewed_file, _plain_file, _stamp
from .satellite_area import SATELLITE_OWNER

PRODUCT = 'HidroCAUMAX/satellite_product_id'


def _product(path):
    """The tags also identify groups created before product IDs were stored in QGIS."""
    try:
        if path.suffix.lower() == '.tif' and path.is_file():
            ds = gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
            if ds and ds.GetMetadataItem('HIDROCAUMAX_PRODUCT') == 'SATELLITE':
                return ds.GetMetadataItem('PRODUCT_ID')
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _files(folder, product, sources):
    """Use known output names, never a path supplied by a project or JSON file."""
    # A saved human review must retain its source observations and provenance.
    if (folder / 'revision_incendios').exists():
        return {}
    manifest = folder / 'consulta.json'
    match = re.fullmatch(re.escape(product) + r'_(\d{4}-\d\d-\d\d(?:T\d{4}Z)?)(?:_(\d{4}-\d\d-\d\d(?:T\d{4}Z)?))?_[a-f0-9]{8}',
                         folder.name)
    if not match or not _plain_file(manifest) or manifest.stat().st_size > 4_000_000:
        return {}
    first, second = match.groups()
    names = [f'{product}_{first}.tif']
    if second:
        names.append(f'{product}_{second}.tif')
    info = json.loads(manifest.read_text(encoding='utf-8'))
    if not isinstance(info, dict) or info.get('product') != product:
        return {}
    rows = info.get('observations')
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return {}
    if second and len(rows) == 3:
        # Keep the legacy name eligible for retirement, but recognise the
        # new chronological dNBR file only for NBR observations.
        legacy = f'{product}_B-A_{first}_{second}.tif'
        dnbr = f'{product}_dNBR_{first}_{second}.tif'
        names.append(dnbr if product == 's2_nbr' and rows[2].get('file') == dnbr else legacy)
    manifest_names = list(names)
    if product == 's2_nbr':
        for day in (first, second) if second else (first,):
            names.extend(f'fire_{feature}_{day}.tif' for feature in ('s2_nbr', 's2_ndvi', 's2_ndmi', 's2_mirbi'))
    if [row.get('file') for row in rows] != manifest_names or not sources.issubset(set(names)):
        return {}
    checked = {}
    for name in names:
        image = folder / name
        if not image.exists():
            continue
        if not _plain_file(image) or _product(image) != product:
            return {}
        for file in _family(image):
            if _plain_file(file):
                checked[file] = _stamp(file)
    checked[manifest] = _stamp(manifest)
    return checked


def _in_use(project, files):
    from .po_clip import _vrt_uses_crop
    paths = {path.resolve() for path in files}
    names = {str(path) for path in paths}
    for layer in project.mapLayers().values():
        path = Path(layer.source().split('|', 1)[0])
        if path.is_absolute() and (path.resolve() in paths or
                (path.suffix.lower() == '.vrt' and _vrt_uses_crop(path, names))):
            return True
    return False


def _warn(message):
    QgsMessageLog.logMessage(message, 'HidroCAUMAX', Qgis.Warning)


def _discard(project, folder, files, attempt=0):
    """On Windows the canvas can still hold a reader briefly after layer removal."""
    if sip.isdeleted(project):
        return
    try:
        if (folder / 'revision_incendios').exists() or _in_use(project, files):
            return
        for path, stamp in files.items():
            if path.exists() and not _matches_reviewed_file(path, stamp):
                _warn(f'Se conserva la descarga de satélite porque ha cambiado {path}.')
                return
        for path in files:
            path.unlink(missing_ok=True)
        if not any(folder.iterdir()):
            folder.rmdir()
    except OSError as error:
        if attempt < 3:
            QTimer.singleShot((250, 750, 2000)[attempt],
                              lambda: _discard(project, folder, files, attempt + 1))
        else:
            _warn(f'No se pudo completar la limpieza de {folder}. {error}')
    except (RuntimeError, ValueError) as error:
        _warn(f'Se conserva la descarga anterior de {folder}. {error}')


def retire_previous(project, active, result):
    """Called after the final new layer is in the tree. Never scan output directories."""
    product = result['product']['id']
    current = result['folder'].resolve()
    ids, groups, folders = [], [], {}
    for group in project.layerTreeRoot().findGroups():
        owner = group.customProperty(SATELLITE_OWNER, '')
        if group is active or not owner or group.customProperty(PRODUCT, product) != product:
            continue
        for node in group.children():
            layer = node.layer() if hasattr(node, 'layer') else None
            if (layer is None or layer.customProperty(SATELLITE_OWNER, '') != owner
                    or layer.providerType() != 'gdal'):
                continue
            path = Path(layer.source().split('|', 1)[0]).absolute()
            key = layer.customProperty(PRODUCT, '') or _product(path)
            if key != product:
                continue
            if path.parent.resolve() == current and owner != result['boundary']:
                # Another basin referencing the very same download is not an older one.
                continue
            ids.append(layer.id())
            if group not in groups:
                groups.append(group)
            if path.parent.resolve() != current and not layer.customProperty('HidroCAUMAX/project_original_id', ''):
                folders.setdefault(path.parent, set()).add(path.name)
    if not ids:
        return 0
    project.removeMapLayers(ids)
    for group in reversed(groups):
        if sip.isdeleted(group) or group.parent() is None:
            continue
        if not group.children():
            group.parent().removeChildNode(group)
        else:
            # Keep unrelated user layers, their order, and any custom group name.
            group.removeCustomProperty(SATELLITE_OWNER)
            group.removeCustomProperty(PRODUCT)
    for folder, sources in folders.items():
        try:
            checked = _files(folder, product, sources)
            if checked:
                _discard(project, folder, checked)
            else:
                _warn(f'Se conserva {folder} porque no se pudo verificar el origen de sus archivos.')
        except (OSError, RuntimeError, ValueError, TypeError) as error:
            _warn(f'Se conserva la descarga anterior de {folder}. {error}')
    return len(groups)
