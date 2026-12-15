"""Aligned, masked satellite products for one or two observations of a basin."""
from datetime import date
import json
from pathlib import Path
import tempfile
from uuid import uuid4

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.PyQt.QtGui import QImage

from .satellite_area import SATELLITE_OWNER
from .satellite_stats import summarize

# Use the same fixed scale on both dates, even if only one image contains a forest.
INDEX = ((-1., '#294277'), (0., '#b17a50'), (.2, '#f2d594'), (.45, '#a9ce79'),
         (.7, '#30965b'), (1., '#06472e'))
WATER = ((-1., '#77361b'), (-.5, '#d58a45'), (0., '#f2eed2'), (.35, '#6bb5b6'),
         (.7, '#226f99'), (1., '#12395e'))
DELTA = ((-2., '#882816'), (-.35, '#c34a24'), (-.1, '#f5ae73'), (0., '#faf9f2'),
         (.1, '#85cdc3'), (.35, '#007d79'), (2., '#003e48'))
BURN_DELTA = tuple((-value, color) for value, color in reversed(DELTA))
NODATA = -9999.
DEFAULT_TOLERANCE = .05


def palette(product, difference=False):
    return DELTA if difference else (WATER if product == 's2_ndmi' else INDEX)


def _mask(polygon, grid):
    """Rasterize in the target projection, without querying any live QGIS layer."""
    crs = osr.SpatialReference()
    crs.ImportFromWkt(grid['wkt'])
    mem = ogr.GetDriverByName('MEM') or ogr.GetDriverByName('Memory')
    source = mem.CreateDataSource('')
    layer = source.CreateLayer('area', crs, ogr.wkbUnknown)
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(ogr.CreateGeometryFromWkb(polygon))
    if layer.CreateFeature(feature) != 0:
        raise ValueError('No se pudo leer el polígono de la divisoria.')
    raster = gdal.GetDriverByName('MEM').Create('', grid['width'], grid['height'], 1, gdal.GDT_Byte)
    raster.SetGeoTransform(grid['gt'])
    raster.SetProjection(grid['wkt'])
    for coarse in (False, True):
        layer.ResetReading()
        options = ['ALL_TOUCHED=TRUE'] if coarse else []
        if gdal.RasterizeLayer(raster, [1], layer, burn_values=[1], options=options) != 0:
            raise ValueError('No se pudo recortar la imagen a la zona de estudio.')
        mask = raster.ReadAsArray().astype(bool)
        if mask.any():
            return mask, coarse
    raise ValueError('La malla de salida no cubre la cuenca.')


def _zones(area, grid, mask, common, indices, delta, cancel):
    # Keep one vector of B−A, basin first, so local threshold changes never need
    # another download or a second full-size raster in the GUI.
    pixel_m2 = abs(grid['gt'][1] * grid['gt'][5])
    summaries, values, emphasis = {}, {}, {}

    def add(label, region):
        if cancel():
            raise InterruptedError()
        summaries[label] = summarize(*indices, region, pixel_m2, DEFAULT_TOLERANCE)

    if not area.buffer_m:
        add('Cuenca', mask)
        values['Cuenca'] = delta[common]
    else:
        basin, coarse = _mask(area.basin_polygon, grid)
        if not coarse:
            basin &= mask
            add('Cuenca', basin)
            if np.any(mask & ~basin):
                add('Solo buffer', mask & ~basin)
                step = _preview_step(mask)
                preview = basin[::step, ::step]
                if preview.any() and not preview.all():
                    h, w = preview.shape
                    for zone, cells in (('Cuenca', preview), ('Solo buffer', ~preview)):
                        alpha = np.where(cells, 255, 54).astype(np.uint8)
                        emphasis[zone] = QImage(alpha.tobytes(), w, h, w, QImage.Format_Grayscale8).copy()
        # Tiny basins without a single pixel centre cannot support area estimates.
        add('Cuenca y buffer', mask)
        if coarse:
            values['Cuenca y buffer'] = delta[common]
        else:
            split = summaries['Cuenca']['valid_cells']
            all_values = np.empty(int(common.sum()), dtype=delta.dtype)
            all_values[:split] = delta[common & basin]
            all_values[split:] = delta[common & ~basin]
            values['Cuenca'] = all_values[:split]
            if 'Solo buffer' in summaries:
                values['Solo buffer'] = all_values[split:]
            values['Cuenca y buffer'] = all_values
    return summaries, values, emphasis


def _clip(image, index, mask, day):
    if index:
        if image.shape != mask.shape:
            raise ValueError('La malla del índice no coincide con la de la cuenca.')
        data = np.array(image, dtype=np.float32, copy=True)
        valid = mask & np.isfinite(data) & (data >= -1) & (data <= 1)
        data[~valid] = np.nan
    else:
        if image.shape != (4, *mask.shape) or image.dtype != np.uint8:
            raise ValueError('La imagen recibida no tiene cuatro bandas RGBA en la malla solicitada.')
        data = image.copy()
        valid = mask & (data[3] > 0)
        data[:, ~valid] = 0
    if not valid.any():
        raise ValueError(f'No hay píxeles válidos el {day} en la zona. Prueba otra fecha o revisa la máscara de nubes.')
    return data, valid


