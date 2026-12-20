"""A separate, supervised fire land-cover overlay for the 5.2-IC P0 engine.

The spectral evidence classes are not calibrated probabilities. Only classes
3 and 4 (high/very high) are proposed as burned; excluded and missing pixels
never change the original land cover. The official 33400 rule is independent
of dNBR severity. No original CLC feature or raster is modified.
"""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from weakref import finalize
import math

import numpy as np
from osgeo import gdal, ogr, osr

from .basin_hydrology import _basin, _reference, basin_fingerprint
from .clc2000 import CLCFeature, _polygons, _summary

BURN_CLASSES = (3, 4)
BURN_CODE = '33400'
BURN_VALUES = (15, 8, 6, 4)
SOURCE = 'Norma 5.2-IC, tabla 2.3, código 33400'
MAX_WKB = 8 * 1024 * 1024


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Evaluación P₀ posincendio cancelada.')


def _union(parts):
    if parts.IsEmpty():
        return parts
    shape = parts.UnionCascaded()
    if shape is None:
        raise ValueError('No se pudieron unir las zonas quemadas.')
    return _polygons(shape.MakeValid() if not shape.IsValid() else shape)


def make_scenario(classes, grid, analysis, dates, *, cancelled=lambda: False):
    """Vectorize the raster with its real pixel boundaries, not cell centres.

    The retained geometry includes the satellite buffer, in the basin CRS;
    all reported coverage and burned area are intersections with the basin.
    """
    classes = np.asarray(classes)
    height, width = int(grid['height']), int(grid['width'])
    if classes.shape != (height, width) or not np.isin(classes, [-2, -1, 0, 1, 2, 3, 4]).all():
        raise ValueError('Clasificación de incendio no válida para su malla.')
    if len(dates) != 2 or not all(isinstance(d, str) and d for d in dates):
        raise ValueError('Indique las dos fechas del incendio.')
    gt = tuple(float(v) for v in grid['gt'])
    if (len(gt) != 6 or not all(math.isfinite(v) for v in gt)
            or gt[1] <= 0 or gt[5] >= 0 or gt[2] != 0 or gt[4] != 0):
        raise ValueError('La malla de incendio debe estar alineada y georreferenciada.')
    basin, target_ref, basin_area = _basin(analysis)
    source_ref = _reference(grid['wkt'], 'Clasificación de incendio', metric=True)
    transform = None if source_ref.IsSame(target_ref) else osr.CoordinateTransformation(source_ref, target_ref)
    # 0 = non-evaluable; 1 = evaluated, not proposed; 2 = proposed burned.
    valid = (classes >= 0)
    data = np.where(valid, np.where(np.isin(classes, BURN_CLASSES), 2, 1), 0).astype(np.uint8)
    raster = gdal.GetDriverByName('MEM').Create('', width, height, 2, gdal.GDT_Byte)
    raster.SetGeoTransform(gt)
    raster.SetProjection(source_ref.ExportToWkt())
    raster.GetRasterBand(1).WriteArray(data)
    raster.GetRasterBand(2).WriteArray(valid.astype(np.uint8))
    store = ogr.GetDriverByName('Memory').CreateDataSource('')
    polygons = store.CreateLayer('zones', source_ref, ogr.wkbPolygon)
    polygons.CreateField(ogr.FieldDefn('class', ogr.OFTInteger))
    _check(cancelled)
    result = gdal.Polygonize(raster.GetRasterBand(1), raster.GetRasterBand(2),
                            polygons, 0, [], callback=lambda *_: int(not cancelled()))
    _check(cancelled)
    if result not in (0, None):
        raise RuntimeError('No se pudo vectorizar la clasificación del incendio.')
    burned = ogr.Geometry(ogr.wkbMultiPolygon)
    observed_area = 0.0
    for feature in polygons:
        _check(cancelled)
        kind = feature.GetField('class')
        shape = feature.GetGeometryRef().Clone()
        if transform is not None and shape.Transform(transform) != 0:
            raise ValueError('No se pudo proyectar el incendio al CRS de la cuenca.')
        if not shape.IsValid():
            shape = shape.MakeValid()
        shape = _polygons(shape)
        if shape.IsEmpty():
            continue
        if shape.Intersects(basin):
            observed_area += _polygons(shape.Intersection(basin)).GetArea()
        if kind == 2:
            for part in shape:
                burned.AddGeometry(part)
    burned = _union(burned)
    wkb = bytes(burned.ExportToWkb())
    if len(wkb) > MAX_WKB:
        raise ValueError('El perímetro es demasiado fragmentado. Use una extensión menor o una malla más gruesa.')
    burned_area = 0. if burned.IsEmpty() else _polygons(burned.Intersection(basin)).GetArea()
    if observed_area > basin_area + max(.01, basin_area * 1e-7) or burned_area > observed_area + .01:
        raise ValueError('Las superficies de la clasificación del incendio no son coherentes.')
    return dict(schema=1, basin_fingerprint=basin_fingerprint(analysis),
                geometry_wkb=wkb.hex(), crs_wkt=target_ref.ExportToWkt(),
                dates=list(dates), burned_km2=burned_area/1e6,
                observed_pct=100*min(observed_area, basin_area)/basin_area,
                burned_pct=100*burned_area/basin_area, threshold=list(BURN_CLASSES),
                source=SOURCE, approved=False)


