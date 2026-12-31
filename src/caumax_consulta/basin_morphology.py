"""Basin dimensions, weighted terrain distributions and a thresholded D8 network.

The calculation owns its raster handles. No Qt/QGIS objects cross the worker
boundary. All distances and areas are measured in the active metric grid.
"""
from dataclasses import dataclass
from decimal import Decimal
import math

import numpy as np
from osgeo import ogr

from . import basin as b
from .dem_provider import _reference
from .drainage_threshold import (DENSITY_PFAFSTETTER, DENSITY_RECOMMENDED,
                                 drainage_density_threshold, recommended_threshold)
from .flow_animation_data import _band_data, _flow_tree
from .grid import cell_at_point
from .hypsometry_distribution import altitude_edges
from .morphology_threshold import ThresholdSamples, threshold_result
from .outlet_hypsometry import OUTLET_HYPSOMETRY, build_outlet_hypsometry
from .terrain import _dem_halo, _terrain_fields
from .terrain_surface import surface_window


MAX_INTERVALS = 4096


@dataclass(frozen=True)
class ContinuousStatistics:
    mean: float
    median: float
    minimum: float
    maximum: float
    p25: float
    p90: float


@dataclass
class Distribution:
    name: str
    unit: str
    edges: np.ndarray
    area: np.ndarray
    valid_m2: float
    mean: float
    deviation: float
    image: np.ndarray
    width: float = 0.
    minimum: float = None
    maximum: float = None
    statistics: ContinuousStatistics = None
    samples: ThresholdSamples = None


@dataclass
class Morphology:
    extent: tuple
    outline: tuple
    course: tuple
    origin: tuple
    far: tuple
    high: tuple
    outlet: tuple
    sections: list
    widest: int
    dimensions: list
    distributions: list
    orders: list
    threshold: float
    connected: float
    area: float
    network: np.ndarray
    note: str
    terrain: object = None
    elevations: np.ndarray = None
    official: object = None
    geomorphons: object = None
    section_statistics: ContinuousStatistics = None
    outlet_hypsometry: dict = None


def hypsometric_curve(data, analysis):
    adjusted = getattr(data, 'outlet_hypsometry', None)
    if adjusted is not None:
        return adjusted['curve']
    return analysis.diagnostics.get('hypsometric_curve') or {}


def hypsometric_statistics(data):
    field = data.distributions[0]
    adjusted = getattr(data, 'outlet_hypsometry', None)
    if adjusted is None:
        return field.statistics
    curve = adjusted['curve']
    p90, p25 = np.interp((.10, .75), curve['fraction'], curve['elevation_m'])
    return ContinuousStatistics(adjusted['zmean_m'], adjusted['zmedian_m'],
                                curve['zmin_m'], curve['zmax_m'], float(p25), float(p90))


def _rings(geometry):
    if ogr.GT_Flatten(geometry.GetGeometryType()) == ogr.wkbPolygon:
        for i in range(geometry.GetGeometryCount()):
            yield np.asarray(geometry.GetGeometryRef(i).GetPoints(), dtype=float)[:, :2]
    elif ogr.GT_Flatten(geometry.GetGeometryType()) == ogr.wkbMultiPolygon:
        for i in range(geometry.GetGeometryCount()):
            yield from _rings(geometry.GetGeometryRef(i))
    else:
        raise ValueError('Se necesita una divisoria poligonal.')


