"""Isolate the DSS Python bindings and keep the exported files together."""
from datetime import datetime
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from uuid import uuid4

from qgis.core import QgsTask

from . import satellite_dss
from .storage_layout import results_directory

_ENGINE = Path(__file__).with_name('satellite_dss_engine.py')
_DSS_VERSION = '3.1.0'
_INSTALL_LOCK = threading.Lock()
_PROBE = ('import struct,sys; print(sys.implementation.name,'
          'str(sys.version_info.major)+"."+str(sys.version_info.minor),struct.calcsize("P")*8)')
_SUPPORTED = {'3.10', '3.11', '3.12', '3.13'}
_MONTHS = ('January February March April May June July August September October November December').split()


def python_candidates(custom=''):
    if custom:
        return [[custom]]
    paths = [sys.executable, getattr(sys, '_base_executable', ''),
             str(Path(sys.base_prefix) / ('python.exe' if os.name == 'nt' else 'bin/python3'))]
    paths.extend(shutil.which(x) for x in ('python3.12', 'python3.13', 'python3.11', 'python3.10', 'python3', 'python'))
    candidates = []
    for path in dict.fromkeys(paths):
        if not path or not Path(path).is_file() or not Path(path).name.lower().startswith('python'):
            continue
        candidates.append([path])
    if os.name == 'nt' and shutil.which('py'):
        candidates.extend([[shutil.which('py'), '-'+v] for v in ('3.12', '3.13', '3.11', '3.10')])
    return candidates


def _process(args, logfile, cancel, timeout):
    with Path(logfile).open('wb') as log:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        started = time.monotonic()
        try:
            while True:
                satellite_dss._check(cancel)
                try:
                    code = proc.wait(timeout=.2)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() - started > timeout:
                        raise ValueError('El motor DSS agotó el tiempo de ejecución.')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    with Path(logfile).open('rb') as log:
        log.seek(max(0, Path(logfile).stat().st_size - 2400))
        tail = log.read().decode('utf-8', errors='replace').strip()
    if code:
        raise ValueError(tail[-1400:] or f'El motor DSS terminó con código {code}.')
    return tail


def runtime(options_python, cancel, work, progress):
    root = results_directory('Motor_HEC_DSS', create=True)
    log = Path(work) / 'runtime.log'
    candidate = None
    for cmd in python_candidates(options_python):
        satellite_dss._check(cancel)
        try:
            tag = _process(cmd + ['-I', '-c', _PROBE], log, cancel, 8).split()
        except (ValueError, OSError):
            continue
        if len(tag) != 3 or tag[0] != 'cpython' or tag[1] not in _SUPPORTED or tag[2] != '64':
            continue
        target = root / ('dss_' + _DSS_VERSION + '_cp' + tag[1].replace('.', '') + '_' + sys.platform)
        if (target / 'pydsstools' / '__init__.py').is_file():
            return cmd, target
        if candidate is None:
            try:
                _process(cmd + ['-I', '-m', 'pip', '--version'], log, cancel, 12)
            except (ValueError, OSError):
                continue
            candidate = cmd, target
    if candidate is None:
        raise ValueError('Hace falta un intérprete CPython de 64 bits, 3.10 a 3.13, con pip. '
                         'Puedes elegirlo en las opciones de exportación.')
    cmd, target = candidate
    while not _INSTALL_LOCK.acquire(timeout=.2):
        satellite_dss._check(cancel)
    try:
        if not target.is_dir():
            progress(66.)
            with TemporaryDirectory(prefix='.motor-', dir=root) as tmp:
                stage = Path(tmp) / 'paquetes'
                try:
                    _process(cmd + ['-I', '-m', 'pip', '--disable-pip-version-check',
                                    '--no-input', 'install', '--no-compile', '--only-binary=:all:',
                                    '--ignore-installed', '--target', str(stage), 'pydsstools==' + _DSS_VERSION],
                             log, cancel, 480)
                except (ValueError, OSError) as exc:
                    raise ValueError('No se pudo preparar el motor HEC-DSS. ' + str(exc)) from exc
                satellite_dss._check(cancel)
                stage.rename(target)
    finally:
        _INSTALL_LOCK.release()
    return cmd, target


