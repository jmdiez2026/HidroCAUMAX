"""Visual-only color ramps for clipped P0 and Pd rasters.

Never changes pixel values, nodata, CRS, original source paths or hydrology.
All styles use the local raster distribution to make subtle spatial contrasts
visible; the legend shows the actual physical P0/Pd values.
"""
import math

from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsGradientColorRamp, QgsGradientStop, QgsColorRampShader,
                       QgsRasterBandStats, QgsRasterShader,
                       QgsSingleBandPseudoColorRenderer)


# Stable keys are used in each QGIS layer's metadata; do not reorder silently.
RAMP_OPTIONS = (
    ('original', 'Original · Rojo–amarillo–verde',
     ('#d7191c', '#fdae61', '#ffffbf', '#a6d96a', '#1a9641')),
    ('contrast', 'Contraste fuerte · Azul–amarillo–rojo',
     ('#173EAB', '#00BDD5', '#FFF45F', '#F77B24', '#A80824')),
    ('contrast_max', 'Contraste máximo · Violeta–cian–rojo',
     ('#311078', '#1569F0', '#24E5C5', '#F6EA3D', '#F21724')),
    ('terrain', 'Realista terreno · Vegetación y relieve',
     ('#17573D', '#65A764', '#CEDA97', '#D6AF73', '#69462E')),
    ('terrain_warm', 'Realista cálido · Ocres y tierras',
     ('#305A39', '#9BA453', '#EBD88A', '#CE8B4F', '#883B23')),
    ('blue_red', 'Azul–rojo · Divergente',
     ('#224AB2', '#67CCEB', '#F8F9F6', '#F2A75B', '#B91236')),
    ('green_yellow_red', 'Verde–amarillo–rojo · Alto contraste',
     ('#006333', '#4EBB52', '#F5F263', '#E57931', '#B0122F')),
)


def ramp_labels():
    return tuple((key, caption) for key, caption, _ in RAMP_OPTIONS)


def _palette(key):
    for code, _, colors in RAMP_OPTIONS:
        if code == key:
            return colors
    raise ValueError('Rampa de colores no reconocida: ' + str(key))


def apply_raster_style(layer, *, key='original', kind='po'):
    """Set a QGIS renderer only; source raster and data remain unchanged."""
    if kind not in ('po', 'pd'):
        raise ValueError('Solo se admite simbología P₀ o Pd.')
    palette = _palette(key)
    provider = layer.dataProvider()
    stats = provider.bandStatistics(
        1, QgsRasterBandStats.Min | QgsRasterBandStats.Max, layer.extent(), 0)
    low, high = float(stats.minimumValue), float(stats.maximumValue)
    if not (math.isfinite(low) and math.isfinite(high) and low <= high):
        raise ValueError('La capa no tiene estadísticas válidas para colorear.')
    # Use the range of the clipped watershed, not a hardcoded global bound.
    maximum = high if high > low else low + max(0.001, abs(low) * 1e-6)
    ramp = QgsGradientColorRamp(QColor(palette[0]), QColor(palette[-1]), False,
            [QgsGradientStop(i / (len(palette) - 1), QColor(color))
             for i, color in enumerate(palette[1:-1], 1)])
    shader_colors = QgsColorRampShader(low, maximum, ramp,
        QgsColorRampShader.Interpolated, QgsColorRampShader.Quantile)
    shader_colors.setLabelPrecision(2)
    if low == high:
        shader_colors.setColorRampItemList([
            QgsColorRampShader.ColorRampItem(low, QColor(palette[len(palette)//2]),
                                             f'{low:.2f}'.replace('.', ','))])
    else:
        shader_colors.classifyColorRamp(16, 1, layer.extent(), provider)
        items = shader_colors.colorRampItemList()
        for item in items:
            item.label = f'{item.value:.2f}'.replace('.', ',')
        shader_colors.setColorRampItemList(items)
    shader_colors.setClip(False)
    shader = QgsRasterShader(low, maximum)
    shader.setRasterShaderFunction(shader_colors)
    renderer = QgsSingleBandPseudoColorRenderer(provider, 1, shader)
    renderer.setClassificationMin(low)
    renderer.setClassificationMax(maximum)
    layer.setRenderer(renderer)
    layer.setCustomProperty('HidroCAUMAX/ramp_key', key)
    layer.setCustomProperty('HidroCAUMAX/po_style', key if kind == 'po' else '')
    layer.triggerRepaint()
    return key


def apply_po_style(layer, key='original'):
    return apply_raster_style(layer, key=key, kind='po')


def apply_pd_style(layer, key='contrast'):
    return apply_raster_style(layer, key=key, kind='pd')


def recolor_clipped_layer(path, kind, key, *, project=None):
    """Repaint only a matching loaded P0/Pd crop; don't touch other layers."""
    from pathlib import Path
    from qgis.core import QgsProject, QgsRasterLayer
    project = project or QgsProject.instance()
    source = Path(path).resolve()
    matches = [layer for layer in project.mapLayers().values()
               if isinstance(layer, QgsRasterLayer) and layer.isValid()
               and layer.customProperty('HidroCAUMAX/hydrology_clipped') == kind
               and Path(layer.source().split('|', 1)[0]).resolve() == source]
    for layer in matches:
        apply_raster_style(layer, key=key, kind=kind)
    return len(matches)
