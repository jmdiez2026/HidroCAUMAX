"""Display automatic basin-mean P0 and daily-rainfall spatial quantiles.

The controller computes statistics in background after the basin is resolved.
This widget owns portable presentation state, tied to the actual basin geometry,
and the screen/PDF interpolation of its six spatially averaged quantiles.
"""
import copy
import hashlib
from html import escape
import json
import math
from pathlib import Path, PureWindowsPath
from typing import NamedTuple
import re

from qgis.PyQt.QtCore import QBuffer, QEvent, QIODevice, QPointF, QRect, QRectF, QSize, QSignalBlocker, Qt, pyqtSignal, QTimer
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPen, QPolygonF, QTextDocument
from qgis.PyQt.QtWidgets import (
    QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStyle, QStyleOptionComboBox, QStyleOptionSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .basin_hydrology import effective_rainfall
from .po_soil_widget import po_mean_html
from .rainfall_table import FREE_BASIN_EXTERNAL_COLOR, HEADERS as RAINFALL_HEADERS, RainfallTable
from .chart_export import ChartExport
from .chart_workbook import Chart, Series
from .clc2000_widget import Clc2000Widget
from .igme_hydrogeology_widget import IgmeHydrogeologyWidget
from .flow_quantiles import CompactTableHeader, PERIODS, estimate_flow as _estimate_precipitation
from .flow_quantiles import estimate_period as _estimate_period


METHOD = 'piecewise_linear_p_log_t'
_NOT_GIVEN = object()
_PENDING_PRECIPITATION = -0.01
_REL_TOL, _ABS_TOL = 1e-7, 1e-5
_RESULT_KEYS = {'source_path', 'mean_mm', 'basin_area_m2', 'covered_area_m2',
                'valid_area_m2', 'coverage_fraction', 'valid_fraction',
                'pixel_count', 'status', 'notes'}
_STATE_KEYS = {'version', 'basin_fingerprint', 'basin_area_m2', 'p0_result',
               'rainfall_results', 'input_period', 'input_precipitation',
               'extrapolate', 'method'}
_PO_STATE_KEYS = {'po_source', 'po_miteco_result', 'po_internal_result', 'po_internal_info', 'po_siose_result', 'po_siose_info', 'po_soil'}
_PO_SOURCES = {'adr100': 'po', 'miteco500': 'po500', 'internal': 'po_internal'}
_PO_PREFIXES = {'po': 'po', 'po500': 'po_miteco', 'po_internal': 'po_internal'}
_PO_RESULT_KEYS = {'po': 'p0_result', 'po500': 'po_miteco_result', 'po_internal': 'po_internal_result'}
_UNKNOWN_LEGACY_PO = ('Resultado histórico de Po con fuente sin identificar; '
                      'no se atribuye al mapa de 100 m.')


def _number(value):
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


def _scale_number(value):
    return repr(float(value)).removesuffix('.0').replace('.', ',')


def choose_fixed_clip_scale(parent, kind, current_range):
    """Ask for a physical millimetre interval without rounding entered limits."""
    label = {'po': 'P₀', 'po500': 'P₀ (500 m)', 'po_internal': 'P₀ interno', 'pd': 'Pd-T'}[kind]
    dialog = QDialog(parent)
    dialog.setWindowTitle(f'Escala fija de {label}')
    layout = QFormLayout(dialog)
    explanation = QLabel('Usa el mismo intervalo de colores para comparar recortes de ' + label + '.', dialog)
    explanation.setWordWrap(True)
    layout.addRow(explanation)
    low_field, high_field = QLineEdit(dialog), QLineEdit(dialog)
    low_field.setObjectName('HidroCAUMAXClipScaleMinimum')
    high_field.setObjectName('HidroCAUMAXClipScaleMaximum')
    for field in (low_field, high_field):
        field.setMaxLength(40)
    if current_range is not None:
        low_field.setText(_scale_number(current_range[0]))
        high_field.setText(_scale_number(current_range[1]))
    layout.addRow('Mínimo (mm)', low_field)
    layout.addRow('Máximo (mm)', high_field)
    message = QLabel('Introduce valores no negativos con un máximo mayor que el mínimo.', dialog)
    message.setWordWrap(True)
    layout.addRow(message)
    buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel, dialog)
    apply = buttons.button(QDialogButtonBox.Apply)
    apply.setText('Aplicar')
    apply.setDefault(True)
    apply.clicked.connect(dialog.accept)
    buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)

    def limits():
        texts = [field.text().strip() for field in (low_field, high_field)]
        if not all(re.fullmatch(r'[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?',
                                text) for text in texts):
            return None
        low, high = (float(text.replace(',', '.')) for text in texts)
        return (low, high) if math.isfinite(high) and 0 <= low < high else None

    def sync():
        valid = limits() is not None
        message.setVisible(not valid)
        apply.setEnabled(valid)

    low_field.textChanged.connect(sync)
    high_field.textChanged.connect(sync)
    sync()
    try:
        return limits() if dialog.exec_() == QDialog.Accepted else None
    finally:
        dialog.deleteLater()


def _years(value):
    return f'{value:.0f}'


def _tick_number(value):
    # Compact plot ticks keep the axis label clear; stored/table precision stays intact.
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


def _finite(value, minimum=0, strict=False):
    if isinstance(value, bool):
        raise ValueError('Se esperaba un número finito.')
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('Se esperaba un número finito.') from error
    if not math.isfinite(number) or (number <= minimum if strict else number < minimum):
        raise ValueError('Valor fuera del intervalo admisible.')
    return number


def _fingerprint(analysis):
    # Lazy by design: loading this presentation module never requires the engine
    # or a source raster, including when a saved project is displayed offline.
    from .basin_hydrology import basin_fingerprint
    return basin_fingerprint(analysis)


def _area(analysis):
    value = getattr(analysis, 'area_m2', None)
    if value is None:
        value = getattr(getattr(analysis, 'basin', None), 'area_m2', None)
    return _finite(value, strict=True)


def _result(result, area):
    if (not isinstance(result, dict) or not _RESULT_KEYS <= set(result)
            or set(result) - _RESULT_KEYS - {
                'statistics', 'distribution', 'edited_clip_path', 'edited_clip_sha256'}):
        raise ValueError('El resultado hidrológico no contiene los campos esperados.')
    if (not isinstance(result['source_path'], str)
            or result['status'] not in ('ok', 'partial', 'unavailable')
            or not isinstance(result['notes'], list)
            or len(result['notes']) > 1000
            or not all(isinstance(note, str) for note in result['notes'])):
        raise ValueError('La fuente, el estado o las notas no son válidos.')
    basin = _finite(result['basin_area_m2'], strict=True)
    covered = _finite(result['covered_area_m2'])
    valid = _finite(result['valid_area_m2'])
    coverage = _finite(result['coverage_fraction'])
    fraction = _finite(result['valid_fraction'])
    if (not math.isclose(basin, area, rel_tol=_REL_TOL, abs_tol=_ABS_TOL)
            or valid > covered + max(area*_REL_TOL, _ABS_TOL)
            or covered > area + max(area*_REL_TOL, _ABS_TOL)
            or coverage > 1+_REL_TOL or fraction > 1+_REL_TOL
            or not math.isclose(coverage, covered/area, rel_tol=_REL_TOL, abs_tol=1e-9)
            or not math.isclose(fraction, valid/area, rel_tol=_REL_TOL, abs_tol=1e-9)):
        raise ValueError('Las superficies y las coberturas no corresponden a esta cuenca.')
    count = result['pixel_count']
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError('El número de píxeles no es válido.')
    if covered > 0 and count == 0:
        raise ValueError('La superficie cubierta requiere píxeles intersectados.')
    mean = result['mean_mm']
    full = math.isclose(valid, area, rel_tol=_REL_TOL, abs_tol=_ABS_TOL)
    if result['status'] == 'unavailable':
        if mean is not None or valid != 0:
            raise ValueError('Un resultado no disponible debe carecer de media y área válida.')
    else:
        mean = _finite(mean)
        if (result['status'] == 'ok' and not full
                or result['status'] == 'partial' and (valid <= 0 or full)):
            raise ValueError('El estado no corresponde a la cobertura válida indicada.')
    normalised = dict(source_path=result['source_path'], mean_mm=mean,
                basin_area_m2=basin, covered_area_m2=covered, valid_area_m2=valid,
                coverage_fraction=coverage, valid_fraction=fraction,
                pixel_count=count, status=result['status'], notes=list(result['notes']))
    if 'statistics' in result:
        from .raster_statistics import normalise_statistics
        normalised['statistics'] = normalise_statistics(result['statistics'], mean)
    if 'distribution' in result:
        from .raster_profiles import normalise_profile
        normalised['distribution'] = normalise_profile(result['distribution'],mean,valid)
    if 'edited_clip_path' in result:
        path = result['edited_clip_path']
        if (not isinstance(path,str) or len(path)>4096
                or not path.lower().endswith(('.tif','.tiff'))
                or not (Path(path).is_absolute() or PureWindowsPath(path).is_absolute())
                or result['status'] not in ('ok','partial')):
            raise ValueError('Ruta del recorte editado no válida.')
        normalised['edited_clip_path'] = path
    if 'edited_clip_sha256' in result:
        digest = result['edited_clip_sha256']
        if ('edited_clip_path' not in result or not isinstance(digest, str)
                or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest)):
            raise ValueError('Huella del recorte editado no válida.')
        normalised['edited_clip_sha256'] = digest
    return normalised


def _normalise(state):
    if (not isinstance(state, dict) or not _STATE_KEYS <= set(state)
            or set(state) - _STATE_KEYS - _PO_STATE_KEYS - {'rainfall_overrides'}
            or type(state['version']) is not int or state['version'] != 1
            or state['method'] != METHOD):
        raise ValueError('Estado hidrológico de cuenca no compatible.')
    fingerprint = state['basin_fingerprint']
    if (not isinstance(fingerprint, str) or len(fingerprint) != 64
            or any(character not in '0123456789abcdef' for character in fingerprint)):
        raise ValueError('Falta la huella de la cuenca.')
    area = _finite(state['basin_area_m2'], strict=True)
    rainfall = state['rainfall_results']
    if (not isinstance(rainfall, dict)
            or any(period not in {str(p) for p in PERIODS} for period in rainfall)):
        raise ValueError('La precipitación debe corresponder a los seis periodos CAUMAX.')
    overrides = state.get('rainfall_overrides', {})
    if not isinstance(overrides, dict) or set(overrides) - {str(t) for t in PERIODS}:
        raise ValueError('Periodos de precipitación externa no válidos.')
    if type(state['extrapolate']) is not bool:
        raise ValueError('La opción de extrapolación no es válida.')
    precipitation = state['input_precipitation']
    po_source = state.get('po_source', 'miteco500')
    if po_source not in _PO_SOURCES and po_source not in ('siose', 'external', 'none'):
        raise ValueError('La fuente de Po seleccionada no es válida.')
    p0_result = state['p0_result']
    po_miteco = state.get('po_miteco_result')
    if p0_result is not None:
        p0_result = _result(p0_result, area)
    if not (_PO_STATE_KEYS & set(state)) and p0_result is not None:
        # Older CAUMAX sessions used a single Po slot. Its native p0.tif was
        # the 500 m MITECO map, so do not relabel that mean as the 100 m map.
        from .basin_hydrology import po_source_id
        legacy_source = po_source_id(p0_result.get('source_path', ''))
        if legacy_source == 'miteco500':
            po_miteco, p0_result = p0_result, None
        elif legacy_source == 'adr100':
            po_source = 'adr100'
        elif _UNKNOWN_LEGACY_PO not in p0_result['notes']:
            p0_result['notes'].append(_UNKNOWN_LEGACY_PO)
    if po_source == 'adr100' and p0_result is not None and _UNKNOWN_LEGACY_PO in p0_result['notes']:
        po_source = 'miteco500'
    result = dict(version=1, basin_fingerprint=fingerprint, basin_area_m2=area,
                p0_result=p0_result,
                po_miteco_result=None if po_miteco is None else _result(po_miteco, area),
                po_source=po_source,
                rainfall_results={key:_result(value, area) for key,value in rainfall.items()},
                input_period=_finite(state['input_period'], 1, strict=True),
                input_precipitation=None if precipitation is None else _finite(precipitation),
                extrapolate=state['extrapolate'], method=METHOD)
    if state.get('po_siose_result') is not None:
        result['po_siose_result'] = _result(state['po_siose_result'], area)
        info = state.get('po_siose_info', {})
        if not isinstance(info,dict) or not isinstance(info.get('rows',[]),list):
            raise ValueError('Tabla de SIOSE AR inválida.')
        result['po_siose_info'] = copy.deepcopy(info)
    if state.get('po_internal_result') is not None:
        result['po_internal_result'] = _result(state['po_internal_result'], area)
    if state.get('po_internal_info') is not None:
        info = state['po_internal_info']
        if (not isinstance(info, dict) or not isinstance(info.get('overrides', {}), dict)
                or not isinstance(info.get('basis', ''), str)
                or any(not isinstance(info.get(key, []), list) for key in ('codes', 'rows', 'notes'))):
            raise ValueError('Los datos del cálculo interno de Po no son válidos.')
        result['po_internal_info'] = copy.deepcopy(info)
    if 'po_soil' in state:
        from .po_soil import normalise_choice, normalize_comparison, METHODS
        result['po_soil'] = normalise_choice(state['po_soil'])
        for key in ('po_internal_info', 'po_siose_info'):
            info = result.get(key)
            if info is not None:
                if info.get('soil_method', 'hysogs') not in METHODS:
                    raise ValueError('Método de grupos hidrológicos incorrecto.')
                if 'soil_comparison' in info:
                    info['soil_comparison'] = normalize_comparison(info['soil_comparison'])
    if overrides:
        result['rainfall_overrides'] = {key: _finite(value) for key, value in overrides.items()}
    return result


def _reference_notice(has_cedex):
    if not has_cedex:
        return ('Hay datos de Pd-T externos. Sin datos del CEDEX no se pueden consultar '
                'cuantiles ni periodos de retorno. El Método Racional conserva las lluvias externas.')
    return ('Hay datos de Pd-T externos. La consulta de cuantiles y periodos de retorno usa '
            'solo los rásteres del CEDEX como referencia. Sus resultados no se aplican al Método Racional.')


def _means(state):
    records = state['rainfall_results']
    return [records.get(str(period), {}).get('mean_mm') for period in PERIODS]


def _precipitation_forward(state):
    """Interpolate the supplied records, using common cells where available."""
    forward = _estimate_precipitation(state['input_period'], _means(state), state['extrapolate'])
    from .raster_profiles import statistics_for_period
    statistics = statistics_for_period(state) if forward['flow'] is not None else None
    if statistics is not None:
        forward['flow'] = statistics['mean_mm']
    return forward, statistics


def estimate_precipitation_input(state, period):
    """Read Pd for a requested T without changing query controls or reading rasters.

    Return None when that T cannot be estimated from the saved results. Otherwise
    return the full-precision mean, estimate status and a stable source identity;
    invalid state/period input raises ValueError like the existing estimator.
    """
    if state is None:
        return None
    selected = _normalise(state)
    selected['input_period'] = _finite(period, 1, strict=True)
    if selected.get('rainfall_overrides'):
        # With external data the extrapolation setting belongs solely to
        # the reference queries. Do not extend a partial series for the model.
        selected['extrapolate'] = False
    # Only the model consumes the external overrides. The two reference
    # queries and their chart markers use the untouched CEDEX records.
    forward, _statistics = _precipitation_forward(
        dict(selected, rainfall_results=effective_rainfall(selected)))
    if forward['flow'] is None:
        return None
    source_fields = ('source_path', 'edited_clip_path', 'edited_clip_sha256',
                     'mean_mm', 'status', 'coverage_fraction', 'valid_fraction')
    identity = dict(basin_fingerprint=selected['basin_fingerprint'],
                    basin_area_m2=selected['basin_area_m2'], period=selected['input_period'],
                    method=selected['method'], extrapolate=selected['extrapolate'],
                    mean_mm=forward['flow'],
                    sources={key: {name: record.get(name) for name in source_fields}
                             for key, record in selected['rainfall_results'].items()})
    if selected.get('rainfall_overrides'):
        identity['rainfall_overrides'] = selected['rainfall_overrides']
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':'),
                                      allow_nan=False).encode('utf-8')).hexdigest()
    return dict(period=selected['input_period'], mean_mm=forward['flow'],
                source_identity=digest, status=forward['status'],
                extrapolated=forward['extrapolated'])


def _precipitation_inverse(state, means):
    precipitation = state['input_precipitation']
    if precipitation is None:
        return dict(status='unavailable', solutions=[], intervals=[], extrapolated=False)
    return _estimate_period(precipitation, means, state['extrapolate'])


def _external_precipitation_queries(state):
    overrides = state.get('rainfall_overrides', {})
    means = [overrides.get(str(period)) for period in PERIODS]
    return (_estimate_precipitation(state['input_period'], means),
            _precipitation_inverse(dict(state, extrapolate=False), means))


