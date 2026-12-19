"""One applied soil criterion; optional independently calculated P0 comparison."""
from pathlib import Path
from tempfile import TemporaryDirectory
import math

METHODS = ('hysogs', 'igme')
NAMES = {'hysogs': 'HYSOGs', 'igme': 'IGME-Permeabilidad'}
DEFAULT = {'checked': ['hysogs'], 'active': 'hysogs'}
AGGREGATES = {'max': 'Po mayor', 'min': 'Po menor', 'mean': 'Po media'}


def normalise_choice(value=None):
    if value is None:
        return {'checked': ['hysogs'], 'active': 'hysogs'}
    if not isinstance(value, dict) or not {'checked', 'active'} <= set(value) or set(value) - {'checked', 'active', 'aggregate'}:
        raise ValueError('Selección de grupos hidrológicos no válida.')
    checked, active = value['checked'], value['active']
    if (not isinstance(checked, (list, tuple)) or not checked or
            any(x not in METHODS for x in checked) or len(set(checked)) != len(checked)
            or active not in checked):
        raise ValueError('Debe aplicarse exactamente un criterio de los seleccionados.')
    choice = {'checked': [x for x in METHODS if x in checked], 'active': active}
    if 'aggregate' in value:
        if not isinstance(value['aggregate'], str) or value['aggregate'] not in AGGREGATES or set(checked) != set(METHODS):
            raise ValueError('La comparación de P₀ requiere ambas capas de grupos hidrológicos.')
        choice['aggregate'] = value['aggregate']
    return choice


def choice_key(choice=None):
    choice = normalise_choice(choice)
    return choice['active'], tuple(choice['checked'])


def applied_basin_mean(choice, info, stats, *, source=None):
    """Scalar P0 for the Rational Method; never change raster statistics."""
    choice = normalise_choice(choice)
    if not stats or stats.get('status') not in ('ok', 'partial'):
        return None
    def valid(value):
        return isinstance(value, (int,float)) and not isinstance(value,bool) and math.isfinite(value) and value >= 0
    mean = stats.get('mean_mm')
    if not valid(mean):
        return None
    from .siose_coverage import is_siose_info, permitted
    if (source=='siose' or is_siose_info(info)) and not permitted(choice,info,stats):
        return None
    mode = choice.get('aggregate')
    if mode is None:
        return mean
    # The current applied raster may have been manually edited, so its
    # statistics take precedence over a previously cached comparison.
    method = info.get('soil_method', 'hysogs')
    if method != choice['active']:
        return None
    comparison = info.get('soil_comparison', {})
    values = [mean if m == method else comparison.get(m, {}).get('mean_mm') for m in METHODS]
    if not all(valid(v) for v in values):
        return None
    if mode == 'max':
        return max(values)
    if mode == 'min':
        return min(values)
    return math.fsum(v / 2 for v in values)


def normalize_comparison(value):
    if not isinstance(value, dict) or any(k not in METHODS for k in value):
        raise ValueError('Comparación P₀ no válida.')
    out = {}
    for key, row in value.items():
        if not isinstance(row, dict) or set(row) - {'mean_mm','valid_fraction','error'}:
            raise ValueError('Resultado de comparación P₀ no válido.')
        mean, coverage = row.get('mean_mm'), row.get('valid_fraction')
        if mean is not None and (isinstance(mean, bool) or not isinstance(mean,(int,float))
                                 or not math.isfinite(mean) or mean < 0):
            raise ValueError('Media P₀ no válida.')
        if coverage is not None and (isinstance(coverage,bool) or not isinstance(coverage,(int,float))
                                     or not math.isfinite(coverage) or not 0 <= coverage <= 1):
            raise ValueError('Cobertura P₀ no válida.')
        error = row.get('error', '')
        if not isinstance(error,str):
            raise ValueError('Aviso de comparación no válido.')
        out[key] = dict(mean_mm=mean,valid_fraction=coverage,error=error[:1000])
    return out


def summary(stats):
    return {'mean_mm': stats.get('mean_mm'), 'valid_fraction': stats.get('valid_fraction'), 'error': ''}


def inputs(dialog, project, choice, *, hysogs=None):
    """GUI-thread snapshot; network/GDAL work is deferred to the worker."""
    choice = normalise_choice(choice)
    if hysogs is None and 'hysogs' in choice['checked']:
        from .map_services import soil_reference_path
        hysogs = (getattr(getattr(dialog, '_soil_basin_controller', None), 'project_source', None)
                   or soil_reference_path(project,'groups'))
    controller = getattr(dialog,'_igme_hydrogeology_controller',None)
    cached = None
    if controller is not None and getattr(controller,'analysis',None) is getattr(dialog,'analysis',None):
        cached = controller.result
        from .igme_hydrogeology_source import IGME_SOURCE_ID
        if cached is not None and cached.source_id != IGME_SOURCE_ID:
            cached = None
    return {'hysogs': hysogs, 'igme': cached}


def source_for(method, sources, analysis, metres, cancelled):
    if method == 'hysogs':
        path = sources.get(method)
        if not path or not Path(path).is_file():
            raise ValueError('No se encuentra el ráster HYSOGs.')
        return path
    cached = sources.get('igme')
    from .igme_hydrogeology import BUFFER_METRES, analyze_hydrogeology
    if cached is not None and metres <= BUFFER_METRES:
        return cached
    return analyze_hydrogeology(analysis.geometry_wkb,analysis.crs_wkt,
                                buffer_m=metres,cancelled=cancelled)


def calculate(analysis, dem, sources, clc, target, choice=None, *, buffer_metres=0,
              overrides=None, cancelled=lambda:False, progress=lambda v:None):
    """Write only the applied raster; comparison uses disposable files."""
    from .internal_po import compute_internal_po
    choice = normalise_choice(choice)
    active = choice['active']
    methods = [active] + [m for m in choice['checked'] if m != active]
    comparison = {}
    for i, method in enumerate(methods):
        if cancelled():
            raise InterruptedError('Cálculo P₀ cancelado.')
        try:
            soil = source_for(method, sources, analysis, buffer_metres, cancelled)
            kwargs = dict(buffer_metres=buffer_metres, overrides=overrides,
                          cancelled=cancelled, soil_method=method,
                          progress=lambda v,j=i:progress((j+v/100)*100/len(methods)))
            if method == active:
                result = compute_internal_po(analysis, dem, soil, clc, target, **kwargs)
                comparison[method] = summary(result['stats'])
            else:
                with TemporaryDirectory(dir=Path(target).parent,prefix='.hc-po-compare-') as tmp:
                    alt = compute_internal_po(analysis, dem, soil, clc, Path(tmp)/'comparison.tif', **kwargs)
                    comparison[method] = summary(alt['stats'])
        except Exception as error:
            if method == active or cancelled():
                raise
            comparison[method] = dict(mean_mm=None,valid_fraction=None,error=str(error))
    result['soil_method'] = active
    result['soil_comparison'] = comparison
    return result
