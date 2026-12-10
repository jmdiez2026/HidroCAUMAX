"""Build an offline, explicitly estimated extension of the CEDEX mean grids.

Developer tool: NumPy, SciPy and GDAL. Never run on the user's calculation path.
Original cells are copied bit-for-bit. Elevation is used only if spatial block
validation improves RMSE by at least 1%; missing elevation uses ordinary kriging.
The output includes the original CAUMAX terrain/direction hashes and diagnostics.
"""
import os
for _key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ[_key] = '1'
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from osgeo import gdal, osr
from scipy.ndimage import binary_dilation
from scipy.optimize import least_squares
from scipy.spatial import cKDTree, distance

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'src/caumax_consulta/data/climate_cedex'
NEIGHBORS = 32


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def valid(dataset):
    a = dataset.ReadAsArray()
    band = dataset.GetRasterBand(1)
    mask = np.isfinite(a) & (band.GetMaskBand().ReadAsArray() != 0)
    if band.GetNoDataValue() is not None:
        mask &= a != band.GetNoDataValue()
    return mask


def prepare_grid(dem_path, directions_path, reference):
    dem, directions = gdal.Open(str(dem_path)), gdal.Open(str(directions_path))
    if dem.GetGeoTransform() != directions.GetGeoTransform() or dem.ReadAsArray().shape != directions.ReadAsArray().shape:
        raise ValueError('CAUMAX terrain and direction grids differ.')
    native_mask = valid(dem) & valid(directions)
    memory = gdal.GetDriverByName('MEM').Create('', dem.RasterXSize, dem.RasterYSize, 1, gdal.GDT_Byte)
    memory.SetProjection(dem.GetProjection()); memory.SetGeoTransform(dem.GetGeoTransform())
    memory.GetRasterBand(1).WriteArray(native_mask.astype('uint8'))
    gt = reference.GetGeoTransform(); h, w = reference.RasterYSize, reference.RasterXSize
    options = dict(format='MEM', dstSRS=reference.GetProjection(),
        outputBounds=(gt[0], gt[3] + gt[5]*h, gt[0] + gt[1]*w, gt[3]), width=w, height=h)
    covered = gdal.Warp('', memory, resampleAlg='max', **options).ReadAsArray() > 0
    z = gdal.Warp('', dem, resampleAlg='average', dstNodata=-9999., **options).ReadAsArray().astype(float)
    # One coarse cell of margin covers intersecting native cell polygons, not
    # merely their centres, including the small curvature of CRS boundaries.
    official = valid(reference)
    target = official | binary_dilation(covered, iterations=1)
    source = reference.GetSpatialRef(); source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    metric = osr.SpatialReference(); metric.ImportFromEPSG(25830)
    metric.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform = osr.CoordinateTransformation(source, metric)
    xy = np.asarray(transform.TransformPoints([(gt[0]+(x+.5)*gt[1], gt[3]+(y+.5)*gt[5])
        for y in range(h) for x in range(w)]))[:, :2].reshape(h, w, 2) / 1000.
    return dem, native_mask, official, target, z, xy


def fit_model(xy, values, z=None):
    """Exponential covariance with fitted nonnegative nugget and local OK."""
    beta = 0.; centre = 0.
    if z is not None:
        centre = float(z.mean())
        zz = (z-centre)/1000.
        beta = float(np.dot(zz, values-values.mean()) / max(np.dot(zz, zz), 1e-12))
        values = values - beta*zz
    rng = np.random.default_rng(20261210)
    pairs = rng.integers(0, len(values), size=(120000, 2))
    distances = np.linalg.norm(xy[pairs[:, 0]]-xy[pairs[:, 1]], axis=1)
    gamma = .5*(values[pairs[:, 0]]-values[pairs[:, 1]])**2
    bins = np.linspace(0, 250, 21)
    empirical = [(float(distances[(distances>lo)&(distances<=hi)].mean()),
                  float(gamma[(distances>lo)&(distances<=hi)].mean()))
                 for lo,hi in zip(bins[:-1],bins[1:]) if np.count_nonzero((distances>lo)&(distances<=hi)) >= 15]
    if len(empirical)<5: raise ValueError('Not enough spatial pairs for a variogram.')
    dd,gg = np.asarray(empirical).T
    variance = max(float(np.var(values)), 1e-8)
    def objective(p):
        return (p[0]+p[1]*(1-np.exp(-dd/p[2]))-gg) / np.sqrt(1+dd/25.)
    fit = least_squares(objective, [variance*.05,variance*.95,70.],
        bounds=([variance*1e-8,variance*1e-8,8.],[variance*2,variance*4,400.]), loss='soft_l1')
    return dict(xy=xy, values=values, z=z, beta=beta, centre=centre,
                parameters=fit.x, tree=cKDTree(xy))


