"""Numeric INES rainfall erosivity, downloaded only for the active basin.

The official WCS publishes the continuous ``FactorR`` ImageMosaic, not the
classified ``FactorRNiveles`` map. Its 25 m grid is independent of the MDT.
INES documents R in 10² J cm m⁻² h⁻¹ (annual mean); pixels are kept unchanged.
The generic radiance unit in GeoServer's DescribeCoverage is not an R unit.
"""

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from time import sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

import numpy as np
from osgeo import gdal, ogr, osr


WCS_URL = 'https://iepnb.gob.es/geoserver/INES/wcs'
WCS_COVERAGE = 'INES__FactorR'
SOURCE_LABEL = 'MITECO · INES · Factor R'
SOURCE_UNITS = '10²·J·cm·m⁻²·h⁻¹ (media anual)'
SOURCE_UNIT_ASCII = 'hJ cm m-2 h-1'
SOURCE_PERIOD = 'Inventario 2002–2019; integración nacional 2022'
SOURCE_METADATA_URL = ('https://www.miteco.gob.es/es/biodiversidad/temas/'
                       'inventarios-nacionales/inventario-nacional-erosion-suelos/estado_actual.html')
SOURCE_UNIT_URL = ('https://www.miteco.gob.es/content/dam/miteco/es/biodiversidad/'
    'servicios/banco-datos-naturaleza/1-ines/1memorias/libro_ines_40_segovia_tcm30-153960.pdf')
SOURCE_SERVICE_ID = 'erosivity_r'
SOURCE_LAYER_ID = 'r_factor'
SOURCE_PRODUCT = 'INES_FACTOR_R_SOURCE_SUBSET_V1'

# RectifiedGrid advertised by DescribeCoverage, checked against real GeoTIFF
# subsets. The union includes Península, Baleares and Canarias. Bounds below
# are grid edges, not the slightly different envelope of the source mosaics.
CELL_METRES = 25.0
GRID_LEFT = -1005456.0380122461
GRID_TOP = 4859400.0
GRID_COLUMNS, GRID_ROWS = 85296, 70228
BUFFER_METRES = 1000.0
MAX_SOURCE_CELLS = 8_000_000
_TILE_SIDE = 1024
_TIFF_BLOCK_SIDE = 256
_TIMEOUT = 25
_CHUNK = 65536
RAMP_SCHEME = 'ncl/precip2_17lev'
RAMP_STYLE = 'cpt-city:' + RAMP_SCHEME
# Exact stops from QGIS's cpt-city-qgis-min/ncl/precip2_17lev.svg. Keep a
# portable fallback for QGIS builds without that optional palette collection.
# This is a discrete palette, including its white and black endpoint classes.
PRECIP2_COLORS = ('#ffffff', '#ebf6ff', '#d6e2ff', '#b5c9ff', '#8eb2ff', '#7f96ff',
    '#7285f8', '#6370f8', '#009e1e', '#3cbc3d', '#b3d16e', '#b9f96e', '#fff913',
    '#ffa309', '#e50000', '#bd0000', '#810000', '#000000')
PRECIP2_OFFSETS = (.0556, .1111, .1667, .2222, .2778, .3333, .3889, .4444,
                   .5, .5556, .6111, .6667, .7222, .7778, .8333, .8889, .9444)


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError('Descarga del factor R cancelada.')


def _reference(wkt=None):
    crs = osr.SpatialReference()
    code = crs.ImportFromEPSG(25830) if wkt is None else crs.ImportFromWkt(str(wkt))
    if code != 0:
        raise ValueError('El CRS de la cuenca no es válido para consultar el factor R.')
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


def source_path(query, project):
    """Resolve an explicitly loaded local reference, without network or GDAL I/O.

    The normal national reference uses WCS. Its basin subset is resolved by
    ``ensure_source`` in the worker; a last-used subset is never reused blindly
    for a different basin. The query's CAUMAX source selection is untouched.
    """
    if project is None:
        return ''
    for layer in project.mapLayers().values():
        if (layer.customProperty('HidroCAUMAX/service_id', '') == SOURCE_SERVICE_ID
                and layer.customProperty('HidroCAUMAX/layer_id', '') == SOURCE_LAYER_ID
                and layer.customProperty('HidroCAUMAX/r_source_product', '') == SOURCE_PRODUCT
                and layer.providerType() == 'gdal'):
            path = str(layer.source()).split('|', 1)[0]
            return path if (path and Path(path).suffix.lower() in ('.tif', '.tiff')
                            and Path(path).is_file()) else ''
    return ''


