"""Asynchronous analysis of native DEMs and the 100 m grid derived from MDT25.

Only a QgsTask's run method performs downloads/GDAL/hydrology work. Public
callbacks are delivered by QObject slots or QgsTask.finished on the Qt thread.
The native caudal query remains unchanged apart from its DEM/direction paths.
"""
from copy import deepcopy
from dataclasses import dataclass, replace
import hashlib
import math
from pathlib import Path
import tempfile
import time
from uuid import uuid4

from osgeo import gdal, ogr, osr
from qgis.PyQt.QtCore import QObject, pyqtSignal, pyqtSlot
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsTask


_STANDARD_RESOLUTIONS=(100.0,25.0,5.0,2.0,.5)
_FREE_COARSE_RESOLUTIONS = {'500', '100'}
_FREE_RESOLUTIONS = _FREE_COARSE_RESOLUTIONS | {'25', '5', '2'}
_FREE_LEGACY_RESOLUTIONS = {'1', '0.5'}
_MDT100_LABEL = 'MDT de 100 m · Derivado del MDT25 por media 4×4'


class _PortableResolutions(dict):
    """Runtime evidence from the archive reader, never accepted from JSON."""


def _file_stamp(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _grid_paths(variant):
    query = variant['query']
    grid = (variant['analysis'].diagnostics or {}).get('dem_hydrology') or {}
    paths = (Path(query.dem_path), Path(query.directions_path))
    if grid.get('accumulation_path'):
        paths += (Path(grid['accumulation_path']),)
    return paths


def mark_portable_resolutions(saved, folder, files):
    """Remember only the grids whose contents read_archive has just verified.

    Plain JSON and older projects without these grids retain the original
    correspondence checks. Do not follow any path outside the extracted set.
    """
    if not saved.resolution_state:
        return saved
    state = _PortableResolutions(saved.resolution_state)
    members = {Path(folder) / name: rec for name, rec in files.items()}
    state.grids = {}
    for key, variant in state['variants'].items():
        paths = _grid_paths(variant)
        if not all(path in members for path in paths):
            continue
        stamps = tuple((path, _file_stamp(path)) for path in paths)
        if all(stamp[2] == members[path]['size'] for path, stamp in stamps):
            state.grids[key] = stamps
    return replace(saved, resolution_state=state)


def _matches_saved_reference(analysis, reference, geometry):
    """The saved fine outlet must belong to this exact coarse polygon."""
    snap = (analysis.diagnostics or {}).get('outlet_snap') or {}
    if snap.get('reference_mismatch_override'):
        return False
    if snap.get('method') == 'manual_cell_d8' and snap.get('explicit_user_choice') is True:
        return True
    if snap.get('method') != 'reference_basin_d8' or not geometry:
        return False
    try:
        return (bytes.fromhex(snap['reference_geometry_wkb_hex']) == bytes(geometry)
                and osr.SpatialReference(wkt=reference.crs_wkt).IsSame(
                    osr.SpatialReference(wkt=snap['reference_crs_wkt'])))
    except (KeyError, RuntimeError, TypeError, ValueError):
        return False


@dataclass(frozen=True)
class _Mdt2Source:
    local_paths: tuple = ()
    cache_tag: str = 'regional'
    resolution_m: float = 2.0

    @property
    def provider(self):
        if self.local_paths:
            return 'GeoTIFF MDT02 local' if self.resolution_m == 2 else f'GeoTIFF MDT {self.resolution_m:g} m local'
        if self.cache_tag == 'navarra2024':
            from .navarra_mdt2 import PROVIDER
            return PROVIDER
        if self.cache_tag == 'peninsula':
            if self.resolution_m == 2:
                return 'MDT02 · hojas CNIG y coberturas autonómicas'
            resolution = f'{self.resolution_m:g}'.replace('.', ',')
            return f'MDT {resolution} m · coberturas autonómicas'
        return 'ITACyL · MDT02 PNOA-LiDAR'


def _key(resolution):
    number=float(resolution)
    if not math.isfinite(number) or number<=0:
        raise ValueError('La resolución del MDT debe ser positiva y finita.')
    return format(number,'.12g')


def base_variant_key(variants, active, fallback=None):
    """Recover the actual native terrain reference, including rational custom MDTs."""
    query = variants[active]['query']
    if getattr(query, 'source_kind', 'caumax_raster') == 'rational':
        context = getattr(query, 'rational_context', None) or {}
        transform = context.get('geotransform')
        if not isinstance(transform, (list, tuple)) or len(transform) != 6:
            raise ValueError('Falta la resolución del MDT nativo del método racional.')
        key = _key(min(abs(float(transform[1])), abs(float(transform[5]))))
        if key not in variants:
            # New single-grid projects keep the native reference in rational_context
            # and the calculator settings, without a second delineation.
            if len(variants) == 1:
                return active
            raise ValueError('El proyecto no contiene el MDT nativo del método racional.')
        return key
    if getattr(query, 'source_kind', '') == 'free_basin' and '25' in variants:
        return '25'
    return '500' if '500' in variants else fallback if fallback in variants else active


def _reference_area_m2(analysis, query=None):
    """Keep the native area reference after an explicitly adjusted closure."""
    diagnostic=analysis.diagnostics or {}
    snap=diagnostic.get('outlet_snap') or {}
    if getattr(query, 'source_kind', 'caumax_raster') == 'rational':
        # The embedded "Generar capas resolución mejorada" panel receives a
        # RationalTerrainQuery (paths and point only), not the portable
        # RationalBasinQuery with a frozen rational_context. Requiring that
        # snapshot here raised KeyError('area_m2'), stopping DEM discovery and
        # leaving every export button disabled. For live queries the analysed
        # native D8 watershed is the only verified area reference.
        context = getattr(query, 'rational_context', None) or {}
        area = float(context['area_m2'] if 'area_m2' in context else analysis.area_m2)
    elif (min(analysis.cell_width,analysis.cell_height)==500.0
            and snap.get('method')=='manual_cell_d8'
            and snap.get('selection_mode')=='user_selected_cell'
            and snap.get('explicit_user_choice') is True):
        area=float(snap['reference_area_m2'])
    else:
        area=float((diagnostic.get('analysis_surface') or {}).get(
            'original_area_m2',analysis.area_m2))
    if not math.isfinite(area) or area<=0:
        raise ValueError('El área original de referencia debe ser positiva y finita.')
    return area


def _discover_resolutions(bounds,crs_wkt,cancelled,progress):
    from .dem_provider import discover_resolutions
    return discover_resolutions(bounds,crs_wkt,cancelled=cancelled,progress=progress)


def _download_dem(option,bounds,crs_wkt,destination,cancelled,progress):
    step = float(getattr(option, 'resolution_m', 0))
    if isinstance(option, _Mdt2Source) and option.local_paths:
        from .local_mdt2 import prepare_local_mdt2

        return prepare_local_mdt2(option.local_paths, bounds, crs_wkt, destination,
                                  cancelled=cancelled, progress=progress, step=step)
    if not isinstance(option, _Mdt2Source):
        from .dem_provider import download_dem

        try:
            return download_dem(option, bounds, crs_wkt, destination,
                                cancelled=cancelled, progress=progress)
        except (ValueError, ConnectionError):
            _check(cancelled)
            if step not in (.5, 1, 2):
                raise

    from .national_mdt2 import prepare_fine_mdt, prepare_mdt2

    if step == 2:
        return prepare_mdt2(bounds, crs_wkt, destination, cancelled, progress,
                            preferred=getattr(option, 'cache_tag', None))
    return prepare_fine_mdt(bounds, crs_wkt, destination, cancelled, progress, step=step)


def _analyze_dem(path,x,y,cache_dir,cancelled,progress,**snap_options):
    from .dem_hydrology import analyze_dem
    return analyze_dem(path,x,y,cache_dir,cancelled=cancelled,progress=progress,**snap_options)


def _manual_analysis(context,x,y,cancelled,publish):
    from .manual_outlet import build_manual_outlet
    return build_manual_outlet(context,x,y,cancelled=cancelled,
        publish=lambda percent:publish('Recalculando desde el cierre elegido',percent))


def _engine_available():
    from .dem_hydrology import availability_engine
    return availability_engine()


def _check(cancelled):
    if cancelled():
        raise InterruptedError('La operación de resolución del MDT se ha cancelado.')


def _buffered_bounds(analysis,geometry_wkb=None):
    reference=osr.SpatialReference()
    if (reference.ImportFromWkt(str(analysis.crs_wkt))!=0 or not reference.IsProjected()
            or not math.isclose(reference.GetLinearUnits(),1.0,rel_tol=1e-8)):
        raise ValueError('La cuenca original necesita un CRS proyectado con unidades en metros.')
    geometry=ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb if geometry_wkb is None else geometry_wkb))
    if geometry is None or geometry.IsEmpty():
        raise ValueError('La cuenca original no tiene una geometría válida.')
    xmin,xmax,ymin,ymax=geometry.GetEnvelope()
    original_x,original_y=float(analysis.selected_x),float(analysis.selected_y)
    if not all(math.isfinite(value) for value in (original_x,original_y)):
        raise ValueError('El punto original de consulta debe ser finito.')
    # A manual outlet can be far from the original query. Finer DEMs still
    # start from that exact query, so both must be covered by the download.
    xmin,xmax=min(xmin,original_x),max(xmax,original_x)
    ymin,ymax=min(ymin,original_y),max(ymax,original_y)
    padding=max(2000.0,.10*max(xmax-xmin,ymax-ymin))
    return (float(xmin-padding),float(ymin-padding),
            float(xmax+padding),float(ymax+padding))


