"""One self-contained file for SNCZI, automatic IC-5.2 and manual IC-5.2."""
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import tempfile

from qgis.core import QgsProject

from . import project_calculation_settings as settings_api
from .project_files import read_archive, write_archive
from .project_map import capture_map, restore_map, validate_map
from .project_panels import capture_panels, restore_panels, validate_panels
from .session_store import save_session, _decode
from .storage_layout import results_directory


def _save(dialog, destination, session, staging):
    settings = settings_api.capture_settings()
    tabs = getattr(dialog, 'analysis_tabs', None)
    payload = dict(settings=settings, session=session, panels=capture_panels(dialog),
                   map=capture_map(QgsProject.instance(), staging, dialog),
                   tab=tabs.currentIndex() if tabs is not None else -1)
    validate_panels(payload['panels'])
    return write_archive(destination, payload)


def save_basin(dialog, destination, analysis, query, state, resolution_state=None):
    """Use exactly the existing consultation schema and round-trip validation."""
    if Path(destination).suffix.lower() == '.json':
        return save_session(destination, analysis, query, state, resolution_state)
    with tempfile.TemporaryDirectory(prefix='hc-basin-') as staging:
        filename = save_session(Path(staging) / 'session.json', analysis, query, state, resolution_state)
        session = json.loads(filename.read_text(encoding='utf-8'))
        _identify_legacy_po(session)
        return _save(dialog, destination, session, staging)


def _identify_legacy_po(session):
    """Preserve the origin of a historical single Po slot before paths move.

    The original CAUMAX p0.tif is identifiable by its directory, which the
    portable copy intentionally replaces. Cover unvisited saved grids too.
    """
    from .basin_hydrology import po_source_id
    variants = (session.get('resolution_state') or {}).get('variants', {})
    for study in (session, *variants.values()):
        data = (study.get('smoothing_state') or {}).get('basin_hydrology') or {}
        if any(key in data for key in ('po_source', 'po_miteco_result', 'po_internal_result')):
            continue
        record = data.get('p0_result')
        if not record:
            continue
        source = po_source_id(record.get('source_path'))
        if source == 'miteco500':
            data.update(po_source=source, po_miteco_result=record, p0_result=None)
        elif source == 'adr100':
            data['po_source'] = source


def save_manual(dialog, destination, document):
    from .rational_manual_session import validate_manual_session
    with tempfile.TemporaryDirectory(prefix='hc-manual-') as staging:
        return _save(dialog, destination, validate_manual_session(document), staging)


def _records(node):
    if isinstance(node, dict):
        yield node
        for child in node.values():
            yield from _records(child)
    elif isinstance(node, list):
        for child in node:
            yield from _records(child)


def _relocate_crops(data, folder):
    """Rebind only extracted derived GeoTIFFs, never the originals or archive.

    A saved edited clip has an absolute source tag and a digest over the TIFF.
    Rewriting that tag changes the digest. The source stamp is intentionally
    preserved so a stale edit cannot be made valid merely by opening a file.
    """
    from osgeo import gdal
    from .po_clip import clipped_raster_sha256
    paths = {str(folder / key): item for key, item in data['files'].items()}
    protected = set(data['settings'].get('layers', {}).values())
    rebased = {}
    for part in ('session', 'panels'):
        for record in _records(data[part]):
            source = record.get('source_path')
            if not isinstance(source, str):
                continue
            source = source.split('|', 1)[0]
            clip = record.get('edited_clip_path') or record.get('path')
            if not isinstance(clip, str) or clip not in paths or source not in paths:
                continue
            if clip in protected or clip == source or not clip.lower().endswith(('.tif', '.tiff')):
                continue
            if clip not in rebased:
                dataset = gdal.OpenEx(clip, gdal.OF_RASTER | gdal.OF_UPDATE, allowed_drivers=['GTiff'])
                if dataset is None:
                    raise ValueError('No se puede recuperar el recorte ' + Path(clip).name)
                try:
                    if not (dataset.GetMetadataItem('HIDROCAUMAX_PRODUCT') or '').endswith('_CLIP'):
                        continue
                    if dataset.SetMetadataItem('HIDROCAUMAX_SOURCE', source) != 0:
                        raise ValueError('No se pudo vincular el recorte a la capa incrustada.')
                finally:
                    dataset = None
                rebased[clip] = (source, clipped_raster_sha256(clip))
            if rebased[clip][0] != source:
                raise ValueError('Un mismo recorte está asociado a dos capas distintas.')
            key = 'edited_clip_sha256' if 'edited_clip_path' in record else 'sha256'
            if key in record:
                if record[key] != paths[clip]['sha256']:
                    raise ValueError('El recorte guardado no coincide con su edición.')
                record[key] = rebased[clip][1]
    return paths, rebased


