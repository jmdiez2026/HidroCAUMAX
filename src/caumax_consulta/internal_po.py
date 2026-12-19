"""Basic SNCZI runoff thresholds on the active DEM grid.

All GDAL handles belong to the calling worker. A second, integer GeoTIFF
records the class of each cell, so changing one Po value never changes a
neighbouring cell with the same threshold but a different land use or soil.
"""
from collections import defaultdict
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
from osgeo import gdal, ogr, osr

from .basin import _geotransform, _open_raster, _read
from .basin_hydrology import (_basin, _check, _pixel, _reference, _result,
                              _surface_area, basin_fingerprint)
from .internal_po_rules import resolve_rule
from .raster_statistics import weighted_summary


_BLOCK = 512
_NODATA = -9999
_SLOPE_NOTE = ('Pendiente local del MDT en % con un entorno de 3 × 3 celdas. '
               'El 3 % se incluye en el tramo superior.')
_GRID_NOTE = ('Uso del suelo ponderado por superficie en la malla MDT; HYSOGs por vecino más próximo. '
              'La malla del MDT no aumenta la resolución de los datos de suelo.')
_MIX_NOTE = ('En las celdas mixtas el Po se pondera por la superficie de cada uso del suelo (CLC o CLC equivalente de SIOSE). '
             'La pendiente y el grupo HYSOGs corresponden a la celda del MDT.')


def _windows(width, height):
    for y in range(0, height, _BLOCK):
        for x in range(0, width, _BLOCK):
            yield x, y, min(_BLOCK, width - x), min(_BLOCK, height - y)


def _origin(gt, x, y):
    return (gt[0] + gt[1] * x, gt[1], 0., gt[3] + gt[5] * y, 0., gt[5])


def _grid(dem, analysis, ref, outline):
    gt = _geotransform(dem, 'MDT')
    if (not ref.IsSame(_reference(dem.GetProjectionRef(), 'El MDT', metric=True))
            or not math.isclose(gt[1], analysis.cell_width)
            or not math.isclose(-gt[5], analysis.cell_height)):
        raise ValueError('El MDT no corresponde a la resolución y al CRS de la cuenca.')
    xmin, xmax, ymin, ymax = outline.GetEnvelope()
    x = max(0, math.floor((xmin - gt[0]) / gt[1]))
    y = max(0, math.floor((ymax - gt[3]) / gt[5]))
    right = min(dem.RasterXSize, math.ceil((xmax - gt[0]) / gt[1]))
    bottom = min(dem.RasterYSize, math.ceil((ymin - gt[3]) / gt[5]))
    if x >= right or y >= bottom:
        raise ValueError('La cuenca queda fuera del MDT.')
    return _origin(gt, x, y), x, y, right - x, bottom - y


def _soil_grid(soil, gt, width, height, wkt):
    _reference(soil.GetProjectionRef(), 'HYSOGs')
    if soil.RasterCount != 1:
        raise ValueError('La capa HYSOGs debe tener una sola banda.')
    bounds = (gt[0], gt[3] + gt[5] * height, gt[0] + gt[1] * width, gt[3])
    grid = gdal.Warp('', soil, format='VRT', width=width, height=height,
                     outputBounds=bounds, dstSRS=wkt, dstNodata=0,
                     resampleAlg='near', errorThreshold=0)
    if grid is None:
        raise ValueError('No se pudo ajustar HYSOGs a la malla del MDT.')
    return grid


def _gradient(z, step):
    """Horn derivative along columns. Use one-sided differences at borders."""
    left, middle, right = z[:, :-2], z[:, 1:-1], z[:, 2:]
    delta = np.where(np.isfinite(left) & np.isfinite(right), (right - left) * .5,
                     np.where(np.isfinite(left), middle - left, right - middle))
    valid = np.isfinite(delta)
    weights = valid[:-2].astype(float) + 2 * valid[1:-1] + valid[2:]
    delta[~valid] = 0.
    slope = (delta[:-2] + 2 * delta[1:-1] + delta[2:]) / step
    return np.divide(slope, weights, out=np.full_like(slope, np.nan), where=weights > 0)


