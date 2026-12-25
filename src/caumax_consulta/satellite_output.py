"""Aligned, masked satellite products for one or two observations of a basin."""
from datetime import date, datetime
import json
from pathlib import Path
import tempfile
from uuid import uuid4

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.PyQt.QtGui import QImage

from .satellite_area import SATELLITE_OWNER
from .satellite_stats import summarize, weather_observation
from . import satellite_difference

from .satellite_palettes import DELTA, INDEX, WATER, palette
from .map_canvas import register_layer

NODATA = -9999.
DEFAULT_TOLERANCE = .05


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


def _zones(area, grid, mask, common, indices, delta, cancel, *, direction=1, convention=None):
    # Keep one vector of B−A, basin first, so local threshold changes never need
    # another download or a second full-size raster in the GUI.
    pixel_m2 = abs(grid['gt'][1] * grid['gt'][5])
    summaries, values, emphasis = {}, {}, {}

    def add(label, region):
        if cancel():
            raise InterruptedError()
        summaries[label] = summarize(*indices, region, pixel_m2, DEFAULT_TOLERANCE, direction=direction)
        summaries[label].update(convention or {})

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
                if basin.any():
                    h, w = basin.shape
                    for zone, inside, outside in (('Cuenca', 255, 54), ('Solo buffer', 54, 255)):
                        image, alpha = _image_buffer(w, h, QImage.Format_Grayscale8)
                        alpha.fill(outside)
                        alpha[:, :w][basin] = inside
                        emphasis[zone] = image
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


def _clip(image, index, mask, day, limits=(-1, 1)):
    if index:
        if image.shape != mask.shape:
            raise ValueError('La malla del índice no coincide con la de la cuenca.')
        data = np.array(image, dtype=np.float32, copy=True)
        valid = mask & np.isfinite(data) & (data >= limits[0]) & (data <= limits[1])
        data[~valid] = np.nan
    else:
        if image.shape != (4, *mask.shape) or image.dtype != np.uint8:
            raise ValueError('La imagen recibida no tiene cuatro bandas RGBA en la malla solicitada.')
        data = image.copy()
        valid = mask & (data[3] > 0)
        data[:, ~valid] = 0
    if not valid.any():
        raise ValueError(f'No hay píxeles válidos el {day} en la zona. Prueba otra fecha.')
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


def _image_buffer(width, height, image_format):
    """Write directly into a Qt-owned image, including any grayscale row padding."""
    image = QImage(width, height, image_format)
    if image.isNull():
        raise MemoryError('No hay memoria suficiente para mostrar la imagen de satélite.')
    stride = image.bytesPerLine()
    bits = image.bits()
    bits.setsize(height * stride)
    return image, np.frombuffer(bits, dtype=np.uint8).reshape(height, stride)


def _preview(data, ramp):
    """Keep every output pixel for zoom and bound temporary interpolation arrays."""
    h, w = data.shape[-2:]
    image, pixels = _image_buffer(w, h, QImage.Format_RGBA8888)
    rgba = pixels.reshape(h, w, 4)
    if data.ndim == 3:
        rgba[:] = data.transpose(1, 2, 0)
        return image

    rgba.fill(0)
    stops = [v for v, _ in ramp]
    channels = [[int(colour[i:i+2], 16) for _, colour in ramp] for i in (1, 3, 5)]
    for start in range(0, h, 64):
        block = data[start:start+64]
        target = rgba[start:start+64]
        valid = np.isfinite(block)
        values = block[valid].astype(np.float64, copy=False)
        for channel, colours in enumerate(channels):
            target[..., channel][valid] = np.interp(values, stops, colours)
        target[..., 3][valid] = 255
    return image


def _stamp(value):
    if 'T' in value:
        return datetime.strptime(value, '%Y-%m-%dT%H:%MZ').strftime('%Y-%m-%dT%H:%MZ')
    return date.fromisoformat(value).isoformat()


