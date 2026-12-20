"""Read-only active D8 grid, P0 crop and exportable isochrones."""
from dataclasses import dataclass
from pathlib import Path
import math
import numpy as np
from osgeo import gdal, ogr, osr
from . import basin as b
from .crop_buffer_view import _rasterize_basin_mask

MAX_GRID_CELLS = 8_000_000
NODATA = -9999.


@dataclass
class TravelGrid:
    distances: np.ndarray
    mask: np.ndarray
    gt: tuple
    wkt: str
    cell_area: float
    # Input raster aligned to the D8 cells, no changes to original.
    po: np.ndarray | None = None
    po_coverage_pct: float | None = None
    po_sampling: str = ''
    po_filled_cells: int = 0
    po_fill_rounds: int = 0

    @property
    def cells(self):
        return self.distances[self.mask]

    @property
    def areas(self):
        return np.full(int(self.mask.sum()),self.cell_area)

    def travel_hours(self,tc_hours):
        maximum=float(self.cells.max())
        return np.where(self.mask,self.distances*tc_hours/maximum if maximum>0 else 0.,NODATA)


def _distance_tree(directions, mask, root, dx, dy, cancelled):
    h,w=mask.shape
    distance=np.full(mask.size,-1.,dtype=np.float64)
    if not mask.ravel()[root]:
        raise ValueError('El cierre no pertenece a la divisoria D8.')
    distance[root]=0
    frontier=np.array([root],dtype=np.int32)
    while frontier.size:
        b._check_cancel(cancelled)
        row,col=np.divmod(frontier,w)
        children=[]
        for dc,dr,code in b.DIRECTIONS:
            nr,nc=row+dr,col+dc
            inside=(nr>=0)&(nr<h)&(nc>=0)&(nc<w)
            rr,cc=nr[inside],nc[inside]
            take=mask[rr,cc]&(directions[rr,cc]==code)
            idx=rr[take]*w+cc[take]
            if not idx.size:continue
            if (distance[idx]>=0).any():
                raise ValueError('Ciclo D8 detectado interior a la cuenca.')
            distance[idx]=distance[frontier[inside][take]]+math.hypot(dc*dx,dr*dy)
            children.append(idx)
        frontier=np.concatenate(children).astype(np.int32,copy=False) if children else np.empty(0,dtype=np.int32)
    result=distance.reshape(mask.shape)
    if (result[mask]<0).any():
        raise ValueError('Hay celdas que no drenan al cierre por la red D8. Utilice la divisoria original sin suavizar.')
    return result


def read_travel_grid(directions_path,analysis,*,cancelled=lambda:False,progress=lambda _:None):
    """Use exactly the original basin and active Esri/CAUMAX D8 grid."""
    if getattr(analysis,'diagnostics',{}).get('terrain_weighting')=='exact_polygon_cell_overlap':
        raise ValueError('Para isocronas D8 y ModClark, desactive el contorno suavizado en Análisis Cuenca.')
    ds=b._open_raster(directions_path,'direcciones D8')
    ref=b._spatial_reference(ds,'direcciones D8')
    expected=osr.SpatialReference()
    if expected.ImportFromWkt(analysis.crs_wkt)!=0:
        raise ValueError('CRS de cuenca inválido.')
    expected.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    gt=b._geotransform(ds,'direcciones D8')
    dx,dy=gt[1],-gt[5]
    if not ref.IsSame(expected) or not math.isclose(dx,analysis.cell_width,rel_tol=1e-8) or not math.isclose(dy,analysis.cell_height,rel_tol=1e-8):
        raise ValueError('Las direcciones D8 no coinciden con la resolución/CRS de la cuenca.')
    geom=ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
    if geom is None or geom.IsEmpty() or not geom.IsValid():
        raise ValueError('Divisoria no válida.')
    x0,x1,y0,y1=geom.GetEnvelope()
    inv=gdal.InvGeoTransform(gt)
    xleft,ytop=gdal.ApplyGeoTransform(inv,x0,y1)
    xright,ybottom=gdal.ApplyGeoTransform(inv,x1,y0)
    # Numerical tolerances avoid an extra cell for exact D8 polygons.
    left,top=math.floor(xleft+1e-7),math.floor(ytop+1e-7)
    right,bottom=math.ceil(xright-1e-7),math.ceil(ybottom-1e-7)
    width,height=right-left,bottom-top
    if left<0 or top<0 or right>ds.RasterXSize or bottom>ds.RasterYSize or min(width,height)<=0:
        raise ValueError('La malla de direcciones no cubre toda la cuenca.')
    if width*height>MAX_GRID_CELLS:
        raise ValueError('La ventana D8 es demasiado grande; seleccione un MDT más grueso en Análisis Cuenca.')
    local=(gt[0]+left*dx,dx,0.,gt[3]-top*dy,0.,-dy)
    wkt=ref.ExportToWkt()
    m=gdal.GetDriverByName('MEM').Create('',width,height,1,gdal.GDT_Byte)
    m.SetGeoTransform(local);m.SetProjection(wkt)
    _rasterize_basin_mask(m,analysis.geometry_wkb,analysis.crs_wkt)
    mask=m.ReadAsArray()!=0
    if (int(mask.sum())!=analysis.cell_count
            or not math.isclose(float(mask.sum())*dx*dy,float(analysis.area_m2),rel_tol=1e-8,abs_tol=.01)):
        raise ValueError('La máscara D8 no conserva exactamente la superficie original; revise el MDT y el contorno.')
    col,row=gdal.ApplyGeoTransform(gdal.InvGeoTransform(local),analysis.outlet_x,analysis.outlet_y)
    c,r=int(math.floor(col)),int(math.floor(row))
    if not (0<=c<width and 0<=r<height and abs(col-c-.5)<1e-6 and abs(row-r-.5)<1e-6):
        raise ValueError('El punto de cierre no coincide con el centro de una celda D8.')
    band=ds.GetRasterBand(1)
    directions=band.ReadAsArray(left,top,width,height)
    valid=np.isfinite(directions)&np.isin(directions,tuple(b._VALID_CODES))
    nodata=band.GetNoDataValue()
    if nodata is not None:valid &= directions!=nodata
    if not band.GetMaskFlags()&gdal.GMF_ALL_VALID:
        valid &= band.GetMaskBand().ReadAsArray(left,top,width,height)!=0
    if not valid[mask].all():
        raise ValueError('Hay direcciones no válidas dentro de la divisoria.')
    progress(20)
    distances=_distance_tree(directions,mask,r*width+c,dx,dy,cancelled)
    progress(100)
    return TravelGrid(distances,mask,local,wkt,dx*dy)


