"""Disposable GDAL views for styling free-basin terrain in QGIS."""

from hashlib import sha256
import math
import os
from pathlib import Path
import re
from tempfile import mkstemp
from uuid import uuid4
from xml.etree import ElementTree

from osgeo import gdal

from .cleanup_layer_files import (
    _Plan, _dependencies, _inside, _local, _plain, _plan_datasets, _protected, _source,
    remove_layer_files,
)
from .storage_layout import results_root


RELIEF_FILE_PROPERTY = 'HidroCAUMAX/free_relief_file'
_RELIEF_DIRECTORY = 'RelieveDelineado'
_RELIEF_NAME = re.compile(r'relieve_[a-f0-9]{32}\.vrt')
_MAX_VIEW_BYTES = 16 * 1024**2
_BAND_STATISTICS = {
    'STATISTICS_MINIMUM', 'STATISTICS_MAXIMUM', 'STATISTICS_MEAN',
    'STATISTICS_STDDEV', 'STATISTICS_VALID_PERCENT',
}


def _managed_path(path, root):
    return (_inside(path, root) and path.parent == root / _RELIEF_DIRECTORY
            and _RELIEF_NAME.fullmatch(path.name) is not None)


def _open_tiff(source):
    path = Path(source).expanduser()
    if not _local(path) or not path.is_file() or path.suffix.casefold() not in ('.tif', '.tiff'):
        raise ValueError('Falta el GeoTIFF local del MDT de cálculo.')
    path = path.resolve()
    if not _local(path):
        raise ValueError('El MDT de cálculo debe apuntar a un GeoTIFF local.')
    dataset = gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    if dataset is None or not dataset.RasterCount:
        raise ValueError('No se pudo leer el GeoTIFF del MDT de cálculo.')
    return path, dataset


def create_relief_file(source):
    """Publish a lightweight, unchanged view of the calculation's raster grid."""
    _, dataset = _open_tiff(source)
    root = Path(results_root())
    if root.parent == root or not _local(root):
        raise ValueError('Carpeta de resultados del relieve no válida.')
    root.mkdir(parents=True, exist_ok=True)
    if not _plain(root, folder=True):
        raise ValueError('La carpeta de resultados del relieve debe ser local.')
    folder = root / _RELIEF_DIRECTORY
    folder.mkdir(exist_ok=True)
    if not _plain(folder, folder=True):
        raise ValueError('La carpeta de trabajo del relieve no es válida.')

    destination = folder / f'relieve_{uuid4().hex}.vrt'
    handle, filename = mkstemp(prefix='.relieve_', suffix='.vrt', dir=folder)
    os.close(handle)
    staged = Path(filename)
    view = None
    try:
        view = gdal.Translate(str(staged), dataset, format='VRT')
        if view is None or view.FlushCache() not in (None, gdal.CE_None):
            raise ValueError('No se pudo crear la vista de relieve del MDT.')
        view = dataset = None
        staged.replace(destination)
    finally:
        view = dataset = None
        staged.unlink(missing_ok=True)
    return destination


def relief_source(layer, source):
    """Resolve marked relief views to the verified original for project archiving."""
    path = Path(source)
    root = Path(results_root())
    if not layer.customProperty(RELIEF_FILE_PROPERTY, False) or not _managed_path(path, root):
        return path
    try:
        dependencies = set(_dependencies(path))
    except (OSError, ValueError, ElementTree.ParseError) as error:
        raise ValueError('No se pudo comprobar el origen de la vista de relieve.') from error
    if len(dependencies) != 1:
        raise ValueError('La vista de relieve debe tener un único GeoTIFF de origen.')
    original, dataset = _open_tiff(dependencies.pop())
    dataset = None
    return original