def describe_precipitation_estimates(state, rich_text=False, *, rational_style=False, compact_queries=False):
    state = _normalise(state)
    highlight = lambda text: '<b>'+text+'</b>' if rich_text and not compact_queries else text
    means = _means(state)
    forward, statistics = _precipitation_forward(state)
    inverse = _precipitation_inverse(state, means)

    def rainfall_color(text):
        if not rich_text:
            return text
        weight = '' if compact_queries else '; font-weight:700'
        return f'<span style="color:#C00000{weight}">{text}</span>'

    def rational_mean(value):
        text = rainfall_color(f'= {value:.2f} mm'.replace('.', ','))
        label = f"Pd(T{_years(state['input_period'])})"
        return f'{label} media {text}'

    def rainfall_value(value, units=''):
        if value is None:
            return '—'
        return rainfall_color(f'{value:.2f}'.replace('.', ',') + units)

    def by_source(source, text):
        return f'{source} = {text}' if text != 'Sin estimación' else f'{source} · sin estimación'

    if compact_queries:
        direct_text = (rainfall_value(forward['flow'], ' mm') if forward['flow'] is not None
                       else 'Sin estimación')
        if forward['extrapolated']:
            direct_text += ' (extrapolación)'
    elif forward['flow'] is None:
        direct_text = 'Pd(T): no disponible para este periodo con las medias calculadas.'
    else:
        kind = {'exact':'media del cuantil de la capa', 'interpolated':'interpolación',
                'extrapolated':'extrapolación'}[forward['status']]
        direct_text = (rational_mean(forward['flow']) + f' ({kind}).' if rational_style else
                       f"Pd({_years(state['input_period'])} años) = "
                       f"{highlight(_number(forward['flow']))} mm ({kind}).")

    def describe_inverse(result):
        parts = [f"{highlight(_years(item['period']))} años" for item in result['solutions']]
        for interval in result['intervals']:
            low, high = interval['min_period'], interval['max_period']
            if high is None:
                parts.append(f'desde {highlight(_years(low))} años sin límite superior (meseta)')
            else:
                beginning = 'entre' if interval['min_inclusive'] else 'más de'
                parts.append(f'{beginning} {highlight(_years(low))} y {highlight(_years(high))} años (meseta)')
        if state['input_precipitation'] is None:
            return 'Pendiente de P_Tc-T. También puedes introducir una precipitación.'
        if not parts:
            return 'Sin estimación' if compact_queries else (
                'T(Pd): no disponible para esta precipitación con las medias calculadas.')
        multiple = result['status'] in ('multiple', 'interval')
        label = 'T posibles' if multiple else 'T'
        prefix = '' if compact_queries else f"{label} para Pd media = {_number(state['input_precipitation'])} mm: "
        text = prefix + '; '.join(parts)
        if not compact_queries or multiple or result['extrapolated']:
            text += '.'
        if multiple:
            text += ' Solución no única.'
        if result['extrapolated']:
            text += ' Incluye extrapolación.'
        return text

    inverse_text = describe_inverse(inverse)
    inline = {}
    if compact_queries:
        def period_value(result):
            if result['status'] in ('multiple', 'interval'):
                return 'varios'
            if not result['solutions']:
                return '—'
            value = highlight(_years(result['solutions'][0]['period']))
            return f'≈{value}' if result['extrapolated'] else value

        if inverse['status'] in ('multiple', 'interval'):
            inverse_inline = 'Varias soluciones'
        elif inverse['extrapolated'] and inverse['solutions']:
            inverse_inline = f'{period_value(inverse)} años'
        else:
            inverse_inline = inverse_text if state['input_precipitation'] is not None else 'Pendiente'
        inline = dict(forward_inline=direct_text, inverse_inline=by_source('T-CEDEX', inverse_inline))
    note = ('Promedio espacial de los cuantiles puntuales de precipitación máxima diaria '
            'sobre la parte válida de la cuenca.')
    compare_sources = compact_queries and bool(state.get('rainfall_overrides'))
    if state.get('rainfall_overrides') and not compare_sources:
        note = ('El Método Racional usa Pd-Externo donde hay un valor y Pd-CEDEX en los demás periodos. '
                'Supr borra el valor externo seleccionado.' if rich_text else
                _reference_notice(any(mean is not None for mean in means)))
    if not rich_text:
        note += (' Interpolación lineal de Pd media frente a ln(T), con la inversa sobre los mismos tramos. '
                 'No equivale a una frecuencia de tormenta areal. P₀ se presenta sin aplicar β '
                 'ni otros coeficientes correctores. '
                 + ('Extrapolación permitida.' if state['extrapolate']
                    else 'Sin extrapolación fuera de los cuantiles calculados.'))
    if any(mean is None for mean in means):
        note += ' Los periodos no calculados o sin datos válidos no se sustituyen por cero.'
    if any(result['status'] == 'partial' for result in state['rainfall_results'].values()):
        note += ' Hay coberturas parciales: las medias representan únicamente el área válida indicada.'
    if statistics is not None and forward['flow'] is not None:
        if not compact_queries:
            direct_text = (rational_mean(statistics['mean_mm']) if rational_style else
                           f"Pd({_years(state['input_period'])} años): media {highlight(_number(statistics['mean_mm']))} mm")
            direct_text += f" · mediana {_number(statistics['median_mm'])} mm"
            maximum, minimum, deviation = (('Máx', 'Mín', 'Desv. típ. espacial') if rich_text else
                                           ('Máximo', 'Mínimo', 'Desviación típica espacial'))
            deviation_separator = ' · ' if rich_text else '\n'
            direct_text += (f"\n{maximum}: {_number(statistics['max_mm'])} mm · "
                            f"{minimum}: {_number(statistics['min_mm'])} mm{deviation_separator}"
                            f"{deviation}: {_number(statistics['stddev_mm'])} mm")
        note += ' Los estadísticos de Pd(T) se obtienen interpolando por celda en ln(T), sobre la superficie válida común de las capas.'
    elif forward['flow'] is not None and not compact_queries:
        direct_text += ' Mediana, extremos y desviación: pendientes de recalcular.'
    if compare_sources:
        external_forward, external_inverse = _external_precipitation_queries(state)
        pd = external_forward['flow']
        external_text = rainfall_value(pd, ' mm') if pd is not None else 'Sin estimación'
        external_period = describe_inverse(external_inverse)

        if any(value is not None for value in means):
            direct_text = by_source('Pd-CEDEX', direct_text) + '\n' + by_source('Pd-Externo', external_text)
            inline['forward_inline'] = f"Pd-CEDEX = {rainfall_value(forward['flow'])} · Pd-Externo = {rainfall_value(pd)} mm"
            if state['input_precipitation'] is not None:
                inverse_text = by_source('T-CEDEX', inverse_text) + '\n' + by_source('T-Externo', external_period)
                inline['inverse_inline'] = f'T-CEDEX = {period_value(inverse)} · T-Externo = {period_value(external_inverse)} años'
        else:
            direct_text = by_source('Pd-Externo', external_text)
            inverse_text = by_source('T-Externo', external_period)
            inline['forward_inline'] = direct_text
            if external_inverse['status'] in ('multiple', 'interval'):
                inline['inverse_inline'] = 'T-Externo · varias soluciones'
            elif state['input_precipitation'] is None:
                inline['inverse_inline'] = 'Pendiente'
            else:
                inline['inverse_inline'] = inverse_text
        note += ' Pd-Externo se interpola en ln(T) entre sus propios valores disponibles.'
    elif compact_queries and state['input_precipitation'] is not None:
        inverse_text = by_source('T-CEDEX', inverse_text)
    if rich_text:
        direct_text = direct_text.replace('\n','<br/>')
        inverse_text = inverse_text.replace('\n','<br/>')
    return dict(forward_text=direct_text, inverse_text=inverse_text, method_note=note, **inline)


class PrecipitationPlotInputs(NamedTuple):
    """In-memory manual series without a synthetic basin or raster metadata."""
    query: dict
    known: tuple
    forward: dict
    inverse: dict


def _rainfall_series(state, hidden=()):
    """Keep the original observations separate from the effective calculation."""
    if isinstance(state, PrecipitationPlotInputs):
        cedex = state.query.get('cedex', state.known)
        external = state.query.get('external', ())
    else:
        cedex = ((float(t), result['mean_mm']) for t, result in state['rainfall_results'].items()
                 if result.get('mean_mm') is not None)
        external = ((float(t), pd) for t, pd in state.get('rainfall_overrides', {}).items())
    return dict(cedex=tuple(sorted(cedex)), external=tuple(sorted(external)),
                hidden_series=frozenset(hidden))


def _precipitation_plot_inputs(state, hidden=(), *, compare_sources=False):
    if isinstance(state, PrecipitationPlotInputs):
        return state._replace(query=dict(state.query, rainfall_series=_rainfall_series(state, hidden)))
    state=_normalise(state)
    means=_means(state)
    known=[(float(period),mean) for period,mean in zip(PERIODS,means) if mean is not None]
    forward,_statistics=_precipitation_forward(state)
    inverse=_precipitation_inverse(state, means)
    prepared = dict(state, input_flow=state['input_precipitation'], rainfall_series=_rainfall_series(state, hidden))
    if compare_sources and prepared['rainfall_series']['external']:
        prepared['external_queries'] = _external_precipitation_queries(state)
    return prepared, known, forward, inverse


def render_precipitation_plots(state,width=1100,height=500,font_family=None,*,fit_height=False,
                               selected=None,responsive_pair=False,hidden=(),scale=1,show_cedex_legend=True,
                               compare_sources=False,forward_only=False,hovered_legend=None):
    """Pd uses the same integer ticks and measured margins as the Qci plots."""
    from .quantile_graphics import render
    prepared,known,forward,inverse=_precipitation_plot_inputs(state, hidden, compare_sources=compare_sources)
    return render(prepared,known,forward,inverse,width,height,font_family,quantity='Pd',unit='mm',
                  fit_height=fit_height,selected=selected,period_bounds=(2.,500.),
                  responsive_pair=responsive_pair,scale=scale,
                  show_cedex_legend=show_cedex_legend or 'external_queries' in prepared,
                  forward_only=forward_only,hovered_legend=hovered_legend)


class _PrecipitationPlots(QWidget):
    PLOT_HEIGHT = 237
    PLOT_WIDTH = 600
    MIN_PLOT_HEIGHT = 148

    def __init__(self, parent, *, show_cedex_legend=True, compare_sources=False, forward_only=False):
        super().__init__(parent)
        self._state=None
        self.show_cedex_legend = show_cedex_legend
        self.compare_sources = compare_sources
        self.forward_only = forward_only
        self.hidden_series = set()
        self.hovered_legend = None
        self.selected=None
        self.setMouseTracking(True)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMaximumHeight(self.PLOT_HEIGHT)

    @property
    def state(self):
        return self._state

    @state.setter
    def state(self, value):
        previous = self._state
        if value is None or previous is None:
            self.hidden_series.clear()
            self.selected = None
            if self.hovered_legend is not None:
                self._set_hovered_legend(None)
        else:
            before, after = _rainfall_series(previous), _rainfall_series(value)
            if before != after:
                self.selected = None
                self.hidden_series.intersection_update(k for k in ('cedex', 'external') if after[k])
                if self.forward_only and not self.show_cedex_legend and not after['external']:
                    self.hidden_series.discard('cedex')
                if self.hovered_legend is not None:
                    self._set_hovered_legend(None)
            if isinstance(previous, dict) and isinstance(value, dict) and (
                    previous.get('basin_fingerprint') != value.get('basin_fingerprint')):
                self.hidden_series.clear()
        self._state = value

    def sizeHint(self):
        return QSize(self.PLOT_WIDTH, self.PLOT_HEIGHT)

    def minimumSizeHint(self):
        return QSize(0, self.MIN_PLOT_HEIGHT)

    def heightForWidth(self, width):
        return min(self.PLOT_HEIGHT, max(self.MIN_PLOT_HEIGHT,
                                         round(self.PLOT_HEIGHT * width / self.PLOT_WIDTH)))

    def _render_size(self):
        return self.width(), self.height()

    def export_dataset(self):
        if self.state is None:
            return None
        rain = _rainfall_series(self.state)
        cedex, external = dict(rain['cedex']), dict(rain['external'])
        # Export both observations even when no CEDEX query is possible.
        known = sorted({**cedex, **external}.items())
        if isinstance(self.state, PrecipitationPlotInputs):
            known = tuple(known)
        if not known:
            return None
        period, precipitation = 'Período de retorno (años)', 'Pd media (mm)'
        headers = (period, precipitation)
        columns = [('Pd-CEDEX', 1, '147EB5', 2)]
        external_width = 2 if self.compare_sources else 0
        if external and cedex:
            headers += ('Pd-CEDEX (mm)', 'Pd-Externo (mm)')
            known = tuple((t, pd, cedex.get(t), external.get(t)) for t, pd in known)
            columns = [('Pd-CEDEX', 2, '147EB5', 2), ('Pd-Externo', 3, 'B22263', external_width)]
        elif external:
            columns = [('Pd-Externo', 1, 'B22263', external_width)]

        def series(inverse):
            return tuple(Series(name, col if inverse else 0, 0 if inverse else col,
                                color=color, marker=color, width=width)
                         for name, col, color, width in columns)

        charts = (Chart('Pd vs. T', period, precipitation, series(False), x_log=True, x_range=(2, 500)),)
        if not self.forward_only:
            charts += (Chart('T vs. Pd', precipitation, period, series(True), y_log=True, y_range=(2, 500)),)
        return headers, known, charts

    def plot_layout(self):
        # Hit testing never decodes raster profiles, nor changes the selected T.
        from .quantile_graphics import geometry
        rain = _rainfall_series(self.state, self.hidden_series)
        return geometry(dict(rainfall_series=rain), (), {}, {}, *self._render_size(), self.font().family(),
                        fit_height=True, period_bounds=(2., 500.), responsive_pair=True,
                        show_cedex_legend=self.show_cedex_legend or bool(self.compare_sources and rain['external']),
                        forward_only=self.forward_only)

    def legend_items(self):
        if self.state is None:
            return ()
        layout = self.plot_layout()
        sx, sy = self.width() / layout['width'], self.height() / layout['height']
        return tuple((QRectF(r.x()*sx, r.y()*sy, r.width()*sx, r.height()*sy), key)
                     for r, key, *_ in layout['legend_items'])

    def _set_hovered_legend(self, key):
        self.setCursor(Qt.PointingHandCursor if key else Qt.ArrowCursor)
        if key is None:
            tip = ''
        else:
            label = 'Pd-CEDEX' if key == 'cedex' else 'Pd-Externo'
            tip = f'Mostrar {label}' if key in self.hidden_series else f'Ocultar {label}'
        self.setToolTip(tip)
        if self.hovered_legend != key:
            self.hovered_legend = key
            self.update()

    def mouseMoveEvent(self, event):
        if self.forward_only:
            key = next((key for box, key in self.legend_items() if box.contains(event.pos())), None)
            self._set_hovered_legend(key)
        else:
            on_legend = event.y() < 45 and any(box.contains(event.pos()) for box, _ in self.legend_items())
            self.setCursor(Qt.PointingHandCursor if on_legend else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self.forward_only:
            self._set_hovered_legend(None)
        super().leaveEvent(event)

    def mousePressEvent(self,event):
        if event.button()!=Qt.LeftButton or self.state is None:
            return super().mousePressEvent(event)
        for box, key in self.legend_items():
            if box.contains(event.pos()):
                self.hidden_series.symmetric_difference_update({key})
                self.selected = None
                if self.forward_only:
                    self._set_hovered_legend(key)
                self.update()
                event.accept()
                return
        from .quantile_graphics import pick_linked_curve, plot_curve_point
        layout = self.plot_layout()
        rain = _rainfall_series(self.state)
        x = event.x()*layout['width']/max(1,self.width())
        y = event.y()*layout['height']/max(1,self.height())
        picked = None
        panel_indices = range(len(layout['axes']))
        if self.compare_sources:
            candidates = [pick_linked_curve(layout, rain[key], x, y)
                          for key in ('cedex', 'external') if key not in self.hidden_series]
            picked = min((pair for pair in candidates if pair is not None), default=None,
                         key=lambda pair: min(math.hypot(pos.x() - x, pos.y() - y)
                                              for pos in (plot_curve_point(layout, *pair, i) for i in panel_indices)))
        elif 'external' not in self.hidden_series:
            distances = ((math.hypot(pos.x() - x, pos.y() - y), pair) for pair in rain['external']
                         for pos in (plot_curve_point(layout, *pair, i) for i in panel_indices))
            distance, pair = min(distances, default=(math.inf, None))
            if distance <= 7:
                picked = pair
        if picked is None and not self.compare_sources and 'cedex' not in self.hidden_series:
            picked = pick_linked_curve(layout, rain['cedex'], x, y, tolerance=12.)
        if picked is None:
            return super().mousePressEvent(event)
        self.selected=picked
        self.update()
        event.accept()

    def _render_image(self, scale=1, *, hovered_legend=None):
        width, height = self._render_size()
        if self.state is None:
            image = QImage(max(1, width) * scale, max(1, height) * scale, QImage.Format_RGB32)
            image.fill(Qt.white)
            return image
        png = render_precipitation_plots(self.state, width, height, self.font().family(),
                                         fit_height=True, selected=self.selected, responsive_pair=True,
                                         hidden=self.hidden_series, scale=scale,
                                         show_cedex_legend=self.show_cedex_legend,
                                         compare_sources=self.compare_sources,
                                         forward_only=self.forward_only, hovered_legend=hovered_legend)
        return QImage.fromData(png)

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.drawImage(self.rect(), self._render_image(hovered_legend=self.hovered_legend))
        painter.end()


class _RainfallQuerySpinBox(QDoubleSpinBox):
    def __init__(self, parent):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.lineEdit().textChanged.connect(self.updateGeometry)

    def sizeHint(self):
        hint = super().sizeHint()
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        metrics = self.lineEdit().fontMetrics()
        sample = self.textFromValue(100) + self.suffix()
        text_width = max(map(metrics.horizontalAdvance, (self.text(), sample)))
        text_size = QSize(text_width + 7, metrics.height())
        hint.setWidth(self.style().sizeFromContents(QStyle.CT_SpinBox, option, text_size, self).width())
        return hint

    def minimumSizeHint(self):
        return self.sizeHint()


class _ClipPeriodCombo(QComboBox):
    def sizeHint(self):
        hint = super().sizeHint()
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.rect = QRect(0, 0, hint.width(), hint.height())
        text_field = self.style().subControlRect(
            QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, self)
        metrics = self.fontMetrics()
        label_width = max((metrics.horizontalAdvance(self.itemText(index))
                           for index in range(self.count())), default=0)
        hint.setWidth(label_width + hint.width() - text_field.width() + 4)
        return hint

    def minimumSizeHint(self):
        return self.sizeHint()


class _SingleLineResultRow(QScrollArea):
    """Wrap long factor labels so the complete label and result stay visible."""

    def __init__(self, labels, parent=None, *, compact_first=False):
        super().__init__(parent)
        self._compact_first = compact_first
        self.setFrameShape(QScrollArea.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(0)
        self._content = QWidget(self)
        self._row = QHBoxLayout(self._content)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(6)
        self._labels = tuple(labels)
        self._base_first_font = QFont(self._labels[0].font())
        for index, label in enumerate(self._labels):
            label.setWordWrap(index == 0 and not compact_first)
            label.setSizePolicy(QSizePolicy.Preferred if index == 0 else QSizePolicy.Maximum,
                                QSizePolicy.Preferred if index == 0 else QSizePolicy.Fixed)
            if index == 0:
                label.setMinimumWidth(0)
            self._row.addWidget(label)
        self._row.addStretch(1)
        self.setWidget(self._content)
        self._fitting = False
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self.fit_contents)
        self._content.installEventFilter(self)
        self.fit_contents()

    def fit_contents(self):
        if self._fitting:
            return
        self._fitting = True
        try:
            visible_width = max(1, self.width() - 2 * self.frameWidth())
            value_labels = self._labels[1:]
            values_width = sum(max(label.minimumSizeHint().width(), label.sizeHint().width())
                               for label in value_labels)
            if value_labels:
                values_width += self._row.spacing() * len(value_labels)
            limit = visible_width - values_width
            if self._compact_first:
                # A slightly smaller font only when the original label would
                # crowd the value; preserve its text on a single line.
                label = self._labels[0]
                font = QFont(self._base_first_font)
                width = QFontMetrics(font).horizontalAdvance(label.text()) + 4
                target = max(1, min(limit, int(visible_width * .76)))
                ratio = max(.80, min(1., target / max(1, width)))
                if font.pointSizeF() > 0:
                    font.setPointSizeF(font.pointSizeF() * ratio)
                elif font.pixelSize() > 0:
                    font.setPixelSize(max(1, int(font.pixelSize() * ratio)))
                if label.font() != font:
                    label.setFont(font)
            natural_label_width = max(self._labels[0].minimumSizeHint().width(),
                                      self._labels[0].sizeHint().width())
            label_width = max(1, min(natural_label_width, limit))
            wrapped_height = self._labels[0].heightForWidth(label_width)
            first_height = max(self._labels[0].sizeHint().height(), wrapped_height)
            values_height = max((label.sizeHint().height() for label in value_labels), default=0)
            height = max(first_height, values_height) + 2 * self.frameWidth()
            self._content.setMinimumSize(visible_width, height)
            self._content.resize(visible_width, height)
            self._content.updateGeometry()
            if self.minimumHeight() != height:
                self.setFixedHeight(height)
        finally:
            self._fitting = False

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.LayoutRequest, QEvent.FontChange, QEvent.StyleChange):
            self._fit_timer.start(0)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_contents()