def _slope(dem, x, y, width, height, gt):
    # Read a real one-cell halo, including neighbours outside the basin.
    band = dem.GetRasterBand(1)
    left, top = max(x - 1, 0), max(y - 1, 0)
    right = min(x + width + 1, dem.RasterXSize)
    bottom = min(y + height + 1, dem.RasterYSize)
    window = left, top, right - left, bottom - top
    values = _read(band, *window).astype(np.float64, copy=False)
    if band.GetNoDataValue() is not None:
        values[values == band.GetNoDataValue()] = np.nan
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        values[_read(band.GetMaskBand(), *window) == 0] = np.nan
    if band.GetScale() is not None:
        values *= band.GetScale()
    if band.GetOffset() is not None:
        values += band.GetOffset()
    values[~np.isfinite(values)] = np.nan
    z = np.full((height + 2, width + 2), np.nan)
    i, j = top - y + 1, left - x + 1
    z[i:i + values.shape[0], j:j + values.shape[1]] = values
    slope = 100 * np.hypot(_gradient(z, gt[1]), _gradient(z.T, -gt[5]).T)
    slope[~np.isfinite(z[1:-1, 1:-1])] = np.nan
    return slope


def _vector(ref, polygons):
    # Keep the data source alive rather than returning an unowned OGR layer.
    driver = ogr.GetDriverByName('MEM') or ogr.GetDriverByName('Memory')
    ds = driver.CreateDataSource('')
    layer = ds.CreateLayer('geometrias', srs=ref, geom_type=ogr.wkbUnknown)
    layer.CreateField(ogr.FieldDefn('label', ogr.OFTInteger))
    for label, geometry in polygons:
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetField('label', label)
        feature.SetGeometry(geometry)
        if layer.CreateFeature(feature) != 0:
            raise ValueError('No se pudo preparar la capa vectorial para Po.')
    return ds


def _verify_partition(vector, cancelled):
    """Reject positive-area conflicts even when a whole cell is inside an overlap.

    Identical class duplicates are harmless: the edge overlay unions them.
    Envelope sweep avoids testing pairs whose bounding boxes cannot intersect.
    """
    layer = vector.GetLayer(0)
    shapes = []
    for feature in layer:
        _check(cancelled)
        shape = feature.GetGeometryRef().Clone()
        if not shape.IsValid():
            raise ValueError('El uso del suelo contiene una geometría inválida.')
        if not shape.GetArea() > 0:
            raise ValueError('El uso del suelo contiene una geometría sin superficie.')
        shapes.append((shape.GetEnvelope(), feature.GetField(0), shape))
    shapes.sort(key=lambda item: item[0][0])
    active = []
    for rect, label, shape in shapes:
        _check(cancelled)
        xmin, xmax, ymin, ymax = rect
        active = [item for item in active if item[0][1] > xmin]
        for (bxmin, bxmax, bymin, bymax), other_label, other in active:
            if other_label == label or bymax <= ymin or bymin >= ymax:
                continue
            _check(cancelled)
            intersection = shape.Intersection(other)
            if intersection is None:
                raise ValueError('No se pudo verificar el solape de usos del suelo.')
            if _surface_area(intersection) > 1e-5:
                raise ValueError('Hay polígonos de usos del suelo solapados con clases distintas.')
        active.append((rect, label, shape))


def _burn(vector, gt, width, height, *, touched=False):
    target = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_UInt32)
    layer = vector.GetLayer(0)
    target.SetGeoTransform(gt)
    target.SetProjection(layer.GetSpatialRef().ExportToWkt())
    options = ['ATTRIBUTE=label']
    if touched:
        options.append('ALL_TOUCHED=TRUE')
    if gdal.RasterizeLayer(target, [1], layer, options=options) != 0:
        raise ValueError('No se pudo rasterizar una capa de entrada de Po.')
    return _read(target.GetRasterBand(1))


def _igme_fringe(vector, groups, weights, gt, mask, cancelled):
    """Recover a cut cell whose centre is outside the clipped IGME layer.

    Keep the centre assignment wherever it exists. In the fringe require
    complete valid coverage and a unique largest group by intersected area.
    Unknown units, gaps, ambiguous ties and overlaps remain NoData.
    """
    from .internal_po_mixed import _intersections
    layer = vector.GetLayer(0)
    cell_area = -gt[1] * gt[5]
    try:
        for i, (row, col) in enumerate(zip(*np.nonzero(
                (groups == 0) & (weights > 0) & (weights < cell_area)))):
            if i % 32 == 0:
                _check(cancelled)
            pixel = _pixel(gt, int(col), int(row))
            # Do not fill a genuinely unclassified in-mask centre.
            if mask.Contains(pixel.Centroid()):
                continue
            piece = pixel.Intersection(mask)
            parts = list(_intersections(layer, piece, np.arange(5), set()))
            if not parts:
                continue
            total = math.fsum(area for _, area, _ in parts)
            if not math.isclose(total, weights[row, col], rel_tol=1e-8, abs_tol=1e-5):
                continue
            union = parts[0][2]
            for _, _, geometry in parts[1:]:
                union = union.Union(geometry)
            if not math.isclose(union.GetArea(), total, rel_tol=1e-8, abs_tol=1e-5):
                continue
            order = sorted(parts, key=lambda part: part[1], reverse=True)
            if len(order) == 1 or not math.isclose(order[0][1], order[1][1], rel_tol=1e-8, abs_tol=1e-5):
                groups[row, col] = order[0][0]
    finally:
        layer.SetSpatialFilter(None)


