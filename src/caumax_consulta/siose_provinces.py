"""Official SIOSE AR provincial catalogue and reusable, validated local files.

Catalogue snapshot: CNIG, 18 December 2026, GeoPackage filter (92 records).
The download itself uses the public detail page, not an undocumented URL or
a bypass of the CNIG authentication / verification workflow.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
import zipfile

from osgeo import ogr, osr
from .basin_hydrology import _basin

CATALOGUE = 'https://centrodedescargas.cnig.es/CentroDescargas/siose-ar'
DETAIL = 'https://centrodedescargas.cnig.es/CentroDescargas/detalleArchivo?sec='
BOUNDARIES = 'https://api-features.ign.es/collections/administrativeunit/items'
ATTRIBUTION = 'SIOSE AR · Instituto Geográfico Nacional / CNIG · CC BY 4.0'
# INE/SIGPAC province code | year:catalogue ID:compressed MB
CATALOGUE_DATA = """
01 2017:11599558:747.44 2020:12556911:824.16
02 2018:11264226:1732.23 2020:12556913:1997.93
03 2017:11580905:3959.84 2020:13141123:2976.76
04 2016:11599569:1985.22 2020:13141141:1923.07
05 2017:11545720:1563.16 2020:12556915:1873.67
06 2016:11264726:2379.11 2020:12556917:3066.43
07 2018:11546849:1528.89
08 2018:11600926:2929.78 2020:13141125:4235.26
09 2017:11545722:3153.88 2020:12556919:3612.04
10 2016:11264724:2598.61 2020:12556921:3267.39
11 2016:11599570:826.09 2020:13141127:900.00
12 2018:11580907:2343.17
13 2018:11264227:1949.94 2020:12556923:2668.09
14 2016:11599571:1443.11 2020:13141131:1448.68
15 2017:11410243:4243.60
16 2018:11264228:2439.22 2020:12556925:3394.41
17 2018:11600928:1362.36
18 2016:11599572:2308.95 2020:13141133:2251.07
19 2018:11264229:2503.10 2020:12556927:2908.24
20 2017:11599559:632.78 2020:12556929:698.41
21 2016:11599573:1073.50 2020:13141135:1023.33
22 2018:11545610:2364.05 2020:12709910:2502.35
23 2016:11599574:1705.51 2020:13141137:1754.79
24 2017:11545724:3275.88 2020:12556931:4747.40
25 2018:11600930:2539.44
26 2017:11410255:1447.83 2020:12556933:1519.47
27 2017:11410245:3943.44
28 2017:11546851:2371.39 2020:12556935:2632.18
29 2016:11599576:1842.81
30 2016:11340438:2411.73 2020:12556937:2638.46
31 2017:11546853:2218.22 2020:12556939:2846.10
32 2017:11410247:4189.23
33 2017:11410251:3700.26 2020:12556941:4193.15
34 2017:11545726:1047.97 2020:12556943:1344.95
35 2018:11426726:2086.87 2020:12556945:1119.95
36 2017:11410249:3407.36
37 2017:11545728:1753.51 2020:12556947:2351.25
38 2018:11426727:1556.32 2020:12556949:1440.62
39 2017:11410253:2055.37 2020:13141129:1718.71
40 2017:11545730:1197.89 2020:12556951:1415.14
41 2016:11599577:1551.61 2020:13141139:1625.70
42 2017:11545732:1839.69 2020:12556953:2126.10
43 2018:11600932:2155.95
44 2018:11545608:3038.03 2020:12709914:3196.37
45 2018:11264230:2333.43 2020:12556955:2623.99
46 2018:11580909:4495.26
47 2017:11545734:923.78 2020:12556957:1532.64
48 2017:11599560:771.40 2020:12556959:741.43
49 2017:11545736:1955.42 2020:12556961:2558.07
50 2018:11545606:3633.30 2020:12709912:3897.64
51 2018:11264231:11.80
52 2018:11264232:14.00
54 2017:11625565:0.96
"""


@dataclass(frozen=True)
class Package:
    code: str
    name: str
    year: int
    sec: str
    mb: float

    @property
    def url(self):
        return DETAIL + self.sec

    @property
    def cache_name(self):
        return f'SAR{self.year}_{self.code}_{self.sec}.gpkg'

    def matches(self, path):
        # CNIG examples: SAR2017_15_CORUÑA_GPKG.ZIP.
        name = Path(path).name.upper()
        return (name == self.cache_name.upper() or
                bool(re.match(rf'SAR[_-]?{self.year}[_-]{self.code}(?:[_-]|\.)', name))
                and name.endswith(('.ZIP', '.GPKG')))


def editions(code, name):
    for line in CATALOGUE_DATA.strip().splitlines():
        p, *rows = line.split()
        if p == code:
            return sorted((Package(code, name, int(y), i, float(m))
                           for y, i, m in (r.split(':') for r in rows)),
                          key=lambda pkg: pkg.year, reverse=True)
    raise ValueError(f'No consta un GeoPackage SIOSE AR para {name} ({code}).')


def _cancel(cancel):
    if cancel():
        raise InterruptedError('Descarga SIOSE AR cancelada.')


def provinces(analysis, cancel=lambda: False, *, get=None):
    """Use exact intersection, not the outlet or the bounding rectangle alone."""
    basin, ref, _ = _basin(analysis)
    ll = osr.SpatialReference()
    ll.ImportFromEPSG(4326)
    ll.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    shape = basin.Clone()
    shape.Transform(osr.CoordinateTransformation(ref, ll))
    x0, x1, y0, y1 = shape.GetEnvelope()
    url = BOUNDARIES + '?' + urlencode(dict(f='json', bbox=f'{x0},{y0},{x1},{y1}',
                                              nationallevelname='Provincia', limit=100))
    _cancel(cancel)
    if get is None:
        with urlopen(Request(url, headers={'User-Agent': 'HidroCAUMAX SIOSE AR',
                                            'Accept': 'application/geo+json'}), timeout=45) as response:
            payload = response.read(150_000_001)
        if len(payload) > 150_000_000:
            raise ValueError('Respuesta excesiva del servicio de provincias del IGN.')
        data = json.loads(payload)
    else:
        data = get(url)
    features = data.get('features', [])
    if data.get('numberMatched', len(features)) != len(features):
        raise ValueError('El IGN devolvió una lista incompleta de provincias.')
    result = {}
    back = osr.CoordinateTransformation(ll, ref)
    for feature in features:
        _cancel(cancel)
        prop = feature['properties']
        if prop.get('nationallevelname') != 'Provincia':
            continue
        geom = ogr.CreateGeometryFromJson(json.dumps(feature['geometry']))
        if geom is None or geom.IsEmpty():
            continue
        if not geom.IsValid():
            geom = geom.MakeValid()
        geom.Transform(back)
        if not geom.Intersects(basin):
            continue
        overlap = geom.Intersection(basin)
        if overlap is None or overlap.GetDimension() != 2 or overlap.GetArea() <= 0.01:
            continue
        code = str(prop['nationalcode'])[4:6]
        result[code] = prop['nameunit']
    if not result:
        raise ValueError('No se localizaron provincias españolas para la divisoria activa.')
    return sorted(result.items())


def validate_package(path):
    """Reject GDB, plain exports, incomplete or incompatible GeoPackages."""
    path = Path(path)
    if not path.is_file() or path.suffix.lower() != '.gpkg':
        raise ValueError('Se necesita un GeoPackage SIOSE AR original.')
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as db:
        names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for suffix, required in [('T_POLIGONOS', {'ID_POLYGON'}),
                                 ('T_VALORES', {'ID_POLYGON','ID_COBERTURA','ID_ATRIBUTOS'})]:
            matching = [n for n in names if n.upper().endswith(suffix)]
            if len(matching) != 1:
                raise ValueError(f'El GeoPackage no contiene una única tabla {suffix}.')
            fields = {r[1].upper() for r in db.execute('PRAGMA table_info("'+matching[0].replace('"','""')+'")')}
            if not required <= fields or (suffix == 'T_VALORES' and not
                    {'SUPERF_POR','SUPERF_POR_SINREDONDEO'} & fields):
                raise ValueError(f'Faltan campos oficiales de {suffix}.')
    ds = ogr.Open(str(path), 0)
    if ds is None or not any(layer.GetName().upper().endswith('T_POLIGONOS')
                             and layer.GetSpatialRef() is not None for layer in ds):
        raise ValueError('GeoPackage sin geometrías SIOSE AR georreferenciadas.')
    return path


def local_package(pkg, folder):
    file = Path(folder)/pkg.cache_name
    if file.exists():
        return validate_package(file)
    return None


def import_package(pkg, source, folder, cancel=lambda:False):
    """Extract only the single GPKG; no archive paths are ever extracted."""
    source, folder = Path(source), Path(folder)
    if not pkg.matches(source):
        raise ValueError(f'El nombre no identifica SIOSE AR {pkg.year} · {pkg.name}.')
    folder.mkdir(parents=True, exist_ok=True)
    target=folder/pkg.cache_name
    if target.exists():
        return validate_package(target)
    temp=folder/(uuid4().hex+'.gpkg')
    try:
        if source.suffix.lower()=='.zip':
            with zipfile.ZipFile(source) as archive:
                files=[i for i in archive.infolist() if not i.is_dir() and i.filename.lower().endswith('.gpkg')]
                if len(files)!=1:
                    raise ValueError('Se esperaba un GeoPackage provincial dentro del ZIP.')
                if shutil.disk_usage(folder).free < files[0].file_size + 100_000_000:
                    raise OSError('Espacio insuficiente para descomprimir el GeoPackage.')
                with archive.open(files[0]) as inp, temp.open('xb') as out:
                    while True:
                        _cancel(cancel)
                        chunk=inp.read(4*1024*1024)
                        if not chunk: break
                        out.write(chunk)
        else:
            with source.open('rb') as inp, temp.open('xb') as out:
                while True:
                    _cancel(cancel)
                    chunk=inp.read(4*1024*1024)
                    if not chunk: break
                    out.write(chunk)
        validate_package(temp)
        _cancel(cancel)
        if target.exists():
            return validate_package(target)
        temp.rename(target)
        return target
    finally:
        temp.unlink(missing_ok=True)


def manifest(packages, files, folder):
    """Persist source identities of every province for automatic MDT recalculation."""
    if len(files)==1:
        return Path(files[0])
    records=[]
    for pkg, file in zip(packages, files):
        p=Path(file).resolve()
        st=p.stat()
        records.append(dict(path=str(p), size=st.st_size, mtime_ns=st.st_mtime_ns,
                            province=pkg.code, year=pkg.year, source=pkg.url))
    payload=json.dumps(dict(format='HidroCAUMAX-SIOSE-AR-1', attribution=ATTRIBUTION,
                            packages=records), ensure_ascii=False, sort_keys=True)
    path=Path(folder)/('SIOSE_AR_'+sha256(payload.encode()).hexdigest()[:20]+'.json')
    if not path.exists():
        temp=path.with_name(uuid4().hex+'.json')
        try:
            temp.write_text(payload,encoding='utf-8')
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    return path