def _source_window(analysis):
    """Project a buffered polygon, then align its envelope to the WCS grid."""
    try:
        geometry = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
        crs = _reference(analysis.crs_wkt)
    except (AttributeError, TypeError, RuntimeError) as error:
        raise ValueError('La cuenca no tiene geometría y CRS válidos para el factor R.') from error
    if (geometry is None or geometry.IsEmpty() or not geometry.IsValid()
            or ogr.GT_Flatten(geometry.GetGeometryType()) not in (ogr.wkbPolygon, ogr.wkbMultiPolygon)):
        raise ValueError('La cuenca del factor R no es un polígono válido.')
    geometry.FlattenTo2D()
    target = _reference()
    if crs.IsProjected() and crs.GetLinearUnits() > 0:
        # Buffer in the basin's metric CRS, including Canary Islands UTM28;
        # do not interpret a metre as a degree in geographic coordinates.
        geometry = geometry.Buffer(BUFFER_METRES / crs.GetLinearUnits(), 16)
        if geometry is None or geometry.IsEmpty():
            raise ValueError('No se pudo preparar la franja de consulta del factor R.')
        geometry.Segmentize(250.0 / crs.GetLinearUnits())
        if not crs.IsSame(target):
            if geometry.Transform(osr.CoordinateTransformation(crs, target)) != 0:
                raise ValueError('No se pudo transformar la cuenca a la malla INES.')
    else:
        geometry.Segmentize(.002)
        if geometry.Transform(osr.CoordinateTransformation(crs, target)) != 0:
            raise ValueError('No se pudo transformar la cuenca a la malla INES.')
        geometry = geometry.Buffer(BUFFER_METRES, 16)
    if geometry is None or geometry.IsEmpty():
        raise ValueError('La cuenca transformada del factor R está vacía.')
    xmin, xmax, ymin, ymax = geometry.GetEnvelope()
    if not all(math.isfinite(value) for value in (xmin, xmax, ymin, ymax)):
        raise ValueError('La extensión de consulta del factor R no es finita.')
    left = max(0, math.floor((xmin - GRID_LEFT) / CELL_METRES))
    right = min(GRID_COLUMNS, math.ceil((xmax - GRID_LEFT) / CELL_METRES))
    top = max(0, math.floor((GRID_TOP - ymax) / CELL_METRES))
    bottom = min(GRID_ROWS, math.ceil((GRID_TOP - ymin) / CELL_METRES))
    if left >= right or top >= bottom:
        raise ValueError('La cuenca queda fuera de la cobertura nacional INES del factor R.')
    if (right - left) * (bottom - top) > MAX_SOURCE_CELLS:
        raise ValueError('La ventana del factor R supera los ocho millones de celdas a 25 m; '
                         'no se descarga ni se remuestrea una malla más gruesa automáticamente.')
    return left, top, right, bottom


def _bounds(window):
    left, top, right, bottom = window
    return (GRID_LEFT + left * CELL_METRES, GRID_TOP - bottom * CELL_METRES,
            GRID_LEFT + right * CELL_METRES, GRID_TOP - top * CELL_METRES)


def _transform(window):
    xmin, _, _, ymax = _bounds(window)
    return xmin, CELL_METRES, 0.0, ymax, 0.0, -CELL_METRES


def coverage_url(window):
    """Request losslessly encoded pixels; no styling or scaling parameters."""
    xmin, ymin, xmax, ymax = _bounds(window)
    return WCS_URL + '?' + urlencode([
        ('service', 'WCS'), ('version', '2.0.1'), ('request', 'GetCoverage'),
        ('coverageId', WCS_COVERAGE), ('format', 'image/tiff'),
        ('subset', f'E({xmin:.9f},{xmax:.9f})'),
        ('subset', f'N({ymin:.9f},{ymax:.9f})'),
        ('geotiff:compression', 'Deflate'), ('geotiff:tiling', 'true'),
        ('geotiff:tilewidth', str(_TIFF_BLOCK_SIDE)),
        ('geotiff:tileheight', str(_TIFF_BLOCK_SIDE))])


