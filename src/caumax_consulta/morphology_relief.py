"""Small georeferenced elevation sample and adjustable perspective for Morphology."""
from dataclasses import dataclass

import numpy as np
from osgeo import gdal


DEFAULT_TILT = 40.5
MIN_TILT = 10.
MAX_TILT = 170.


def camera_pose(azimuth, inclination, roll):
    """Keep the camera above the surface when crossing the zenith."""
    inclination = min(MAX_TILT,max(MIN_TILT,inclination))
    if inclination > 90.:
        return (azimuth+180.) % 360.,180.-inclination,(roll+180.) % 360.
    return azimuth % 360.,inclination,roll % 360.


@dataclass
class Terrain:
    extent: tuple
    heights: np.ndarray
    pixels: np.ndarray


def sample(dem, window):
    """Read context, including land outside the divide, at bounded display resolution."""
    x,y,w,h = window
    pad = max(w,h)
    left,top = max(0,x-pad),max(0,y-pad)
    width = min(dem.RasterXSize,x+w+pad)-left
    height = min(dem.RasterYSize,y+h+pad)-top
    ratio = min(1.,1280/max(width,height))
    cols,rows = max(1,round(width*ratio)),max(1,round(height*ratio))
    band = dem.GetRasterBand(1)
    args = dict(buf_xsize=cols,buf_ysize=rows)
    z = band.ReadAsArray(left,top,width,height,**args,buf_type=gdal.GDT_Float32,
                         resample_alg=gdal.GRIORA_Average)
    if z is None:
        return None
    if band.GetNoDataValue() is not None:
        z[z==band.GetNoDataValue()] = np.nan
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        z[band.GetMaskBand().ReadAsArray(left,top,width,height,**args)==0] = np.nan
    if not np.isfinite(z).any():
        return None
    x0,dx,_,y0,_,dy = dem.GetGeoTransform()
    bounds = x0+left*dx,y0+(top+height)*dy,x0+(left+width)*dx,y0+top*dy
    return Terrain(bounds,z,shade(z,width*dx/cols,-height*dy/rows))


def shade(z,dx,dy,*,multidirectional=False):
    """Hypsometric tints with directional light and diffuse sky fill."""
    valid = np.isfinite(z)
    if not valid.any():
        return np.zeros(z.shape+(4,),np.uint8)
    low,high = map(float,np.percentile(z[valid],(1,99)))
    span = max(.01,high-low)
    a = np.where(valid,z,low)
    level = np.clip((a-low)/span,0,1)
    padded = np.pad(z,1,mode='edge')
    def neighbour(v):
        return np.where(np.isfinite(v),v,a)
    gx = (neighbour(padded[1:-1,2:])-neighbour(padded[1:-1,:-2]))/(2*dx)
    gy = (neighbour(padded[2:,1:-1])-neighbour(padded[:-2,1:-1]))/(2*dy)
    gain = min(6.,.68/max(.01,float(np.percentile(np.hypot(gx,gy)[valid],95))))
    gx *= gain
    gy *= gain
    norm = np.sqrt(1+gx*gx+gy*gy)
    light = .33+.12/norm
    light += .63*np.clip((.65*gx+.48*gy+.59)/norm,0,1)
    light += .23*np.clip((-.48*gx+.40*gy+.77)/norm,0,1)
    ramp = np.array([[42,79,67],[66,108,76],[105,133,85],[144,152,98],
                     [173,151,108],[163,126,97],[170,145,124],[202,189,168],[232,225,209]])
    if multidirectional:
        light = .34+.15/norm
        for east,south,weight in ((.62,.50,.34),(-.60,.46,.22),(.44,-.54,.20),(-.50,-.45,.16)):
            light += weight*np.clip((east*gx+south*gy+.67)/norm,0,1)
        ramp = np.array([[75,92,91],[143,151,145],[187,184,172],[216,207,187],[244,237,219]])
    stops = np.linspace(0,1,len(ramp))
    rgba = np.empty(z.shape+(4,),np.uint8)
    for channel,tints in enumerate(ramp.T):
        tone = np.interp(level,stops,tints)
        tone *= light
        rgba[:,:,channel] = tone.clip(0,255,out=tone)
    rgba[:,:,3] = valid*255
    return rgba