def _enlarge(bounds):
    xmin,ymin,xmax,ymax=bounds
    cx,cy=(xmin+xmax)/2,(ymin+ymax)/2
    hx,hy=(xmax-xmin)*.75,(ymax-ymin)*.75
    return cx-hx,cy-hy,cx+hx,cy+hy


def _dem_point(path,source_wkt,x,y):
    """Transform the exact selected native point; never snap it to a channel."""
    dataset=gdal.Open(str(path),gdal.GA_ReadOnly)
    if dataset is None:
        raise ValueError('El MDT descargado no se puede abrir.')
    target_wkt=dataset.GetProjectionRef()
    dataset=None
    source,target=osr.SpatialReference(),osr.SpatialReference()
    if source.ImportFromWkt(source_wkt)!=0 or target.ImportFromWkt(target_wkt)!=0:
        raise ValueError('No se puede transformar el cierre al CRS del MDT.')
    source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    point=osr.CoordinateTransformation(source,target).TransformPoint(float(x),float(y))
    if not all(math.isfinite(v) for v in point[:2]):
        raise ValueError('La transformación del punto de cierre no es finita.')
    return float(point[0]),float(point[1])


def _transform_metre_point(x, y, source_wkt, target_wkt):
    """Transform selected ground coordinates without changing their meaning."""
    source, target = osr.SpatialReference(), osr.SpatialReference()
    if source.ImportFromWkt(str(source_wkt)) != 0 or target.ImportFromWkt(str(target_wkt)) != 0:
        raise ValueError('No se puede comprobar el CRS del cierre manual.')
    source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    if source.IsSame(target):
        return float(x), float(y)
    point = osr.CoordinateTransformation(source, target).TransformPoint(float(x), float(y))
    if not all(math.isfinite(value) for value in point[:2]):
        raise ValueError('La transformación del cierre manual no es finita.')
    return float(point[0]), float(point[1])


def _build(option,bounds,basin_crs,source_crs,x,y,cache_root,snap_options,cancelled,publish):
    current=tuple(bounds)
    result=None
    for attempt in range(3):
        _check(cancelled)
        directory=Path(cache_root)/('extent_'+str(attempt))
        directory.mkdir(parents=True,exist_ok=True)
        step = float(getattr(option, 'resolution_m', getattr(option, 'resolution', None)))
        label = _MDT100_LABEL if step == 100 else 'MDT de ' + _key(step) + ' m'
        local = isinstance(option, _Mdt2Source) and option.local_paths
        action = 'preparando' if local or step == 100 else 'descargando'
        publish(label+': '+action+' cobertura'+(' ampliada' if attempt else ''),0)
        path=_download_dem(option,current,basin_crs,directory/'mdt.tif',cancelled,
                           lambda p:publish(label+': '+action,float(p)*.45))
        _check(cancelled)
        native_x,native_y=_dem_point(path,source_crs,x,y)
        publish(label+': calculando drenaje y cuenca',45)
        try:
            result=_analyze_dem(path,native_x,native_y,directory/'hydrology',cancelled,
                                lambda p:publish(label+': calculando drenaje y cuenca',45+float(p)*.55),
                                **snap_options)
        except ValueError as error:
            if ((getattr(error,'selection_context',None) or {}).get('reason_code')=='reference_outside_dem'
                    and attempt<2):
                current=_enlarge(current)
                publish(label+': ampliando cobertura para la cuenca de referencia',100)
                continue
            raise
        _check(cancelled)
        if not result.analysis.touches_boundary:
            break
        if attempt<2:
            publish(label+': la cuenca alcanza el borde; ampliando la cobertura',100)
            current=_enlarge(current)
    analysis=result.analysis
    metadata=dict(getattr(result,'metadata',{}) or {})
    metadata.update(download_bounds=current,coverage_attempts=attempt+1, native_resolution=step)
    if step == 100:
        metadata.update(native_resolution=25., output_resolution=100.)
    if isinstance(option, _Mdt2Source) or step in (2, 100):
        # Keep the actual provider when the first automatic source failed.
        raster = gdal.Open(str(path),gdal.GA_ReadOnly)
        provider = raster.GetMetadataItem('MDT_PROVIDER') if raster is not None else None
        if step == 2 and raster is not None and raster.GetMetadataItem('MDT_AGGREGATION') == 'mean_2x2':
            metadata.update(native_resolution=1., output_resolution=2.)
        raster = None
        metadata['mdt_source'] = (option.provider if isinstance(option,_Mdt2Source) and option.local_paths
                                  else provider or option.provider)
    snap=(getattr(analysis,'diagnostics',{}) or {}).get('outlet_snap')
    if snap:
        metadata['outlet_snap']=deepcopy(snap)
    if analysis.touches_boundary:
        # Never publish a clipped basin merely because the retry budget ended:
        # the hard raster edge may look like an artificial watershed divide.
        raise ValueError(
            'La cuenca del MDT de ' + _key(getattr(option, 'resolution_m',
                                                    getattr(option, 'resolution', None))) +
            ' m sigue tocando el borde del ráster tras tres intentos y dos ampliaciones '
            'de cobertura. La divisoria quedaría truncada: no se aplica ni se guarda. '
            'Utiliza un MDT que cubra toda la cuenca aportante o revisa la fuente D8.')
    publish('Análisis de '+label+' terminado',100)
    return {'analysis':analysis,'directions_path':str(result.directions_path),
            'dem_path':str(result.dem_path),'metadata':metadata}