def _dimensions(rings, origin, cancelled):
    """Longest ray from the lowest cell and continuous perpendicular sections.

    Intersections alternate inside/outside, including islands and inner rings.
    Retain the longest single interval. Sampling includes limit positions next
    to vertices for modest contours and uses an even grid on large boundaries.
    """
    points = np.concatenate(rings)
    vectors = points-origin
    axis = vectors[np.argmax(np.einsum('ij,ij->i', vectors, vectors))]
    length = float(np.linalg.norm(axis))
    if not length > 0:
        raise ValueError('La longitud de la cuenca es nula.')
    along = axis/length
    across = np.array([-along[1], along[0]])
    rotation = np.column_stack((along, across))
    rotated = [(ring-origin) @ rotation for ring in rings]
    a = np.concatenate([r[:-1] for r in rotated])
    z = np.concatenate([r[1:] for r in rotated])
    left, right = np.minimum(a[:,0], z[:,0]), np.maximum(a[:,0], z[:,0])
    step = (right.max()-left.min())/240
    stations = np.linspace(left.min()+step/2, right.max()-step/2, 240)
    if len(a) < 400:
        eps = max(1e-8, length*1e-9)
        stations = np.unique(np.concatenate((stations, a[:,0]-eps, a[:,0]+eps)))
    sections = []
    for position in stations:
        b._check_cancel(cancelled)
        take = (left <= position) & (right > position)
        if not np.any(take):
            continue
        start, end = a[take], z[take]
        cuts = np.sort(start[:,1] + (position-start[:,0]) *
                       (end[:,1]-start[:,1])/(end[:,0]-start[:,0]))
        if cuts.size % 2:
            raise ValueError('No se puede medir una sección continua de la divisoria.')
        widths = cuts[1::2]-cuts[::2]
        i = int(np.argmax(widths))
        base = origin+position*along
        sections.append((float(position), float(widths[i]),
                         tuple(base+cuts[2*i]*across), tuple(base+cuts[2*i+1]*across)))
    if not sections:
        raise ValueError('Faltan secciones perpendiculares válidas.')
    index = max(range(len(sections)), key=lambda i:sections[i][1])
    return tuple(origin+axis), length, sections, index


def distribution_edges(low, high, width=0.):
    """Keep automatic classes or enclose the observed range in whole multiples.

    Construct the limits in decimal so 0.3 is on the 0.3 boundary of a 0.1
    grid. Like numpy.histogram, the last interval includes its upper limit.
    """
    if not (math.isfinite(low) and math.isfinite(high) and low <= high):
        raise ValueError('El rango de la distribución no es válido.')
    if width == 0:
        return np.linspace(low,high,13) if high > low else np.array([low,low])
    if not math.isfinite(width) or width < 0:
        raise ValueError('La amplitud debe ser positiva o cero para usar el modo automático.')
    step = Decimal(str(width))
    start = math.floor(Decimal(str(low))/step)
    stop = max(start+1,math.ceil(Decimal(str(high))/step))
    if stop-start > MAX_INTERVALS:
        raise ValueError(f'La amplitud genera más de {MAX_INTERVALS} intervalos. '
                         'Elige una amplitud mayor o usa el modo automático.')
    edges = np.array([float(i*step) for i in range(start,stop+1)])
    if not np.isfinite(edges).all() or not (np.diff(edges) > 0).all():
        raise ValueError('No se pueden representar los límites con esa amplitud.')
    return edges


def _statistics(values, mass, mean, low, high, *, ordered=False):
    if low == high:
        return ContinuousStatistics(mean, low, low, high, low, high)
    if mass is None:
        # Partition the disposable values array in place to limit peak memory.
        p25, median, p90 = np.percentile(values, (25., 50., 90.), overwrite_input=True)
    else:
        # As in the weighted hypsometric curve, interpolate between the
        # midpoints of the cumulative area contributed by each sorted cell.
        if not ordered:
            order = np.argsort(values, kind='stable')
            values, mass = values[order], mass[order]
            del order
        cumulative = np.cumsum(mass, dtype=float)
        total = cumulative[-1]
        cumulative -= .5 * mass
        p25, median, p90 = np.interp(total * np.array([.25, .50, .90]),
                                     cumulative, values)
    return ContinuousStatistics(mean, float(median), low, high, float(p25), float(p90))


