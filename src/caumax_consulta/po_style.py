"""Physically legible color ramps for clipped P₀ and Pd-T rasters.

Only cartographic styling changes. Source pixels, NoData, CRS and numerical
statistics are never modified. P₀ uses local P₂-P₉₈ contrast, with true
extrema recorded; Pd-T is linear in measured millimetres, not quantile-colored.
Old ramp keys remain supported and retain their distinct meanings per kind.
"""
import math

from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsGradientColorRamp, QgsGradientStop, QgsColorRampShader,
                       QgsColorRampLegendNodeSettings, QgsRasterBandStats,
                       QgsRasterShader, QgsSingleBandPseudoColorRenderer)


# Stable IDs are retained for existing QGIS projects and saved applications.
# P₀ and Pd-T use different, restrained cartographic palettes; both run low→high.
# Low P₀ is a SMALLER threshold for runoff, not a smaller precipitation event.
# The colors communicate measured millimetres, not hazard categories.
PO_RAMP_OPTIONS = (
    ('original', 'Hidrológica sobria · arena → salvia → turquesa',
     ('#F4EDDD', '#DDD2B7', '#B4C0AC', '#83A69E', '#457683')),
    ('contrast', 'Umbral claro · marfil → azul petróleo',
     ('#F7F1E3', '#D6DFD2', '#A4C5B9', '#639EA0', '#285F75')),
    ('contrast_max', 'Contraste cartográfico · crema → añil',
     ('#F7F3E6', '#CFDED6', '#9BC5C5', '#6190A9', '#2D5476')),
    ('terrain', 'Terreno natural · arena → olivar',
     ('#F2E8D3', '#D9C6A0', '#B5B18F', '#8A9B79', '#526C55')),
    ('terrain_warm', 'Suelos cálidos · crema → arcilla',
     ('#F7EDDE', '#E6D3B7', '#CCAC86', '#AE805E', '#79563E')),
    ('blue_red', 'Contraste frío–cálido · azul gris → teja',
     ('#E9F0EE', '#D2DDD4', '#C4C8B4', '#B29C7F', '#915E51')),
    ('green_yellow_red', 'Vegetación y suelo · salvia → cobre',
     ('#E4EBDD', '#BECDAE', '#B6B28A', '#C19768', '#8B6049')),
)

PD_RAMP_OPTIONS = (
    ('original', 'Lluvia atlántica · niebla → azul oceánico',
     ('#F2F7F9', '#D7E8ED', '#ACCFDC', '#75A9C0', '#376D8E')),
    ('contrast', 'Azules de lluvia · celeste → azul profundo',
     ('#F2F8FB', '#CCE5F0', '#95C6DD', '#549AB9', '#286386')),
    ('contrast_max', 'Precipitación intensa · hielo → añil',
     ('#F2F7F8', '#BCDBE7', '#7CB9D0', '#497DAA', '#344E84')),
    ('terrain', 'Montaña húmeda · niebla → verde petróleo',
     ('#F0F3EE', '#CFDED8', '#A1C2B9', '#689E9C', '#326D72')),
    ('terrain_warm', 'Lluvia y relieve · marfil → pizarra',
     ('#F6F0DF', '#D9DFDA', '#A9C1C4', '#718FA1', '#455E79')),
    ('blue_red', 'Intensidad cálida · crema → terracota',
     ('#F7F0E3', '#E8D8C6', '#D6B8AA', '#B88A81', '#895A61')),
    ('green_yellow_red', 'Tormenta suave · salvia → teja',
     ('#EDF0E3', '#D0D9C6', '#AEC4B7', '#B0A183', '#936A64')),
)

# Backward-compatible public constant for callers that only knew P₀.
RAMP_OPTIONS = PO_RAMP_OPTIONS
RAMP_DEFAULTS = {'po': 'original', 'pd': 'contrast'}
RAMP_OPACITY = {'po': 0.84, 'pd': 0.90}


