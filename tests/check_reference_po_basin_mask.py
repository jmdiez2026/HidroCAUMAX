"""Regression: native reference values, area weights, MDT-dependent display.

Run with QT_QPA_PLATFORM=offscreen PYTHONPATH=src /usr/bin/python3 tests/check_reference_po_basin_mask.py.
No external data or writes to packaged rasters.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import hashlib
import math

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import QgsApplication, QgsProject

from caumax_consulta import boundary_layers, crop_buffer_view
from caumax_consulta.basin_hydrology import basin_raster_mean, basin_fingerprint, po_source_statistics
from caumax_consulta.po_clip import (PoClipTask, clip_layer_path, clip_po_to_basin,
                                      publish_clipped_raster, set_buffer_visible, BUFFER_BAND_PROPERTY,
                                      CLIP_VIEW_FILES_PROPERTY)
from caumax_consulta.crop_edit import read_edit_grid

app = QgsApplication([], False)
app.initQgis()
srs = osr.SpatialReference()
srs.ImportFromEPSG(25830)
wkt = srs.ExportToWkt()

def rectangle(x0, y0, x1, y1, mdt):
    geom = ogr.CreateGeometryFromWkt(f'POLYGON (({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')
    return SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()), crs_wkt=wkt,
                           area_m2=geom.GetArea(), cell_width=mdt, cell_height=mdt)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

with TemporaryDirectory() as tmp:
    folder = Path(tmp)
    boundary_layers.storage_directory = lambda: folder
    for kind, size in [('po500', 500), ('po', 100)]:
        path = folder / f'{kind}_original.tif'
        source = gdal.GetDriverByName('GTiff').Create(str(path), 3, 2, 1, gdal.GDT_Float32)
        t = (0, size, 0, 2*size, 0, -size)
        source.SetGeoTransform(t)
        source.SetProjection(wkt)
        band = source.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteArray(np.array([[10, 30, -9999], [10, 30, -9999]], dtype=np.float32))
        band = source = None
        original_hash = digest(path)

        basin = rectangle(.25*size, .25*size, 1.25*size, 1.75*size, 500)
        means = []
        # Same outline, different MDT metadata: means must be bit-for-bit equal.
        # With a different outline, the original pixel area weights change.
        for mdt in (500,25,5,2,.5):
            basin.cell_width = basin.cell_height = mdt
            stats = basin_raster_mean(basin, path, statistics=True)
            assert stats['status'] == 'ok' and abs(stats['mean_mm']-15) < 1e-10, stats
            means.append(stats['mean_mm'])
        finer_outline = rectangle(.05*size, .25*size, 1.05*size, 1.75*size, 5)
        stats = basin_raster_mean(finer_outline, path, statistics=True)
        assert abs(stats['mean_mm']-11) < 1e-10, stats
        # A polygon smaller than one native pixel, and a pixel touching valid and NoData.
        small = rectangle(.02*size,.02*size,.04*size,.04*size,.5)
        assert basin_raster_mean(small,path)['mean_mm']==10
        partial = rectangle(1.75*size,.25*size,2.25*size,1.75*size,25)
        pstats=basin_raster_mean(partial,path,statistics=True)
        assert pstats['status']=='partial' and pstats['mean_mm']==30
        assert abs(pstats['valid_fraction']-.5)<1e-9

        basin.cell_width = basin.cell_height = 25
        clip = folder / f'{kind}_crop.tif'
        task=PoClipTask(1,path,basin.geometry_wkb,wkt,clip,lambda *a:None,
                        kind=kind,buffer_metres=50,buffer_all_touched=True,restore_official_for=basin)
        assert task.run(), task.error
        assert task.official_stats['mean_mm'] == 15
        cropped = gdal.Open(str(clip))
        ct=cropped.GetGeoTransform()
        vals=cropped.ReadAsArray()
        assert ct[1]==size and ct[5]==-size
        assert np.all(np.isin(vals,[10,30,-9999]))
        native_hash=digest(clip)
        cropped=None
        last_spacing = math.inf
        for mdt in (500,25,5,2,.5):
            layer=publish_clipped_raster(clip,kind,replace_previous=False,
                    view_geometry=(basin.geometry_wkb,wkt),show_buffer=False,view_mdt_metres=mdt)
            assert layer.isValid() and clip_layer_path(layer) == clip
            assert layer.renderer().alphaBand()==2
            assert layer.customProperty(BUFFER_BAND_PROPERTY)==2
            grid=gdal.Open(layer.source())
            gt=grid.GetGeoTransform()
            spacing=gt[1]
            assert spacing==min(mdt,size),(spacing,mdt,size)
            assert spacing <= last_spacing
            last_spacing=spacing
            # At selected native value centres, even the fine view retains
            # original values. No linear interpolation or invented Po.
            cols=np.array([int((x*size-gt[0])/spacing) for x in (.1,.9,1.1)])
            row=int((gt[3]-size)/spacing)
            assert np.array_equal(grid.GetRasterBand(1).ReadAsArray(int(cols[0]),row,1,1),[[10]])
            assert np.array_equal(grid.GetRasterBand(1).ReadAsArray(int(cols[2]),row,1,1),[[30]])
            if mdt < size:
                for x,y,expected in [(.1,.5,0),(.5,.5,255),(1.4,.5,0),(1.1,.5,255)]:
                    c=int((x*size-gt[0])/spacing)
                    r=int((gt[3]-y*size)/spacing)
                    if 0<=c<grid.RasterXSize and 0<=r<grid.RasterYSize:
                        assert grid.GetRasterBand(2).ReadAsArray(c,r,1,1)[0,0]==expected,(kind,mdt,x,y)
            assert digest(clip)==native_hash
            # Buffer is purely visual and reversible.
            set_buffer_visible(layer,True)
            assert layer.renderer().alphaBand()==-1
            set_buffer_visible(layer,False)
            assert layer.renderer().alphaBand()==2
            grid=None
            QgsProject.instance().removeMapLayer(layer.id())
        edit_grid=read_edit_grid(clip,path,kind,basin_fingerprint(basin))
        assert edit_grid.transform[1]==size
        assert digest(path)==original_hash
        # Artificial cap: fine mask remains aligned, no coarsening of source.
        d=gdal.Open(str(clip))
        saved_limit=crop_buffer_view.MAX_REFERENCE_VIEW_PIXELS
        crop_buffer_view.MAX_REFERENCE_VIEW_PIXELS=100
        gt,nx,ny=crop_buffer_view.reference_view_grid(d,.5)
        assert nx*ny<=100 and gt[1]<=size and size/gt[1]>=1
        crop_buffer_view.MAX_REFERENCE_VIEW_PIXELS=saved_limit
        d=None
        print(f'{kind}: malla {size} m; P₀ 15 → 11 mm solo al variar la geometría; 5 MDT, NoData, buffer, edición y fuente verificados.')
    project=QgsProject.instance()
    project.clear()
print('Prueba de las dos referencias completada.')
