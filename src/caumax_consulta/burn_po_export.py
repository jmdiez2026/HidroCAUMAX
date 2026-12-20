"""Publish the original comparison rasters and the zonal P₀ summary."""
from contextlib import contextmanager
import csv
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile


@contextmanager
def _output(path, overwrite, **options):
    """Keep the previous file intact until writing and closing have succeeded."""
    if not overwrite and (path.exists() or path.is_symlink()):
        raise FileExistsError(f'El archivo ya existe: {path}')
    stream = NamedTemporaryFile(dir=path.parent, prefix='.hc-po-', delete=False, **options)
    temporary = Path(stream.name)
    try:
        with stream:
            yield stream
        if overwrite:
            os.replace(temporary, path)
        else:
            # Do not overwrite a file that appeared after the save dialog.
            publish = os.rename if os.name == 'nt' else os.link
            publish(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def save_tif(source, destination, *, overwrite=False):
    """Keep the native grid, floating point values, CRS, NoData and metadata."""
    source, destination = Path(source), Path(destination)
    if destination.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('Elige un nombre terminado en .tif o .tiff.')
    if destination.exists() and destination.samefile(source):
        raise ValueError('Elige una ubicación distinta del ráster de cálculo.')
    with source.open('rb') as src, _output(destination, overwrite, mode='wb') as out:
        shutil.copyfileobj(src, out, length=1024 * 1024)
        if not out.tell() or out.tell() != os.fstat(src.fileno()).st_size:
            raise OSError('No se pudo copiar el GeoTIFF completo.')


_COLUMNS = (
    ('area_ha', 'Superficie (ha)'), ('valid_ha', 'Superficie común válida (ha)'),
    ('coverage_pct', 'Cobertura común (%)'), ('initial_mm', 'P₀ inicial (mm)'),
    ('supervised_mm', 'P₀ supervisado (mm)'), ('difference_mm', 'Supervisado − inicial (mm)'),
    ('loss_ha', 'Descenso (ha)'), ('loss_pct', 'Descenso (%)'),
    ('stable_ha', 'Estable (ha)'), ('stable_pct', 'Estable (%)'),
    ('gain_ha', 'Aumento (ha)'), ('gain_pct', 'Aumento (%)'),
)


def _number(value):
    return '' if value is None else f'{value:.12g}'.replace('.', ',')


def save_csv(destination, zones, tolerance_mm, method, dates, *, overwrite=False):
    """Export all zones with the current threshold, using Spanish Excel conventions."""
    destination = Path(destination)
    if destination.suffix.lower() != '.csv':
        raise ValueError('Elige un nombre terminado en .csv.')
    before, after = dates
    with _output(destination, overwrite, mode='w', encoding='utf-8-sig', newline='') as out:
        writer = csv.writer(out, delimiter=';')
        writer.writerow(['Zona', 'Grupos hidrológicos', 'Fecha anterior', 'Fecha posterior',
                         'Tolerancia ± (mm)', *(label for _, label in _COLUMNS)])
        for name, zone in zones.items():
            stats = zone.stats(tolerance_mm)
            writer.writerow([name, method, before, after, _number(tolerance_mm),
                             *(_number(stats[key]) for key, _ in _COLUMNS)])
