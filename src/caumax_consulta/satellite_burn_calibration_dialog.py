"""Local workflow for independent historical cases, frozen models and new predictions."""
from pathlib import Path
import math
import tempfile
from uuid import uuid4

import numpy as np
from osgeo import osr, gdal
from qgis.PyQt.QtWidgets import QFileDialog, QInputDialog, QMessageBox
from . import satellite_burn_calibration as calibration
from .satellite_burn_io import _read, _same_grid, COLORS
from .satellite_fire_reference import vector_reference

def grid_context(grid):
    crs=osr.SpatialReference()
    if crs.ImportFromWkt(grid['wkt'])!=0 or not crs.IsProjected() or not math.isclose(crs.GetLinearUnits(),1.):
        raise ValueError('La calibración requiere una malla proyectada en metros.')
    gt=grid['gt']
    if gt[2]!=0 or gt[4]!=0 or not math.isclose(gt[1],-gt[5]) or gt[1]<=0 or gt[1]>30:
        raise ValueError('Requiere celdas cuadradas de hasta 30 m.')
    wgs=osr.SpatialReference(); wgs.ImportFromEPSG(4326)
    for spatial in (crs,wgs):
        spatial.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform=osr.CoordinateTransformation(crs,wgs)
    points=[transform.TransformPoint(*gdal.ApplyGeoTransform(gt,x,y))[:2]
            for x in (0,grid['width']) for y in (0,grid['height'])]
    xs,ys=zip(*points)
    return gt[1],[min(xs),min(ys),max(xs),max(ys)]

def _independent_reference(parent):
    options=['GeoTIFF binario alineado','Perímetro y cobertura vectoriales']
    choice,ok=QInputDialog.getItem(parent,'Referencia independiente','Tipo de referencia',options,0,False)
    if not ok:
        return None
    if choice==options[0]:
        path,_=QFileDialog.getOpenFileName(parent,'Referencia: 0/no quemado, 1/quemado, NoData/sin evaluar','','GeoTIFF (*.tif *.tiff)')
        return _read(Path(path),parent.grid) if path else None
    filters='Polígonos (*.gpkg *.shp *.geojson *.json)'
    burned,_=QFileDialog.getOpenFileName(parent,'Perímetro quemado independiente','',filters)
    if not burned:
        return None
    surveyed,_=QFileDialog.getOpenFileName(parent,'Superficie realmente evaluada','',filters)
    return vector_reference(burned,surveyed,parent.grid) if surveyed else None

def _save_case(parent):
    if parent.score is None:
        raise ValueError('No se conserva la puntuación automática original.')
    res,bounds=grid_context(parent.grid)
    if QMessageBox.question(parent,'Caso independiente','Usa cartografía independiente de la clasificación, con quemado y no quemado realmente evaluados. '
                'No uses la revisión humana de esta imagen ni mapas de menor resolución remuestreados. ¿Confirmas?')!=QMessageBox.Yes:
        return
    event,ok=QInputDialog.getText(parent,'Identificar incendio','Identificador estable (lugar, fecha o código oficial; mismo ID en todas las escenas del incendio)')
    if not ok:
        return
    source,ok=QInputDialog.getText(parent,'Referencia','Organismo, producto, fecha y versión de la referencia independiente')
    if not ok:
        return
    reference=_independent_reference(parent)
    if reference is None:
        return
    case=calibration.make_case(parent.score,reference,event_id=event,source=source,
                                dates=parent.dates,bounds=bounds,resolution=res)
    path,_=QFileDialog.getSaveFileName(parent,'Guardar caso histórico',str(parent.output_folder/'caso_incendio.json'),'JSON (*.json)')
    if path:
        calibration.save_json(path,case)
        QMessageBox.information(parent,'Caso guardado',f'{sum(case["total"])} píxeles válidos. El archivo conserva conteos por intervalo, no modifica las clasificaciones.')

