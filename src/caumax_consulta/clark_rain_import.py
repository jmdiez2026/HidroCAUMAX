"""Read a two-column rainfall XLS without modifying the current Clark episode."""
from datetime import datetime, timedelta
import math
from pathlib import Path

from .clark_engine import MAX_STEPS


def _instant(cell, row, xlrd, datemode):
    stamp = None
    if cell.ctype == xlrd.XL_CELL_DATE:
        # Reject time-only cells and Excel's fictitious 29 February 1900.
        if cell.value >= 1 and not (datemode == 0 and 60 <= cell.value < 61):
            try:
                # xlrd rounds the fraction of a day to milliseconds. Resolve only
                # the calendar part with it and keep the interval at µs precision.
                days = int(cell.value)
                midnight = xlrd.xldate_as_datetime(days, datemode)
                stamp = midnight + timedelta(days=cell.value - days)
            except (ValueError, OverflowError):
                pass
    elif cell.ctype == xlrd.XL_CELL_TEXT:
        value = cell.value.strip().replace('T', ' ')
        for fmt in ('%d/%m/%Y %H:%M', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M:%S.%f',
                    '%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M:%S.%f'):
            try:
                stamp = datetime.strptime(value.replace(',', '.'), fmt)
                break
            except ValueError:
                continue
    if stamp is None or stamp.year < 1900:
        raise ValueError(f'Fila {row}. Indique una fecha y hora válidas (dd/mm/aaaa hh:mm).')
    return stamp


def _depth(cell, row, xlrd):
    if cell.ctype in (xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_TEXT):
        value = cell.value
        if isinstance(value, str):
            value = value.strip().replace(',', '.')
        try:
            depth = float(value)
        except ValueError:
            pass
        else:
            if math.isfinite(depth) and depth >= 0:
                return depth
    raise ValueError(f'Fila {row}. Indique una precipitación finita y no negativa en mm. Escriba 0 si no llovió.')


def read_rain_xls(path):
    """Return local start datetime, cumulative end times in seconds and unrounded depths."""
    try:
        import xlrd
    except ImportError as error:
        raise ValueError('Para leer pluviogramas XLS se necesita xlrd en el Python de QGIS.') from error
    path = Path(path)
    if path.suffix.lower() != '.xls':
        raise ValueError('Seleccione un libro de Excel 97–2003 (.xls).')
    try:
        book = xlrd.open_workbook(str(path), on_demand=True)
    except (OSError, ValueError, xlrd.XLRDError) as error:
        raise ValueError(f'No se pudo leer el libro XLS «{path.name}».') from error
    with book:
        if book.nsheets != 1:
            raise ValueError('Seleccione el XLS de una sola hoja creado con «Guardar pluviograma».')
        sheet = book.sheet_by_index(0)
        if (sheet.ncols != 2 or sheet.nrows < 3 or
                [str(v).strip().casefold() for v in sheet.row_values(0)] != ['fecha y hora', 'precipitación (mm)']):
            raise ValueError('Se requieren «Fecha y hora» y «Precipitación (mm)», una fila de inicio y al menos un intervalo.')
        if sheet.nrows - 2 > MAX_STEPS:
            raise ValueError(f'El pluviograma supera los {MAX_STEPS} intervalos admitidos.')
        if sheet.cell_value(1, 1) != '':
            raise ValueError('Fila 2. La precipitación de la fila de inicio debe quedar vacía.')
        start = _instant(sheet.cell(1, 0), 2, xlrd, book.datemode)
        if start.second or start.microsecond:
            raise ValueError('Fila 2. La hora de inicio debe corresponder a un minuto exacto.')
        ends, depths = [], []
        previous = 0.
        for i in range(2, sheet.nrows):
            current = _instant(sheet.cell(i, 0), i + 1, xlrd, book.datemode)
            elapsed = (current - start).total_seconds()
            # A double Excel serial near present dates has a resolution of ~0.6 µs.
            if elapsed - previous < 1. - 1e-6:
                raise ValueError(f'Fila {i+1}. Las fechas deben crecer al menos un segundo por intervalo.')
            ends.append(elapsed)
            depths.append(_depth(sheet.cell(i, 1), i + 1, xlrd))
            previous = elapsed
        return start, tuple(ends), depths
