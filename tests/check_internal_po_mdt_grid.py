"""Regression: CLC generates a genuinely new P₀ grid at the active MDT resolution.

Run with QT_QPA_PLATFORM=offscreen PYTHONPATH=src /usr/bin/python3 tests/check_internal_po_mdt_grid.py.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import math
import numpy as np
from osgeo import gdal, ogr, osr
from caumax_consulta.basin_hydrology import basin_raster_mean
from caumax_consulta.internal_po import compute_internal_po
from caumax_consulta.po_clip import po_filename_for_grid

srs = osr.SpatialReference()
srs.ImportFromEPSG(25830)
wkt = srs.ExportToWkt()

def polygon(x0,y0,x1,y1):
    return bytes(ogr.CreateGeometryFromWkt(f'POLYGON (({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))').ExportToWkb())

def grid(path, step, value, extent=50):
    n=max(3,math.ceil(extent/step))
    ds=gdal.GetDriverByName('GTiff').Create(str(path), n,n,1,gdal.GDT_Float32)
    ds.SetGeoTransform((0,step,0,n*step,0,-step))
    ds.SetProjection(wkt)
    ds.GetRasterBand(1).Fill(value)
    ds=None

geom=polygon(10,10,40,40)
clc=SimpleNamespace(crs_wkt=wkt,buffered_features=(),features=[
    SimpleNamespace(geometry_wkb=polygon(10,10,24.5,40),po_code='11100'),
    SimpleNamespace(geometry_wkb=polygon(24.5,10,40,40),po_code='11200')])
with TemporaryDirectory() as tmp:
    folder=Path(tmp)
    soil=folder/'soil.tif'
    grid(soil,25,3,1500)
    for step in (500,25,5,2,.5):
        dem=folder/f'dem_{step}.tif'
        grid(dem,step,100)
        analysis=SimpleNamespace(geometry_wkb=geom,crs_wkt=wkt,area_m2=900,
                                 cell_width=step,cell_height=step)
        output=folder/f'po_{step}.tif'
        result=compute_internal_po(analysis,dem,soil,clc,output)
        raster=gdal.Open(str(output))
        classes=gdal.Open(str(output.with_suffix('.classes.tif')))
        gt=raster.GetGeoTransform()
        assert gt==classes.GetGeoTransform() and gt[1]==step and gt[5]==-step
        assert raster.GetMetadataItem('HIDROCAUMAX_PRODUCT')=='INTERNAL_PO'
        assert po_filename_for_grid('Po.tif',output)==f'Po_{step:g}x{step:g}.tif'
        direct=basin_raster_mean(analysis,output,statistics=True)
        assert direct['status']=='ok' and result['stats']['status']=='ok',(direct,result)
        assert abs(result['stats']['mean_mm']-direct['mean_mm'])<1e-6,(direct,result)
        if step==500:
            assert abs(result['stats']['mean_mm']-(14.5*1+15.5*8)/30)<1e-9
        if step==.5:
            assert abs(result['stats']['mean_mm']-(14.5*1+15.5*8)/30)<1e-9
        print(f'CLC: MDT {step:g} m, ráster {raster.RasterXSize} × {raster.RasterYSize}, P₀ {direct["mean_mm"]:.6f} mm.')
        raster=classes=None
    # Guard against displaying a stale DEM as another resolution.
    analysis.cell_width=analysis.cell_height=25
    try:
        compute_internal_po(analysis,dem,soil,clc,folder/'wrong.tif')
    except ValueError as exc:
        assert 'resolución' in str(exc)
    else:
        raise AssertionError('Se aceptó un MDT de resolución incorrecta.')
print('CLC: las cinco mallas y el control del MDT han superado el ensayo.')