def image(pixels, *, premultiplied=False):
    from qgis.PyQt.QtGui import QImage
    a = np.ascontiguousarray(pixels)
    fmt = QImage.Format_RGBA8888_Premultiplied if premultiplied else QImage.Format_RGBA8888
    return QImage(a.data,a.shape[1],a.shape[0],a.strides[0],fmt).copy()


class Perspective:
    """Precompute the visible MDT samples for an oblique camera.

    Sweep depth profiles towards the camera along each column. Only samples
    above the silhouette of nearer ground are visible. Reuse this lookup when
    the user selects another interval or section.
    """
    @staticmethod
    def prepare(terrain, extent):
        """Retain the same valid heights and vertical scale during an orbit."""
        z = terrain.heights
        left,bottom,right,top = extent
        span = max(right-left,top-bottom)
        finite = np.isfinite(z)
        if span <= 0 or not finite.any():
            raise ValueError('No hay superficie del MDT visible.')
        low, high = map(float,np.percentile(z[finite],(1,99)))
        base = (low+high)/2
        gain = min(3.,.44*span/max(.01,float(high-low)))
        return finite, np.where(finite,z-base,0).astype(np.float32), gain

    def __init__(self, terrain, extent, angle, *, resolution=900, tilt=DEFAULT_TILT, prepared=None,
                 cut_walls=False):
        west,south,east,north = terrain.extent
        h,w = terrain.heights.shape
        left,bottom,right,top = extent
        cx,cy = (left+right)/2,(top+bottom)/2
        span = max(right-left,top-bottom)
        if east <= west or north <= south:
            raise ValueError('No hay superficie del MDT visible.')
        finite, terrain_z, self.gain = self.prepare(terrain, extent) if prepared is None else prepared
        n = self.resolution = min(2048,max(64,int(resolution)))
        axis = np.linspace(-1.22,1.22,n,dtype=np.float32)*span
        depth = axis[:,None]
        # The widget applies this effective projection's roll after cropping.
        inclination = np.radians(min(90., max(MIN_TILT, tilt)))
        ground_scale, height_scale = float(np.sin(inclination)), float(np.cos(inclination))
        factor = 1-depth*height_scale/(3.04*span)
        a = np.radians(angle)
        cosine,sine = float(np.cos(a)),float(np.sin(a))
        self._projection = ((west,south,east,north), (cx,cy), span, ground_scale, height_scale,
                            cosine,sine,terrain_z,finite)
        self.back = np.zeros((n,n,4),np.uint8)
        screen_u = np.full((n,n),-1,np.float32)
        screen_v = np.empty((n,n),np.float32)
        for start in range(0,n,96):
            horizontal = axis[None,start:start+96]*factor
            x = horizontal*cosine+depth*sine
            y = depth*cosine-horizontal*sine
            u = (x+(cx-west))/(east-west)
            v = (y+(north-cy))/(north-south)
            valid = ((np.abs(x)<(right-left)/2+.14*span)&(np.abs(y)<(top-bottom)/2+.14*span)
                     &(u>=0)&(u<1)&(v>=0)&(v<1))
            u = (u*w-.5).clip(0,w-1)
            v = (v*h-.5).clip(0,h-1)
            altitude = _terrain_height(terrain_z,finite,u,v)
            nearest_i = np.rint(u).astype(np.int32)
            nearest_j = np.rint(v).astype(np.int32)
            valid &= finite[nearest_j,nearest_i]
            profile = (depth*ground_scale-altitude*height_scale*self.gain)/factor
            for c in range(horizontal.shape[1]):
                covered = valid[:,c]
                idx = np.flatnonzero(covered)
                if not idx.size:
                    continue
                projected = profile[idx,c]
                visible = idx[projected <= np.minimum.accumulate(projected[::-1])[::-1]]
                rows, far, near, mix = _screen_rows(axis, profile[visible,c], visible, covered,
                                                    exclude_gaps=cut_walls)
                column = start+c
                screen_u[rows,column] = (u[far,c]+mix*(u[near,c]-u[far,c])+.5)/w
                screen_v[rows,column] = (v[far,c]+mix*(v[near,c]-v[far,c])+.5)/h

                occlusion = None
                fronts = idx[-1:]
                if cut_walls:
                    # Every valid run can expose a cut face, especially on the
                    # inner edges of a concave watershed. Draw far to near.
                    fronts = idx[(idx == n-1) | ~covered[np.minimum(idx+1,n-1)]]
                    ground_depth = np.full(n, -1., np.float32)
                    ground_depth[rows] = far + mix*(near-far)
                    occlusion = ground_depth, screen_u[:,column]
                for front in fronts:
                    color = terrain.pixels[nearest_j[front,c],nearest_i[front,c],:3]
                    wall_depth = .05 * height_scale * span / factor[front,0]
                    _draw_edge(self.back[:,column], axis, profile[front,c], wall_depth, color,
                               occlusion=occlusion, depth_index=front)
        ground = screen_u >= 0
        r,c = np.nonzero(ground)
        if not r.size:
            raise ValueError('No hay superficie del MDT visible.')
        self.dest = r.astype(np.int32),c.astype(np.int32)
        self.visible = r*n+c
        self.uv = screen_u[self.dest],screen_v[self.dest]
        coverage = ground | (self.back[:,:,3] > 0)
        rr,cc = np.flatnonzero(coverage.any(axis=1)),np.flatnonzero(coverage.any(axis=0))
        self.clip = int(cc[0]),int(rr[0]),int(cc[-1]-cc[0]+1),int(rr[-1]-rr[0]+1)

    def locate(self, x, y):
        """Invert the visible-pixel lookup, excluding the side walls and sky."""
        left,top,w,h = self.clip
        if not (0 <= x < w and 0 <= y < h):
            return None
        pixel = (int(y)+top)*self.back.shape[1]+int(x)+left
        i = np.searchsorted(self.visible,pixel)
        if i < self.visible.size and self.visible[i] == pixel:
            return float(self.uv[0][i]),float(self.uv[1][i])

    def project_ground(self, x, y, *, require_visible=True):
        """Project a terrain position to the same cropped pixels as locate()."""
        extent, center, span, gs, hs, cosine, sine, z, valid = self._projection
        west,south,east,north = extent
        u, v = (x - west) / (east - west), (north - y) / (north - south)
        if not (0 <= u < 1 and 0 <= v < 1):
            return None
        h, w = z.shape
        col, row = np.clip(u * w - .5, 0, w - 1), np.clip(v * h - .5, 0, h - 1)
        if not valid[round(row), round(col)]:
            return None
        altitude = float(_terrain_height(z, valid, np.array(col), np.array(row)))
        dx, dy = x - center[0], center[1] - y
        depth = dx * sine + dy * cosine
        factor = 1 - depth * hs / (3.04 * span)
        across = (dx * cosine - dy * sine) / factor
        profile = (depth * gs - altitude * hs * self.gain) / factor
        left, top, width, height = self.clip
        pixels = (self.resolution - 1) / (2.44 * span)
        px = (across + 1.22 * span) * pixels - left
        py = (profile + 1.22 * span) * pixels - top
        if not (0 <= px < width and 0 <= py < height):
            return None
        if not require_visible:
            return px, py
        # Hidden points might project onto a closer hillside. Check the same
        # lookup used for picking and allow for rounding to a rendered pixel.
        tolerance = max(3 / w, 3 / h, 5 / self.resolution)
        for ox, oy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            near = self.locate(round(px) + ox, round(py) + oy)
            if near is not None and np.hypot(u - near[0], v - near[1]) <= tolerance:
                return px, py
        return None

    def render(self, texture):
        from qgis.PyQt.QtGui import QImage
        if texture.isNull():
            raise ValueError('No hay textura de relieve visible.')
        # Associated alpha lets all four channels use the same filter. Qt
        # performs any needed format conversion before the sampled lookup.
        fmt = QImage.Format_RGBA8888_Premultiplied
        rgba = texture if texture.format() == fmt else texture.convertToFormat(fmt)
        w,h = rgba.width(),rgba.height()
        stride = rgba.bytesPerLine()
        buf = rgba.constBits()
        buf.setsize(h*stride)
        colors = np.frombuffer(buf,np.uint8).reshape(h,stride)[:,:4*w].reshape(-1,4)
        u,v = self.uv
        for start in range(0,u.size,65536):
            region = slice(start,start+65536)
            dest = self.dest[0][region],self.dest[1][region]
            self.back[dest] = _texture_pixels(colors,w,h,u[region],v[region])
        left,top,w,h = self.clip
        return image(self.back[top:top+h,left:left+w],premultiplied=True)