def _aligned(geom, gt):
    """Most delineations follow the grid exactly and need no overlay."""
    if geom.GetGeometryCount():
        return all(_aligned(member, gt) for member in geom)
    previous = None
    for x, y in geom.GetPoints():
        c, r = (x - gt[0]) / gt[1], (y - gt[3]) / gt[5]
        if (abs(c - round(c)) > 1e-8 or abs(r - round(r)) > 1e-8
                or previous and x != previous[0] and y != previous[1]):
            return False
        previous = (x, y)
    return True


class _Weights:
    def __init__(self, basin, ref, gt):
        self.basin = basin
        self.area = -gt[1] * gt[5]
        self.polygon = _vector(ref, [(1, basin)])
        self.edges = None if _aligned(basin, gt) else _vector(ref, [(1, basin.Boundary())])

    def block(self, gt, width, height, cancelled):
        weights = _burn(self.polygon, gt, width, height) * self.area
        if self.edges is not None:
            # Only boundary pixels can have a non-integer share. Interior
            # pixels, holes and fully external cells were handled by GDAL.
            edges = _burn(self.edges, gt, width, height, touched=True)
            for i, (row, col) in enumerate(zip(*np.nonzero(edges))):
                if i % 128 == 0:
                    _check(cancelled)
                overlap = self.basin.Intersection(_pixel(gt, int(col), int(row)))
                weights[row, col] = min(self.area, _surface_area(overlap))
        return weights