def _distribution(name, unit, field, valid, weights, cell_area, stride, width=0., *, previous=None,
                  with_thresholds=False, cancelled=lambda:False, altitude_floor=None):
    if with_thresholds:
        valid = valid & np.isfinite(field)
        if weights is not None:
            valid &= np.isfinite(weights) & (weights > 0)
    values = field[valid]
    if not values.size:
        return None
    if altitude_floor is not None:
        np.maximum(values, altitude_floor, out=values)
    low = float(values.min()) if altitude_floor is None else altitude_floor
    high = float(values.max())
    if name == 'Altitud' and (with_thresholds or altitude_floor is not None):
        # The free viewer uses the same class limits as the altitude histogram.
        edges = np.asarray(altitude_edges(low, high, width))
    else:
        edges = distribution_edges(low,high,width)
    mass = weights[valid] if weights is not None else None
    area = np.histogram(values, bins=edges, weights=mass)[0].astype(float)
    if mass is None:
        area *= cell_area
    valid_area = float(area.sum())
    if with_thresholds:
        valid_area = float(values.size*cell_area if mass is None else mass.sum(dtype=float))
        signature = ThresholdSamples.key(valid,values,mass,cell_area,stride)
    small = field[::stride,::stride]
    if altitude_floor is not None:
        small = np.maximum(small, altitude_floor)
    show = valid[::stride,::stride]
    statistics = samples = None
    if (previous is not None and previous.name == name
            and (previous.minimum, previous.maximum) == (low, high)
            and math.isclose(previous.valid_m2, valid_area)):
        if not with_thresholds:
            statistics = previous.statistics
        elif previous.samples is not None and previous.samples.signature == signature:
            samples = previous.samples
            statistics = previous.statistics
    if statistics is None:
        mean = float(np.average(values, weights=mass))
        sigma = math.sqrt(float(np.average((values-mean)**2, weights=mass)))
    else:
        mean, sigma = statistics.mean, previous.deviation
    # Share a single stable ordering with the area-weighted percentiles.
    ordered = with_thresholds and stride > 1 and samples is None and mass is not None
    if ordered:
        order = np.argsort(values, kind='stable')
        values, mass = values[order], mass[order]
        del order
    if statistics is None:
        statistics = _statistics(values, mass, mean, low, high,ordered=ordered)
    # 0 is transparent. The map is a display sample, the table is full scale.
    image = np.zeros(small.shape, dtype=np.uint8 if len(area) <= 255 else np.uint16)
    image[show] = np.searchsorted(edges[1:-1],small[show],side='right')+1
    if with_thresholds and samples is None:
        b._check_cancel(cancelled)
        samples = ThresholdSamples.build(small,show,cell_area,weights,stride,values,mass,signature,cancelled)
        b._check_cancel(cancelled)
    return Distribution(name, unit, edges, area, valid_area, mean, sigma, image,
                        float(width), low, high, statistics, samples)


def _network_mass(downstream, levels, weights, cell, cancelled):
    mass = ((downstream >= 0).astype(float)*cell if weights is None else
            np.where(downstream >= 0,weights.ravel(),0.))
    for level in reversed(levels):
        b._check_cancel(cancelled)
        np.add.at(mass,downstream[level],mass[level])
    return mass


