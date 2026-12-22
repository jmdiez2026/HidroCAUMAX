"""Per-outlet MDT25 for the automatic rational method, isolated from CAUMAX settings."""
from dataclasses import dataclass
import math
from types import FunctionType

from .storm_blocks import areal_factor


@dataclass(frozen=True)
class SmallTerrain:
    x: float
    y: float
    dem_path: str
    directions_path: str
    cells: int | None = None
    step: float = 25.

    @property
    def paths(self):
        return self.dem_path, self.directions_path

    @classmethod
    def from_result(cls, x, y, result, *, step=25.):
        analysis = result.analysis
        check_basin(analysis.cell_count, analysis.area_m2, analysis.touches_boundary,
                    analysis.values.get('tc_h'), analysis.diagnostics.get('tc_candidate_h'))
        if ((step not in (25., 5.) and not 0 < step <= 2.)
                or not math.isclose(analysis.cell_width, step) or not math.isclose(analysis.cell_height, step)
                or abs(analysis.outlet_x - x) > step/2 or abs(analysis.outlet_y - y) > step/2):
            raise ValueError('El cierre calculado no corresponde a la celda del punto elegido.')
        return cls(x, y, str(result.dem_path), str(result.directions_path), analysis.cell_count, step)

    @classmethod
    def from_context(cls, context):
        point = context['outlet']
        sources = context['sources']
        return cls(point['x'], point['y'], sources['dem']['path'],
                   sources['directions']['path'], context['cell_count'], context['geotransform'][1])


def check_basin(cells, area, boundary, tc, candidate=None):
    if boundary:
        raise ValueError('La cuenca llega al borde del MDT. Se necesita mayor cobertura.')
    if cells < 2:
        raise ValueError('La celda marcada no recibe aportaciones. Revisa la posición del cierre en el cauce local.')
    if not 0 < area < 50e6:
        raise ValueError('El Método racional requiere una cuenca menor de 50 km². Consulta Caudales máximos.')
    if tc is None:
        tc = candidate
    if tc is None or not math.isfinite(tc) or tc <= 0:
        raise ValueError('El recorrido D8 no tiene longitud, cotas continuas o desnivel positivo. Revisa el cierre.')
    if tc <= .25:
        raise ValueError('Tc ≤ 0,25 h. La norma 5.2-IC requiere calcular el tiempo por tramos de flujo. '
                         'No se calcula un caudal automático para este cierre.')


def terrain_for(dialog):
    return getattr(dialog, '_hidrocaumax_small_terrain', None)


def parameter_namespace(namespace, dialog):
    """Adapt only the two coarse-grid checks in a private copy of calculateParameters.

    The native basin, region, return period and upper area checks still run.
    The selected fine grid is local to this form, never a CAUMAX preference.
    """
    settings = namespace.get('QSettings')
    original = namespace.get('isOriginalFlowdirs')
    if not settings or not original:
        return namespace

    class LocalSettings(settings):
        def value(self, key, *args, **kwargs):
            if key == '/caumax/basinsize' and terrain_for(dialog) is not None:
                return 0
            return super().value(key, *args, **kwargs)

    return dict(namespace, QSettings=LocalSettings,
                isOriginalFlowdirs=lambda: terrain_for(dialog) is None and original())


def local_calculator(native, terrain):
    """Run CAUMAX's original initializer with just the two terrain paths redirected."""
    init = native.__init__
    namespace = init.__globals__
    reader = namespace['getLayerPath']
    pair = {namespace['MDT']: terrain.dem_path, namespace['FLOWDIRS']: terrain.directions_path}

    def local_path(key):
        return pair[key] if key in pair else reader(key)

    private = FunctionType(init.__code__, dict(namespace, getLayerPath=local_path),
                           init.__name__, init.__defaults__, init.__closure__)
    calculator = native.__new__(native)
    private(calculator)
    return calculator


def validate_calculator(calculator, terrain):
    mask = calculator.basinCells
    cells = int(mask.sum())
    if terrain.cells is not None and cells != terrain.cells:
        raise ValueError('El MDT y el cálculo racional han obtenido divisorias distintas. Revisa el cierre.')
    boundary = mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any()
    check_basin(cells, calculator.area, boundary, calculator.concentrationTime)
    if any(not math.isfinite(calculator.rain.get(t, math.nan)) for t in calculator.rainFiles):
        raise ValueError('Faltan datos de precipitación en las capas configuradas para esta cuenca.')


def correct_area(dialog):
    """Use the true cell area and 5.2-IC KA, including when A is less than 1 km²."""
    area = float(dialog.txtArea.text())
    factor = areal_factor(area)
    dialog.txtRainfallCorrection.setText(f'{factor:.2f}')
    rain = dialog.txtRainfall.text().strip()
    if rain and not dialog.chkOrdinaryMaxFlood.isChecked():
        dialog.txtCorrectedRainfall.setText(f'{float(rain) * factor:.2f}')