class _Classes:
    """Map CLC polygon indices × land slope × effective soil group to rows."""
    def __init__(self, clc, ref, include_buffer, overrides, cancelled):
        source = _reference(clc.crs_wkt, 'CLC2000', metric=True)
        if not ref.IsSame(source):
            raise ValueError('El recorte CLC2000 y la cuenca deben compartir el CRS.')
        self.options = [None]
        self.notes = {}
        identifiers = {}
        fractions = {}

        def features(items):
            for item in items:
                _check(cancelled)
                code = str(item.po_code)
                if code not in identifiers:
                    option = (item.siose_rule if hasattr(item, 'siose_rule')
                              else resolve_rule(code, overrides))
                    identifiers[code] = len(self.options)
                    self.options.append(option)
                    if getattr(item,'fractions',()):
                        fractions[identifiers[code]]=item.fractions
                    if option is None:
                        self.notes[identifiers[code]] = f'CLC {code} sin correspondencia en la tabla SNCZI.'
                    else:
                        notes = [option.note] if option.note else []
                        component_rules = [use for use, _ in getattr(item, 'fractions', ())] or [option]
                        disputed = {use.key.split('-R')[0].split('-N')[0] for use in component_rules}
                        if disputed & {'21100-viveros', '21220'}:
                            notes.append('Atención: SNCZI histórico asigna 0 mm a viveros y otras zonas de irrigación; '
                                         'la 5.2-IC actualizada en 2018 modifica esos valores '
                                         '(BOE-A-2018-7489). Se conserva la tabla SNCZI seleccionada.')
                        if notes:
                            self.notes[identifiers[code]] = ' '.join(notes)
                shape = ogr.CreateGeometryFromWkb(bytes(item.geometry_wkb))
                if shape is None or shape.IsEmpty():
                    raise ValueError('El recorte CLC2000 contiene una geometría vacía.')
                yield identifiers[code], shape

        self.strict = _vector(ref, features(clc.features))
        self.cancelled = cancelled
        _verify_partition(self.strict, cancelled)
        self.edges = _vector(ref, ((1, f.GetGeometryRef().Boundary()) for f in self.strict.GetLayer(0)))
        self.buffer = (_vector(ref, features(clc.buffered_features))
                       if include_buffer and clc.buffered_features else None)
        self.buffer_edges = None
        if self.buffer is not None:
            _verify_partition(self.buffer, cancelled)
            self.buffer_edges = _vector(ref, ((1, f.GetGeometryRef().Boundary())
                                              for f in self.buffer.GetLayer(0)))
        self.observed = set()
        self.audit = bool(getattr(clc,'siose_coverage_audit',False))
        self.last_diagnostics = None
        self.dual = self.missing_slope = self.missing_soil = self.missing_clc = self.conflicting_clc = False
        # 0 is reserved for unclassified pixels in all lookup arrays.
        self.lookup = np.zeros((len(self.options), 3, 5), np.uint32)
        self.labels = [None]
        self.needs_slope = np.zeros(len(self.options), bool)
        known = {}
        for i, option in enumerate(self.options):
            if option is None:
                continue
            self.needs_slope[i] = option.needs_slope
            for index, variant in enumerate((option.flat, option.steep)):
                for group, value in enumerate(variant.values, 1):
                    row = dict(group='ABCD'[group-1], code=option.code, description=option.description,
                               slope=variant.slope, tillage=variant.tillage, po=float(value))
                    key = tuple(row.values())
                    if i in fractions:
                        # SIOSE components share the polygon. These are area shares,
                        # distinct from the spatial fragments in a boundary cell.
                        key += (i,index)
                        row['fractions'] = []
                        for use, share in fractions[i]:
                            band = use.steep if index else use.flat
                            row['fractions'].append(dict(group=row['group'], code=use.code,
                                description=use.description, slope=band.slope, tillage=band.tillage,
                                po=band.values[group-1], share=share))
                    if key not in known:
                        known[key] = len(self.labels)
                        self.labels.append(row)
                    self.lookup[i, index, group] = known[key]
            if not option.needs_slope:
                self.lookup[i, 2] = self.lookup[i, 0]
        self.values = np.array([_NODATA] + [r['po'] for r in self.labels[1:]], np.float32)

    def classify(self, gt, width, height, weights, soil, slope, basin,
                 *, outline=None, outline_weights=None):
        from .internal_po_mixed import mix_cells
        inside = weights > 0
        clc = _burn(self.strict, gt, width, height)
        clc[~inside] = 0
        context = np.zeros_like(inside)
        if self.buffer is not None and outline_weights is not None:
            context = ~inside & (outline_weights > 0)
            clc[context] = _burn(self.buffer, gt, width, height)[context]
        self.observed.update(np.unique(clc[inside]))
        group = np.zeros(clc.shape, np.uint8)
        valid = np.isin(soil, (1, 2, 3, 4))
        dual = np.isin(soil, (11, 12, 13, 14))
        group[valid] = soil[valid]
        group[dual] = 4
        self.dual |= bool(np.any(inside & dual))
        self.missing_soil |= bool(np.any(inside & (group == 0)))
        # Float32 DEMs cannot represent some decimal heights exactly.
        steep = (slope >= 3.) | np.isclose(slope, 3., atol=1e-7, rtol=0.)
        tier = np.where(np.isfinite(slope), steep.astype(np.uint8), 2)
        self.missing_slope |= bool(np.any(inside & self.needs_slope[clc] & (tier == 2)))
        result = self.lookup[clc, tier, group]
        cell_area = -gt[1] * gt[5]
        edges = (_burn(self.edges, gt, width, height, touched=True) != 0) | (inside & (weights < cell_area))
        initial = len(self.labels)
        diagnostics=None
        if self.audit:
            diagnostics=np.zeros(result.shape,np.uint8)
            missing=inside & (result==0)
            diagnostics[missing & (group==0)]=1
            diagnostics[missing & (group>0) & (clc==0)]=3
            diagnostics[missing & (group>0) & (clc>0)]=5
            diagnostics[missing & (group>0) & self.needs_slope[clc] & (tier==2)]=2
        mix_cells(self, gt, weights, edges, tier, group, result, basin, self.cancelled,diagnostics=diagnostics)
        if diagnostics is not None:
            # A boundary mixture can recover a valid cell despite its invalid
            # centre. Conversely, a valid centre can hide a gap.
            diagnostics[(result!=0)|~inside]=0
            diagnostics[inside & (result==0) & (diagnostics==0)]=5
        self.last_diagnostics=diagnostics
        if np.any(context):
            exterior = np.where(context, outline_weights, 0.)
            exterior_edges = ((_burn(self.buffer_edges, gt, width, height, touched=True) != 0)
                              | (context & (exterior < cell_area)))
            mix_cells(self, gt, exterior, exterior_edges, tier, group, result,
                      outline, self.cancelled, vector=self.buffer, analytical=False)
        if len(self.labels) > initial:
            self.values = np.append(self.values, np.array(
                [r['po'] for r in self.labels[initial:]], np.float32))
        self.missing_clc |= bool(np.any(inside & ~edges & (clc == 0)))
        return result

    def warnings(self, soil_method='hysogs'):
        notes = [self.notes[i] for i in sorted(self.observed) if i in self.notes]
        if self.dual:
            notes.append('Los grupos duales de HYSOGs se tratan como D al no constar drenaje artificial.')
        if self.missing_slope:
            notes.append('Hay celdas que necesitan pendiente y carecen de cotas suficientes.')
        if self.missing_soil:
            notes.append('Hay celdas sin un grupo hidrológico válido de ' + ('HYSOGs.' if soil_method=='hysogs' else 'IGME-Permeabilidad.'))
        if self.missing_clc:
            notes.append('Hay celdas sin cobertura completa de usos del suelo.')
        if self.conflicting_clc:
            notes.append('Se excluyen celdas con usos del suelo solapados incompatibles.')
        return list(dict.fromkeys(notes))