def _write(path, grid, data, metadata):
    index = data.ndim == 2
    options = ['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=3' if index else 'PREDICTOR=2']
    ds = gdal.GetDriverByName('GTiff').Create(str(path), grid['width'], grid['height'],
                                             1 if index else 4,
                                             gdal.GDT_Float32 if index else gdal.GDT_Byte,
                                             options=options)
    if ds is None:
        raise OSError('No se pudo crear el GeoTIFF en la carpeta elegida.')
    ds.SetProjection(grid['wkt'])
    ds.SetGeoTransform(grid['gt'])
    ds.SetMetadata({k: str(v) for k, v in metadata.items()})
    if index:
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(NODATA)
        band.SetDescription(metadata['VARIABLE'])
        if band.WriteArray(np.where(np.isfinite(data), data, np.float32(NODATA))) != 0:
            raise OSError('No se pudo guardar el índice.')
    else:
        for i, ci in enumerate((gdal.GCI_RedBand, gdal.GCI_GreenBand, gdal.GCI_BlueBand, gdal.GCI_AlphaBand)):
            band = ds.GetRasterBand(i + 1)
            band.SetColorInterpretation(ci)
            if band.WriteArray(data[i]) != 0:
                raise OSError('No se pudo guardar la imagen en color.')
    band = None
    ds.FlushCache()
    ds = None
    check = gdal.Open(str(path))
    if check is None or check.RasterCount != (1 if index else 4) or check.GetGeoTransform() != grid['gt']:
        raise OSError('No se pudo verificar el GeoTIFF guardado.')


def _preview_step(data):
    return max(1, (max(data.shape[-2:]) + 1199) // 1200)


def _preview(data, ramp):
    step = _preview_step(data)
    if data.ndim == 3:
        rgba = np.ascontiguousarray(data[:, ::step, ::step].transpose(1, 2, 0))
    else:
        values = data[::step, ::step]
        rgba = np.zeros((*values.shape, 4), dtype=np.uint8)
        valid = np.isfinite(values)
        x = [v for v, _ in ramp]
        for c in range(3):
            y = [int(h[1 + 2*c:3 + 2*c], 16) for _, h in ramp]
            rgba[..., c][valid] = np.interp(values[valid], x, y)
        rgba[..., 3][valid] = 255
    h, w = rgba.shape[:2]
    return QImage(rgba.tobytes(), w, h, 4 * w, QImage.Format_RGBA8888).copy()


def download(provider, product, scenes, area, grid, folder, mask_clouds, cancel, progress):
    """Write all products in staging. Never overwrite an earlier observation."""
    from . import satellite_sentinel, satellite_gibs
    key = product['id']
    if key not in {p['id'] for p in (*satellite_sentinel.PRODUCTS, *satellite_gibs.PRODUCTS)}:
        raise ValueError('Producto de satélite desconocido.')
    days = [date.fromisoformat(scene['date']).isoformat() for scene in scenes]
    if len(days) not in (1, 2) or len(set(days)) != len(days):
        raise ValueError('Selecciona una fecha o dos fechas diferentes.')
    index = product['kind'] == 'index'
    variable = key.split('_', 1)[-1].upper() if index else 'RGBA'
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    mask, coarse = _mask(area.polygon, grid)
    cells = int(mask.sum())
    rows, previews = [], []
    common = mask.copy()
    indices = []
    stamp = '_'.join([key, *days, uuid4().hex[:8]])
    target = folder / stamp
    base = dict(HIDROCAUMAX_PRODUCT='SATELLITE', PRODUCT_ID=key, BUFFER_M=area.buffer_m,
                SOURCE=product['label'], NOTE=product['note'], VARIABLE=variable,
                MASK_CLOUDS=str(bool(mask_clouds and key.startswith('s2_'))))
    with tempfile.TemporaryDirectory(dir=folder, prefix='.hc-') as tmp:
        staging = Path(tmp) / 'imagenes'
        staging.mkdir()
        for i, (scene, day) in enumerate(zip(scenes, days)):
            if cancel():
                raise InterruptedError()
            image = provider.fetch(key, scene, grid, mask_clouds, cancel,
                                   lambda p: progress((i * 100 + p) * .9 / len(scenes)))
            if cancel():
                raise InterruptedError()
            data, valid = _clip(image, index, mask, day)
            del image
            common &= valid
            if index:
                indices.append(data)
            row = dict(day=day, label='AB'[i], file=f'{key}_{day}.tif',
                       valid_pct=100 * int(valid.sum()) / cells, scene=scene.get('detail', ''))
            if scene.get('items'):
                row['acquisitions'] = [
                    {k: item[k] for k in ('id', 'time', 'tile', 'cloud') if k in item}
                    for item in scene['items'] if isinstance(item, dict)]
            rows.append(row)
            _write(staging / row['file'], grid, data, dict(base, DATE_UTC=day))
            previews.append(_preview(data, palette(key)))
            del data
        progress(92)
        common_cells = int(common.sum())
        stats = dict(valid_pct=100 * common_cells / cells, valid_cells=common_cells,
                     coarse=coarse, cells=cells)
        values, emphasis = {}, {}
        if index and common_cells:
            stats['mean_a'] = float(indices[0][common].mean(dtype=np.float64))
            if len(indices) == 2:
                stats['mean_b'] = float(indices[1][common].mean(dtype=np.float64))
                delta = indices[1] - indices[0]
                delta[~common] = np.nan
                stats['change'] = float(delta[common].mean(dtype=np.float64))
                name = f'{key}_B-A_{days[0]}_{days[1]}.tif'
                _write(staging / name, grid, delta, dict(base, DATE_A=days[0], DATE_B=days[1],
                                                       VARIABLE='B - A '+variable))
                rows.append(dict(file=name, label='B − A', day=' / '.join(days)))
                previews.append(_preview(delta, DELTA))
                progress(96)
                if not coarse:
                    stats['zones'], values, emphasis = _zones(area, grid, mask, common, indices, delta, cancel)
                if key == 's2_nbr':
                    # The normal B−A layer and its CSV stay unchanged. Standard dNBR
                    # uses the chronologically earlier NBR minus the later one.
                    pre, post = sorted(days)
                    dnbr = -delta if days[0] == pre else delta
                    name = f'{key}_dNBR_{pre}_{post}.tif'
                    _write(staging / name, grid, dnbr, dict(base, DATE_A=days[0], DATE_B=days[1],
                        PRE_DATE=pre, POST_DATE=post, VARIABLE='dNBR',
                        NOTE='dNBR = NBR de la fecha anterior menos NBR de la fecha posterior. '
                             'Indicador de cambio compatible con quemado; no confirma un incendio.'))
                    rows.append(dict(file=name, label='dNBR', day=f'{pre} / {post}',
                                     pre_date=pre, post_date=post))
                    previews.append(_preview(dnbr, BURN_DELTA))
        manifest = dict(product=key, source=product['label'], attribution=product['note'],
                        buffer_m=area.buffer_m, basin_km2=area.basin_km2, area_km2=area.total_km2,
                        cloud_mask=mask_clouds if key.startswith('s2_') else None,
                        grid=grid, observations=rows, statistics=stats)
        (staging / 'consulta.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False,
                                                           allow_nan=False), encoding='utf-8')
        if cancel():
            raise InterruptedError()
        staging.rename(target)
    progress(100)
    return dict(folder=target, rows=rows, previews=previews, stats=stats,
                product=product, boundary=area.boundary, zone_values=values, emphasis=emphasis)


