"""Reference maps use units distinct from Ccc (dimensionless) and Po (mm)."""
import math
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsColorRampShader, QgsRasterBandStats, QgsRasterShader,
                       QgsSingleBandPseudoColorRenderer)

def _style(layer, values, colors, labels):
    shader_function = QgsColorRampShader(values[0],values[-1])
    shader_function.setColorRampType(QgsColorRampShader.Interpolated)
    shader_function.setColorRampItemList([QgsColorRampShader.ColorRampItem(v,QColor(c),label)
                                         for v,c,label in zip(values,colors,labels)])
    shader = QgsRasterShader(values[0],values[-1])
    shader.setRasterShaderFunction(shader_function)
    renderer=QgsSingleBandPseudoColorRenderer(layer.dataProvider(),1,shader)
    renderer.setClassificationMin(values[0]);renderer.setClassificationMax(values[-1])
    layer.setRenderer(renderer)

def style_climate_rate(layer):
    stats=layer.dataProvider().bandStatistics(1,QgsRasterBandStats.Min|QgsRasterBandStats.Max,layer.extent(),0)
    low,high=stats.minimumValue,stats.maximumValue
    if not all(math.isfinite(v) for v in (low,high)) or low>high:
        raise ValueError('Tasa porcentual sin datos válidos.')
    lim=max(1.,abs(low),abs(high))
    values=(-lim,0.,lim)
    _style(layer,values,('#2166ac','#f7f7f7','#b2182b'),[f'{v:g} %' for v in values])

def style_rain_rate(layer):
    values=(0.,.1,1.,5.,15.,40.,80.)
    _style(layer,values,('#ffffff','#c9ebff','#3497c8','#35a456','#fee34a','#f48321','#9d1c71'),
           [f'{v:g} mm/h' for v in values])
