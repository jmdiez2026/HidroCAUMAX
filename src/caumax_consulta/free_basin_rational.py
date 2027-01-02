"""Open the official rational form with an existing free outlet, without changing settings."""
from pathlib import Path
from types import SimpleNamespace

from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QApplication, QMessageBox

from .project_native_restore import _is_native_dialog, _native_action
from .rational_small import SmallTerrain


def climate_record(analysis, period, record):
    """Keep the chosen adjustment independent of the last accepted IC-5.2 result."""
    from .basin_hydrology import basin_fingerprint
    from .rational_climate import validate_climate_selection
    data = validate_climate_selection(record)
    if (analysis is None or data['period'] != period
            or data['fingerprint'] != basin_fingerprint(analysis)):
        raise ValueError('La alternativa Ccc no corresponde a esta cuenca y período de retorno.')
    return data


class FreeClimate:
    """Bind the existing CEDEX panel to rainfall T before the native form exists."""
    def __init__(self, basin):
        self.basin = basin
        self.period = basin.basin_hydrology_widget.period_spin
        self.panel = basin._climate_panel
        self.record = self.analysis = None
        self.select(None)
        self.panel.set_link(self.period.value, self.select, self.selection)
        self.period.valueChanged.connect(self._period_changed)

    def _period_changed(self, value):
        if self.record and self.record['period'] != value:
            self.select(None)
        self.panel.refresh_context()

    def select(self, record):
        previous = self.record
        if record is None:
            self.record = self.analysis = None
            text = 'Elige una fila y pulsa «Aplicar Ccc al Método Racional». '
            text += 'Sin selección se usa Ccc = 0 %.'
        else:
            data = climate_record(self.basin.analysis, self.period.value(), record)
            self.record, self.analysis = data, self.basin.analysis
            change = f"{100 * (data['factor']-1):+.2f}".replace('.', ',')
            text = (f"{data['rcp']} · {data['horizon']} · T = {data['period']:g} años. "
                    f"Ccc = {change} % para el Método racional.")
        self.panel.application_hint.setText(text)
        if previous != self.record:
            self.basin.free_climate_changed.emit()

    def selection(self):
        if self.record and self.basin.analysis is not self.analysis:
            if self.basin.analysis is None:
                return None
            try:
                self.select(self.record)
            except ValueError:
                self.select(None)
        return self.record


def flow_record(analysis, result):
    """Keep Qp results separate from the CAUMAX drainage-network quantiles."""
    from .basin_hydrology import basin_fingerprint
    from .rational_basin import _validate_flow_result
    result = _validate_flow_result(result)
    if result.get('climate_change'):
        climate_record(analysis, result['period'], result['climate_change'])
    return dict(basin=basin_fingerprint(analysis), x=analysis.selected_x, y=analysis.selected_y,
                step=analysis.cell_width, cells=analysis.cell_count, result=result)


def rational_inputs(basin):
    query, a = basin.query, basin.analysis
    if (query.source_kind != 'free_basin' or (a.selected_x, a.selected_y) != (query.x, query.y)
            or basin._resolution_pending or basin._surface_pending or not basin._surface_valid):
        raise ValueError('Espera a que se complete la cuenca de cierre libre.')
    if basin.smooth_check.isChecked():
        raise ValueError('Desactiva «Suavizada» para usar la divisoria de las celdas D8 en el Método racional.')
    grid = SimpleNamespace(analysis=a, dem_path=query.dem_path, directions_path=query.directions_path)
    terrain = SmallTerrain.from_result(query.x, query.y, grid, step=a.cell_width)
    if not all(Path(path).is_file() for path in terrain.paths):
        raise ValueError('No están disponibles el MDT y las direcciones D8 del cierre elegido.')
    record = basin.rational_p0_input()
    if not record or (record[1] != 'none' and record[2] is None):
        raise ValueError('Revisa la capa activa en Umbral Po antes de calcular el caudal.')
    state = basin.basin_hydrology_widget.snapshot() or {}
    period = state.get('input_period')
    if period is None or not 2 <= period <= 500 or not float(period).is_integer():
        raise ValueError('Elige en Lluvias Máximas un período entero entre 2 y 500 años.')
    return terrain, period, record[2]


def open_rational(plugin, basin):
    terrain, period, po = rational_inputs(basin)
    action = _native_action(plugin.iface, 'rational')

    def visible():
        return [w for w in QApplication.topLevelWidgets()
                if _is_native_dialog(w, 'rational') and w.isVisible()]

    if visible():
        raise ValueError('Cierra primero el Método racional abierto para conservar separados los cálculos.')

    def attach():
        if not plugin._enabled:
            return
        try:
            forms = visible()
            if len(forms) != 1:
                raise ValueError('No se pudo abrir el formulario de CAUMAX para el Método racional.')
            native = forms[0]
            plugin._rational_layers.scan()
            plugin._rational_inputs.scan()
            plugin._rational.scan()
            controller = getattr(native, '_hidrocaumax_small_controller', None)
            if controller is None:
                raise ValueError('Esta versión de CAUMAX no permite conectar el MDT de la cuenca.')
            controller.use_delineation(terrain, period=period, po=po, source=basin)
        except (AttributeError, OSError, TypeError, ValueError, RuntimeError) as error:
            QMessageBox.warning(plugin.iface.mainWindow(), 'Método racional', str(error))

    # CAUMAX 3 runs QDialog.exec_() synchronously. Attach inside that event loop.
    QTimer.singleShot(0, attach)
    action.trigger()
