"""Reversible P₀ patches in native cell coordinates, kept with the edited GeoTIFF."""
from copy import deepcopy

import numpy as np
from qgis.PyQt.QtWidgets import QMessageBox

from .polygon_drawing import polygon_mask
from .polygon_history_panel import PolygonHistoryPanel
from .polygon_records import pack_bytes, polygon_vertices, unpack_bytes


def _check(condition):
    if not condition:
        raise ValueError('El historial de polígonos no coincide con el recorte de P₀.')


def _values(numbers):
    values = np.asarray(numbers, dtype='<f8')
    if values.ndim == 0 or np.all(values == values[0]):
        return float(values.flat[0])
    return pack_bytes(values.tobytes())


def _read_values(data, count):
    if type(data) in (float, int):
        _check(0 <= data < float('inf'))
        return np.broadcast_to(float(data), count)
    values = unpack_bytes(data, count * 8).view('<f8')
    _check(np.isfinite(values).all() and (values >= 0).all())
    return values


def _label(values):
    lo, hi = values.min(), values.max()
    return (f'{lo:.6g}' if lo == hi else f'{lo:.6g}–{hi:.6g}').replace('.', ',')


class PoPatches:
    """Values at the time of each assignment are frozen, including later table edits.

    Only replay cells in the selected polygon. Original values can include
    pre-existing edits from a legacy project without a polygon history.
    """
    def __init__(self, model):
        self.model = model
        self.initial = deepcopy(getattr(model.grid, 'polygon_history', {}))
        self.load(self.initial)

    def load(self, state):
        _check(isinstance(state, dict) and (not state or set(state) == {'patches'}))
        records = state.get('patches', [])
        _check(isinstance(records, list))
        remaining = 512 * 1024**2
        for record in records:
            _check(isinstance(record, dict))
            count = record.get('pixels')
            _check(type(count) is int and 0 < count <= self.model.grid.valid.size)
            remaining -= count * 20
            _check(remaining >= 0)
            indices = self.indices(record)
            _check(indices[-1] < self.model.grid.valid.size and np.all(indices[1:] > indices[:-1])
                   and self.model.grid.valid.ravel()[indices].all())
            self.model._validate_values(_read_values(record.get('after'), count))
            if 'vertices' in record:
                polygon_vertices(record['vertices'])
                _check(type(record.get('enabled')) is bool)
                self.model._validate_values(_read_values(record.get('before'), count))
        self.records = deepcopy(records)

    @staticmethod
    def indices(record):
        return unpack_bytes(record.get('cells'), 4 * record['pixels']).view('<u4')

    @property
    def state(self):
        return {'patches': self.records} if self.records else {}

    def rows(self):
        return [dict(record, sequence=i) for i, record in enumerate(self.records, 1)
                if 'vertices' in record]

    def record(self, cells, values, vertices=None, before=None):
        if vertices is None and not self.records:
            return
        ids = np.asarray(cells, dtype='<u4')
        record = dict(cells=pack_bytes(ids.tobytes()), pixels=len(ids), after=_values(values))
        if vertices is not None:
            record.update(vertices=polygon_vertices(vertices), enabled=True, before=_values(before))
        self.records.append(record)
        self.model.grid.polygon_history = self.state

    def change(self, row, values=None, enabled=None):
        target = self.indices(row)
        before = np.empty(len(target), dtype=float)
        after = np.empty_like(before)
        known = np.zeros(len(target), dtype=bool)
        updated = dict(self.records[row['sequence'] - 1])
        if values is not None:
            updated['after'] = _values(values)
        if enabled is not None:
            updated['enabled'] = enabled
        for sequence, record in enumerate(self.records, 1):
            ids = self.indices(record)
            _, dst, src = np.intersect1d(target, ids, assume_unique=True, return_indices=True)
            if not len(dst):
                continue
            if 'vertices' in record:
                new = ~known[dst]
                if new.any():
                    initial = _read_values(record['before'], len(ids))[src[new]]
                    before[dst[new]] = after[dst[new]] = initial
                    known[dst[new]] = True
            for raster, item in ((before, record), (after, updated if sequence == row['sequence'] else record)):
                if item.get('enabled', True):
                    raster[dst] = _read_values(item['after'], len(ids))[src]
        mask = self.mask(row)
        _check(known.all() and np.allclose(self.model._current_values(mask), before, rtol=1e-12, atol=1e-10))
        self.model._validate_values(after)
        self.records[row['sequence'] - 1] = updated
        self.model.grid.polygon_history = self.state
        self.model.stage_values(mask, after)

    def mask(self, row):
        mask = np.zeros_like(self.model.grid.valid)
        mask.flat[self.indices(row)] = True
        return mask


class PoPolygonHistory(PolygonHistoryPanel):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.patches = dialog.model.patches
        self.table.setHorizontalHeaderLabels(['N.º', 'Anterior (mm)', 'P₀ (mm)'])
        self.add_actions('Modificar P₀')
        self.modify.clicked.connect(self.modify_value)
        dialog._map_tool.polygonFinished.connect(self.finish)
        self.refresh()

    @staticmethod
    def describe(row):
        count = row['pixels']
        before = _label(_read_values(row['before'], count))
        after = _label(_read_values(row['after'], count))
        return before, after, f'P₀ · {before} → {after} mm', None

    def select(self, locate=False):
        row = super().select(locate)
        self.dialog._map_tool.highlight_polygon(row['sequence'] if row else None, locate)

    def refresh(self):
        previous = self.current()
        rows = self.patches.rows()
        self.dialog._map_tool.set_polygons(rows)
        self.dialog.follow_edge.setEnabled(any(row['enabled'] for row in rows))
        if not self.dialog.follow_edge.isEnabled():
            self.dialog.follow_edge.setChecked(False)
        self.populate(rows, previous)
        self.setVisible(bool(rows) and self.dialog.freehand_pick.isChecked())

    def commit(self, mask):
        model = self.dialog.model
        # A polygon can have the same P₀ as the existing cells. A metadata-only
        # assignment still needs a copy through the normal guarded edit task.
        if not model.edits and self.dialog._on_save is not None:
            cell = tuple(map(int, np.unravel_index(mask.argmax(), mask.shape)))
            model.edits[cell] = model.grid.physical(*cell)
        self.refresh()
        self.dialog._request_save()

    def finish(self, vertices):
        dialog = self.dialog
        if dialog._saving:
            return
        mask = polygon_mask(dialog.model.grid.valid.shape, vertices) & dialog.model.grid.valid
        if not mask.any():
            dialog.status.setText('Ningún centro de celda válido dentro del polígono. Revisa el contorno.')
            dialog._map_tool.finish_polygon(False)
            return
        def apply(operation, value):
            dialog.model.apply_operation(mask, operation, value, vertices=vertices)
        accepted = dialog.ask_polygon_value(mask, apply)
        if dialog._map_tool is not None:
            dialog._map_tool.finish_polygon(accepted)
            if accepted:
                self.commit(mask)

    def modify_value(self):
        row = self.current()
        mask = self.patches.mask(row)

        def apply(operation, value):
            values = self.dialog.model._operation_values(mask, operation, value)
            self.dialog.model._validate_values(values)
            self.patches.change(row, values=values)

        if self.dialog.ask_polygon_value(mask, apply, row['after']):
            self.commit(mask)

    def change(self, enabled):
        row = self.current()
        try:
            self.patches.change(row, enabled=enabled)
            self.commit(self.patches.mask(row))
        except ValueError as error:
            QMessageBox.warning(self, 'No se pudo modificar el polígono', str(error))
