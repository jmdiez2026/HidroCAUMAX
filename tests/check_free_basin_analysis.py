from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch, Mock
import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication,QgsCoordinateReferenceSystem,QgsProject,QgsRectangle
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.gui import QgsMapCanvas,QgsMessageBar
from caumax_consulta.caumax_bridge import NativeQuery
from caumax_consulta.terrain import analyze_basin
from caumax_consulta.basin_dialog import BasinDialog
app=QgsApplication([],False); app.initQgis()
p=QgsProject.instance();crs=QgsCoordinateReferenceSystem('EPSG:25830');p.setCrs(crs)
w=QMainWindow();c=QgsMapCanvas(w);c.setDestinationCrs(crs);c.setExtent(QgsRectangle(400000,4599700,400300,4600000));bar=QgsMessageBar(w)
iface=SimpleNamespace(mainWindow=lambda:w,mapCanvas=lambda:c,messageBar=lambda:bar)
with tempfile.TemporaryDirectory() as td:
 path=Path(td);code=np.zeros((12,12),np.uint8)
 for row in range(3,8):
  for col in range(3,8):
   if col<7:code[row,col]=1
   elif row<7:code[row,col]=4
   else:code[row,col]=0
 for name,arr,dtype in [('mdt',100+np.indices((12,12))[0]*-2+np.indices((12,12))[1]*-2,gdal.GDT_Float32),('d8',code,gdal.GDT_Byte)]:
  ds=gdal.GetDriverByName('GTiff').Create(str(path/(name+'.tif')),12,12,1,dtype);ds.SetProjection(crs.toWkt());ds.SetGeoTransform((400000,25,0,4600000,0,-25));ds.GetRasterBand(1).WriteArray(arr);ds=None
 x,y=400187.5,4599812.5
 a=analyze_basin(str(path/'d8.tif'),str(path/'mdt.tif'),x,y,upstream_only=False)
 assert not a.touches_boundary
 q=NativeQuery(None,None,x+2,y+2,crs,str(path/'d8.tif'),str(path/'mdt.tif'),'MDT25 oficial · punto libre',source_kind='free_basin')
 with patch('caumax_consulta.resolution_controller.ResolutionController.discover'), patch.object(BasinDialog,'_calculate_auto_basin_hydrology'), patch('caumax_consulta.boundary_layers.storage_directory',return_value=path):
  dlg=BasinDialog(q,iface,w,initial_analysis=a)
  assert dlg.analysis is a
  assert dlg.rational_frequency_widget is not None
  assert dlg.quantiles_widget.snapshot() is None
  assert dlg._boundary_layers.layers['original'].source().endswith('.shp')
  assert dlg._resolution_controller.active_key=='25'
  print('SUCCESS: free analysis with visible shapefile, no CAUMAX flow, initial MDT25')
  dlg.dispose();dlg.close();app.processEvents()
 p.clear()