def _files(folder, request, name, basename):
    rows = request['rows']
    report = folder / 'LEEME_HEC-HMS.txt'
    mode = {'rate': 'Tasa multiplicada por la duración del intervalo',
            'depth': 'Acumulaciones independientes, sin duplicar ventanas',
            'class': 'Precipitación aproximada a partir de las clases AEMET',
            'reflectivity': 'Conversión orientativa de dBZ a intensidad y lámina de lluvia'}[request['method']]
    lines = [
        'HidroCAUMAX | Precipitación distribuida para HEC-HMS / ModClark', '',
        f'Archivo: {basename}', f'Nombre del conjunto: {name}',
        f'Ruta de la familia A/B/C/F: {request["pathname"]}',
        f'Primera malla: {rows[0]["pathname"]}', f'Última malla: {rows[-1]["pathname"]}',
        f'Inicio UTC: {rows[0]["start"]}', f'Fin UTC: {rows[-1]["end"]}',
        f'Intervalo: {request["minutes"]} min · Celdas: {request["gt"][1]:g} m · Registros: {len(rows)}',
        f'Proyección: {("SHG · EPSG:5070" if request["shg"] else "Malla especificada " + request["epsg"])}',
        f'Extensión de los datos: {"cuenca y buffer" if request["include_buffer"] else "solo cuenca"}.',
        'Magnitud: lámina en mm por intervalo (PER-CUM).', f'Producto: {request["product"]}',
        f'Tratamiento: {mode}.',
        f'Imágenes intermedias omitidas para evitar solapamiento: {request["ignored"]}',
        f'Intervalos de origen con archivo ausente: {len(request["missing_times"])}',
        f'Menor cobertura completa dentro de la cuenca: {min(r["coverage"] for r in rows):.2f} %',
        f'Celdas de cuenca completadas con cero (suma por intervalos): {sum(r["filled_cells"] for r in rows)}',
    ]
    if request['method'] in ('rate', 'reflectivity'):
        lines.append('Cada observación representa por aproximación el intervalo ' +
                     ('posterior.' if request['rate_after'] else 'anterior.'))
    if request['method'] in ('class', 'reflectivity'):
        lines.append('Clases AEMET: ' + ('punto medio cuando hay dos límites' if request['classes'] == 'midpoint'
                                        else 'límite inferior') + '. La última clase usa su límite inferior.')
    if request['method'] == 'reflectivity':
        lines.append(f'Relación Z = {request["zr_a"]:g} R^{request["zr_b"]:g}.')
    if request['coarse']:
        lines.append('La cuenca es menor que la malla. La cobertura se evalúa en las celdas que la tocan.')
    if request.get('fusion'):
        lines.append('Combinación de radar: conserva los totales de OPERA en su malla nativa '
                     'y usa el patrón AEMET para repartirlos. El orden temporal y espacial fino es estimado.')
        (folder / 'Control_combinacion.json').write_text(
            json.dumps(request['fusion'], ensure_ascii=False, indent=2), encoding='utf-8')
    if request['missing'] == 'keep':
        lines.append('El DSS puede tener celdas sin dato. Verifica su cobertura antes de ejecutar HEC-HMS.')
    lines.extend([
        '', 'En HEC-HMS',
        '1. En Components → Grid Data Manager, crea un conjunto Precipitation Grids.',
        f'   Selecciona {basename} y la familia DSS {request["pathname"]}.',
        '   El fichero LluviaRadar.grid contiene una entrada de Grid Manager. Puedes incorporar',
        '   su bloque Grid al registro de un proyecto existente. Conserva el encabezado del proyecto',
        '   y ajusta la ruta del DSS si mueves el bloque o el archivo.',
        '2. En Meteorologic Model, selecciona Gridded Precipitation y el conjunto recién creado.',
        f'3. Usa el periodo y el paso de {request["control_minutes"]} min de LluviaRadar.control.',
        '   Puedes referenciar ese fichero desde el proyecto. Si ya hay otras especificaciones,',
        '   incorpóralo como componente adicional y conserva las existentes.',
        '   La malla de discretización de ModClark y la precipitación deben solaparse en la misma referencia.',
        '', 'Las mallas del DSS se volvieron a leer y se comprobaron fechas, valores, unidades y georreferenciación.',
    ])
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    record = (f'Grid Manager: {name}\n'
              f'     Grid Manager: {name}\n'
              '     Version: 4.12\n'
              f'     Filepath Separator: {os.sep}\nEnd:\n\n'
              f'Grid: {name}\n     Grid: {name}\n'
              '     Grid Type: Precipitation\n'
              '     Description: HidroCAUMAX radar precipitation in mm, UTC\n')
    now = datetime.now()
    record += (f'     Last Modified Date: {now.day:02d} {_MONTHS[now.month - 1]} {now.year}\n'
               f'     Last Modified Time: {now:%H:%M:%S}\n'
               '     Storm Center X: 0.0\n     Storm Center Y: 0.0\n'
               '     Data Source Type: External DSS\n'
               f'     Filename: {basename}\n     Pathname: {request["pathname"]}\nEnd:\n')
    (folder / 'LluviaRadar.grid').write_text(record, encoding='ascii')
    def date_text(date):
        return f'{date.day:02d} {_MONTHS[date.month - 1]} {date.year}'

    interval = request['control_minutes']
    if interval == 1440:
        time_step = '1 Day'
    elif interval == 60:
        time_step = '1 Hour'
    elif interval > 60:
        time_step = f'{interval // 60} Hours'
    else:
        time_step = '1 Minute' if interval == 1 else f'{interval} Minutes'
    start = datetime.fromisoformat(rows[0]['start'].removesuffix('Z'))
    end = datetime.fromisoformat(rows[-1]['end'].removesuffix('Z'))
    control = (f'Control: {name}\n'
               '     Description: HydroCAUMAX precipitation window in UTC\n'
               f'     Start Date: {date_text(start)}\n'
               f'     Start Time: {start:%H:%M}\n'
               f'     End Date: {date_text(end)}\n'
               f'     End Time: {end:%H:%M}\n'
               f'     Time Interval: {time_step}\nEnd:\n')
    (folder / 'LluviaRadar.control').write_text(control, encoding='ascii')
    with (folder / 'Intervalos_DSS.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream, delimiter=';')
        writer.writerow(['Inicio UTC', 'Fin UTC', 'Ruta DSS', 'Cobertura observada (%)', 'Celdas completadas', 'Media (mm)'])
        for row in rows:
            writer.writerow([row['start'], row['end'], row['pathname'], f'{row["coverage"]:.5f}'.replace('.', ','),
                             row['filled_cells'], '' if row['mean'] is None else f'{row["mean"]:.6f}'.replace('.', ',')])


def export(root, manifest, frames, options, output, options_python, cancel, progress, backend=None):
    output = Path(output)
    if not output.is_dir():
        raise ValueError('Selecciona una carpeta válida para la exportación.')
    name = f'{options.basin}-{options.event}'
    with TemporaryDirectory(prefix='.hc-dss-', dir=output) as temp:
        staging = Path(temp)
        result = staging / 'export'
        result.mkdir()
        request = satellite_dss.prepare(root, manifest, frames, options, staging, cancel, progress)
        command, dependencies = backend or runtime(options_python, cancel, staging, progress)
        progress(73.)
        spec = staging / 'registros.json'
        spec.write_text(json.dumps(request, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        dss = result / 'LluviaRadar.dss'
        _process([*command, '-I', str(_ENGINE), str(dependencies), str(spec), str(dss)],
                 staging / 'motor.log', cancel, 360)
        proof = spec.with_suffix('.verificado')
        if not dss.is_file() or not proof.is_file() or proof.read_text(encoding='ascii') != str(len(request['rows'])):
            raise ValueError('El motor no pudo verificar la exportación DSS.')
        progress(96.)
        _files(result, request, name, dss.name)
        satellite_dss._check(cancel)
        final = output / f'HEC-HMS_{name}_{uuid4().hex[:8]}'
        result.rename(final)
    progress(100.)
    return final


class DssTask(QgsTask):
    def __init__(self, args, callback):
        super().__init__('HidroCAUMAX · Exportar lluvia a HEC-DSS', QgsTask.CanCancel)
        self.args, self.callback = args, callback
        self.result = None
        self.error = ''

    def run(self):
        try:
            self.result = export(*self.args, self.isCanceled, self.setProgress)
            return True
        except InterruptedError:
            return False
        except (ValueError, OSError, RuntimeError, TypeError, KeyError) as error:
            self.error = str(error)
            return False

    def finished(self, ok):
        if self.callback is not None:
            self.callback(self, ok)
