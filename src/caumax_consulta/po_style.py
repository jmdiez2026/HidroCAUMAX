"""Auto-adjusted, visually smooth color ramps for clipped P₀ and Pd rasters.

Only the renderer is changed. Source pixels, NoData, CRS and numerical
statistics remain untouched. P₀ is stretched between local valid-data
percentiles 2 and 98; true minimum and maximum are stored separately.
"""
import math

from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsGradientColorRamp, QgsGradientStop, QgsColorRampShader,
                       QgsColorRampLegendNodeSettings, QgsRasterBandStats,
                       QgsRasterShader, QgsSingleBandPseudoColorRenderer)


# Stable keys are used in each QGIS layer's metadata; do not reorder silently.
RAMP_OPTIONS = (
    ('original', 'Gradual automático · Rojo–amarillo–verde',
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

PO_GRADUAL_STOPS = 129
PO_PERCENTILES = (0.02, 0.98)


def ramp_labels():
    return tuple((key, caption) for key, caption, _ in RAMP_OPTIONS)


def _palette(key):
    for code, _, colors in RAMP_OPTIONS:
        if code == key:
            return colors
    raise ValueError('Rampa de colores no reconocida: ' + str(key))


def _auto_po_bounds(provider, extent, low, high):
    """Estimate P₂–P₉₈ from the valid-pixel histogram; fall back safely.

    A bounded sample avoids a full in-memory load of a high-resolution raster.
    Invalid pixels are excluded by QGIS' band histogram. No pixel is modified.
    """
    if high <= low:
        return low, high
    try:
        histogram = provider.histogram(1, 512, low, high, extent, 200000, False)
        counts = [max(0, int(v)) for v in histogram.histogramVector]
        total = sum(counts)
        if len(counts) < 16 or total < 32:
            return low, high

        def percentile(fraction):
            threshold = max(1, total * fraction)
            cumulative = 0
            for index, count in enumerate(counts):
                before = cumulative
                cumulative += count
                if cumulative >= threshold and count:
                    position = min(1.0, max(0.0, (threshold - before) / count))
                    return low + (index + position) * (high - low) / len(counts)
            return high

        bottom = max(low, percentile(PO_PERCENTILES[0]))
        top = min(high, percentile(PO_PERCENTILES[1]))
        # Constant/near-constant coverages cannot be enhanced honestly.
        if (not math.isfinite(bottom) or not math.isfinite(top)
                or top <= bottom or (top - bottom) < (high - low) * 0.001):
            return low, high
        return bottom, top
    except (RuntimeError, ValueError, TypeError, AttributeError):
        return low, high


def _gradient(colors):
    return QgsGradientColorRamp(QColor(colors[0]), QColor(colors[-1]), False,
        [QgsGradientStop(i / (len(colors) - 1), QColor(color))
         for i, color in enumerate(colors[1:-1], 1)])


def apply_raster_style(layer, *, key='original', kind='po'):
    """Apply a cartographic style only, preserving original raster pixels."""
    if kind not in ('po', 'pd'):
        raise ValueError('Solo se admite simbología P₀ o Pd.')
    palette = _palette(key)
    provider = layer.dataProvider()
    stats = provider.bandStatistics(
        1, QgsRasterBandStats.Min | QgsRasterBandStats.Max, layer.extent(), 0)
    true_low, true_high = float(stats.minimumValue), float(stats.maximumValue)
    if not (math.isfinite(true_low) and math.isfinite(true_high)
            and true_low <= true_high):
        raise ValueError('La capa no tiene estadísticas válidas para colorear.')

    low, high = ( _auto_po_bounds(provider, layer.extent(), true_low, true_high)
                  if kind == 'po' else (true_low, true_high))
    maximum = high if high > low else low + max(0.001, abs(low) * 1e-6)
    ramp = _gradient(palette)
    if kind == 'po':
        shader_colors = QgsColorRampShader(low, maximum, ramp,
            QgsColorRampShader.Interpolated, QgsColorRampShader.Continuous)
        shader_colors.setLabelPrecision(2)
        if low == high:
            items = [QgsColorRampShader.ColorRampItem(
                low, QColor(palette[len(palette) // 2]),
                f'{low:.2f}'.replace('.', ','))]
        else:
            items = [
                QgsColorRampShader.ColorRampItem(
                    low + (maximum - low) * index / (PO_GRADUAL_STOPS - 1),
                    ramp.color(index / (PO_GRADUAL_STOPS - 1)),
                    '' if index not in (0, PO_GRADUAL_STOPS - 1)
                    else f'{low + (maximum - low) * index / (PO_GRADUAL_STOPS - 1):.2f}'.replace('.', ','))
                for index in range(PO_GRADUAL_STOPS)]
        shader_colors.setColorRampItemList(items)
        legend = QgsColorRampLegendNodeSettings()
        legend.setUseContinuousLegend(True)
        legend.setMinimumLabel(f'{low:.2f} mm'.replace('.', ','))
        legend.setMaximumLabel(f'{maximum:.2f} mm'.replace('.', ','))
        shader_colors.setLegendSettings(legend)
    else:
        # Keep the existing Pd quantile visualization unchanged.
        shader_colors = QgsColorRampShader(low, maximum, ramp,
            QgsColorRampShader.Interpolated, QgsColorRampShader.Quantile)
        shader_colors.setLabelPrecision(2)
        if low == high:
            shader_colors.setColorRampItemList([
                QgsColorRampShader.ColorRampItem(
                    low, QColor(palette[len(palette) // 2]),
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
    if kind == 'po':
        layer.setCustomProperty('HidroCAUMAX/po_display_range_mm', [low, high])
        layer.setCustomProperty('HidroCAUMAX/po_true_range_mm', [true_low, true_high])
    layer.triggerRepaint()
    return key


def apply_po_style(layer, key='original'):
    return apply_raster_style(layer, key=key, kind='po')


def apply_pd_style(layer, key='contrast'):
    return apply_raster_style(layer, key=key, kind='pd')


def recolor_clipped_layer(path, kind, key, *, project=None):
    """Repaint only a matching loaded P₀/Pd crop; don't touch other layers."""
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
