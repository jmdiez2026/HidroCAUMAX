"""Export a complete, dated and auditable event without touching old files."""
import csv,json,os,shutil
from uuid import uuid4
from pathlib import Path
from datetime import timedelta
import numpy as np
from .clark_engine import equivalent_cn

class _SpanishWriter:
    def __init__(self,stream):
        self.writer=csv.writer(stream,delimiter=';')
    def writerow(self,row):
        self.writer.writerow([str(v).replace('.',',') if isinstance(v,(float,np.floating)) else v for v in row])


NAMES={'clark':'Clark (discreto)','clark_d8':'Clark · tiempo-área D8','modclark_ki':'ModClark (distribuido)'}


def export_run(parent,result,context,grid,storm_label,iso_counts,cancelled=lambda:False,group_minutes=30):
    parent=Path(parent)
    parent.mkdir(parents=True,exist_ok=True)
    name='Hidrogramas_'+result['event'].start.strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8]
    stage=parent/('.'+name+'_tmp')
    dest=parent/name
    stage.mkdir()
    event=result['event'];dt=event.step_seconds;methods=result['methods'];rain=result['rain']
    try:
        if cancelled():raise InterruptedError('Exportación cancelada.')
        with (stage/'hidrogramas.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=_SpanishWriter(f)
            columns=['inicio_intervalo','fin_intervalo','lluvia_mm','lluvia_acum_mm']
            for m in methods:columns += [m+'_efectiva_mm',m+'_perdidas_mm',m+'_entrada_m3s',m+'_caudal_m3s']
            w.writerow(columns)
            cumul=0.
            for i,depth in enumerate(rain):
                if i%1024==0 and cancelled():raise InterruptedError('Exportación cancelada.')
                cumul+=depth
                a=event.start+timedelta(seconds=i*dt);b=event.start+timedelta(seconds=(i+1)*dt)
                row=[a.isoformat(sep=' '),b.isoformat(sep=' '),depth,cumul]
                for data in methods.values():
                    pe=float(data['excess_mm'][i])
                    row.extend([pe,max(0.,float(depth)-pe),data['arrival'][i],data['q'][i]])
                w.writerow(row)
        fields=('metodo','po_mm','nc_equiv','lluvia_efectiva_mm','volumen_generado_m3','volumen_salida_m3',
                'almacenado_final_m3','en_transito_m3','error_balance_m3','pico_m3s','fecha_pico_intervalo_inicio')
        with (stage/'resumen.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=_SpanishWriter(f);w.writerow(fields)
            for m,d in methods.items():
                peak=d['peak_seconds']
                w.writerow([NAMES[m],d['po_mean_mm'],float(equivalent_cn(d['po_mean_mm'])),
                    float(d['excess_mm'].sum()),d['generated_m3'],d['volume_m3'],d['storage_m3'],
                    d['transit_m3'],d['error_m3'],d['peak_m3s'],
                    (event.start+timedelta(seconds=peak)).isoformat(sep=' ') if peak is not None else ''])
        with (stage/'tiempo_area.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=_SpanishWriter(f);w.writerow(['metodo','retardo_h','fraccion_area','area_acum_pct'])
            for m,d in methods.items():
                accum=0.
                for i,value in enumerate(d['time_area']):
                    accum+=value;w.writerow([m,i*dt/3600,value,accum*100])
        from .clark_time_area import group_area
        edges,grouped=group_area(result,group_minutes)
        with (stage/'tiempo_area_intervalos.csv').open('w',encoding='utf-8-sig',newline='') as f:
            w=_SpanishWriter(f);w.writerow(['metodo','desde_h','hasta_h','area_km2','area_acum_km2','area_acum_pct'])
            for m,values in grouped.items():
                accum=0.
                for i,v in enumerate(values):
                    accum+=v;w.writerow([m,edges[i],edges[i+1],v*result['area_m2']/1e6,
                        accum*result['area_m2']/1e6,accum*100])
        summary={m:{k:float(v) if v is not None else None for k,v in d.items()
                    if k not in ('q','arrival','excess_mm','time_area')} for m,d in methods.items()}
        meta=dict(version=1,basin_fingerprint=context.fingerprint,area_m2=result['area_m2'],
                  outlet=[context.analysis.outlet_x,context.analysis.outlet_y],
                  directions=context.directions,po_source=context.po_path,po_label=context.po_label,
                  po_coverage=context.po_coverage,po_note=context.raster_note,storm=storm_label,
                  rainfall_input_ends_seconds=event.rain_ends,rainfall_input_mm=event.rain_mm,
                  start=event.start.isoformat(),end=event.end.isoformat(),dt_seconds=dt,
                  tc_h=result['tc_h'],K_h=result['r_h'],C_K_Tc=result['r_h']/result['tc_h'],
                  # Legacy keys for previously exported simulation readers.
                  R_h=result['r_h'],C_R_Tc=result['r_h']/result['tc_h'],po_mean_mm=result['po_mean_mm'],
                  antecedent_moisture=result.get('antecedent_moisture','II'),
                  po_factor=result.get('po_factor',1.),po_ii_mm=result.get('po_ii_mm',result['po_mean_mm']),
                  po_assumption='P0 inicial; Ia/S=0.2; sin beta del Método Racional',
                  baseflow='No incluido: caudal de escorrentía directa',
                  time_convention='Hora local fija. El caudal medio y el pico se fechan al inicio de su intervalo.',
                  spatial_sampling=grid.po_sampling if grid else None,
                  po_grid_coverage_pct=grid.po_coverage_pct if grid else None,
                  po_gap_fill_mm=None,
                  po_gap_method='D8_mean' if grid and grid.po_filled_cells else None,
                  po_filled_cells=grid.po_filled_cells if grid else 0,
                  po_fill_rounds=grid.po_fill_rounds if grid else 0,
                  isochrones=iso_counts,amplitud_intervalos_min=group_minutes,
                  clark_hec_esquema='Distancia recta y cuantiles de la CDF teórica; no es una isocrona física' if 'clark' in methods else None,methods=summary)
        if 'modclark_ki' in methods:
            meta['ki_model']='ModClark (distribuido): Ki = C · ti; ti = Tc · Di/Dmax. Integración trapezoidal con subpasos locales cuando Δt > 2Ki; Ki=0 implica ausencia de almacenamiento.'
        (stage/'simulacion.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
        if grid is not None:
            from .clark_spatial import export_spatial
            export_spatial(stage,grid,result['tc_h'],iso_counts,cancelled=cancelled)
            if 'modclark_ki' in methods:
                from .clark_spatial import _write,NODATA,gdal
                ki=np.full(grid.mask.shape,NODATA,dtype=np.float32)
                ki[grid.mask]=result['travel_seconds']*(result['r_h']/result['tc_h'])/3600
                _write(stage/'ki_modclark_h.tif',grid,ki,gdal.GDT_Float32,NODATA,'ModClark (distribuido) · Kᵢ','h')
        if 'clark' in methods:
            from .clark_spatial import export_hec_schematic
            export_hec_schematic(stage,context.analysis,result['tc_h'],iso_counts,cancelled=cancelled)
        if cancelled():raise InterruptedError('Exportación cancelada.')
        os.replace(stage,dest)
        return dest
    except Exception:
        shutil.rmtree(stage,ignore_errors=True)
        raise
