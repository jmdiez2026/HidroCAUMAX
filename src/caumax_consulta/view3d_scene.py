"""Self-contained HTML scene for the HidroCAUMAX 5 m grid.

The viewer template adapts the interactive Berrocal example supplied with the
project. Only the renderer is shared. Each scene includes its own elevation
samples, direction codes, georeferencing, metrics and available imagery.
"""
from base64 import b64encode
import csv
from io import BytesIO
import json
import math
from pathlib import Path
import zlib
from zipfile import ZipFile

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QBuffer, QIODevice
from qgis.PyQt.QtGui import QImage

from . import satellite_palettes, view3d_imagery
from .chart_workbook import Chart, Series, Worksheet, write_xlsx_sheets

TEMPLATE = Path(__file__).with_name('assets') / 'view3d.html'
RAMP = ('13465c', '206e70', '398b68', '7ba85f', 'b7c66e', 'e8d486',
        'e2a35f', 'be6c40', 'ae6447', 'deb389', 'fcf1d8')
BREAKS = np.array([0, 20, 35, 55, 80, 105, 130, 150, 160, 167, 180]) / 180


def _pack(array):
    return b64encode(zlib.compress(np.ascontiguousarray(array), 4)).decode('ascii')


def _picture(array, fmt='JPEG', quality=92):
    a = np.ascontiguousarray(array, dtype=np.uint8)
    kind = QImage.Format_RGB888 if a.ndim == 3 else QImage.Format_Grayscale8
    image = QImage(a.data, a.shape[1], a.shape[0], a.strides[0], kind)
    out = QBuffer()
    out.open(QIODevice.WriteOnly)
    if not image.save(out, fmt, quality if fmt == 'JPEG' else -1):
        raise OSError('No se pudo codificar la textura de la vista 3D.')
    return b64encode(bytes(out.data())).decode('ascii')


def _distance(mask, radius):
    """Distances in screen-independent 5 m pixels for sharp lines during zoom."""
    h, w = mask.shape
    mem = gdal.GetDriverByName('MEM')
    src = mem.Create('', w, h, 1, gdal.GDT_Byte)
    dst = mem.Create('', w, h, 1, gdal.GDT_Float32)
    src.GetRasterBand(1).WriteArray(mask)
    if gdal.ComputeProximity(src.GetRasterBand(1), dst.GetRasterBand(1),
                             [f'MAXDIST={radius}', f'NODATA={radius}']) != 0:
        raise ValueError('No se pudieron trazar las líneas sobre el relieve.')
    return dst.ReadAsArray()


def _original_network(folder, ds):
    # Use the network's real CRS and preserve its original 3D geometry on disk.
    path = folder / 'Drenaje_original.gpkg'
    if not path.is_file():
        return None
    network = gdal.OpenEx(str(path), gdal.OF_VECTOR)
    if not network:
        raise OSError('No se pudo leer la copia de la red original.')
    raster = gdal.GetDriverByName('MEM').Create('', ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte)
    raster.SetGeoTransform(ds.GetGeoTransform())
    raster.SetProjection(ds.GetProjection())
    for i in range(network.GetLayerCount()):
        layer = network.GetLayer(i)
        if layer.GetSpatialRef() is None:
            continue
        if gdal.RasterizeLayer(raster, [1], layer, burn_values=[1]) != 0:
            raise OSError('No se pudo proyectar la red original sobre el MDT.')
    lines = raster.ReadAsArray()
    if not lines.any():
        return None
    return _pack(np.minimum(255, np.rint(_distance(lines, 64)*4)).astype(np.uint8))


def _lines(mask, order):
    # R: signed distance to the divide, G: distance to a stream, B: order.
    result = np.zeros((*mask.shape, 3), np.uint8)
    interior = np.pad(mask, 1)
    signed = _distance(~interior, 64)[1:-1, 1:-1] - _distance(interior, 64)[1:-1, 1:-1]
    result[:, :, 0] = np.clip(128 + 2*signed - np.sign(signed), 0, 255)
    del signed, interior
    result[:, :, 1] = np.minimum(255, np.rint(_distance(order > 0, 64)*4))
    result[:, :, 2] = np.minimum(order.astype(np.uint16)*60, 255)
    return result


