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
    first_row: int = 0  # Zero-based data row, excluding the worksheet header.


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
    kind: str = 'scatter'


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
    if value is None or isinstance(value, str) or not math.isfinite(value):
        return None
    return str(float(value))


def _relationships(items):
    return (f'<Relationships xmlns="{_PACKAGE_REL}">' + ''.join(
        f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{target}"/>'
        for i, (kind, target) in enumerate(items, 1)) + '</Relationships>')


def _column_styles(column_decimals, column_count):
    """Return worksheet style attributes and a minimal, optional Excel style sheet."""
    styles = [''] * column_count
    if not column_decimals:
        return styles, None
    formats = {}
    for column, places in column_decimals.items():
        if type(column) is not int or not 0 <= column < column_count:
            raise ValueError('La columna de formato está fuera de la tabla.')
        if type(places) is not int or not 0 <= places <= 15:
            raise ValueError('Excel admite de 0 a 15 decimales en este formato.')
        index = formats.setdefault(places, len(formats) + 1)
        styles[column] = f' s="{index}"'
    # Custom number formats start at 164. Inline text uses just the alignment.
    numbers, cells = [], []
    for places, index in formats.items():
        code = '0.' + '0' * places if places else '0'
        numbers.append(f'<numFmt numFmtId="{163 + index}" formatCode="{code}"/>')
        cells.append(f'<xf numFmtId="{163 + index}" fontId="0" fillId="0" borderId="0" xfId="0" '
                     'applyNumberFormat="1" applyAlignment="1"><alignment horizontal="center"/></xf>')
    xml = (f'<styleSheet xmlns="{_SHEET}"><numFmts count="{len(numbers)}">{"".join(numbers)}</numFmts>'
           '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
           '<fills count="2"><fill><patternFill patternType="none"/></fill>'
           '<fill><patternFill patternType="gray125"/></fill></fills>'
           '<borders count="1"><border/></borders>'
           '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
           f'<cellXfs count="{len(cells) + 1}"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
           f'{"".join(cells)}</cellXfs>'
           '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    return styles, xml


def _worksheet(headers, rows, styles, *, with_map=False):
    head = ''.join(
        f'<c r="{_column(i)}1"{styles[i]} t="inlineStr"><is><t>{escape(title)}</t></is></c>'
        for i, title in enumerate(headers))
    body = []
    widths = [max(17, len(title) + 2) for title in headers]
    for row_index, row in enumerate(rows, 2):
        cells = []
        for i, value in enumerate(row):
            if isinstance(value, str):
                widths[i] = max(widths[i], len(value) + 2)
                cells.append(f'<c r="{_column(i)}{row_index}"{styles[i]} t="inlineStr">'
                             f'<is><t xml:space="preserve">{escape(value)}</t></is></c>')
            elif (number := _number(value)) is not None:
                cells.append(f'<c r="{_column(i)}{row_index}"{styles[i]}><v>{number}</v></c>')
        body.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    columns = ''.join(f'<col min="{i}" max="{i}" width="{min(52, width)}" customWidth="1"/>'
                      for i, width in enumerate(widths, 1))
    properties = '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>' if with_map else ''
    page = '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/>' if with_map else ''
    return (f'<worksheet xmlns="{_SHEET}" xmlns:r="{_REL}">'
            f'{properties}'
            '<sheetViews><sheetView workbookViewId="0">'
            '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            '</sheetView></sheetViews>'
            f'<cols>{columns}</cols><sheetData><row r="1">{head}</row>{"".join(body)}</sheetData>'
            f'{page}<drawing r:id="rId1"/></worksheet>')


def _rich_title(title):
    return (f'<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:r>'
            f'<a:t>{escape(title)}</a:t></a:r></a:p></c:rich></c:tx></c:title>')


def _numeric_reference(rows, index, size, first_row=0):
    col = _column(index)
    points = []
    for i, row in enumerate(rows[first_row:first_row + size]):
        number = _number(row[index])
        if number is not None:
            points.append(f'<c:pt idx="{i}"><c:v>{number}</c:v></c:pt>')
    return (f'<c:numRef><c:f>Datos!${col}${first_row + 2}:${col}${first_row + size + 1}</c:f>'
            f'<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="{size}"/>'
            f'{"".join(points)}</c:numCache></c:numRef>')


def _category_reference(rows, index, size, first_row):
    col = _column(index)
    points = ''.join(f'<c:pt idx="{i}"><c:v>{escape(str(row[index]))}</c:v></c:pt>'
                     for i, row in enumerate(rows[first_row:first_row + size]) if row[index] is not None)
    return (f'<c:strRef><c:f>Datos!${col}${first_row + 2}:${col}${first_row + size + 1}</c:f>'
            f'<c:strCache><c:ptCount val="{size}"/>{points}</c:strCache></c:strRef>')


def _series_xml(rows, series, index, bars=False):
    first = series.first_row
    if not 0 <= first < len(rows):
        raise ValueError('La fila inicial de la serie queda fuera de los datos.')
    # Trim trailing empty cells in optional series while retaining interior gaps.
    size = next((i - first for i in range(len(rows), first, -1) if
                 rows[i - 1][series.x_column] is not None or rows[i - 1][series.y_column] is not None), 1)
    start = (f'<c:ser><c:idx val="{index}"/><c:order val="{index}"/>'
             f'<c:tx><c:v>{escape(series.name)}</c:v></c:tx>')
    values = _numeric_reference(rows, series.y_column, size, first)
    if bars:
        return (start + f'<c:spPr><a:solidFill><a:srgbClr val="{series.color}"/></a:solidFill></c:spPr>'
                f'<c:cat>{_category_reference(rows, series.x_column, size, first)}</c:cat>'
                f'<c:val>{values}</c:val></c:ser>')
    line = (f'<a:solidFill><a:srgbClr val="{series.color}"/></a:solidFill>'
            if series.width else '<a:noFill/>')
    if series.marker:
        marker = (f'<c:marker><c:symbol val="circle"/><c:size val="7"/>'
                  f'<c:spPr><a:solidFill><a:srgbClr val="{series.marker}"/></a:solidFill>'
                  f'<a:ln w="19050"><a:solidFill><a:srgbClr val="{series.color}"/></a:solidFill>'
                  '</a:ln></c:spPr></c:marker>')
    else:
        marker = '<c:marker><c:symbol val="none"/></c:marker>'
    return (start + f'<c:spPr><a:ln w="{12700 * series.width}">{line}</a:ln></c:spPr>{marker}'
            f'<c:xVal>{_numeric_reference(rows, series.x_column, size, first)}</c:xVal>'
            f'<c:yVal>{values}</c:yVal>'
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
    if chart.kind not in ('scatter', 'bar'):
        raise ValueError('Tipo de gráfico de Excel no admitido.')
    bars = chart.kind == 'bar'
    series = ''.join(_series_xml(rows, item, i, bars) for i, item in enumerate(chart.series))
    axes = '<c:axId val="1"/><c:axId val="2"/>'
    if bars:
        plot = ('<c:barChart><c:barDir val="col"/><c:grouping val="clustered"/>'
                f'<c:varyColors val="0"/>{series}<c:gapWidth val="25"/>{axes}</c:barChart>')
        horizontal = ('<c:catAx><c:axId val="1"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
                      f'<c:axPos val="b"/>{_rich_title(chart.x_title)}<c:tickLblPos val="low"/>'
                      '<c:crossAx val="2"/><c:crosses val="autoZero"/><c:lblAlgn val="ctr"/></c:catAx>')
    else:
        plot = ('<c:scatterChart><c:scatterStyle val="lineMarker"/><c:varyColors val="0"/>'
                f'{series}{axes}</c:scatterChart>')
        horizontal = _axis(1, 2, 'b', chart.x_title, chart.x_log, chart.x_range)
    return (f'<c:chartSpace xmlns:c="{_CHART}" xmlns:a="{_DRAW}"><c:chart>'
            f'{_rich_title(chart.title)}<c:plotArea><c:layout/>{plot}{horizontal}'
            f'{_axis(2, 1, "l", chart.y_title, chart.y_log, chart.y_range)}</c:plotArea>'
            '<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart></c:chartSpace>')


def _picture(column, row, image_id, width, height):
    # One-cell anchors preserve the aspect ratio when the table is resized.
    # Nine standard worksheet columns span about 576 pixels at 96 dpi.
    scale = min(1., 576 / width, 432 / height)
    cx, cy = (round(pixels * scale * 9525) for pixels in (width, height))
    return ('<xdr:oneCellAnchor>'
            f'<xdr:from><xdr:col>{column}</xdr:col><xdr:colOff>0</xdr:colOff>'
            f'<xdr:row>{row}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
            f'<xdr:ext cx="{cx}" cy="{cy}"/><xdr:pic><xdr:nvPicPr>'
            f'<xdr:cNvPr id="{image_id}" name="Mapa de la cuenca"/>'
            '<xdr:cNvPicPr><a:picLocks noChangeAspect="1"/></xdr:cNvPicPr></xdr:nvPicPr>'
            f'<xdr:blipFill><a:blip r:embed="rId{image_id}"/>'
            '<a:stretch><a:fillRect/></a:stretch></xdr:blipFill>'
            '<xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr>'
            '</xdr:pic><xdr:clientData/></xdr:oneCellAnchor>')


def _drawing(chart_column, charts, image=None):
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
    if image is not None:
        frames.append(_picture(chart_column, 19 if charts else 0, len(charts) + 1, image[1], image[2]))
    return (f'<xdr:wsDr xmlns:xdr="{_SHEET_DRAW}" xmlns:a="{_DRAW}" xmlns:c="{_CHART}" xmlns:r="{_REL}">'
            f'{"".join(frames)}</xdr:wsDr>')


def write_xlsx(path, headers, rows, charts, *, image=None, column_decimals=None):
    """Write editable charts and an optional (PNG bytes, width px, height px) map.

    column_decimals maps zero-based column indices to displayed decimal places.
    """
    if not rows or len(rows) > 1048575:
        raise ValueError('Excel admite de 1 a 1048575 filas de datos por hoja.')
    png_type = ''
    if image is not None:
        png, width, height = image
        if not png.startswith(b'\x89PNG\r\n\x1a\n') or width <= 0 or height <= 0:
            raise ValueError('La imagen PNG del mapa no es válida.')
        png_type = '<Default Extension="png" ContentType="image/png"/>'
    content_types = {
        '/xl/workbook.xml': 'spreadsheetml.sheet.main',
        '/xl/worksheets/sheet1.xml': 'spreadsheetml.worksheet',
        '/xl/drawings/drawing1.xml': 'drawing',
        **{f'/xl/charts/chart{i}.xml': 'drawingml.chart' for i in range(1, len(charts) + 1)},
    }
    styles, style_sheet = _column_styles(column_decimals, len(headers))
    workbook_links = [('worksheet', 'worksheets/sheet1.xml')]
    if style_sheet:
        content_types['/xl/styles.xml'] = 'spreadsheetml.styles'
        workbook_links.append(('styles', 'styles.xml'))
    types = ''.join(f'<Override PartName="{part}" ContentType="application/vnd.openxmlformats-officedocument.{kind}+xml"/>'
                    for part, kind in content_types.items())
    with ZipFile(path, 'w', compression=ZIP_DEFLATED) as book:
        book.writestr('[Content_Types].xml',
                      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      '<Default Extension="xml" ContentType="application/xml"/>' + png_type + types + '</Types>')
        book.writestr('_rels/.rels', _relationships((('officeDocument', 'xl/workbook.xml'),)))
        book.writestr('xl/workbook.xml', f'<workbook xmlns="{_SHEET}" xmlns:r="{_REL}">'
                      '<bookViews><workbookView/></bookViews><sheets>'
                      '<sheet name="Datos" sheetId="1" r:id="rId1"/></sheets></workbook>')
        book.writestr('xl/_rels/workbook.xml.rels', _relationships(workbook_links))
        if style_sheet:
            book.writestr('xl/styles.xml', style_sheet)
        book.writestr('xl/worksheets/sheet1.xml', _worksheet(headers, rows, styles, with_map=image is not None))
        book.writestr('xl/worksheets/_rels/sheet1.xml.rels', _relationships((('drawing', '../drawings/drawing1.xml'),)))
        book.writestr('xl/drawings/drawing1.xml', _drawing(len(headers) + 1, charts, image))
        links = [('chart', f'../charts/chart{i}.xml') for i in range(1, len(charts) + 1)]
        if image is not None:
            book.writestr('xl/media/image1.png', png)
            links.append(('image', '../media/image1.png'))
        book.writestr('xl/drawings/_rels/drawing1.xml.rels', _relationships(links))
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


def export_workbook(destination, headers, rows, charts, *, image=None, column_decimals=None):
    """Atomically publish a complete file and leave an existing export on errors."""
    destination = Path(destination).absolute()
    is_xls = destination.suffix.lower() == '.xls'
    if is_xls and len(rows) > XLS_ROW_LIMIT:
        raise ValueError('El gráfico supera el límite de filas de XLS. Guárdalo en formato XLSX.')
    with TemporaryDirectory(prefix='.hidrocaumax-excel-', dir=destination.parent) as folder:
        source = Path(folder) / 'grafico.xlsx'
        write_xlsx(source, headers, rows, charts, image=image, column_decimals=column_decimals)
        completed = source
        if is_xls:
            completed = source.with_suffix('.xls')
            _convert_xls(source, completed)
            with completed.open('rb') as binary:
                if binary.read(8) != bytes.fromhex('D0CF11E0A1B11AE1'):
                    raise OSError('La conversión no generó un archivo XLS válido.')
        os.replace(completed, destination)
