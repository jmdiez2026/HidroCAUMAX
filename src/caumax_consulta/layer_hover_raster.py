"""Read the displayed cell in native layer coordinates. No canvas tool or network I/O."""
import json
import math
import re
from pathlib import Path
from textwrap import wrap

from osgeo import gdal
from qgis.core import QgsPalettedRasterRenderer, QgsRectangle

from .delineation_cleanup import CLIMATE_OWNER, HYPSOMETRIC_SELECTION_OWNER, TERRAIN_RASTER_OWNER
from .internal_po_hover import cell_lines
from .terrain_raster_products import FLOW_DIRECTIONS, LANDFORMS, PRODUCTS


def _number(value):
    """Use Spanish decimals without rounding small curvatures or nonzero rain to zero."""
    if value == 0:
        return '0'
    return (f'{value:.5g}' if abs(value) < .001 else
            f'{value:.4f}'.rstrip('0').rstrip('.')).replace('.', ',')


def _sample(layer, point):
    if not layer.isValid() or layer.providerType() != 'gdal':
        return None
    renderer = layer.renderer()
    extent = layer.extent()
    if (not renderer or renderer.opacity() <= 0 or not extent.contains(point)
            or not layer.width() or not layer.height()):
        return None
    # Ask QGIS to apply the actual opacity, palette, masks and buffer alpha to
    # just this native pixel. An unpainted cell lets the layer below answer.
    dx, dy = layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()
    col = math.floor((point.x() - extent.xMinimum()) / dx)
    row = math.floor((extent.yMaximum() - point.y()) / dy)
    if not (0 <= col < layer.width() and 0 <= row < layer.height()):
        return None
    provider = layer.dataProvider()
    value, valid = provider.sample(point, 1)
    if not valid or not math.isfinite(value):
        return None
    x, y = extent.xMinimum() + col * dx, extent.yMaximum() - row * dy
    rendered = renderer.block(1, QgsRectangle(x, y-dy, x+dx, y), 1, 1)
    if rendered is None or rendered.isEmpty() or (rendered.color(0, 0) >> 24) == 0:
        return None
    return value


def _metadata(layer):
    """Read only local GeoTIFF tags for units and products, including exported rasters."""
    path = Path(layer.source().split('|', 1)[0])
    if (not path.is_absolute() or str(path).startswith(('//', '\\', '/vsi'))
            or path.suffix.lower() not in ('.tif', '.tiff') or not path.is_file()):
        return {}, ''
    ds = gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    if ds is None or not ds.RasterCount:
        return {}, ''
    band = ds.GetRasterBand(1)
    info = {key: ds.GetMetadataItem(key) for key in ('HIDROCAUMAX_PRODUCT', 'FLOW_DIRECTION_ENCODING')}
    info['categories'] = band.GetMetadataItem('HIDROCAUMAX_CATEGORIES')
    info['title'] = band.GetDescription()
    return info, band.GetUnitType() or ''


def _category(layer, value, metadata):
    renderer = layer.renderer()
    if isinstance(renderer, QgsPalettedRasterRenderer):
        for item in renderer.classes():
            if item.value == value and item.label:
                return item.label
    if metadata.get('categories'):
        for code, label, *_ in json.loads(metadata['categories']):
            if code == value:
                return str(label)
    return ''


def _terrain(key, value, unit, metadata, layer):
    number = _number(value)
    if key == 'direction':
        if metadata.get('FLOW_DIRECTION_ENCODING') == 'TAUDEM_D8':
            directions = ('Este', 'Noreste', 'Norte', 'Noroeste', 'Oeste', 'Suroeste', 'Sur', 'Sureste')
            return [f'D8 = {number} · {dict(enumerate(directions, 1)).get(value, "Sin dirección")}']
        return [f'D8 = {number} · {FLOW_DIRECTIONS.get(value, "Sin dirección")}']
    if key == 'geomorphons':
        return [f'Clase {number} · {dict(enumerate(LANDFORMS, 1)).get(value, "Sin clasificar")}']
    if key == 'slope':
        degrees = unit in ('degree', '°', 'º') or (not unit and any(t in layer.name() for t in ('(°)', '(º)')))
        return [f'Pendiente = {number} °' if degrees else f'Pendiente = {number} %']
    if key == 'accumulation':
        return [number + (' celda aportante' if value == 1 else ' celdas aportantes')]
    if key == 'hillshade':
        return [f'Iluminación = {number}']
    return [f'{number} {PRODUCTS[key].unit}']


def _official(layer, value):
    # The CAUMAX_CAPAS originals have no physical units in their GDAL band.
    # Identify them by the official data file or the internal layer key.
    stem = Path(layer.source().split('|', 1)[0]).stem.casefold()
    number = _number(value)
    for name in (stem, layer.name().casefold()):
        match = re.fullmatch(r'(q|flow_|t|rain_)(2|5|10|25|100|500)', name)
        if match:
            period = match[2]
            if match[1] in ('q', 'flow_'):
                # CAUMAX reserves 99999 for estimates under revision.
                return [] if value == 99999 else [f'Qp ({period} años) = {number} m³/s']
            return [f'Pd ({period} años) = {number} mm']
        if name == 'p0':
            return [f'Po = {number} mm']
        if name == 'i1id':
            return [f'I1/Id = {number} (adimensional)']
        if name == 'mdt':
            return [f'Cota = {number} m']
        if name in ('dir', 'flowdirs'):
            return _terrain('direction', value, '', {}, layer)
    return None


