"""Map a 1D event on the 5 m terrain between successive surveyed sections.

The longitudinal velocity is the signed section mean, not a local 2D
solution. A pixel can only wet across its own interpolated transverse cut
when the stage overtops all intervening terrain from the channel axis.
This conservative display does not model flow around or through levees.
"""
import numpy as np
from osgeo import gdal, osr


NODATA = -9999.
_MEMORY = 512*1024**2
_BUDGET_ERROR = ('El tramo es demasiado grande para los mapas de crecida. '
                 'Acorte el tramo o reduzca el ancho del corredor.')


def _cross(a, b):
    return a[..., 0]*b[..., 1]-a[..., 1]*b[..., 0]


def _pixels(quad, shape, last):
    """Grid centres in one ruled strip, with a unique longitudinal fraction.

    Interpolated left and right banks define the same fraction along each
    cross-cut even as adjacent sections rotate. In a convex strip the cross
    product changes sign exactly once. Half-open intervals avoid counting
    a common section twice. Blocks bound scratch memory on oblique reaches.
    """
    a, b, c, d = quad
    edges = np.roll(quad, -1, axis=0)-quad
    turns = _cross(edges, np.roll(edges, -1, axis=0))
    if not (np.all(turns < 0) or np.all(turns > 0)):
        raise ValueError('Los cortes forman una banda plegada. Revise las secciones y la anchura del tramo.')
    sign = np.sign(turns[0])
    xmin, ymin = np.maximum(0, np.floor(quad.min(axis=0)).astype(int))
    xmax, ymax = np.minimum(shape[::-1], np.ceil(quad.max(axis=0)).astype(int))
    for y0 in range(ymin, ymax, 256):
        for x0 in range(xmin, xmax, 256):
            y, x = np.mgrid[y0:min(y0+256, ymax), x0:min(x0+256, xmax)]
            xy = np.column_stack((x.ravel(), y.ravel()))+.5
            keep = np.ones(len(xy), bool)
            for i, edge in enumerate(edges):
                value = sign*_cross(edge, xy-quad[i])
                keep &= value > 1e-9 if i == 2 and not last else value >= -1e-9
            if not keep.any():
                continue
            xy = xy[keep]
            low, high = np.zeros(len(xy)), np.ones(len(xy))
            for _ in range(34):
                mid = .5*(low+high)
                left = a+mid[:, None]*(d-a)
                right = b+mid[:, None]*(c-b)
                ahead = sign*_cross(right-left, xy-left) > 0
                low = np.where(ahead, mid, low)
                high = np.where(ahead, high, mid)
            fraction = .5*(low+high)
            yield (y.ravel()[keep]*shape[1]+x.ravel()[keep]).astype(np.int32), fraction


def _barrier(z, index, axis):
    """Maximum cell elevation on each transverse ray, using grid crossings.

    At exact grid corners include the two side cells as well. This prevents
    a false diagonal passage through a one-pixel levee. Holes act as barriers.
    """
    y, x = np.divmod(index, z.shape[1])
    vector = axis-np.column_stack((x, y))-.5
    step_x, step_y = np.sign(vector).astype(int).T
    step = np.divide(1., np.abs(vector), where=np.abs(vector)>1e-10,
                     out=np.full_like(vector, np.inf))
    next_x, next_y = (.5*step).T
    highest = z[y, x]
    while True:
        moving = np.minimum(next_x, next_y) < 1.-1e-8
        if not moving.any():
            return highest
        advance_x = moving & (next_x <= next_y+1e-9)
        advance_y = moving & (next_y <= next_x+1e-9)
        corner = advance_x & advance_y
        if corner.any():
            cx, cy = x[corner], y[corner]
            highest[corner] = np.maximum(highest[corner], np.maximum(
                z[cy, cx+step_x[corner]], z[cy+step_y[corner], cx]))
        x[advance_x] += step_x[advance_x]
        y[advance_y] += step_y[advance_y]
        next_x[advance_x] += step[advance_x, 0]
        next_y[advance_y] += step[advance_y, 1]
        np.maximum(highest, z[y, x], out=highest)


