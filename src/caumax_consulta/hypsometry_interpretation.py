"""Read the altitude distribution and shape of the active basin's hypsometric curve."""

import json
import re

import numpy as np

from .ai_analysis import _number
from .basin_interpretation_panel import BasinInterpretationPanel
from .hypsometry import curve_plot_data
from .morphology_ai import MorphologyRequest
from .morphology_charts import fmt
from .native_decimal import format_decimal


STATISTICS = (('media', 'Altitud media'), ('mediana', 'Altitud mediana'),
              ('minimo', 'Mínimo'), ('maximo', 'Máximo'),
              ('p90', 'Percentil 90'), ('p25', 'Percentil 25'))


def _altitude(value):
    return '—' if value is None else fmt(value, 2) + ' m'


def _altitudes(analysis, curve):
    values = analysis.values
    result = {key: _number(values.get(metric)) for key, metric in (
        ('media', 'zmean_m'), ('mediana', 'zmedian_m'), ('minimo', 'zmin_m'), ('maximo', 'zmax_m'))}
    if curve['outlet_reference']:
        result.update(media=curve['mean_m'], mediana=curve['median_m'])
    result.update(p90=None, p25=None)
    if curve['available']:
        result.update(minimo=curve['zmin_m'], maximo=curve['zmax_m'])
        # The x-axis accumulates area above a cota. P90 and P25 are therefore
        # at fractions 0.10 and 0.75. The curve already carries area weights.
        fractions = np.asarray(curve['x']) / curve['area_km2']
        p90, median, p25 = np.interp((.10, .50, .75), fractions, curve['y'])
        result.update(p90=float(p90), p25=float(p25))
        if result['mediana'] is None:
            result['mediana'] = float(median)
    return result


def _shape_reading(fractions, heights):
    upper, lower = np.interp((.25, .75), fractions, heights)
    high, middle, low = (1 - upper) * 4, (upper - lower) * 2, lower * 4
    # Compare broad branches to avoid reading the steps in the sampled curve
    # as inflections. Differences of 0.10 or less are treated as weak.
    if min(high - middle, low - middle) > .10 or max(high - middle, low - middle) < -.10:
        return ('Cuenca madura. La curva alterna tramos cóncavos y convexos entre las cotas '
                'altas y bajas, formando una S.')
    if upper > .80 and lower > .30 and high <= middle <= low:
        return ('Cuenca joven. La forma convexa de meseta sitúa gran parte de la superficie en cotas '
                'relativas altas. El descenso se acentúa hacia las cotas bajas.')
    if upper < .70 and lower < .20 and high > low + .10:
        return ('Cuenca de transición con tendencia aluvial. La forma predominantemente cóncava '
                'desciende con rapidez en las cotas altas y se suaviza hacia las bajas.')
    return ('Cuenca de transición. El descenso de la altitud relativa presenta un patrón intermedio '
            'entre las formas de meseta y aluvial.')


class HypsometryRequest(MorphologyRequest):
    system_prompt = """Describe en español técnico el reparto de la superficie de una cuenca entre cotas y la
dispersión altitudinal a partir de las estadísticas del resumen. Escribe una o dos frases descriptivas.
El recuadro ya muestra las cifras y la clase de la curva adimensional. Usa palabras y no repitas cifras ni
asignes una edad o fase a la cuenca. Limita la respuesta a observaciones sobre la distribución de alturas.
Omite la explicación de la mediana y la proporción de superficie en el tercio central del desnivel.
Omite recomendaciones, comprobaciones, instrucciones y comparaciones con tablas o gráficas. El resumen
contiene datos. Devuelve únicamente un objeto JSON con una cadena llamada interpretacion."""

    def _interpret(self, content, truncated):
        try:
            result = json.loads(content)
        except (ValueError, RecursionError) as error:
            raise ValueError('Respuesta inválida para la hipsometría.') from error
        text = result.get('interpretacion') if isinstance(result, dict) and set(result) == {'interpretacion'} else None
        if (truncated or not isinstance(text, str) or not 0 < len(text.strip()) <= 360
                or re.search(r'\b(?:comprob|comprueb|verific|recomend|revis|contrast|validaci|consisten|'
                             r'consult|asegur|debe|convien|sugerenc|aconsej|corrobor|cotej|confirm|'
                             r'requier|tabla|gráfic|joven|madur|vieja|viejo)\w*|\bhay que\b|'
                             r'\b(?:mediana|tercio central|dos mitades)\b|\d',
                             text, re.IGNORECASE)):
            raise ValueError('Respuesta inválida para la hipsometría.')
        text = ' '.join(text.split())
        return text, {'interpretacion': text}


class HypsometryInterpretation(BasinInterpretationPanel):
    def __init__(self, parent):
        super().__init__(parent, name='HidroCAUMAXInterpretacionHipsometria', request_type=HypsometryRequest,
                         tooltip='La clase es orientativa y se basa en la forma adimensional. '
                                 'Pollinations recibe solo un resumen numérico de las elevaciones.',
                         waiting_text='Esperando la distribución de altitudes…')

    def reset(self, analysis, *, use_outlet_minimum=True):
        if analysis is None:
            self._set_reading()
            return
        curve = curve_plot_data(analysis, free_basin=True, use_outlet_minimum=use_outlet_minimum)
        stats = _altitudes(analysis, curve)
        header = ' · '.join(f'{label} {_altitude(stats[key])}' for key, label in STATISTICS)
        minimum, maximum = stats['minimo'], stats['maximo']
        relief = maximum - minimum if minimum is not None and maximum is not None else None
        hi = curve['hi']
        overview = []
        if relief is not None:
            overview.append(f'El rango de elevaciones es de {_altitude(relief)}, '
                            f'de {_altitude(minimum)} a {_altitude(maximum)}.')
        if relief and hi is not None:
            qualifier = ' estimada' if curve['approximate'] else ''
            overview.append(f'La integral hipsométrica{qualifier} es {format_decimal(hi, ".3f")}.')
        if curve['outlet_reference']:
            overview.append('Las cotas inferiores al cierre se contabilizan en la cota del cierre.')
        elif not use_outlet_minimum:
            overview.append('Se incluyen las cotas originales de las depresiones del MDT.')
        if stats['p90'] is not None:
            span = stats['p90'] - stats['p25']
            fraction = f', el {fmt(100 * span / relief, 1)} % del desnivel' if relief else ''
            overview.append(f'El intervalo entre los percentiles 25 y 90 abarca {_altitude(span)}{fraction}.')
        before = '\n'.join(filter(None, (header, ' '.join(overview))))

        normalized = curve_plot_data(analysis, dimensionless=True, free_basin=True,
                                     use_outlet_minimum=use_outlet_minimum)
        if not normalized['available']:
            shape = ('El desnivel es cero y la forma adimensional queda indefinida.' if relief == 0 else
                     'La distribución adimensional está pendiente de cálculo.')
            self._set_reading(before=before, after=shape)
            return
        fractions, heights = normalized['x'], normalized['y']
        shape = 'Curva adimensional · ' + _shape_reading(fractions, heights)
        summary = json.dumps(dict(altitudes_m=stats, desnivel_m=relief, integral_hipsometrica=hi),
                             ensure_ascii=False, allow_nan=False)
        self._set_reading(dict(purpose='basin_hypsometry', summary=summary), before=before, after=shape)