def _hydrology(kind, value, period):
    number = _number(value)
    if kind in ('po', 'po500', 'po_internal'):
        return [f'Po = {number} mm']
    if kind == 'pd':
        label = f'Pd ({period} años)' if period else 'Pd'
        return [f'{label} = {number} mm']
    if kind == 'k':
        return [f'I1/Id = {number} (adimensional)']
    if kind == 'r':
        from .basin_erosivity import R_UNITS
        return [f'R = {number} {R_UNITS}']
    if kind == 'ccc':
        return [f'Factor Ccc = {number}', f'Cambio = {_number(round((value - 1) * 100, 5))} %']
    return None


def _describe(layer, point, value, state):
    def prop(name):
        return layer.customProperty('HidroCAUMAX/' + name, '')

    kind = prop('hydrology_clipped') or prop('ramp_kind')
    number = _number(value)
    if kind == 'po_internal':
        return cell_lines(layer, point, state) or [f'Po = {number} mm']
    service = prop('service_id')
    if prop('soil_basin_clip') or service == 'hysogs250m' or prop('layer_id') == 'hydrologic_groups':
        from .map_services import HYSOGS_GROUPS
        group = HYSOGS_GROUPS.get(value)
        if group:
            return [f'Grupo hidrológico {group} · Código {number}']
    if layer.customProperty(HYPSOMETRIC_SELECTION_OWNER, ''):
        return [f'{number} · Celda bajo la altitud seleccionada']
    role = prop('drainage_role')
    if role in ('dem', 'hillshade') or layer.customProperty('hidrocaumax/dem_display_role', ''):
        return [f'Cota = {number} m']
    key = layer.customProperty(TERRAIN_RASTER_OWNER, '')
    if key in PRODUCTS and key != 'slope':
        return _terrain(key, value, '', {}, layer)
    if role == 'directions':
        return _terrain('direction', value, '', {}, layer)
    if service in ('po_clc2000', 'po_caumax_500') or prop('layer_id') == 'runoff_threshold':
        kind = 'po'
    elif service == 'erosivity_r' or prop('r_source_product'):
        kind = 'r'
    elif prop('climate_ccc') or prop('ccc_ramp'):
        kind = 'ccc'
    metadata, unit = ({}, '') if kind else _metadata(layer)
    product = metadata.get('HIDROCAUMAX_PRODUCT')
    if product == 'ELEVATION':
        return [f'Cota = {number} m']
    if product == 'FLOW_DIRECTION':
        key = 'direction'
    if not key and metadata.get('title'):
        key = next((k for k, item in PRODUCTS.items() if item.title == metadata['title']), '')
    if key in PRODUCTS:
        return _terrain(key, value, unit, metadata, layer)
    kind = kind or {
        'PO_BASIN_CLIP': 'po', 'PO_INTERNAL_CLIP': 'po', 'INTERNAL_PO': 'po',
        'PD_BASIN_CLIP': 'pd', 'CCC_CEDEX_FACTOR': 'ccc', 'CCC_BASIN_CLIP': 'ccc',
        'K_BASIN_CLIP': 'k', 'R_BASIN_CLIP': 'r',
    }.get(product)
    result = _hydrology(kind, value, prop('return_period'))
    if result is not None:
        return result
    label = _category(layer, value, metadata)
    climate = layer.customProperty(CLIMATE_OWNER, '')
    if climate:
        from .agroclimate_source import AGROCLIMATE_BY_KEY
        if climate in AGROCLIMATE_BY_KEY:
            unit = unit or AGROCLIMATE_BY_KEY[climate].unit
    elif not product and not service:
        result = _official(layer, value)
        if result is not None:
            return result
    if label and label != number:
        suffix = '' if unit in ('', '1', 'Clase') or unit in label else f' {unit}'
        return [f'Clase {number} · {label}{suffix}']
    if unit == '1':
        unit = '(adimensional)'
    return [f'Valor = {number} {unit}'.rstrip()]


def raster_lines(layer, point, state=None):
    """Plain-text tooltip lines for a visible cell. Point is already in the layer CRS."""
    try:
        value = _sample(layer, point)
        if value is None:
            return []
        if layer.customProperty('HidroCAUMAX/satellite_boundary', ''):
            if layer.bandCount() == 4:
                provider = layer.dataProvider()
                channels = [provider.sample(point, b) for b in (1, 2, 3)]
                if all(ok for _, ok in channels):
                    key = layer.customProperty('HidroCAUMAX/satellite_product_id', '')
                    if key.startswith('aemet_'):
                        from .satellite_radar import category
                        alpha, ok = provider.sample(point, 4)
                        return [category(key, [int(v) for v, _ in channels])] if ok and alpha else []
                    return ['RGB = ' + ', '.join(str(int(v)) for v, _ in channels)]
                return []
            metadata, _ = _metadata(layer)
            return [f"{metadata.get('title') or 'Índice'} = {_number(value)}"]
        lines = _describe(layer, point, value, state)
        if layer.customProperty('HidroCAUMAX/hydrology_clipped', '') == 'po_internal':
            return lines
        return [part for line in lines for part in wrap(' '.join(line.split()), width=55)][:3]
    except (AttributeError, IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError, ArithmeticError):
        # A map tip must never interrupt a query, e.g. if a crop is being removed.
        return []