def _relief_datasets(layers, root):
    datasets = {}
    for layer in layers:
        try:
            property_value = getattr(layer, 'customProperty', None)
            if layer.providerType() != 'gdal' or property_value is None or not property_value(RELIEF_FILE_PROPERTY, False):
                continue
            path, _ = _source(layer)
            if path is not None and _managed_path(path, root):
                datasets[path] = set()
        except (OSError, RuntimeError, TypeError, ValueError):
            continue
    return datasets


def _band_statistic(item):
    if item.tag != 'MDI' or len(item.attrib) != 1 or len(item) or item.text is None:
        return False
    key = item.get('key')
    if key == 'STATISTICS_APPROXIMATE':
        return item.text in ('YES', 'NO')
    if key in _BAND_STATISTICS:
        try:
            return math.isfinite(float(item.text))
        except ValueError:
            return False
    return False


def _contents(path, stamp):
    try:
        if stamp is None or stamp[2] > _MAX_VIEW_BYTES or _plain(path) != stamp:
            return None
        with path.open('rb') as view:
            data = view.read(stamp[2] + 1)
        if len(data) != stamp[2] or _plain(path) != stamp:
            return None
        parser = ElementTree.XMLParser(target=ElementTree.TreeBuilder(insert_comments=True, insert_pis=True))
        graph = ElementTree.fromstring(data, parser=parser)
        if graph.tag != 'VRTDataset':
            return None
        for band in graph.iter('VRTRasterBand'):
            for metadata in band.findall('Metadata'):
                if metadata.attrib or (metadata.text or '').strip():
                    continue
                for item in list(metadata):
                    if _band_statistic(item):
                        metadata.remove(item)
                if not len(metadata):
                    band.remove(metadata)
        ElementTree.indent(graph)
        return sha256(ElementTree.tostring(graph)).digest()
    except (OSError, ElementTree.ParseError):
        return None


def _remember_relief_contents(plan, reliefs):
    # QGIS can rewrite a VRT and add GDAL statistics when unloading the provider.
    # Record its structure and settings to distinguish that from edited inputs.
    plan.relief_contents = {}
    for family in plan.families:
        path, stamp = next(iter(family.items()))
        if path in reliefs and (digest := _contents(path, stamp)) is not None:
            plan.relief_contents[path] = digest
    return plan


def plan_relief_files(removed_layers, kept_layers, *, protected_paths=()):
    """Review the exact owned VRT files and their sidecars before unloading them."""
    root = Path(results_root())
    try:
        if root.parent != root and _plain(root, folder=True):
            protected = _protected(kept_layers, protected_paths)
            folder = root / _RELIEF_DIRECTORY
            if root not in protected and folder not in protected:
                reliefs = _relief_datasets(removed_layers, root)
                return _remember_relief_contents(_plan_datasets(reliefs, root, protected), reliefs)
    except (OSError, RuntimeError, TypeError, ValueError, ElementTree.ParseError):
        pass
    return _plan_datasets({}, root, set())


def remove_relief_files(plan):
    """Unlink unchanged view artifacts once the QGIS providers are released."""
    if contents := getattr(plan, 'relief_contents', None):
        families = []
        for family in plan.families:
            path, stamp = next(iter(family.items()))
            try:
                current = _plain(path) if path in contents else None
                if (current and current != stamp and current[:2] == stamp[:2]
                        and _contents(path, current) == contents[path]):
                    family = family | {path: current}
            except OSError:
                pass
            families.append(family)
        plan = _Plan(plan.root, families)
    return remove_layer_files(plan, plan.root)


def retry_relief_files(plan, pending, kept_layers):
    """Retry verified files with their original identities and current dependencies."""
    try:
        protected = _protected(kept_layers, ())
    except (OSError, RuntimeError, TypeError, ValueError, ElementTree.ParseError):
        return pending
    requested = set(pending)
    families = [{path: stamp for path, stamp in family.items() if path in requested}
                for family in plan.families if not protected.intersection(family)]
    retry = _Plan(plan.root, [family for family in families if family])
    retry.relief_contents = getattr(plan, 'relief_contents', {})
    return remove_relief_files(retry)
