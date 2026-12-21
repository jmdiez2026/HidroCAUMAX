"""Georeferenced automatic/supervised burn results and provenance."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import shutil
from zipfile import ZipFile, BadZipFile
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

from .satellite_burn_classification import CLASSES, BASIC_CLASSES, classify_burn_probability
from .satellite_burn_review import BurnReview, NO_DATA, EXCLUDED, validate_polygon_history
from .satellite_fire_sources import source_manifest

COLORS = ((217, 232, 245), (131, 184, 223), (242, 214, 109), (237, 152, 76), (201, 76, 67))
# The two low/intermediate evidence codes share the user-facing color.
# COLORS remains unchanged for the separate calibrated probability product.
BASIC_COLORS = ((142, 189, 145), (242, 214, 109), (242, 214, 109),
                (237, 152, 76), (201, 76, 67))
EXCLUDED_COLOR = (127, 95, 155)
STATUS_NAMES = ('Pendiente', 'Confirmado', 'Corregido')
CLASS_ENCODING = {'no_data': 255, 'excluded': 254, **{name: i for i, name in enumerate(CLASSES)}}


def _same_grid(ds, grid):
    if (ds.RasterCount != 1 or ds.RasterXSize != grid['width'] or ds.RasterYSize != grid['height']
            or not np.allclose(ds.GetGeoTransform(), grid['gt'], rtol=0, atol=1e-8)):
        raise ValueError('Los GeoTIFF no comparten la misma malla.')
    first, second = osr.SpatialReference(), osr.SpatialReference()
    if not ds.GetProjection() or first.ImportFromWkt(ds.GetProjection()) != 0 or second.ImportFromWkt(grid['wkt']) != 0 or not first.IsSame(second):
        raise ValueError('Los GeoTIFF no comparten el mismo sistema de coordenadas.')


def _read(path, grid, *, feature=None, day=None):
    ds = gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    if ds is None:
        raise ValueError('No se pudo abrir ' + path.name)
    _same_grid(ds, grid)
    if feature and (ds.GetMetadataItem('FIRE_AUXILIARY') != 'True'
                    or ds.GetMetadataItem('VARIABLE') != feature.upper()
                    or ds.GetMetadataItem('DATE_UTC') != day
                    or ds.GetMetadataItem('FIRE_MASK') != 'SCL_4_5_NATIVE'):
        raise ValueError('El origen de la banda de incendio no está verificado: ' + path.name)
    band = ds.GetRasterBand(1)
    data = band.ReadAsArray().astype(np.float32)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        data[data == nodata] = np.nan
    data[~np.isfinite(data)] = np.nan
    return data


def classify_observations(folder, observations, grid, cancel=lambda: False):
    ordered = sorted(observations, key=lambda x: x['day'])
    if len(ordered) != 2 or ordered[0]['day'] == ordered[1]['day']:
        raise ValueError('Se requieren fechas anterior y posterior al incendio distintas.')
    stack = {}
    for key in ('s2_nbr', 's2_ndvi', 's2_ndmi', 's2_mirbi'):
        stack[key] = []
        for row in ordered:
            if cancel():
                raise InterruptedError()
            expected = f"fire_{key}_{row['day'].replace(':', '')}.tif"
            if row['files'].get(key) != expected:
                raise ValueError('Archivo de incendio no reconocido.')
            stack[key].append(_read(Path(folder) / expected, grid, feature=key, day=row['day']))
    result = classify_burn_probability(
        *stack['s2_nbr'], ndvi_before=stack['s2_ndvi'][0], ndvi_after=stack['s2_ndvi'][1],
        ndmi_before=stack['s2_ndmi'][0], ndmi_after=stack['s2_ndmi'][1],
        mirbi_before=stack['s2_mirbi'][0], mirbi_after=stack['s2_mirbi'][1])
    if not result['valid'].any():
        raise ValueError('No hay píxeles terrestres válidos comunes en las dos fechas.')
    return dict(classes=result['classes'], score=result['score'], dnbr=result['dnbr'],
                days=[row['day'] for row in ordered], valid_cells=int(result['valid'].sum()))


def _write(path, grid, data, kind, palette=None):
    floating = kind in ('HEURISTIC_EVIDENCE', 'DNBR_PRE_MINUS_POST')
    nodata = -9999. if floating else 255
    ds = gdal.GetDriverByName('GTiff').Create(
        str(path), grid['width'], grid['height'], 1,
        gdal.GDT_Float32 if floating else gdal.GDT_Byte,
        options=['TILED=YES', 'COMPRESS=DEFLATE'])
    if ds is None:
        raise OSError('No se pudo crear ' + path.name)
    ds.SetGeoTransform(grid['gt'])
    ds.SetProjection(grid['wkt'])
    ds.SetMetadata({'HIDROCAUMAX_PRODUCT': 'BURNT_AREA_CLASSIFICATION',
                    'CLASSIFICATION': kind, 'SCORE_KIND': 'HEURISTIC_NOT_CALIBRATED_PROBABILITY',
                    'CODE_NO_DATA': str(nodata)})
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(nodata)
    if palette:
        table = gdal.ColorTable()
        for code, rgb in palette.items():
            table.SetColorEntry(code, (*rgb, 255))
        table.SetColorEntry(255, (0, 0, 0, 0))
        band.SetRasterColorTable(table)
        band.SetRasterColorInterpretation(gdal.GCI_PaletteIndex)
    if band.WriteArray(data) != 0:
        raise OSError('No se pudo guardar ' + path.name)
    band = None
    ds.FlushCache()
    ds = None
    check = gdal.Open(str(path))
    if check is None:
        raise OSError('No se pudo verificar ' + path.name)
    _same_grid(check, grid)


def export_automatic(base, classification, grid, provenance):
    """Save the unedited proposal before the user enters the review window."""
    root = Path(base) / 'revision_incendios'
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix='.hc-') as tmp:
        path = Path(tmp) / 'propuesta'
        path.mkdir()
        classes, score = classification['classes'], classification['score']
        _write(path / 'clasificacion_automatica.tif', grid,
               np.where(classes == NO_DATA, 255, classes).astype(np.uint8),
               'AUTOMATIC_HEURISTIC', dict(enumerate(BASIC_COLORS)))
        _write(path / 'puntuacion_evidencia_heuristica.tif', grid,
               np.where(np.isfinite(score), score, -9999.).astype(np.float32), 'HEURISTIC_EVIDENCE')
        if classification.get('dnbr') is not None:
            _write(path / 'dnbr_incendio.tif', grid,
                   np.where(np.isfinite(classification['dnbr']), classification['dnbr'], -9999.).astype(np.float32),
                   'DNBR_PRE_MINUS_POST')
        manifest = dict(schema=1, dates=classification['days'], class_codes=CLASS_ENCODING,
                        basic_classes={str(code): name for code, name in BASIC_CLASSES},
                        low_evidence_codes=[1, 2],
                        valid_pixels=classification['valid_cells'], provenance=provenance,
                        score_kind='heuristic_evidence_not_calibrated_probability')
        (path / 'propuesta.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        path.rename(root / 'propuesta_automatica')


def export_review(base, review, score, grid, dates, *, provenance=None, archive=None, source_name=None):
    root = Path(archive).parent if archive else Path(base) / 'revision_incendios'
    root.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid4().hex[:8]
    colors = dict(enumerate(BASIC_COLORS))
    colors[254] = EXCLUDED_COLOR
    with tempfile.TemporaryDirectory(dir=root, prefix='.hc-') as tmp:
        staging = Path(tmp) / 'resultado'
        staging.mkdir()
        def encode(a):
            return np.where(a == NO_DATA, 255, np.where(a == EXCLUDED, 254, a)).astype(np.uint8)
        _write(staging / 'clasificacion_automatica.tif', grid, encode(review.automatic), 'AUTOMATIC_HEURISTIC', colors)
        _write(staging / 'clasificacion_supervisada.tif', grid, encode(review.reviewed), 'USER_REVIEWED_PARTIAL', colors)
        _write(staging / 'estado_revision.tif', grid,
               np.where(review.automatic == NO_DATA, 255, review.status).astype(np.uint8),
               'REVIEW_STATUS', {0: (180,180,180), 1: (56,150,81), 2: (58,92,181)})
        if score is not None:
            _write(staging / 'puntuacion_evidencia_heuristica.tif', grid,
                   np.where(np.isfinite(score), score, -9999.).astype(np.float32), 'HEURISTIC_EVIDENCE')
        snapshot = review.snapshot()
        (staging / 'historial_revision.json').write_text(
            json.dumps(snapshot['history'], ensure_ascii=False, indent=2), encoding='utf-8')
        valid = review.automatic != NO_DATA
        manifest = dict(schema=1, dates=list(dates), source_folder=source_name or Path(base).name,
                        sources=source_manifest(date_before=dates[0], date_after=dates[1],
                                                queried=['sentinel2'] + sorted({
                                                    'firms_modis' if item.get('sensor', '').startswith('MODIS') else 'firms_viirs'
                                                    for item in (provenance or {}).get('firms', [])})),
                        catalogue_access=[dict(source=row.get("source"), status=row.get("status"), scope=row.get("scope"))
                                          for query in (provenance or {}).get("catalogue_queries", [])
                                          for row in query.get("sources", [])],
                        provenance=provenance or {}, class_codes=CLASS_ENCODING,
                        status_codes={str(i): label for i, label in enumerate(STATUS_NAMES)},
                        valid_pixels=int(valid.sum()),
                        pending_pixels=int(np.count_nonzero(valid & (review.status == 0))),
                        score_kind='heuristic_evidence_not_calibrated_probability')
        (staging / 'revision.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        if archive:
            # Finalise the complete archive before replacing an earlier save.
            package = Path(tmp) / 'revision.zip'
            with ZipFile(package, 'w') as bundle:
                for item in staging.iterdir():
                    if item.name in _REVIEW_FILES:
                        bundle.write(item, item.name)
            package.replace(archive)
            return Path(archive)
        staging.rename(root / name)
    return root / name


_REVIEW_FILES = {'revision.json', 'historial_revision.json', 'clasificacion_automatica.tif',
                 'clasificacion_supervisada.tif', 'estado_revision.tif', 'puntuacion_evidencia_heuristica.tif'}


def _unpack_review(path, target):
    try:
        with ZipFile(path) as bundle:
            names = bundle.namelist()
            if (len(set(names)) != len(names) or not set(names) <= _REVIEW_FILES
                    or not (_REVIEW_FILES - {'puntuacion_evidencia_heuristica.tif'}) <= set(names)
                    or sum(info.file_size for info in bundle.infolist()) > 512 * 1024**2):
                raise ValueError('Contenido de la revisión no válido o superior a 512 MB.')
            for name in names:
                with bundle.open(name) as src, (target / name).open('xb') as dst:
                    shutil.copyfileobj(src, dst)
    except BadZipFile as error:
        raise ValueError('El ZIP de revisión está dañado o no es válido.') from error


def load_review(folder, automatic, grid, dates, source_folder, *, source_name=None):
    if Path(folder).is_file() and Path(folder).suffix.lower() == '.zip':
        with tempfile.TemporaryDirectory() as tmp:
            _unpack_review(folder, Path(tmp))
            return load_review(tmp, automatic, grid, dates, source_folder, source_name=source_name)
    folder = Path(folder)
    manifest = json.loads((folder / 'revision.json').read_text(encoding='utf-8'))
    if (manifest.get('schema') != 1 or manifest.get('dates') != list(dates)
            or manifest.get('source_folder') != (source_name or Path(source_folder).name)):
        raise ValueError('La revisión no pertenece a estas observaciones.')
    review = BurnReview(automatic)
    def decode(path):
        data = _read(folder / path, grid)
        allowed = np.isin(data, [0, 1, 2, 3, 4, 254]) | np.isnan(data)
        if not allowed.all():
            raise ValueError('Códigos de clasificación no válidos.')
        return np.where(np.isnan(data), NO_DATA, np.where(data == 254, EXCLUDED, data)).astype(np.int8)
    original = decode('clasificacion_automatica.tif')
    if not np.array_equal(original, review.automatic):
        raise ValueError('La clasificación original no coincide con esta propuesta automática.')
    corrected = decode('clasificacion_supervisada.tif')
    state = _read(folder / 'estado_revision.tif', grid)
    valid = original != NO_DATA
    if (not np.array_equal(np.isnan(state), ~valid) or not np.isin(state[valid], [0, 1, 2]).all()
            or not np.array_equal(corrected == NO_DATA, ~valid)
            or np.any((state == 0) & (corrected != original))):
        raise ValueError('El estado de revisión no es coherente con la clasificación.')
    history = json.loads((folder / 'historial_revision.json').read_text(encoding='utf-8'))
    if not isinstance(history, list) or not all(isinstance(item, dict) for item in history):
        raise ValueError('Historial de revisión no válido.')
    validate_polygon_history(history, original.shape)
    review.reviewed[:] = corrected
    review.status[valid] = state[valid].astype(np.uint8)
    review.history = history
    review.saved_provenance = manifest.get('provenance', {})
    return review


def _validation_report(review, reference, description):
    from .satellite_burn_validation import threshold_metrics
    return dict(reference_file=description, reference_definition='0=no quemado; 1=quemado; NoData=sin evaluar',
                automatic=threshold_metrics(review.automatic, reference),
                supervised=threshold_metrics(review.reviewed, reference),
                warning='La evaluación supervisada no es independiente si la referencia guio la corrección. '
                        'No usar estos resultados para calibrar y validar sobre el mismo incendio.')


def validate_reference(path, review, grid):
    """Evaluate an independently prepared aligned binary reference GeoTIFF."""
    path = Path(path)
    return _validation_report(review, _read(path, grid), path.name)


def validate_vector_reference(burned, surveyed, review, grid, source):
    from .satellite_fire_reference import vector_reference
    reference = vector_reference(burned, surveyed, grid)
    result = _validation_report(review, reference, Path(burned).name)
    result.update(source=source, surveyed_file=Path(surveyed).name)
    return result


def reopen_saved(folder):
    """Open a saved revision without downloading the scenes again."""
    folder = Path(folder)
    if folder.is_file() and folder.suffix.lower() == '.zip':
        with tempfile.TemporaryDirectory() as tmp:
            _unpack_review(folder, Path(tmp))
            return _read_saved(Path(tmp), folder.parent, portable=True)
    if folder.parent.name != 'revision_incendios':
        raise ValueError('Selecciona una carpeta de revisión dentro de revision_incendios.')
    return _read_saved(folder, folder.parent.parent)


def _read_saved(folder, base, portable=False):
    manifest = json.loads((folder / 'revision.json').read_text(encoding='utf-8'))
    if not isinstance(manifest, dict) or not isinstance(manifest.get('source_folder'), str):
        raise ValueError('Metadatos de revisión no válidos.')
    dates = manifest.get('dates')
    from datetime import date
    if not isinstance(dates, list) or len(dates) != 2 or not all(
            isinstance(day, str) and date.fromisoformat(day).isoformat() == day for day in dates) or dates[0] >= dates[1]:
        raise ValueError('Fechas de revisión no válidas.')
    ds = gdal.OpenEx(str(folder / 'clasificacion_automatica.tif'),
                     gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    if ds is None or ds.RasterXSize * ds.RasterYSize > 12_000_000 or max(ds.RasterXSize, ds.RasterYSize) > 8192:
        raise ValueError('Malla de revisión no válida o demasiado grande.')
    grid = dict(width=ds.RasterXSize, height=ds.RasterYSize,
                gt=ds.GetGeoTransform(), wkt=ds.GetProjection())
    ds = None
    original = _read(folder / 'clasificacion_automatica.tif', grid)
    if not np.all(np.isnan(original) | np.isin(original, [0,1,2,3,4])):
        raise ValueError('Códigos automáticos no válidos.')
    automatic = np.where(np.isnan(original), NO_DATA, original).astype(np.int8)
    proposal = base / 'revision_incendios' / 'propuesta_automatica' / 'clasificacion_automatica.tif'
    if not portable and proposal.exists():
        saved = _read(proposal, grid)
        if not np.array_equal(saved, original, equal_nan=True):
            raise ValueError('La revisión no coincide con la propuesta automática archivada.')
    score_path = folder / 'puntuacion_evidencia_heuristica.tif'
    score = _read(score_path, grid) if score_path.exists() else None
    source_name = manifest['source_folder'] if portable else base.name
    review = load_review(folder, automatic, grid, dates, base, source_name=source_name)
    return dict(review=review, grid=grid, score=score, dates=dates, base=base, source_name=source_name)