def _response_byte_limit(window):
    """Budget whole TIFF blocks, including the padded boundary blocks.

    INES can return an uncompressed tiled image: a valid 521 x 637 Float32
    subset occupies four 512 x 512 blocks (over 4 MiB), not just its requested
    pixels. Explicit 256-pixel blocks and lossless DEFLATE reduce transfers;
    the bound still permits padded uncompressed data and framing overhead.
    Dataset dimensions, type, CRS and grid are validated after the download.
    """
    left, top, right, bottom = window
    block_cols = math.ceil((right - left) / _TIFF_BLOCK_SIDE)
    block_rows = math.ceil((bottom - top) / _TIFF_BLOCK_SIDE)
    return block_cols * block_rows * _TIFF_BLOCK_SIDE ** 2 * 8 + 1048576


def _cache_folder():
    from .storage_layout import results_directory
    return results_directory('R_Fuentes_INES')


def _reference_initial_style(path):
    """Skip QGIS's large automatic contrast sample before our bounded one.

    Disabling LayerOptions.loadDefaultStyle still runs the default contrast
    enhancement. A local default QML without enhancement is the standard
    way to avoid it. It is replaced by the blue renderer before publication,
    affects only this generated descriptor and never changes QgsSettings.
    """
    destination = path.with_suffix('.qml')
    if destination.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    content = ('<!DOCTYPE qgis PUBLIC "http://mrcc.com/qgis.dtd" "SYSTEM">'
        '<qgis version="3.40.0" styleCategories="Symbology"><pipe>'
        '<rasterrenderer type="singlebandgray" grayBand="1" opacity="1" alphaBand="-1">'
        '<contrastEnhancement><minValue>0</minValue><maxValue>1</maxValue>'
        '<algorithm>0</algorithm></contrastEnhancement></rasterrenderer></pipe></qgis>')
    handle, temporary = tempfile.mkstemp(prefix='.r-style-', suffix='.qml', dir=destination.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as stream:
            stream.write(content)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def reference_descriptor():
    """A GDAL WCS source with the verified numerical type declared explicitly.

    QGIS's native WCS provider infers its type from a 6×3 test at the national
    extent's centre. That point is in the sea: INES serves a Byte blank tile,
    which would make that provider truncate real Float32 R values at 255.
    GDAL's documented BandType declaration avoids that inference while still
    requesting only visible WCS windows. No national TIFF is generated here.
    GDAL may append its cached DescribeCoverage to this profile-local XML.
    """
    path = _cache_folder() / 'INES_FactorR_WCS_Float32.xml'
    _reference_initial_style(path)
    fields = {
        'ServiceURL': WCS_URL + '?', 'Version': '2.0.1', 'CoverageName': WCS_COVERAGE,
        'Format': 'image/tiff', 'BandCount': '1', 'BandType': 'Float32', 'NoDataValue': '0',
        'BlockXSize': '512', 'BlockYSize': '512', 'Timeout': str(_TIMEOUT),
        'NoGridAxisSwap': 'TRUE',
    }
    if path.is_file():
        try:
            tree = ET.parse(path).getroot()
            if tree.tag == 'WCS_GDAL' and all(tree.findtext(key) == value for key, value in fields.items()):
                return path
        except (OSError, ET.ParseError):
            pass
    root = ET.Element('WCS_GDAL')
    for key, value in fields.items():
        ET.SubElement(root, key).text = value
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix='.r-wcs-', suffix='.xml', dir=path.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(ET.tostring(root, encoding='utf-8'))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def _cache_path(window):
    identity = json.dumps([SOURCE_PRODUCT, WCS_URL, WCS_COVERAGE, window,
                           GRID_LEFT, GRID_TOP, CELL_METRES], separators=(',', ':'))
    return _cache_folder() / ('R_INES_' + hashlib.sha256(identity.encode()).hexdigest() + '.tif')


def _validate_dataset(dataset, window, *, cached=False):
    left, top, right, bottom = window
    if (dataset is None or dataset.RasterCount != 1
            or (dataset.RasterXSize, dataset.RasterYSize) != (right - left, bottom - top)):
        raise ValueError('El servicio INES no devolvió la ventana numérica solicitada del factor R.')
    band = dataset.GetRasterBand(1)
    if (band.GetNoDataValue() != 0.0 or band.GetScale() not in (None, 1.0)
            or band.GetOffset() not in (None, 0.0)):
        raise ValueError('El factor R de INES ha cambiado de tipo, escala o valor NoData.')
    if band.DataType != gdal.GDT_Float32:
        # GeoServer creates Byte zeros for an entirely empty mosaic window
        # (sea, or outside Spain). Those cells remain NoData. Never accept a
        # non-zero Byte/classified surface as the continuous R source.
        empty = band.ReadAsArray() if not cached and band.DataType == gdal.GDT_Byte else None
        if empty is None or empty.any():
            raise ValueError('El factor R de INES ha cambiado de tipo numérico.')
    actual = dataset.GetGeoTransform(can_return_null=True)
    if actual is None or any(not math.isclose(a, b, rel_tol=0, abs_tol=1e-6)
                             for a, b in zip(actual, _transform(window))):
        raise ValueError('La respuesta del factor R ha alterado la malla nativa de 25 m.')
    crs = dataset.GetSpatialRef()
    if crs is None:
        raise ValueError('La respuesta del factor R no contiene CRS.')
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    if not crs.IsSame(_reference()):
        raise ValueError('La respuesta del factor R no está en el CRS anunciado por INES.')
    if cached and (dataset.GetMetadataItem('HIDROCAUMAX_PRODUCT') != SOURCE_PRODUCT
                   or dataset.GetMetadataItem('HIDROCAUMAX_R_COVERAGE') != WCS_COVERAGE
                   or dataset.GetMetadataItem('HIDROCAUMAX_R_SOURCE_UNITS') != SOURCE_UNITS):
        raise ValueError('La caché del factor R no contiene la procedencia esperada de INES.')


def _cached(path, window):
    if not path.is_file():
        return False
    dataset = None
    try:
        dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
        _validate_dataset(dataset, window, cached=True)
        return True
    except (ValueError, RuntimeError):
        return False
    finally:
        dataset = None


def _download(url, path, max_bytes, cancelled):
    request = Request(url, headers={'Accept': 'image/tiff', 'User-Agent': 'HidroCAUMAX QGIS'})
    for attempt in range(2):
        _check_cancelled(cancelled)
        try:
            with urlopen(request, timeout=_TIMEOUT) as response, path.open('wb') as output:
                total = 0
                while True:
                    _check_cancelled(cancelled)
                    chunk = response.read(_CHUNK)
                    if not chunk:
                        break
                    if total == 0 and chunk[:4] not in (b'II*\x00', b'MM\x00*', b'II+\x00', b'MM\x00+'):
                        raise ValueError('El WCS de INES no devolvió un GeoTIFF numérico del factor R.')
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError('La respuesta del factor R supera el tamaño previsto para la ventana.')
                    output.write(chunk)
                if total < 4:
                    raise ValueError('El WCS de INES devolvió una respuesta vacía del factor R.')
            return
        except OSError as error:
            transient = not isinstance(error, HTTPError) or error.code in (429, 502, 503, 504)
            if attempt or not transient:
                raise RuntimeError(f'No se pudo descargar el factor R del INES ({error}).') from error
            _check_cancelled(cancelled)
            sleep(.25)


def ensure_source(analysis, query=None, *, cancelled=lambda: False, progress=lambda value: None):
    """Return a validated source subset, doing all network and raster I/O here.

    This function belongs in a task. Tiles bound memory and response size;
    publication of the cache is atomic, so cancellation never leaves a usable
    partial source. No MDT resolution, active query parameter or source raster
    is changed. Subsequent requests for the same window work offline.
    """
    _check_cancelled(cancelled)
    window = _source_window(analysis)
    destination = _cache_path(window)
    if _cached(destination, window):
        progress(100.0)
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    left, top, right, bottom = window
    cols, rows = right - left, bottom - top
    count = math.ceil(cols / _TILE_SIDE) * math.ceil(rows / _TILE_SIDE)
    completed = 0
    with tempfile.TemporaryDirectory(prefix='.r-ines-', dir=destination.parent) as folder:
        temporary = Path(folder) / 'source.tif'
        tile_path = Path(folder) / 'tile.tif'
        target = gdal.GetDriverByName('GTiff').Create(str(temporary), cols, rows, 1, gdal.GDT_Float32,
                options=['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=3'])
        if target is None:
            raise OSError('No se pudo crear la caché local del factor R.')
        try:
            target.SetGeoTransform(_transform(window))
            target.SetProjection(_reference().ExportToWkt())
            band = target.GetRasterBand(1)
            band.SetNoDataValue(0.0)
            band.SetUnitType(SOURCE_UNIT_ASCII)
            band.Fill(0.0)
            for y in range(top, bottom, _TILE_SIDE):
                for x in range(left, right, _TILE_SIDE):
                    _check_cancelled(cancelled)
                    tile = (x, y, min(right, x + _TILE_SIDE), min(bottom, y + _TILE_SIDE))
                    _download(coverage_url(tile), tile_path, _response_byte_limit(tile), cancelled)
                    source = gdal.Open(str(tile_path), gdal.GA_ReadOnly)
                    try:
                        _validate_dataset(source, tile)
                        values = source.GetRasterBand(1).ReadAsArray()
                        if values is None:
                            raise ValueError('No se pudieron leer los valores del factor R descargado.')
                        # The mosaic declares NoData=0, but its national
                        # coverage also contains negative missing-data
                        # sentinels (-3 and a Float32 extreme). R cannot be
                        # negative. Normalise only invalid cells to NoData;
                        # all finite positive values retain their precision.
                        values[~np.isfinite(values) | (values < 0)] = 0
                        _check_cancelled(cancelled)
                        band.WriteArray(values, x - left, y - top)
                    finally:
                        source = None
                    completed += 1
                    progress(100.0 * completed / count)
            target.SetMetadata({
                'HIDROCAUMAX_PRODUCT': SOURCE_PRODUCT,
                'HIDROCAUMAX_R_SOURCE_LABEL': SOURCE_LABEL,
                'HIDROCAUMAX_R_SOURCE_UNITS': SOURCE_UNITS,
                'HIDROCAUMAX_R_SOURCE_PERIOD': SOURCE_PERIOD,
                'HIDROCAUMAX_R_SOURCE_URL': WCS_URL,
                'HIDROCAUMAX_R_COVERAGE': WCS_COVERAGE,
                'HIDROCAUMAX_R_SOURCE_METADATA': SOURCE_METADATA_URL,
                'HIDROCAUMAX_R_UNITS_REFERENCE': SOURCE_UNIT_URL + '#page=65',
                'HIDROCAUMAX_R_DOWNLOADED_UTC': datetime.now(timezone.utc).isoformat(),
                'HIDROCAUMAX_R_SOURCE_WINDOW': json.dumps(window),
                'HIDROCAUMAX_R_SOURCE_BUFFER_M': str(BUFFER_METRES),
                'HIDROCAUMAX_R_SOURCE_NODATA': '0; negative and non-finite source cells excluded',
                'HIDROCAUMAX_R_ATTRIBUTION': 'Ministerio para la Transición Ecológica y el Reto Demográfico · INES',
                'HIDROCAUMAX_R_ACCESS': 'WCS: Fees=NONE; AccessConstraints=NONE; citar fuente y fecha.',
            })
            target.FlushCache()
        finally:
            band = target = None
        _check_cancelled(cancelled)
        if not _cached(temporary, window):
            raise ValueError('No se pudo validar la caché descargada del factor R.')
        # Concurrent basin windows may finish together; never replace an
        # already validated copy that another reader is using on Windows.
        if not _cached(destination, window):
            os.replace(temporary, destination)
    return destination


def source_metadata(path):
    """Read provenance only; unknown local files never acquire an INES label."""
    dataset = gdal.Open(str(path), gdal.GA_ReadOnly) if path else None
    if dataset is None:
        return {'source_units': '', 'source_label': ''}
    try:
        return {
            'source_units': dataset.GetMetadataItem('HIDROCAUMAX_R_SOURCE_UNITS')
                            or dataset.GetRasterBand(1).GetUnitType() or '',
            'source_label': dataset.GetMetadataItem('HIDROCAUMAX_R_SOURCE_LABEL') or 'Factor R · Fuente local',
            'source_period': dataset.GetMetadataItem('HIDROCAUMAX_R_SOURCE_PERIOD') or '',
            'source_url': dataset.GetMetadataItem('HIDROCAUMAX_R_SOURCE_URL') or '',
        }
    finally:
        dataset = None


def _erosivity_color_ramp():
    from qgis.PyQt.QtGui import QColor
    from qgis.core import QgsCptCityColorRamp, QgsGradientColorRamp, QgsGradientStop

    ramp = QgsCptCityColorRamp(RAMP_SCHEME, '')
    if ramp.count() > 2:
        return ramp
    return QgsGradientColorRamp(QColor(PRECIP2_COLORS[0]), QColor(PRECIP2_COLORS[-1]), True,
        [QgsGradientStop(offset, QColor(color))
         for offset, color in zip(PRECIP2_OFFSETS, PRECIP2_COLORS[1:])])


def upgrade_legacy_erosivity_style(layer):
    """Refresh an owned older blue R layer using its saved display range."""
    if layer.customProperty('HidroCAUMAX/r_style', '') != 'blue-continuous-v1':
        return False
    limits = layer.customProperty('HidroCAUMAX/r_display_range', None)
    if not isinstance(limits, (tuple, list)) or len(limits) != 2:
        return False
    sampled = layer.customProperty('HidroCAUMAX/r_display_range_sampled', False)
    try:
        apply_erosivity_style(layer, limits=limits)
    except (AttributeError, TypeError, ValueError, RuntimeError):
        return False
    layer.setCustomProperty('HidroCAUMAX/r_display_range_sampled', sampled)
    return True


def apply_erosivity_style(layer, *, limits=None):
    """Exact cpt-city precip2_17lev palette, without changing numeric pixels.

    Basin callers pass their already computed extrema, avoiding raster reads
    on the GUI thread. Reference preparation runs in its worker and obtains
    a bounded 10,000-cell sample of the national WCS for its display range.
    """
    from qgis.core import (QgsColorRampLegendNodeSettings, QgsColorRampShader,
        QgsRasterBandStats, QgsRasterRange, QgsRasterShader,
        QgsRectangle, QgsSingleBandPseudoColorRenderer)

    provider = layer.dataProvider()
    # INES also exposes negative mosaic sentinels despite declaring only
    # NoData=0. Mask the physically invalid range without hiding a valid
    # edited R=0 in a basin crop, whose NoData is independently -9999.
    no_data = list(provider.userNoDataValues(1))
    negative_min, negative_max = -sys.float_info.max, -sys.float_info.min
    if not any(item.min() == negative_min and item.max() == negative_max for item in no_data):
        no_data.append(QgsRasterRange(negative_min, negative_max))
    provider.setUserNoDataValue(1, no_data)
    sampled = limits is None
    if limits is None:
        stats = provider.bandStatistics(1, QgsRasterBandStats.Min | QgsRasterBandStats.Max,
                                        QgsRectangle(), 10000)
        limits = stats.minimumValue, stats.maximumValue
    try:
        low, high = map(float, limits)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('La rampa del factor R requiere sus límites numéricos.') from error
    if not (math.isfinite(low) and math.isfinite(high) and 0 <= low <= high):
        raise ValueError('No hay valores válidos del factor R para crear su rampa.')
    maximum = high if high > low else low + max(.001, abs(low) * 1e-6)
    ramp = _erosivity_color_ramp()
    count = ramp.count()
    middle = ramp.color(.5)
    colors = QgsColorRampShader(low, maximum, ramp, QgsColorRampShader.Discrete,
                                QgsColorRampShader.Continuous)
    if high > low:
        # QGIS uses the original cpt-city stop positions and keeps its step
        # boundaries instead of inventing an interpolated rainbow gradient.
        colors.classifyColorRamp(count - 1)
        items = colors.colorRampItemList()
        for item in items:
            value = item.value if math.isfinite(item.value) else high
            item.label = f'{value:.2f}'.replace('.', ',')
        colors.setColorRampItemList(items)
    else:
        colors.setColorRampItemList([
            QgsColorRampShader.ColorRampItem(low, middle, f'{low:.2f}'.replace('.', ','))])
    colors.setClip(False)
    legend = QgsColorRampLegendNodeSettings()
    legend.setUseContinuousLegend(False)
    legend.setMinimumLabel(f'{low:.2f}'.replace('.', ','))
    legend.setMaximumLabel(f'{high:.2f}'.replace('.', ','))
    colors.setLegendSettings(legend)
    shader = QgsRasterShader(low, maximum)
    shader.setRasterShaderFunction(colors)
    renderer = QgsSingleBandPseudoColorRenderer(provider, 1, shader)
    renderer.setClassificationMin(low)
    renderer.setClassificationMax(maximum)
    previous = layer.renderer()
    if previous is not None:
        renderer.setOpacity(previous.opacity())
    layer.setRenderer(renderer)
    layer.setCustomProperty('HidroCAUMAX/r_style', RAMP_STYLE)
    layer.setCustomProperty('HidroCAUMAX/r_display_range', [low, high])
    layer.setCustomProperty('HidroCAUMAX/r_display_range_sampled', sampled)
    layer.triggerRepaint()
