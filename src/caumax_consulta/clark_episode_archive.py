"""Portable Clark and ModClark episodes, independent of the original project and rasters.

Only fixed members are read. The JSON manifest contains settings and scalar results,
never paths to load. Numeric arrays use little-endian binary64, masks one byte per cell.
"""
from contextlib import ExitStack
from datetime import datetime
import hashlib
import json
import time
import math
from types import SimpleNamespace
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED
import zlib

import numpy as np
from osgeo import ogr, osr

from .basin_hydrology import basin_fingerprint
from .clark_context import BasinInputs
from .clark_engine import Event, MAX_STEPS
from .clark_spatial import TravelGrid, MAX_GRID_CELLS

_PREFIX = 'episodio/'
_MANIFEST = 'estado.json'
_MAX_JSON = 32 * 1024**2
_MAX_WKB = 64 * 1024**2
_METHODS = {'clark', 'clark_d8', 'modclark_ki'}
_SERIES = ('q', 'excess_mm', 'arrival', 'time_area')
_BASIN = ('area_m2', 'cell_count', 'cell_width', 'cell_height', 'crs_wkt', 'outlet_x', 'outlet_y')
_CONTEXT = ('po_mean', 'po_label', 'po_coverage', 'raster_note', 'tc', 'storm_ends',
            'storm_depths', 'storm_label', 'fingerprint')
_GRID = ('gt', 'wkt', 'cell_area', 'po_coverage_pct', 'po_sampling', 'po_filled_cells', 'po_fill_rounds')


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Operación de hidrograma cancelada.')


def _require(condition):
    if not condition:
        raise ValueError('El episodio de Clark o ModClark está incompleto o contiene datos incompatibles.')


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _scalar(value):
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError('Dato del episodio no admitido.')


def copy_basin_project(archive, original, cancelled):
    """Preserve a portable source project as an opaque attachment. Never nest episodes."""
    name = 'proyecto/cuenca.hidrocuenca'
    with ExitStack() as stack:
        if original.suffix.lower() == '.hidrocuenca':
            stream = stack.enter_context(original.open('rb'))
        else:
            previous = stack.enter_context(ZipFile(original))
            if name not in previous.namelist():
                return
            item = previous.getinfo(name)
            _require(item.compress_type == ZIP_STORED and item.file_size == item.compress_size)
            stream = stack.enter_context(previous.open(item))
        with archive.open(ZipInfo(name), 'w', force_zip64=True) as out:
            while True:
                _check(cancelled)
                block = stream.read(1024**2)
                if not block:
                    break
                out.write(block)


def write_episode(archive, context, grid, result, state, cancelled=lambda:False, *, inventory=None):
    """Add the editable state to an already open output ZIP, including drafts."""
    _check(cancelled)
    _require(isinstance(state, dict))
    a = context.analysis
    basin = {name: getattr(a, name) for name in _BASIN}
    basin['values'] = getattr(a, 'values', {}) or {}
    doc = dict(version=1, basin=basin, context={k: getattr(context, k) for k in _CONTEXT},
               grid=None, result=None, state=state)
    wkb = bytes(a.geometry_wkb)
    _require(0 < len(wkb) <= _MAX_WKB and basin_fingerprint(a) == context.fingerprint)
    def record(name, raw):
        if inventory is not None:
            inventory[_PREFIX + name] = dict(size=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
                                             mtime_ns=time.time_ns())

    archive.writestr(_PREFIX + 'cuenca.wkb', wkb)
    record('cuenca.wkb', wkb)

    def array(name, data, mask=False):
        _check(cancelled)
        data = np.ascontiguousarray(data, dtype='u1' if mask else '<f8')
        _require(0 < data.size <= MAX_GRID_CELLS)
        with archive.open(_PREFIX + name + '.bin', 'w') as stream:
            view = memoryview(data).cast('B')
            for offset in range(0, len(view), 1024**2):
                _check(cancelled)
                stream.write(view[offset:offset+1024**2])
        record(name + '.bin', view)

    if grid is not None:
        doc['grid'] = {k: getattr(grid, k) for k in _GRID}
        base_po = getattr(grid, 'po_ii', None)
        doc['grid'].update(shape=grid.mask.shape, has_po=grid.po is not None, has_base=base_po is not None)
        array('mask', grid.mask, mask=True)
        array('distances', grid.distances)
        if grid.po is not None:
            array('po', grid.po)
        if base_po is not None:
            array('po_ii', base_po)

    if result is not None:
        event = result['event']
        out = {k:v for k,v in result.items() if k not in ('event', 'rain', 'methods', 'travel_seconds')}
        doc['result'] = out
        out.update(event=dict(start=event.start.isoformat(), end=event.end.isoformat(),
                              step_seconds=event.step_seconds, rain_mm=event.rain_mm,
                              rain_ends=event.rain_ends),
                   methods={}, has_travel=result['travel_seconds'] is not None)
        array('rain', result['rain'])
        if out['has_travel']:
            array('travel_seconds', result['travel_seconds'])
        for key, method in result['methods'].items():
            _require(key in _METHODS)
            out['methods'][key] = {k:v for k,v in method.items() if k not in _SERIES}
            for series in _SERIES:
                array(key + '/' + series, method[series])
    _check(cancelled)
    raw = json.dumps(doc, ensure_ascii=False, allow_nan=False, default=_scalar,
                     separators=(',', ':')).encode('utf-8')
    _require(len(raw) <= _MAX_JSON)
    archive.writestr(_PREFIX + _MANIFEST, raw)
    record(_MANIFEST, raw)
    _check(cancelled)