class ReachGrid:
    """Cache only corridor indices, chainages, elevations and spill levels."""
    def __init__(self, dem_path, sections):
        if len(sections) < 2:
            raise ValueError('Se necesitan al menos dos secciones para cartografiar el tramo.')
        stations = np.asarray([s.station for s in sections], float)
        self._bed = np.array([min(z for _, z in s.points) for s in sections], float)
        if (not np.isfinite(stations).all() or np.any(np.diff(stations) <= 0)
                or not np.isfinite(self._bed).all()):
            raise ValueError('Revise las progresivas y las cotas de las secciones.')
        ds = gdal.Open(str(dem_path), gdal.GA_ReadOnly)
        if ds is None or ds.RasterCount != 1:
            raise ValueError('Seleccione un MDT de una banda para representar la crecida.')
        self.transform, self.projection = ds.GetGeoTransform(), ds.GetProjection()
        x0, dx, rx, y0, ry, dy = self.transform
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        if (not ds.GetSpatialRef() or not ds.GetSpatialRef().IsSame(crs)
                or not np.allclose([dx, rx, ry, dy], [5., 0., 0., -5.], atol=1e-7, rtol=0)):
            raise ValueError('El MDT debe ser de 5 × 5 m en EPSG:25830 y estar orientado al norte.')
        self.shape = (ds.RasterYSize, ds.RasterXSize)
        size = self.shape[0]*self.shape[1]
        if 8*size+32*1024**2 > _MEMORY:
            raise ValueError(_BUDGET_ERROR)
        band = ds.GetRasterBand(1)
        z = band.ReadAsArray(buf_type=gdal.GDT_Float32)
        if z is None:
            raise ValueError('No se pudo leer el MDT para representar la crecida.')
        if band.GetMaskFlags() != gdal.GMF_ALL_VALID:
            z[band.GetMaskBand().ReadAsArray() == 0] = np.inf
        if band.GetScale() is not None:
            z *= band.GetScale()
        if band.GetOffset() is not None:
            z += band.GetOffset()
        z[~np.isfinite(z)] = np.inf
        band = ds = None

        # Map into fractional pixel coordinates, with centres at n + 0.5.
        xy = np.asarray([(s.coords[0], s.center, s.coords[-1]) for s in sections], float)
        xy = (xy-[x0, y0])/[dx, dy]
        if not np.isfinite(xy).all() or (xy[:, 1] < 0).any() or (xy[:, 1] >= self.shape[::-1]).any():
            raise ValueError('El eje del tramo debe estar cubierto por el MDT.')
        messages = []
        if (xy < 0).any() or (xy > self.shape[::-1]).any():
            messages.append('Hay secciones que exceden el recorte. El mapa se limita al MDT disponible.')
        hits = np.zeros(size, dtype=np.uint8)
        blocks = []
        count = empty = 0
        for i, (start, end) in enumerate(zip(xy, xy[1:])):
            quad = np.array([start[0], start[2], end[2], end[0]])
            before = count
            for index, fraction in _pixels(quad, self.shape, i == len(xy)-2):
                count += len(index)
                if 8*size+128*count+32*1024**2 > _MEMORY:
                    raise ValueError(_BUDGET_ERROR)
                hits[index] = np.minimum(hits[index]+1, 2)
                blocks.append((i, index, fraction))
            empty += int(before == count)
        if not count:
            raise ValueError('No hay centros de píxel del MDT en el corredor. Revise la anchura y la resolución.')
        if empty or np.min(np.diff(stations)) < 5 or np.min(np.linalg.norm(xy[:, 2]-xy[:, 0], axis=1)) < 2:
            messages.append('La malla de 5 m puede omitir cortes próximos o canales estrechos.')
        overlap = int(np.count_nonzero(hits == 2))
        if overlap:
            messages.append(f'Se excluyen {overlap} celdas solapadas entre tramos. Revise los meandros.')
            z.ravel()[hits == 2] = np.inf
        del hits
        self.warnings = tuple(messages)
        self._index = np.concatenate([index for _, index, _ in blocks])
        self._fraction = np.concatenate([t for _, _, t in blocks])
        self._up = np.concatenate([np.full(len(index), i, dtype=np.int32) for i, index, _ in blocks])
        self._elevation = z.ravel()[self._index]
        self._spill = np.empty(count, dtype=np.float32)
        offset = 0
        for i, index, t in blocks:
            a, b = xy[i:i+2, 1]
            axis = a+t[:, None]*(b-a)
            self._spill[offset:offset+len(index)] = _barrier(z, index, axis)
            offset += len(index)
        self._floor = self._interpolate(self._bed)

    def _interpolate(self, values):
        return values[self._up]+self._fraction*np.diff(values)[self._up]

    def frame(self, stage, velocity):
        """Return depth (m) and signed longitudinal mean velocity (m/s)."""
        stage, velocity = np.asarray(stage, float), np.asarray(velocity, float)
        if any(v.shape != self._bed.shape or not np.isfinite(v).all() for v in (stage, velocity)):
            raise ValueError('Se requiere una cota y una velocidad finitas por sección.')
        level = self._interpolate(stage)
        # An initially dry 1D reach must remain blank even at DEM depressions
        # between sections where the interpolated bed is above the terrain.
        wet = (level > self._floor+1e-6) & (level > self._spill+1e-6)
        indices = self._index[wet]
        depth = np.full(self.shape, NODATA, dtype=np.float32)
        speed = np.full(self.shape, NODATA, dtype=np.float32)
        depth.ravel()[indices] = level[wet]-self._elevation[wet]
        speed.ravel()[indices] = self._interpolate(velocity)[wet]
        return {'depth':depth, 'velocity':speed}