def _surface(z, mask, low, high, cancel, step=5.):
    """Gradient in metres/metre, illumination from NW and hypsometric palette."""
    height, width = z.shape
    colors = np.array([tuple(bytes.fromhex(c)) for c in RAMP])
    lut = np.stack([np.interp(np.linspace(0, 1, 2048), BREAKS, c) for c in colors.T], axis=1)
    rgb, light = np.empty((height, width, 3), np.uint8), np.empty(z.shape, np.uint8)
    slope_sum = 0.
    for start in range(0, height, 192):
        if cancel():
            raise InterruptedError()
        end = min(start + 192, height)
        prev = max(0, start-1)
        core = slice(start-prev, end-prev)
        dy, dx = np.gradient(z[prev:end+1], step)
        dx, dy = dx[core], dy[core]
        grad2 = dx*dx + dy*dy
        slope_sum += np.sqrt(grad2)[mask[start:end]].sum(dtype=np.float64)
        shine = (.76 + .46*(dx+dy)*2.5) / np.sqrt(1 + 6.25*grad2)
        shade = np.clip(.46 + .74*shine, .4, 1.42)
        light[start:end] = np.rint(170*shade)
        indices = np.clip((z[start:end]-low)*(2047/(high-low)), 0, 2047).astype(np.int32)
        rgb[start:end] = np.clip(lut[indices]*shade[:, :, None], 0, 255)
    return rgb, light, float(slope_sum * 100 / mask.sum())


def _index_mask(mask, rows, cols):
    """Sample the DEM mask at index pixel centres over exactly the same footprint."""
    r = ((np.arange(rows) + .5) * mask.shape[0] / rows).astype(int)
    c = ((np.arange(cols) + .5) * mask.shape[1] / cols).astype(int)
    return mask[np.ix_(r, c)].astype(bool, copy=False)


def _zones(grid, mask):
    # Keep these independent of scene coverage, dates, clouds and missing imagery.
    zones = {}
    for key, step in (('ndvi', 10), ('ndmi', 20)):
        target = view3d_imagery._grid(grid, step)
        rows, cols = target['height'], target['width']
        inside = _index_mask(mask, rows, cols)
        zones[key] = dict(width=cols, height=rows, src=_pack(inside.astype(np.uint8)))
    return zones


def _weather_zone(grid, mask):
    """Weight each coarse pixel by its number of contributing 5 m DEM cells."""
    target = view3d_imagery._grid(grid, 1000)
    rows, cols = target['height'], target['width']
    h, w = mask.shape
    c = ((np.arange(w) + .5) * cols / w).astype(int)
    r = ((np.arange(h) + .5) * rows / h).astype(int)
    weights = np.zeros(rows * cols, dtype='<u4')
    for y in range(0, h, 128):
        indexes = r[y:y+128, None] * cols + c
        weights += np.bincount(indexes[mask[y:y+128]], minlength=weights.size).astype('<u4')
    return dict(width=cols, height=rows, src=_pack(weights))


def _products(layers, zone):
    """Keep H40B instants and daily SSM independent of optical dates."""
    products = {}
    for key, maximum in (('h40b', 200), ('ssm', 100)):
        items = []
        for obs in layers.get('products', {}).get(key, ())[:2]:
            a = obs['values']
            if a.shape != (zone['height'], zone['width']):
                continue
            valid = np.isfinite(a) & (a >= 0) & (a <= maximum)
            if valid.any():
                values = np.full(a.shape, -32768, dtype='<i4')
                values[valid] = np.rint(a[valid] * 1000)
                items.append(dict(date=obs['date'], width=zone['width'], height=zone['height'],
                                  src=_pack(values)))
        products[key] = items
    return products


def _imagery(layers, mask, cancel):
    dates, scenes = [], []
    for row in layers.get('scenes', [])[:2]:
        if cancel():
            raise InterruptedError()
        items = []
        for key in ('infra', 'natural', 'ndvi', 'ndmi', 'nbr'):
            a = row.get(key)
            if a is None:
                items.append(None)
                continue
            rows, cols = a.shape[:2]
            if key in ('infra', 'natural'):
                items.append(dict(src=_picture(a), width=cols, height=rows))
                continue
            inside = _index_mask(mask, rows, cols)
            valid = np.isfinite(a) & (np.abs(a) <= 1.)
            inside &= valid
            if not valid.any():
                items.append(None)
                continue
            encoded = np.full(a.shape, -32768, dtype='<i2')
            encoded[valid] = np.rint(a[valid] * 1000)
            mean = float(a[inside].mean(dtype=np.float64)) if inside.any() else None
            items.append(dict(src=_pack(encoded), width=cols, height=rows, mean=mean))
        if any(items):
            dates.append(row['date'])
            scenes.append(items)
    return dict(ortho=_picture(layers['ortho']) if layers.get('ortho') is not None else None,
                scenes=scenes, dates=dates, years=', '.join(sorted({d[:4] for d in dates})),
                warnings=layers.get('warnings', []))