def download(provider, product, scenes, area, grid, folder, mask_clouds, cancel, progress,
             *, token=None, local_files=None):
    """Write all products in staging. Never overwrite an earlier observation."""
    from . import (satellite_sentinel, satellite_gibs, satellite_ssm, satellite_rainfall,
                   satellite_radar, satellite_opera, satellite_euradclim)
    key = product['id']
    providers = (satellite_sentinel, satellite_gibs, satellite_ssm, satellite_rainfall,
                 satellite_radar, satellite_opera, satellite_euradclim)
    if key not in {p['id'] for module in providers for p in module.PRODUCTS}:
        raise ValueError('Producto de satélite desconocido.')
    days = [_stamp(scene['date']) for scene in scenes]
    names = [day.replace(':', '') for day in days]
    if len(days) not in (1, 2) or len(set(days)) != len(days):
        raise ValueError('Selecciona una fecha o dos fechas diferentes.')
    index = product['kind'] == 'index'
    numeric = index or product['kind'] in ('soil', 'rate')
    numeric_rain = key.startswith(('opera_', 'euradclim_'))
    limits = ((0, float('inf')) if numeric_rain else
              {'soil': (0, 100), 'rate': (0, 200)}.get(product['kind'], (-1, 1)))
    variable = {'soil': 'SSM (%)', 'rate': 'H40B (mm/h)'}.get(
        product['kind'], key.split('_', 1)[-1].upper() if index else 'RGBA')
    if numeric_rain:
        variable = f"{product['label']} ({product['unit']})"
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    mask, coarse = _mask(area.polygon, grid)
    weather = numeric_rain or key == 'h40b' or key.startswith(('gibs_', 'aemet_'))
    basin = mask
    if weather and area.buffer_m:
        basin, coarse = _mask(area.basin_polygon, grid)
        if coarse:
            # A very small basin may only touch pixels whose centres fall
            # outside a narrow buffer. Keep its samples in the clipped image.
            mask |= basin
    cells = int(mask.sum())
    rows, previews = [], []
    fire_pair = key == "s2_nbr" and len(days) == 2
    fire_observations = []
    fire_errors = []
    fire_classification = None
    common = mask.copy()
    indices = []
    stamp = '_'.join([key, *names, uuid4().hex[:8]])
    target = folder / stamp
    base = dict(HIDROCAUMAX_PRODUCT='SATELLITE', PRODUCT_ID=key, BUFFER_M=area.buffer_m,
                SOURCE=product['label'], NOTE=product['note'], VARIABLE=variable,
                MASK_CLOUDS=str(bool(mask_clouds and key.startswith('s2_'))))
    if product.get('credit'):
        base['CREDIT'] = product['credit']
    with tempfile.TemporaryDirectory(dir=folder, prefix='.hc-') as tmp:
        staging = Path(tmp) / 'imagenes'
        staging.mkdir()
        for i, (scene, day) in enumerate(zip(scenes, days)):
            if cancel():
                raise InterruptedError()
            def report(p):
                progress((i * 100 + p * (.4 if fire_pair else 1.)) * .9 / len(scenes))

            if local_files and (key == 's1_ssm' or provider is satellite_euradclim):
                image = provider.fetch_local(key, scene, grid, local_files[i], cancel, report)
            elif key == 's1_ssm' and token:
                image = provider.fetch(key, scene, grid, mask_clouds, cancel, report, token=token)
            else:
                image = provider.fetch(key, scene, grid, mask_clouds, cancel, report)
            if cancel():
                raise InterruptedError()
            data, valid = _clip(image, numeric, mask, day, limits)
            del image
            common &= valid
            if numeric:
                indices.append(data)
            row = dict(day=day, label='AB'[i], file=f'{key}_{names[i]}.tif',
                       valid_pct=100 * int(valid.sum()) / cells, scene=scene.get('detail', ''))
            if weather:
                row['basin'] = weather_observation(key, data, valid, basin, coarse)
            if key == 's2_rgb':
                from .satellite_reading import colour_observation
                row.update(colour_observation(data, valid))
            if key.startswith('aemet_'):
                row['station'] = scene['station']
                row['signal_pct'] = 100 * int(np.count_nonzero(data[3] == 255)) / int(valid.sum())
            if scene.get('items'):
                row['acquisitions'] = [
                    {k: item[k] for k in ('id', 'time', 'tile', 'cloud') if k in item}
                    for item in scene['items'] if isinstance(item, dict)]
            rows.append(row)
            _write(staging / row['file'], grid, data, dict(base, DATE_UTC=day))
            if fire_pair:
                # The standard NBR remains unchanged. The separate strict stack
                # is used only for the fire classification, and clipped to the AOI.
                try:
                    features = satellite_sentinel.fetch_fire(
                        scene, grid, cancel,
                        lambda p: progress((i * 100 + 40 + p * .6) * .9 / len(scenes)))
                    paths = {}
                    for feature_key, feature in features.items():
                        if cancel():
                            raise InterruptedError()
                        feature[~mask] = np.nan
                        feature_name = f'fire_{feature_key}_{names[i]}.tif'
                        _write(staging / feature_name, grid, feature,
                               dict(base, DATE_UTC=day, VARIABLE=feature_key.upper(),
                                    MASK_CLOUDS='True', FIRE_AUXILIARY='True',
                                    FIRE_MASK='SCL_4_5_NATIVE'))
                        paths[feature_key] = feature_name
                    fire_observations.append(dict(day=day, files=paths,
                                                  valid_cells=int(np.isfinite(features['s2_nbr']).sum())))
                    del features
                except (ValueError, RuntimeError, OSError) as error:
                    if cancel():
                        raise InterruptedError() from error
                    fire_errors.append(dict(day=day, reason=str(error)))
                    for feature_key in satellite_sentinel.FIRE_KEYS:
                        (staging / f'fire_{feature_key}_{names[i]}.tif').unlink(missing_ok=True)
                progress((i + 1) * 90. / len(scenes))
            previews.append(_preview(data, palette(key)))
            del data
        progress(92)
        # The map (including B − A) covers the buffer, but meteorological
        # statistics refer exclusively to the watershed on the same grid.
        paired = common & basin if weather else common
        common_cells = int(paired.sum())
        zone_cells = int(basin.sum()) if weather else cells
        stats = dict(valid_pct=100 * common_cells / zone_cells, valid_cells=common_cells,
                     coarse=coarse, cells=zone_cells)
        values, emphasis = {}, {}
        convention = satellite_difference.metadata(key, days)
        direction = satellite_difference.direction(key, days)
        stats.update(convention)
        if key == 'h40b' or numeric_rain:
            for row in rows:
                label = row['label'].lower()
                if row['basin']['valid_cells']:
                    stats['mean_' + label] = row['basin']['mean']
                    stats['peak_' + label] = row['basin']['max']
                    stats['min_' + label] = row['basin']['min']
        elif numeric and common_cells:
            stats['mean_a'] = float(indices[0][common].mean(dtype=np.float64))
            if len(indices) == 2:
                stats['mean_b'] = float(indices[1][common].mean(dtype=np.float64))
        if len(indices) == 2 and common.any():
            delta = indices[0] - indices[1] if direction == -1 else indices[1] - indices[0]
            delta[~common] = np.nan
            if common_cells:
                differences = delta[paired]
                stats['change'] = float(differences.mean(dtype=np.float64))
                if key == 'h40b' or numeric_rain:
                    stats.update(min_change=float(differences.min()), max_change=float(differences.max()))
                del differences
            tag = 'dNBR' if convention else 'B-A'
            name = f'{key}_{tag}_{names[0]}_{names[1]}.tif'
            difference_metadata = dict(base, DATE_A=days[0], DATE_B=days[1],
                VARIABLE=('dNBR (NBR anterior menos NBR posterior)' if convention else
                          'B - A SSM (puntos porcentuales)' if key == 's1_ssm' else 'B - A '+variable))
            if convention:
                difference_metadata.update(DIFFERENCE_ORDER=convention['difference_order'],
                                           DATE_BEFORE=min(days), DATE_AFTER=max(days))
            _write(staging / name, grid, delta, difference_metadata)
            rows.append(dict(file=name, label=satellite_difference.label(stats, 'B − A'), day=' / '.join(days)))
            previews.append(_preview(delta, palette(key, True)))
            progress(96)
            if index and not coarse:
                stats['zones'], values, emphasis = _zones(area, grid, mask, common, indices, delta, cancel, direction=direction, convention=convention)
        manifest = dict(product=key, source=product['label'], attribution=product['note'],
                        buffer_m=area.buffer_m, basin_km2=area.basin_km2, area_km2=area.total_km2,
                        cloud_mask=mask_clouds if key.startswith('s2_') else None,
                        grid=grid, observations=rows, statistics=stats)
        if fire_pair and len(fire_observations) == 2:
            from .satellite_burn_io import classify_observations, export_automatic
            try:
                fire_classification = classify_observations(staging, fire_observations, grid, cancel)
                export_automatic(staging, fire_classification, grid, dict(
                    observations=fire_observations, mask='SCL_4_5_NATIVE', bounds=list(area.bounds)))
            except (ValueError, RuntimeError, OSError) as error:
                if cancel():
                    raise InterruptedError() from error
                fire_classification = None
                fire_errors.append(dict(reason=str(error)))
        if fire_pair:
            manifest['fire'] = dict(observations=fire_observations, errors=fire_errors,
                                    mask='SCL_4_5_NATIVE', bounds=list(area.bounds),
                                    ready=fire_classification is not None)
        (staging / 'consulta.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False,
                                                           allow_nan=False), encoding='utf-8')
        if cancel():
            raise InterruptedError()
        staging.rename(target)
    progress(100)
    return dict(folder=target, rows=rows, previews=previews, stats=stats, grid=grid,
                product=product, boundary=area.boundary, zone_values=values, emphasis=emphasis,
                fire=manifest.get('fire'), fire_classification=fire_classification)