def predict(model, targets, z=None):
    nugget,sill,scale = model['parameters']
    _dist,indices = model['tree'].query(targets,k=min(NEIGHBORS,len(model['xy'])))
    predictions=[]; deviations=[]
    for row,(point,ids) in enumerate(zip(targets,indices)):
        coordinates=model['xy'][ids]; n=len(ids)
        covariance=sill*np.exp(-distance.cdist(coordinates,coordinates)/scale)
        covariance.flat[::n+1]+=nugget
        system=np.ones((n+1,n+1));system[:n,:n]=covariance;system[-1,-1]=0.
        cross=sill*np.exp(-np.linalg.norm(coordinates-point,axis=1)/scale)
        weights=np.linalg.solve(system,np.r_[cross,1.])
        value=float(weights[:-1]@model['values'][ids])
        original=model['values'][ids].copy()
        if model['z'] is not None:
            value+=model['beta']*(z[row]-model['centre'])/1000.
            original+=model['beta']*(model['z'][ids]-model['centre'])/1000.
        # Bound extrapolation by the local observations; validate this exact
        # predictor, including clipping, rather than a different unconstrained one.
        predictions.append(float(np.clip(value,original.min(),original.max())))
        deviations.append(float(np.sqrt(max(0.,nugget+sill-weights[:-1]@cross-weights[-1]))))
    return np.asarray(predictions),np.asarray(deviations)