_CLIP_TOGGLE_TIP = (' Vuelve a pulsar para retirar la capa de QGIS y borrar la copia de trabajo. '
                    'Se conservan los originales, las exportaciones y los archivos en uso.')


class BasinHydrologyWidget(QWidget):
    cancel_requested = pyqtSignal()
    changed = pyqtSignal()
    po_clip_requested = pyqtSignal()
    po_export_requested = pyqtSignal()
    pd_clip_requested = pyqtSignal(int)
    pd_export_requested = pyqtSignal()
    pd_period_changed = pyqtSignal(int)
    po_ramp_requested = pyqtSignal(str)
    pd_ramp_requested = pyqtSignal(str)
    clip_scale_requested = pyqtSignal(str)
    clip_auto_scale_requested = pyqtSignal(str)
    buffer_changed = pyqtSignal(str, bool)
    po_edit_requested = pyqtSignal()
    po_action_requested = pyqtSignal(str, str)
    po_source_ramp_requested = pyqtSignal(str, str)
    po_source_buffer_changed = pyqtSignal(str, bool)
    po_source_scale_requested = pyqtSignal(str)
    po_source_auto_scale_requested = pyqtSignal(str)
    po_source_changed = pyqtSignal(str)
    po_source_retired = pyqtSignal(str, object)
    po_soil_changed = pyqtSignal(dict)
    _po500_ramp_requested = pyqtSignal(str)
    _po500_edit_requested = pyqtSignal()
    _po_internal_ramp_requested = pyqtSignal(str)
    _po_internal_edit_requested = pyqtSignal()
    internal_po_overrides_changed = pyqtSignal(dict)
    internal_po_buffer_metres_changed = pyqtSignal(int)
    pd_edit_requested = pyqtSignal()
    k_clip_requested = pyqtSignal()
    k_export_requested = pyqtSignal()
    k_edit_requested = pyqtSignal()
    r_clip_requested = pyqtSignal()
    r_export_requested = pyqtSignal()
    r_edit_requested = pyqtSignal()
    soil_groups_clip_requested = pyqtSignal()
    soil_groups_export_requested = pyqtSignal()
    soil_analysis_changed = pyqtSignal(object)
    soil_group_selected = pyqtSignal(object)

    def __init__(self, parent=None, *, free_basin=False):
        super().__init__(parent)
        self._free_basin = free_basin
        self._analysis = None
        self._po_analysis_grid = None
        # Display only. Never put old means, paths or layers in the calculation state.
        self._po_references = {}
        self._state = None
        self._pending_po_source = None
        self._updating = False
        self._busy = False
        self._rational_precipitation_style = False
        self._pending_form_rainfall = {}
        self._rational_query_defaults = {}
        self._manual_query_inputs = set()
        self._po_export_ready = False
        self._po_clipping = False
        self._po500_export_ready = False
        self._po500_clipping = False
        self._po_internal_clipping = False
        self._po_internal_export_ready = False
        self._internal_enabled = False
        self._internal_buffer_value = 1000
        self._pd_export_ready = False
        self._pd_export_period = None
        self._pd_clipping = False
        self._k_result = None
        self._k_clip_available = False
        self._k_export_ready = False
        self._k_clipping = False
        self._r_result = None
        self._r_clip_available = False
        self._r_export_ready = False
        self._r_clipping = False
        self._soil_clip_available = False
        self._soil_clipping = False
        self._soil_groups_export_ready = False
        self._scale_controls = {}
        self._buffer_available = {'po': False, 'po500': False, 'po_internal': False, 'pd': False, 'k': False, 'r': False}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        self.p0_group = QGroupBox('Umbral de Escorrentía (Po) medio de la cuenca',self)
        self.clc2000_widget = Clc2000Widget(self)
        self.igme_hydrogeology_widget = IgmeHydrogeologyWidget(self)
        self._rainfall_title = 'Precipitación diaria máxima anual en la cuenca'
        self.rainfall_group = QGroupBox(self._rainfall_title, self)
        p0_layout = QVBoxLayout(self.p0_group)
        p0_layout.setContentsMargins(6, 4, 6, 5)
        p0_layout.setSpacing(2)
        self.po_instruction_label = QLabel(
            'Seleccione el ráster Po a utilizar', self.p0_group)
        self.po_instruction_label.setWordWrap(True)
        self.po_instruction_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.po_instruction_label.setMinimumHeight(0)
        self.po_instruction_label.setStyleSheet(
            'QLabel { background-color: #1F5A85; color: white; border: 1px solid #17365D; '
            'border-radius: 3px; padding: 2px 6px; }')
        p0_layout.addWidget(self.po_instruction_label)
        self.po_edit_header = QLabel('Edición ráster recortado', self.p0_group)
        self.po_edit_header.setObjectName('HidroCAUMAXPoEditHeader')
        self.po_edit_header.setWordWrap(True)
        self.po_edit_header.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.po_edit_header.setMinimumHeight(0)
        self.po_edit_header.setStyleSheet(
            "QLabel { background-color: #397DA9; color: white; border: 1px solid #28658E; "
            "border-radius: 3px; padding: 2px 6px; }")
        self._po_source_group = QButtonGroup(self)
        self._po_source_group.setExclusive(False)
        self.po_source_checks = {}
        for source, caption in (
                ('external', 'Capa externa (tif • EPSG25830)'),
                ('adr100', 'AdrlBallesteros 100x100m · MDT ?x?m'),
                ('miteco500', 'MITECO 500x500m · MDT ?x?m'),
                ('internal', 'HidroCAUMAX CLC 25x25m · MDT ?x?')):
            check = QCheckBox(caption, self.p0_group)
            check.setObjectName('HidroCAUMAXPoSource_' + source)
            check.setStyleSheet(
                'QCheckBox { padding: 3px 5px; border: 1px solid #b7c8d6; '
                'border-radius: 3px; } '
                'QCheckBox:checked { background-color: #e4f4ff; '
                'border: 2px solid #0086c9; font-weight: bold; }')
            self._po_source_group.addButton(check)
            check.toggled.connect(
                lambda checked, value=source: self._po_source_toggled(value, checked))
            self.po_source_checks[source] = check
        self.po_source_checks['internal'].hide()
        self._po_source_layout = QGridLayout()
        self._po_source_layout.setHorizontalSpacing(6)
        self._po_source_layout.setVerticalSpacing(2)
        self._po_sources_side_by_side = None
        self._po_actions_on_right = False
        p0_layout.addLayout(self._po_source_layout)
        rainfall_layout = QVBoxLayout(self.rainfall_group)
        if free_basin:
            rainfall_layout.setContentsMargins(5, 5, 5, 5)
            rainfall_layout.setSpacing(3)
        layout.addWidget(self.p0_group)
        layout.addWidget(self.clc2000_widget)
        layout.addWidget(self.igme_hydrogeology_widget)
        layout.addWidget(self.rainfall_group)
        # P₀ and rainfall are evaluated automatically whenever the basin
        # changes; there are no manual calculation buttons in this panel.
        self.p0_label = QLabel('P₀ medio en la cuenca: pendiente de cálculo.',self)
        self.p0_label.setTextFormat(Qt.RichText)
        self.p0_statistics_label = QLabel('Máx, Mín y Desv.: no calculados.',self)
        self.p0_statistics_label.setWordWrap(True)
        self.coverage_label = QLabel('Cobertura: no calculada.',self)
        self.coverage_label.hide()
        self.p0_label.setWordWrap(True)
        self._external_task = None
        self.external_po_path = ''
        self.external_label = QLabel(self.p0_group)
        self.external_statistics_label = QLabel(self.p0_group)
        self.external_coverage_label = QLabel(self.p0_group)
        for label in (self.external_label, self.external_statistics_label, self.external_coverage_label):
            label.setWordWrap(True)
        self.external_coverage_label.hide()
        self.coverage_label.setWordWrap(True)
        # All sources share one visible action bar.
        # Each source retains its independent controls, signals and state.
        self.po_clip_button = QPushButton('Recortar', self.p0_group)
        self.po_export_button = QPushButton('Exportar', self.p0_group)
        for control, asset, tip in (
            (self.po_clip_button, 'recorte_hysogs.svg',
             'Recortar y mostrar en QGIS el P₀ seleccionado con la divisoria del MDT activo.'),
            (self.po_export_button, 'exportar_po_modelo2.svg',
             'Exportar el recorte de P₀ como GeoTIFF con la resolución del ráster en el nombre.')):
            control.setIcon(QIcon(str(Path(__file__).parent / 'assets' / asset)))
            control.setIconSize(QSize(16, 16))
            control.setToolTip(tip)
            control.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
            control.setFixedHeight(24)
            control.setEnabled(False)
        self.po_ramp_button = QPushButton('Rampa', self.p0_group)
        self.po_ramp_button.setObjectName('HidroCAUMAXPoRampButton')
        self.po_ramp_button.setIcon(QIcon(str(Path(__file__).parent / 'assets' /
                                          'rampa_gradiente_modelo2.svg')))
        self.po_ramp_button.setIconSize(QSize(16, 16))
        self.po_ramp_button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
        self.po_ramp_button.setFixedHeight(24)
        self.po_ramp_button.setToolTip('P₀ (mm): paletas multicolor de alto contraste y paletas naturales. Contraste P₂–P₉₈, sin modificar las celdas originales.')
        self.po_ramp_button.setEnabled(False)
        self._attach_ramp_menu(self.po_ramp_button, self.po_ramp_requested, kind='po')
        self.po_clip_button.clicked.connect(lambda checked=False: self.po_clip_requested.emit())
        self.po_export_button.clicked.connect(lambda checked=False: self.po_export_requested.emit())
        self.po_edit_button = self._edit_button(self.p0_group, self.po_edit_requested)
        self._build_extra_po_controls('po500')
        self._build_extra_po_controls('po_internal')
        self._po_buttons = []
        self._po_action_rows = {}
        self._po_action_controls = {}
        self._po_edit_rows = {}
        self._po_toolbar_width = None
        self._po_toolbar_fit_key = None
        self._po_action_bars = {source: self._build_po_action_bar(kind)
                                for source, kind in _PO_SOURCES.items()}
        self._fit_p0_controls(self._group_inner_width(self.p0_group, self.width()))
        self._connect_po_source_actions()
        p0_layout.addSpacing(3)
        p0_layout.addLayout(self._build_soil_groups())
        self.rainfall_table = RainfallTable(len(PERIODS), len(RAINFALL_HEADERS), self,
                                           external_background=FREE_BASIN_EXTERNAL_COLOR if free_basin else None)
        self.rainfall_table.edits_requested.connect(self._edit_rainfall)
        self.rainfall_table.setHorizontalHeader(CompactTableHeader(self.rainfall_table))
        self.rainfall_table.setHorizontalHeaderLabels(RAINFALL_HEADERS)
        self.rainfall_table.setAlternatingRowColors(False)
        self.rainfall_table.setStyleSheet('QTableWidget { background-color:white; alternate-background-color:white; }')
        self.rainfall_table.verticalHeader().setVisible(False)
        row_height=max(self.rainfall_table.fontMetrics().height(),self.rainfall_table.fontMetrics().lineSpacing())+2
        self.rainfall_table.verticalHeader().setMinimumSectionSize(row_height)
        self.rainfall_table.verticalHeader().setDefaultSectionSize(row_height)
        self.rainfall_table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.rainfall_table.horizontalHeader().setMinimumSectionSize(20)
        self.rainfall_table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.rainfall_table.setFixedHeight(6*row_height+self.rainfall_table.horizontalHeader().sizeHint().height()+2*self.rainfall_table.frameWidth())
        self._rainfall_rows_timer=QTimer(self)
        self._rainfall_rows_timer.setSingleShot(True)
        self._rainfall_rows_timer.timeout.connect(self._fit_rainfall_rows)
        self.rainfall_table.horizontalHeader().sectionResized.connect(lambda *_:self._rainfall_rows_timer.start(0))
        self.rainfall_table.resized.connect(self.rainfall_table.fit_columns)
        self.rainfall_table.resized.connect(lambda: self._rainfall_rows_timer.start(0))
        rainfall_layout.addWidget(self.rainfall_table)
        self.hidromet_button = None
        if free_basin:
            from .hidromet_controller import make_hidromet_button

            self.hidromet_button = make_hidromet_button(
                self.rainfall_group, background=FREE_BASIN_EXTERNAL_COLOR, keep_icon_color=True)
            self.hidromet_button.setText('Abrir\nHidroMET')
            self.hidromet_button.setAccessibleName('Abrir HidroMET')
            self.hidromet_button.setObjectName('HidroCAUMAXBasinHidromet')
            self.hidromet_button.setToolTip('Importar los cuantiles de un proyecto .json de HidroMET a las celdas vacías de Pd-Externo.')
            self.hidromet_button.setIconSize(QSize(14, 14))
            self.hidromet_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
            self.hidromet_button.clicked.connect(self._open_hidromet)
        self.reference_notice = QLabel(self.rainfall_group)
        self.reference_notice.setWordWrap(True)
        self.reference_notice.setStyleSheet(
            'QLabel { background: #eaf3fb; color: #173c59; border-left: 3px solid #147eb5; padding: 4px; }')
        self.reference_notice.hide()
        rainfall_layout.addWidget(self.reference_notice)
        controls = QGridLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setHorizontalSpacing(2 if free_basin else 4)
        controls.setVerticalSpacing(2)
        query_spin_type = _RainfallQuerySpinBox if free_basin else QDoubleSpinBox
        self.period_spin = query_spin_type(self)
        self.period_spin.setDecimals(0)
        self.period_spin.setRange(2,1e9)
        self.period_spin.setValue(100)
        self.period_spin.setSuffix(' años')
        self.precipitation_spin = query_spin_type(self)
        self.precipitation_spin.setDecimals(2)
        self.precipitation_spin.setRange(0,1e9)
        self.precipitation_spin.setValue(100)
        self.precipitation_spin.setSuffix(' mm')
        if not free_basin:
            control_width = max(110, self.precipitation_spin.fontMetrics().horizontalAdvance('9999,99 mm') + 24)
            self.period_spin.setFixedWidth(control_width)
            self.precipitation_spin.setFixedWidth(control_width)
        self.forward_label,self.inverse_label = QLabel(self),QLabel(self)
        result_font = QFont(self.font());result_font.setBold(False)
        for label in (self.forward_label,self.inverse_label):
            label.setWordWrap(not free_basin)
            label.setTextFormat(Qt.RichText)
            label.setFont(result_font)
            if free_basin:
                label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._period_label = QLabel('T → Pd-T' if free_basin else 'Consultar T -> Pd-T', self)
        self._precipitation_label = QLabel('Pd-T → T' if free_basin else 'Consultar Pd-T -> T', self)
        controls.addWidget(self._period_label,0,0)
        controls.addWidget(self.period_spin,0,1)
        controls.addWidget(self.forward_label,0,2)
        controls.addWidget(self._precipitation_label,1,0)
        controls.addWidget(self.precipitation_spin,1,1)
        controls.addWidget(self.inverse_label,1,2)
        if self.hidromet_button is not None:
            controls.addWidget(self.hidromet_button, 0, 3, 2, 1)
        controls.setColumnStretch(2,1)
        rainfall_layout.addLayout(controls)
        self._query_layout = controls
        self._query_compact = False
        self._query_inline_results = ()
        self._query_fit_key = None
        # CEDEX tools sit immediately below the inverse query, above the
        # methodological explanation and plots. The selector chooses one of
        # the six actual source rasters; an interpolated T is never invented.
        self._pd_rows = QVBoxLayout()
        self._pd_rows.setSpacing(3)
        pd_row = QHBoxLayout()
        pd_row.setSpacing(3 if free_basin else 4)
        self.pd_clip_button = QPushButton('Recortar' if free_basin else 'Recorte capa Pd-T', self.rainfall_group)
        self.pd_period_combo = _ClipPeriodCombo(self.rainfall_group)
        self.pd_period_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        for period in PERIODS:
            self.pd_period_combo.addItem(f'{period} años', int(period))
        self.pd_period_combo.setCurrentIndex(self.pd_period_combo.findData(100))
        self.pd_period_combo.setToolTip(
            'Período de retorno de la capa ráster CEDEX que se utilizará para el recorte.')
        self.pd_clip_button.setToolTip(
            'Recortar la capa CEDEX del período seleccionado con la divisoria activa.' + _CLIP_TOGGLE_TIP)
        self.pd_export_button = None
        raster_buttons = [(self.pd_clip_button, 'recorte_pd_modelo2.svg')]
        if not free_basin:
            self.pd_export_button = QPushButton('Exportar capa Pd-T', self.rainfall_group)
            self.pd_export_button.setToolTip(
                'Exportar el recorte Pd-T como GeoTIFF con su período de retorno en el nombre.')
            self.pd_export_button.clicked.connect(
                lambda checked=False: self.pd_export_requested.emit())
            raster_buttons.append((self.pd_export_button, 'exportar_pd_modelo3.svg'))
        for button, asset in raster_buttons:
            button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / asset)))
            button.setIconSize(QSize(16, 16))
            button.setEnabled(False)
            button.setFixedHeight(24)
            button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
            button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.pd_period_combo.setFixedHeight(24)
        self.pd_period_combo.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.pd_ramp_button = QPushButton('Rampa', self.rainfall_group)
        self.pd_ramp_button.setObjectName('HidroCAUMAXPdRampButton')
        self.pd_ramp_button.setIcon(QIcon(str(Path(__file__).parent / 'assets' /
                                          'rampa_pd_modelo2.svg')))
        self.pd_ramp_button.setIconSize(QSize(16, 16))
        self.pd_ramp_button.setFixedHeight(24)
        self.pd_ramp_button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
        self.pd_ramp_button.setEnabled(False)
        self.pd_ramp_button.setToolTip('Pd-T (mm): siete paletas de lluvia, gradación continua de mínimo a máximo. No modifica el ráster.')
        self._attach_ramp_menu(self.pd_ramp_button, self.pd_ramp_requested, kind='pd')
        self.pd_clip_button.clicked.connect(
            lambda checked=False: self.pd_clip_requested.emit(self.selected_pd_period()))
        self.pd_period_combo.currentIndexChanged.connect(self._pd_period_changed)
        self.pd_edit_button = self._edit_button(self.rainfall_group, self.pd_edit_requested)
        self.pd_edit_controls, self.pd_buffer_check = self._buffer_controls(
            self.pd_edit_button, 'pd', buffer_first=True)
        self._pd_buttons = (self.pd_clip_button, self.pd_period_combo, self.pd_ramp_button,
                            *(() if free_basin else (self.pd_export_button,)), self.pd_edit_controls)
        for control in self._pd_buttons:
            pd_row.addWidget(control, 0, Qt.AlignVCenter)
        pd_row.addStretch()
        if free_basin:
            from .storm_blocks_widget import _HorizontalControlArea

            bar = QWidget(self.rainfall_group)
            bar.setLayout(pd_row)
            pd_row.setContentsMargins(0, 0, 0, 0)
            self.pd_edit_controls.layout().setSpacing(3)
            self.pd_edit_button.setText('Editar')
            for button in (self.pd_clip_button, self.pd_ramp_button, self.pd_edit_button):
                button.setIconSize(QSize(12, 12))
                button.setStyleSheet('QPushButton { padding: 1px 2px; min-height: 0px; }')
            self._pd_toolbar = _HorizontalControlArea(bar, self.rainfall_group)
            self._pd_rows.addWidget(self._pd_toolbar)
            self._pd_toolbar_fit_key = None
        else:
            self._pd_rows.addLayout(pd_row)
        self._pd_bands = (self._pd_buttons,)
        rainfall_layout.addLayout(self._pd_rows)
        self.method_label = QLabel(self)
        self.method_label.setWordWrap(True)
        rainfall_layout.addWidget(self.method_label)
        self.method_label.setVisible(not free_basin)
        self.plots = _PrecipitationPlots(self, show_cedex_legend=not free_basin, compare_sources=free_basin,
                                         forward_only=free_basin)
        self.precipitation_export = ChartExport(self.plots, self.plots.export_dataset, 'Cuantiles Pd-T',
                                                render=lambda: self.plots._render_image(scale=3),
                                                show_button=not free_basin)
        rainfall_layout.addWidget(self.precipitation_export)
        rainfall_layout.addWidget(self._build_torrentiality(), 0, Qt.AlignLeft)
        rainfall_layout.addWidget(self._build_erosivity(), 0, Qt.AlignLeft)
        rainfall_layout.addStretch()
        self._refresh_soil_actions()
        self._statistics_layout_timer=QTimer(self)
        self._statistics_layout_timer.setSingleShot(True)
        self._statistics_layout_timer.timeout.connect(self._fit_statistic_labels)
        self.status_label = QLabel('Selecciona una cuenca para calcular sus datos hidrológicos.',self)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.cancel_button = QPushButton('Cancelar cálculo',self)
        self.cancel_button.setStyleSheet('QPushButton { padding: 3px 14px; min-height: 0px; }')
        self.cancel_button.hide()
        layout.addWidget(self.cancel_button)
        self.cancel_button.clicked.connect(lambda checked=False:self.cancel_requested.emit())
        self.period_spin.valueChanged.connect(lambda value:self._changed('input_period',float(value)))
        self.precipitation_spin.valueChanged.connect(
            lambda value: self._changed('input_precipitation', None if value < 0 else float(value)))
        self._refresh()
        QTimer.singleShot(0,self._fit_statistic_labels)

    def _build_extra_po_controls(self, kind):
        prefix = _PO_PREFIXES[kind] + '_'
        for suffix, original in (('label', self.p0_label),
                                 ('statistics_label', self.p0_statistics_label),
                                 ('coverage_label', self.coverage_label)):
            label = QLabel(original.text(), self.p0_group)
            label.setWordWrap(True)
            label.setTextFormat(original.textFormat())
            if kind == 'po_internal' or suffix == 'coverage_label':
                label.hide()
            setattr(self, prefix + suffix, label)
        for suffix, original in (('clip_button', self.po_clip_button),
                                 ('export_button', self.po_export_button),
                                 ('ramp_button', self.po_ramp_button)):
            button = QPushButton(original.text(), self.p0_group)
            button.setIcon(original.icon())
            button.setIconSize(original.iconSize())
            button.setToolTip(original.toolTip())
            button.setStyleSheet(original.styleSheet())
            button.setFixedHeight(original.height())
            button.setEnabled(False)
            setattr(self, prefix + suffix, button)
        ramp = getattr(self, prefix + 'ramp_button')
        ramp.setObjectName('HidroCAUMAXPo' + ('Miteco' if kind == 'po500' else 'Internal') + 'RampButton')
        self._attach_ramp_menu(ramp, getattr(self, f'_{kind}_ramp_requested'), kind=kind)
        edit = self._edit_button(self.p0_group, getattr(self, f'_{kind}_edit_requested'))
        setattr(self, prefix + 'edit_button', edit)

    def _build_po_action_bar(self, kind):
        prefix = _PO_PREFIXES[kind] + '_'
        bar = QWidget(self.p0_group)
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(0, 1, 0, 0)
        layout.setSpacing(2)
        clip, edit, ramp, export = buttons = tuple(
            getattr(self, prefix + action + '_button') for action in ('clip', 'edit', 'ramp', 'export'))
        edit.setText('Editar')
        self._po_buttons.extend(buttons)
        for button in buttons:
            button.setAutoDefault(False)
            button.setIconSize(QSize(14, 14))
            button.setStyleSheet('QPushButton { padding: 1px 2px; min-height: 0px; }')
            button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        check = self._buffer_check(bar, kind)
        setattr(self, prefix + 'buffer_check', check)
        if kind == 'po_internal':
            distance = QSpinBox(bar)
            distance.setSuffix(' m')
            distance.setRange(1, 10000)
            distance.setKeyboardTracking(False)
            distance.setValue(self._internal_buffer_value)
            distance.setToolTip('Distancia de la franja exterior de la cuenca en metros.')
            distance.setEnabled(False)
            distance.editingFinished.connect(self._internal_buffer_edited)
            check.toggled.connect(distance.setEnabled)
        else:
            distance = QLineEdit('—', bar)
            distance.setReadOnly(True)
            distance.setAlignment(Qt.AlignCenter)
            distance.setFixedWidth(distance.fontMetrics().horizontalAdvance('10000 m') + 12)
            distance.setToolTip('El recorte determina automáticamente el ancho del buffer en metros.')
        setattr(self, prefix + 'buffer_metres', distance)
        row = QHBoxLayout()
        row.setSpacing(2)
        for control in (clip, check, distance, edit, ramp, export):
            row.addWidget(control)
        row.addStretch()
        layout.addLayout(row)
        source = next(source for source, value in _PO_SOURCES.items() if value == kind)
        self._po_action_rows[source] = row
        self._po_action_controls[source] = (clip, check, distance, edit, ramp, export)
        bar.hide()
        return bar

    def _internal_buffer_edited(self):
        value = self.po_internal_buffer_metres.value()
        if self.po_internal_buffer_check.isChecked() and value != self._internal_buffer_value:
            self._internal_buffer_value = value
            self.internal_po_buffer_metres_changed.emit(value)

    def set_internal_po_buffer_metres(self, metres):
        with QSignalBlocker(self.po_internal_buffer_metres):
            self.po_internal_buffer_metres.setValue(int(metres))
            self._internal_buffer_value = self.po_internal_buffer_metres.value()

    def _connect_po_source_actions(self):
        for signal, action in ((self.po_clip_requested, 'clip'),
                               (self.po_export_requested, 'export'),
                               (self.po_edit_requested, 'edit')):
            signal.connect(lambda value=action: self.po_action_requested.emit(self._po_grid_source(), value))
        self.po_ramp_requested.connect(lambda ramp: self.po_source_ramp_requested.emit(self._po_grid_source(), ramp))
        for source in ('miteco500', 'internal'):
            kind = _PO_SOURCES[source]
            for action in ('clip', 'export'):
                button = getattr(self, f'{_PO_PREFIXES[kind]}_{action}_button')
                button.clicked.connect(
                    lambda checked=False, s=source, op=action: self.po_action_requested.emit(s, op))
            getattr(self, f'_{kind}_edit_requested').connect(
                lambda s=source: self.po_action_requested.emit(s, 'edit'))
            getattr(self, f'_{kind}_ramp_requested').connect(
                lambda ramp, s=source: self.po_source_ramp_requested.emit(s, ramp))
        sources = {kind: source for source, kind in _PO_SOURCES.items()}
        self.buffer_changed.connect(
            lambda kind, visible: self.po_source_buffer_changed.emit(self._po_grid_source() if kind == 'po' else sources[kind], visible)
            if kind in sources else None)
        self.clip_scale_requested.connect(
            lambda kind: self.po_source_scale_requested.emit(self._po_grid_source() if kind == 'po' else sources[kind]) if kind in sources else None)
        self.clip_auto_scale_requested.connect(
            lambda kind: self.po_source_auto_scale_requested.emit(self._po_grid_source() if kind == 'po' else sources[kind]) if kind in sources else None)

    def _build_torrentiality(self):
        self.k_group = QWidget(self.rainfall_group)
        self.k_group.setObjectName('HidroCAUMAXTorrentialitySection')
        layout = QVBoxLayout(self.k_group)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(3)
        self.k_title_label = QLabel('Torrencialidad de la lluvia (CEDEX, 500x500m)', self.k_group)
        bold = QFont(self.font())
        bold.setBold(True)
        self.k_title_label.setFont(bold)
        self.k_title_label.setWordWrap(True)
        layout.addWidget(self.k_title_label)
        self.k_factor_label = QLabel('Factor de Torrencialidad: K (I1/Id) =', self.k_group)
        self.k_value_label = QLabel('—', self.k_group)
        self.k_value_label.setObjectName('HidroCAUMAXTorrentialityValue')
        self.k_value_label.setFont(bold)
        self.k_value_label.setStyleSheet('QLabel { color: #C00000; }')
        self.k_result_row = _SingleLineResultRow((self.k_factor_label, self.k_value_label), self.k_group, compact_first=True)
        self.k_factor_label.setWordWrap(False)
        layout.addWidget(self.k_result_row)
        self.k_status_label = QLabel('Pendiente de cálculo.', self.k_group)
        self.k_status_label.setWordWrap(True)
        self.k_status_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.k_status_label)
        self.k_clip_button = QPushButton('Recortar capa K', self.k_group)
        self.k_export_button = QPushButton('Exportar capa K', self.k_group)
        for button, asset, tip in (
                (self.k_clip_button, 'recorte_pd_modelo2.svg',
                 'Recortar el factor de torrencialidad con la divisoria activa.' + _CLIP_TOGGLE_TIP),
                (self.k_export_button, 'exportar_pd_modelo3.svg',
                 'Exportar el recorte del factor de torrencialidad como GeoTIFF.')):
            button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / asset)))
            button.setIconSize(QSize(16, 16))
            button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
            button.setFixedHeight(24)
            button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            button.setToolTip(tip)
            button.setEnabled(False)
        self.k_clip_button.clicked.connect(lambda checked=False: self.k_clip_requested.emit())
        self.k_export_button.clicked.connect(lambda checked=False: self.k_export_requested.emit())
        self.k_edit_button = self._edit_button(self.k_group, self.k_edit_requested)
        self.k_edit_controls, self.k_buffer_check = self._buffer_controls(
            self.k_edit_button, 'k', buffer_first=True)
        self._k_buttons = (self.k_clip_button, self.k_export_button, self.k_edit_controls)
        self._k_rows = QVBoxLayout()
        self._k_rows.setSpacing(3)
        self._k_bands = None
        layout.addLayout(self._k_rows)
        self._fit_k_buttons(max(1, self.width() - 24))
        return self.k_group

    def set_torrentiality_result(self, record, status=''):
        """Display K separately from the portable P₀/Pd hydrology schema."""
        self._k_result = None
        self.k_value_label.setText('—')
        self.k_value_label.setToolTip('')
        if isinstance(record, dict) and record.get('status') in ('ok', 'partial'):
            try:
                mean = _finite(record.get('mean'), strict=True)
                _finite(record.get('valid_area_m2'), strict=True)
            except ValueError:
                pass
            else:
                self._k_result = copy.deepcopy(record)
                self.k_value_label.setText(f'{mean:.2f}'.replace('.', ','))
                self.k_value_label.setToolTip(str(record.get('source_path') or ''))
        text = str(status)
        if not text:
            text = ('Cobertura parcial de la cuenca.' if self._k_result is not None
                    and self._k_result['status'] == 'partial' else '' if self._k_result is not None
                    else 'Sin dato válido.' if record is not None else 'Pendiente de cálculo.')
        self.k_status_label.setText(text)
        self.k_status_label.setVisible(bool(text))
        self.k_result_row.fit_contents()
        self._fit_k_height()
        self.k_group.updateGeometry()

    def _build_erosivity(self):
        self.r_group = QWidget(self.rainfall_group)
        self.r_group.setObjectName('HidroCAUMAXErosivitySection')
        layout = QVBoxLayout(self.r_group)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(3)
        bold = QFont(self.font())
        bold.setBold(True)
        self.r_title_label = QLabel('Erosividad de la lluvia: Factor R - USLE (MITECO · INES, 25x25m)', self.r_group)
        self.r_title_label.setFont(bold)
        self.r_title_label.setWordWrap(True)
        layout.addWidget(self.r_title_label)
        self.r_factor_label = QLabel('Factor R medio =', self.r_group)
        self.r_value_label = QLabel('—', self.r_group)
        self.r_value_label.setObjectName('HidroCAUMAXErosivityValue')
        self.r_value_label.setFont(bold)
        self.r_value_label.setStyleSheet('QLabel { color: #C00000; }')
        self.r_units_label = QLabel(self.r_group)
        self.r_units_label.setTextFormat(Qt.PlainText)
        self.r_result_row = _SingleLineResultRow((self.r_factor_label, self.r_value_label, self.r_units_label), self.r_group)
        layout.addWidget(self.r_result_row)
        self.r_stats_label = QLabel('Máximo: — · Mínimo: — · Desv. típica: —', self.r_group)
        self.r_source_label = QLabel(self.r_group)
        self.r_status_label = QLabel('Pendiente de cálculo.', self.r_group)
        for label in (self.r_stats_label, self.r_status_label):
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        self.r_units_label.hide()
        self.r_source_label.hide()
        self.r_clip_button = QPushButton('Recortar capa R', self.r_group)
        self.r_export_button = QPushButton('Exportar capa R', self.r_group)
        for button, asset, tip in (
                (self.r_clip_button, 'recorte_pd_modelo2.svg',
                 'Recortar el factor R de erosividad con la divisoria activa.' + _CLIP_TOGGLE_TIP),
                (self.r_export_button, 'exportar_pd_modelo3.svg',
                 'Exportar el recorte del factor R como GeoTIFF.')):
            button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / asset)))
            button.setIconSize(QSize(16, 16))
            button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
            button.setFixedHeight(24)
            button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            button.setToolTip(tip)
            button.setEnabled(False)
        self.r_clip_button.clicked.connect(lambda checked=False: self.r_clip_requested.emit())
        self.r_export_button.clicked.connect(lambda checked=False: self.r_export_requested.emit())
        self.r_edit_button = self._edit_button(self.r_group, self.r_edit_requested)
        self.r_edit_button.setText('Editar Raster')
        self.r_edit_controls, self.r_buffer_check = self._buffer_controls(
            self.r_edit_button, 'r', buffer_first=True)
        self._r_buttons = (self.r_clip_button, self.r_export_button, self.r_edit_controls)
        self._r_rows = QVBoxLayout()
        self._r_rows.setSpacing(3)
        self._r_bands = None
        layout.addLayout(self._r_rows)
        self._fit_r_buttons(max(1, self.width() - 24))
        return self.r_group

    def set_erosivity_result(self, record, status=''):
        """Display R in its source units, independently of P₀/Pd and native inputs."""
        self._r_result = None
        self.r_value_label.setText('—')
        self.r_value_label.setToolTip('')
        statistics = dict.fromkeys(('maximum', 'minimum', 'stddev'), '—')
        if isinstance(record, dict) and record.get('status') in ('ok', 'partial'):
            try:
                mean = _finite(record.get('mean'))
                _finite(record.get('valid_area_m2'), strict=True)
            except ValueError:
                pass
            else:
                self._r_result = copy.deepcopy(record)
                self.r_value_label.setText(f'{mean:.2f}'.replace('.', ','))
                self.r_value_label.setToolTip(str(record.get('source_path') or ''))
                for key in statistics:
                    try:
                        value = _finite(record.get(key))
                    except ValueError:
                        continue
                    statistics[key] = f'{value:.2f}'.replace('.', ',')
        self.r_stats_label.setText('Máximo: {maximum} · Mínimo: {minimum} · Desv. típica: {stddev}'.format(**statistics))
        units = str(self._r_result.get('source_units') or '') if self._r_result is not None else ''
        source = str(self._r_result.get('source_label') or self._r_result.get('source_path') or '') if self._r_result is not None else ''
        self.r_units_label.setText('Unidades: ' + (units or 'no especificadas en la fuente.'))
        self.r_units_label.setVisible(self._r_result is not None)
        self.r_source_label.setText('Fuente: ' + source if source else '')
        self.r_source_label.setToolTip(str(record.get('source_path') or '') if self._r_result is not None else '')
        self.r_source_label.hide()
        text = str(status)
        if not text:
            text = ('Cobertura parcial de la cuenca.' if self._r_result is not None
                    and self._r_result['status'] == 'partial' else '' if self._r_result is not None
                    else 'Sin dato válido.' if record is not None else 'Pendiente de cálculo.')
        self.r_status_label.setText(text)
        self.r_status_label.setVisible(bool(text))
        self.r_result_row.fit_contents()
        self._fit_r_height()
        self.r_group.updateGeometry()

    def set_r_clipping(self, active):
        self._r_clipping = bool(active)
        self._refresh_r_actions()

    def set_r_clip_export_available(self, available):
        self._r_export_ready = bool(available)
        self._refresh_r_actions()

    def set_r_clip_available(self, available):
        self._r_clip_available = bool(available)
        self._refresh_r_actions()

    def _refresh_r_actions(self):
        ready = not self._busy and not self._r_clipping
        self.r_clip_button.setEnabled(self._r_clip_available and ready)
        exported = self._r_export_ready and ready
        self.r_export_button.setEnabled(exported)
        self.r_edit_button.setEnabled(exported)
        self.r_buffer_check.setEnabled(exported and self._buffer_available['r'])

    def _reset_erosivity(self):
        self._r_clip_available = self._r_export_ready = self._r_clipping = False
        self.set_erosivity_result(None)
        self.set_clip_buffer_available('r', False, visible=False)

    def set_rational_precipitation_style(self, enabled):
        """Opt into the IC-5.2 Pd label without changing persisted hydrology."""
        enabled = bool(enabled)
        if self._rational_precipitation_style != enabled:
            self._rational_precipitation_style = enabled
            self._refresh()

    def set_k_clipping(self, active):
        self._k_clipping = bool(active)
        self._refresh_k_actions()

    def set_k_clip_export_available(self, available):
        self._k_export_ready = bool(available)
        self._refresh_k_actions()

    def set_k_clip_available(self, available):
        self._k_clip_available = bool(available)
        self._refresh_k_actions()

    def _refresh_k_actions(self):
        ready = not self._busy and not self._k_clipping
        self.k_clip_button.setEnabled(self._k_clip_available and ready)
        exported = self._k_export_ready and ready
        self.k_export_button.setEnabled(exported)
        self.k_edit_button.setEnabled(exported)
        self.k_buffer_check.setEnabled(exported and self._buffer_available['k'])

    def _reset_torrentiality(self):
        self._k_clip_available = self._k_export_ready = self._k_clipping = False
        self.set_torrentiality_result(None)
        self.set_clip_buffer_available('k', False, visible=False)

    def _fit_k_buttons(self, width):
        self._fit_factor_buttons('k', width)

    def _fit_r_buttons(self, width):
        self._fit_factor_buttons('r', width)

    def _fit_factor_buttons(self, kind, width):
        bands, band, used = [], [], 0
        for control in getattr(self, f'_{kind}_buttons'):
            minimum = self._control_width(control)
            if band and used + 4 + minimum > width:
                bands.append(tuple(band))
                band, used = [], 0
            used += (4 if band else 0) + minimum
            band.append(control)
        bands.append(tuple(band))
        bands = tuple(bands)
        if bands == getattr(self, f'_{kind}_bands'):
            return
        setattr(self, f'_{kind}_bands', bands)
        rows = getattr(self, f'_{kind}_rows')
        while rows.count():
            row = rows.takeAt(0)
            while row.count():
                row.takeAt(0)
            row.deleteLater()
        for band in bands:
            row = QHBoxLayout()
            row.setSpacing(4)
            for control in band:
                row.addWidget(control)
            row.addStretch()
            rows.addLayout(row)

    def _fit_k_height(self):
        self._fit_factor_height(self.k_group)

    def _fit_r_height(self):
        self._fit_factor_height(self.r_group)

    @staticmethod
    def _fit_factor_height(group):
        # A wider legacy parent may ask heightForWidth using its own width,
        # although this section is constrained to the visible scroll width.
        width = group.minimumWidth() or group.width()
        height = group.heightForWidth(max(1, width))
        if height > 0 and group.minimumHeight() != height:
            group.setMinimumHeight(height)

    def _build_soil_groups(self):
        self._soil_groups_layout = layout = QGridLayout()
        layout.setHorizontalSpacing(4)
        layout.setVerticalSpacing(2)
        layout.setColumnStretch(2, 1)
        self._soil_groups_side_by_side = True

        self._soil_heading = heading = QLabel('Grupos hidrológicos (HYSOGs)', self.p0_group)
        heading.setWordWrap(True)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        layout.addWidget(heading, 0, 0, 1, 3)

        self._soil_groups_result = result = QWidget(self.p0_group)
        results_layout = QVBoxLayout(result)
        results_layout.setContentsMargins(0, 0, 0, 0)
        results_layout.setSpacing(0)
        self.soil_groups_status_label = QLabel('Pendiente de cálculo.', result)
        self.soil_groups_status_label.setWordWrap(True)
        results_layout.addWidget(self.soil_groups_status_label)

        self.soil_groups_table = table = QTableWidget(0, 3, result)
        table.setHorizontalHeader(CompactTableHeader(table))
        table.setHorizontalHeaderLabels(('Grupo', 'Superficie (km²)', 'Superficie (%)'))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setSelectionMode(QTableWidget.SingleSelection)
        table.itemSelectionChanged.connect(
            lambda: self.soil_group_selected.emit(self._selected_soil_group()))
        table.hide()
        results_layout.addWidget(table, 0, Qt.AlignLeft | Qt.AlignTop)
        layout.addWidget(result, 1, 0, Qt.AlignTop)

        self._soil_groups_actions = actions = QWidget(self.p0_group)
        self._soil_groups_action_layout = controls = QVBoxLayout(actions)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(2)
        self.soil_groups_clip_button = QPushButton('Recortar', actions)
        self.soil_groups_export_button = QPushButton('Exportar', actions)
        for button, asset, tip, signal in (
            (self.soil_groups_clip_button, 'recorte_hysogs.svg',
             'Recortar HYSOGs250m con la divisoria activa.' + _CLIP_TOGGLE_TIP, self.soil_groups_clip_requested),
            (self.soil_groups_export_button, 'exportar_po_modelo2.svg',
             'Exportar el recorte HYSOGs como GeoTIFF.', self.soil_groups_export_requested),
        ):
            button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / asset)))
            button.setIconSize(QSize(16, 16))
            button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
            button.setFixedHeight(24)
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False, target=signal: target.emit())
            controls.addWidget(button)
        layout.addWidget(actions, 1, 1, Qt.AlignTop)
        self._fit_soil_groups_table()
        return layout

    def set_soil_clip_available(self, available):
        self._soil_clip_available = bool(available)
        self._refresh_soil_actions()

    def set_soil_clipping(self, active):
        self._soil_clipping = bool(active)
        self._refresh_soil_actions()

    def set_soil_groups_export_available(self, available):
        self._soil_groups_export_ready = bool(available)
        self._refresh_soil_actions()

    def _refresh_soil_actions(self):
        self.soil_groups_clip_button.setEnabled(self._soil_clip_available and not self._soil_clipping)
        self.soil_groups_export_button.setEnabled(self._soil_clip_available and self._soil_groups_export_ready)

    def set_soil_groups_status(self, text):
        if hasattr(self, 'group_comparison'):
            self.group_comparison.set_status('hysogs', text)
        self.soil_groups_status_label.setText(text)
        self.soil_groups_status_label.setVisible(bool(text) and self.soil_groups_table.isHidden())

    def _selected_soil_group(self):
        table = self.soil_groups_table
        selected = table.selectionModel().selectedRows()
        return table.item(selected[0].row(), 0).text() if selected else None

    def select_soil_group(self, group):
        if self._internal_enabled and group is not None:
            self.po_internal_table.select_key(group, group=True)
        table = self.soil_groups_table
        if group is None:
            table.clearSelection()
            return True
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item.text() == group:
                table.selectRow(row)
                table.scrollToItem(item)
                return True
        return False

    def set_soil_groups_summary(self, rows):
        if hasattr(self, 'group_comparison'):
            self.group_comparison.set_hysogs_rows(rows)
        if rows:
            from .hydrologic_groups import summarize_hysogs, COLORS
            rows = [r for r in summarize_hysogs(rows)[0] if r[0] in COLORS]
        table = self.soil_groups_table
        group_selected = self._selected_soil_group()
        with QSignalBlocker(table):
            table.clearSelection()
            table.setRowCount(len(rows))
            for row, (group, area, percent) in enumerate(rows):
                for column, value in enumerate((group, _number(area), _number(percent))):
                    item = QTableWidgetItem(value)
                    item.setTextAlignment(Qt.AlignCenter)
                    table.setItem(row, column, item)
            self.select_soil_group(group_selected)
        group = self._selected_soil_group()
        if group != group_selected:
            self.soil_group_selected.emit(group)
        table.setVisible(bool(rows) and not self._internal_enabled)
        self.soil_groups_status_label.setVisible(not rows and bool(self.soil_groups_status_label.text()))
        self._fit_soil_groups_table()

    def _fit_soil_groups_table(self):
        table = self.soil_groups_table
        header = table.horizontalHeader()
        metrics = header.fontMetrics()
        for column in range(table.columnCount()):
            label_width = metrics.horizontalAdvance(table.horizontalHeaderItem(column).text()) + 10
            width = max(label_width, table.sizeHintForColumn(column))
            if table.columnWidth(column) != width:
                table.setColumnWidth(column, width)
        width = header.length() + 2 * table.frameWidth()
        if table.width() != width or table.minimumWidth() != width:
            table.setFixedWidth(width)
        row_height = table.fontMetrics().height() + 4
        table.verticalHeader().setMinimumSectionSize(row_height)
        table.verticalHeader().setDefaultSectionSize(row_height)
        header._fit_height()

    @staticmethod
    def _edit_button(parent, signal):
        button = QPushButton('Editar ráster', parent)
        button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'editar_raster.svg')))
        button.setIconSize(QSize(16, 16))
        button.setFixedHeight(24)
        button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
        button.setToolTip('Modificar celdas válidas del recorte en una copia; recalcular estadísticos de la cuenca sin modificar la fuente oficial.')
        button.setEnabled(False)
        button.clicked.connect(lambda checked=False: signal.emit())
        return button

    def _buffer_check(self, parent, kind):
        check = QCheckBox('Buffer', parent)
        check.setEnabled(False)
        check.setToolTip('Añadir o retirar la franja exterior del recorte de P₀.' if kind in _PO_PREFIXES
                         else 'Mostrar en QGIS la franja exterior. El archivo exportado conserva toda la franja.')
        check.toggled.connect(lambda visible: self.buffer_changed.emit(kind, visible))
        return check

    def _buffer_controls(self, button, kind, *, buffer_first=False):
        controls = QWidget(button.parentWidget())
        layout = QHBoxLayout(controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        check = self._buffer_check(controls, kind)
        for control in ((check, button) if buffer_first else (button, check)):
            layout.addWidget(control)
        return controls, check

    def buffer_visible(self, kind):
        return {'po': self.po_buffer_check, 'po500': self.po_miteco_buffer_check,
                'po_internal': self.po_internal_buffer_check, 'pd': self.pd_buffer_check,
                'k': self.k_buffer_check, 'r': self.r_buffer_check}[kind].isChecked()

    def set_clip_buffer_available(self, kind, available, *, visible=None, metres=None):
        if kind in ('po', 'po500'):
            field = getattr(self, _PO_PREFIXES[kind] + '_buffer_metres')
            field.setText(f'{float(metres):g} m' if metres else '—')
        self._buffer_available[kind] = bool(available)
        if visible is not None:
            check = {'po': self.po_buffer_check, 'po500': self.po_miteco_buffer_check,
                'po_internal': self.po_internal_buffer_check, 'pd': self.pd_buffer_check,
                     'k': self.k_buffer_check, 'r': self.r_buffer_check}[kind]
            with QSignalBlocker(check):
                check.setChecked(bool(available and visible))
        if kind in _PO_PREFIXES:
            self._refresh_po_actions()
        elif kind == 'k':
            self._refresh_k_actions()
        elif kind == 'r':
            self._refresh_r_actions()
        else:
            self._refresh_pd_actions()

    def _attach_ramp_menu(self, button, signal, *, kind):
        """List the existing palettes, then the two ways to set the limits."""
        from .po_style import ramp_labels
        menu = QMenu(button)
        for key, label in ramp_labels('po' if kind in _PO_PREFIXES else kind):
            action = menu.addAction(label)
            action.triggered.connect(lambda checked=False, value=key: signal.emit(value))
        menu.addSeparator()
        fixed = menu.addAction('Escala fija…')
        fixed.triggered.connect(lambda checked=False: self.clip_scale_requested.emit(kind))
        automatic = menu.addAction('Escala automática')
        automatic.setCheckable(True)

        def request_automatic(_checked):
            # The action is enabled only in fixed mode. Keep that state until
            # the controller confirms the new render and calls set_clip_scale.
            automatic.setChecked(False)
            self.clip_auto_scale_requested.emit(kind)

        automatic.triggered.connect(request_automatic)
        self._scale_controls[kind] = (button, button.toolTip(), automatic)
        self.set_clip_scale(kind, None)
        button.setMenu(menu)

    def set_clip_scale(self, kind, fixed_range):
        button, original_tip, automatic = self._scale_controls[kind]
        automatic.setChecked(fixed_range is None)
        automatic.setEnabled(fixed_range is not None)
        if fixed_range is None:
            button.setToolTip(original_tip)
        else:
            low, high = map(_scale_number, fixed_range)
            button.setToolTip(f'{original_tip}\nEscala fija actual: {low}–{high} mm.')

    def _fit_statistic_labels(self):
        """Keep the basin-mean statistics legible at narrow window widths.

        Only these result labels use a smaller local font when necessary. A
        very narrow dialog may wrap at the readable minimum; no value is lost.
        """
        base=QFont(self.font())
        base.setBold(False)
        for label in (self.p0_statistics_label, self.po_miteco_statistics_label, self.external_statistics_label,
                      self.po_internal_statistics_label,
                      *(() if self._free_basin else (self.forward_label,)),
                      *([self.po_siose_statistics_label] if self._internal_enabled else [])):
            width=max(1,label.width()-2)
            font=QFont(base)
            document=QTextDocument()
            document.setDocumentMargin(0)
            while True:
                document.setDefaultFont(font)
                if label.textFormat()==Qt.RichText:
                    document.setHtml(label.text())
                else:
                    document.setPlainText(label.text())
                document.setTextWidth(-1)
                if document.idealWidth()<=width:
                    break
                if font.pixelSize()>0:
                    minimum=min(base.pixelSize(),11)
                    if font.pixelSize()<=minimum:break
                    font.setPixelSize(font.pixelSize()-1)
                else:
                    minimum=min(base.pointSizeF(),8.)
                    if font.pointSizeF()<=minimum:break
                    font.setPointSizeF(max(minimum,font.pointSizeF()-.25))
            if label.font()!=font:
                label.setFont(font)
        if self._internal_enabled:
            self._fit_internal_height()

    def show_rainfall_reference(self, *, has_external, has_cedex):
        show_notice = has_external and not self._free_basin
        self.reference_notice.setText(_reference_notice(has_cedex) if show_notice else '')
        self.reference_notice.setVisible(show_notice)
        for control in (self.period_spin, self.precipitation_spin):
            control.setEnabled(self._free_basin or not has_external or has_cedex)

    def _fit_rainfall_rows(self):
        table=self.rainfall_table
        group = self.rainfall_group
        compact = 'Lluvias máximas · Pd-T'
        if group.isVisible() and group.title() in (self._rainfall_title, compact):
            fits = group.fontMetrics().horizontalAdvance(self._rainfall_title) + 22 <= group.width()
            group.setTitle(self._rainfall_title if fits else compact)
            group.setToolTip('' if fits else self._rainfall_title)
        metrics=table.fontMetrics()
        table.fit_columns()
        minimum=max(metrics.height(),metrics.lineSpacing())+2
        table.verticalHeader().setMinimumSectionSize(minimum)
        table.verticalHeader().setDefaultSectionSize(minimum)
        for row in range(table.rowCount()):
            height=minimum
            for column in range(table.columnCount()):
                if table.isColumnHidden(column):
                    continue
                item=table.item(row,column)
                if item is not None:
                    bounds=metrics.boundingRect(0,0,max(1,table.columnWidth(column)-6),1000,
                                                Qt.AlignCenter|Qt.TextWordWrap,item.text())
                    height=max(height,bounds.height()+2)
            table.setRowHeight(row,height)
        # Unit suffixes can wrap the Pd column headers; keep the six rows
        # and the full header visible at every supported QGIS panel width.
        table.horizontalHeader()._fit_height()
        table.setFixedHeight(table.horizontalHeader().height() +
                             sum(table.rowHeight(row) for row in range(table.rowCount())) +
                             2 * table.frameWidth())
        self._fit_group_heights()

    def fit_width(self, width):
        """Reflow based on the visible dialog width, including inside a scroll area."""
        pd_buttons = () if self._free_basin else (self.pd_edit_button, *self._pd_buttons)
        for control in (*self._po_buttons,
                        *pd_buttons,
                        self.k_edit_button, *self._k_buttons,
                        self.r_edit_button, *self._r_buttons,
                        self.soil_groups_export_button,
                        *(() if self._internal_enabled else (self.soil_groups_clip_button,))):
            # Qt's stylesheet polish can reset the explicit minimum on a button
            # with padding. Preserve complete controls when the rows reflow.
            minimum = control.minimumSizeHint()
            height = max(23, round(minimum.height() * .95)) if control in self._po_buttons else max(24, minimum.height())
            if control.minimumHeight() != height:
                control.setFixedHeight(height)
            control_width = max(minimum.width(), control.sizeHint().width())
            if control in self._po_buttons and control.menu() is not None:
                control_width += 10  # Windows reserves part of the text area for the menu arrow.
            if control.minimumWidth() != control_width:
                control.setMinimumWidth(control_width)
        p0_width = self._group_inner_width(self.p0_group, width)
        self._po_toolbar_width = p0_width
        self._fit_p0_controls(p0_width)
        self._fit_soil_groups_controls(p0_width)
        if self._internal_enabled:
            for box in (self.clc2000_widget, self.siose_widget):
                box.fit_combined_controls((width - 6) // 2)
            self.group_comparison.fit_clip_buttons()
        rainfall_width = self._group_inner_width(self.rainfall_group, width)
        self._fit_precipitation_queries(rainfall_width)
        self._fit_pd_buttons(rainfall_width)
        # A legacy SNCZI panel can remain wider than its scroll viewport.
        # Keep K/R actions inside the actual usable width. K remains one line
        # and scrolls horizontally only when the user's font cannot fit it.
        for kind in ('k', 'r'):
            group = getattr(self, f'{kind}_group')
            if group.minimumWidth() != max(1, rainfall_width):
                group.setFixedWidth(max(1, rainfall_width))
            self._fit_factor_buttons(kind, rainfall_width)
            getattr(self, f'{kind}_result_row').fit_contents()
            self._fit_factor_height(group)
        self._fit_group_heights(width)

    def _fit_soil_groups_controls(self, width):
        if self._internal_enabled:
            return
        layout = self._soil_groups_layout
        actions = self._soil_groups_action_layout
        self._fit_soil_groups_table()
        result_width = max(self._control_width(self._soil_groups_result), self.soil_groups_table.width())
        button_widths = [self._control_width(button) for button in
                         (self.soil_groups_clip_button, self.soil_groups_export_button)]
        beside_results = width >= result_width + layout.horizontalSpacing() + max(button_widths)
        buttons_share_row = not beside_results and width >= sum(button_widths) + actions.spacing()
        actions.setDirection(QBoxLayout.LeftToRight if buttons_share_row else QBoxLayout.TopToBottom)
        if beside_results == self._soil_groups_side_by_side:
            return
        self._soil_groups_side_by_side = beside_results
        layout.removeWidget(self._soil_groups_result)
        layout.removeWidget(self._soil_groups_actions)
        if beside_results:
            layout.addWidget(self._soil_groups_result, 1, 0, Qt.AlignTop)
            layout.addWidget(self._soil_groups_actions, 1, 1, Qt.AlignTop)
        else:
            layout.addWidget(self._soil_groups_result, 1, 0, 1, 3, Qt.AlignTop)
            layout.addWidget(self._soil_groups_actions, 2, 0, 1, 3, Qt.AlignRight)

    def _fit_group_heights(self, width=None):
        if width is None:
            width = self.width()
        for group in (self.p0_group, self.rainfall_group):
            if group.layout().hasHeightForWidth():
                height = group.heightForWidth(width)
                if height > 0 and group.minimumHeight() != height:
                    group.setMinimumHeight(height)
        # The land-cover panels below P₀ also wrap. Reserve their full height
        # in the scroll area so Qt never compresses them into the P₀ group.
        if self._internal_enabled:
            outer = self.layout()
            outer.invalidate()
            height = outer.totalHeightForWidth(max(1, width))
            if height > 0 and self.minimumHeight() != height:
                self.setMinimumHeight(height)

    @staticmethod
    def _group_inner_width(group, width):
        margins = (group.contentsMargins(), group.layout().contentsMargins())
        return width - sum(margin.left() + margin.right() for margin in margins)

    @staticmethod
    def _control_width(widget):
        return max(widget.minimumWidth(), widget.minimumSizeHint().width())

    def _fit_p0_controls(self, width):
        layout = self._po_source_layout
        sources = [
            (self.po_source_checks['miteco500'], self.po_miteco_label,
             self.po_miteco_statistics_label, self.po_miteco_coverage_label),
            (self.po_source_checks['adr100'], self.p0_label,
             self.p0_statistics_label, self.coverage_label),
        ]
        if self._internal_enabled:
            self.po_soil_widget.fit_controls(min(width,self._po_toolbar_width or width))
            sources.append((self.po_source_checks['internal'], self.po_internal_label,
                            self.po_internal_statistics_label, self.po_internal_coverage_label))
            sources.append((self.po_source_checks['siose'], self.po_siose_label,
                            self.po_siose_statistics_label, self.po_siose_coverage_label))
        sources.append((self.po_source_checks['external'], self.external_label,
                        self.external_statistics_label, self.external_coverage_label))
        # Reserve the same width for either checked (bold) title.
        for check,*_ in sources:
            font=QFont(self.font())
            font.setBold(True)
            limit=max(245,(width-layout.horizontalSpacing())//2-36)
            from qgis.PyQt.QtGui import QFontMetrics
            while QFontMetrics(font).horizontalAdvance(check.text())>limit:
                if font.pointSizeF()>8.5:
                    font.setPointSizeF(max(8.5,font.pointSizeF()-.25))
                elif font.pixelSize()>11:
                    font.setPixelSize(font.pixelSize()-1)
                else:
                    break
            font.setBold(False)
            if check.font()!=font:
                check.setFont(font)
        left, right = (max(self._control_width(items[0]) for items in sources[i::2]) for i in range(2))
        side_by_side = width >= left + right + layout.horizontalSpacing()
        divided = False
        if side_by_side != self._po_sources_side_by_side or divided != self._po_actions_on_right:
            self._po_sources_side_by_side = side_by_side
            self._po_actions_on_right = divided
            while layout.count():
                layout.takeAt(0)
            for index, items in enumerate(sources):
                column = index % 2 if side_by_side else 0
                start = (index // 2 if side_by_side else index) * 4
                for row, widget in enumerate(items, start):
                    layout.addWidget(widget, row, column)
            if self._internal_enabled:
                layout.addWidget(self.po_soil_widget, start + 4, 0, 1, 2 if side_by_side else 1)
                start += 1
            layout.addWidget(self.po_edit_header, start + 4, 0, 1, 2 if side_by_side else 1)
            for bar in self._po_action_bars.values():
                layout.addWidget(bar, start + 5, 0, 1, 2 if side_by_side else 1)
            layout.setColumnStretch(0, 1)
            layout.setColumnStretch(1, int(side_by_side))
        if self._internal_enabled and hasattr(self, 'po_comparison_row'):
            self._fit_po_toolbar(min(width, self._po_toolbar_width or width))

    def _fit_po_toolbar(self, width):
        # Keep all requested controls on one line at ordinary dialogue widths.
        # Compact only this action row, not the table or the source titles.
        active = self.selected_po_source()
        if active == 'external':
            active = 'adr100'
        key = (width, active, self.font().toString())
        if self._po_toolbar_fit_key == key:
            return
        self._po_toolbar_fit_key = key
        below = False
        # Size hidden bars before they become visible; Qt otherwise expands
        # the parent briefly on a source switch with a wider old font.
        ordered = [s for s in self._po_action_rows if s != active]
        if active in self._po_action_rows:
            ordered.append(active)
        for source in ordered:
            row = self._po_action_rows[source]
            controls = self._po_action_controls[source]
            font = QFont(self.font())
            size = font.pointSizeF()
            if size <= 0:
                size = max(8.5, font.pixelSize() * .75)
            size = min(size, 10.0)
            while True:
                font.setPointSizeF(size)
                for control in (*controls, self.po_transparency_label, self.po_satellite_check):
                    if control.font() != font:
                        control.setFont(font)
                    if isinstance(control, QPushButton):
                        space = 10 if control.menu() is not None else 0
                        control.setMinimumWidth(max(control.minimumSizeHint().width(), control.sizeHint().width()) + space)
                        control.setFixedHeight(max(23, round(control.minimumSizeHint().height() * .95)))
                    elif isinstance(control, QLineEdit):
                        control.setFixedWidth(control.fontMetrics().horizontalAdvance('10000 m') + 10)
                    if not isinstance(control, QPushButton):
                        control.setFixedHeight(max(control.fontMetrics().height() + 2,
                                                   round(control.sizeHint().height() * .95)))
                needed = (sum(self._control_width(control) for control in controls)
                          + self._control_width(self.po_transparency_label)
                          + self._control_width(self.po_satellite_check)
                          + self.po_transparency.minimumWidth() + 2*self.po_comparison_row.layout().spacing()
                          + row.spacing() * (len(controls)+1))
                if needed <= width or size <= 8.5:
                    break
                size = max(8.5, size - .25)
            if source == active:
                below = needed > width
                # On narrow screens the six crop/edit controls alone may exceed the
                # viewport, even with the comparison slider on the following line.
                minimum = sum(self._control_width(c) for c in controls) + 5 * row.spacing()
                self._wrap_po_actions(source, minimum > width)
            row.invalidate()
        from .po_comparison import attach_row
        attach_row(self, active, below=below)
        if active in self._po_action_bars:
            bar = self._po_action_bars[active]
            bar.layout().invalidate()
            bar.setFixedHeight(bar.layout().sizeHint().height())
            self._po_source_layout.invalidate()
            self.p0_group.layout().invalidate()

    def _wrap_po_actions(self, source, wrap):
        extra = self._po_edit_rows.get(source)
        if wrap == (extra is not None):
            return
        row = self._po_action_rows[source]
        stack = self._po_action_bars[source].layout()
        if wrap:
            extra = self._po_edit_rows[source] = QHBoxLayout()
            extra.setSpacing(row.spacing())
            stack.insertLayout(1, extra)
        for index, control in enumerate(self._po_action_controls[source][3:], start=3):
            if wrap:
                row.removeWidget(control)
                extra.addWidget(control)
            else:
                extra.removeWidget(control)
                row.insertWidget(index, control)
        if wrap:
            extra.addStretch()
        else:
            stack.removeItem(extra)
            self._po_edit_rows.pop(source)
            extra.deleteLater()

    def _fit_precipitation_queries(self, width):
        if self._free_basin:
            self._fit_free_rainfall_query_results(width)
            return
        layout = self._query_layout
        rows = ((self._period_label, self.period_spin, self.forward_label),
                (self._precipitation_label, self.precipitation_spin, self.inverse_label))
        column_widths = [max(self._control_width(first), self._control_width(second))
                         for first, second in zip(*rows)]
        needed = sum(column_widths) + 2 * layout.horizontalSpacing()
        compact = width < needed
        if compact == self._query_compact:
            return
        self._query_compact = compact
        while layout.count():
            layout.takeAt(0)
        if compact:
            for index, (label, spin, result) in enumerate(rows):
                row = index * 2
                layout.addWidget(label, row, 0)
                layout.addWidget(spin, row, 1, Qt.AlignLeft)
                layout.addWidget(result, row + 1, 0, 1, 2)
        else:
            for row, (label, spin, result) in enumerate(rows):
                layout.addWidget(label, row, 0)
                layout.addWidget(spin, row, 1)
                layout.addWidget(result, row, 2)
        layout.setColumnStretch(1, int(compact))
        layout.setColumnStretch(2, int(not compact))

    def _fit_free_rainfall_query_results(self, width):
        full_results = self._query_inline_results
        if not full_results:
            return
        controls = self._query_layout
        captions = (self._period_label, self._precipitation_label)
        spins = self.period_spin, self.precipitation_spin
        font = QFont(self.font())
        font.setBold(False)
        fit_key = (width, font.key(), self.style().objectName(), *(spin.text() for spin in spins), full_results)
        if self._query_fit_key == fit_key:
            return
        self._query_fit_key = fit_key
        button = self.hidromet_button
        document = QTextDocument()
        document.setDocumentMargin(0)

        def result_width(html):
            document.setHtml(html)
            document.setTextWidth(-1)
            return document.idealWidth()

        points = font.pointSizeF() > 0
        minimum = min(8., font.pointSizeF()) if points else min(11, font.pixelSize())
        while True:
            for control in (*captions, *spins, button):
                if control.font() != font:
                    control.setFont(font)
            document.setDefaultFont(font)
            fields = max(map(self._control_width, spins))
            names = max(map(self._control_width, captions))
            remaining = max(1, width - fields - names - button.sizeHint().width() - 3 * controls.horizontalSpacing() - 3)
            squeezed = tuple(text.replace(' = ', '=').replace(' · ', '·') for text in full_results)
            if max(map(result_width, squeezed)) <= remaining:
                break
            size = font.pointSizeF() if points else font.pixelSize()
            if size <= minimum:
                if not font.stretch() or font.stretch() > QFont.SemiCondensed:
                    font.setStretch(QFont.SemiCondensed)
                    continue
                break
            if points:
                font.setPointSizeF(max(minimum, size - .5))
            else:
                font.setPixelSize(max(minimum, size - 1))

        for label, full, tight in zip((self.forward_label, self.inverse_label), full_results, squeezed):
            names = tight.replace('Pd-CEDEX=', 'CEDEX=').replace('Pd-Externo=', 'Externo=')
            short = tight.replace('-CEDEX=', '-C=').replace('-Externo=', '-E=')
            values = re.sub(r'(?:Pd|T)-[CE]=', '', short).replace('·', '/')
            for text in (full, tight, names, short, values):
                if result_width(text) <= remaining:
                    break
            else:
                text = escape(QFontMetrics(font).elidedText(document.toPlainText(), Qt.ElideRight, remaining))
            if label.font() != font:
                label.setFont(font)
            if label.text() != text:
                label.setText(text)

    def _fit_pd_buttons(self, width):
        if self._free_basin:
            self._fit_free_pd_toolbar(width)
            return
        bands, band, used = [], [], 0
        for control in self._pd_buttons:
            minimum = self._control_width(control)
            if band and used + 4 + minimum > width:
                bands.append(tuple(band))
                band, used = [], 0
            used += (4 if band else 0) + minimum
            band.append(control)
        bands.append(tuple(band))
        bands = tuple(bands)
        if bands == self._pd_bands:
            return
        self._pd_bands = bands
        while self._pd_rows.count():
            row = self._pd_rows.takeAt(0)
            while row.count():
                row.takeAt(0)
            row.deleteLater()
        for band in bands:
            row = QHBoxLayout()
            row.setSpacing(4)
            for control in band:
                row.addWidget(control)
            row.addStretch()
            self._pd_rows.addLayout(row)

    def _fit_free_pd_toolbar(self, width):
        font = QFont(self.font())
        font.setBold(False)
        fit_key = (width, font.key(), self.style().objectName())
        if self._pd_toolbar_fit_key == fit_key:
            return
        self._pd_toolbar_fit_key = fit_key
        controls = (self.pd_clip_button, self.pd_period_combo, self.pd_ramp_button,
                    self.pd_buffer_check, self.pd_edit_button)
        points = font.pointSizeF() > 0
        minimum = min(8., font.pointSizeF()) if points else min(11, font.pixelSize())
        while True:
            for control in controls:
                if control.font() != font:
                    control.setFont(font)
            sizes = [control.sizeHint() for control in controls]
            if sum(size.width() for size in sizes) + 12 <= width:
                break
            size = font.pointSizeF() if points else font.pixelSize()
            if size <= minimum:
                if not font.stretch() or font.stretch() > QFont.SemiCondensed:
                    font.setStretch(QFont.SemiCondensed)
                    continue
                break
            if points:
                font.setPointSizeF(max(minimum, size - .5))
            else:
                font.setPixelSize(max(minimum, size - 1))
        height = max(20, *(size.height() for size in sizes))
        for control, size in zip(controls, sizes):
            control.setFixedHeight(height)
            control.setMinimumWidth(size.width())
        self._pd_toolbar.fit_contents()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'_rainfall_rows_timer'):
            self._rainfall_rows_timer.start(0)
        if hasattr(self,'_statistics_layout_timer'):
            self._statistics_layout_timer.start(0)

    def set_rational_query_defaults(self, period, precipitation, *, refresh=True):
        """Track CAUMAX until the user edits each input independently."""
        self._rational_query_defaults['input_precipitation'] = precipitation
        if period is not None and 2 <= period <= 500:
            self._rational_query_defaults['input_period'] = period
        if refresh and self._state is not None:
            updated = self._with_query_defaults(self._state)
            if updated != self._state:
                self._state = updated
                self._updating = True
                try:
                    self._show_query_inputs()
                    self._refresh()
                finally:
                    self._updating = False
                self.changed.emit()

    def preserve_saved_query_inputs(self, state):
        self._rational_query_defaults.clear()
        self._manual_query_inputs = {
            key for key in ('input_period', 'input_precipitation')
            if state is not None and state[key] is not None
        }

    def _with_query_defaults(self, state):
        return dict(state, **{key: value for key, value in self._rational_query_defaults.items()
                              if key not in self._manual_query_inputs})

    def set_analysis(self,analysis,state=_NOT_GIVEN, *, pending_po_source=None):
        # A recalculation clears obsolete results without changing the visible
        # source selection. A genuinely new or cleared basin has no selected P₀ source.
        if self._external_task is not None and (analysis is not self._analysis or state is not _NOT_GIVEN):
            self._external_task.cancel()
            self._external_task = None
        self._pending_po_source = pending_po_source if analysis is None else None
        if analysis is None:
            if pending_po_source is None:
                self._po_soil_preference = None
            self._analysis = None
            self._po_analysis_grid = None
            self._po_references.clear()
            self._state = None
            self.set_internal_po_status('Selecciona una cuenca para calcular Po.')
            self._reset_torrentiality()
            self._reset_erosivity()
            self.set_soil_groups_summary(())
            self.set_soil_groups_status('Pendiente de cálculo.')
            self.set_soil_groups_export_available(False)
            self.soil_analysis_changed.emit(None)
            self._refresh()
            self.changed.emit()
            return
        fingerprint,area = _fingerprint(analysis),_area(analysis)
        grid = (getattr(analysis, 'cell_width', None), getattr(analysis, 'cell_height', None))
        grid_changed = self._po_analysis_grid != grid
        self._po_analysis_grid = grid
        if grid_changed and self._state is not None:
            self._po_references.clear()
        if state is not _NOT_GIVEN and state is not None:
            restored = _normalise(state)
            self._check_identity(restored,fingerprint,area)
        elif (state is _NOT_GIVEN and self._state is not None
              and self._state['basin_fingerprint'] == fingerprint):
            self._check_identity(self._state,fingerprint,area)
            self._analysis = analysis
            if self._internal_enabled and grid_changed:
                # The fixed reference rasters can reuse the same polygon's
                # means, but the variable-grid products cannot.
                info = self._state.get('po_internal_info') or {}
                self._state.pop('po_internal_result', None)
                self._state['po_internal_info'] = {'overrides': info.get('overrides', {})}
                if info.get('buffer_metres'):
                    self._state['po_internal_info']['buffer_metres'] = info['buffer_metres']
                if info.get('burn_scenario'):
                    self._state['po_internal_info']['burn_scenario'] = info['burn_scenario']
                self.set_internal_po_status('Pendiente de cálculo en la resolución del MDT activo.')
            self._refresh()
            self.soil_analysis_changed.emit(analysis)
            return
        else:
            # Keep the choice during a pending recalculation of the same study.
            # A new basin has its own default for Aplicar.
            from .po_soil_widget import NEW_SOIL_CHOICE
            choice = (self.po_soil_choice() if self._state is None and state is _NOT_GIVEN
                      else NEW_SOIL_CHOICE)
            restored = _normalise(dict(version=1,basin_fingerprint=fingerprint,basin_area_m2=area,
                p0_result=None,rainfall_results={},input_period=100.,
                input_precipitation=100.,extrapolate=True,method=METHOD,
                po_source=('miteco500' if all(v is not None and math.isclose(abs(v),500.) for v in grid)
                           else 'none'), po_soil=choice))
        self._analysis = analysis
        self._apply(self._with_query_defaults(restored))
        self.soil_analysis_changed.emit(analysis)

    @staticmethod
    def _check_identity(state,fingerprint,area):
        if (state['basin_fingerprint'] != fingerprint
                or not math.isclose(state['basin_area_m2'],area,rel_tol=_REL_TOL,abs_tol=_ABS_TOL)):
            raise ValueError('Los datos hidrológicos guardados pertenecen a otra cuenca.')

    def restore(self,state,analysis=None):
        restored = _normalise(state)
        current = analysis if analysis is not None else self._analysis
        if current is not None:
            self._check_identity(restored,_fingerprint(current),_area(current))
        if analysis is not None:
            self._analysis = analysis
        self._po_references.clear()
        self._apply(restored)

    def _show_query_inputs(self):
        period, precipitation = self._state['input_period'], self._state['input_precipitation']
        if self._rational_query_defaults:
            self.period_spin.setDecimals(0 if period == int(period) else 1)
        self.period_spin.setMaximum(max(1e9, period))
        self.period_spin.setValue(period)
        self.precipitation_spin.setMaximum(max(1e9, precipitation or 0))
        self.precipitation_spin.setSpecialValueText('Pendiente' if precipitation is None else '')
        self.precipitation_spin.setMinimum(_PENDING_PRECIPITATION if precipitation is None else 0)
        self.precipitation_spin.setValue(_PENDING_PRECIPITATION if precipitation is None else precipitation)

    def _apply(self,state):
        # Leave historical HYSOGs results intact. Without a saved choice or
        # calculated raster, initialise the same selector as for a new basin.
        if (self._internal_enabled and state.get('po_soil') is None
                and not state.get('po_internal_result') and not state.get('po_siose_result')):
            from .po_soil import normalise_choice
            from .po_soil_widget import NEW_SOIL_CHOICE
            state = dict(state, po_soil=normalise_choice(NEW_SOIL_CHOICE))
        if self._pending_form_rainfall:
            edits = dict(self._pending_form_rainfall)
            self._pending_form_rainfall.clear()
            edits.update(state.get('rainfall_overrides', {}))
            state = dict(state, rainfall_overrides=edits)
        self._updating = True
        try:
            if self._state is not None and self._state['basin_fingerprint'] != state['basin_fingerprint']:
                self._po_references.clear()
            if self._state is None or self._state['basin_fingerprint'] != state['basin_fingerprint']:
                self._reset_torrentiality()
                self._reset_erosivity()
                self.set_internal_po_status('' if state.get('po_internal_result') else 'Pendiente de cálculo.')
                self.set_soil_groups_summary(())
                self.set_soil_groups_status('Pendiente de cálculo.')
                self.set_soil_groups_export_available(False)
            previous_soil = self.po_soil_choice() if self._state is not None else None
            self._state = state
            self._po_soil_preference = state.get('po_soil')
            if self._internal_enabled:
                self.group_comparison.sync_choice(previous_soil,self.po_soil_choice())
            self._show_query_inputs()
            self._refresh()
        finally:
            self._updating = False
        self.changed.emit()

    def selected_pd_period(self):
        return int(self.pd_period_combo.currentData())

    def enable_internal_po(self):
        """Use one HYSOGs / CLC2000 table only in dialogs with a basin MDT."""
        if self._internal_enabled:
            return
        from .internal_po_widget import InternalPoPanel
        self._internal_enabled = True
        self._po_sources_side_by_side = None
        self._po_actions_on_right = False
        self._internal_resolution = None
        self.po_source_checks['internal'].show()
        self.po_internal_label.show()
        self.po_internal_statistics_label.show()
        self._soil_heading.hide()
        self._soil_groups_result.hide()
        self.soil_groups_table.hide()
        self._internal_panel = panel = InternalPoPanel(self.p0_group)
        self.po_internal_table = panel.table
        self.po_reference_panels = panel.references
        self.po_internal_rules_button = panel.rules_button
        self.po_internal_interpretation = panel.interpretation
        panel.height_changed.connect(self._fit_internal_height, Qt.QueuedConnection)
        self.po_internal_status_label = panel.status
        self._soil_groups_layout.addWidget(panel, 0, 0, 1, 3)
        self._soil_groups_action_layout.setDirection(QBoxLayout.LeftToRight)
        self._soil_groups_layout.removeWidget(self._soil_groups_actions)
        from .hydrologic_groups_widget import HydrologicGroupsWidget
        self.soil_groups_box = self.group_comparison = HydrologicGroupsWidget(self)
        self.layout().insertWidget(self.layout().indexOf(self.clc2000_widget) + 1, self.soil_groups_box)
        self.igme_hydrogeology_widget.hide()
        panel.overrides_changed.connect(self.internal_po_overrides_changed)
        self.clc2000_widget.use_combined_table(panel.table)
        self.group_comparison.fit_clip_buttons()
        if self._state is not None:
            self.group_comparison.sync_choice(None,self.po_soil_choice())
        from .po_soil_widget import PoSoilWidget
        self.po_soil_widget = PoSoilWidget(self.p0_group)
        self.po_soil_widget.changed.connect(self.set_po_soil_choice)
        self.po_soil_widget.hide()
        from .siose_controls import install
        install(self)
        self._refresh()

    def _fit_internal_height(self):
        panel = self._internal_panel
        if panel.width() > 0:
            panel.setMinimumHeight(max(0, panel.heightForWidth(panel.width())))
            self._po_source_layout.invalidate()
            self._soil_groups_layout.invalidate()
            self.p0_group.layout().invalidate()
            self._fit_group_heights()

    def _po_mdt_resolution(self):
        w = getattr(self._analysis, 'cell_width', None)
        h = getattr(self._analysis, 'cell_height', None) or w
        return f'{_number(abs(w))}x{_number(abs(h))}' if w else '?x?'

    def _refresh_internal_caption(self):
        if not self._internal_enabled:
            return
        w = getattr(self._analysis, 'cell_width', None)
        h = getattr(self._analysis, 'cell_height', None) or w
        check = self.po_source_checks['internal']
        check.setEnabled(self._state is not None and bool(w))
        self.po_source_checks['siose'].setEnabled(check.isEnabled())
        if (w, h) != self._internal_resolution:
            self._internal_resolution = w, h
            mdt_resolution = self._po_mdt_resolution()
            check.setText(f'HidroCAUMAX CLC 25x25m · MDT {mdt_resolution}')
            self.po_source_checks['siose'].setText(f'HidroCAUMAX SIOSE-AR-5x5m · MDT {mdt_resolution}m')
            self._internal_panel.title.setText(check.text())
            self.siose_controls.title.setText(self.po_source_checks['siose'].text())
            info = (self._state or {}).get('po_internal_info', {})
            default = 1000 if not w or abs(w) >= 500 else 500
            self.set_internal_po_buffer_metres(info.get('buffer_metres', default))

    def set_internal_po_status(self, text):
        if self._internal_enabled:
            self._internal_panel.set_status(text)

    def set_internal_po_result(self, stats, info):
        if self._state is None:
            raise ValueError('Primero debe seleccionarse una cuenca.')
        updated = self.snapshot()
        updated.update(po_internal_result=stats, po_internal_info=info)
        self.set_internal_po_status('')
        self._apply(_normalise(updated))

    def po_soil_choice(self):
        from .po_soil import normalise_choice
        from .po_soil_widget import NEW_SOIL_CHOICE
        if self._state is not None:
            return normalise_choice(self._state.get('po_soil'))
        return normalise_choice(getattr(self,'_po_soil_preference',None) or NEW_SOIL_CHOICE)

    def set_po_soil_choice(self, choice):
        from .po_soil import normalise_choice, choice_key
        if self._updating or self._state is None:
            return
        choice = normalise_choice(choice)
        previous = self.po_soil_choice()
        if previous == choice:
            return
        # The three mean-comparison options affect only the Rational Method;
        # do not invalidate, regenerate or relabel the existing P0 raster.
        if choice_key(previous) == choice_key(choice):
            self._apply(_normalise(dict(self.snapshot(),po_soil=choice)))
            return
        controls = self.siose_controls
        parent = getattr(controls,'parent',None)
        if controls.raster_editor is not None or any(getattr(parent, attr, None) is not None for attr in ('_clip_editor','_clip_edit_task')):
            selected = self.selected_po_source()
            self.po_soil_widget.sync(previous, self._state.get('po_'+selected+'_info',{}),
                                    self._state.get('po_'+selected+'_result'))
            self.po_soil_widget.note.show()
            self.po_soil_widget.note.setText('Termina la edición del ráster antes de cambiar de criterio.')
            return
        updated = self.snapshot()
        if any((updated.get('po_'+source+'_result') or {}).get('edited_clip_path') for source in ('internal','siose')):
            answer=QMessageBox.question(self,'Cambiar grupos hidrológicos',
                'Se generará un nuevo ráster y no se trasladarán las ediciones manuales del anterior. '
                'Si desea conservarlas, pulse No y exporte primero la copia editada. ¿Recalcular?',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer!=QMessageBox.Yes:
                selected=self.selected_po_source()
                self.po_soil_widget.sync(previous,updated.get('po_'+selected+'_info',{}),
                                         updated.get('po_'+selected+'_result'))
                return
        updated['po_soil'] = choice
        # A previous raster belongs to its original criterion. Never relabel it.
        old = updated.get('po_internal_info',{})
        siose = updated.get('po_siose_info',{})
        if siose.get('log'):
            controls.approved_log = siose['log']
        updated.pop('po_internal_result',None)
        updated.pop('po_siose_result',None)
        updated.pop('po_siose_info',None)
        updated['po_internal_info'] = {k:old[k] for k in ('overrides','buffer_metres','burn_scenario') if k in old}
        self.set_internal_po_status('Recalculando P₀ con los grupos hidrológicos seleccionados…')
        self._apply(_normalise(updated))
        self.po_soil_changed.emit(choice)

    def selected_po_source(self):
        return (self._state or {}).get('po_source', self._pending_po_source or 'none')

    def po_references(self):
        """Scalar comparisons for this study, including the original DEM resolution."""
        return self._po_references.copy()

    def restore_po_references(self, references):
        # A source click can automatically move the same study from MDT500
        # to MDT25 or vice versa, including an intermediate smoothing pass.
        self._po_references = references.copy()
        self._show_po_references()

    def _remember_po_mean(self, source, record):
        if not record or record.get('mean_mm') is None or _UNKNOWN_LEGACY_PO in record.get('notes', ()):
            return
        method = ''
        if source in ('internal', 'siose'):
            from .po_soil import NAMES
            method = NAMES.get(self._state.get('po_'+source+'_info', {}).get('soil_method'), '')
        self._po_references[source] = (record['mean_mm'], self._po_mdt_resolution(),
                                       self._state['basin_area_m2'], record['valid_fraction'], method)

    def _show_po_references(self):
        selected = self.selected_po_source()
        for source, (mean, grid, area, fraction, method) in self._po_references.items():
            if source == selected:
                continue
            prefix = {'external': 'external', 'adr100': 'p0', 'miteco500': 'po_miteco', 'internal': 'po_internal',
                      'siose': 'po_siose'}[source]
            label = getattr(self, prefix+'_label')
            stats = getattr(self, prefix+'_statistics_label')
            label.setText(f'P₀ medio en la cuenca: {po_mean_html(mean)}.')
            detail = f'Referencia · MDT {grid} m'
            if fraction < .99999:
                detail += f' · {_number(100*fraction)} %'
            stats.setText(detail)
            hint = (f'Última media calculada con MDT {grid} m · {_number(area/1e6)} km²'
                    + (' · '+method if method else '') +
                    f' · Área válida: {_number(100*fraction)} %.\n'
                    'Solo como referencia. El cálculo usa exclusivamente la fuente marcada.')
            label.setToolTip(hint)
            stats.setToolTip(hint)

    def _po_grid_source(self):
        return 'external' if self.selected_po_source() == 'external' else 'adr100'

    def _choose_external_po(self):
        from qgis.PyQt import sip
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        from qgis.core import QgsApplication, QgsTask
        from .external_po import read_external

        check = self.po_source_checks['external']
        with QSignalBlocker(check):
            check.setChecked(False)
        analysis = self._analysis
        previous = self.selected_po_source()
        path, _ = QFileDialog.getOpenFileName(
            self, 'Abrir capa externa de P₀ · EPSG:25830', self.external_po_path,
            'GeoTIFF (*.tif *.tiff *.TIF *.TIFF)')
        if not path or analysis is not self._analysis or previous != self.selected_po_source():
            return

        def worker(task):
            return read_external(analysis, path, task.isCanceled, task.setProgress)

        def finished(error, result=None):
            if sip.isdeleted(self) or self._external_task is not job:
                return
            self._external_task = None
            check.setEnabled(self._state is not None)
            if job.isCanceled() or analysis is not self._analysis or previous != self.selected_po_source():
                return
            if error or not result:
                QMessageBox.warning(self, 'Capa externa de P₀', str(error or 'Error al leer el ráster.'))
                return
            self.set_po_source('external', user=True, external_result=result)

        job = QgsTask.fromFunction('Calcular P₀ de la capa externa', worker, on_finished=finished)
        self._external_task = job
        check.setEnabled(False)
        QgsApplication.taskManager().addTask(job)

    def _po_source_toggled(self, source, checked):
        if self._updating or self._state is None:
            return
        if checked and source == 'external':
            self._choose_external_po()
            return
        if checked:
            self.set_po_source(source, user=True)
        elif self.selected_po_source()==source:
            self.set_po_source('none', user=True)

    def set_po_source(self, source, *, user=False, external_result=None):
        if source not in _PO_SOURCES and source not in ('siose', 'external', 'none'):
            raise ValueError('La fuente de Po seleccionada no es válida.')
        if self._updating or self._state is None:
            return
        record = self._state.get('p0_result') or {}
        if source == 'adr100' and _UNKNOWN_LEGACY_PO in record.get('notes', ()):
            return
        if source in ('internal','siose') and not self._internal_enabled:
            return
        if self._state['po_source'] == source:
            return
        if self._external_task is not None:
            self._external_task.cancel()
            self._external_task = None
        if source in ('internal','siose') and self._internal_enabled:
            self.group_comparison.set_method(self.po_soil_choice()['active'])
        if user:
            previous=self._state['po_source']
            updated=self.snapshot()
            retired=[]
            slots={'external':('p0_result',None),'adr100':('p0_result',None),'miteco500':('po_miteco_result',None),
                   'internal':('po_internal_result','po_internal_info'),'siose':('po_siose_result','po_siose_info')}
            if previous in slots:
                self._remember_po_mean(previous, updated.get(slots[previous][0]))
            # Explicitly deselecting or switching sources abandons the current
            # working raster. Retain the previous rules/burn scenario only.
            # Restoring a saved consultation uses the non-destructive path.
            for old in dict.fromkeys((previous,source)):
                if old not in slots: continue
                record_key,info_key=slots[old]
                record=updated.pop(record_key,None)
                if old in ('external','adr100','miteco500'):
                    updated[record_key]=None
                info=updated.pop(info_key,{}) if info_key else {}
                if old=='internal' and info:
                    updated[info_key]={k:info[k] for k in ('overrides','buffer_metres','burn_scenario') if k in info}
                if old==previous or record:
                    retired.append((old,dict(record=record or {},info=info or {})))
            if source == 'external':
                updated['p0_result'] = external_result
            updated['po_source']=source
            self._apply(_normalise(updated))
            for old,payload in retired:
                self.po_source_retired.emit(old,payload)
        elif 'external' in (source, self._state['po_source']):
            self._apply(_normalise(dict(self.snapshot(), po_source=source, p0_result=external_result)))
        else:
            self._changed('po_source', source)
        self.po_source_changed.emit(source)

    def _pd_period_changed(self, _index):
        self._pd_export_ready = False
        self._pd_export_period = None
        self._refresh_pd_actions()
        self.pd_period_changed.emit(self.selected_pd_period())

    def set_pd_clipping(self, active):
        self._pd_clipping = bool(active)
        self._refresh_pd_actions()

    def set_pd_clip_export_available(self, available, period=None):
        self._pd_export_ready = bool(available)
        self._pd_export_period = int(period) if available and period is not None else None
        self._refresh_pd_actions()

    def _refresh_pd_actions(self):
        state = self._state or {}
        period = self.selected_pd_period()
        record = (state.get('rainfall_results') or {}).get(str(period)) or {}
        available = (bool(record.get('source_path'))
                     and record.get('status') in ('ok', 'partial'))
        self.pd_clip_button.setEnabled(available and not self._busy and not self._pd_clipping)
        enabled = (self._pd_export_ready and self._pd_export_period == period
                   and not self._busy and not self._pd_clipping)
        if self.pd_export_button is not None:
            self.pd_export_button.setEnabled(enabled)
        self.pd_buffer_check.setEnabled(enabled and self._buffer_available['pd'])
        self.pd_ramp_button.setEnabled(enabled)
        self.pd_edit_button.setEnabled(enabled)
        if self.hidromet_button is not None:
            self.hidromet_button.setEnabled(self._state is not None and bool(self._empty_external_periods()))

    def set_clip_export_available(self, available, kind='po'):
        if kind not in _PO_PREFIXES:
            raise ValueError('Tipo de recorte Po no reconocido.')
        setattr(self, f'_{kind}_export_ready', bool(available))
        self._refresh_po_actions()

    def set_po_clipping(self, active, kind='po'):
        if kind not in _PO_PREFIXES:
            raise ValueError('Tipo de recorte Po no reconocido.')
        setattr(self, f'_{kind}_clipping', bool(active))
        self._refresh_po_actions()

    def _refresh_po_actions(self):
        for kind, prefix in _PO_PREFIXES.items():
            available = not self._busy and not getattr(self, f'_{kind}_clipping')
            record = (self._state or {}).get(_PO_RESULT_KEYS[kind]) or {}
            ready = (available and record.get('mean_mm') is not None
                     and record.get('status') in ('ok', 'partial'))
            getattr(self, prefix + '_clip_button').setEnabled(ready)
            export_ready = getattr(self, f'_{kind}_export_ready') and available
            for suffix in ('export_button', 'ramp_button', 'edit_button'):
                getattr(self, prefix + '_' + suffix).setEnabled(export_ready)
            getattr(self, prefix + '_buffer_check').setEnabled(export_ready)
        self.po_internal_buffer_metres.setEnabled(
            self.po_internal_buffer_check.isEnabled() and self.po_internal_buffer_check.isChecked())

    def snapshot(self):
        return copy.deepcopy(self._state)

    def set_result(self,kind,result):
        if self._state is None:
            raise ValueError('Primero debe seleccionarse una cuenca.')
        updated = self.snapshot()
        if kind == 'p0':
            updated['p0_result'] = result
        elif kind in ('po500', 'po_miteco'):
            updated['po_miteco_result'] = result
        elif kind == 'po_internal':
            updated['po_internal_result'] = result
        elif kind == 'rainfall':
            updated['rainfall_results'] = result
        elif kind in ('both', 'po_sources'):
            expected = {'p0', 'po_miteco'} if kind == 'po_sources' else {'p0', 'rainfall'}
            if (not isinstance(result, dict) or not expected <= set(result)
                    or set(result) - expected - {'po_miteco'}):
                raise ValueError('Faltan resultados del cálculo hidrológico conjunto.')
            updated['p0_result'] = result['p0']
            if 'po_miteco' in result:
                updated['po_miteco_result'] = result['po_miteco']
            if 'rainfall' in result:
                updated['rainfall_results'] = result['rainfall']
        else:
            raise ValueError('Tipo de resultado hidrológico no reconocido.')
        # Publish P₀ and rainfall atomically: a canceled or failed task must
        # never display means from two different watershed geometries.
        self._apply(_normalise(updated))

    def set_busy(self,busy,text=''):
        self._busy = bool(busy)
        self._sync_busy()
        if text:
            self._set_status(str(text))
        elif self._busy:
            self._set_status('Calculando datos hidrológicos…')
        else:
            self._set_status(self._ready_status())

    def _set_status(self,text):
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _sync_busy(self):
        self.cancel_button.setVisible(self._busy)
        self._refresh_po_actions()
        self._refresh_pd_actions()
        self._refresh_k_actions()
        self._refresh_r_actions()
        if hasattr(self, 'siose_controls'):
            self.siose_controls.actions(self._state or {})

    def show_form_rainfall(self, form):
        """An explicit daily Pd belongs to its T, even after the active T changes."""
        if form is None:
            return
        period, pd = form
        if self._state is None:
            self._pending_form_rainfall[str(int(period))] = pd
        else:
            self._edit_rainfall({period: pd})

    def _empty_external_periods(self):
        existing = (self._state or {}).get('rainfall_overrides', {})
        return tuple(period for period in PERIODS if str(period) not in existing)

    def _open_hidromet(self):
        if self.hidromet_button is None or not self.hidromet_button.isEnabled() or self._state is None:
            return
        from .hidromet_controller import choose_hidromet
        from .hidromet_rainfall import selected_pd

        basin = self._state['basin_fingerprint']
        preview = max(PERIODS[0], min(self._state['input_period'], PERIODS[-1]))
        try:
            choice = choose_hidromet(self, preview, fill_table=True)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, 'HidroMET', str(error))
            return
        if choice is None or self._state is None or self._state['basin_fingerprint'] != basin:
            return

        saved = choice.get('quantiles')
        edits, unavailable = {}, []
        for period in self._empty_external_periods():
            try:
                value = saved.get(period) if saved is not None else selected_pd(choice, period)
            except ValueError:
                value = None
            if value is None:
                unavailable.append(str(period))
            else:
                edits[period] = value
        self._edit_rainfall(edits)
        if unavailable:
            QMessageBox.information(self, 'HidroMET',
                                    'Cuantiles no disponibles para T de ' + ', '.join(unavailable) + ' años.')

    def _edit_rainfall(self, edits):
        if self._state is None or self._updating:
            return
        overrides = dict(self._state.get('rainfall_overrides', {}))
        for period, value in edits.items():
            if period not in PERIODS:
                continue
            key = str(int(period))
            if value is None:
                overrides.pop(key, None)
            else:
                overrides[key] = _finite(value)
        if overrides != self._state.get('rainfall_overrides', {}):
            updated = self.snapshot()
            if overrides:
                updated['rainfall_overrides'] = overrides
            else:
                updated.pop('rainfall_overrides', None)
            self._apply(updated)

    def _changed(self,key,value):
        if self._updating or self._state is None:
            return
        if key in ('input_period', 'input_precipitation') and value is not None:
            self._manual_query_inputs.add(key)
            if key == 'input_precipitation' and self.precipitation_spin.minimum() < 0:
                self.precipitation_spin.setMinimum(0)
                self.precipitation_spin.setSpecialValueText('')
        self._state[key] = value
        self._refresh()
        self.changed.emit()

    def _ready_status(self):
        if self._state is None:
            return 'Selecciona una cuenca para calcular sus datos hidrológicos.'
        count = len(self._state['rainfall_results'])
        po_results = [self._state[key] for key in ('p0_result', 'po_miteco_result', 'po_internal_result')
                      if self._state.get(key) is not None]
        if not po_results and not count:
            return ('Calculando automáticamente P₀ y precipitación de la cuenca…' if self.selected_po_source()!='none'
                    else 'Calculando precipitación de la cuenca. Selecciona una fuente P₀ para calcularla.')
        partial = any(result['status'] != 'ok' for result in
                      po_results + list(self._state['rainfall_results'].values()))
        return 'Revisa las coberturas parciales o los datos no disponibles.' if partial else ''

    @staticmethod
    def _refresh_po_statistics(p0, mean_label, statistics_label, coverage_label):
        if p0 is None:
            mean_label.setText('P₀ medio en la cuenca: pendiente de cálculo.')
            statistics_label.setText('Máx, Mín y Desv.: no calculados.')
            statistics_label.setToolTip('')
            coverage_label.setText('Cobertura: no calculada.')
            mean_label.setToolTip('')
        else:
            mean = 'sin dato válido' if p0['mean_mm'] is None else po_mean_html(p0['mean_mm'])
            mean_label.setText(f'P₀ medio en la cuenca: {mean}.')
            statistics = p0.get('statistics')
            if statistics is None:
                statistics_label.setText('Estadísticos no disponibles para esta cuenca.')
            else:
                numbers = {key: f'{statistics[key]:.2f}'.replace('.', ',')
                           for key in ('max_mm', 'min_mm', 'stddev_mm')}
                statistics_label.setText(
                    f"Máx: {numbers['max_mm']} mm · Mín: {numbers['min_mm']} mm · "
                    f"Desv.: {numbers['stddev_mm']} mm")
            statistics_label.setToolTip('Desviación típica poblacional ponderada por el área válida de los píxeles dentro de la cuenca. No se aplica β.')
            coverage_label.setText(
                f"Cobertura ráster: {_number(p0['coverage_fraction']*100)} % · "
                f"Área válida: {_number(p0['valid_fraction']*100)} %.")
            mean_label.setToolTip(p0['source_path']+'\n'+'\n'.join(p0['notes']))

    def _refresh(self):
        self._sync_busy()
        state = self._state or {}
        p0 = state.get('p0_result')
        selected_source = self.selected_po_source()
        external = p0 if selected_source == 'external' else None
        if external and external.get('source_path'):
            self.external_po_path = external['source_path']
        check = self.po_source_checks['external']
        check.setEnabled(self._state is not None and self._external_task is None)
        check.setToolTip((external or {}).get('source_path') or 'Seleccione un GeoTIFF de P₀ en mm · EPSG:25830')
        self._refresh_po_statistics(external, self.external_label, self.external_statistics_label,
                                    self.external_coverage_label)
        self._refresh_po_statistics(p0 if selected_source=='adr100' else None, self.p0_label, self.p0_statistics_label, self.coverage_label)
        self._refresh_po_statistics(state.get('po_miteco_result') if selected_source=='miteco500' else None, self.po_miteco_label,
                                    self.po_miteco_statistics_label, self.po_miteco_coverage_label)
        unknown = _UNKNOWN_LEGACY_PO in (p0 or {}).get('notes', ())
        if self._internal_enabled:
            stats = state.get('po_internal_result')
            self._refresh_po_statistics(stats if selected_source=='internal' else None, self.po_internal_label,
                                        self.po_internal_statistics_label, self.po_internal_coverage_label)
            self.siose_controls.refresh(state)
            self._internal_panel.refresh(stats, state.get('po_internal_info', {}))
            self._refresh_internal_caption()
            selected = self.selected_po_source()
            self.po_soil_widget.setVisible(selected in ('internal','siose') and self._state is not None)
            self.po_soil_widget.sync(self.po_soil_choice(),state.get('po_'+selected+'_info',{}),
                                    state.get('po_'+selected+'_result'),
                                    self.siose_controls.calculation_state() if selected=='siose' else 'En cálculo')
            for source,ref in self.po_reference_panels.items():
                selected=source==self.selected_po_source()
                record=state.get('po_miteco_result') if source=='miteco500' else (None if unknown else p0)
                if not selected:
                    ref.details_button.setChecked(False)
                    ref.set_context(None,None,None)
                else:
                    changed = ref.set_context(self._analysis, record, stats)
                    # Portable consultations keep the last numerical result.
                    # Do not start a breakdown against a missing native source.
                    source_path=str((record or {}).get('source_path') or '').split('|',1)[0]
                    if changed and ref.details_button.isEnabled() and source_path and Path(source_path).is_file():
                        ref.details_button.setChecked(True)
                if not ref.table._rows:
                    ref.interpretation_box.hide()
                    ref.interpretation.clear()
                    if selected and not ref.details_button.isEnabled():
                        ref.status.setText('Pendiente de cálculo de la capa seleccionada.')
                        ref.status.show()
        self._show_po_references()
        mdt_resolution = self._po_mdt_resolution()
        self.po_source_checks['miteco500'].setText(f'MITECO 500x500m · MDT {mdt_resolution}m')
        adr_check = self.po_source_checks['adr100']
        adr_check.setText('Resultado guardado: fuente sin identificar' if unknown else
                          f'AdrlBallesteros 100x100m · MDT {mdt_resolution}m')
        adr_check.setEnabled(self._state is not None and not unknown)
        self.po_source_checks['miteco500'].setEnabled(self._state is not None)
        adr_check.setToolTip(_UNKNOWN_LEGACY_PO if unknown else '')
        if self._internal_enabled:
            for source,ref in self.po_reference_panels.items():
                ref.title.setText(self.po_source_checks[source].text())
        selected = self.selected_po_source()
        # Keep the group non-exclusive at Qt level so the active check can
        # be unchecked. set_po_source enforces at most one active source.
        self._po_source_group.setExclusive(False)
        try:
            for source, check in self.po_source_checks.items():
                with QSignalBlocker(check):
                    check.setChecked(source == selected)
            for source, bar in self._po_action_bars.items():
                bar.setVisible(source == ('adr100' if selected == 'external' else selected))
        finally:
            self._po_source_group.setExclusive(False)
        self.po_edit_header.setVisible(selected in self.po_source_checks)
        self._fit_p0_controls(self._group_inner_width(self.p0_group, self.width()))
        records = state.get('rainfall_results', {})
        external = state.get('rainfall_overrides', {})
        for row, period in enumerate(PERIODS):
            record = records.get(str(period), {})
            stats = record.get('statistics') or {}
            limits = [_number(stats[k]) if k in stats else '—' for k in ('min_mm', 'max_mm')]
            for col, value in enumerate((str(period), '', *limits, '')):
                item = QTableWidgetItem(value)
                item.setBackground(QColor('white'))
                item.setTextAlignment(Qt.AlignCenter)
                if record:
                    item.setToolTip(record['source_path']+'\n'
                        +f"Cobertura ráster: {_number(record['coverage_fraction']*100)} % · Área válida: {_number(record['valid_fraction']*100)} %.\n"
                        +'\n'.join(record['notes']))
                self.rainfall_table.setItem(row, col, item)
            self.rainfall_table.set_row_source(row, period, record.get('mean_mm'), external.get(str(period)))
        if self._state is None:
            empty_queries = ('Pd(T): no calculada.', 'T(Pd): no calculado.')
            if self._free_basin:
                self._query_inline_results = empty_queries
                for label in (self.forward_label, self.inverse_label):
                    label.setToolTip('')
                    label.setAccessibleDescription('')
            else:
                self.forward_label.setText(empty_queries[0])
                self.inverse_label.setText(empty_queries[1])
            self.method_label.setText('P₀ sin aplicar β. La precipitación se calcula automáticamente para la cuenca activa.')
            self.plots.state = None
        else:
            descriptions = describe_precipitation_estimates(
                state, rich_text=True, rational_style=self._rational_precipitation_style,
                compact_queries=self._free_basin)
            if self._free_basin:
                self._query_inline_results = (descriptions['forward_inline'], descriptions['inverse_inline'])
                document = QTextDocument()
                for label, key in ((self.forward_label, 'forward_text'), (self.inverse_label, 'inverse_text')):
                    label.setToolTip(descriptions[key])
                    document.setHtml(descriptions[key])
                    label.setAccessibleDescription(document.toPlainText())
            else:
                self.forward_label.setText(descriptions['forward_text'])
                self.inverse_label.setText(descriptions['inverse_text'])
            self.method_label.setText(descriptions['method_note'])
            self.plots.state = copy.deepcopy(state)
        has_cedex = any(row.get('mean_mm') is not None for row in records.values())
        self.show_rainfall_reference(has_external=bool(external), has_cedex=has_cedex)
        self.precipitation_export.set_available(bool(external) or has_cedex)
        self.plots.updateGeometry();self.plots.update()
        if self._free_basin:
            self._fit_precipitation_queries(self._group_inner_width(self.rainfall_group, self.width()))
        self._rainfall_rows_timer.start(0)
        self._statistics_layout_timer.start(0)
        if not self._busy:
            self._set_status(self._ready_status())

