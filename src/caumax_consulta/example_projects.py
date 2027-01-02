"""Catalog of the example archives shipped with the QGIS plugin."""

from pathlib import Path
from zipfile import BadZipFile, ZipFile

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QFileDialog

from .native_decimal import format_decimal
from .portable_project_picker import ProjectExample, choose_portable_project
from .project_files import _manifest


_PLUGIN = Path(__file__).resolve().parent
_BASINS = (
    ('basturs', 'BarrancBasturs.hidrocuenca', 'Basturs (Lérida)', 3.05, 31.26, 0.99),
    ('berrocal', 'ArroyoBerrocal.hidrocuenca', 'Arroyo Berrocal (Valladolid)', 11.92, 6.36, 3.57),
    ('villalobon', 'ArroyoVillalobon.hidrocuenca', 'Arroyo Villalobón (Palencia)', 41.87, 6.20, 6.04),
)
_FILES = {key: _PLUGIN / 'data' / 'example_projects' / filename
          for key, filename, *_ in _BASINS}
_METRICS = (
    ('Área de cuenca', 'area_km2', '.2f', 'km²'),
    ('Pendiente media D8', 'slope_d8_pct', '.2f', '%'),
    ('Longitud para Tc', 'tc_path_length_km', '.3f', 'km'),
    ('Pendiente para Tc', 'tc_path_slope', '.4f', 'm/m'),
    ('Tiempo de concentración', 'tc_h', '.2f', 'h'),
    ('Tc del tramo L10–85', 'tc_10_85_h', '.2f', 'h'),
)


def example_path(key):
    return _FILES[key]


def is_included_example(path):
    return bool(path) and Path(path).resolve() in _FILES.values()


def _saved_values(path):
    try:
        with ZipFile(path) as archive:
            values = _manifest(archive)['session']['analysis']['values']
        width, height = (format_decimal(cell) for cell in values['cell_resolution'])
        rows = tuple((label, f'{format_decimal(values[key], digits)} {unit}')
                     for label, key, digits, unit in _METRICS)
    except (OSError, BadZipFile, KeyError, TypeError, ValueError):
        return (('Datos guardados', 'No disponibles'),)
    return (('MDT', f'{width} × {height} m'), *rows)


def included_examples():
    return tuple(
        ProjectExample(key, name, area, slope, tc,
                       icon=QIcon(str(_PLUGIN / 'assets' / 'example_basins' / f'{key}.svg')),
                       reference_values=_saved_values(example_path(key)))
        for key, _, name, area, slope, tc in _BASINS
    )


def choose_project_file(parent, directory, file_filter, *, title='Abrir proyecto HidroCAUMAX'):
    choice = choose_portable_project(parent, included_examples())
    if choice is None:
        return ''
    action, key = choice
    if action == 'sample':
        return str(example_path(key))
    path, _ = QFileDialog.getOpenFileName(parent, title, str(directory), file_filter)
    return path
