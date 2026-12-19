"""Explicit, opt-in empirical P0 check; never edits a saved project or native dataset.

Run with QGIS's Python and PYTHONPATH=src. Uses real IGN DTM, real WFS/native
cover and the chosen hydrologic group dataset. A run can be technically
consistent while its land-cover equivalences remain provisional.
"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]


def verify_result(analysis, target, result):
    """Compare output reconstructed from disk, table balance and diagnostic band."""
    from osgeo import gdal
    from caumax_consulta.internal_po import internal_po_statistics
    a = analysis.area_m2
    stats = result['stats']
    valid = stats['valid_area_m2']
    rows = result['rows']
    area = math.fsum(r['area_km2']*1e6 for r in rows)
    integral = math.fsum(r['area_km2']*1e6*r['po'] for r in rows)
    def close(x,y):
        if not math.isclose(x,y,rel_tol=1e-7,abs_tol=1e-5):
            raise ValueError(f'Balance de superficie/P₀ incompatible: {x} != {y}')
    close(area,valid)
    if stats.get('mean_mm') is not None:
        close(integral,stats['mean_mm']*valid)
    reread=internal_po_statistics(analysis,target)['stats']
    close(reread['valid_area_m2'],valid)
    if stats.get('mean_mm') is not None:
        close(reread['mean_mm'],stats['mean_mm'])
    index=gdal.Open(str(target.with_suffix('.classes.tif')))
    if index is None or index.RasterCount!=2:
        raise ValueError('Falta el índice SIOSE con banda de diagnóstico.')
    audit=json.loads(index.GetMetadataItem('HIDROCAUMAX_SIOSE_COVERAGE_AUDIT'))
    close(math.fsum(audit.values()),a-valid)
    index=None
    return dict(mean_mm=stats.get('mean_mm'),valid_fraction=stats['valid_fraction'],
                valid_area_m2=valid,table_area_m2=area,diagnostic_m2=audit,
                mean_reconstructed_mm=reread.get('mean_mm'),
                po_grid_m=[analysis.cell_width,analysis.cell_height],
                status='valid_coverage' if stats['valid_fraction']>=.99 else 'incomplete_coverage')


def main():
    from osgeo import ogr, osr
    from qgis.core import QgsApplication
    from caumax_consulta import dem_provider, dem_hydrology, siose_layers
    from caumax_consulta.siose_ar_dialog import read_approved_rules,write_approved_po,same_source
    from caumax_consulta.siose_wfs_auxiliary import context_info,recommend
    from caumax_consulta.siose_wfs import is_wfs_code
    from caumax_consulta.siose_ar import candidate_keys
    from caumax_consulta.project_files import is_portable,read_archive
    from caumax_consulta.session_store import _decode,load_session

    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--project',type=Path,help='Proyecto guardado con MDT incrustado')
    group.add_argument('--outlet',type=float,nargs=2,metavar=('X','Y'),help='Cierre real EPSG:25830, no se ajusta automáticamente')
    p.add_argument('--half-span',type=float,default=12000,help='Semiancho inicial MDT25 en metros')
    p.add_argument('--grid5',action='store_true',help='Cruce adicional en MDT5 oficial, sobre la misma divisoria')
    src=p.add_mutually_exclusive_group()
    src.add_argument('--native',type=Path,help='GeoPackage original SIOSE AR, sin editar')
    src.add_argument('--wfs-cache',type=Path,help='Inventario WFS conservado de la propia cuenca, sin acceso a red')
    p.add_argument('--rules-log',type=Path,help='Registro de equivalencias supervisadas del mismo origen')
    p.add_argument('--groups',nargs='+',choices=['igme','hysogs'],default=['igme','hysogs'])
    p.add_argument('--output',type=Path,required=True,help='Carpeta nueva para auditoría y datos de trabajo')
    args=p.parse_args()
    out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=False)
    report={'purpose':'Validación técnica con datos reales, no certificación hidrológica de las equivalencias',
            'status':'started','runs':[], 'stages':[]}
    def save():
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    def stage(name):
        report['stages'].append(name);save();print(name,flush=True)
    def download(bounds,wkt,grid):
        options=dem_provider.discover_resolutions(bounds,wkt,resolutions=(float(grid),))
        if not options or not options[0].available:
            raise ValueError(f'MDT {grid} m no disponible: {options[0].status if options else "sin opción"}')
        path=out/f'MDT{grid}.tif'
        dem_provider.download_dem(options[0],bounds,wkt,path)
        return path
    app=QgsApplication([],False);app.initQgis()
    try:
        stage('01 · Divisoria y MDT')
        project_state={}
        if args.project:
            if is_portable(args.project):
                folder=out/'project';folder.mkdir()
                data=read_archive(args.project,folder)
                saved=_decode(data['session'])
            else:
                saved=load_session(args.project)
            analysis=saved.analysis
            project_state=(saved.smoothing_state or {}).get('basin_hydrology') or {}
            dem=Path(str(saved.query.dem_path).split('|',1)[0])
            if not dem.is_file():
                raise ValueError('Falta el MDT activo del proyecto; adjunte el proyecto portátil con datos.')
            report['basin_source']='proyecto guardado'
        else:
            ref=osr.SpatialReference();ref.ImportFromEPSG(25830)
            wkt=ref.ExportToWkt(); x,y=args.outlet; r=args.half_span
            dem=download((x-r,y-r,x+r,y+r),wkt,25)
            result=dem_hydrology.analyze_dem(dem,x,y,out/'d8')
            analysis=result.analysis
            report['basin_source']='delineación sobre MDT25 oficial; punto de ensayo sin ajuste'
        if analysis.touches_boundary:
            raise ValueError('Divisoria toca borde del MDT; ampliar extensión, no validar cuenca truncada.')
        geom=ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
        report['basin']={'area_km2':analysis.area_m2/1e6,'outlet':[analysis.outlet_x,analysis.outlet_y],
                         'grid_m':[analysis.cell_width,analysis.cell_height]}
        save()
        stage('02 · Coberturas SIOSE AR reales')
        info=project_state.get('po_siose_info') or {}
        cache=args.wfs_cache or (Path(info['wfs_cache_path']) if info.get('wfs_cache_path') else None)
        if args.native:
            path=args.native.resolve();pair=siose_layers.load_pair(path,analysis,0,lambda:False)
        elif cache and cache.is_file():
            from caumax_consulta.siose_wfs import current_paging_cache
            if not current_paging_cache(cache):
                raise ValueError('Inventario WFS de paginación antigua. Realice una nueva descarga comprobada.')
            path=cache.resolve();pair=siose_layers.load_pair(path,analysis,0,lambda:False)
        else:
            path,pair=siose_layers.wfs_pair(analysis,0,out/'wfs',lambda:False,lambda v:None,upgrade=True)
        inventory=pair[0]
        report['coverage_pct']=siose_layers.coverage_percent(inventory)
        report['polygons']=len(inventory[0])
        report['source']='GeoPackage original' if args.native else 'IGN WFS SIOSE AR'
        report['mosaic_area_m2']=math.fsum(inventory[2].values())
        if not siose_layers.covers_request(pair,0):
            raise ValueError('Cobertura vectorial insuficiente o no verificable (<99 %).')
        stage('03 · Equivalencias, sin sustituir coberturas no identificadas')
        choices={};reasons={};unresolved=[]
        prior,prev,why=read_approved_rules(args.rules_log) if args.rules_log else ({},{},{})
        if not args.rules_log and info.get('log') and Path(info['log']).is_file():
            record,old_choices,old_reasons=read_approved_rules(info['log'])
            if same_source(record,path): prior,prev,why=record,old_choices,old_reasons
        if args.rules_log and not same_source(prior,path):
            raise ValueError('Registro de equivalencias de un origen distinto.')
        for key in inventory[2]:
            if key in prev:
                choices[key],reasons[key]=prev[key],why[key]
            elif is_wfs_code(key[0]):
                value,note=recommend(key[0],context_info(key))
                if value:
                    choices[key],reasons[key]=value,note
                else:
                    unresolved.append(key)
            else:
                unresolved.append(key)
        report['unresolved']=[dict(key=k,area_m2=inventory[2][k],candidates=candidate_keys(k)) for k in unresolved]
        if unresolved:
            raise ValueError(f'{len(unresolved)} equivalencias pendientes de revisión; no se fuerza un P₀.')
        report['equivalence_status']='contiene hipótesis automáticas' if any(
            is_wfs_code(k[0]) and k not in prev for k in choices) else 'registro supervisado aportado'
        stage('04 · Ráster y balance por cada grupo hidrológico')
        soils={'hysogs': ROOT/'src/caumax_consulta/data/HYSOGs250m_Espana.tif','igme':None}
        def grids():
            yield analysis,dem
            if args.grid5 and not math.isclose(analysis.cell_width,5):
                xmin,xmax,ymin,ymax=geom.GetEnvelope()
                try:
                    fine=download((xmin-50,ymin-50,xmax+50,ymax+50),analysis.crs_wkt,5)
                except Exception as exc:
                    report['runs'].append({'po_grid_m':[5.,5.],'status':'error','message':str(exc)})
                    save()
                    return
                # Same polygon on a new native DTM grid, not a new delineation.
                fine_analysis=SimpleNamespace(geometry_wkb=analysis.geometry_wkb,crs_wkt=analysis.crs_wkt,
                        area_m2=analysis.area_m2,cell_width=5.,cell_height=5.)
                yield fine_analysis,fine
        for context,dtm in grids():
            for method in dict.fromkeys(args.groups):
                name=f'{method}-{context.cell_width:g}m'
                try:
                    target=out/f'Po-{name}.tif'
                    result=write_approved_po(context,dtm,soils,path,inventory,None,choices,reasons,
                              target,0,lambda:False,soil_choice={'checked':[method],'active':method})
                    run=verify_result(context,target,result)
                    run['method']=method
                except Exception as exc:
                    run={'method':method,'po_grid_m':[context.cell_width,context.cell_height],
                         'status':'error','message':str(exc)}
                report['runs'].append(run);save();print(json.dumps(run,ensure_ascii=False),flush=True)
        report['status']='technical_pass' if all(r['status']=='valid_coverage' for r in report['runs']) else 'incomplete'
        save()
        return 0 if report['status']=='technical_pass' else 2
    except Exception as exc:
        report.update(status='blocked',reason=str(exc));save();print(str(exc),file=sys.stderr,flush=True)
        return 2


if __name__=='__main__':
    sys.exit(main())