def _neighbours(x,y,w,h):
    i,j = x.astype(np.int32),y.astype(np.int32)
    i1,j1 = np.minimum(i+1,w-1),np.minimum(j+1,h-1)
    tx,ty = x-i.astype(np.float32),y-j.astype(np.float32)
    return ((j,i,(1-tx)*(1-ty)),(j,i1,tx*(1-ty)),(j1,i,(1-tx)*ty),(j1,i1,tx*ty))


def _terrain_height(z,valid,x,y):
    h,w = z.shape
    height,weight = np.zeros_like(x),np.zeros_like(x)
    for row,col,portion in _neighbours(x,y,w,h):
        height += z[row,col] * portion
        weight += valid[row,col] * portion
    # Invalid neighbours must not pull the display mesh to sea level.
    return np.divide(height,weight,out=height,where=weight>0)


def _screen_rows(axis,profile,visible,valid,*,exclude_gaps=False):
    start = np.searchsorted(axis,profile[0])
    end = np.searchsorted(axis,profile[-1],side='right')
    rows = np.arange(start,end)
    values = axis[rows]
    before = np.searchsorted(profile,values,side='right')-1
    after = np.minimum(before+1,visible.size-1)
    delta = profile[after]-profile[before]
    mix = np.divide(values-profile[before],delta,out=np.zeros_like(values),where=delta>0)
    far,near = visible[before],visible[after]
    gap = near-far
    # A distant second sample is normally across an occluded slope or a gap.
    # Pick the closer visible sample there, without stretching hidden ground.
    mix = np.where(gap>3,mix>=.5,mix)
    shown = valid[np.rint(far+mix*gap).astype(np.int32)]
    if exclude_gaps:
        # A true NoData break is not an occluded slope. The basin outline in
        # the draped texture must not be extended across that empty space.
        outside = np.cumsum(~valid)
        half_pixel = (axis[1]-axis[0])*.5
        at_edge = np.minimum(values-profile[before], profile[after]-values) <= half_pixel
        shown &= (outside[far] == outside[near]) | at_edge
    return rows[shown],far[shown],near[shown],mix[shown]