def _fit(parent):
    train,_=QFileDialog.getOpenFileNames(parent,'Ajuste: al menos tres incendios completos de la misma estación','','JSON (*.json)')
    if not train:
        return
    holdout,_=QFileDialog.getOpenFileNames(parent,'Prueba independiente: al menos dos incendios diferentes de la misma estación','','JSON (*.json)')
    if not holdout:
        return
    model=calibration.fit([calibration.read_json(f) for f in train],[calibration.read_json(f) for f in holdout])
    brier=model['macro_brier']; baseline=model['macro_baseline_brier']
    detail='Brier medio por incendio: '+(f'{brier:.4f}' if brier is not None else 'no evaluable')
    detail+=' · referencia climatológica: '+(f'{baseline:.4f}' if baseline is not None else 'no evaluable')
    detail+='\nSe guarda también la frecuencia observada por intervalo (tabla de fiabilidad). Modelo solo para la misma estación y resolución.\n'+'\n'.join(f"{e['event_id']}: cobertura {100*e['coverage']:.1f} %" for e in model['holdout'])
    QMessageBox.information(parent,'Prueba histórica independiente',('Modelo utilizable como calibración experimental.' if model['accepted'] else
                            'Modelo rechazado: no se permite aplicarlo.')+'\n'+detail)
    path,_=QFileDialog.getSaveFileName(parent,'Guardar modelo y evaluación',str(parent.output_folder/'calibracion_incendios.json'),'JSON (*.json)')
    if path:
        calibration.save_json(path,model)

def export_prediction(root,grid,score,model,dates):
    """Separate immutable experimental output, never replace either review raster."""
    res,bounds=grid_context(grid)
    prob=calibration.apply(score,model,resolution=res,dates=dates,bounds=bounds)
    valid=np.isfinite(prob)
    if not valid.any():
        raise ValueError('Ningún intervalo de puntuación de este caso está respaldado por el modelo.')
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root,prefix='.hc-') as tmp:
        folder=Path(tmp)/'prediccion'; folder.mkdir()
        for filename,array,dtype,nodata,kind in (
                ('probabilidad_calibrada_experimental.tif',np.where(valid,prob,-9999.),gdal.GDT_Float32,-9999.,'EVENT_CALIBRATED_PROBABILITY_EXPERIMENTAL'),
                ('clases_calibradas_experimentales.tif',np.where(valid,np.digitize(prob,[.2,.4,.6,.8]),255).astype(np.uint8),
                 gdal.GDT_Byte,255,'EVENT_CALIBRATED_CLASSES_EXPERIMENTAL')):
            path=folder/filename
            ds=gdal.GetDriverByName('GTiff').Create(str(path),grid['width'],grid['height'],1,dtype,options=['TILED=YES','COMPRESS=DEFLATE'])
            if ds is None:
                raise OSError('No se pudo crear el GeoTIFF calibrado.')
            ds.SetGeoTransform(grid['gt']); ds.SetProjection(grid['wkt'])
            ds.SetMetadata({'HIDROCAUMAX_PRODUCT':kind,'SCORE_KIND':calibration.SCORE,'MODEL':'EVENT_BLOCKED_ISOTONIC_V1'})
            band=ds.GetRasterBand(1); band.SetNoDataValue(nodata)
            if dtype==gdal.GDT_Byte:
                palette=gdal.ColorTable()
                for i,color in enumerate(COLORS):
                    palette.SetColorEntry(i,(*color,255))
                palette.SetColorEntry(255,(0,0,0,0)); band.SetRasterColorTable(palette)
                band.SetRasterColorInterpretation(gdal.GCI_PaletteIndex)
            if band.WriteArray(array)!=0:
                raise OSError('No se pudo guardar el GeoTIFF calibrado.')
            band=None; ds.FlushCache(); ds=None
            check=gdal.Open(str(path)); _same_grid(check,grid); check=None
        calibration.save_json(folder/'modelo_y_prediccion.json',dict(model=model,dates=list(dates),bounds=bounds,
                        valid_cells=int(valid.sum()),score_cells=int(np.isfinite(score).sum()),
                        class_cuts=[.2,.4,.6,.8],note='Producto independiente de la clasificación automática heurística y de la supervisada.'))
        dest=root/('calibracion_experimental_'+uuid4().hex[:12])
        folder.rename(dest)
    return dest

def _apply(parent):
    if parent.score is None:
        raise ValueError('No se conserva la puntuación automática original.')
    path,_=QFileDialog.getOpenFileName(parent,'Modelo aprobado con prueba independiente','','JSON (*.json)')
    if path:
        folder=export_prediction(parent.output_folder/'revision_incendios',parent.grid,parent.score,
                                 calibration.read_json(path),parent.dates)
        QMessageBox.information(parent,'Resultado experimental guardado',str(folder)+'\nNo se han modificado las clasificaciones automática ni supervisada.')

def calibration_menu(parent):
    options=['Registrar incendio histórico con referencia independiente','Ajustar modelo y evaluar incendios separados',
             'Aplicar modelo aprobado a este nuevo incendio']
    choice,ok=QInputDialog.getItem(parent,'Calibración experimental','Operación',options,0,False)
    if ok:
        try:
            (_save_case,_fit,_apply)[options.index(choice)](parent)
        except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError) as error:
            QMessageBox.warning(parent,'Calibración no completada',str(error))