class _Totals:
    def __init__(self, labels):
        self.labels = labels
        self.area = np.zeros(len(labels))
        self.edited = defaultdict(float)
        self.covered = 0.
        self.pixels = 0

    def add(self, classes, weights, edits=()):
        if len(self.labels) > len(self.area):
            self.area = np.pad(self.area, (0, len(self.labels) - len(self.area)))
        self.pixels += int(np.count_nonzero(weights))
        self.covered += float(weights.sum())
        for row, col, value in edits:
            label = int(classes[row, col])
            if not label or not math.isfinite(value) or value < 0:
                raise ValueError('Edición de Po inválida o sobre una celda sin datos.')
            if weights[row, col] > 0:
                self.edited[label, float(value)] += weights[row, col]
                weights[row, col] = 0.
        self.area += np.bincount(classes.ravel(), weights=weights.ravel(), minlength=len(self.area))

    def result(self, path, area, notes, soil_method='hysogs'):
        pixels = self.edited.copy()
        for i in np.flatnonzero(self.area[1:]) + 1:
            pixels[i, self.labels[i]['po']] += self.area[i]
        amounts = defaultdict(float)
        mixed = False
        for (i, po), m2 in pixels.items():
            label = self.labels[i]
            if 'parts' in label:
                mixed = True
                for component, fraction, _ in label['parts']:
                    value = self.labels[component]['po'] if po == label['po'] else po
                    amounts[component, value] += m2 * fraction
            else:
                amounts[i, po] += m2
        details = defaultdict(float)
        fields = ('group','code','description','slope','tillage','po')
        for (i,po),m2 in amounts.items():
            label=self.labels[i]
            for part in label.get('fractions') or [label]:
                value=part['po'] if po==label['po'] else po
                details[tuple(part[k] for k in fields[:-1])+(value,)] += m2 * part.get('share',1.)
        rows = [dict(zip(fields,key),area_km2=float(m2/1e6),percent=float(100*m2/area))
                for key,m2 in details.items()]
        rows.sort(key=lambda r: (r['group'], r['code'], r['description'], r['slope'], r['tillage'], r['po']))
        stats = _result(path, area)
        grid_note, mix_note = _GRID_NOTE, _MIX_NOTE
        if soil_method == 'igme':
            grid_note = ('Uso del suelo ponderado por superficie; grupos IGME-Permeabilidad por centro de celda (en bordes sin centro interior, grupo dominante con cobertura completa). '
                         'Mapa de permeabilidad 1:200.000: equivalencia A–D de SIOSE2CN; no aumenta la resolución de origen.')
            mix_note = _MIX_NOTE.replace('HYSOGs', 'IGME-Permeabilidad')
            notes = ['IGME: alta/muy alta → A; media → B; baja → C; muy baja → D. Agua y solapes no clasificados.', *notes]
        if mixed:
            notes = list(dict.fromkeys([mix_note, *notes]))
        stats['notes'] = [_SLOPE_NOTE, *notes] if mixed else [grid_note, _SLOPE_NOTE, *notes]
        valid = math.fsum(amounts.values())
        covered = self.covered
        if math.isclose(covered, area, rel_tol=1e-7, abs_tol=1e-5):
            covered = area
        if math.isclose(valid, area, rel_tol=1e-7, abs_tol=1e-5):
            valid = area
        if covered > area or valid > covered + max(1e-5, covered * 1e-7):
            raise ValueError('Las superficies del Po interno son incompatibles con la divisoria.')
        stats.update(covered_area_m2=covered, coverage_fraction=covered/area, pixel_count=self.pixels,
                     valid_area_m2=valid, valid_fraction=valid/area)
        if valid > 0:
            # The detailed table decomposes mixed cells and SIOSE mosaics.
            # Reject any mismatch between table, valid footprint and raster.
            table_area = math.fsum(details.values())
            table_sum = math.fsum(key[-1] * m2 for key, m2 in details.items())
            raster_sum = math.fsum(po * m2 for (_, po), m2 in pixels.items())
            if (not math.isclose(table_area, valid, rel_tol=1e-7, abs_tol=1e-5)
                    or not math.isclose(table_sum, raster_sum, rel_tol=1e-7, abs_tol=1e-5)):
                raise ValueError('La tabla de usos no reproduce la superficie o el Po del ráster.')
            summary = weighted_summary([po for _, po in pixels], list(pixels.values()))
            stats.update(mean_mm=summary.pop('mean_mm'), statistics=summary,
                         status='ok' if valid == area else 'partial')
        if valid < area:
            message = (f'Po interno disponible en el {100 * valid / area:.2f} % de la cuenca. '
                       'Se excluyen las zonas sin datos.').replace('.', ',', 1)
            stats['notes'].append(message)
            notes = [*notes, message]
        return dict(stats=stats, notes=notes, rows=rows)


