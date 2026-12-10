"""Build the offline CEDEX catalogue from the 24 original ASC/PRJ/XML sets.

Run with QGIS/GDAL Python and --source-dir pointing to official downloads.
No interpolation, reprojection or rounding is performed. Every output cell
must be bit-identical to GDAL's original Float32 ASCII reading, itself checked
against the decimal-comma text. Download URLs and original hashes are recorded.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from osgeo import gdal, osr

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://ceh.cedex.es/web/documentos/Imp_CClimatico_Pmax/'
FOLDERS = {False: 'SQRT_R/meanrelc_sig010_M4500/',
           True: 'Capas_enviadas_finales_adicionales_T1000/meanrelc_sig0.10_M4500/'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(source, destination, retrieved_date, all_mean=False):
    destination.mkdir(parents=True, exist_ok=True)
    metadata_dir = destination / 'source_metadata'
    metadata_dir.mkdir(exist_ok=True)
    records = []
    original_bytes = 0
    output_bytes = 0
    for rcp, code in (('RCP4.5', '45'), ('RCP8.5', '85')):
        for horizon, year in (('2011-2040', '2020'), ('2041-2070', '2050'), ('2071-2100', '2080')):
            for period in (10, 100, 500, 1000):
                stem = 'asr' + code + year + ('1_3' if period == 1000 else str(period)) + ('i' if all_mean else '')
                remote_folder = FOLDERS[period == 1000]
                if all_mean:
                    remote_folder = remote_folder.rsplit('/', 2)[0] + '/meanrelc/'
                asc, prj, xml = (source / (stem + ext) for ext in ('.asc', '.prj', '.asc.xml'))
                for path in (asc, prj, xml):
                    if not path.is_file():
                        raise ValueError('Missing official source: ' + str(path))
                original = gdal.Open(str(asc), gdal.GA_ReadOnly)
                if original is None or original.RasterCount != 1 or not original.GetProjectionRef():
                    raise ValueError('Invalid official raster: ' + stem)
                band = original.GetRasterBand(1)
                values = band.ReadAsArray()
                lines = asc.read_text(encoding='utf-8-sig').splitlines()
                header = {line.split()[0].lower(): float(line.split()[1].replace(',', '.'))
                          for line in lines[:6]}
                text_values = np.asarray([[float(x.replace(',', '.')) for x in line.split()]
                                          for line in lines[6:] if line.strip()], dtype=values.dtype)
                if not np.array_equal(values, text_values):
                    raise ValueError('GDAL differs from original decimal values: ' + stem)
                expected_gt = (header['xllcorner'], header['cellsize'], 0.,
                               header['yllcorner'] + header['nrows'] * header['cellsize'],
                               0., -header['cellsize'])
                if original.GetGeoTransform() != expected_gt or values.shape != (int(header['nrows']), int(header['ncols'])):
                    raise ValueError('GDAL differs from original grid: ' + stem)
                output = destination / (stem + '.tif')
                target = gdal.GetDriverByName('GTiff').Create(str(output), original.RasterXSize,
                    original.RasterYSize, 1, band.DataType,
                    options=['COMPRESS=DEFLATE', 'PREDICTOR=3', 'TILED=YES'])
                target.SetGeoTransform(original.GetGeoTransform())
                target.SetProjection(original.GetProjectionRef())
                out = target.GetRasterBand(1)
                out.SetNoDataValue(band.GetNoDataValue())
                out.SetUnitType('%')
                out.WriteArray(values)
                target.SetMetadataItem('SOURCE_URL', BASE + remote_folder + stem + '.asc')
                target.SetMetadataItem('SOURCE_SHA256', sha(asc))
                out = target = None
                checked = gdal.Open(str(output), gdal.GA_ReadOnly)
                check_band = checked.GetRasterBand(1)
                if (checked.GetGeoTransform() != original.GetGeoTransform()
                        or not checked.GetSpatialRef().IsSame(original.GetSpatialRef())
                        or check_band.DataType != band.DataType
                        or check_band.GetNoDataValue() != band.GetNoDataValue()
                        or check_band.ReadAsArray().tobytes() != values.tobytes()
                        or not np.array_equal(check_band.GetMaskBand().ReadAsArray(), band.GetMaskBand().ReadAsArray())):
                    raise ValueError('Conversion is not lossless: ' + stem)
                origin = {}
                for key, path in (('asc', asc), ('prj', prj), ('metadata', xml)):
                    remote = stem + '.asc' if key == 'asc' else 'aSR' + stem[3:].replace('i', 'I') + ('.prj' if key == 'prj' else '.asc.xml')
                    origin[key + '_url'] = BASE + remote_folder + remote
                    origin[key + '_sha256'] = sha(path)
                    origin[key + '_bytes'] = path.stat().st_size
                    original_bytes += path.stat().st_size
                    if key != 'asc':
                        copy = metadata_dir / path.name
                        shutil.copyfile(path, copy)
                        origin[key + '_path'] = copy.relative_to(destination).as_posix()
                records.append(dict(rcp=rcp, horizon=horizon, period=period,
                    path=output.name, sha256=sha(output), bytes=output.stat().st_size,
                    source=origin, grid=dict(width=original.RasterXSize, height=original.RasterYSize,
                    geotransform=list(original.GetGeoTransform()), crs='EPSG:4326',
                    data_type=gdal.GetDataTypeName(band.DataType), nodata=band.GetNoDataValue(),
                    valid_cells=int(np.count_nonzero(values != band.GetNoDataValue())))))
                output_bytes += output.stat().st_size
                checked = check_band = band = original = None
    manifest = dict(schema_version=1, title='CEDEX SQRT-R ' + ('meanrelc' if all_mean else 'meanrelc_sig0.10_M4500'),
        retrieved_date=retrieved_date, catalogue_url='https://ceh.cedex.es/web/Imp_CClimatico_Pmax.htm',
        legal_notice_url='https://www.cedex.es/aviso-legal',
        conversion='GDAL original data type; DEFLATE lossless; cells, mask, grid and CRS checked exactly',
        rasters=records)
    (destination / 'catalogue.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(rasters=len(records), source_bytes=original_bytes,
                         geotiff_bytes=output_bytes, all_cells_identical=True)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', required=True, type=Path)
    parser.add_argument('--output', type=Path, default=ROOT / 'src/caumax_consulta/data/climate_cedex')
    parser.add_argument('--retrieved-date', required=True, help='Actual source acquisition date YYYY-MM-DD')
    parser.add_argument('--all-mean', action='store_true', help='Build the separate, unfiltered official mean catalogue')
    args = parser.parse_args()
    build(args.source_dir, args.output, args.retrieved_date, args.all_mean)
