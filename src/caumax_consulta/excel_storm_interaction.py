"""Optional, local Excel/VBA events for exported storm workbooks.

Only the explicitly selected interactive Excel export embeds these events.
Never change Office security settings. A macro-free workbook remains usable
through its two numeric selectors and live formulas on the same worksheet.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
import subprocess
from zipfile import BadZipFile, ZipFile


def excel_powershell():
    """Find desktop Excel on Windows without launching it."""
    if os.name != 'nt':
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r'Excel.Application\CLSID'):
            shell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / (
                'System32/WindowsPowerShell/v1.0/powershell.exe')
            return str(shell) if shell.is_file() else None
    except OSError:
        return None


_CHART_CLASS = r'''
Option Explicit
Public WithEvents Watched As Chart
Public TableKind As Long

Private Sub Watched_MouseUp(ByVal Button As Long, ByVal Shift As Long, _
                            ByVal X As Long, ByVal Y As Long)
    Dim element As Long, seriesIndex As Long, pointIndex As Long
    Dim plottedSeries As Series, values As Variant, minute As Variant
    If Button <> xlPrimaryButton Then Exit Sub
    If HydroBusy Then Exit Sub
    On Error GoTo Finished
    Watched.GetChartElement X, Y, element, seriesIndex, pointIndex
    If element <> xlSeries And element <> xlDataLabel Then Exit Sub
    If seriesIndex < 1 Or pointIndex < 1 Then Exit Sub
    Set plottedSeries = Watched.SeriesCollection(seriesIndex)
    values = plottedSeries.XValues
    If IsArray(values) Then
        minute = values(LBound(values) + pointIndex - 1)
    ElseIf pointIndex = 1 Then
        minute = values
    Else
        Exit Sub
    End If
    If IsError(minute) Then Exit Sub
    If Not IsNumeric(minute) Then Exit Sub
    HydroSelectTime TableKind, CDbl(minute), plottedSeries.Name
Finished:
End Sub
'''

_WORKBOOK_EVENTS = r'''
Option Explicit

Private Sub Workbook_Open()
    VincularGraficos
End Sub

Private Sub Workbook_Activate()
    VincularGraficos
End Sub

Private Sub Workbook_SheetSelectionChange(ByVal Sh As Object, ByVal Target As Range)
    If HydroBusy Then Exit Sub
    If Sh.Name <> ThisWorkbook.Worksheets(1).Name Then Exit Sub
    VincularGraficos
    HydroSelectCell Sh, Target.Cells(1, 1)
End Sub
'''


def _module_code(idf_count, storm_count):
    """Fixed bounds match the exported worksheet; selection never edits inputs."""
    if (type(idf_count) is not int or type(storm_count) is not int
            or not 1 <= idf_count <= 1500 or not 1 <= storm_count <= 1440):
        raise ValueError('No hay tablas válidas para vincular los gráficos de Excel.')
    return f'''
Option Explicit
Public HydroBusy As Boolean
Private HydroIdf As CHidroChartEvents
Private HydroStorm As CHidroChartEvents
Private Const FirstRow As Long = 36
Private Const LastIdf As Long = {35 + idf_count}
Private Const LastStorm As Long = {35 + storm_count}

Public Sub VincularGraficos()
    Dim ws As Worksheet
    On Error GoTo Finished
    Set ws = ThisWorkbook.Worksheets(1)
    If HydroIdf Is Nothing Then
        Set HydroIdf = New CHidroChartEvents
        HydroIdf.TableKind = 1
        Set HydroIdf.Watched = ws.ChartObjects("HidroCAUMAX_IDF").Chart
    End If
    If HydroStorm Is Nothing Then
        Set HydroStorm = New CHidroChartEvents
        HydroStorm.TableKind = 2
        Set HydroStorm.Watched = ws.ChartObjects("HidroCAUMAX_Pluviograma").Chart
    End If
Finished:
End Sub

Private Sub HydroHighlight(ByVal ws As Worksheet, ByVal kind As Long, _
                          ByVal row As Long, ByVal navigate As Boolean)
    If HydroBusy Then Exit Sub
    HydroBusy = True
    On Error GoTo Finished
    If kind = 1 Then
        If row < FirstRow Or row > LastIdf Then GoTo Finished
        ws.Range("B6").Value2 = row - FirstRow + 1
        ws.Calculate
        If navigate Then Application.Goto ws.Range(ws.Cells(row, 1), ws.Cells(row, 4)), True
    ElseIf kind = 2 Then
        If row < FirstRow Or row > LastStorm Then GoTo Finished
        ws.Range("O6").Value2 = row - FirstRow + 1
        ws.Calculate
        If navigate Then Application.Goto ws.Range(ws.Cells(row, 12), ws.Cells(row, 20)), True
    End If
Finished:
    HydroBusy = False
End Sub

Public Sub HydroSelectCell(ByVal ws As Worksheet, ByVal cell As Range)
    If cell.Row < FirstRow Then Exit Sub
    If cell.Column >= 1 And cell.Column <= 4 And cell.Row <= LastIdf Then
        HydroHighlight ws, 1, cell.Row, False
    ElseIf cell.Column >= 12 And cell.Column <= 20 And cell.Row <= LastStorm Then
        HydroHighlight ws, 2, cell.Row, False
    End If
End Sub

Public Sub HydroSelectTime(ByVal kind As Long, ByVal minute As Double, ByVal seriesName As String)
    Dim ws As Worksheet, row As Long, lastRow As Long, timeColumn As Long
    Dim best As Long, distance As Double, nearest As Double, value As Variant
    Set ws = ThisWorkbook.Worksheets(1)
    If kind = 1 Then
        lastRow = LastIdf
        timeColumn = 1
    ElseIf kind = 2 Then
        lastRow = LastStorm
        timeColumn = 14
        ' Po and Ci markers occur at the START; bars and curves at the END.
        If InStr(1, seriesName, "(Po)", vbTextCompare) > 0 Or _
           InStr(1, seriesName, "(Ci)", vbTextCompare) > 0 Then timeColumn = 13
    Else
        Exit Sub
    End If
    nearest = 1E+100
    For row = FirstRow To lastRow
        value = ws.Cells(row, timeColumn).Value2
        If Not IsError(value) Then
            If IsNumeric(value) And Not IsEmpty(value) Then
                distance = Abs(CDbl(value) - minute)
                If distance < nearest Then
                    nearest = distance
                    best = row
                End If
            End If
        End If
    Next row
    If best >= FirstRow Then HydroHighlight ws, kind, best, True
End Sub
'''


_CREATE_INTERACTIVE = r"""
$ErrorActionPreference = 'Stop'
$excel = $null
$book = $null
function Set-GeneratedCode($component, $file) {
    $code = $component.CodeModule
    # Freshly created modules may already include Option Explicit.
    if ($code.CountOfLines -gt 0) { $code.DeleteLines(1, $code.CountOfLines) }
    $code.AddFromString([IO.File]::ReadAllText($file, [Text.Encoding]::UTF8))
}
try {
    $excel = New-Object -ComObject Excel.Application
    $excel.DisplayAlerts = $false
    # Disable execution while constructing the document, not on the user's behalf.
    $excel.AutomationSecurity = 3
    $book = $excel.Workbooks.Open($env:HYDRO_XLS_SOURCE, 0, $false)
    if ($book.Worksheets.Count -ne 1) { throw 'Unexpected worksheet count' }
    $sheet = $book.Worksheets.Item(1)
    $charts = $sheet.ChartObjects()
    if ($charts.Count -ne 2) { throw 'Expected two charts' }
    $charts.Item(1).Name = 'HidroCAUMAX_IDF'
    $charts.Item(2).Name = 'HidroCAUMAX_Pluviograma'
    # Access is governed by Excel's existing Trust Center policy. Do not edit it.
    $project = $book.VBProject
    $class = $project.VBComponents.Add(2)
    $class.Name = 'CHidroChartEvents'
    Set-GeneratedCode $class $env:HYDRO_VBA_CLASS
    $module = $project.VBComponents.Add(1)
    $module.Name = 'HidroSeleccion'
    Set-GeneratedCode $module $env:HYDRO_VBA_MODULE
    $document = $project.VBComponents.Item($book.CodeName)
    Set-GeneratedCode $document $env:HYDRO_VBA_WORKBOOK
    $book.SaveAs($env:HYDRO_XLS_DEST, [int]$env:HYDRO_XLS_FORMAT)
    if (-not $book.HasVBProject) { throw 'Workbook has no VBA project' }
} finally {
    if ($null -ne $book) { $book.Close($false) }
    if ($null -ne $excel) { $excel.Quit() }
}
"""


def export_interactive_excel(source, destination, idf_count, storm_count):
    """Embed the local selection handlers in XLSM or legacy XLS using Excel.

    Access to the VBA object model must already be permitted. No security
    preference, registry setting, network connection or external macro is used.
    """
    source, destination = Path(source).absolute(), Path(destination).absolute()
    suffix = destination.suffix.lower()
    if suffix not in ('.xlsm', '.xls'):
        raise ValueError('El libro interactivo debe tener extensión XLSM o XLS.')
    powershell = excel_powershell()
    if powershell is None:
        raise ValueError('La selección por clic en Excel requiere Excel de escritorio en Windows. '
                         'Puedes exportar XLSX con el selector de intervalo.')
    sources = {}
    for key, name, content in (
            ('CLASS', 'chart_events.txt', _CHART_CLASS),
            ('MODULE', 'selection.txt', _module_code(idf_count, storm_count)),
            ('WORKBOOK', 'workbook_events.txt', _WORKBOOK_EVENTS)):
        file = source.parent / name
        file.write_text(content, encoding='utf-8')
        sources['HYDRO_VBA_' + key] = str(file)
    command = base64.b64encode(_CREATE_INTERACTIVE.encode('utf-16-le')).decode('ascii')
    env = dict(os.environ, **sources, HYDRO_XLS_SOURCE=str(source),
               HYDRO_XLS_DEST=str(destination), HYDRO_XLS_FORMAT='52' if suffix == '.xlsm' else '56')
    try:
        outcome = subprocess.run(
            [powershell, '-NoProfile', '-NonInteractive', '-EncodedCommand', command],
            env=env, capture_output=True, timeout=90,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise OSError('No se pudo generar el libro interactivo con Excel. Conserva la opción XLSX.') from error
    if outcome.returncode != 0 or not destination.is_file():
        raise OSError('Excel no pudo incorporar los eventos VBA según su configuración de seguridad. '
                      'No se ha cambiado esa configuración. Puedes exportar XLSX con los selectores.')
    if suffix == '.xlsm':
        try:
            with ZipFile(destination) as book:
                if 'xl/vbaProject.bin' not in book.namelist():
                    raise OSError('Excel no ha conservado el proyecto VBA en el archivo XLSM.')
        except BadZipFile as error:
            raise OSError('Excel no ha generado un XLSM válido.') from error
    else:
        with destination.open('rb') as binary:
            if binary.read(8) != bytes.fromhex('D0CF11E0A1B11AE1'):
                raise OSError('Excel no ha generado un archivo XLS válido.')