def _output(path, gt, width, height, analysis, data_type, nodata, token, *, bands=1):
    ds = gdal.GetDriverByName('GTiff').Create(str(path), width, height, bands, data_type,
        options=['TILED=YES', 'COMPRESS=DEFLATE', 'BIGTIFF=IF_SAFER'])
    if ds is None:
        raise OSError('No se pudo crear el GeoTIFF del Po interno.')
    ds.SetProjection(analysis.crs_wkt)
    ds.SetGeoTransform(gt)
    for band in range(1,bands+1):
        ds.GetRasterBand(band).SetNoDataValue(nodata)
    ds.SetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT', basin_fingerprint(analysis))
    ds.SetMetadataItem('HIDROCAUMAX_PO_ID', token)
    return ds


def _write(directory, analysis, dem_path, soil_path, clc, target, buffer_metres, overrides,
           cancelled, progress, soil_method='hysogs'):
    basin, ref, area = _basin(analysis)
    outline = basin.Buffer(buffer_metres, 16) if buffer_metres else basin
    dem = _open_raster(dem_path, 'MDT')
    gt, x0, y0, width, height = _grid(dem, analysis, ref, outline)
    soil_source = soil = igme_inside = igme_buffer = None
    if soil_method == 'igme':
        from .hydrologic_groups import igme_group
        from .igme_hydrogeology_source import IGME_SOURCE_ID
        if soil_path.source_id != IGME_SOURCE_ID:
            raise ValueError('Se requiere el mapa oficial IGME 1:200.000.')
        if not ref.IsSame(_reference(soil_path.crs_wkt, 'Permeabilidad IGME',metric=True)):
            raise ValueError('El recorte de permeabilidad y el MDT deben compartir CRS.')
        def polygons(features):
            for feature in features:
                _check(cancelled)
                group = igme_group(feature.code,feature.family)
                if group in ('A','B','C','D'):
                    shape = ogr.CreateGeometryFromWkb(bytes(feature.geometry_wkb))
                    if shape is not None and not shape.IsEmpty():
                        yield ord(group)-64, shape
        igme_inside = _vector(ref, polygons(soil_path.features))
        if buffer_metres:
            igme_buffer = _vector(ref, polygons(soil_path.buffered_features))
    elif soil_method == 'hysogs':
        soil_source = _open_raster(soil_path, 'HYSOGs')
        soil = _soil_grid(soil_source, gt, width, height, analysis.crs_wkt)
    else:
        raise ValueError('Criterio de grupos hidrológicos desconocido.')
    # Resolve boundary cells at every grid resolution for CLC and SIOSE.
    # A thin parcel must not disappear merely because it misses pixel centres.
    classes = _Classes(clc, ref, bool(buffer_metres), overrides, cancelled)
    weights = _Weights(basin, ref, gt)
    display_weights = _Weights(outline, ref, gt) if buffer_metres and classes.buffer is not None else None
    totals = _Totals(classes.labels)
    token = uuid4().hex
    source = index = None
    try:
        source = _output(directory / target.name, gt, width, height, analysis, gdal.GDT_Float32, _NODATA, token)
        large = len(classes.labels) > 65535 or (classes.edges is not None and width * height + len(classes.labels) > 65535)
        index = _output(directory / target.with_suffix('.classes.tif').name, gt, width, height,
                        analysis, gdal.GDT_UInt32 if large else gdal.GDT_UInt16, 0, token,
                        bands=2 if classes.audit else 1)
        audit_areas=np.zeros(6,dtype=float)
        if classes.audit:
            index.GetRasterBand(1).SetDescription('Clase P₀')
            index.GetRasterBand(2).SetDescription('Causa principal de celda sin P₀ SIOSE AR')
        source.GetRasterBand(1).SetUnitType('mm')
        source.SetMetadataItem('HIDROCAUMAX_PRODUCT', 'INTERNAL_PO')
        source.SetMetadataItem('HIDROCAUMAX_SOIL_METHOD',soil_method)
        index.SetMetadataItem('HIDROCAUMAX_SOIL_METHOD',soil_method)
        index.SetMetadataItem('HIDROCAUMAX_PRODUCT', 'INTERNAL_PO_CLASSES')
        blocks = math.ceil(width / _BLOCK) * math.ceil(height / _BLOCK)
        for i, (x, y, w, h) in enumerate(_windows(width, height)):
            _check(cancelled)
            transform = _origin(gt, x, y)
            overlap = weights.block(transform, w, h, cancelled)
            slope = _slope(dem, x0+x, y0+y, w, h, gt)
            context = display_weights.block(transform, w, h, cancelled) if display_weights else None
            if soil_method == 'igme':
                groups = _burn(igme_inside, transform,w,h)
                _igme_fringe(igme_inside, groups, overlap, transform, basin, cancelled)
                if igme_buffer is not None and context is not None:
                    outside = overlap == 0
                    exterior = np.where(outside, context, 0.)
                    external_groups = _burn(igme_buffer,transform,w,h)
                    _igme_fringe(igme_buffer, external_groups, exterior, transform, outline, cancelled)
                    groups[outside] = external_groups[outside]
            else:
                groups = _read(soil.GetRasterBand(1), x, y, w, h)
            codes = classes.classify(transform, w, h, overlap, groups, slope, basin,
                                     outline=outline, outline_weights=context)
            if (source.GetRasterBand(1).WriteArray(classes.values[codes], x, y) not in (0, None)
                    or index.GetRasterBand(1).WriteArray(codes, x, y) not in (0, None)):
                raise OSError('Error al escribir un bloque del Po interno.')
            if classes.audit:
                diagnostic=classes.last_diagnostics
                if index.GetRasterBand(2).WriteArray(diagnostic,x,y) not in (0,None):
                    raise OSError('Error al escribir el diagnóstico de cobertura de P₀.')
                audit_areas+=np.bincount(diagnostic.ravel(),weights=overlap.ravel(),minlength=6)
            totals.add(codes, overlap)
            progress(99 * (i+1) / blocks)
        notes = classes.warnings(soil_method)
        if classes.audit:
            from .siose_coverage import CAUSES
            if not math.isclose(float(audit_areas[1:].sum()),float(totals.area[0]),rel_tol=1e-8,abs_tol=1e-5):
                raise ValueError('El diagnóstico no conserva la superficie sin P₀.')
            index.SetMetadataItem('HIDROCAUMAX_SIOSE_COVERAGE_AUDIT',json.dumps(
                {str(k):float(audit_areas[k]) for k in CAUSES}))
            for k,(label,_) in CAUSES.items():
                if audit_areas[k]>0:
                    pct=f'{100*audit_areas[k]/area:.4f}'.replace('.',',')
                    notes.append(f'Diagnóstico SIOSE · {label}: {pct} % de la cuenca.')
        index.SetMetadataItem('HIDROCAUMAX_PO_CLASSES', json.dumps(classes.labels, ensure_ascii=False))
        index.SetMetadataItem('HIDROCAUMAX_PO_NOTES', json.dumps(notes, ensure_ascii=False))
        if source.FlushCache() not in (0, None) or index.FlushCache() not in (0, None):
            raise OSError('No se pudieron guardar los rásteres del Po interno.')
        return totals.result(target, area, notes, soil_method)
    finally:
        source = index = soil = soil_source = dem = None