def scenario_geometry(scenario, analysis):
    """Validate a saved or in-memory scenario before use, including its basin."""
    if (not isinstance(scenario, dict) or scenario.get('schema') != 1
            or scenario.get('basin_fingerprint') != basin_fingerprint(analysis)
            or scenario.get('threshold') != list(BURN_CLASSES)):
        raise ValueError('El incendio no corresponde a la divisoria activa.')
    text = scenario.get('geometry_wkb', '')
    if not isinstance(text, str) or not text or len(text) > MAX_WKB*2:
        raise ValueError('Perímetro de incendio no válido.')
    try:
        shape = ogr.CreateGeometryFromWkb(bytes.fromhex(text))
    except (ValueError, RuntimeError) as error:
        raise ValueError('Perímetro de incendio no válido.') from error
    if shape is None or ogr.GT_Flatten(shape.GetGeometryType()) not in (ogr.wkbPolygon, ogr.wkbMultiPolygon) or not shape.IsValid():
        raise ValueError('Perímetro de incendio no válido.')
    basin, target, area = _basin(analysis)
    if not target.IsSame(_reference(scenario.get('crs_wkt'), 'Incendio', metric=True)):
        raise ValueError('El perímetro del incendio no comparte el CRS de la cuenca.')
    actual = 0. if shape.IsEmpty() else _polygons(shape.Intersection(basin)).GetArea()
    reported = float(scenario['burned_km2']) * 1e6
    if not math.isclose(actual, reported, abs_tol=.01, rel_tol=1e-8):
        raise ValueError('Superficie del perímetro de incendio no coherente.')
    return shape


def scenario_key(scenario):
    if not scenario:
        return None
    return sha256((scenario['geometry_wkb'] + '|' + '|'.join(scenario['dates'])).encode()).hexdigest()


