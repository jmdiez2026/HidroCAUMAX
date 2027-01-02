"""Read saved daily rainfall quantiles from a HidroMET Extremos project."""

from dataclasses import dataclass

from .hidromet_rainfall import _number, read_hidromet_json, validate_package


_PROJECT_FORMAT = 'HydroMet-series-analysis'
_MAX_PROJECT_BYTES = 10 * 1024 * 1024
_NO_QUANTILES = 'Calcula los cuantiles en Ajuste F.D. Extremos y guarda el proyecto en HidroMET.'
_INVALID_TABLE = 'HidroMET · La tabla de cuantiles guardada no es válida.'
_MISSING_VALUES = ('', '—', '–', '-', 'No aplicable', '∞', '−∞')


@dataclass(frozen=True)
class ProjectQuantiles:
    series: dict[str, dict[float, float]]
    preferred: str = ''


def load_table_rainfall(path):
    """Read an Extremos project or a fitted HidroMET-Pd exchange package."""
    document = read_hidromet_json(path, max_bytes=_MAX_PROJECT_BYTES)
    if isinstance(document, dict) and document.get('format') == _PROJECT_FORMAT:
        return _project_quantiles(document)
    return validate_package(document)


def _decimal(value, label):
    if isinstance(value, str):
        value = value.strip().replace('\u00a0', '').replace('\u202f', '')
        if ',' in value:
            value = value.replace('.', '').replace(',', '.')
        try:
            value = float(value)
        except ValueError as error:
            raise ValueError(f'HidroMET · {label} no válido.') from error
    return _number(value, label)


def _saved_table(report):
    queries = report.get('queries')
    basic = queries.get('basic') if isinstance(queries, dict) else None
    if isinstance(basic, dict):
        # Current reports order the model rows before supplementary difference rows.
        ids, periods, rows = (basic.get(key) for key in ('models', 'periods', 'rows'))
        if (basic.get('orientation') != 'periods-in-columns'
                or not isinstance(ids, list) or not ids or any(not isinstance(key, str) for key in ids)
                or len(set(ids)) != len(ids) or not isinstance(periods, list)
                or not isinstance(rows, list) or len(rows) < len(ids)):
            raise ValueError(_INVALID_TABLE)
        models = rows[:len(ids)]
        if any(not isinstance(row, list) or len(row) != len(periods) + 1 for row in models):
            raise ValueError(_INVALID_TABLE)
        names = [row[0] for row in models]
        return names, periods, zip(*(row[1:] for row in models)), dict(zip(ids, names))

    names, rows = report.get('names'), report.get('quantileRows')
    if rows is None:
        raise ValueError(_NO_QUANTILES)
    if (not isinstance(names, list) or not isinstance(rows, list)
            or any(not isinstance(row, list) or len(row) != len(names) + 1 for row in rows)):
        raise ValueError(_INVALID_TABLE)
    models = report.get('models')
    model_names = {model['id']: model.get('name') for model in models
                   if isinstance(model, dict) and isinstance(model.get('id'), str)} if isinstance(models, list) else {}
    # Numeric periods preserve precision when the first column is a rounded label.
    periods = report.get('periods', [row[0] for row in rows])
    if not isinstance(periods, list) or len(periods) != len(rows):
        raise ValueError(_INVALID_TABLE)
    return names, periods, (row[1:] for row in rows), model_names


def _project_quantiles(document):
    try:
        variable = document['metadata']['variable']
        if (type(document.get('schema')) is not int or document['schema'] != 1
                or document.get('resolution') != 'annual'
                or (variable.get('code') or variable.get('choice')) != 'prec_max_daily'
                or variable.get('unit') != 'mm'):
            raise ValueError('Selecciona un proyecto anual de precipitación máxima diaria en mm.')
    except (AttributeError, KeyError, TypeError) as error:
        raise ValueError('HidroMET · Faltan la variable o las unidades del proyecto.') from error

    extremes = document.get('extremesProject151')
    report = extremes.get('report') if isinstance(extremes, dict) else None
    if not isinstance(report, dict):
        raise ValueError(_NO_QUANTILES)
    if report.get('unit', 'mm') != 'mm':
        raise ValueError('HidroMET · Los cuantiles guardados deben estar en mm.')

    names, periods, rows, model_names = _saved_table(report)
    if (not names or any(not isinstance(name, str) or not name.strip() for name in names)
            or len(set(names)) != len(names)):
        raise ValueError(_INVALID_TABLE)
    series = {name: {} for name in names}
    seen = set()
    for raw_period, values in zip(periods, rows):
        period = _decimal(raw_period, 'periodo de retorno')
        if period <= 1 or period in seen:
            raise ValueError('HidroMET · Periodo de retorno no válido o repetido.')
        seen.add(period)
        for name, raw_pd in zip(names, values):
            if raw_pd is None or (isinstance(raw_pd, str) and raw_pd.strip() in _MISSING_VALUES):
                continue
            pd = _decimal(raw_pd, 'cuantil de precipitación')
            if pd < 0:
                raise ValueError('HidroMET · El cuantil de precipitación no puede ser negativo.')
            series[name][period] = pd

    series = {name: points for name, points in series.items() if points}
    if not series:
        raise ValueError(_NO_QUANTILES)
    view = extremes.get('view')
    selected = view.get('selectedModel') if isinstance(view, dict) else None
    preferred = model_names.get(selected) if isinstance(selected, str) else None
    return ProjectQuantiles(series, preferred if isinstance(preferred, str) and preferred in series else '')
