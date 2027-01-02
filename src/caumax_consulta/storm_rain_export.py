"""Share relative SCS rainfall with ModClark without assigning it a date."""

import csv
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .storm_blocks_state import USER_RAINFALL_MAX_DURATION_MINUTES, USER_RAINFALL_MAX_INTERVALS


_HEADERS = ('Tiempo transcurrido (min)', 'Precipitación (mm)')
CSV_FILTER = 'Pluviograma SCS (*.csv)'


def _number(value):
    if isinstance(value, bool):
        raise ValueError
    return float(value.replace(',', '.') if isinstance(value, str) else value)


def _validated_rows(rows):
    validated = []
    previous_seconds = 0.
    for row_number, row in enumerate(rows, 2):
        if len(validated) == USER_RAINFALL_MAX_INTERVALS:
            raise ValueError(f'El pluviograma supera los {USER_RAINFALL_MAX_INTERVALS} intervalos admitidos.')
        try:
            minutes, depth = map(_number, row)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f'Fila {row_number}. Indique el tiempo transcurrido y la precipitación.') from error
        seconds = minutes * 60
        hours = (seconds - previous_seconds) / 3600.
        if not math.isfinite(hours) or hours <= 0:
            raise ValueError(f'Fila {row_number}. Los tiempos deben ser crecientes.')
        if minutes > USER_RAINFALL_MAX_DURATION_MINUTES:
            raise ValueError('La duración total del pluviograma supera el calendario de ModClark.')
        if not math.isfinite(depth) or depth < 0:
            raise ValueError(f'Fila {row_number}. Indique una precipitación finita y no negativa.')
        if not math.isfinite(depth / hours):
            raise ValueError(f'Fila {row_number}. La intensidad excede el rango numérico del cálculo.')
        validated.append((minutes, depth))
        previous_seconds = seconds
    if not validated:
        raise ValueError('El pluviograma debe contener al menos un intervalo.')
    try:
        math.fsum(depth for _, depth in validated)
    except OverflowError as error:
        raise ValueError('La precipitación acumulada del pluviograma no es finita.') from error
    return validated


def _write_rows(destination, rows):
    destination = Path(destination).absolute()
    with TemporaryDirectory(prefix='.hidrocaumax-', dir=destination.parent) as folder:
        temporary = Path(folder) / destination.name
        with temporary.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream, delimiter=';')
            writer.writerow(_HEADERS)
            for minutes, depth in rows:
                writer.writerow((repr(minutes).replace('.', ','), repr(depth).replace('.', ',')))
        os.replace(temporary, destination)
    return destination


def export_storm_pluviogram(destination, end_minutes, depths_mm):
    """Write unrounded ends and incremental depths into a two-column CSV."""
    if len(end_minutes) != len(depths_mm):
        raise ValueError('Cada intervalo debe tener un valor de precipitación.')
    return _write_rows(destination, _validated_rows(zip(end_minutes, depths_mm)))


def read_storm_pluviogram(path):
    """Return elapsed seconds and incremental depths for the ModClark schedule."""
    try:
        with Path(path).open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.reader(stream, delimiter=';', strict=True)
            if tuple(next(reader, ())) != _HEADERS:
                raise ValueError('Seleccione un CSV creado con «Guardar pluviograma» en Escorrentía SCS.')
            rows = _validated_rows(reader)
    except (UnicodeError, csv.Error) as error:
        raise ValueError('No se pudo leer el CSV del pluviograma.') from error
    return tuple(minutes * 60 for minutes, _ in rows), tuple(depth for _, depth in rows)


def save_for_modclark(parent, end_minutes, depths_mm):
    """Choose and write a ModClark rainfall file. Return its path when saved."""
    from qgis.PyQt import sip
    from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox

    from .storage_layout import results_directory

    title = 'Guardar pluviograma'
    try:
        folder = results_directory('Hidrogramas', create=True)
    except (ValueError, OSError):
        folder = Path.home()
    filename, _ = QFileDialog.getSaveFileName(
        parent, title, str(folder / 'Pluviograma_SCS.csv'), CSV_FILTER,
        options=QFileDialog.DontConfirmOverwrite)
    if not filename or sip.isdeleted(parent):
        return None
    destination = Path(filename)
    if destination.suffix.lower() != '.csv':
        destination = destination.with_name(destination.name + '.csv')
    if destination.exists() and QMessageBox.question(
            parent, title, f'El archivo «{destination.name}» ya existe. ¿Desea reemplazarlo?',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
        return None
    try:
        return export_storm_pluviogram(destination, end_minutes, depths_mm)
    except (ValueError, OSError) as error:
        if not sip.isdeleted(parent):
            QMessageBox.warning(parent, title, str(error))
        return None