def _network(directions, valid, outlet, dx, dy, weights, threshold, stride, cancelled):
    downstream, skips, distances, levels = _flow_tree(directions, valid, outlet, dx, dy, cancelled)
    del skips, distances
    mass = _network_mass(downstream, levels, weights, dx * dy, cancelled)
    # Each parent has all its children at the next depth. Increment only
    # when the largest order among its children occurs more than once.
    order = (mass >= threshold-1.e-8).astype(np.uint8)
    for level in reversed(levels):
        b._check_cancel(cancelled)
        kids = level[order[level] > 0]
        if not kids.size:
            continue
        parents = downstream[kids]
        np.maximum.at(order,parents,order[kids])
        maximum = parents[order[parents] == order[kids]]
        distinct, repeats = np.unique(maximum,return_counts=True)
        order[distinct[repeats >= 2]] += 1
    height,width = directions.shape
    nodes = np.flatnonzero(order)
    network = np.zeros(((height+stride-1)//stride,(width+stride-1)//stride),np.uint8)
    np.maximum.at(network, ((nodes//width)//stride,(nodes%width)//stride),order[nodes])
    nodes = nodes[nodes != outlet]
    dst = downstream[nodes]
    lengths = np.hypot((nodes%width-dst%width)*dx, (nodes//width-dst//width)*dy)
    totals = np.bincount(order[nodes],weights=lengths,minlength=int(order[outlet])+1)
    # A stream of a given order ends when it enters a higher order or the outlet.
    ends = (order[dst] != order[nodes]) | (dst == outlet)
    streams = np.bincount(order[nodes[ends]], minlength=len(totals))
    rows = [(i,int(streams[i]),float(totals[i])) for i in range(1,len(totals))]
    return rows, network, float(mass[outlet])


def _grid(d8, dem, analysis, cancelled):
    transform, crs = b._aligned(d8, dem, same_dimensions=False)
    x0, dx, _, y0, _, sy = transform
    if not crs.IsSame(_reference(analysis.crs_wkt,metric=True)):
        raise ValueError('El CRS del MDT no coincide con la cuenca activa.')
    x,y = analysis.outlet_x, analysis.outlet_y
    cell = cell_at_point(x,y,x0,y0+d8.RasterYSize*sy,x0+d8.RasterXSize*dx,y0,
                         d8.RasterXSize,d8.RasterYSize)
    if not np.allclose((cell.x,cell.y,dx,-sy),(x,y,analysis.cell_width,analysis.cell_height),
                       rtol=0.,atol=1.e-6):
        raise ValueError('La malla del cierre ha cambiado.')
    weights = None
    if analysis.diagnostics.get('terrain_weighting') == 'exact_polygon_cell_overlap':
        mask, window, _, _, weights, area, _ = surface_window(
            dem, analysis.geometry_wkb,(x,y),cancelled,lambda _:None)
    else:
        mask, window, count, _ = b._visit_upstream(
            d8.GetRasterBand(1),cell.row,cell.col,cancelled,lambda _:None)
        area = count*dx*(-sy)
    if not math.isclose(area, analysis.area_m2,rel_tol=1.e-6,abs_tol=1.e-5):
        raise ValueError('El área D8 ha cambiado. Actualiza la divisoria antes de continuar.')
    col,row,width,height = window
    if any(col+width > ds.RasterXSize or row+height > ds.RasterYSize for ds in (d8,dem)):
        raise ValueError('Falta cobertura del MDT o de las direcciones.')
    from .dem_hydrology import _memory_feasibility
    check = _memory_feasibility(width*height,width*height)
    if width*height > 60000000 or not check['feasible']:
        raise ValueError('La ventana de análisis supera la memoria disponible. Elige un MDT más grueso.')
    return (mask!=0),window,weights,(cell.row-row)*width+cell.col-col,(x0+col*dx,y0+row*sy,dx,-sy)


def recover_drainage_density(task, analysis, dem_path, d8_path, manual_m2=None):
    """Recalculate density from the original D8 grid and the active divisoria."""
    cancelled = task.isCanceled
    d8 = b._open_raster(d8_path, 'direcciones D8')
    dem = b._open_raster(dem_path, 'elevaciones')
    inside, window, weights, outlet, grid = _grid(d8, dem, analysis, cancelled)
    _, _, dx, dy = grid
    directions, valid = _band_data(d8.GetRasterBand(1), window)
    downstream, skips, distances, levels = _flow_tree(directions, valid & inside, outlet, dx, dy, cancelled)
    del skips
    nodes, threshold = None, None
    source = 'manual' if manual_m2 is not None else DENSITY_RECOMMENDED
    if manual_m2 is None:
        from .pfafstetter_drainage import pfafstetter_nodes
        nodes = pfafstetter_nodes(analysis, grid, inside.shape, downstream, outlet, cancelled)
    if nodes is not None:
        source = DENSITY_PFAFSTETTER
    else:
        threshold = drainage_density_threshold(analysis.area_m2, dx * dy, manual_m2)
        mass = _network_mass(downstream, levels, weights, dx * dy, cancelled)
        nodes = np.flatnonzero(mass >= threshold - 1.e-8)
    length = np.sum(distances[nodes] - distances[downstream[nodes]], dtype=np.float64)
    b._check_cancel(cancelled)
    return float(1000 * length / analysis.area_m2), threshold, source


def _terrain_window(dem, inside, window, cancelled):
    stride = max(1,math.ceil(max(inside.shape)/1000))
    halo = _dem_halo(dem.GetRasterBand(1),window,dem.RasterXSize,dem.RasterYSize,cancelled)
    valid = inside & np.isfinite(halo[1:-1,1:-1])
    if not valid.any():
        raise ValueError('El MDT no contiene cotas válidas para esta divisoria.')
    return halo,valid,stride


def _distributions(halo, inside, valid, grid, weights, stride, widths, cancelled, only=None,
                   previous=None, with_thresholds=False, altitude_floor=None):
    dx,dy = grid[2:]
    fields = []
    def include(name,unit,data,selection,floor=None):
        if only is not None and only != name:
            return
        b._check_cancel(cancelled)
        width = widths.get(name,0.) if widths else 0.
        field = _distribution(name,unit,data,selection,weights,dx*dy,stride,width,
                              previous=previous,with_thresholds=with_thresholds,cancelled=cancelled,
                              altitude_floor=floor)
        if field is not None:
            fields.append(field)
    include('Altitud','m',halo[1:-1,1:-1],valid,altitude_floor)
    if only != 'Altitud':
        sums,slopes,tri_ok,slope_ok,_ = _terrain_fields(halo,inside,dx,dy,cancelled)
        np.sqrt(sums,out=sums)
        include('TRI de Riley','m',sums,tri_ok)
        slopes *= 100
        include('Pendiente D8','%',slopes,slope_ok)
    return fields


def reclassify(analysis, dem_path, d8_path, name, width, cancelled=lambda:False, *, previous=None,
               with_thresholds=False, outlet_adjusted=False):
    """Rebuild classes and reuse optional statistics from the same grid and field."""
    b._check_cancel(cancelled)
    d8 = b._open_raster(d8_path,'direcciones D8')
    dem = b._open_raster(dem_path,'elevaciones')
    inside,window,weights,outlet,grid = _grid(d8,dem,analysis,cancelled)
    halo,valid,stride = _terrain_window(dem,inside,window,cancelled)
    altitude_floor = _closing_height(halo[1:-1,1:-1],outlet) if outlet_adjusted and name=='Altitud' else None
    fields = _distributions(halo,inside,valid,grid,weights,stride,{name:width},cancelled,only=name,
                            previous=previous,with_thresholds=with_thresholds,altitude_floor=altitude_floor)
    if not fields:
        raise ValueError(f'No hay datos válidos para {name}.')
    b._check_cancel(cancelled)
    return fields[0]


def _closing_height(elevations, outlet):
    height = float(elevations.flat[outlet])
    return height if math.isfinite(height) else None


def calculate(analysis, dem_path, d8_path, threshold=None, cancelled=lambda:False,
              progress=lambda p:None, widths=None, *, with_thresholds=False, outlet_adjusted=False):
    b._check_cancel(cancelled)
    progress(2)
    d8 = b._open_raster(d8_path,'direcciones D8')
    dem = b._open_raster(dem_path,'elevaciones')
    inside,window,weights,outlet,grid = _grid(d8,dem,analysis,cancelled)
    x0,y0,dx,dy = grid
    height,width = inside.shape
    area = analysis.area_m2
    cell_area = dx*dy
    threshold = recommended_threshold(area,cell_area) if threshold is None else float(threshold)
    if not math.isfinite(threshold) or threshold <= 0:
        raise ValueError('El umbral de drenaje debe ser positivo.')
    halo,valid,stride = _terrain_window(dem,inside,window,cancelled)
    z = halo[1:-1,1:-1]
    closing_height = _closing_height(z,outlet) if outlet_adjusted else None
    progress(12)
    def extreme(value):
        # Prefer the nearest valid minimum to the closure on a plateau.
        rows,cols = np.nonzero(valid & (z==value))
        x,y = x0+(cols+.5)*dx,y0-(rows+.5)*dy
        i = np.argmin((x-analysis.outlet_x)**2+(y-analysis.outlet_y)**2)
        return float(x[i]),float(y[i])
    if closing_height is not None:
        zmin = closing_height
        origin = analysis.outlet_x, analysis.outlet_y
    else:
        zmin = np.min(z[valid])
        origin = extreme(zmin)
    zmax = np.max(z[valid])
    high = extreme(zmax)
    geometry = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
    rings = tuple(_rings(geometry))
    far,length,sections,widest = _dimensions(rings,np.asarray(origin),cancelled)
    section_widths = np.asarray([section[1] for section in sections])
    section_statistics = _statistics(section_widths, None, float(section_widths.mean()),
                                     float(section_widths.min()), float(section_widths.max()))
    progress(28)
    fields = _distributions(halo,inside,valid,grid,weights,stride,widths,cancelled,
                            with_thresholds=with_thresholds,altitude_floor=closing_height)
    heights = fields[0]
    adjusted = None
    if closing_height is not None:
        stored = analysis.diagnostics.get(OUTLET_HYPSOMETRY) or {}
        curve = stored.get('curve', {})
        if (stored.get('approximate') is False and curve.get('zmin_m') == closing_height
                and curve.get('area_km2') == area / 1e6):
            adjusted = stored
        else:
            adjusted = build_outlet_hypsometry(z[valid], area / 1e6, closing_height,
                                               weights[valid] if weights is not None else None)
        b._check_cancel(cancelled)
    # Retain physical terrain separately from the reported altitude distributions.
    elevations = np.where(valid[::stride,::stride],z[::stride,::stride],np.nan)
    del halo,z,valid
    progress(51)
    directions, valid = _band_data(d8.GetRasterBand(1),window)
    from .morphology_relief import sample
    terrain = sample(dem, window)
    d8 = dem = None
    orders,network,connected = _network(directions,valid & inside,outlet,dx,dy,weights,
                                       threshold,stride,cancelled)
    progress(91)
    widest_m = sections[widest][1]
    if adjusted is not None:
        curve = adjusted['curve']
        relief = curve['zmax_m'] - curve['zmin_m']
        relief_definition = 'Cota máxima menos cota del cierre'
    else:
        relief = float(zmax - zmin)
        relief_definition = 'Cota máxima menos mínima del terreno'
    length_net = sum(item[2] for item in orders)
    total = sum(item[1] for item in orders)
    ratio = length/widest_m if widest_m else None
    elongation = 2*math.sqrt(area/math.pi)/length
    main = analysis.values.get('main_length_km')
    course = ()
    if analysis.main_course_wkb:
        line = ogr.CreateGeometryFromWkb(bytes(analysis.main_course_wkb))
        if line and ogr.GT_Flatten(line.GetGeometryType()) == ogr.wkbLineString:
            course = tuple((x,y) for x,y,*_ in line.GetPoints())
    chord = math.dist(course[0],course[-1]) if len(course) > 1 else 0
    values = analysis.values
    melton = relief / math.sqrt(area) if adjusted is not None else values.get('melton')
    hi = adjusted['curve']['hi_exact'] if adjusted is not None else values.get('hypsometric')
    hi_definition = ('(Cota media ajustada − cota del cierre) / desnivel desde el cierre'
                     if adjusted is not None else '(Cota media − mínima) / relieve')
    axis_definition = ('L · El mínimo se fija en la celda de cierre. Ambas longitudes coinciden.'
                       if adjusted is not None else 'L · Eje desde la cota mínima del terreno')
    dims = [
        ('Superficie','km²',area/1e6,'Área de la divisoria activa'),
        ('Perímetro','km',analysis.perimeter_m/1000,'Anillos exteriores e interiores'),
        ('Longitud desde la cota mínima','m',length,axis_definition),
        ('Longitud desde el cierre','m',1000*values['basin_length_km'],'Distancia máxima a la divisoria desde la celda de salida'),
        ('Anchura máxima estimada','m',widest_m,'W · Mayor sección continua muestreada perpendicular a L'),
        ('Anchura media equivalente','m',area/length,'A / L'),
        ('Relación longitud / anchura','',ratio,'L / W'),
        ('Factor de forma de Horton','',area/length**2,'A / L² con L desde la cota mínima'),
        ('Relación de elongación','',elongation,'Diámetro del círculo de igual área dividido por L'),
        ('Compacidad de Gravelius','',values.get('kc'),'P / (2√(πA))'),
        ('Circularidad','',values.get('ic'),'4πA / P²'),
        ('Relieve total','m',relief,relief_definition),
        ('Relación de relieve','m/km',1000*relief/length,'Desnivel total / L'),
        ('Integral hipsométrica','',hi,hi_definition),
        ('Rugosidad de Melton','',melton,'Desnivel / √A en unidades coherentes'),
        ('Curso principal','km',main,'Trayectoria D8 más larga hasta el cierre'),
        ('Sinuosidad del curso','',1000*main/chord if chord and main else None,'Recorrido / distancia recta entre sus extremos'),
        ('Longitud de la red D8 local','km',length_net/1000,'Tramos entre centros D8 con aporte superior o igual al umbral'),
        ('Densidad de drenaje','km/km²',1000*length_net/area,'Longitud de red / superficie'),
        ('Frecuencia de cursos','n/km²',total*1e6/area,'Cursos de la red local D8 / superficie'),
        ('Área conectada al cierre','%',100*connected/area,'Puede disminuir al suavizar el contorno'),
    ]
    for field in fields:
        dims.extend([(field.name+' · media',field.unit,field.mean,'Solo superficie válida'),
                     (field.name+' · desviación típica',field.unit,field.deviation,'Población, ponderada por superficie')])
    start = 'de cierre, fijada como mínimo' if adjusted is not None else 'de cota mínima'
    note = (f'El eje parte del centro de la celda {start} ({zmin:.2f} m). '
            f'La cota máxima es {zmax:.2f} m. El extremo del eje puede ser otro punto. '
            f'Se midieron {len(sections)} cortes sin sumar huecos. ')
    if ratio:
        note += (f'La longitud equivale a {ratio:.2f} veces la anchura máxima estimada. '
                 if ratio >= 1 else 'La anchura máxima estimada supera la longitud del eje. ')
    if analysis.cell_count < 10 or heights.valid_m2 < .99*area or analysis.touches_boundary:
        note += 'Comprueba el cierre, el borde y las cotas disponibles antes de interpretar el resultado.'
    progress(100)
    return Morphology((x0,y0-height*dy,x0+width*dx,y0),rings,course,origin,far,high,
                      (analysis.outlet_x,analysis.outlet_y),sections,widest,dims,fields,orders,
                      threshold,connected,area,network,note,terrain,elevations,
                      section_statistics=section_statistics, outlet_hypsometry=adjusted)
