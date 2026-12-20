"""Editable tables and native charts for a completed Clark / ModClark event."""
from datetime import datetime, timedelta
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from . import chart_workbook
from .clark_output import NAMES


_FIRST = 21
_NAVY = '153B56'
_BLUE = '1871AD'
_RED = 'C24345'
_TEAL = '00776E'
_NUMBER = '#,##0.00'
_DATE = 'dd/mm/yyyy hh:mm'


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Exportación XLS cancelada.')


def _band(sheet, row, start, end, text, background, foreground, size=10,
          bold=False, align='center', number_format=None):
    from openpyxl.styles import Alignment, Font, PatternFill

    if end > start:
        sheet.merge_cells(start_row=row, end_row=row, start_column=start, end_column=end)
    cell = sheet.cell(row, start, text)
    cell.font = Font(name='Calibri', size=size, bold=bold, color=foreground)
    cell.fill = PatternFill('solid', fgColor=background)
    cell.alignment = Alignment(horizontal=align, vertical='center',
                               indent=int(align == 'left'), wrap_text=True)
    if number_format:
        cell.number_format = number_format


def _panel(book, result, title, accent, widths, side, headers, groups, notes, metrics):
    from openpyxl.utils import get_column_letter

    sheet = book.create_sheet(title)
    sheet.sheet_properties.tabColor = accent
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 85
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_title_rows = '19:20'
    sheet.freeze_panes = f'A{_FIRST}'
    sheet.sheet_format.defaultRowHeight = 16
    for column, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    for row, height in ((1, 31), (2, 22), (17, 21), (18, 21), (19, 22), (20, 33)):
        sheet.row_dimensions[row].height = height
    end = len(headers)
    event = result['event']
    _band(sheet, 1, 1, side-1, f'{len(book.worksheets):02d}   {title}', _NAVY, 'FFFFFF', 16, True, 'left')
    _band(sheet, 1, side, end, 'HidroCAUMAX', accent, 'FFFFFF', 13, True)
    metadata = (f"Inicio   {event.start:%d/%m/%Y %H:%M}     ·     "
                f"Área   {result['area_m2']/1e6:.3f} km²     ·     "
                f"Δt   {event.step_seconds/60:g} min     ·     "
                f"Tc   {result['tc_h']:.3f} h     ·     K   {result['r_h']:.3f} h")
    _band(sheet, 2, 1, end, metadata.replace('.', ','), 'E6F1F7', _NAVY, align='left')
    for i, (caption, formula, units) in enumerate(metrics):
        row = 4+4*i
        _band(sheet, row, side, end, caption, 'E6F1F7', _NAVY, 10, True)
        sheet.row_dimensions[row+1].height = 28
        _band(sheet, row+1, side, end, formula, 'F1F8FA', accent, 15, True,
              number_format=f'{_NUMBER}" {units}"')
    for i, note in enumerate(notes, 17):
        _band(sheet, i, 1, end, note, 'F1F6FA', _NAVY, align='left')
    for start, stop, caption, color in groups:
        _band(sheet, 19, start, stop, caption, color, 'FFFFFF', 10, True)
    for column, header in enumerate(headers, 1):
        _band(sheet, 20, column, column, header, 'DCEBF2', _NAVY, 10, True)
    return sheet