def overlay_crop(clc, scenario, analysis, *, buffer_metres=0, cancelled=lambda: False):
    """Overlay a separate 33400 polygon partition on the original CLC inventory.

    In a mixed MDT cell the existing internal P0 engine weights every land-use
    fragment by area. No nearest-centre assignment of a burned pixel is used.
    """
    shape = scenario_geometry(scenario, analysis)
    if shape.IsEmpty():
        return clc
    basin, ref, area = _basin(analysis)
    if not ref.IsSame(_reference(clc.crs_wkt, 'CLC', metric=True)):
        raise ValueError('CLC y clasificación de incendio deben compartir la malla de la cuenca.')

    def partition(items, boundary):
        _check(cancelled)
        burned = _polygons(shape.Intersection(boundary))
        if burned.IsEmpty():
            return items
        prepared = burned.CreatePreparedGeometry()
        output = []
        for feature in items:
            _check(cancelled)
            original = ogr.CreateGeometryFromWkb(bytes(feature.geometry_wkb))
            if not prepared.Intersects(original):
                output.append(feature)
                continue
            remaining = _polygons(original.Difference(burned))
            if not remaining.IsEmpty():
                output.append(replace(feature, geometry_wkb=bytes(remaining.ExportToWkb())))
        output.append(CLCFeature('334', 'Zonas quemadas · incendio detectado', bytes(burned.ExportToWkb()), BURN_CODE))
        return tuple(output)

    strict = partition(clc.features, basin)
    fringe = (partition(clc.buffered_features, basin.Buffer(buffer_metres, 16))
              if buffer_metres and clc.buffered_features else clc.buffered_features)
    summary = _summary([(f.po_code, f.name, ogr.CreateGeometryFromWkb(f.geometry_wkb))
                        for f in strict], area, cancelled)
    return replace(clc, features=strict, buffered_features=fringe, rows=summary.rows,
                   uncovered_km2=summary.uncovered_km2)


class _ComparisonRasters:
    """Own only the finished GeoTIFFs of the active soil method."""

    def __init__(self, folder, method):
        directory = TemporaryDirectory(prefix='hc-burn-compare-')
        # A cancelled QGIS task may drop its result before a dialog owns it.
        self._cleanup = finalize(self, directory.cleanup)
        target = Path(directory.name)
        try:
            # Move the exact outputs, without copying pixel data or regenerating
            # any ancillary class indices. Both directories use the same temp root.
            self.initial = (folder / f'{method}_0.tif').rename(target / 'Po_inicial.tif')
            self.supervised = (folder / f'{method}_1.tif').rename(target / 'Po_supervisado.tif')
        except OSError:
            self.close()
            raise

    def close(self):
        self._cleanup()


def evaluate(analysis, dem, sources, clc, choice, overrides, classes, grid, dates,
             *, cancelled=lambda: False, progress=lambda value: None, keep_rasters=False):
    """Calculate baseline and candidate independently, without changing project state.

    With keep_rasters, retain result['rasters'] while using its initial and
    supervised paths. Calling close() or releasing the owner removes both files.
    """
    from .internal_po import compute_internal_po
    from .po_soil import normalise_choice, source_for, summary
    choice = normalise_choice(choice)
    scenario = make_scenario(classes, grid, analysis, dates, cancelled=cancelled)
    candidate = overlay_crop(clc, scenario, analysis, cancelled=cancelled)
    baseline, adjusted = {}, {}
    methods = choice['checked']
    with TemporaryDirectory(prefix='hc-burn-po-') as tmp:
        folder = Path(tmp)
        for i, method in enumerate(methods):
            _check(cancelled)
            try:
                soil = source_for(method, sources, analysis, 0, cancelled)
                kwargs = dict(overrides=overrides, cancelled=cancelled, soil_method=method)
                for j, (crop, destination) in enumerate(((clc, baseline), (candidate, adjusted))):
                    _check(cancelled)
                    result = compute_internal_po(analysis, dem, soil, crop,
                        folder/f'{method}_{j}.tif', **kwargs,
                        progress=lambda v, k=2*i+j: progress((k+v/100)*100/(2*len(methods))))
                    destination[method] = summary(result['stats'])
            except (OSError, RuntimeError, ValueError) as error:
                _check(cancelled)
                if method == choice['active']:
                    raise
                baseline[method] = adjusted[method] = dict(mean_mm=None,valid_fraction=None,error=str(error))
        _check(cancelled)
        output = dict(scenario=scenario, baseline=baseline, adjusted=adjusted, choice=choice)
        if keep_rasters:
            output['rasters'] = _ComparisonRasters(folder, choice['active'])
    return output
