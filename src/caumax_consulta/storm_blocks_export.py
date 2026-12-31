"""Export the displayed storm snapshot, with editable Excel charts and figures.

The workbook references the exact storm rows and the shared SCS runoff model.
Editable formulas link the data, charts and interval selector. Figure export
uses the same painters as the two on-screen plots.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape
import math
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QRectF, QSettings, QSize, QStandardPaths, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPageLayout, QPageSize, QPdfWriter
from qgis.PyQt.QtSvg import QSvgGenerator
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox

from . import chart_workbook as workbook
from .chart_export import ChartContextMenu
from .runoff_comparison import MOISTURE_OPTIONS, storm_runoff
from . import excel_storm_interaction as excel_interaction


_REL = workbook._REL
_SHEET = workbook._SHEET
_DRAW = workbook._DRAW
_CHART = workbook._CHART
_HEADER_ROW = 35
_FIRST_ROW = _HEADER_ROW + 1
_DIRECTORY_KEY = 'HidroCAUMAX/storm_blocks/export_directory'
_WORKSHEET_NAME = 'IDF y Pluviograma'
_STORM_OFFSET = 11
_FILTERS = (
    ('Libro de Excel con datos y gráficos (*.xlsx)', '.xlsx'),
    ('Libro de Excel 97-2003 (*.xls)', '.xls'),
    ('Imagen PNG (*.png)', '.png'),
    ('Gráficos vectoriales SVG (*.svg)', '.svg'),
    ('Documento PDF (*.pdf)', '.pdf'),
)
_INTERACTIVE_FILTERS = (
    ('Excel interactivo por clic con macros (*.xlsm)', '.xlsm'),
    ('Excel 97-2003 interactivo por clic con macros (*.xls)', '.xls'),
)


def _export_filters():
    """Only offer the macro export when desktop Excel is installed."""
    options = tuple(item for item in _FILTERS
                    if item[1] != '.xls' or workbook._converter() is not None)
    if excel_interaction.excel_powershell() is not None:
        return _INTERACTIVE_FILTERS + options
    return options


_PATTERNS = {
    'alternating': 'Bloques alternos · máximo central',
    'early': 'Bloques alternos · máximo al 25 %',
    'late': 'Bloques alternos · máximo al 75 %',
    'front-loaded': 'Máximo al inicio',
    'back-loaded': 'Máximo al final',
    'uniform': 'Uniforme',
}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('El aguacero contiene un valor numérico no válido.')
    return str(value)


def _text(value):
    return escape(str(value), quote=False)


def _metadata(result, *, compact=False):
    from .storm_blocks import (
        FORMULA_DESCRIPTION, MANUAL_FORMULA_DESCRIPTION, REFERENCE_IMPLEMENTATION_URL, SOURCE_URL,
    )
    inputs, config = result.inputs, result.config
    number = lambda value: (f'{float(_number(value)):.2f}' if compact else _number(value)).replace('.', ',')
    period = 'sin asignar' if inputs.return_period is None else number(inputs.return_period) + ' años'
    return (
        'HidroCAUMAX · Aguacero Bloques · IDF genérica 5.2-IC',
        f'T = {period} · A = {number(inputs.area_km2)} km² · Tc = {number(inputs.concentration_time_h)} h',
        f'Pd = {number(inputs.precipitation_mm)} mm · I1/Id = {number(inputs.torrentiality)} · '
        f'Pd corregida = {number(result.adjusted_daily_precipitation_mm)} mm',
        f'D = {number(result.duration_minutes)} min · Δt = {number(config.block_minutes)} min · '
        f'{config.block_count} bloques · {_PATTERNS[config.pattern]}',
        'Datos del estado exportado; gráficos editables vinculados a las tablas. '
        'B6 selecciona el punto IDF y O6 el bloque; 0 elimina el resaltado.',
        (MANUAL_FORMULA_DESCRIPTION if inputs.manual_daily_intensity_mm_h is not None
         else FORMULA_DESCRIPTION),
        f'Norma de referencia: {SOURCE_URL}',
        f'Implementación de referencia: {REFERENCE_IMPLEMENTATION_URL}',
    )


def _style(config, name, default):
    value = config.get(name, {})
    value = value if isinstance(value, dict) else {}
    color = str(value.get('color', default)).lstrip('#')
    if not re.fullmatch('[0-9A-Fa-f]{6}', color):
        color = default
    try:
        width = float(value.get('width', 2))
    except (TypeError, ValueError):
        width = 2
    width = width if math.isfinite(width) and 0.1 <= width <= 12 else 2
    dash = {'solid': 'solid', 'dashed': 'dash', 'dotted': 'dot'}.get(value.get('line_style'), 'solid')
    return color.upper(), width, dash


@dataclass(frozen=True)
class _Formula:
    expression: str
    value: object


def _cached(value):
    return value.value if isinstance(value, _Formula) else value


def _cell(column, row, value, style=0):
    address = f'{workbook._column(column)}{row}'
    if isinstance(value, _Formula):
        formula = _text(value.expression)
        if value.value is None:
            return f'<c r="{address}" s="{style}" t="e"><f>{formula}</f><v>#N/A</v></c>'
        if isinstance(value.value, str):
            return f'<c r="{address}" s="{style}" t="str"><f>{formula}</f><v>{_text(value.value)}</v></c>'
        return f'<c r="{address}" s="{style}"><f>{formula}</f><v>{_number(value.value)}</v></c>'
    if isinstance(value, str):
        return f'<c r="{address}" s="{style}" t="inlineStr"><is><t>{_text(value)}</t></is></c>'
    if value is None:
        return ''
    return f'<c r="{address}" s="{style}"><v>{_number(value)}</v></c>'


def _worksheet(title, headers, rows, metadata):
    data = []
    for row, value in enumerate((title, *metadata[1:5]), 1):
        data.append(f'<row r="{row}" ht="22" customHeight="1">{_cell(0, row, value, 1 if row == 1 else 0)}</row>')
    data.append(f'<row r="{_HEADER_ROW}" ht="34" customHeight="1">' + ''.join(
        _cell(col, _HEADER_ROW, value, 2) for col, value in enumerate(headers)) + '</row>')
    for row, values in enumerate(rows, _FIRST_ROW):
        data.append(f'<row r="{row}">' + ''.join(_cell(col, row, value, 3) for col, value in enumerate(values)) + '</row>')
    last = _FIRST_ROW + len(rows)
    for row, value in enumerate(metadata[5:], last + 1):
        data.append(f'<row r="{row}">{_cell(0, row, value)}</row>')
    end = workbook._column(len(headers) - 1)
    return (f'<worksheet xmlns="{_SHEET}" xmlns:r="{_REL}">'
            '<sheetViews><sheetView workbookViewId="0" showGridLines="0">'
            f'<pane ySplit="{_HEADER_ROW}" topLeftCell="A{_FIRST_ROW}" activePane="bottomLeft" state="frozen"/>'
            '</sheetView></sheetViews><sheetFormatPr defaultRowHeight="17"/>'
            '<cols><col min="1" max="12" width="18" customWidth="1"/></cols>'
            f'<sheetData>{"".join(data)}</sheetData>'
            f'<autoFilter ref="A{_HEADER_ROW}:{end}{last - 1}"/>'
            '<pageMargins left="0.25" right="0.25" top="0.35" bottom="0.35" header="0" footer="0"/>'
            '<pageSetup paperSize="8" orientation="landscape" fitToWidth="1" fitToHeight="0"/>'
            '<drawing r:id="rId1"/></worksheet>')


def _reference(sheet, column, values):
    column = workbook._column(column)
    formula = f"'{sheet}'!${column}${_FIRST_ROW}:${column}${_FIRST_ROW + len(values) - 1}"
    points = ''.join(f'<c:pt idx="{index}"><c:v>{_number(_cached(value))}</c:v></c:pt>'
                     for index, value in enumerate(values) if _cached(value) is not None)
    return (f'<c:numRef><c:f>{_text(formula)}</c:f><c:numCache><c:formatCode>0.00</c:formatCode>'
            f'<c:ptCount val="{len(values)}"/>{points}</c:numCache></c:numRef>')


def _line(style):
    color, width, dash = style
    return (f'<a:ln w="{round(12700 * width)}"><a:solidFill><a:srgbClr val="{color}"/>'
            f'</a:solidFill><a:prstDash val="{dash}"/></a:ln>')


def _xy_series(index, name, sheet, rows, x_column, y_column, style, *, marker=False):
    symbol = (f'<c:marker><c:symbol val="circle"/><c:size val="7"/><c:spPr>'
              f'<a:solidFill><a:srgbClr val="{style[0]}"/></a:solidFill></c:spPr></c:marker>' if marker else
              '<c:marker><c:symbol val="none"/></c:marker>')
    line = '<a:ln><a:noFill/></a:ln>' if marker else _line(style)
    return (f'<c:ser><c:idx val="{index}"/><c:order val="{index}"/>'
            f'<c:tx><c:v>{_text(name)}</c:v></c:tx><c:spPr>{line}</c:spPr>{symbol}'
            f'<c:xVal>{_reference(sheet, x_column, [row[x_column] for row in rows])}</c:xVal>'
            f'<c:yVal>{_reference(sheet, y_column, [row[y_column] for row in rows])}</c:yVal>'
            '<c:smooth val="0"/></c:ser>')


def _chart(title, plot, *, legend=False):
    legend_xml = '<c:legend><c:legendPos val="t"/></c:legend>' if legend else ''
    return (f'<c:chartSpace xmlns:c="{_CHART}" xmlns:a="{_DRAW}"><c:chart>'
            f'{workbook._rich_title(title)}<c:plotArea><c:layout/>{plot}</c:plotArea>'
            f'{legend_xml}<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart></c:chartSpace>')


def _axis(*args, grid=True):
    xml = workbook._axis(*args)
    return xml if grid else xml.replace('<c:majorGridlines/>', '')


def _idf_chart(result, rows, config):
    style = _style(config, 'idf_style', '207CAA')
    series = _xy_series(0, 'Intensidad IDF', _WORKSHEET_NAME, rows, 0, 2, style)
    series += _xy_series(1, 'Intensidad en Tc', _WORKSHEET_NAME, rows[:1], 5, 6, ('6D7F44', 0, 'solid'), marker=True)
    series += _xy_series(2, 'Intensidad en D', _WORKSHEET_NAME, rows[:1], 8, 9, ('B8852E', 0, 'solid'), marker=True)
    series += _xy_series(3, 'Punto IDF seleccionado', _WORKSHEET_NAME, rows, 0, 4,
                         ('B78A19', 0, 'solid'), marker=True)
    limits = config.get('idf_range', (5, 1440))
    if (not isinstance(limits, (tuple, list)) or len(limits) != 2
            or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in limits)
            or not 0 < limits[0] < limits[1] <= 1440):
        limits = (5, 1440)
    plot = ('<c:scatterChart><c:scatterStyle val="lineMarker"/><c:varyColors val="0"/>' + series +
            '<c:axId val="1"/><c:axId val="2"/></c:scatterChart>' +
            _axis(1, 2, 'b', 'Duración (min) · escala logarítmica', True, limits, grid=config.get('grid', True)) +
            _axis(2, 1, 'l', 'Intensidad (mm/h)', False, None, grid=config.get('grid', True)))
    return _chart('Función IDF', plot, legend=True)


def _storm_series(index, title, rows, column, *, color, labels=False, outline=False):
    graphical = ('<a:noFill/><a:ln w="25400"><a:solidFill><a:srgbClr val="B78A19"/>'
                 '</a:solidFill></a:ln>' if outline else
                 f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:ln><a:noFill/></a:ln>')
    label_xml = '<c:dLbls><c:dLblPos val="outEnd"/><c:showVal val="1"/></c:dLbls>' if labels else ''
    return (f'<c:ser><c:idx val="{index}"/><c:order val="{index}"/>'
            f'<c:tx><c:v>{_text(title)}</c:v></c:tx><c:spPr>{graphical}</c:spPr>'
            f'<c:invertIfNegative val="0"/>{label_xml}'
            f'<c:cat>{_reference(_WORKSHEET_NAME, _STORM_OFFSET + 2, [row[2] for row in rows])}</c:cat>'
            f'<c:val>{_reference(_WORKSHEET_NAME, _STORM_OFFSET + column, [row[column] for row in rows])}</c:val>'
            '</c:ser>')


def _storm_xy_series(index, title, rows, x_col, y_col, style, *, marker=False):
    full = [(None,) * _STORM_OFFSET + tuple(row) for row in rows]
    return _xy_series(index, title, _WORKSHEET_NAME, full,
                      _STORM_OFFSET + x_col, _STORM_OFFSET + y_col, style, marker=marker)


def _visible_storm_bars(config, runoff):
    intensity = config.get('ordinate') == 'intensity'
    show_p = config.get('show_precipitation', True)
    show_e = runoff is not None and config.get('show_scs_runoff', False)
    return intensity, show_p, show_e


def _storm_y_axis(axis_id, other_id, side, title, *, grid):
    # Keep the threshold marker at zero and let Excel scale the maximum dynamically.
    xml = _axis(axis_id, other_id, side, title, False, None, grid=grid)
    xml = xml.replace('</c:scaling>', '<c:min val="0"/></c:scaling>')
    if not title:
        xml = xml.replace('</c:scaling>', '</c:scaling><c:delete val="1"/>')
    return xml


def _storm_chart(result, rows, cumulative, config, runoff):
    color, _, _ = _style(config, 'block_style', '4B9DC1')
    intensity, show_p, show_e = _visible_storm_bars(config, runoff)
    show_ci = runoff is not None and config.get('show_runoff_coefficient', False)
    accumulated = config.get('show_accumulated', True) and not show_ci and (show_p or show_e)
    bars = ''
    index = 0
    if show_p:
        bars += _storm_series(index, 'Intensidad (Ii)' if intensity else 'Precipitación (Pi)',
                              rows, 4 if intensity else 3, color=color, labels=True)
        index += 1
    if show_e:
        bars += _storm_series(index, 'Escorrentía (Ei)', rows, 14,
                              color='EF6B64', labels=True)
        index += 1
    bars += _storm_series(index, 'Intervalo seleccionado', rows, 13,
                          color='B78A19', outline=True)
    index += 1
    plot = ('<c:barChart><c:barDir val="col"/><c:grouping val="clustered"/>'
            '<c:varyColors val="0"/>' + bars + '<c:gapWidth val="0"/><c:overlap val="100"/>'
            '<c:axId val="10"/><c:axId val="20"/></c:barChart>')
    scatter = ''
    if accumulated and show_p:
        scatter += _storm_xy_series(index, 'Precipitación acumulada', cumulative, 15, 16,
                                    ('315D72', 2, 'dash'))
        index += 1
    if accumulated and show_e:
        scatter += _storm_xy_series(index, 'Escorrentía acumulada', cumulative, 15, 17,
                                    ('8B0000', 2, 'dash'))
        index += 1
    if runoff is not None and config.get('show_threshold', True):
        scatter += _storm_xy_series(index, 'Umbral de escorrentía (Po)', rows, 1, 11,
                                    ('FFEB00', 0, 'solid'), marker=True)
        index += 1
    if show_ci:
        scatter += _storm_xy_series(index, 'Coeficiente de escorrentía (Ci)', rows, 1, 12,
                                    ('000000', 0, 'solid'), marker=True)
    if scatter:
        plot += ('<c:scatterChart><c:scatterStyle val="lineMarker"/><c:varyColors val="0"/>'
                 + scatter + '<c:axId val="11"/><c:axId val="21"/></c:scatterChart>')
    categories = '<c:scaling><c:orientation val="minMax"/></c:scaling>'
    plot += ('<c:catAx><c:axId val="10"/>' + categories + '<c:axPos val="b"/>'
             + workbook._rich_title('Tiempo al final del intervalo (min)')
             + '<c:numFmt formatCode="0.##" sourceLinked="0"/>'
             '<c:crossAx val="20"/><c:crosses val="autoZero"/><c:auto val="1"/>'
             '<c:lblAlgn val="ctr"/><c:lblOffset val="100"/></c:catAx>')
    if show_p:
        left_title = 'Intensidad (mm/h)' if intensity else 'Precipitación por bloque (mm)'
    elif show_e:
        left_title = 'Intensidad de escorrentía (mm/h)' if intensity else 'Escorrentía por bloque (mm)'
    else:
        left_title = ''
    plot += _storm_y_axis(20, 10, 'l', left_title, grid=config.get('grid', True)).replace(
        '</c:valAx>', '<c:crossBetween val="between"/></c:valAx>')
    if scatter:
        secondary_title = ('Coef. Escorrentía Ci (adim.)' if show_ci else 'Acumulada (mm)' if accumulated else '')
        x_axis = _axis(11, 21, 'b', '', False, (0, result.duration_minutes), grid=False)
        x_axis = x_axis.replace('</c:scaling>', '</c:scaling><c:delete val="1"/>')
        y_axis = _storm_y_axis(21, 11, 'r', secondary_title, grid=False).replace(
            '<c:crosses val="min"/>', '<c:crosses val="max"/>')
        plot += x_axis + y_axis
    return _chart('Hietograma sintético' if intensity else 'Pluviograma sintético', plot, legend=True)


def _styles():
    return (f'<styleSheet xmlns="{_SHEET}">'
            '<fonts count="4"><font><sz val="10"/><name val="Arial"/></font>'
            '<font><b/><sz val="16"/><color rgb="FF003366"/><name val="Arial"/></font>'
            '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Arial"/></font>'
            '<font><sz val="10"/><color rgb="FFC62828"/><name val="Arial"/></font></fonts>'
            '<fills count="3"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FF003366"/><bgColor indexed="64"/></patternFill></fill></fills>'
            '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
            '<border><left style="medium"><color rgb="FF2166A5"/></left><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="8"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            '<xf numFmtId="0" fontId="2" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1">'
            '<alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
            '<xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            '<xf numFmtId="2" fontId="3" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>'
            '<xf numFmtId="2" fontId="3" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>'
            '<xf numFmtId="2" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1"/>'
            '<xf numFmtId="0" fontId="2" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
            '<alignment horizontal="center" vertical="center" wrapText="1"/></xf></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            '<dxfs count="1"><dxf><fill><patternFill patternType="solid"><fgColor rgb="FFFFE6A6"/></patternFill></fill></dxf></dxfs></styleSheet>')


def _combined_worksheet(idf_headers, idf_rows, storm_headers, storm_rows, cumulative, metadata, controls,
                        moisture_label):
    data = []
    for row, value in enumerate(metadata[:5], 1):
        cells = _cell(0, row, value, 1 if row == 1 else 0)
        if row == 5 and moisture_label:
            cells += _cell(_STORM_OFFSET, row, 'Humedad Antecedente')
            cells += _cell(_STORM_OFFSET + 2, row, moisture_label)
        data.append(f'<row r="{row}" ht="22" customHeight="1">'
                    + cells + '</row>')
    data.append('<row r="6" ht="22" customHeight="1">'
                + _cell(0, 6, 'Punto IDF seleccionado') + _cell(1, 6, 0)
                + ''.join(
        _cell(_STORM_OFFSET + col, 6, value, 3 if col % 2 and col != 3 else 0)
        for col, value in enumerate(controls)) + '</row>')
    data.append('<row r="33">' + _cell(0, 33, 'Valores de la curva IDF', 1)
                + _cell(_STORM_OFFSET, 33, 'Valores del pluviograma sintético', 1) + '</row>')
    data.append(f'<row r="{_HEADER_ROW}" ht="34" customHeight="1">'
                + ''.join(_cell(col, _HEADER_ROW, value, 2)
                          for col, value in enumerate(idf_headers))
                + ''.join(_cell(_STORM_OFFSET + col, _HEADER_ROW, value, 7 if col in (6, 8) else 2)
                          for col, value in enumerate(storm_headers)) + '</row>')
    count = max(len(idf_rows), len(storm_rows), len(cumulative))
    for index in range(count):
        row = _FIRST_ROW + index
        cells = (''.join(_cell(col, row, value, 3)
                         for col, value in enumerate(idf_rows[index]))
                 if index < len(idf_rows) else '')
        cells += (''.join(_cell(_STORM_OFFSET + col, row, value,
                                {6: 4, 7: 5, 8: 6}.get(col, 3))
                          for col, value in enumerate(storm_rows[index]))
                  if index < len(storm_rows) else '')
        cells += (''.join(_cell(_STORM_OFFSET + col, row, value, 3)
                          for col, value in enumerate(cumulative[index]) if col >= 15)
                  if index < len(cumulative) else '')
        data.append(f'<row r="{row}">{cells}</row>')
    for row, value in enumerate(metadata[5:], _FIRST_ROW + count + 2):
        data.append(f'<row r="{row}">{_cell(0, row, value)}</row>')
    last = _HEADER_ROW + len(storm_rows)
    last_idf = _HEADER_ROW + len(idf_rows)
    return (f'<worksheet xmlns="{_SHEET}" xmlns:r="{_REL}">'
            '<sheetViews><sheetView workbookViewId="0" showGridLines="0">'
            f'<pane ySplit="{_HEADER_ROW}" topLeftCell="A{_FIRST_ROW}" '
            'activePane="bottomLeft" state="frozen"/>'
            '</sheetView></sheetViews><sheetFormatPr defaultRowHeight="17"/>'
            '<cols><col min="1" max="10" width="17" customWidth="1"/>'
            '<col min="11" max="11" width="3" customWidth="1"/>'
            '<col min="12" max="22" width="18" customWidth="1"/>'
            '<col min="23" max="29" width="18" customWidth="1"/></cols>'
            f'<sheetData>{"".join(data)}</sheetData>'
            f'<conditionalFormatting sqref="L{_FIRST_ROW}:V{last}"><cfRule type="expression" dxfId="0" priority="1">'
            f'<formula>AND($O$6&gt;0,$L{_FIRST_ROW}=$O$6)</formula></cfRule></conditionalFormatting>'
            f'<conditionalFormatting sqref="A{_FIRST_ROW}:D{last_idf}">'
            '<cfRule type="expression" dxfId="0" priority="2">'
            f'<formula>AND($B$6&gt;0,ROW()-{_HEADER_ROW}=$B$6)</formula></cfRule></conditionalFormatting>'
            '<dataValidations count="2"><dataValidation type="whole" operator="between" '
            'allowBlank="1" showErrorMessage="1" sqref="O6"><formula1>0</formula1>'
            f'<formula2>{len(storm_rows)}</formula2></dataValidation>'
            '<dataValidation type="whole" operator="between" allowBlank="1" '
            'showErrorMessage="1" sqref="B6"><formula1>0</formula1>'
            f'<formula2>{len(idf_rows)}</formula2></dataValidation></dataValidations>'
            '<pageMargins left="0.25" right="0.25" top="0.35" bottom="0.35" '
            'header="0" footer="0"/>'
            '<pageSetup paperSize="8" orientation="landscape" fitToWidth="1" fitToHeight="0"/>'
            '<drawing r:id="rId1"/></worksheet>')


def _storm_tables(result, config):
    """Complete live worksheet data and sparse linked XY helpers."""
    # The widget has already applied the moisture factor to the basic Po.
    threshold = config.get('runoff_threshold_mm')
    runoff = storm_runoff(result.blocks, threshold) if threshold is not None else None
    selected = config.get('selected_interval', -1)
    selected = selected + 1 if type(selected) is int and 0 <= selected < len(result.blocks) else 0
    intensity, show_p, show_e = _visible_storm_bars(config, runoff)
    # The selection outline must never introduce values from a hidden series.
    if show_p:
        highlight = 4 if intensity else 3
    elif show_e:
        highlight = 14 if intensity else 7
    else:
        highlight = None
    column = workbook._column(_STORM_OFFSET + highlight) if highlight is not None else None
    last = _HEADER_ROW + len(result.blocks)
    controls = [
        'Po aplicado (mm)' if runoff else None, runoff.threshold_mm if runoff else None,
        'Bloque seleccionado', selected,
        'Inicio t (min)', None, 'P total (mm)', _Formula(f'SUM(O{_FIRST_ROW}:O{last})', result.total_depth_mm),
        'E total (mm)', None, 'C evento', None,
    ]
    if runoff:
        onset = runoff.onset_minutes if runoff.onset_minutes is not None else 'Sin escorrentía'
        controls[5] = _Formula(
            f'IF(COUNTIF(S{_FIRST_ROW}:S{last},">0")=0,"Sin escorrentía",'
            f'SUMPRODUCT(--(S{_FIRST_ROW}:S{last}>0),--(R{_FIRST_ROW}:R{last}=S{_FIRST_ROW}:S{last}),M{_FIRST_ROW}:M{last}))',
            onset)
        controls[9] = _Formula(f'SUM(S{_FIRST_ROW}:S{last})', runoff.total_mm)
        controls[11] = _Formula('IF(S6>0,U6/S6,0)', runoff.event_coefficient)
    rows = []
    for i, block in enumerate(result.blocks):
        r = _FIRST_ROW + i
        p = block.depth_mm
        current = [block.index, block.start_minutes, block.end_minutes, p,
                   _Formula(f'IF(N{r}>M{r},O{r}*60/(N{r}-M{r}),0)', block.intensity_mm_h),
                   _Formula(f'SUM($O${_FIRST_ROW}:O{r})', block.cumulative_mm),
                   None, None, None, block.increment_index, block.increment_duration_minutes,
                   None, None, _Formula('NA()', None), None]
        if runoff:
            e, c = runoff.incremental_mm[i], runoff.interval_coefficients[i]
            previous = '0' if i == 0 else f'R{r-1}'
            current[6] = _Formula(f'IF(Q{r}<=$M$6,0,(Q{r}-$M$6)^2/(Q{r}+4*$M$6))',
                                  runoff.cumulative_mm[i])
            current[7] = _Formula(f'MAX(0,R{r}-{previous})', e)
            current[8] = _Formula(f'IF(AND(S{r}>0,O{r}>0),S{r}/O{r},0)', c)
            current[11] = _Formula(f'IF(AND(S{r}>0,{previous}=0),0,NA())',
                                   0. if i == runoff.onset_index else None)
            current[12] = _Formula(f'IF(S{r}>0,T{r},NA())', c if e > 0 else None)
            # Only the chart helper changes units. Ei and the cumulative curve stay in mm.
            if intensity:
                current[14] = _Formula(
                    f'IF(AND(S{r}>0,N{r}>M{r}),S{r}*60/(N{r}-M{r}),NA())',
                    e * 60 / (block.end_minutes - block.start_minutes) if e > 0 else None)
            else:
                current[14] = _Formula(f'IF(S{r}>0,S{r},NA())', e if e > 0 else None)
        if highlight is not None:
            current[13] = _Formula(f'IF(L{r}=$O$6,{column}{r},NA())',
                                   _cached(current[highlight]) if selected == block.index else None)
        rows.append(tuple(current))
    cumulative = [(None,) * 15 + (0., 0., 0. if runoff else None)]
    for i, block in enumerate(result.blocks):
        r = _FIRST_ROW + i
        cumulative.append((None,) * 15 + (
            _Formula(f'N{r}', block.end_minutes),
            _Formula(f'Q{r}', block.cumulative_mm),
            _Formula(f'R{r}', runoff.cumulative_mm[i]) if runoff else None))
    return rows, cumulative, controls, runoff


def _write_xlsx(destination, result, config):
    if not result.idf or not result.blocks or len(result.idf) > 1500 or len(result.blocks) > 1440:
        raise ValueError('No hay tablas válidas del aguacero para exportar.')
    metadata = _metadata(result)
    idf = [(point.duration_minutes, point.factor, point.intensity_mm_h, point.depth_mm,
            _Formula(f'IF(ROW()-{_HEADER_ROW}=$B$6,C{_FIRST_ROW + index},NA())', None),
            result.tc_point.duration_minutes if index == 0 else None,
            result.tc_point.intensity_mm_h if index == 0 else None, None,
            result.duration_minutes if index == 0 else None,
            result.average_intensity_mm_h if index == 0 else None)
           for index, point in enumerate(result.idf)]
    storm, cumulative, controls, runoff = _storm_tables(result, config)
    moisture_label = None
    if runoff:
        moisture = config.get('antecedent_moisture', 'normal')
        moisture_label = next((title for key, title, _ in MOISTURE_OPTIONS if key == moisture), None)
    idf_headers = ('Duración (min)', 'Factor Fa', 'Intensidad (mm/h)', 'Precipitación (mm)', 'Marcador IDF',
                   'Tc (min)', 'Intensidad en Tc (mm/h)', '', 'D (min)', 'Intensidad en D (mm/h)')
    storm_headers = ('Bloque', 'Inicio (min)', 'Fin (min)', 'Precipitación (mm)',
                     'Intensidad (mm/h)', '∑P (mm)', '∑Ei (mm)', 'Escorrentía Ei (mm)',
                     'Coef. Escorrentía Ci', 'Incremento de origen', 'Duración del incremento (min)',
                     'Marcador Po', 'Marcador Ci', 'Intervalo seleccionado',
                     'Ei gráfico (mm/h)' if config.get('ordinate') == 'intensity' else 'Ei gráfico (mm)',
                     'Tiempo acumuladas (min)', '∑P gráfico (mm)', '∑Ei gráfico (mm)')
    parts = {'/xl/workbook.xml': 'spreadsheetml.sheet.main',
             '/xl/styles.xml': 'spreadsheetml.styles',
             '/xl/worksheets/sheet1.xml': 'spreadsheetml.worksheet',
             '/xl/drawings/drawing1.xml': 'drawing',
             '/xl/charts/chart1.xml': 'drawingml.chart',
             '/xl/charts/chart2.xml': 'drawingml.chart'}
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED) as book:
        book.writestr('[Content_Types].xml',
                      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      '<Default Extension="xml" ContentType="application/xml"/>' + ''.join(
                          f'<Override PartName="{part}" ContentType="application/vnd.openxmlformats-officedocument.{kind}+xml"/>'
                          for part, kind in parts.items()) + '</Types>')
        book.writestr('_rels/.rels', workbook._relationships((('officeDocument', 'xl/workbook.xml'),)))
        book.writestr('xl/workbook.xml', f'<workbook xmlns="{_SHEET}" xmlns:r="{_REL}">'
                      '<bookViews><workbookView/></bookViews><sheets>'
                      f'<sheet name="{_WORKSHEET_NAME}" sheetId="1" r:id="rId1"/>'
                      '</sheets><calcPr calcMode="auto" fullCalcOnLoad="1"/></workbook>')
        book.writestr('xl/_rels/workbook.xml.rels', workbook._relationships(
            (('worksheet', 'worksheets/sheet1.xml'), ('styles', 'styles.xml'))))
        book.writestr('xl/styles.xml', _styles())
        book.writestr('xl/worksheets/sheet1.xml', _combined_worksheet(
            idf_headers, idf, storm_headers, storm, cumulative, metadata, controls, moisture_label))
        book.writestr('xl/worksheets/_rels/sheet1.xml.rels', workbook._relationships(
            (('drawing', '../drawings/drawing1.xml'),)))
        drawing = workbook._drawing(0, (None, None)).replace(
            '<xdr:row>0</xdr:row>', '<xdr:row>6</xdr:row>').replace(
            '<xdr:row>18</xdr:row>', '<xdr:row>31</xdr:row>')
        book.writestr('xl/drawings/drawing1.xml', drawing)
        book.writestr('xl/drawings/_rels/drawing1.xml.rels', workbook._relationships((
            ('chart', '../charts/chart1.xml'), ('chart', '../charts/chart2.xml'))))
        book.writestr('xl/charts/chart1.xml', _idf_chart(result, idf, config))
        book.writestr('xl/charts/chart2.xml', _storm_chart(result, storm, cumulative, config, runoff))


def export_storm_workbook(destination, result, config=None):
    """Atomically export both numeric tables and their linked Excel charts."""
    destination = Path(destination).absolute()
    suffix = destination.suffix.lower()
    if suffix not in ('.xlsx', '.xls', '.xlsm'):
        raise ValueError('El libro del aguacero debe guardarse como XLSX, XLSM o XLS.')
    config = config or {}
    interactive = suffix == '.xlsm' or (suffix == '.xls' and config.get('excel_click_link') is True)
    with TemporaryDirectory(prefix='.hidrocaumax-storm-', dir=destination.parent) as folder:
        temporary = Path(folder) / 'aguacero.xlsx'
        _write_xlsx(temporary, result, config)
        if interactive:
            converted = temporary.with_suffix(suffix)
            excel_interaction.export_interactive_excel(temporary, converted, len(result.idf), len(result.blocks))
            temporary = converted
        elif suffix == '.xls':
            converted = temporary.with_suffix('.xls')
            workbook._convert_xls(temporary, converted)
            with converted.open('rb') as binary:
                if binary.read(8) != bytes.fromhex('D0CF11E0A1B11AE1'):
                    raise OSError('La conversión no generó un XLS 97-2003 válido.')
            temporary = converted
        os.replace(temporary, destination)
    return destination


def _paint_figure(painter, result, plots, width=1600, height=800):
    painter.setRenderHint(QPainter.Antialiasing)
    painter.fillRect(QRectF(0, 0, width, height), Qt.white)
    metadata = _metadata(result, compact=True)
    painter.setPen(QColor('#003366'))
    painter.setFont(QFont('Arial', 15, QFont.Bold))
    painter.drawText(QRectF(24, 12, width - 48, 34), Qt.AlignLeft | Qt.AlignVCenter, metadata[0])
    painter.setFont(QFont('Arial', 10))
    for offset, line in enumerate(metadata[1:4]):
        painter.drawText(QRectF(24, 46 + offset * 22, width - 48, 22), Qt.AlignLeft | Qt.AlignVCenter, line)
    panel_width = (width - 72) / 2
    for index, plot in enumerate(plots):
        painter.save()
        try:
            painter.translate(24 + index * (panel_width + 24), 122)
            panel = QRectF(0, 0, panel_width, height - 154)
            painter.setClipRect(panel)
            size = plot.size()
            scale = min(panel.width() / max(1, size.width()), panel.height() / max(1, size.height()))
            fitted = QRectF((panel.width() - size.width() * scale) / 2,
                            (panel.height() - size.height() * scale) / 2,
                            size.width() * scale, size.height() * scale)
            plot.paint_to(painter, fitted)
        finally:
            painter.restore()
    painter.setFont(QFont('Arial', 8))
    painter.setPen(QColor('#4a5967'))
    painter.drawText(QRectF(24, height - 25, width - 48, 18), Qt.AlignLeft | Qt.AlignVCenter,
                     'HidroCAUMAX · Datos del estado exportado · Modelo de aguacero de HidroMet ESP')


def export_storm_figure(destination, result, plots):
    """Export both current plot views in a PNG, SVG or PDF without resizing UI."""
    destination = Path(destination).absolute()
    suffix = destination.suffix.lower()
    if suffix not in ('.png', '.svg', '.pdf') or len(plots) != 2:
        raise ValueError('Selecciona PNG, SVG o PDF para exportar las dos gráficas.')
    width = 1600
    panel_width = (width - 72) / 2
    height = math.ceil(min(900, max(260, *(panel_width * plot.height() / max(1, plot.width())
                                          for plot in plots)))) + 154
    dpi = max(72, round(plots[0].logicalDpiY()))
    with TemporaryDirectory(prefix='.hidrocaumax-storm-', dir=destination.parent) as folder:
        temporary = Path(folder) / ('aguacero' + suffix)
        if suffix == '.png':
            device = QImage(width, height, QImage.Format_RGB32)
            device.setDotsPerMeterX(round(dpi / .0254))
            device.setDotsPerMeterY(round(dpi / .0254))
        elif suffix == '.svg':
            device = QSvgGenerator()
            device.setFileName(str(temporary))
            device.setSize(QSize(width, height))
            device.setResolution(dpi)
            device.setViewBox(QRectF(0, 0, width, height))
            device.setTitle('HidroCAUMAX · IDF y Pluviograma')
            device.setDescription('Dos gráficas del estado calculado de Aguacero Bloques.')
        else:
            device = QPdfWriter(str(temporary))
            device.setResolution(dpi)
            device.setPageSize(QPageSize(QPageSize.A4))
            device.setPageOrientation(QPageLayout.Landscape)
            device.setTitle('HidroCAUMAX · IDF y Pluviograma')
            device.setCreator('HidroCAUMAX')
        painter = QPainter(device)
        if not painter.isActive():
            raise OSError('No se pudo crear el archivo de gráficas.')
        try:
            if suffix == '.pdf':
                scale = min(device.width() / width, device.height() / height)
                painter.translate((device.width() - width * scale) / 2, (device.height() - height * scale) / 2)
                painter.scale(scale, scale)
            _paint_figure(painter, result, plots, width, height)
        finally:
            painter.end()
        if suffix == '.png' and not device.save(str(temporary), 'PNG'):
            raise OSError('No se pudo guardar la imagen PNG.')
        # Finish the PDF writer before replacing its file, including on Windows.
        del device
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise OSError('No se pudo guardar el archivo de gráficas.')
        os.replace(temporary, destination)
    return destination


class StormBlocksExportController(QObject):
    """Connect one export button to the current snapshot and remember its folder."""
    def __init__(self, widget, parent=None):
        super().__init__(parent or widget)
        self.widget = widget
        self._busy = False
        self._disposed = False
        widget.export_requested.connect(self.export)
        self.chart_menus = [
            ChartContextMenu(plot, title, workbook=self,
                             available=lambda: not self._disposed and self.widget.result is not None)
            for plot, title in ((widget.idf_plot, 'Función IDF'),
                                (widget.block_plot, 'Pluviograma sintético'))
            if hasattr(plot, 'installEventFilter')
        ]

    @property
    def busy(self):
        return self._busy

    def save(self):
        self.export(workbook_only=True)

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        if not sip.isdeleted(self.widget):
            try:
                self.widget.export_requested.disconnect(self.export)
            except (TypeError, RuntimeError):
                pass

    def export(self, *, workbook_only=False):
        if self._disposed or self._busy or sip.isdeleted(self.widget) or self.widget.result is None:
            return
        self._busy = True
        try:
            settings = QSettings()
            default = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home())
            directory = str(settings.value(_DIRECTORY_KEY, default))
            if not Path(directory).is_dir():
                directory = default
            filters = _export_filters()
            if workbook_only:
                filters = tuple(item for item in filters if item[1] in ('.xls', '.xlsx', '.xlsm'))
            path, selected = QFileDialog.getSaveFileName(
                self.widget, 'Exportar XLS',
                str(Path(directory) / ('IDF-Pluviograma Sintético' + filters[0][1])),
                ';;'.join(label for label, _ in filters))
            if not path or self._disposed or sip.isdeleted(self.widget):
                return
            suffix = next((extension for label, extension in filters if label == selected), '.xlsx')
            destination = Path(path)
            extensions = (filters if workbook_only else (*_FILTERS, *_INTERACTIVE_FILTERS))
            if destination.suffix.lower() not in {extension for _, extension in extensions}:
                destination = Path(path + suffix)
            result = self.widget.result
            if result is None:
                return
            if destination.suffix.lower() in ('.xlsx', '.xls', '.xlsm'):
                config = dict(self.widget.snapshot())
                config['excel_click_link'] = any(label == selected for label, _ in _INTERACTIVE_FILTERS)
                runoff_reader = getattr(self.widget, 'runoff_snapshot', None)
                runoff = runoff_reader() if callable(runoff_reader) else None
                if runoff is not None:
                    config['runoff_threshold_mm'] = runoff.threshold_mm
                config['selected_interval'] = getattr(self.widget.block_plot, 'selected_interval', -1)
                view = getattr(self.widget.idf_plot, 'view', None)
                if isinstance(view, (tuple, list)) and len(view) == 2:
                    config['idf_range'] = tuple(10 ** value for value in view)
                export_storm_workbook(destination, result, config)
            else:
                export_storm_figure(destination, result, (self.widget.idf_plot, self.widget.block_plot))
            settings.setValue(_DIRECTORY_KEY, str(destination.absolute().parent))
        except (OSError, ValueError, RuntimeError) as error:
            if not self._disposed and not sip.isdeleted(self.widget):
                QMessageBox.warning(self.widget, 'Exportar XLS', str(error))
        finally:
            self._busy = False