def compute_internal_po(analysis, dem_path, soil_path, clc, destination, *, buffer_metres=0,
                        overrides=None, cancelled=lambda: False, progress=lambda value: None, soil_method='hysogs'):
    """Write a Po raster and its class index, both on the original DEM grid.

    The output includes the requested context. Only the original analytical
    polygon contributes to the table and statistics. No hydrological correction
    of the thresholds is applied. The caller owns both files upon success.
    """
    _check(cancelled)
    progress(0)
    target = Path(destination).absolute()
    index = target.with_suffix('.classes.tif')
    if not math.isfinite(buffer_metres) or buffer_metres < 0:
        raise ValueError('La anchura de la franja del Po interno no es válida.')
    if (target.suffix.lower() not in ('.tif', '.tiff') or not target.parent.is_dir()
            or any(p.exists() or p.is_symlink() for p in (target, index))):
        raise ValueError('El Po interno requiere un GeoTIFF de destino nuevo.')
    with TemporaryDirectory(dir=target.parent, prefix='.hc-po-') as tmp:
        folder = Path(tmp)
        result = _write(folder, analysis, dem_path, soil_path, clc, target, buffer_metres,
                        overrides, cancelled, progress, soil_method)
        progress(100)
        _check(cancelled)
        # Publish only complete data, never overwrite a file created concurrently.
        publish = os.rename if os.name == 'nt' else os.link
        publish(folder / index.name, index)
        try:
            publish(folder / target.name, target)
        except OSError:
            index.unlink(missing_ok=True)
            raise
    return result


