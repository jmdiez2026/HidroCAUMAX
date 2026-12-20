"""Freeze inputs from a live or saved IC-5.2 analysis without changing its state."""
from pathlib import Path
from dataclasses import dataclass
import math
from .basin_hydrology import basin_fingerprint

SOURCES={'miteco500':('MITECO 500 m','po_miteco_result'),
         'adr100':('AdrlBallesteros 100 m','p0_result'),
         'internal':('HidroCAUMAX CLC','po_internal_result'),
         'siose':('HidroCAUMAX SIOSE-AR','po_siose_result')}

@dataclass(frozen=True)
class BasinInputs:
    analysis: object
    directions: str
    po_path: str
    po_mean: float | None
    po_label: str
    po_coverage: float | None
    raster_note: str
    tc: float | None
    storm_ends: tuple
    storm_depths: tuple
    storm_label: str
    fingerprint: str
    dem_path: str = ''
    supervised_fire: bool = False

    @property
    def area(self):return float(self.analysis.area_m2)


def capture(dialog):
    if (getattr(dialog,'_disposed',True) or getattr(dialog,'analysis',None) is None
            or getattr(dialog,'_delineation_cleared',False)
            or getattr(dialog,'_surface_pending',False) or getattr(dialog,'_resolution_pending',False)
            or not getattr(dialog,'_surface_valid',False)):
        raise ValueError('Espere a que finalice el análisis de la cuenca.')
    a=dialog.analysis
    state=dialog.basin_hydrology_widget.snapshot() or {}
    fp=basin_fingerprint(a)
    if state.get('basin_fingerprint')!=fp:
        raise ValueError('El P₀ todavía no corresponde a la divisoria activa.')
    p0_record=dialog.rational_p0_input()
    mean=p0_record[2] if p0_record and p0_record[0]==fp else None
    storm=getattr(getattr(dialog,'storm_blocks_widget',None),'result',None)
    return _inputs(a,dialog.query,state,mean,storm,fp)


def capture_saved(saved):
    """Use the verified active resolution and saved selection, not QGIS layers."""
    a=saved.analysis
    fp=basin_fingerprint(a)
    smoothing=saved.smoothing_state or {}
    state=smoothing.get('basin_hydrology') or {}
    if state:
        if state.get('basin_fingerprint')!=fp:
            raise ValueError('El P₀ guardado no corresponde a la divisoria activa.')
        if 'po_source' not in state:
            # Follow the same legacy migration as Análisis Cuenca.
            from .basin_hydrology_widget import _normalise
            state=_normalise(state)
    source=state.get('po_source','none')
    _,key=SOURCES.get(source, ('',''))
    record=state.get(key) or {}
    mean=record.get('mean_mm') if record.get('status') in ('ok','partial') else None
    if source in ('internal','siose'):
        from .po_soil import applied_basin_mean
        mean=applied_basin_mean(state.get('po_soil'),state.get('po_'+source+'_info',{}),record,source=source)
    storm=None
    config=smoothing.get('storm_blocks') or {}
    if config.get('inputs') is not None:
        from .storm_blocks import calculate_storm
        controls=config['controls']
        try:
            storm=calculate_storm(config['inputs'],block_count=controls['block_count'],
                block_minutes=controls['block_minutes'],pattern=controls['pattern'],
                duration_mode=controls['duration_mode'],duration_hours=controls['duration_hours'])
        except (ValueError,TypeError,ArithmeticError):
            # A saved draft can have incomplete/invalid rainfall inputs.
            # Manual rainfall is still available; never invent a storm.
            pass
    return _inputs(a,saved.query,state,mean,storm,fp)


def _inputs(a,query,state,mean,storm,fp):
    source=state.get('po_source','none')
    label,key=SOURCES.get(source, ('Sin capa de P₀ seleccionada',''))
    record=state.get(key) or {}
    if mean is not None and (not math.isfinite(mean) or mean<0):
        mean=None
    # Prefer the exact edited crop; otherwise align/clip the underlying source
    # in the worker. A missing edit is an error, never silently replaced.
    path=str(record.get('edited_clip_path') or record.get('source_path') or '').split('|',1)[0]
    if record.get('status') not in ('ok','partial') or not path or not Path(path).is_file():
        path=''
    info=state.get('po_'+source+'_info',{}) if source in ('internal','siose') else {}
    note=''
    supervised_fire=bool((info.get('burn_scenario') or {}).get('approved')) if info else False
    if info:
        method=info.get('soil_method')
        label+=' · '+({'igme':'IGME-Permeabilidad','hysogs':'HYSOGs'}.get(method,method or ''))
        soil=state.get('po_soil',{})
        if soil.get('aggregate'):
            note='Clark usa el P₀ agregado elegido; ModClark usa el ráster del grupo activo (no se inventa un ráster agregado).'
        if supervised_fire:
            label+=' · posincendio supervisado'
    if source=='siose':
        from .siose_coverage import issue,approved
        choice=state.get('po_soil')
        coverage_issue=issue(choice,info,record)
        if coverage_issue:
            disposition='P₀ parcial autorizado.' if approved(choice,info,record) else 'P₀ parcial no autorizado. Revise Análisis Cuenca.'
            note=(note+' '+coverage_issue+' · '+disposition).strip()
    if record.get('edited_clip_path'):label+=' · edición supervisada'
    tc=getattr(a,'values',{}).get('tc_h')
    if tc is not None and (not math.isfinite(tc) or tc<=0):tc=None
    ends,depths,storm_label=(),(),'Aguacero de bloques pendiente de calcular'
    if storm and storm.blocks:
        ends=tuple(float(v.end_minutes)*60 for v in storm.blocks)
        depths=tuple(float(v.depth_mm) for v in storm.blocks)
        period=storm.inputs.return_period
        storm_label=(f'T={period:g} años · ' if period is not None else '')+f'{len(depths)} bloques · {sum(depths):.2f} mm · {ends[-1]/3600:.2f} h'.replace('.',',')
    directions=str(getattr(query,'directions_path','') or '').split('|',1)[0]
    if not directions or not Path(directions).is_file():
        directions=''
    dem=str(getattr(query,'dem_path','') or '').split('|',1)[0]
    if not dem or not Path(dem).is_file():dem=''
    return BasinInputs(a,directions,
                       path,mean,label,record.get('valid_fraction'),note,tc,ends,depths,storm_label,fp,dem,supervised_fire)