def _draw_edge(target,axis,front,depth,color,*,occlusion=None,depth_index=None):
    spacing = axis[1]-axis[0]
    first = np.searchsorted(axis,front,side='right')
    last = np.searchsorted(axis,front+depth+spacing*.5)
    if first >= last:
        return
    offset = axis[first:last]-front
    pixels = target[first:last]
    if occlusion is None:
        material = .34*color+.66*np.array([112,95,76])
    else:
        # A cut face uses earth tones even when its top carries a map overlay.
        material = np.array([139,115,89]) * (.80 + .32 * np.mean(color) / 255)
    shade = 1-.24*np.clip(offset/depth,0,1)
    alpha = np.clip((depth-offset)/spacing+.5,0,1)
    if occlusion is None:
        pixels[:,:3] = np.rint(material*(shade*alpha)[:,None])
        pixels[:,3] = np.rint(255*alpha)
        return
    ground_depth, ground_u = occlusion
    shown = (ground_depth[first:last] < depth_index) & (alpha > 0)
    pixels[shown,:3] = np.rint(material*(shade[shown]*alpha[shown])[:,None])
    pixels[shown,3] = np.rint(255*alpha[shown])
    ground_u[first:last][shown] = -1.


def _texture_pixels(colors,w,h,u,v):
    x,y = (u*w-.5).clip(0,w-1),(v*h-.5).clip(0,h-1)
    mixed = np.zeros((u.size,4),np.float32)
    for row,col,portion in _neighbours(x,y,w,h):
        mixed += colors.take(row*w+col,axis=0)*portion[:,None]
    return np.rint(mixed).astype(np.uint8)