class _WorkTask(QgsTask):
    update=pyqtSignal(int,str,float)

    def __init__(self,generation,title,operation,callback,kind,key=None):
        super().__init__(title,QgsTask.CanCancel)
        self.generation,self.operation,self.callback=generation,operation,callback
        self.kind,self.key=kind,key
        self.payload=None
        self.error=''
        self.selection_context=None
        self._last_publish=0.0

    def publish(self,text,progress):
        _check(self.isCanceled)
        percent=max(0.0,min(100.0,float(progress)))
        self.setProgress(percent)
        now=time.monotonic()
        if percent in (0,100) or now-self._last_publish>=.05:
            self._last_publish=now
            self.update.emit(self.generation,str(text),percent)

    def run(self):
        try:
            self.payload=self.operation(self.isCanceled,self.publish)
            _check(self.isCanceled)
            return True
        except InterruptedError:
            return False
        except Exception as error:
            self.error=str(error)
            self.selection_context=deepcopy(getattr(error,'selection_context',None))
            return False

    def finished(self,success):
        self.callback(self,success)


class ResolutionController(QObject):
    """Coordinate terrain variants without changing the visible one in bulk work.

    Callbacks: on_options(list[dict]), on_result(key,analysis,query),
    on_status(text), on_error(text). No callback is called during construction.
    ``active_key`` identifies the applied variant; ``requested_key`` identifies
    a pending selection. Store GUI smoothing state in variants[key] before
    switching. Verified cached variants can be returned directly.
    """
    def __init__(self,base_analysis,base_query,on_options=None,on_result=None,
                 on_status=None,on_error=None,parent=None):
        super().__init__(parent)
        self._on_options=on_options or (lambda options:None)
        self._on_result=on_result or (lambda key,analysis,query:None)
        self._on_status=on_status or (lambda text:None)
        self._on_error=on_error or (lambda text:None)
        self._disposed=False
        self._generation=0
        self._task=None
        self._ensure_queue=[]
        self._ensure_ready=None
        self.last_errors={}
        self.progress=0.0
        self.engine={}
        self.requested_key=None
        self.outlet_selection_context=None
        # Restoring a snapshot never recalculates it. A later explicit selection
        # verifies automatic fine variants against the current coarse reference;
        # only explicit manual choices may bypass that automatic correspondence.
        self._automatic_references={}
        self._portable_grids = {}
        self._portable_reference = None
        # Only grids verified to exist at generation time are eligible for
        # invalidation after temporary cache cleanup. Manual and restored
        # variants are not automatically discarded because a file is missing.
        self._verified_cache_sources=set()
        self._set_base(base_analysis,base_query)
        self.watersheds = {}
        self.active_key=self._base_key
        self.variants={self._base_key:{'analysis':base_analysis,'query':base_query,
                                      'smoothing_state':None,'metadata':{'provider':self._base_option()['provider']}}}
        self._option_objects={}
        self._mdt2_source=None
        if self.free_basin:
            self._free_options()
        else:
            self.options=[self._base_option()]+[
                {'key':_key(r),'resolution':r,'label':_MDT100_LABEL if r == 100 else f'MDT de {_key(r)} m',
                 'provider':'','available':False,'status':'Pendiente de consultar cobertura',
                 'metadata_url':'','url':''}
                for r in _STANDARD_RESOLUTIONS if _key(r)!=self._base_key]
        if parent is not None:
            parent.destroyed.connect(self.dispose)

    def _set_base(self,analysis,query):
        self.free_basin = getattr(query, 'source_kind', '') == 'free_basin'
        self.base_analysis,self.base_query=analysis,query
        self.reference_area_m2=_reference_area_m2(analysis,query)
        self._base_key=_key(min(analysis.cell_width,analysis.cell_height))
        self.bounds=_buffered_bounds(analysis)
        self.crs_wkt=str(analysis.crs_wkt)
        self._query_crs=query.crs.toWkt()
        self._query_x,self._query_y=float(query.x),float(query.y)
        self.snap_radius_m=max(500.0,math.hypot(analysis.cell_width,analysis.cell_height))
        self.snap_minimum_fraction=.9
        raw=(bytes(analysis.geometry_wkb)+self.crs_wkt.encode('utf-8')
             +repr((self._query_x,self._query_y,self._query_crs)).encode('utf-8'))
        # Temporary storage is writable both in ordinary QGIS and restricted
        # test hosts; portable consultations keep every computed variant.
        from .storage_layout import temporary_namespace

        directory=tempfile.gettempdir()
        self.cache_dir=Path(directory)/temporary_namespace('HidroCAUMAX')/'dem_variants'/hashlib.sha256(raw).hexdigest()[:20]

    def _base_option(self):
        rational = getattr(self.base_query, 'source_kind', 'caumax_raster') == 'rational'
        free = (getattr(self.base_query, 'source_kind', '') == 'free_basin'
                or (getattr(self.base_query, 'rational_context', None) or {}).get('small_basin'))
        if self.free_basin and self._base_key != '25':
            return self._free_option(self._base_key)
        label = 'MDT inicial oficial' if free else 'Original método racional' if rational else 'Original CAUMAX'
        return {'key':self._base_key,'resolution':float(self._base_key),
                'label':f'{label} · {self._base_key} m','provider':'IGN/CNIG' if free else 'CAUMAX',
                'available':True,'status':'Cálculo original disponible','metadata_url':'','url':''}

    @property
    def busy(self):return self._task is not None

    def cancel(self):
        self._generation+=1
        task,self._task=self._task,None
        if task is not None:
            task.cancel()
        self._ensure_queue=[]
        self._ensure_ready=None
        self.requested_key=None
        self.outlet_selection_context=None

    def dispose(self,*args):
        if self._disposed:return
        self.cancel()
        self._disposed=True
        self._on_options=lambda options:None
        self._on_result=lambda key,analysis,query:None
        self._on_status=lambda text:None
        self._on_error=lambda text:None

    @pyqtSlot(int,str,float)
    def _status_update(self,generation,text,percent):
        if self._disposed or generation!=self._generation:return
        self.progress=percent
        self._on_status(f'{text} ({percent:.0f} %)')

    def _start(self,title,operation,kind,key=None):
        task=_WorkTask(self._generation,title,operation,self._finished,kind,key)
        task.update.connect(self._status_update)
        self._task=task
        QgsApplication.taskManager().addTask(task)

    def _free_option(self, key):
        cached = key in getattr(self, 'variants', {}) or key == self._base_key
        product = self.watersheds.get(key)
        source = product.provider if product else 'IGN/CNIG' if key in ('500', '200', '100', '25', '5') else ''
        label = _MDT100_LABEL if key == '100' else f'MDT de {key} m'
        return dict(key=key, resolution=float(key), label=label, provider=source,
                    available=cached or key in _FREE_RESOLUTIONS or key == '200',
                    status=('Divisoria disponible' if cached else
                            'Se comprobará la cobertura al elegir esta resolución'),
                    metadata_url='', url='')

    def _free_options(self):
        # A terrain request checks coverage at the click, not the centre of a
        # bounding rectangle which may be offshore. No additional downloads on open.
        keys = _FREE_RESOLUTIONS | self.variants.keys()
        if float(self._base_key) > 200.:
            keys.add('200')
        self.options = [self._free_option(k) for k in sorted(keys, key=float, reverse=True)]

    def discover(self):
        if self._disposed:return False
        if self.free_basin:
            self._free_options()
            self._on_options(deepcopy(self.options))
            return True
        selection_context=deepcopy(self.outlet_selection_context)
        self.cancel()
        self.outlet_selection_context=selection_context
        bounds,crs=tuple(self.bounds),self.crs_wkt
        def operation(cancelled,publish):
            options=_discover_resolutions(bounds,crs,cancelled,
                      lambda p:publish('Consultando MDT disponibles',p))
            _check(cancelled)
            return {'options':list(options),'engine':dict(_engine_available())}
        self._on_status('Consultando cobertura de modelos del terreno…')
        self._start('CAUMAX: consultar resoluciones del MDT',operation,'discover')
        return True

    def _mdt100_option(self, source25=None):
        """Use an available MDT25 grid first, without trusting a project's saved URLs."""
        from .dem_provider import ResolutionOption, derive_100m
        cached = self.variants.get('25')
        path = Path(cached['query'].dem_path) if cached else None
        if path is not None and not path.is_file():
            path = None
        if source25 is None or (not source25.available and path is not None):
            source25 = ResolutionOption(
                25., 'MDT de 25 m del proyecto', 'Proyecto', '', '',
                cached['analysis'].crs_wkt if cached else '', path is not None,
                'Actualiza la consulta de resoluciones para comprobar la cobertura de 25 m.', '')
        return derive_100m(source25, local_path=path)

    def _merge_options(self,payload):
        self.engine=dict(payload['engine'])
        original=self._base_option()
        by_key={item['key']:dict(item) for item in self.options}
        by_key[self._base_key]=original
        sources = list(payload['options'])
        if self._base_key != '100':
            source25 = next((s for s in sources if getattr(s, 'resolution_m', getattr(s, 'resolution', 0)) == 25), None)
            sources.append(self._mdt100_option(source25))
        for source in sources:
            resolution=float(getattr(source,'resolution_m',getattr(source,'resolution',float('nan'))))
            key=_key(resolution)
            if key==self._base_key:continue
            self._option_objects[key]=source
            available=bool(getattr(source,'available',False))
            status=str(getattr(source,'status',''))
            if available and not self.engine.get('available',False):
                available=False
                status='Motor hidrológico no disponible: '+str(self.engine.get('reason','GRASS no instalado'))
            by_key[key]={'key':key,'resolution':resolution,
                         'label':str(getattr(source,'title',f'MDT de {key} m')),
                         'provider':str(getattr(source,'provider','')),'available':available,
                         'status':status,'metadata_url':str(getattr(source,'metadata_url','') or ''),
                         'url':str(getattr(source,'url','') or ''),
                         'collection_id':str(getattr(source,'collection_id','') or ''),
                         'source_crs_wkt':str(getattr(source,'source_crs_wkt','') or '')}
        for key,item in by_key.items():
            if key in self.variants:
                item['available']=True
                if key!=self._base_key:item['status']='Análisis disponible en caché'
            elif key not in self._option_objects:
                item['available']=False
                item['status']='No se ha publicado una cobertura disponible para esta resolución'
        self.options=[by_key[self._base_key]]+sorted(
            (item for key,item in by_key.items() if key!=self._base_key),
            key=lambda item:item['resolution'],reverse=True)

    def can_try_regional_mdt2(self):
        from .regional_mdt2 import can_try_regional_mdt2
        reference, geometry = self._current_reference()
        return can_try_regional_mdt2(_buffered_bounds(reference, geometry), reference.crs_wkt)

    def can_try_navarra_mdt2(self):
        from .navarra_mdt2 import can_try_navarra_mdt2
        reference, geometry = self._current_reference()
        return can_try_navarra_mdt2(_buffered_bounds(reference, geometry), reference.crs_wkt)

    def can_try_automatic_mdt2(self):
        # A regional bounding box is never a guarantee. A CNIG mosaic
        # and the official sheet lookup are available throughout the peninsula.
        return True

    def _source_option(self, key):
        if key == '2' and self._mdt2_source is not None:
            return self._mdt2_source
        return self._option_objects.get(key)

    def _select_mdt2_source(self, source):
        if self.engine and not self.engine.get('available', False):
            self._on_error('MDT 2 m: motor hidrológico no disponible. ' + self.engine.get('reason', ''))
            return False
        self.cancel()
        key = _key(source.resolution_m)
        self.requested_key = key
        self._start_build(key, 'select', source=source)
        return True

    def select(self,key,*,local_mdt2=None):
        if self._disposed:return False
        key=str(key)
        option=next((item for item in self.options if item['key']==key),None)
        if local_mdt2 is not None:
            local_step = float(key) if self.free_basin else None
            if ((key not in ('2', '0.5') and not (self.free_basin and
                    (local_step == 5 or 0 < local_step <= 2))) or isinstance(local_mdt2, (str, Path))):
                raise ValueError('Selecciona uno o varios GeoTIFF para la resolución fina solicitada.')
            paths = tuple(dict.fromkeys(Path(path).absolute() for path in local_mdt2))
            if not paths:
                raise ValueError('Selecciona uno o varios GeoTIFF para la resolución fina solicitada.')
            return self._select_mdt2_source(_Mdt2Source(paths, 'local_'+uuid4().hex, float(key)))
        # A retired resolution's temporary MDT/D8 may no longer exist. Rebuild
        # it from the verified provider rather than reusing broken file paths.
        if (key != self._base_key and key in self._verified_cache_sources
                and key in self.variants and not self._cached_sources_available(key)):
            # A previously verified, generated cache was explicitly retired.
            # Preserve manual choices and restored snapshots whose sources may
            # be unavailable until the user selects new data.
            self.variants.pop(key, None)
            self._automatic_references.pop(key, None)
            self._verified_cache_sources.discard(key)
        variant=self.variants.get(key)
        reference_override=bool(variant and self._rational_25m_refinement(key)
                                and self._is_reference_override(variant['analysis']))
        recheck=reference_override or self._needs_reference_rebuild(key)
        if variant is not None and not recheck:
            self.cancel()
            self.active_key=key
            self._on_result(key,variant['analysis'],variant['query'])
            return True
        if (variant is not None and recheck and self._cached_sources_available(key)
                and (reference_override or self._source_option(key) is None)):
            self.cancel()
            self.requested_key=key
            self._start_cached_refinement(key,'select')
            return True
        if self.free_basin and (key in _FREE_RESOLUTIONS or key in _FREE_LEGACY_RESOLUTIONS
                                or (key == '200' and option is not None)):
            self.cancel()
            self.requested_key=key
            self._start_build(key, 'select')
            return True
        if option is None or not option['available'] or self._source_option(key) is None:
            if key == '2' and option is not None:
                if self.can_try_navarra_mdt2():
                    return self._select_mdt2_source(_Mdt2Source(cache_tag='navarra2024'))
                if self.can_try_regional_mdt2():
                    return self._select_mdt2_source(_Mdt2Source())
                return self._select_mdt2_source(_Mdt2Source(cache_tag='peninsula'))
            if variant is not None and recheck:
                message=('Los resultados guardados necesitan comprobarse con la cuenca de referencia. '
                         'Sus rásteres no están disponibles; consulta las resoluciones para recalcularlos. '
                         'No se valida automáticamente la divisoria guardada.')
            else:
                message=option['status'] if option else 'resolución desconocida'
            self._on_error('MDT '+key+' m: '+message)
            return False
        self.cancel()
        self.requested_key=key
        self._start_build(key,'select')
        return True

    def _manual_reference_context(self, context):
        """Supply the coarse footprint for explicit fine-resolution review.

        Only the transient selection context contains this geometry; user
        datasets, query coordinates and saved CAUMAX sessions stay unchanged.
        """
        context=dict(context,manual_selection_scope='raster_extent')
        context.pop('default_allow_reference_mismatch', None)
        context.pop('enable_reference_course_snap', None)
        context.pop('reference_course_wkb_hex', None)
        key=str(context.get('resolution_key',self.active_key))
        if key!=self._base_key:
            context['require_complete_coverage']=True
            reference,geometry=self._current_reference()
            if geometry:
                context.update(
                    reference_geometry_wkb_hex=bytes(geometry).hex(),
                    reference_crs_wkt=str(reference.crs_wkt),
                    verify_reference_overlap=True)
                if self._rational_25m_refinement(key):
                    context['default_allow_reference_mismatch'] = True
                    if getattr(reference, 'main_course_wkb', None):
                        context.update(enable_reference_course_snap=True,
                                       reference_course_wkb_hex=bytes(reference.main_course_wkb).hex())
        return context

    def selection_context(self):
        """Return the unresolved DEM, or the active calculation, for user review."""
        if self.outlet_selection_context:
            return self._manual_reference_context(deepcopy(self.outlet_selection_context))
        variant=self.variants[self.active_key]
        analysis,query=variant['analysis'],variant['query']
        x,y=_dem_point(query.dem_path,self._query_crs,self._query_x,self._query_y)
        return self._manual_reference_context(dict(resolution_key=self.active_key,dem_path=str(query.dem_path),
            directions_path=str(query.directions_path),crs_wkt=analysis.crs_wkt,
            original_x=x,original_y=y,search_radius_m=self.snap_radius_m,
            initial_x=float(analysis.outlet_x),initial_y=float(analysis.outlet_y),
            manual_selection_scope='raster_extent',
            reference_area_m2=self.reference_area_m2,
            metadata=deepcopy(variant.get('metadata') or {}),
            reason='Elige el centro de cierre para esta resolución. Se recalculará toda la cuenca.'))

    def select_outlet(self,context,x,y,*,confirm_different=None):
        """Apply an explicitly reviewed cell without changing the CAUMAX query."""
        if self._disposed:return False
        context=self._manual_reference_context(deepcopy(context))
        key=_key(context.get('resolution_key'))
        if not any(item['key']==key for item in self.options):
            raise ValueError('La resolución del cierre elegido ya no está disponible.')
        x,y=float(x),float(y)
        if not all(math.isfinite(value) for value in (x,y)):
            raise ValueError('Las coordenadas del cierre elegido no son válidas.')
        self.cancel()
        self.requested_key=key
        def operation(cancelled,publish):
            try:
                return _manual_analysis(context,x,y,cancelled,publish)
            except ValueError as error:
                from .manual_outlet import ManualOutletConsistencyError
                reason=getattr(error,'reason_code',None)
                option=self._source_option(key)
                if (not isinstance(error,ManualOutletConsistencyError)
                        or reason not in ('clipped_manual_basin','unrelated_manual_basin')
                        or key==self._base_key or option is None):
                    error.selection_context=deepcopy(context)
                    raise
                # A fine D8 was generated for the original reference extent.
                # If that routing cannot reproduce the explicitly requested
                # basin, rebuild routing from an enlarged DEM, not just from
                # a different cell in the same potentially clipped D8.
                verified=None
                try:
                    _check(cancelled)
                    publish('Recalculando D8 con cobertura ampliada',0)
                    native_crs=str(context['crs_wkt'])
                    bx,by=_transform_metre_point(x,y,native_crs,self.crs_wkt)
                    xmin,ymin,xmax,ymax=self.bounds
                    padding=max(2000.,2*float(self.snap_radius_m))
                    coverage=(min(xmin,bx-padding),min(ymin,by-padding),
                              max(xmax,bx+padding),max(ymax,by+padding))
                    coverage=_enlarge(coverage)
                    cache=self.cache_dir/('resolution_'+key.replace('.','_'))/'manual_expanded'
                    rebuilt=_build(option,coverage,self.crs_wkt,native_crs,x,y,
                                   cache,{'snap_enabled':False},cancelled,publish)
                    new_crs=str(rebuilt['analysis'].crs_wkt)
                    original_x,original_y=_transform_metre_point(
                        context['original_x'],context['original_y'],native_crs,new_crs)
                    selected_x,selected_y=_transform_metre_point(x,y,native_crs,new_crs)
                    verified=deepcopy(context)
                    verified.update(dem_path=rebuilt['dem_path'],
                                    directions_path=rebuilt['directions_path'],
                                    crs_wkt=new_crs,original_x=original_x,
                                    original_y=original_y,
                                    metadata=dict(rebuilt['metadata'],
                                                  manual_d8_rebuild_reason=reason))
                    result=_manual_analysis(verified,selected_x,selected_y,cancelled,publish)
                    result['metadata']['manual_d8_recalculated']=True
                    return result
                except ValueError as retry_error:
                    # If the enlarged D8 was generated successfully, keep
                    # those paths for the next manual choice instead of
                    # repeatedly starting from the clipped network.
                    retry_error.selection_context=deepcopy(verified or context)
                    raise
        self._on_status('Preparando la cuenca desde el cierre elegido…')
        self._start('CAUMAX: cierre elegido por el usuario',operation,'select',key)
        self._task.confirm_different=confirm_different
        return True

    def _start_build(self,key,kind,*,source=None):
        if self.free_basin:
            from .free_basin_products import delineate
            from .storage_layout import results_directory
            reference = None if key == '25' else self.variants.get('25', {}).get('analysis', self.base_analysis)
            active = self.variants[self.active_key]['analysis']
            if (key in _FREE_COARSE_RESOLUTIONS or (key in ('25', '200') and active.cell_width > float(key)
                                          and active.diagnostics.get('supervised_outlet'))):
                reference = active
            if reference is None:
                from .continuous_d8 import _reference, transform_point
                x, y = transform_point(self._query_x, self._query_y,
                                       osr.SpatialReference(wkt=self._query_crs), _reference(25830))
            else:
                x, y = reference.selected_x, reference.selected_y
            from .supervised_outlet import ReviewSession
            session = None
            if kind == 'select' and reference is not None:
                if active.diagnostics.get('supervised_outlet') and float(key) < active.cell_width:
                    reference = active
                    x, y = active.selected_x, active.selected_y
                session = ReviewSession(reference.area_m2)
            paths = getattr(source, 'local_paths', ())
            directory = results_directory('DelineadoCuenca', uuid4().hex[:12])
            def operation(cancelled, publish):
                directory.mkdir(parents=True, exist_ok=True)
                result = delineate(x, y, directory, cancelled, publish,
                                   reference=reference, step=float(key), local_paths=paths,
                                   review_session=session, persist_vectors=False)
                terrain = result.terrain
                return dict(analysis=result.analysis, dem_path=terrain.dem_path,
                            directions_path=terrain.directions_path, metadata=dict(terrain.metadata),
                            watershed=result)
            self._on_status('Calculando la cuenca en el punto elegido…')
            def reviewed_operation(cancelled, publish):
                from .supervised_outlet import ReviewNeeded
                try:
                    return operation(cancelled, publish)
                except ReviewNeeded as request:
                    return dict(network=request.network, session=session)

            self._start('Cuenca hidrográfica · MDT ' + key + ' m', reviewed_operation, kind, key)
            from .free_basin_cleanup import remember_work
            remember_work(self._task, directory)
            return
        option=self._source_option(key) if source is None else source
        if key == '100' and '25' in self.variants and self._base_key != '25':
            # A 25 m result may now exist even if it wasn't cached at discovery.
            option = self._mdt100_option(self._option_objects.get('25'))
        reference_analysis,reference_geometry=self._current_reference()
        refinement_reference=None
        if float(key)<min(reference_analysis.cell_width,reference_analysis.cell_height):
            refinement_reference=dict(geometry_wkb=reference_geometry,
                main_course_wkb=reference_analysis.main_course_wkb,
                crs_wkt=reference_analysis.crs_wkt,cell_width=reference_analysis.cell_width,
                cell_height=reference_analysis.cell_height)
            if getattr(self.base_query,'source_kind','caumax_raster')=='rational':
                refinement_reference['selection_policy']='nearest_reference_chain_cell'
        snap_options={
            'reference_area_m2':self.reference_area_m2,
            'reference_cell_width':float(reference_analysis.cell_width),
            'reference_cell_height':float(reference_analysis.cell_height),
            'snap_enabled':False,
            'refinement_reference':refinement_reference,
            'snap_radius_m':float(self.snap_radius_m),
            'snap_minimum_fraction':float(self.snap_minimum_fraction),
        }
        bounds=_buffered_bounds(reference_analysis,reference_geometry)
        directory = self.cache_dir/('resolution_'+key.replace('.','_'))
        if isinstance(option, _Mdt2Source):
            directory = directory/option.cache_tag
        args=(option,bounds,str(reference_analysis.crs_wkt),self._query_crs,self._query_x,self._query_y,
              directory,snap_options)
        operation=lambda cancelled,publish:_build(*args,cancelled,publish)
        self._on_status('Preparando el MDT de '+key+' m…')
        self._start('CAUMAX: MDT de '+key+' m',operation,kind,key)
        if isinstance(option, _Mdt2Source):
            self._task.mdt2_source = option
        self._task.reference_signature=self._reference_signature() if refinement_reference is not None else None

    def _current_reference(self):
        base=self.variants.get(self._base_key,{'analysis':self.base_analysis})
        reference_analysis=base['analysis']
        state=base.get('smoothing_state') or {}
        reference_geometry=state.get('base_geometry_wkb')
        if reference_geometry is None and not (reference_analysis.diagnostics or {}).get('analysis_surface'):
            reference_geometry=reference_analysis.geometry_wkb
        return reference_analysis,reference_geometry

    def _reference_signature(self):
        analysis,geometry=self._current_reference()
        raw=bytes(geometry or b'')+bytes(analysis.main_course_wkb or b'')+str(analysis.crs_wkt).encode('utf-8')
        return hashlib.sha256(raw).hexdigest()

    def is_portable_variant(self, key):
        """A new outlet, a replaced grid or a retired file ends reuse."""
        key = str(key)
        if key not in self._portable_grids or self._portable_reference != self._reference_signature():
            return False
        for item in {key, self._base_key}:
            if item not in self.variants or item not in self._portable_grids:
                return False
            stamps = self._portable_grids[item]
            try:
                if (_grid_paths(self.variants[item]) != tuple(p for p, _ in stamps)
                        or any(_file_stamp(p) != stamp for p, stamp in stamps)):
                    self._portable_grids.pop(item, None)
                    return False
            except OSError:
                self._portable_grids.pop(item, None)
                return False
        return True

    def needs_reference_check(self,key):
        """Whether selecting this resolution needs a comparison with the reference."""
        key=str(key)
        variant=self.variants.get(key)
        return self._needs_reference_rebuild(key) or bool(
            variant and self._rational_25m_refinement(key)
            and self._is_reference_override(variant['analysis']))

    def _rational_25m_refinement(self,key):
        return (key=='25' and float(self._base_key)>25
                and getattr(self.base_query,'source_kind',None)=='rational')

    @staticmethod
    def _is_reference_override(analysis):
        snap=(analysis.diagnostics or {}).get('outlet_snap') or {}
        return snap.get('reference_mismatch_override') is True

    def _needs_reference_rebuild(self,key):
        if self.free_basin:
            return False
        variant=self.variants.get(key)
        if variant is None:return False
        reference,_=self._current_reference()
        if float(key)>=min(reference.cell_width,reference.cell_height):return False
        snap=(variant['analysis'].diagnostics or {}).get('outlet_snap') or {}
        manual=bool((variant.get('metadata') or {}).get('manual_outlet_selected') is True
                    or (snap.get('method')=='manual_cell_d8'
                        and snap.get('explicit_user_choice') is True))
        if manual:return False
        if self.is_portable_variant(key):
            return False
        # An absent signature is an unverified restored/legacy result, not a
        # successful reference check. Restore itself still displays it verbatim.
        return self._automatic_references.get(key)!=self._reference_signature()

    def _cached_sources_available(self,key):
        query=self.variants[key]['query']
        return Path(query.dem_path).is_file() and Path(query.directions_path).is_file()

    def _start_cached_refinement(self,key,kind):
        """Recheck an explicitly selected saved fine variant on its native DEM.

        The existing DEM engine validates/reuses the actual D8 grid and always
        reruns outlet correspondence. Cached files never certify a prior outlet.
        No network/engine work happens merely because a project was opened.
        """
        variant=self.variants[key]
        query=variant['query']
        reference_analysis,reference_geometry=self._current_reference()
        reference=dict(geometry_wkb=reference_geometry,
            main_course_wkb=reference_analysis.main_course_wkb,
            crs_wkt=reference_analysis.crs_wkt,cell_width=reference_analysis.cell_width,
            cell_height=reference_analysis.cell_height)
        if getattr(self.base_query,'source_kind','caumax_raster')=='rational':
            reference['selection_policy']='nearest_reference_chain_cell'
        source_wkt,x,y=self._query_crs,self._query_x,self._query_y
        snap_options=dict(reference_area_m2=self.reference_area_m2,
            reference_cell_width=float(reference_analysis.cell_width),
            reference_cell_height=float(reference_analysis.cell_height),
            snap_enabled=False,refinement_reference=reference,
            snap_radius_m=float(self.snap_radius_m),
            snap_minimum_fraction=float(self.snap_minimum_fraction))
        def operation(cancelled,publish):
            path=Path(query.dem_path)
            native_x,native_y=_dem_point(path,source_wkt,x,y)
            result=_analyze_dem(path,native_x,native_y,Path(query.directions_path).parent,
                cancelled,lambda p:publish('Comprobando la cuenca guardada de '+key+' m',p),
                **snap_options)
            _check(cancelled)
            metadata=dict(getattr(result,'metadata',{}) or {})
            metadata.update(native_resolution=float(key),saved_variant_reference_rechecked=True)
            if key == '100' and key != self._base_key:
                metadata.update(native_resolution=25., output_resolution=100.,
                                mdt_source=next(item['provider'] for item in self.options if item['key'] == key))
            snap=(result.analysis.diagnostics or {}).get('outlet_snap')
            if snap:metadata['outlet_snap']=deepcopy(snap)
            return dict(analysis=result.analysis,dem_path=str(result.dem_path),
                directions_path=str(result.directions_path),metadata=metadata)
        self._on_status('Comprobando la correspondencia de la cuenca guardada de '+key+' m…')
        self._start('CAUMAX: verificar cuenca guardada de '+key+' m',operation,kind,key)
        self._task.reference_signature=self._reference_signature()

    def ensure_all(self,on_ready):
        if self._disposed:return False
        if not callable(on_ready):raise TypeError('on_ready debe ser una función.')
        self.cancel()
        self._ensure_ready=on_ready
        self._ensure_queue=[item['key'] for item in self.options
                            if item['available'] and (item['key'] not in self.variants
                                                      or self._needs_reference_rebuild(item['key']))]
        # A fresh MDT25 can feed both resolutions in a single download.
        if '100' in self._ensure_queue and '25' in self._ensure_queue:
            self._ensure_queue.remove('100')
            self._ensure_queue.insert(self._ensure_queue.index('25') + 1, '100')
        self._next_bulk()
        return True

    def _next_bulk(self):
        if self._disposed:return
        if not self._ensure_queue:
            callback,self._ensure_ready=self._ensure_ready,None
            if callback is not None:callback(dict(self.variants))
            return
        key=self._ensure_queue.pop(0)
        if self._source_option(key) is None:
            if (key in self.variants and self._needs_reference_rebuild(key)
                    and self._cached_sources_available(key)):
                self._start_cached_refinement(key,'ensure')
                return
            self._failed_key(key,'No se conservan rásteres verificables ni metadatos de descarga para esta resolución.')
            self._next_bulk()
            return
        self._start_build(key,'ensure')

    def _failed_key(self,key,message):
        text='MDT '+key+' m: '+message
        self.last_errors[key]=text
        for item in self.options:
            if item['key']==key and key not in self.variants:
                item['available'] = bool(self.outlet_selection_context) or (
                    self.free_basin and key in _FREE_COARSE_RESOLUTIONS)
                item['status']=text
        self._on_options(deepcopy(self.options))
        self._on_error(text)

    def _finished(self,task,success):
        try:
            self._apply_finished(task,success)
        except Exception as error:
            if not self._disposed and task.generation==self._generation:
                self._task=None
                self._on_error('No se pudo aplicar el resultado del MDT: '+str(error))

    def _apply_finished(self,task,success):
        if self._disposed or task.generation!=self._generation or task is not self._task:return
        self._task=None
        if task.kind=='discover':
            if success:
                self._merge_options(task.payload)
                self._on_options(deepcopy(self.options))
                self._on_status('Consulta de resoluciones terminada.')
            elif task.error:
                self._on_options(deepcopy(self.options))
                self._on_error('No se pudo consultar la cobertura de MDT: '+task.error)
            return
        key=task.key
        mdt2_source = getattr(task, 'mdt2_source', None)
        if success:
            data=task.payload
            if self.free_basin and 'network' in data:
                from .supervised_outlet_dialog import choose_outlet
                parent = self.parent()
                point = choose_outlet(data['network'], parent,
                                      progress_bar=getattr(parent, 'resolution_progress', None))
                if self._disposed or task.generation != self._generation:
                    return
                if point is None:
                    self.requested_key = None
                    self._on_error('Ajuste del cierre cancelado.')
                    return
                data['session'].chosen = point
                self._start('Cuenca hidrográfica · MDT ' + key + ' m', task.operation, task.kind, key)
                return
            confirm=getattr(task,'confirm_different',None)
            if (confirm is not None and self._rational_25m_refinement(key)
                    and self._is_reference_override(data['analysis'])):
                accepted=confirm(data['analysis'])
                if self._disposed or task.generation!=self._generation:
                    return
                if not accepted:
                    self.requested_key=None
                    self._on_error('Se conserva la cuenca anterior. Puedes elegir otro cierre '
                                   'o activar el ajuste automático al cauce.')
                    return
            self.outlet_selection_context=None
            if mdt2_source is not None:
                if key == "2":
                    self._mdt2_source = mdt2_source
                else:
                    self._option_objects[key] = mdt2_source
            if key == '100' and key != self._base_key:
                # The engine reports the input grid as native. Preserve both the
                # source and the actual D8 grid in the portable diagnostics.
                descriptor = next(o for o in self.options if o['key'] == key)
                provider = data['metadata'].get('mdt_source') or descriptor.get('provider', '')
                descriptor['provider'] = provider
                analysis = data['analysis']
                diagnostic = dict(analysis.diagnostics or {})
                routing = dict(diagnostic.get('dem_hydrology') or {})
                routing.update(native_resolution=(25., 25.), output_resolution=(100., 100.),
                               elevation_source='MDT25 · media 4×4', mdt_source=provider)
                diagnostic['dem_hydrology'] = routing
                note = ('Cada celda de 100 m contiene la media de 4×4 cotas válidas del MDT25. '
                        'El drenaje D8 se calcula sobre la malla de 100 m.')
                notes = analysis.notes if note in analysis.notes else (note, *analysis.notes)
                data['analysis'] = replace(analysis, diagnostics=diagnostic, notes=notes)
                data['metadata'].update(native_resolution=25., output_resolution=100.,
                                        elevation_source='MDT25 · media 4×4', mdt_source=provider)
            query=replace(self.base_query,directions_path=data['directions_path'],dem_path=data['dem_path'])
            if self.free_basin:
                analysis = data['analysis']
                query = replace(query, x=analysis.selected_x, y=analysis.selected_y,
                                crs=QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt))
            self._portable_grids.pop(key, None)
            self.variants[key]={'analysis':data['analysis'],'query':query,
                                'smoothing_state':None,'metadata':data['metadata']}
            if self.free_basin:
                self.watersheds[key] = data['watershed']
                self._free_options()
            if (not data['metadata'].get('manual_outlet_selected')
                    and self._cached_sources_available(key)):
                self._verified_cache_sources.add(key)
            else:
                self._verified_cache_sources.discard(key)
            signature=getattr(task,'reference_signature',None)
            if signature is not None:self._automatic_references[key]=signature
            else:self._automatic_references.pop(key,None)
            self.last_errors.pop(key,None)
            for item in self.options:
                if item['key']==key:
                    item['status']='Análisis disponible en caché'
                    item['available']=True
                    if mdt2_source is not None or (key == '2' and data['metadata'].get('mdt_source')):
                        item['provider'] = data['metadata'].get('mdt_source') or mdt2_source.provider
            self._on_options(deepcopy(self.options))
            if task.kind=='select':
                self.active_key=key
                self.requested_key=None
                self._on_result(key,data['analysis'],query)
            warning=data['metadata'].get('coverage_warning')
            if warning:self._on_status(warning)
        elif task.error:
            self.requested_key=None
            context=getattr(task,'selection_context',None)
            self.outlet_selection_context=(dict(deepcopy(context),resolution_key=key,
                                                reason=task.error) if context else None)
            if context and mdt2_source is not None:
                if key == "2":
                    self._mdt2_source = mdt2_source
                else:
                    self._option_objects[key] = mdt2_source
            self._failed_key(key,task.error)
        if task.kind=='ensure':self._next_bulk()

    def restore(self,resolution_state):
        """Apply an already validated portable snapshot without network or rasters."""
        if self._disposed:return False
        if not isinstance(resolution_state,dict):raise ValueError('Estado de resoluciones no válido.')
        options=deepcopy(resolution_state.get('options'))
        variants=resolution_state.get('variants')
        active=str(resolution_state.get('active_key',''))
        if not isinstance(options,list) or not isinstance(variants,dict) or active not in variants:
            raise ValueError('El proyecto no contiene la variante activa completa.')
        for item in options:
            if not isinstance(item,dict) or _key(item.get('resolution'))!=str(item.get('key')):
                raise ValueError('Catálogo de resoluciones no válido.')
            if item.get('available') and item['key'] not in variants:
                raise ValueError('Falta una variante anunciada como disponible.')
        for variant in variants.values():
            if not isinstance(variant,dict) or 'analysis' not in variant or 'query' not in variant:
                raise ValueError('Variante incompleta en el proyecto.')
        self.cancel()
        self._automatic_references.clear()
        self._verified_cache_sources.clear()
        self._portable_grids.clear()
        self._portable_reference = None
        self.variants={str(key):dict(value) for key,value in variants.items()}
        self.options=options
        self.active_key=active
        base=self.variants[base_variant_key(self.variants, active, self._base_key)]
        self._set_base(base['analysis'],base['query'])
        if isinstance(resolution_state, _PortableResolutions):
            reference, geometry = self._current_reference()
            self._portable_reference = self._reference_signature()
            for key, stamps in resolution_state.grids.items():
                if key in self.variants and (key == self._base_key or
                        _matches_saved_reference(self.variants[key]['analysis'], reference, geometry)):
                    self._portable_grids[key] = stamps
        self._option_objects={}
        self._mdt2_source=None
        # Older projects may have an embedded 25 m grid but no 100 m option.
        # Offer it on demand, leaving all saved variants and the active one intact.
        if self.free_basin:
            self._free_options()
        elif not any(item['key'] == '100' for item in options) and len(options) < 6:
            source = self._mdt100_option()
            self._option_objects['100'] = source
            index = next((i for i, item in enumerate(options) if float(item['resolution']) < 100), len(options))
            options.insert(index, dict(key='100', resolution=100., label=source.title, provider=source.provider,
                                       available=source.available, status=source.status, metadata_url='', url=''))
        self._on_options(deepcopy(self.options))
        selected=self.variants[active]
        self._on_result(active,selected['analysis'],selected['query'])
        return True