def publish(result, project=None, *, replace_previous=True):
    """Only call from the GUI thread. Prepare every layer before adding a group."""
    from qgis.core import (QgsColorRampShader, QgsProject, QgsRasterLayer, QgsRasterShader,
                           QgsSingleBandPseudoColorRenderer)
    from qgis.PyQt.QtGui import QColor
    from .layer_order import create_result_group
    from .satellite_retention import PRODUCT, retire_previous
    project = project or QgsProject.instance()
    product = result['product']
    layers = []
    for row in result['rows']:
        title = f"{row['label']} · {row['day']} · {product['label']}"
        layer = QgsRasterLayer(str(result['folder'] / row['file']), title, 'gdal')
        if not layer.isValid():
            raise ValueError('QGIS no ha podido abrir ' + row['file'])
        layer.setCustomProperty(SATELLITE_OWNER, result['boundary'])
        layer.setCustomProperty(PRODUCT, product['id'])
        if product['kind'] in ('index', 'soil', 'rate'):
            colors = palette(product['id'], row['label'] not in ('A', 'B'))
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
    group.setCustomProperty(PRODUCT, product['id'])
    try:
        for i, layer in enumerate(layers):
            if not register_layer(project, layer, False):
                raise ValueError('No se pudo incorporar la capa a QGIS.')
            node = group.addLayer(layer)
            node.setItemVisibilityChecked(i == 0)
            node.setExpanded(False)
    except Exception:
        project.removeMapLayers([layer.id() for layer in layers if project.mapLayer(layer.id())])
        if group.parent():
            group.parent().removeChildNode(group)
        raise
    if not replace_previous:
        return group
    try:
        result['replaced'] = retire_previous(project, group, result)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        # The current download is complete even if an old group cannot be removed.
        result['cleanup_warning'] = str(error)
    return group