def _chart(sheet, side, last, columns, hydro=False):
    from openpyxl.chart import BarChart, Reference, ScatterChart, Series
    from openpyxl.chart.axis import ChartLines
    from openpyxl.chart.shapes import GraphicalProperties
    from openpyxl.drawing.line import LineProperties
    from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor

    chart = ScatterChart() if hydro else BarChart()
    chart.anchor = TwoCellAnchor(_from=AnchorMarker(col=0, row=2),
                                 to=AnchorMarker(col=side-1, row=16, colOff=-60000))
    chart.y_axis.title = 'Caudal (m³/s)' if hydro else 'Lámina por intervalo (mm)'
    chart.x_axis.title = 'Tiempo (h)' if hydro else 'Tiempo al final del intervalo (h)'
    chart.y_axis.scaling.min = 0
    chart.y_axis.majorGridlines = ChartLines(spPr=GraphicalProperties(
        ln=LineProperties(solidFill='DCE8ED', w=9000)))
    chart.x_axis.numFmt = '0.00'
    if hydro:
        chart.scatterStyle = 'line'
        chart.x_axis.scaling.min = 0
    else:
        chart.type = 'col'
        chart.grouping = 'clustered'
        chart.gapWidth = 8 if len(columns) == 1 else 30
        chart.x_axis.tickLblSkip = max(1, (last-_FIRST+12)//12)
    if len(columns) == 1:
        chart.legend = None
    else:
        chart.legend.position = 'b'
    x = Reference(sheet, min_col=3, min_row=_FIRST, max_row=last)
    for index, name, color in columns:
        y = Reference(sheet, min_col=index, min_row=_FIRST, max_row=last)
        series = Series(y, x if hydro else None, title=name)
        if hydro:
            series.graphicalProperties.line.solidFill = color
            series.graphicalProperties.line.width = 28575
            series.smooth = False
            series.marker.symbol = 'none'
        else:
            series.graphicalProperties.solidFill = color
            series.graphicalProperties.line.noFill = True
        chart.series.append(series)
    if not hydro:
        chart.set_categories(x)
    sheet.add_chart(chart)


def _styles(book):
    from openpyxl.styles import Alignment, Font, NamedStyle, PatternFill

    for stripe, fill in enumerate(('FFFFFF', 'EFF5F8')):
        for key, fmt in (('index', '0'), ('time', _DATE), ('value', _NUMBER),
                         ('input', _NUMBER), ('hour', '0.000')):
            entry = key == 'input'
            style = NamedStyle(name=f'{key}{stripe}', number_format=fmt,
                               font=Font(name='Calibri', size=10, color=_TEAL if entry else _NAVY),
                               alignment=Alignment(horizontal='center', vertical='center'),
                               fill=PatternFill('solid', fgColor='DCF4E9' if entry else fill))
            book.add_named_style(style)


def _row(sheet, number, values, editable=()):
    for column, value in enumerate(values, 1):
        key = ('index', 'time', 'hour')[column-1] if column <= 3 else 'value'
        if column in editable:
            key = 'input'
        sheet.cell(number, column, value).style = key+str(number % 2)


def _rainfall(book, result, cancelled):
    event = result['event']
    last = _FIRST+len(event.rain_mm)-1
    headers = ['N.º', 'Fecha y hora', 'Tiempo\n(h)', 'Duración\n(min)', 'Precipitación\n(mm)',
               'Acumulada\n(mm)', 'Intensidad\n(mm/h)']
    sheet = _panel(book, result, 'Pluviograma', _BLUE, [9, 24, 16, 17, 19, 19, 19], 6, headers,
                   [(1, 4, 'Intervalos de lluvia', _NAVY), (5, 7, 'Precipitación', _BLUE)],
                   ['La hora indica el final de cada intervalo original. Cada barra representa un intervalo.',
                    'Edite las celdas verdes para actualizar este gráfico. Para simular otro episodio, recalcule en HidroCAUMAX.'],
                   [('Precipitación total', f'=SUM(E21:E{last})', 'mm'),
                    ('Duración de la lluvia', f'=SUM(D21:D{last})/60', 'h'),
                    ('Intensidad máxima', f'=MAX(G21:G{last})', 'mm/h')])
    previous = 0.
    for i, (end, depth) in enumerate(zip(event.rain_ends, event.rain_mm)):
        if i % 256 == 0:
            _check(cancelled)
        row = _FIRST+i
        end = float(end)
        _row(sheet, row, [i+1, event.start+timedelta(seconds=end), end/3600, (end-previous)/60,
                          float(depth), f'=F{row-1}+E{row}' if i else f'=E{row}',
                          f'=E{row}*60/D{row}'], editable=(5,))
        previous = end
    _chart(sheet, 6, last, [(5, 'Precipitación', _BLUE)])


def _runoff(book, result, cancelled):
    event, methods = result['event'], result['methods']
    last = _FIRST+len(result['rain'])-1
    headers = ['N.º', 'Fecha y hora', 'Tiempo\n(h)', 'Lluvia\n(mm)', 'Lluvia acum.\n(mm)']
    widths = [9, 23, 12, 12, 14]
    groups = [(1, 5, 'Lluvia de cálculo', _NAVY)]
    columns = [(4, 'Precipitación', _BLUE)]
    metrics = [('Precipitación total', f'=SUM(D21:D{last})', 'mm')]
    for k, method in enumerate(methods):
        first = 6+4*k
        color = (_RED, 'DF822B', _TEAL)[k]
        groups.append((first, first+3, NAMES[method], color))
        headers.extend(['P₀ medio\n(mm)' if method == 'modclark_ki' else 'P₀\n(mm)',
                        'Escorrentía\n(mm)', 'Esc. acum.\n(mm)', 'Pérdidas\n(mm)'])
        widths.extend([12, 14, 14, 13])
        columns.append((first+1, NAMES[method], color))
        letter = chart_workbook._column(first)
        metrics.append((NAMES[method]+' · escorrentía', f'=SUM({letter}21:{letter}{last})', 'mm'))
    if len(methods) == 1:
        metrics.append(('Pérdidas totales', f'=SUM(I21:I{last})', 'mm'))
    notes = []
    if any(key != 'modclark_ki' for key in methods):
        notes.append('Clark calcula la escorrentía acumulada para P > P₀ con (P − P₀)² / (P + 4P₀). El umbral inicial verde es editable.')
    if 'modclark_ki' in methods:
        notes.append('ModClark calcula con el P₀ de cada celda y pondera la escorrentía por área. El P₀ medio es informativo.')
    if len(notes) < 2:
        notes.append('La hora corresponde al final del paso de cálculo. La lluvia se distribuye según la duración de cada bloque.')
    side = len(headers)-2 if len(methods) == 1 else 10
    sheet = _panel(book, result, 'Escorrentía', _RED, widths, side, headers, groups, notes, metrics[:3])
    for i, depth in enumerate(result['rain']):
        if i % 256 == 0:
            _check(cancelled)
        row = _FIRST+i
        end = (i+1)*event.step_seconds
        values = [i+1, event.start+timedelta(seconds=end), end/3600, float(depth),
                  f'=E{row-1}+D{row}' if i else f'=D{row}']
        editable = []
        for key, data in methods.items():
            index = len(values)
            p, e, total = [chart_workbook._column(index+j) for j in range(3)]
            threshold = f'=${p}$21' if i else float(data['po_mean_mm'])
            if key == 'modclark_ki':
                increment = float(data['excess_mm'][i])
                cumulative = f'={total}{row-1}+{e}{row}' if i else f'={e}{row}'
            else:
                if not i:
                    editable.append(index+1)
                rain, po = f'E{row}', f'{p}{row}'
                cumulative = f'=IF({rain}>{po},({rain}-{po})^2/({rain}+4*{po}),0)'
                increment = f'=MAX(0,{total}{row}-{total}{row-1})' if i else f'={total}{row}'
            values.extend([threshold, increment, cumulative, f'=MAX(0,D{row}-{e}{row})'])
        _row(sheet, row, values, editable)
    _chart(sheet, side, last, columns)


def _hydrographs(book, result, cancelled):
    event, methods = result['event'], result['methods']
    last = _FIRST+len(result['rain'])
    headers = ['N.º', 'Fecha y hora', 'Tiempo\n(h)']
    widths = [11, 25, 16]
    groups = [(1, 3, 'Inicio del intervalo', _NAVY)]
    columns, metrics = [], []
    for k, method in enumerate(methods):
        first = 4+3*k
        color = (_TEAL if method == 'modclark_ki' else _BLUE if method == 'clark' else '754899')
        groups.append((first, first+2, NAMES[method], color))
        headers.extend(['Caudal\n(m³/s)', 'Volumen acum.\n(m³)', 'Entrada\n(m³/s)'])
        widths.extend([23, 25, 22] if len(methods) == 1 else [16, 19, 16])
        columns.append((first, NAMES[method], color))
        letter = chart_workbook._column(first-1)
        metrics.append((NAMES[method]+' · Qp', f'=MAX({letter}22:{letter}{last})', 'm³/s'))
    if len(methods) == 1:
        metrics.append(('Volumen de salida', f'=E{last}', 'm³'))
    metrics.append(('Duración simulada', len(result['rain'])*event.step_seconds/3600, 'h'))
    side = 5 if len(methods) == 1 else 7
    sheet = _panel(book, result, 'Hidrogramas', _TEAL, widths, side, headers, groups,
                   ['La fila 0 muestra la condición inicial. Cada caudal medio se sitúa al inicio del intervalo correspondiente.',
                    'El gráfico representa la escorrentía directa simulada. El volumen acumulado incluye el intervalo de cada fila.'],
                   metrics[:3])
    _row(sheet, _FIRST, [0, event.start, 0.]+[0., 0., 0.]*len(methods))
    for i in range(len(result['rain'])):
        if i % 256 == 0:
            _check(cancelled)
        row = _FIRST+i+1
        start = i*event.step_seconds
        values = [i+1, event.start+timedelta(seconds=start), start/3600]
        for data in methods.values():
            q = chart_workbook._column(len(values))
            volume = chart_workbook._column(len(values)+1)
            values.extend([float(data['q'][i]), f'={volume}{row-1}+{q}{row}*{event.step_seconds}',
                           float(data['arrival'][i])])
        _row(sheet, row, values)
    _chart(sheet, side, last, columns, hydro=True)


def write_xlsx(path, result, cancelled=lambda:False, progress=lambda _:None):
    """Build the intermediate workbook in the worker without Qt dependencies."""
    _check(cancelled)
    try:
        from openpyxl import Workbook
    except ImportError as error:
        raise ValueError('Para exportar XLS se necesita openpyxl en el Python de QGIS.') from error
    book = Workbook()
    book.remove(book.active)
    book.properties.creator = 'HidroCAUMAX'
    book.properties.title = 'Pluviograma, escorrentía e hidrogramas'
    _styles(book)
    for build, percent in ((_rainfall, 15), (_runoff, 45), (_hydrographs, 65)):
        build(book, result, cancelled)
        progress(percent)
        _check(cancelled)
    book.save(path)
    progress(78)
    _check(cancelled)
    return Path(path)


def export_xls(destination, result, cancelled=lambda:False, progress=lambda _:None):
    """Publish only a successfully converted Excel 97–2003 workbook."""
    destination = Path(destination).absolute()
    _check(cancelled)
    if destination.suffix.lower() != '.xls':
        raise ValueError('El archivo de destino debe tener extensión .xls.')
    with TemporaryDirectory(prefix='.hidrocaumax-', dir=destination.parent) as folder:
        source = write_xlsx(Path(folder)/'hidrogramas.xlsx', result, cancelled, progress)
        output = source.with_suffix('.xls')
        chart_workbook._convert_xls(source, output)
        with output.open('rb') as binary:
            if binary.read(8) != bytes.fromhex('D0CF11E0A1B11AE1'):
                raise OSError('La conversión no generó un libro XLS válido.')
        _check(cancelled)
        os.replace(output, destination)
    progress(100)
    return destination


def export_rain_xls(destination, data, cancelled=lambda:False, progress=lambda _:None):
    """Export the original rainfall intervals without resampling or running Clark."""
    start, ends, depths = data
    destination = Path(destination).absolute()
    if not ends or len(ends) != len(depths) or len(ends) > 65534:
        raise ValueError('Número de intervalos de lluvia no válido para XLS.')
    _check(cancelled)
    headers = ('Fecha y hora', 'Precipitación (mm)')
    with TemporaryDirectory(prefix='.hidrocaumax-', dir=destination.parent) as folder:
        output = Path(folder)/'pluviograma.xls'
        try:
            import xlwt
        except ImportError:
            xlwt = None
        if xlwt:
            book = xlwt.Workbook()
            sheet = book.add_sheet('Pluviograma')
            sheet.col(0).width = 24*256
            sheet.col(1).width = 25*256
            heading = xlwt.easyxf('font: bold on; align: horiz center; pattern: pattern solid, fore_colour ice_blue;')
            date_style = xlwt.easyxf(num_format_str=_DATE)
            mm_style = xlwt.easyxf('align: horiz center;', num_format_str='0.00')
            for col, title in enumerate(headers):
                sheet.write(0, col, title, heading)
        else:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font
            book = Workbook()
            sheet = book.active
            sheet.title = 'Pluviograma'
            sheet.column_dimensions['A'].width = 24
            sheet.column_dimensions['B'].width = 25
            sheet.append(headers)
            for cell in sheet[1]:
                cell.font = Font(bold=True)
                cell.alignment = Alignment(horizontal='center')
        for i in range(len(ends)+1):
            if i % 256 == 0:
                _check(cancelled)
                progress(85*i/len(ends))
            # Keep the actual time in Excel even when the visible format shows minutes.
            instant = start + timedelta(seconds=float(ends[i-1]) if i else 0)
            serial = (instant - datetime(1899, 12, 30)).total_seconds() / 86400
            if instant < datetime(1900, 3, 1):
                serial -= 1
            if xlwt:
                sheet.write(i+1, 0, serial, date_style)
                if i:
                    sheet.write(i+1, 1, float(depths[i-1]), mm_style)
            else:
                sheet.cell(i+2, 1, serial).number_format = _DATE
                if i:
                    cell = sheet.cell(i+2, 2, float(depths[i-1]))
                    cell.number_format = '0.00'
                    cell.alignment = Alignment(horizontal='center')
        if xlwt:
            book.save(str(output))
        else:
            source = output.with_suffix('.xlsx')
            book.save(source)
            chart_workbook._convert_xls(source, output)
        with output.open('rb') as binary:
            if binary.read(8) != bytes.fromhex('D0CF11E0A1B11AE1'):
                raise OSError('No se generó un libro XLS válido.')
        _check(cancelled)
        os.replace(output, destination)
    progress(100)
    return destination