def compare_models(xy, values, z, rows, cols):
    groups=((rows//4)+2*(cols//4))%5
    errors=[[],[]]
    rng=np.random.default_rng(104105)
    for fold in range(5):
        available=np.where(groups==fold)[0]
        test=rng.choice(available,size=min(60,len(available)),replace=False)
        train=groups!=fold
        ordinary=fit_model(xy[train],values[train])
        first,_=predict(ordinary,xy[test]);second=first.copy()
        known=train&(z!=-9999.)
        regression=fit_model(xy[known],values[known],z[known])
        use=z[test]!=-9999.
        second[use],_=predict(regression,xy[test][use],z[test][use])
        for buffer,calculated in zip(errors,(first,second)):
            buffer.extend((calculated-values[test]).tolist())
    metrics=[dict(rmse_percent=float(np.sqrt(np.mean(np.square(e)))),
                  mae_percent=float(np.mean(np.abs(e))),bias_percent=float(np.mean(e)),
                  validation_cells=len(e)) for e in errors]
    use_altitude=metrics[1]['rmse_percent'] < metrics[0]['rmse_percent']*.99
    return use_altitude,dict(ordinary_kriging=metrics[0],regression_kriging_altitude=metrics[1],
        validation='5 spatial block folds, 4x4 climate cells; 60 held-out cells per fold; models refitted per fold')


def write_grid(path, reference, values, unit='%', metadata=None):
    output=gdal.GetDriverByName('GTiff').Create(str(path),reference.RasterXSize,reference.RasterYSize,
        1,gdal.GDT_Float32,options=['COMPRESS=DEFLATE','PREDICTOR=3','TILED=YES'])
    output.SetGeoTransform(reference.GetGeoTransform());output.SetProjection(reference.GetProjection())
    band=output.GetRasterBand(1);band.SetNoDataValue(-9999.);band.SetUnitType(unit);band.WriteArray(values.astype('float32'))
    if metadata: output.SetMetadata({k:str(v) for k,v in metadata.items()})
    output=None


def build(dem_path,directions_path,output):
    output.mkdir(parents=True,exist_ok=True)
    catalogue=json.loads((DATA/'all_mean/catalogue.json').read_text('utf-8'))
    reference=gdal.Open(str(DATA/'all_mean'/catalogue['rasters'][0]['path']))
    dem,native_mask,official,target,z,xy=prepare_grid(dem_path,directions_path,reference)
    estimated=target&~official
    nearest,_=cKDTree(xy[official]).query(xy[estimated])
    mask_path=output/'coverage_mask.tif'
    write_grid(mask_path,reference,np.where(official,1,np.where(estimated,2,-9999.)),unit='1')
    records=[];rows,cols=np.where(official)
    for entry in catalogue['rasters']:
        source=DATA/'all_mean'/entry['path']; ds=gdal.Open(str(source));raw=ds.ReadAsArray()
        if sha(source)!=entry['sha256'] or not np.array_equal(valid(ds),official):
            raise ValueError('Official data/mask differs: '+source.name)
        use_altitude,metrics=compare_models(xy[official],raw[official].astype(float),z[official],rows,cols)
        ordinary=fit_model(xy[official],raw[official].astype(float))
        values,deviations=predict(ordinary,xy[estimated])
        known=official&(z!=-9999.);use=estimated&(z!=-9999.)
        method='ordinary_kriging'
        if use_altitude:
            regression=fit_model(xy[known],raw[known].astype(float),z[known])
            values[z[estimated]!=-9999.],deviations[z[estimated]!=-9999.]=predict(regression,xy[use],z[use])
            method='regression_kriging_altitude'
        completed=raw.copy();completed[estimated]=values
        uncertainty=np.full(raw.shape,-9999.,dtype='float32');uncertainty[estimated]=deviations
        path=output/entry['path'];sigma_path=output/(source.stem+'_model_sd.tif')
        metadata=dict(HIDROCAUMAX_PRODUCT='CEDEX_MEAN_SPATIAL_EXTENSION',SOURCE_OFFICIAL_SHA256=entry['sha256'],
            ESTIMATION_METHOD=method,ESTIMATED_CELLS=int(estimated.sum()),ORIGINAL_VALUES_UNCHANGED='YES',
            MAX_SUPPORT_DISTANCE_KM=float(nearest.max()),UNCERTAINTY='Conditional model SD; not a confidence guarantee for rainfall or flow')
        write_grid(path,reference,completed,metadata=metadata)
        write_grid(sigma_path,reference,uncertainty,metadata={'PRODUCT':'MODEL_SD_PERCENT_POINTS'})
        checked=gdal.Open(str(path))
        np.testing.assert_array_equal(checked.ReadAsArray()[official],raw[official])
        gt=dem.GetGeoTransform()
        native=gdal.Warp('',checked,format='MEM',dstSRS=dem.GetProjection(),
            outputBounds=(gt[0],gt[3]+gt[5]*dem.RasterYSize,gt[0]+gt[1]*dem.RasterXSize,gt[3]),
            width=dem.RasterXSize,height=dem.RasterYSize,resampleAlg='near',dstNodata=-9999.)
        if np.any(native.ReadAsArray()[native_mask]==-9999.): raise ValueError('Native CAUMAX coverage incomplete.')
        records.append(dict(rcp=entry['rcp'],horizon=entry['horizon'],period=entry['period'],path=path.name,
            sha256=sha(path),official_sha256=entry['sha256'],method=method,validation=metrics,
            model_sd_path=sigma_path.name,model_sd_sha256=sha(sigma_path),
            selected_cv_rmse_percent=metrics[method]['rmse_percent']))
        print(json.dumps(dict(file=path.name,method=method,rmse=records[-1]['selected_cv_rmse_percent'])),flush=True)
    document=dict(schema_version=1,title='HidroCAUMAX estimated extension of CEDEX official complete means',
        rasters=records,mask_path=mask_path.name,mask_sha256=sha(mask_path),
        official_cells=int(official.sum()),estimated_cells=int(estimated.sum()),
        max_support_distance_km=float(nearest.max()),neighbors=NEIGHBORS,
        domain='Every valid CAUMAX DEM/direction cell plus one climate-cell boundary margin; Spain peninsular',
        native_valid_cells=int(native_mask.sum()),native_cells_without_rate=0,
        dem_sha256=sha(dem_path),directions_sha256=sha(directions_path),
        altitude='Mean CAUMAX 500m elevation per original CEDEX cell; no elevation imputation; ordinary kriging where absent',
        covariance='Exponential, nonnegative fitted nugget; local ordinary residual kriging, constrained local value range')
    (output/'catalogue.json').write_text(json.dumps(document,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dem',required=True,type=Path);parser.add_argument('--directions',required=True,type=Path)
    parser.add_argument('--output',type=Path,default=DATA/'completed')
    args=parser.parse_args();build(args.dem,args.directions,args.output)