def _codes(directions, mask, order):
    # Low nibble = clockwise D8 neighbour, zero at the outlet. Flag the
    # network and mark valid terminal cells independently of the direction.
    table = np.zeros(256, np.uint8)
    table[[1, 2, 4, 8, 16, 32, 64, 128]] = np.arange(1, 9)
    codes = table[directions]
    codes[(order > 0) & mask] |= 16
    codes[(directions == 0) & mask] |= 16
    codes[~mask] = 0
    return codes


def _hypso(samples):
    # Strictly above the specified centimetre level, including ties.
    levels, counts = np.unique(samples, return_counts=True)
    over = samples.size - counts.cumsum()
    return [[round(100*int(n)/samples.size, 8), int(z)/100] for n, z in zip(over[::-1], levels[::-1])]


def _tables(folder, data):
    with (folder / 'Curva_hipsometrica.csv').open('x', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(['Superficie por encima (%)', 'Cota (m)', 'Superficie por encima (km²)'])
        for percent, z in data['hypso']:
            writer.writerow([percent, z, round(percent*data['area']/100, 6)])
    with (folder / 'Indicadores.csv').open('x', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(['Indicador', 'Valor', 'Unidad'])
        for label, key, unit in (
                ('Área de la divisoria', 'vectorArea', 'km²'), (f"Área en malla de {data['pixelSizeMetres']:g} m", 'area', 'km²'),
                ('Cota mínima', 'minZ', 'm'), ('Cota máxima', 'maxZ', 'm'), ('Cota media', 'meanZ', 'm'),
                ('Cota de cierre', 'closingZ', 'm'), ('Integral hipsométrica', 'integral', ''),
                ('Pendiente media', 'meanSlope', '%'), ('Longitud de la red D8', 'lengthKm', 'km'),
                ('Tramos D8', 'streams', ''),
                ('Área mínima de inicio de cauce', 'thresholdM2', 'm²')):
            writer.writerow([label, data[key], unit])


def _chart_workbook_templates():
    templates = {}
    for key, title, labels in (
            ('hypso', 'Curva hipsométrica', ('Superficie por encima (%)', 'Cota (m)')),
            ('graph', 'Perfil longitudinal', ('Distancia horizontal (m)', 'Cota (m)'))):
        memory = BytesIO()
        chart = Chart(title, *labels, (Series(title, 0, 1, '277E65'),))
        write_xlsx_sheets(memory, (Worksheet('Datos', labels, [(0., 0.)], (chart,)),))
        with ZipFile(memory) as book:
            templates[key] = {name: book.read(name).decode('utf-8') for name in book.namelist()}
    return json.dumps(templates, ensure_ascii=False, separators=(',', ':'))


def viewer_template():
    """Inline the viewer assets so exported files can be moved and opened offline."""
    text = TEMPLATE.read_text(encoding='utf-8')
    for key, name in (('STYLES', 'satellite.css'), ('PANELS', 'panels.html'),
                      ('CATALOG', 'catalog.js'), ('FETCH', 'fetch.js'),
                      ('IMPORT', 'import.js'), ('STATS', 'stats.js'), ('SATELLITE', 'satellite.js'),
                      ('LAYERS', 'layers.js'), ('CHARTS', 'charts.js')):
        contents = TEMPLATE.with_name('view3d_' + name).read_text(encoding='utf-8')
        text = text.replace('@@VIEW_' + key + '@@', contents)
    return text.replace('@@VIEW_CHART_WORKBOOKS@@', _chart_workbook_templates())


def write_scene(path, dem, hydro, layers, title, outline, vector_area, cancel, progress,
                *, use_outlet_minimum=False):
    ds = gdal.Open(str(dem))
    gt = ds.GetGeoTransform()
    grid = dict(width=ds.RasterXSize, height=ds.RasterYSize, gt=gt, wkt=ds.GetProjection())
    original = _original_network(path.parent, ds)
    z = ds.ReadAsArray().astype(np.float32, copy=False)
    source = ds.GetMetadataItem('MDT_PROVIDER') or 'MDT de la consulta'
    ds = None
    h, w = z.shape
    step = gt[1]
    mask = hydro['mask']
    if (min(w, h) < 2 or mask.shape != z.shape or not mask.any()
            or step not in (0.5, 2., 5., 25.) or gt[1:] != (step, 0., gt[3], 0., -step) or not np.isfinite(z).all()):
        raise ValueError('El terreno y la divisoria deben coincidir en la malla nativa.')
    x0, y0 = gt[0]+step/2, gt[3]-step/2
    low, high = 5*math.floor(float(z.min())/5), 5*math.ceil(float(z.max())/5)
    high = max(low+5, high)
    cm = np.rint(z*100).astype('<i4')
    closing = int(cm[hydro['outlet_rc']])
    samples = cm[mask]
    if use_outlet_minimum:
        # Advanced indexing copies the statistical sample. Terrain, D8 and profile keep native heights.
        np.maximum(samples, closing, out=samples)
    mean = float(samples.mean())/100
    zmin, zmax = int(samples.min())/100, int(samples.max())/100
    data = dict(title=title, w=w, h=h, x0=x0, y0=y0, loZ=low, hiZ=high, pixelSizeMetres=step,
                vectorArea=vector_area / 1e6, area=samples.size * step**2/1e6,
                minZ=zmin, maxZ=zmax, meanZ=mean, closingZ=closing/100, outletMinimum=use_outlet_minimum,
                integral=(mean-zmin)/(zmax-zmin) if zmax > zmin else None,
                lengthKm=float(hydro['stream_length_m'])/1000, streams=int(hydro['stream_count']),
                thresholdM2=int(hydro['threshold'])*step**2,
                method=hydro['method'], source=f'HidroCAUMAX · MDT {step:g} m · '+source,
                outline=outline, path=hydro['path'], outlet=hydro['outlet'])
    metrics = dict(data, maxOrder=int(hydro['order'].max()))
    for k in ('outline', 'path'):
        metrics.pop(k)
    data['original'] = original
    data['reliefRamp'] = [[float(v), '#'+color] for v, color in zip(BREAKS, RAMP)]
    data['hypso'] = _hypso(samples)
    del samples
    cm[:, 1:] -= cm[:, :-1]
    data['elevations'] = _pack(cm)
    del cm
    progress(15)
    data['directions'] = _pack(_codes(hydro['directions'], mask, hydro['order']))
    relief, light, slope = _surface(z, mask, low, high, cancel, step)
    del z
    metrics['meanSlope'] = data['meanSlope'] = slope
    _tables(path.parent / 'Hidrologia', data)
    data['light'] = _picture(light)
    data['relief'] = _picture(relief)
    del light
    progress(45)
    if cancel():
        raise InterruptedError()
    hydro_rgb = _lines(mask, hydro['order'])
    data['hydro'] = _picture(hydro_rgb, 'PNG')
    relief[~mask] = relief[~mask]*.64
    stroke = max(1, max(w, h)//1700)
    relief[hydro_rgb[..., 1] < stroke*4] = [12, 118, 196]
    relief[np.abs(hydro_rgb[..., 0].astype(np.int16)-128) <= stroke*2] = [255, 167, 34]
    row, col = hydro['outlet_rc']
    size = 5*stroke
    relief[max(0,row-size):row+size, max(0,col-size):col+size] = [255, 255, 255]
    data['flat'] = _picture(relief)
    del hydro_rgb, relief
    progress(70)
    data['gridInfo'] = dict(width=w, height=h, gt=gt)
    data['bbox'] = list(view3d_imagery._lonlat(grid))
    data['zones'] = _zones(grid, mask)
    data['weatherZone'] = _weather_zone(grid, mask)
    data['products'] = _products(layers, data['weatherZone'])
    data['palettes'] = dict(h40b=satellite_palettes.RATE, ssm=satellite_palettes.SOIL,
                            nbr=satellite_palettes.INDEX)
    metrics['productDates'] = {k: [item['date'] for item in v] for k, v in data['products'].items()}
    data.update(_imagery(layers, mask, cancel))
    metrics.update(dates=data['dates'], orthophoto=bool(data['ortho']), warnings=data['warnings'])
    before, after = viewer_template().split('@@VIEW_DATA@@')
    if cancel():
        raise InterruptedError()
    with Path(path).open('x', encoding='utf-8', newline='\n') as f:
        f.write(before)
        encoder = json.JSONEncoder(allow_nan=False, separators=(',', ':'), default=lambda n: n.item())
        for part in encoder.iterencode(data):
            f.write(part.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026'))
        f.write(after)
    progress(100)
    return metrics