def internal_po_statistics(analysis, source_path, *, overrides=None, cancelled=lambda: False,
                           progress=lambda value: None):
    """Rebuild the grouped table and weighted statistics after changing Po cells.

    Overrides are physical millimetres keyed by (row, column) on the source
    grid, including any edited context pixels. Only basin overlap contributes.
    """
    _check(cancelled)
    source_path = Path(source_path).absolute()
    basin, ref, area = _basin(analysis)
    source = _open_raster(source_path, 'Po interno')
    index = _open_raster(source_path.with_suffix('.classes.tif'), 'clases del Po interno')
    gt = _geotransform(source, 'Po interno')
    token = source.GetMetadataItem('HIDROCAUMAX_PO_ID')
    width, height = source.RasterXSize, source.RasterYSize
    if (not token or token != index.GetMetadataItem('HIDROCAUMAX_PO_ID')
            or gt != index.GetGeoTransform()
            or (width, height) != (index.RasterXSize, index.RasterYSize)
            or any(ds.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT') != basin_fingerprint(analysis)
                   or not ref.IsSame(_reference(ds.GetProjectionRef(), 'Po interno')) for ds in (source, index))):
        raise ValueError('La malla de clases de Po no coincide con la cuenca o con el ráster.')
    labels = json.loads(index.GetMetadataItem('HIDROCAUMAX_PO_CLASSES') or '[]')
    notes = json.loads(index.GetMetadataItem('HIDROCAUMAX_PO_NOTES') or '[]')
    lookup = np.array([_NODATA] + [r['po'] for r in labels[1:]], np.float32)
    weights = _Weights(basin, ref, gt)
    totals = _Totals(labels)
    grouped = defaultdict(list)
    for (row, col), value in (overrides or {}).items():
        if not (0 <= row < height and 0 <= col < width):
            raise ValueError('Hay ediciones fuera de la malla de Po.')
        grouped[row // _BLOCK, col // _BLOCK].append((row % _BLOCK, col % _BLOCK, value))
    blocks = math.ceil(width / _BLOCK) * math.ceil(height / _BLOCK)
    for i, (x, y, w, h) in enumerate(_windows(width, height)):
        _check(cancelled)
        overlap = weights.block(_origin(gt, x, y), w, h, cancelled)
        codes = _read(index.GetRasterBand(1), x, y, w, h)
        if (codes.max() >= len(labels) or not np.array_equal(
                lookup[codes], _read(source.GetRasterBand(1), x, y, w, h))):
            raise ValueError('Han cambiado las clases o los valores del ráster de Po interno.')
        totals.add(codes, overlap, grouped.get((y // _BLOCK, x // _BLOCK), ()))
        progress(100 * (i+1) / blocks)
    _check(cancelled)
    return totals.result(source_path, area, notes, source.GetMetadataItem('HIDROCAUMAX_SOIL_METHOD') or 'hysogs')