def _unique(items):
    result = dict(items)
    _require(len(items) == len(result))
    return result


def _reference(wkt):
    _require(isinstance(wkt, str) and 0 < len(wkt) <= 65536)
    crs = osr.SpatialReference()
    _require(crs.ImportFromWkt(wkt) == 0 and crs.IsProjected())
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


def _context(doc, wkb):
    basin, values = doc['basin'], doc['context']
    _require(set(basin) == set(_BASIN) | {'values'} and isinstance(basin['values'], dict))
    a = SimpleNamespace(**basin, geometry_wkb=wkb, diagnostics={})
    _require(basin_fingerprint(a) == values['fingerprint'])
    _require(all(_number(x) and x > 0 for x in (a.area_m2, a.cell_width, a.cell_height))
             and type(a.cell_count) is int and a.cell_count > 0
             and _number(a.outlet_x) and _number(a.outlet_y))
    _reference(a.crs_wkt)
    geom = ogr.CreateGeometryFromWkb(wkb)
    _require(geom is not None and geom.GetGeometryName() in ('POLYGON', 'MULTIPOLYGON')
             and not geom.IsEmpty() and geom.IsValid() and geom.GetArea() > 0)
    _require(set(values) == set(_CONTEXT))
    for k in ('po_mean', 'po_coverage', 'tc'):
        _require(values[k] is None or (_number(values[k]) and values[k] >= 0))
    for k in ('po_label', 'raster_note', 'storm_label'):
        _require(isinstance(values[k], str))
    ends, depths = values['storm_ends'], values['storm_depths']
    _require(len(ends) == len(depths) <= MAX_STEPS and
             all(_number(v) and v >= 0 for v in depths) and
             all(_number(v) and v > (ends[i-1] if i else 0) for i,v in enumerate(ends)))
    return BasinInputs(a, directions='', po_path='', dem_path='', **dict(values,
                       storm_ends=tuple(ends), storm_depths=tuple(depths)))


def _grid(info, context, array, factor):
    if info is None:
        return None
    h, w = info.pop('shape')
    has_po = info.pop('has_po')
    has_base = info.pop('has_base')
    _require(type(has_base) is bool and (not has_base or has_po))
    _require(set(info) == set(_GRID) and type(has_po) is bool
             and type(h) is int and type(w) is int and min(h,w) > 0 and h*w <= MAX_GRID_CELLS)
    info['gt'] = tuple(info['gt'])
    gt = info['gt']
    a = context.analysis
    _require(len(gt) == 6 and all(_number(x) for x in gt) and gt[2] == gt[4] == 0
             and math.isclose(gt[1], a.cell_width, rel_tol=1.e-8)
             and math.isclose(-gt[5], a.cell_height, rel_tol=1.e-8)
             and math.isclose(info['cell_area'], -gt[1]*gt[5])
             and _reference(info['wkt']).IsSame(_reference(a.crs_wkt)))
    mask = array('mask', h*w, mask=True).reshape(h,w)
    _require(mask.sum() == a.cell_count and
             math.isclose(a.cell_count*info['cell_area'], a.area_m2, rel_tol=1.e-8, abs_tol=.01))
    distances = array('distances', h*w).reshape(h,w)
    po = array('po', h*w).reshape(h,w) if has_po else None
    _require((distances[mask] >= 0).all() and (po is None or (po[mask] >= 0).all()))
    r, c = math.floor((a.outlet_y-gt[3])/gt[5]), math.floor((a.outlet_x-gt[0])/gt[1])
    _require(0 <= r < h and 0 <= c < w and mask[r,c] and distances[r,c] == 0)
    grid = TravelGrid(distances=distances, mask=mask, po=po, **info)
    if has_base:
        grid.po_ii = array('po_ii', h*w).reshape(h,w)
        _require((grid.po_ii[mask] >= 0).all())
        if factor is not None:
            _require(np.allclose(grid.po_ii[mask]*factor, po[mask], rtol=1e-8, atol=1e-10))
    return grid