def _portable_po_previews(data, paths, rebased):
    """Distinguish disposable Po previews from calculation files in this private extraction."""
    from .po_clip import PO_KINDS
    protected = set(data['settings'].get('layers', {}).values())
    for part in ('session', 'panels'):
        for record in _records(data[part]):
            for key, value in record.items():
                if key.endswith('_path') and isinstance(value, str):
                    protected.add(value.split('|', 1)[0])
    session = data['session']
    variants = (session.get('resolution_state') or {}).get('variants', {})
    previews = set()
    for study in (session, *variants.values()):
        state = study.get('smoothing_state') or {}
        clips = state.get('hydrology_clips') or {}
        for kind, record in clips.items():
            if kind not in PO_KINDS or not record or record['path'] not in rebased:
                continue
            path = record['path']
            previews.add((path, path))
            if study is not session:
                continue
            for info in data['map']['layers']:
                if info['properties'].get('HidroCAUMAX/hydrology_clipped') != kind:
                    continue
                field = 'clip_path' if info.get('clip_path') else 'path'
                mapped = info[field]
                # Exporting changes the saved TIFF, while the map still uses
                # a working copy. Join them only by their verified archive hashes.
                if mapped not in paths or paths[mapped]['sha256'] != paths[path]['sha256']:
                    continue
                info[field] = path
                previews.add((path, mapped))
                if field == 'clip_path' and Path(info['path']).name.startswith('raster_'):
                    previews.add((path, info['path']))
    return tuple((Path(path), Path(file)) for path, file in previews if file in paths and file not in protected)


@dataclass
class PortableProject:
    saved: object
    folder: Path
    settings: dict
    map_data: dict
    panels: dict
    tab: int
    po_previews: tuple = ()

    def apply_settings(self):
        if not self.settings:
            return None
        previous = settings_api.capture_settings()
        if not settings_api.restore_settings(self.settings):
            raise ValueError('Activa CAUMAX para restaurar las capas de cálculo del proyecto.')
        return previous

    def restore_view(self, dialog):
        project = QgsProject.instance()
        layers = restore_map(project, self.map_data, getattr(dialog, 'iface', None), folder=self.folder)
        if self.po_previews and hasattr(dialog, '_retirable_crops'):
            from .po_clip import track_portable_po_crops
            track_portable_po_crops(dialog, self, layers, project)
        restore_panels(dialog, self.panels)
        tabs = getattr(dialog, 'analysis_tabs', None)
        if tabs is not None and 0 <= self.tab < tabs.count():
            tabs.setCurrentIndex(self.tab)


def unpack_project(path, *, allow_manual=True):
    """Verify every file before changing native preferences or the open study."""
    from .rational_manual_session import FORMAT, validate_manual_session
    parent = results_directory('Proyectos abiertos', create=True).resolve()
    folder = Path(tempfile.mkdtemp(prefix='hc-', dir=parent))
    try:
        data = read_archive(path, folder)
        settings = settings_api.validate_settings(data['settings'])
        validate_map(data['map'], folder=folder)
        validate_panels(data['panels'])
        paths, rebased = _relocate_crops(data, folder)
        po_previews = ()
        doc = data['session']
        if doc.get('format') == FORMAT:
            if not allow_manual:
                raise ValueError('Abre la aplicación manual con «Abrir proyecto» de la barra superior.')
            saved = validate_manual_session(doc)
        else:
            saved = _decode(doc)
            po_previews = _portable_po_previews(data, paths, rebased)
            if saved.resolution_state:
                from .resolution_controller import mark_portable_resolutions
                saved = mark_portable_resolutions(saved, folder, data['files'])
        return PortableProject(saved, folder, settings, data['map'], data['panels'], data['tab'], po_previews)
    except Exception:
        if folder.resolve().parent == parent and folder.name.startswith('hc-'):
            shutil.rmtree(folder, ignore_errors=True)
        raise
