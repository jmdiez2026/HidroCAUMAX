"""Editable Excel charts that reference worksheet cells."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from html import escape
import math
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_PACKAGE_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
_SHEET = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_DRAW = 'http://schemas.openxmlformats.org/drawingml/2006/main'
_CHART = 'http://schemas.openxmlformats.org/drawingml/2006/chart'
_SHEET_DRAW = 'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'
XLS_ROW_LIMIT = 65535


@dataclass(frozen=True)
class Series:
    name: str
    x_column: int
    y_column: int
    color: str = '1482B4'
    width: int = 2
    marker: str | None = None


@dataclass(frozen=True)
class Chart:
    title: str
    x_title: str
    y_title: str
    series: tuple
    x_log: bool = False
    y_log: bool = False
    x_range: tuple | None = None
    y_range: tuple | None = None


def _column(index):
    """Return a zero-based Excel column reference, including AA and beyond."""
    if type(index) is not int or not 0 <= index < 16384:
        raise ValueError('Columna de Excel fuera de rango.')
    letters = []
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters.append(chr(ord('A') + remainder))
    return ''.join(reversed(letters))


def _number(value):
    return str(float(value)) if value is not None and math.isfinite(value) else None


def _relationships(items):
    return (f'<Relationships xmlns="{_PACKAGE_REL}">' + ''.join(
        f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{target}"/>'
        for i, (kind, target) in enumerate(items, 1)) + '</Relationships>')


def _worksheet(headers, rows):
    head = ''.join(
        f'<c r="{_column(i)}1" t="inlineStr"><is><t>{escape(title)}</t></is></c>'
        for i, title in enumerate(headers))
    body = []
    for row_index, row in enumerate(rows, 2):
        cells = ''.join(f'<c r="{_column(i)}{row_index}"><v>{number}</v></c>'
                        for i, value in enumerate(row)
                        if (number := _number(value)) is not None)
        body.append(f'<row r="{row_index}">{cells}</row>')
    columns = ''.join(f'<col min="{i}" max="{i}" width="{min(52, max(17, len(title) + 2))}" customWidth="1"/>'
                      for i, title in enumerate(headers, 1))
    return (f'<worksheet xmlns="{_SHEET}" xmlns:r="{_REL}">'
            '<sheetViews><sheetView workbookViewId="0">'
            '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            '</sheetView></sheetViews>'
            f'<cols>{columns}</cols><sheetData><row r="1">{head}</row>{"".join(body)}</sheetData>'
            '<drawing r:id="rId1"/></worksheet>')


def _rich_title(title):
    return (f'<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:r>'
            f'<a:t>{escape(title)}</a:t></a:r></a:p></c:rich></c:tx></c:title>')


def _numeric_reference(rows, index, size):
    col = _column(index)
    points = []
    for i, row in enumerate(rows[:size]):
        number = _number(row[index])
        if number is not None:
            points.append(f'<c:pt idx="{i}"><c:v>{number}</c:v></c:pt>')
    return (f'<c:numRef><c:f>Datos!${col}$2:${col}${size + 1}</c:f>'
            f'<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="{size}"/>'
            f'{"".join(points)}</c:numCache></c:numRef>')


def _series_xml(rows, series, index):
    # Trim trailing empty cells in optional series while retaining interior gaps.
    size = next((i for i in range(len(rows), 0, -1) if
                 rows[i - 1][series.x_column] is not None or rows[i - 1][series.y_column] is not None), 1)
    line = (f'<a:solidFill><a:srgbClr val="{series.color}"/></a:solidFill>'
            if series.width else '<a:noFill/>')
    if series.marker:
        marker = (f'<c:marker><c:symbol val="circle"/><c:size val="7"/>'
                  f'<c:spPr><a:solidFill><a:srgbClr val="{series.marker}"/></a:solidFill>'
                  f'<a:ln w="19050"><a:solidFill><a:srgbClr val="{series.color}"/></a:solidFill>'
                  '</a:ln></c:spPr></c:marker>')
    else:
        marker = '<c:marker><c:symbol val="none"/></c:marker>'
    return (f'<c:ser><c:idx val="{index}"/><c:order val="{index}"/>'
            f'<c:tx><c:v>{escape(series.name)}</c:v></c:tx>'
            f'<c:spPr><a:ln w="{12700 * series.width}">{line}</a:ln></c:spPr>{marker}'
            f'<c:xVal>{_numeric_reference(rows, series.x_column, size)}</c:xVal>'
            f'<c:yVal>{_numeric_reference(rows, series.y_column, size)}</c:yVal>'
            '<c:smooth val="0"/></c:ser>')


def _axis(axis_id, other_id, position, title, log, limits):
    log_base = '<c:logBase val="10"/>' if log else ''
    bounds = (f'<c:max val="{limits[1]}"/><c:min val="{limits[0]}"/>' if limits else '')
    return (f'<c:valAx><c:axId val="{axis_id}"/><c:scaling>{log_base}'
            f'<c:orientation val="minMax"/>{bounds}</c:scaling>'
            f'<c:axPos val="{position}"/><c:majorGridlines/>{_rich_title(title)}'
            '<c:numFmt formatCode="General" sourceLinked="0"/>'
            f'<c:crossAx val="{other_id}"/><c:crosses val="min"/></c:valAx>')


def _chart_xml(rows, chart):
    series = ''.join(_series_xml(rows, item, i) for i, item in enumerate(chart.series))
    return (f'<c:chartSpace xmlns:c="{_CHART}" xmlns:a="{_DRAW}"><c:chart>'
            f'{_rich_title(chart.title)}<c:plotArea><c:layout/><c:scatterChart>'
            f'<c:scatterStyle val="lineMarker"/><c:varyColors val="0"/>{series}'
            '<c:axId val="1"/><c:axId val="2"/></c:scatterChart>'
            f'{_axis(1, 2, "b", chart.x_title, chart.x_log, chart.x_range)}'
            f'{_axis(2, 1, "l", chart.y_title, chart.y_log, chart.y_range)}</c:plotArea>'
            '<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart></c:chartSpace>')


def _drawing(chart_column, charts):
    frames = []
    for i in range(1, len(charts) + 1):
        left = chart_column + (i - 1) * 10
        frames.append(
            '<xdr:twoCellAnchor>'
            f'<xdr:from><xdr:col>{left}</xdr:col><xdr:colOff>0</xdr:colOff>'
            '<xdr:row>0</xdr:row><xdr:rowOff>38100</xdr:rowOff></xdr:from>'
            f'<xdr:to><xdr:col>{left + 9}</xdr:col><xdr:colOff>0</xdr:colOff>'
            '<xdr:row>18</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
            f'<xdr:graphicFrame><xdr:nvGraphicFramePr><xdr:cNvPr id="{i}" name="Gráfico {i}"/>'
            '<xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            f'</xdr:xfrm><a:graphic><a:graphicData uri="{_CHART}"><c:chart r:id="rId{i}"/>'
            '</a:graphicData></a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor>')
    return (f'<xdr:wsDr xmlns:xdr="{_SHEET_DRAW}" xmlns:a="{_DRAW}" xmlns:c="{_CHART}" xmlns:r="{_REL}">'
            f'{"".join(frames)}</xdr:wsDr>')


def write_xlsx(path, headers, rows, charts):
    """Write a workbook using native scatter charts, with no Excel dependency."""
    if not rows or len(rows) > 1048575:
        raise ValueError('Excel admite de 1 a 1048575 filas de datos por hoja.')
    content_types = {
        '/xl/workbook.xml': 'spreadsheetml.sheet.main',
        '/xl/worksheets/sheet1.xml': 'spreadsheetml.worksheet',
        '/xl/drawings/drawing1.xml': 'drawing',
        **{f'/xl/charts/chart{i}.xml': 'drawingml.chart' for i in range(1, len(charts) + 1)},
    }
    types = ''.join(f'<Override PartName="{part}" ContentType="application/vnd.openxmlformats-officedocument.{kind}+xml"/>'
                    for part, kind in content_types.items())
    with ZipFile(path, 'w', compression=ZIP_DEFLATED) as book:
        book.writestr('[Content_Types].xml',
                      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      '<Default Extension="xml" ContentType="application/xml"/>' + types + '</Types>')
        book.writestr('_rels/.rels', _relationships((('officeDocument', 'xl/workbook.xml'),)))
        book.writestr('xl/workbook.xml', f'<workbook xmlns="{_SHEET}" xmlns:r="{_REL}">'
                      '<bookViews><workbookView/></bookViews><sheets>'
                      '<sheet name="Datos" sheetId="1" r:id="rId1"/></sheets></workbook>')
        book.writestr('xl/_rels/workbook.xml.rels', _relationships((('worksheet', 'worksheets/sheet1.xml'),)))
        book.writestr('xl/worksheets/sheet1.xml', _worksheet(headers, rows))
        book.writestr('xl/worksheets/_rels/sheet1.xml.rels', _relationships((('drawing', '../drawings/drawing1.xml'),)))
        book.writestr('xl/drawings/drawing1.xml', _drawing(len(headers) + 1, charts))
        book.writestr('xl/drawings/_rels/drawing1.xml.rels', _relationships(
            [('chart', f'../charts/chart{i}.xml') for i in range(1, len(charts) + 1)]))
        for i, chart in enumerate(charts, 1):
            book.writestr(f'xl/charts/chart{i}.xml', _chart_xml(rows, chart))


def _converter():
    libreoffice = shutil.which('soffice') or shutil.which('soffice.exe')
    if not libreoffice and os.name == 'nt':
        program_files = Path(os.environ.get('ProgramFiles', r'C:\Program Files'))
        installed = program_files / 'LibreOffice/program/soffice.exe'
        if installed.is_file():
            libreoffice = str(installed)
    if libreoffice:
        return 'libreoffice', libreoffice
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r'Excel.Application\CLSID'):
                powershell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / (
                    'System32/WindowsPowerShell/v1.0/powershell.exe')
                if powershell.is_file():
                    return 'excel', str(powershell)
        except OSError:
            pass
    return None


def can_export_xls(rows):
    return len(rows) <= XLS_ROW_LIMIT and _converter() is not None


# Only the two internally generated paths come from the process environment.
_EXCEL_SAVE_AS = r"""
$ErrorActionPreference = 'Stop'
$excel = $null
$book = $null
try {
    $excel = New-Object -ComObject Excel.Application
    $excel.DisplayAlerts = $false
    $excel.AutomationSecurity = 3
    $book = $excel.Workbooks.Open($env:HIDROCAUMAX_XLS_INPUT, 0, $true)
    $book.SaveAs($env:HIDROCAUMAX_XLS_OUTPUT, 56)
} finally {
    if ($null -ne $book) { $book.Close($false) }
    if ($null -ne $excel) { $excel.Quit() }
}
"""


def _convert_xls(source, destination):
    converter = _converter()
    if converter is None:
        raise ValueError('Para guardar en XLS 97-2003 se necesita Excel o LibreOffice. El formato XLSX está disponible.')
    name, exe = converter
    kwargs = {}
    if os.name == 'nt':
        kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
    if name == 'excel':
        command = base64.b64encode(_EXCEL_SAVE_AS.encode('utf-16-le')).decode('ascii')
        args = [exe, '-NoProfile', '-NonInteractive', '-EncodedCommand', command]
        kwargs['env'] = dict(os.environ, HIDROCAUMAX_XLS_INPUT=str(source),
                             HIDROCAUMAX_XLS_OUTPUT=str(destination))
    else:
        profile = (source.parent / 'perfil-libreoffice').as_uri()
        args = [exe, f'-env:UserInstallation={profile}', '--headless', '--convert-to',
                'xls:MS Excel 97', '--outdir', str(destination.parent), str(source)]
    outcome = subprocess.run(args, capture_output=True, timeout=90, **kwargs)
    if outcome.returncode != 0 or not destination.is_file():
        raise OSError('No se pudo convertir el libro a XLS 97-2003. Puedes guardarlo en formato XLSX.')


def export_workbook(destination, headers, rows, charts):
    """Atomically publish a complete file and leave an existing export on errors."""
    destination = Path(destination).absolute()
    is_xls = destination.suffix.lower() == '.xls'
    if is_xls and len(rows) > XLS_ROW_LIMIT:
        raise ValueError('El gráfico supera el límite de filas de XLS. Guárdalo en formato XLSX.')
    with TemporaryDirectory(prefix='.hidrocaumax-excel-', dir=destination.parent) as folder:
        source = Path(folder) / 'grafico.xlsx'
        write_xlsx(source, headers, rows, charts)
        completed = source
        if is_xls:
            completed = source.with_suffix('.xls')
            _convert_xls(source, completed)
            with completed.open('rb') as binary:
                if binary.read(8) != bytes.fromhex('D0CF11E0A1B11AE1'):
                    raise OSError('La conversión no generó un archivo XLS válido.')
        os.replace(completed, destination)
