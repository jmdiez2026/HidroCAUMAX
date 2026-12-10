"""Dimensionless, diverging Ccc legend. The neutral value is exactly 1."""
import math

from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsColorRampShader, QgsRasterBandStats, QgsRasterShader,
                       QgsSingleBandPseudoColorRenderer)

RAMPS = {
    'Azul · blanco · rojo': ('#2166ac', '#f7f7f7', '#b2182b'),
    'Verde · blanco · violeta': ('#1b7837', '#f7f7f7', '#762a83'),
    'Azul · crema · naranja': ('#2166ac', '#fff7df', '#c45113'),
}
DEFAULT_RAMP = next(iter(RAMPS))


def apply_ccc_style(layer, key=None):
    key = key or layer.customProperty('HidroCAUMAX/ccc_ramp', DEFAULT_RAMP)
    if key not in RAMPS:
        key = DEFAULT_RAMP
    provider = layer.dataProvider()
    stats = provider.bandStatistics(1, QgsRasterBandStats.Min | QgsRasterBandStats.Max,
                                    layer.extent(), 0)
    low, high = float(stats.minimumValue), float(stats.maximumValue)
    if not all(math.isfinite(x) and x > 0 for x in (low, high)) or low > high:
        raise ValueError('La capa Ccc no contiene valores positivos válidos.')
    # The scale always includes the unchanged climate (1.00). Keep the
    # legend dimensionless, not millimetres, and do not alter any raster cell.
    lower, upper = min(low, 0.99), max(high, 1.01)
    colors = RAMPS[key]
    shader_function = QgsColorRampShader(lower, upper)
    shader_function.setColorRampType(QgsColorRampShader.Interpolated)
    shader_function.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(v, QColor(color), f'{v:.3f}'.replace('.', ','))
        for v, color in zip((lower, 1.0, upper), colors)
    ])
    shader_function.setClip(False)
    shader = QgsRasterShader(lower, upper)
    shader.setRasterShaderFunction(shader_function)
    renderer = QgsSingleBandPseudoColorRenderer(provider, 1, shader)
    renderer.setClassificationMin(lower)
    renderer.setClassificationMax(upper)
    previous = layer.renderer()
    renderer.setOpacity(previous.opacity() if previous is not None
                        and layer.customProperty('HidroCAUMAX/ccc_ramp', '') else .85)
    if previous is not None and layer.customProperty('HidroCAUMAX/hydrology_buffer_band', 0):
        renderer.setAlphaBand(previous.alphaBand())
    layer.setRenderer(renderer)
    layer.setCustomProperty('HidroCAUMAX/ccc_ramp', key)
    layer.triggerRepaint()
