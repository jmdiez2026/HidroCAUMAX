"""Small georeferenced elevation sample and north-up perspective for Morphology."""
from dataclasses import dataclass

import numpy as np
from osgeo import gdal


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
    ratio = min(1.,1024/max(width,height))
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


def shade(z,dx,dy):
    """Hypsometric tints with diffuse skylight and a directional NW light."""
    valid = np.isfinite(z)
    low,high = np.percentile(z[valid],(1,99))
    span = max(.01,high-low)
    a = np.where(valid,z,low)
    level = np.clip((a-low)/span,0,1)
    ramp = np.array([[34,93,85],[62,123,88],[116,153,95],[176,184,113],
                     [206,180,118],[177,132,90],[159,132,117],[218,209,193],[252,251,242]])
    rgb = np.stack([np.interp(level,np.linspace(0,1,len(ramp)),c) for c in ramp.T],axis=2)
    padded = np.pad(z,1,mode='edge')
    def neighbour(v):
        return np.where(np.isfinite(v),v,a)
    gx = (neighbour(padded[1:-1,2:])-neighbour(padded[1:-1,:-2]))/(2*dx)
    gy = (neighbour(padded[2:,1:-1])-neighbour(padded[:-2,1:-1]))/(2*dy)
    gain = min(7.,.65/max(.01,float(np.percentile(np.hypot(gx,gy)[valid],95))))
    gx *= gain
    gy *= gain
    norm = np.sqrt(1+gx*gx+gy*gy)
    sun = np.clip((.65*gx+.48*gy+.59)/norm,0,1)
    light = .39+.19/norm+.72*sun
    rgba = np.empty(z.shape+(4,),np.uint8)
    rgba[:,:,:3] = np.clip(rgb*light[:,:,None],0,255)
    rgba[:,:,3] = valid*255
    return rgba


def image(pixels):
    from qgis.PyQt.QtGui import QImage
    a = np.ascontiguousarray(pixels)
    return QImage(a.data,a.shape[1],a.shape[0],a.strides[0],QImage.Format_RGBA8888).copy()


class Perspective:
    """Precompute the visible MDT samples for an oblique camera.

    Sweep depth profiles towards the camera along each column. Only samples
    above the silhouette of nearer ground are visible. Reuse this lookup when
    the user selects another interval or section.
    """
    def __init__(self, terrain, extent, angle):
        west,south,east,north = terrain.extent
        z = terrain.heights
        h,w = z.shape
        left,bottom,right,top = extent
        cx,cy = (left+right)/2,(top+bottom)/2
        span = max(right-left,top-bottom)
        self.gain = min(3.,.46*span/max(.01,float(np.nanmax(z)-np.nanmin(z))))
        n = 900
        axis = np.linspace(-1.22,1.22,n,dtype=np.float32)*span
        depth = axis[:,None]
        factor = 1-depth/(4*span)
        horizontal = axis[None,:]*factor
        a = np.radians(angle)
        cosine,sine = float(np.cos(a)),float(np.sin(a))
        x = horizontal*cosine+depth*sine
        y = depth*cosine-horizontal*sine
        u = (x+(cx-west))/(east-west)
        v = (y+(north-cy))/(north-south)
        valid = ((np.abs(x)<(right-left)/2+.14*span)&(np.abs(y)<(top-bottom)/2+.14*span)
                 &(u>=0)&(u<1)&(v>=0)&(v<1))
        u = (u*w-.5).clip(0,w-1)
        v = (v*h-.5).clip(0,h-1)
        i,j = u.astype(np.int32),v.astype(np.int32)
        i1,j1 = np.minimum(i+1,w-1),np.minimum(j+1,h-1)
        base = float(np.nanmedian(z))
        dz = np.where(np.isfinite(z),z-base,0)
        tx,ty = u-i.astype(np.float32),v-j.astype(np.float32)
        altitude = ((dz[j,i]*(1-tx)+dz[j,i1]*tx)*(1-ty)
                    +(dz[j1,i]*(1-tx)+dz[j1,i1]*tx)*ty)
        valid &= np.isfinite(z[np.rint(v).astype(int),np.rint(u).astype(int)])
        ys = (depth*.65-altitude*.76*self.gain)/factor
        floor = (depth*.65-(float(np.nanmin(z))-base)*.76*self.gain+.045*span)/factor
        self.back = np.zeros((n,n,4),np.uint8)
        row = np.full((n,n),-1,np.int32)
        for c in range(n):
            idx = np.flatnonzero(valid[:,c])
            if not idx.size:
                continue
            heights = ys[idx,c]
            visible = idx[heights <= np.minimum.accumulate(heights[::-1])[::-1]]
            rr = np.rint(np.interp(axis,ys[visible,c],visible,left=-1,right=-1)).astype(int)
            row[:,c] = np.where(valid[rr,c],rr,-1)
            near = idx[-1]
            wall = (axis>ys[near,c])&(axis<=floor[near,0])
            dim = .78 if abs(x[near,c])>(right-left)/2+.13*span else 1.
            shade = np.clip(1-(axis[wall]-ys[near,c])/span,.45,1)
            self.back[wall,c,:3] = (shade*dim)[:,None]*[120,98,77]
            self.back[wall,c,3] = 255
        r,c = np.nonzero(row>=0)
        if not len(r):
            raise ValueError('No hay superficie del MDT visible.')
        self.dest = r.astype(np.int32),c.astype(np.int32)
        self.visible = r*n+c
        self.uv = (u[row[r,c],c]+.5)/w,(v[row[r,c],c]+.5)/h
        rr,cc = np.nonzero(self.back[:,:,3]|(row>=0))
        self.clip = int(cc.min()),int(rr.min()),int(cc.max()-cc.min()+1),int(rr.max()-rr.min()+1)

    def locate(self, x, y):
        """Invert the visible-pixel lookup, excluding the side walls and sky."""
        left,top,w,h = self.clip
        if not (0 <= x < w and 0 <= y < h):
            return None
        pixel = (int(y)+top)*self.back.shape[1]+int(x)+left
        i = np.searchsorted(self.visible,pixel)
        if i < self.visible.size and self.visible[i] == pixel:
            return float(self.uv[0][i]),float(self.uv[1][i])

    def render(self, texture):
        from qgis.PyQt.QtGui import QImage
        rgba = texture.convertToFormat(QImage.Format_RGBA8888)
        w,h = rgba.width(),rgba.height()
        buf = rgba.constBits()
        buf.setsize(w*h*4)
        colors = np.frombuffer(buf,np.uint8).reshape(h,w,4)
        u,v = self.uv
        self.back[self.dest] = colors[(v*h).astype(int),(u*w).astype(int)]
        return image(self.back).copy(*self.clip)
