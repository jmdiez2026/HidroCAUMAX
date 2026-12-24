"""Small external process that writes and reads back DSS-7 with HEC-DSS."""
import contextlib
import io
import json
from pathlib import Path
import sys


def run(dependencies, manifest, dest):
    sys.path.insert(0, str(dependencies))
    # pydsstools probes rasterio and prints a traceback if the optional extra
    # is absent. This engine uses only NumPy grids and does not need rasterio.
    with contextlib.redirect_stderr(io.StringIO()):
        from pydsstools.heclib.dss import HecDss
        from pydsstools.core.enums import DataType, GridType
        from pydsstools.core.gridinfo.albers import build_shg_gridinfo
        from pydsstools.core.gridinfo.specified import SpecifiedInfo
    import numpy as np

    request = json.loads(manifest.read_text(encoding='utf-8'))
    height, width = request['shape']
    x0, resolution, _, y0, _, _ = request['gt']
    origin = (x0, y0 - height * resolution)
    undefined = float(np.finfo(np.float32).min)
    props = dict(shape=(height, width), cell_size=resolution, min_xy=origin,
                 data_type=DataType.per_cum, data_units='MM')
    if request['shg']:
        profile = build_shg_gridinfo(**props)
        grid_type = GridType.albers_time
    else:
        profile = SpecifiedInfo(**props, crs=request['wkt'], crs_name=request['epsg'] or 'Malla metrica',
                                nodata=undefined, tzid='UTC', tzoffset=0, is_interval=True)
        grid_type = GridType.specified_time
    with HecDss.Open(dest, version=7) as file:
        for record in request['rows']:
            array = np.load(manifest.parent / record['file'], allow_pickle=False)
            file.put_grid(array, pathname=record['pathname'], gridinfo=profile, flipud=True)
    with HecDss.Open(dest, version=7, mode='r') as file:
        if file.version != 7:
            raise ValueError('El archivo generado no es DSS-7.')
        for record in request['rows']:
            saved = file.read_grid(record['pathname'])
            if saved is None:
                raise ValueError('Falta el registro ' + record['pathname'])
            info = saved.gridinfo
            # DSS stores specified grid origins and cell sizes as binary32.
            # The north edge is reconstructed from the stored lower edge.
            target_gt = np.asarray(request['gt'], dtype=np.float64)
            if not request['shg']:
                x32, y32 = (float(np.float32(x)) for x in origin)
                cell32 = float(np.float32(resolution))
                target_gt = (x32, cell32, 0., y32 + height * cell32, 0., -cell32)
            if (info.data_units.upper() != 'MM' or info.data_type != DataType.per_cum or
                    info.grid_type != grid_type or tuple(info.shape) != (height, width) or
                    not np.allclose(saved.transform.to_gdal(), target_gt, rtol=0., atol=1e-5)):
                raise ValueError('Los metadatos de un registro DSS no coinciden con la malla de lluvia.')
            if not request['shg'] and (info.crs != request['wkt'] or info.tzid != 'UTC'
                                       or not info.is_interval or info.tzoffset != 0):
                raise ValueError('La proyección o referencia temporal DSS no coincide con la exportación.')
            array = np.load(manifest.parent / record['file'], allow_pickle=False)
            stored = np.ma.filled(saved.read(), undefined)
            expected = np.where(np.isfinite(array), array, undefined)
            if not np.allclose(stored, expected, rtol=1e-7, atol=1e-8):
                raise ValueError('Los valores del registro DSS no coinciden con el ráster preparado.')
    manifest.with_suffix('.verificado').write_text(str(len(request['rows'])), encoding='ascii')


if __name__ == '__main__':
    run(*(Path(arg).resolve() for arg in sys.argv[1:]))