def _options(kind):
    if kind == 'po':
        return PO_RAMP_OPTIONS
    if kind == 'pd':
        return PD_RAMP_OPTIONS
    raise ValueError('Tipo de capa hidrológica no reconocido: ' + str(kind))


def ramp_labels(kind='po'):
    """Independent menu labels while preserving the original seven stable IDs."""
    return tuple((key, caption) for key, caption, _ in _options(kind))


def _palette(key, kind='po'):
    for code, _, colors in _options(kind):
        if code == key:
            return colors
    raise ValueError('Rampa de colores no reconocida: ' + str(key))


PO_GRADUAL_STOPS = 129
PO_PERCENTILES = (0.02, 0.98)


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
    palette = _palette(key, kind)
    provider = layer.dataProvider()
    stats = provider.bandStatistics(
        1, QgsRasterBandStats.Min | QgsRasterBandStats.Max, layer.extent(), 0)
    true_low, true_high = float(stats.minimumValue), float(stats.maximumValue)
    if not (math.isfinite(true_low) and math.isfinite(true_high)
            and true_low <= true_high):
        raise ValueError('La capa no tiene estadísticas válidas para colorear.')

    low, high = (_auto_po_bounds(provider, layer.extent(), true_low, true_high)
                 if kind == 'po' else (true_low, true_high))
    maximum = high if high > low else low + max(0.001, abs(low) * 1e-6)
    ramp = _gradient(palette)
    # Both maps are sequential, in millimetres. Quantile-colored Pd-T can
    # exaggerate weak local gradients and does not match the PDF preview.
    shader_colors = QgsColorRampShader(low, maximum, ramp,
        QgsColorRampShader.Interpolated, QgsColorRampShader.Continuous)
    shader_colors.setLabelPrecision(2)
    if low == high:
        # A spatially constant raster never pretends to have five categories.
        items = [QgsColorRampShader.ColorRampItem(
            low, QColor(palette[len(palette) // 2]),
            f'{low:.2f}'.replace('.', ','))]
    else:
        items = [QgsColorRampShader.ColorRampItem(
            low + (maximum - low) * index / (PO_GRADUAL_STOPS - 1),
            ramp.color(index / (PO_GRADUAL_STOPS - 1)),
            '' if index not in (0, PO_GRADUAL_STOPS - 1) else
            f'{low + (maximum - low) * index / (PO_GRADUAL_STOPS - 1):.2f}'.replace('.', ','))
            for index in range(PO_GRADUAL_STOPS)]
    shader_colors.setColorRampItemList(items)
    legend = QgsColorRampLegendNodeSettings()
    legend.setUseContinuousLegend(low != high)
    legend.setMinimumLabel(f'{low:.2f} mm'.replace('.', ','))
    legend.setMaximumLabel(f'{high:.2f} mm'.replace('.', ','))
    shader_colors.setLegendSettings(legend)
    shader_colors.setClip(False)
    shader = QgsRasterShader(low, maximum)
    shader.setRasterShaderFunction(shader_colors)
    renderer = QgsSingleBandPseudoColorRenderer(provider, 1, shader)
    renderer.setClassificationMin(low)
    renderer.setClassificationMax(maximum)
    # Translucency reveals the base terrain; never reset user-adjusted opacity
    # when only changing the color ramp of an existing HidroCAUMAX layer.
    previous = layer.renderer()
    previous_key = layer.customProperty('HidroCAUMAX/ramp_key', '')
    opacity = RAMP_OPACITY[kind]
    if previous_key in {code for code, _, _ in _options(kind)}:
        if previous is not None and callable(getattr(previous, 'opacity', None)):
            opacity = float(previous.opacity())
    renderer.setOpacity(opacity)
    layer.setRenderer(renderer)
    layer.setCustomProperty('HidroCAUMAX/ramp_key', key)
    layer.setCustomProperty('HidroCAUMAX/po_style', key if kind == 'po' else '')
    layer.setCustomProperty('HidroCAUMAX/ramp_kind', kind)
    layer.setCustomProperty('HidroCAUMAX/ramp_display_range_mm', [low, high])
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