def _fill_d8(data,mask,valid,cancelled):
    """Synchronous D8 means. A round uses only cells valid before that round."""
    missing=mask & ~valid
    count=int(missing.sum())
    if not count:return 0,0
    if not valid.any():raise ValueError('No hay celdas válidas de P₀ dentro de la cuenca.')
    h,w=mask.shape
    rounds=0
    while missing.any():
        b._check_cancel(cancelled)
        # Scan by strips to bound temporary storage even on large D8 grids.
        changed=0
        for first in range(0,h, max(1,250000//w)):
            b._check_cancel(cancelled)
            rows,cols=np.nonzero(missing[first:first+max(1,250000//w)])
            if not rows.size:continue
            rows+=first
            total=np.zeros(rows.size);n=np.zeros(rows.size,dtype=np.uint8)
            for dy in (-1,0,1):
                for dx in (-1,0,1):
                    if not (dy or dx):continue
                    y=rows+dy;x=cols+dx
                    ix=np.flatnonzero((y>=0)&(y<h)&(x>=0)&(x<w))
                    ix=ix[valid[y[ix],x[ix]]]
                    total[ix]+=data[y[ix],x[ix]]
                    n[ix]+=1
            use=n>0
            data[rows[use],cols[use]]=total[use]/n[use]
            missing[rows[use],cols[use]]=False
            changed+=int(use.sum())
        if not changed:
            raise ValueError(f'Quedan {int(missing.sum())} celdas sin conexión D8 con P₀ válido. Revise la cobertura.')
        valid=mask & ~missing
        rounds+=1
    return count,rounds


def read_po_grid(grid, source, *, cancelled=lambda:False):
    """Align P₀ to the catchment and fill gaps locally without editing the source."""
    b._check_cancel(cancelled)
    ds=b._open_raster(source,'P₀ recortado')
    wkt=ds.GetProjectionRef()
    if not wkt:
        raise ValueError('El ráster P₀ no tiene CRS.')
    h,w=grid.mask.shape
    x,dx,_,y,_,dy=grid.gt
    opts=gdal.WarpOptions(format='MEM',outputBounds=(x,y+h*dy,x+w*dx,y),
                         width=w,height=h,dstSRS=grid.wkt,resampleAlg='average',
                         dstNodata=NODATA,outputType=gdal.GDT_Float64,
                         callback=lambda *_:int(not cancelled()))
    aligned=gdal.Warp('',ds,options=opts)
    b._check_cancel(cancelled)
    if aligned is None:
        raise ValueError('No se pudo alinear el ráster P₀ a la malla D8.')
    data=aligned.GetRasterBand(1).ReadAsArray()
    valid=grid.mask&np.isfinite(data)&(data>=0)&(data!=NODATA)
    percent=100*int(valid.sum())/int(grid.mask.sum())
    grid.po_filled_cells,grid.po_fill_rounds=_fill_d8(data,grid.mask,valid,cancelled)
    sr=osr.SpatialReference();sr.ImportFromWkt(wkt);sr.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    target=osr.SpatialReference();target.ImportFromWkt(grid.wkt);target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    pgt=ds.GetGeoTransform()
    equal=(sr.IsSame(target) and abs(pgt[1]-dx)<1e-8 and abs(pgt[5]-dy)<1e-8
           and pgt[2]==0 and pgt[4]==0
           and abs((pgt[0]-x)/dx-round((pgt[0]-x)/dx))<1e-6
           and abs((pgt[3]-y)/dy-round((pgt[3]-y)/dy))<1e-6)
    grid.po=np.where(grid.mask,data,NODATA)
    grid.po_coverage_pct=percent
    grid.po_sampling=('Malla P₀ coincidente con D8' if equal else
                      'P₀ remuestreado por promedio espacial a la malla D8; se pierde variabilidad subcelda')
    if grid.po_filled_cells:
        coverage=f'{percent:.2f}'.replace('.',',')
        grid.po_sampling += (f' · Cobertura original {coverage} % · {grid.po_filled_cells} celdas '
                             f'con media de vecinas D8 ({grid.po_fill_rounds} rondas)')
    return grid


def _write(path,grid,array,dtype,nodata,description,unit=''):
    h,w=grid.mask.shape
    ds=gdal.GetDriverByName('GTiff').Create(str(path),w,h,1,dtype,
         options=['TILED=YES','COMPRESS=DEFLATE','BIGTIFF=IF_SAFER'])
    if ds is None:raise OSError(f'No se pudo crear {path.name}.')
    ds.SetGeoTransform(grid.gt);ds.SetProjection(grid.wkt)
    ds.SetMetadataItem('HIDROCAUMAX_PRODUCT','CLARK_MODCLARK')
    band=ds.GetRasterBand(1);band.SetNoDataValue(nodata);band.SetDescription(description)
    if unit:band.SetUnitType(unit)
    if band.WriteArray(array)!=0:raise OSError(f'No se pudo escribir {path.name}.')
    ds.FlushCache();ds=None


def export_travel_layers(folder,grid,result,*,cancelled=lambda:False):
    """Write only the D8 travel-time rasters needed by the QGIS button."""
    from pathlib import Path
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    b._check_cancel(cancelled)
    distance=np.where(grid.mask,grid.distances,NODATA)
    time=grid.travel_hours(result['tc_h'])
    _write(folder/'distancia_flujo_m.tif',grid,distance,gdal.GDT_Float64,NODATA,
           'Distancia D8 al cierre','m')
    b._check_cancel(cancelled)
    _write(folder/'tiempo_viaje_h.tif',grid,time,gdal.GDT_Float32,NODATA,
           'Tiempo de viaje D8 al cierre','h')
    if 'modclark_ki' in result['methods']:
        ki=np.full(grid.mask.shape,NODATA,dtype=np.float32)
        ki[grid.mask]=result['travel_seconds']*(result['r_h']/result['tc_h'])/3600
        _write(folder/'ki_modclark_h.tif',grid,ki,gdal.GDT_Float32,NODATA,
               'ModClark (distribuido) · Kᵢ','h')
    b._check_cancel(cancelled)
    return folder


def export_spatial(folder,grid,tc_h,class_count=10,*,cancelled=lambda:False):
    """Write travel times, isochrone classes, polygons and aligned Po/CN."""
    folder=Path(folder)
    b._check_cancel(cancelled)
    time=grid.travel_hours(tc_h)
    classes=np.where(grid.mask,np.clip(np.ceil(time/tc_h*class_count),1,class_count),0).astype(np.int16)
    _write(folder/'distancia_flujo_m.tif',grid,np.where(grid.mask,grid.distances,NODATA),gdal.GDT_Float64,NODATA,'Distancia D8 al cierre','m')
    _write(folder/'tiempo_viaje_h.tif',grid,time,gdal.GDT_Float32,NODATA,'Tiempo de viaje HEC ModClark','h')
    _write(folder/'isocronas.tif',grid,classes,gdal.GDT_Int16,0,'Clases de isocronas')
    if grid.po is not None:
        from .clark_engine import equivalent_cn
        _write(folder/'po_malla_d8_mm.tif',grid,grid.po,gdal.GDT_Float32,NODATA,'P₀ inicial en celdas D8','mm')
        _write(folder/'nc_equivalente.tif',grid,np.where(grid.mask,equivalent_cn(np.maximum(grid.po,0)),NODATA),gdal.GDT_Float32,NODATA,'NC equivalente (Ia/S=0,2)')
    b._check_cancel(cancelled)
    return _polygonize(folder/'isocronas.tif',folder/'isocronas.gpkg',grid,tc_h,class_count,cancelled)


def schematic_hec_grid(analysis,tc_h,*,cancelled=lambda:False):
    """Illustrative allocation only, not a HEC or D8 travel-time calculation.

    Order cells by straight-line distance from the outlet and invert HEC's
    theoretical cumulative area law. This yields an approximate spatial
    illustration with the analytical area distribution, without implying
    real flow paths or changing the hydrograph. Use a capped display grid.
    """
    geom=ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
    if geom is None or geom.IsEmpty() or not geom.IsValid():
        raise ValueError('Divisoria no válida para el esquema de Clark.')
    x0,x1,y0,y1=geom.GetEnvelope()
    dx=float(analysis.cell_width);dy=float(analysis.cell_height)
    factor=max(1.,math.sqrt((x1-x0)*(y1-y0)/(dx*dy*500000.)))
    dx*=factor;dy*=factor
    w=max(1,math.ceil((x1-x0)/dx));h=max(1,math.ceil((y1-y0)/dy))
    if w*h>MAX_GRID_CELLS:raise ValueError('La malla del esquema es demasiado grande.')
    gt=(x0,dx,0.,y1,0.,-dy)
    m=gdal.GetDriverByName('MEM').Create('',w,h,1,gdal.GDT_Byte)
    m.SetGeoTransform(gt);m.SetProjection(analysis.crs_wkt)
    _rasterize_basin_mask(m,analysis.geometry_wkb,analysis.crs_wkt)
    mask=m.ReadAsArray()!=0
    if not mask.any():raise ValueError('El esquema no contiene celdas dentro de la cuenca.')
    b._check_cancel(cancelled)
    rr,cc=np.nonzero(mask)
    distances=np.hypot(x0+(cc+.5)*dx-analysis.outlet_x,y1-(rr+.5)*dy-analysis.outlet_y)
    order=np.argsort(distances,kind='stable')
    rank=np.empty(len(order),dtype=float)
    rank[order]=(np.arange(len(order))+.5)/len(order)
    # Inverse of the analytical HEC time-area CDF.
    fraction=np.where(rank<=.5,(rank/math.sqrt(2))**(2/3),
                      1-((1-rank)/math.sqrt(2))**(2/3))
    time=np.full(mask.shape,NODATA,dtype=float);time[mask]=fraction*tc_h
    return TravelGrid(time,mask,gt,analysis.crs_wkt,dx*dy),time


def export_hec_schematic(folder,analysis,tc_h,class_count=10,*,cancelled=lambda:False):
    folder=Path(folder)
    grid,time=schematic_hec_grid(analysis,tc_h,cancelled=cancelled)
    classes=np.where(grid.mask,np.clip(np.ceil(time/tc_h*class_count),1,class_count),0).astype(np.int16)
    _write(folder/'clark_hec_tiempo_orientativo_h.tif',grid,time,gdal.GDT_Float32,NODATA,
           'Clark (discreto) · tiempo orientativo por distancia y cuantiles, no tiempo de flujo real','h')
    _write(folder/'clark_hec_isocronas_orientativas.tif',grid,classes,gdal.GDT_Int16,0,'Clark (discreto) · isocronas orientativas')
    return _polygonize(folder/'clark_hec_isocronas_orientativas.tif',folder/'clark_hec_isocronas_orientativas.gpkg',
                       grid,tc_h,class_count,cancelled)


def _polygonize(raster,vector,grid,tc_h,class_count,cancelled):
    ds=gdal.Open(str(raster))
    band=ds.GetRasterBand(1)
    store=ogr.GetDriverByName('GPKG').CreateDataSource(str(vector))
    ref=osr.SpatialReference();ref.ImportFromWkt(grid.wkt)
    layer=store.CreateLayer('isocronas',ref,ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn('clase',ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn('desde_h',ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn('hasta_h',ogr.OFTReal))
    if gdal.Polygonize(band,band.GetMaskBand(),layer,0,[],callback=lambda *_:int(not cancelled())) not in (0,None):
        raise ValueError('No se pudieron vectorizar las isocronas.')
    b._check_cancel(cancelled)
    layer.StartTransaction()
    try:
        for i,feat in enumerate(layer):
            if i%500==0:b._check_cancel(cancelled)
            cls=int(feat['clase'])
            feat.SetField('desde_h',(cls-1)*tc_h/class_count)
            feat.SetField('hasta_h',cls*tc_h/class_count)
            if layer.SetFeature(feat)!=0:raise OSError('Error al escribir isocronas.')
        layer.CommitTransaction()
    except Exception:
        layer.RollbackTransaction()
        raise
    store=None;ds=None
    return vector
