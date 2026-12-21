"""Portable perimeter and optional P₀ comparison for a supervised satellite query."""
from types import SimpleNamespace
import math
from osgeo import gdal

from . import burn_po
from .po_soil import normalise_choice

NAMES = ('po/Po_inicial.tif', 'po/Po_supervisado.tif')


def prepare(state, result, bundle, cancelled):
    review = state.get('review')
    if not review:
        return state
    from .satellite_review_state import _validate
    fire = result['fire_classification']
    _validate(fire, review)
    review = dict(review, opened=True)
    po = review.get('po')
    if po is not None:
        po = review['po'] = dict(po)
        pair = po.pop('rasters')
        for path, name in zip((pair.initial, pair.supervised), NAMES):
            if cancelled():
                raise InterruptedError()
            if path.is_symlink() or not path.is_file():
                raise ValueError('Ya no están disponibles los rásteres de P₀.')
            bundle.write(path, name)
    else:
        area = state['area']
        analysis = SimpleNamespace(geometry_wkb=area['basin_polygon'], crs_wkt=area['wkt'],
                                   area_m2=area['basin_km2'] * 1e6)
        review['perimeter'] = burn_po.make_scenario(review['reviewed'], result['grid'],
                                                     analysis, fire['days'], cancelled=cancelled)
    return dict(state, review=review)


def validate(state, result, folder):
    review = state.get('review')
    if not review:
        return
    from .satellite_review_state import _validate
    fire = result.get('fire_classification')
    if not fire:
        raise ValueError('La revisión requiere imágenes de incendio compatibles.')
    _validate(fire, review)
    po = review.get('po')
    if po is not None:
        choice = normalise_choice(po['choice'])
        analysis = SimpleNamespace(**po['analysis'])
        from .burn_po_stats import _grid
        from .basin_hydrology import _basin, basin_fingerprint
        _, ref, _ = _basin(analysis)
        grids = []
        for method in choice['checked']:
            for stage in ('baseline', 'adjusted'):
                value = po[stage][method]['mean_mm']
                if value is not None and not (math.isfinite(value) and value >= 0):
                    raise ValueError('Valor no válido de P₀.')
        for name in NAMES:
            ds = gdal.OpenEx(str(folder/name), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
            if ds is None or ds.RasterXSize * ds.RasterYSize > 50000000:
                raise ValueError('GeoTIFF de P₀ no válido.')
            grids.append(_grid(ds, name, ref, analysis, basin_fingerprint(analysis)))
            ds = None
        if grids[0] != grids[1]:
            raise ValueError('Los rásteres de P₀ tienen mallas diferentes.')
        scenario = po['scenario']
    elif 'perimeter' in review:
        area = state['area']
        analysis = SimpleNamespace(geometry_wkb=area['basin_polygon'], crs_wkt=area['wkt'],
                                   area_m2=area['basin_km2'] * 1e6)
        scenario = review['perimeter']
    else:
        return  # Legacy .hidrosat
    if scenario['dates'] != fire['days']:
        raise ValueError('Las fechas del perímetro y las imágenes no coinciden.')
    burn_po.scenario_geometry(scenario, analysis)


def restored_pair(folder):
    return SimpleNamespace(initial=folder/NAMES[0], supervised=folder/NAMES[1])
