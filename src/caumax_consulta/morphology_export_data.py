"""Snapshot the active morphology table and link its values to an Excel chart."""
from .basin_morphology import hypsometric_curve
from .chart_workbook import Chart, Series
from .hypsometry import curve_plot_data
from .morphology_geomorphons import GEOMORPHONS
from .pfafstetter import METRICS, MODE


def _append_column(headers, rows, label, values):
    column = len(headers)
    headers.append(label)
    for row, value in zip(rows, values, strict=True):
        row.append(value)
    return column


def _dimensions(headers, rows, data, metric):
    first = len(data.dimensions)
    for row, (_, _, value, _) in zip(rows[:first], data.dimensions, strict=True):
        if value is not None:
            row[1] = float(value)
    for row, (_, width, *_) in zip(rows[first:], data.sections, strict=True):
        row[1] = float(width)
    x_title = 'Distancia longitudinal (m)'
    y_title = metric or 'Anchura (m)'
    column_x = _append_column(headers, rows, x_title, [None] * first + [float(s[0]) for s in data.sections])
    column_y = 1
    if metric == 'Anchura (km)':
        column_y = _append_column(headers, rows, y_title, [None] * first + [row[1] / 1000 for row in rows[first:]])
    return (Chart('Dimensiones', x_title, y_title,
                  (Series('Anchura transversal', column_x, column_y, first_row=first),)),)


def _hypsometry(headers, rows, data, analysis, relative):
    samples = hypsometric_curve(data, analysis)
    for row, fraction, height in zip(rows, samples.get('fraction', []), samples.get('elevation_m', []), strict=True):
        row[0], row[1] = 100 * float(fraction), float(height)
    curve = curve_plot_data(analysis, relative, outlet_data=getattr(data, 'outlet_hypsometry', None))
    if not curve['available']:
        return ()
    if relative:
        x_title, y_title = 'Superficie acumulada (%)', 'Cota relativa (%)'
        column_x = 0
        column_y = _append_column(headers, rows, y_title, (100 * value for value in curve['y']))
    else:
        x_title = curve['x_label'].replace('Área acumulada por encima de la cota', 'Superficie acumulada')
        y_title = 'Altitud (m)'
        column_x = _append_column(headers, rows, x_title, (value * curve['x_scale'] for value in curve['x']))
        column_y = 1
    return (Chart('Hipsometría', x_title, y_title, (Series('Curva hipsométrica', column_x, column_y),)),)


def _official(headers, rows, data, metric):
    official = data.official.rows
    for row, measurement in zip(rows, official, strict=True):
        row[2:4] = [measurement.inside_m2 / 1e4, measurement.length_m]
    x_title = 'N.º de fila de la subcuenca'
    column_x = _append_column(headers, rows, x_title, range(1, len(rows) + 1))
    if metric == METRICS[2]:
        column_y = 3
        if not any(row[column_y] for row in rows):
            return ()
    elif metric == METRICS[1]:
        column_y = _append_column(headers, rows, metric, (100 * r.inside_m2 / data.area for r in official))
    else:
        column_y = 2
    y_title = metric or METRICS[0]
    return (Chart(MODE, x_title, y_title, (Series(y_title, column_x, column_y),), kind='bar'),)


def _distribution(headers, rows, field, mode, metric):
    for row, area in zip(rows, field.area, strict=True):
        row[1] = float(area) / 1e4
        if field.valid_m2:
            row[2] = 100 * float(area) / field.valid_m2
    if not field.valid_m2:
        return ()
    if mode == GEOMORPHONS:
        x_title = 'Forma del relieve'
        metric = metric or 'Área (m²)'
    else:
        x_title = f'{field.name} ({field.unit})'
        metric = metric or '% válido'
    column_y = 1 if metric == 'Área (ha)' else 2
    if metric == 'Área (m²)':
        column_y = _append_column(headers, rows, metric, (float(area) for area in field.area))
    y_title = 'Área válida (%)' if metric == '% válido' else metric
    return (Chart(mode, x_title, y_title, (Series(y_title, 0, column_y),), kind='bar'),)


def workbook_dataset(dialog):
    """Keep the displayed labels and unrounded values, without retaining widgets."""
    data, table = dialog.data, dialog.table
    distribution = getattr(dialog, 'linked_altimetry', lambda: None)()
    if data is not None and distribution is not None:
        return distribution.export_dataset()
    if data is None or not table.rowCount():
        return None
    columns = range(table.columnCount())
    headers = [table.horizontalHeaderItem(i).text() for i in columns]
    rows = [[table.item(n, i).text() for i in columns] for n in range(table.rowCount())]
    mode, metric = dialog.mode.currentText(), dialog.plot_metric.currentText()
    if mode == 'Dimensiones':
        charts = _dimensions(headers, rows, data, metric)
    elif mode == 'Hipsometría':
        charts = _hypsometry(headers, rows, data, dialog.analysis, dialog.relative.isChecked())
    elif mode == MODE:
        charts = _official(headers, rows, data, metric)
    else:
        charts = _distribution(headers, rows, dialog.field, mode, metric)
    return tuple(headers), tuple(map(tuple, rows)), charts