def publish(result, project=None):
    """Only call from the GUI thread. Prepare every layer before adding a group."""
    from qgis.core import (QgsColorRampShader, QgsProject, QgsRasterLayer, QgsRasterShader,
                           QgsSingleBandPseudoColorRenderer)
    from qgis.PyQt.QtGui import QColor
    from .layer_order import create_result_group
    project = project or QgsProject.instance()
    product = result['product']
    layers = []
    for row in result['rows']:
        title = f"{row['label']} · {row['day']} · {product['label']}"
        layer = QgsRasterLayer(str(result['folder'] / row['file']), title, 'gdal')
        if not layer.isValid():
            raise ValueError('QGIS no ha podido abrir ' + row['file'])
        layer.setCustomProperty(SATELLITE_OWNER, result['boundary'])
        if product['kind'] == 'index':
            colors = BURN_DELTA if row['label'] == 'dNBR' else palette(product['id'], row['label'] == 'B − A')
            shader = QgsColorRampShader()
            shader.setColorRampType(QgsColorRampShader.Interpolated)
            shader.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor(hexcode), f'{v:g}')
                                         for v, hexcode in colors])
            raster_shader = QgsRasterShader()
            raster_shader.setRasterShaderFunction(shader)
            renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, raster_shader)
            renderer.setClassificationMin(colors[0][0])
            renderer.setClassificationMax(colors[-1][0])
            layer.setRenderer(renderer)
        else:
            layer.renderer().setAlphaBand(4)
        layers.append(layer)
    title = 'HidroCAUMAX · Satélite · ' + product['label'] + ' · ' + result['rows'][0]['day']
    if len(result['rows']) > 1:
        title += ' / ' + result['rows'][1]['day']
    group = create_result_group(project, title, 65)
    group.setCustomProperty(SATELLITE_OWNER, result['boundary'])
    try:
        for i, layer in enumerate(layers):
            if not project.addMapLayer(layer, False):
                raise ValueError('No se pudo incorporar la capa a QGIS.')
            node = group.addLayer(layer)
            node.setItemVisibilityChecked(i == 0)
            node.setExpanded(False)
    except Exception:
        project.removeMapLayers([layer.id() for layer in layers if project.mapLayer(layer.id())])
        if group.parent():
            group.parent().removeChildNode(group)
        raise
    return group