def _result(data, context, grid, array):
    if data is None:
        return None
    fields = data['event']
    event = Event(datetime.fromisoformat(fields['start']), datetime.fromisoformat(fields['end']),
                  fields['step_seconds'], tuple(fields['rain_ends']), tuple(fields['rain_mm']))
    _require(all(_number(v) for v in (*event.rain_ends, *event.rain_mm, event.step_seconds)))
    expected = event.compute_rain()
    n = len(expected)
    data['event'] = event
    data['rain'] = array('rain', n)
    _require(np.allclose(data['rain'], expected, rtol=1e-10, atol=1e-10))
    _require(math.isclose(data['area_m2'], context.area) and data['po_mean_mm'] >= 0
             and data['tc_h'] > 0 and data['r_h'] > 0 and data['tc_h']*3600/event.step_seconds <= MAX_STEPS)
    factor = {'I':2.4191, 'II':1., 'III':.4417}[data.get('antecedent_moisture', 'II')]
    _require(data.get('po_factor',1.) == factor
             and math.isclose(data.get('po_ii_mm',data['po_mean_mm'])*factor, data['po_mean_mm']))
    methods = data['methods']
    _require(isinstance(methods, dict) and methods and set(methods) <= _METHODS)
    travel = data.pop('has_travel')
    _require(travel is bool(set(methods) - {'clark'}) and (not travel or grid is not None))
    data['travel_seconds'] = array('travel_seconds', context.analysis.cell_count) if travel else None
    for key, method in methods.items():
        _require(all(v is None or _number(v) for v in method.values()))
        for name in _SERIES:
            method[name] = array(key + '/' + name, None if name == 'time_area' else n)
            _require((method[name] >= 0).all())
        _require(math.isclose(method['time_area'].sum(), 1., abs_tol=1e-8))
        for name in ('volume_m3', 'storage_m3', 'transit_m3', 'generated_m3', 'peak_m3s',
                     'po_mean_mm', 'error_m3'):
            _require(_number(method[name]))
        peak = method['peak_seconds']
        _require(peak is None or 0 <= peak < (event.end-event.start).total_seconds())
        _require(math.isclose(method['peak_m3s'], method['q'].max())
                 and math.isclose(method['volume_m3'], method['q'].sum()*event.step_seconds, abs_tol=1e-6)
                 and math.isclose(method['generated_m3'], method['excess_mm'].sum()*context.area/1000, abs_tol=1e-6))
        if key == 'modclark_ki':
            _require(grid.po is not None and math.isclose(method['po_mean_mm'], grid.po[grid.mask].mean(),
                                                         rel_tol=1e-8, abs_tol=1e-10))
    return data


def _read(archive, cancelled):
    names = archive.namelist()
    project = None
    if 'hidrocaumax.json' in names:
        from .project_files import _manifest
        project = _manifest(archive)
    else:
        _require(len(names) <= 512 and len(set(names)) == len(names))
    for info in archive.infolist():
        name = info.filename
        _require(name == info.orig_filename and not name.startswith('/') and ':' not in name
                 and '\\' not in name and '..' not in name.split('/'))
    pending = {name for name in names if name.startswith(_PREFIX)}
    if _PREFIX + _MANIFEST not in pending:
        raise ValueError('Este ZIP no contiene un episodio de Clark editable. Elija un cálculo guardado con la versión actual.')

    def read(name, limit):
        _check(cancelled)
        key = _PREFIX + name
        pending.remove(key)
        info = archive.getinfo(key)
        _require(info.compress_type in (ZIP_DEFLATED, ZIP_STORED) and not info.flag_bits & 1
                 and 0 < info.file_size <= limit)
        raw = archive.read(info)
        if project is not None:
            _require(hashlib.sha256(raw).hexdigest() == project['files'][key]['sha256'])
        return raw

    def array(name, count, mask=False):
        itemsize = 1 if mask else 8
        _require(count is None or 0 < count <= MAX_GRID_CELLS)
        raw = read(name + '.bin', (count or MAX_STEPS+2)*itemsize)
        _require(len(raw) % itemsize == 0 and (count is None or len(raw) == count*itemsize))
        values = np.frombuffer(raw, dtype='u1' if mask else '<f8')
        _require(np.isfinite(values).all() and (not mask or values.max() <= 1))
        return values.astype(bool if mask else float, copy=True)

    def finite(value):
        number = float(value)
        _require(math.isfinite(number))
        return number

    doc = json.loads(read(_MANIFEST, _MAX_JSON).decode('utf-8'), object_pairs_hook=_unique,
                     parse_float=finite, parse_constant=finite)
    _require(doc['version'] == 1 and isinstance(doc['state'], dict))
    context = _context(doc, read('cuenca.wkb', _MAX_WKB))
    if project is not None:
        from .clark_project import check_basin
        check_basin(project, context)
    factor = doc['state'].get('grid_factor')
    if 'grid_factor' in doc['state']:
        _require(_number(factor) and factor in (1., 2.4191, .4417))
        _require(doc['state'].get('po_factor', factor) == factor)
        if doc['result'] is not None:
            _require(factor == doc['result'].get('po_factor',1.))
    grid = _grid(doc['grid'], context, array, factor)
    result = _result(doc['result'], context, grid, array)
    _require(not pending)
    _check(cancelled)
    return context, grid, result, doc['state']


def read_episode(path, cancelled=lambda:False):
    """Read only the episode. Do not unpack exports, follow paths or invoke the solver."""
    _check(cancelled)
    try:
        with ZipFile(path) as archive:
            return _read(archive, cancelled)
    except (AttributeError, BadZipFile, IndexError, KeyError, TypeError, ArithmeticError,
            RecursionError, RuntimeError, EOFError, zlib.error) as error:
        raise ValueError('El archivo del episodio está dañado o tiene un formato incompatible.') from error
