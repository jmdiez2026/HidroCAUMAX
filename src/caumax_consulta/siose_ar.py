"""Supervised analytical crosswalk, not an official CLC inventory.
IGN SIOSE AR tables v1.0, 24/03/2022; SNCZI Anejo II table 2.
https://www.siose.es/documents/d/guest/tablas_coberturas_usos_atributos
"""
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import math
import sqlite3
from contextlib import closing
from osgeo import ogr, osr
from .basin_hydrology import _basin, _check
from .internal_po_rules import PoBand, PoRule, options_for, snczi_rows

NAMES = {"101":"Edificación","102":"Zona verde artificial y arbolado urbano","104":"Zonas pavimentadas o selladas","105":"Piscina","106":"Balsas y estanques","111":"Otras construcciones","112":"Construcción deportiva","121":"Suelo no edificado","122":"Zona abierta","132":"Zonas de extracción","133":"Zonas de vertido","140":"Red de transporte terrestre sin catalogar","141":"Autopistas y autovías","142":"Carreteras","143":"Vías urbanas","144":"Caminos y sendas","145":"Vías de ferrocarril","200":"Cultivos","210":"Cultivos herbáceos","222":"Frutales cítricos","223":"Frutales no cítricos","224":"Frutos secos","231":"Viñedo","232":"Olivar","241":"Otros cultivos permanentes","251":"Viñedo-olivar","252":"Viñedo-frutal","253":"Frutos secos y viñedo","254":"Asociación cítricos-viñedo","255":"Frutos secos y olivar","256":"Olivar-frutal","257":"Asociación olivar-cítricos","258":"Asociación cítricos-frutales","259":"Asociación cítricos-frutales de cáscara","260":"Asociación frutales-frutales de cáscara","280":"Huerta","290":"Prados","300":"Pastizal","301":"Pastizal-matorral","310":"Arbolado","312":"Frondosas caducifolias","313":"Frondosas perennifolias","316":"Coníferas","320":"Matorral","330":"Terrenos con escasa o nula vegetación","331":"Playas, dunas y arenales","335":"Glaciares y nieves permanentes","351":"Acantilados marinos","354":"Coladas lávicas","400":"Coberturas húmedas","412":"Turberas","421":"Marismas","423":"Salinas","500":"Coberturas de agua","511":"Cursos de agua","513":"Lagos y lagunas","514":"Embalses","515":"Canales","522":"Estuarios","523":"Mares y océanos"}
DIRECT = {132:'13100', 133:'13200', 141:'12210', 145:'12220',
          335:'33500', 412:'41200', 421:'42100', 423:'42200',
          515:'51120', 522:'52200', 523:'52300'}
SUGGEST = {101:'11200 11100 12110',102:'14100',104:'12200 12100',106:'51220',
           112:'14220',121:'13300',140:'12200',142:'12200',143:'12200',
           144:'12200',200:'21100 21200',210:'21100 21210 21300',
           222:'22221',223:'22210 22222 22223',224:'22210 22223',
           231:'22100',232:'22300',280:'21100 21210',290:'23100',
           300:'32100 32121 32122',301:'32100 32311 32312',310:'31100 31200 31300',
           312:'31120',313:'31110',316:'31200',320:'32311 32312 32210 32400',
           330:'33300 33200',331:'33110',351:'33200',354:'33230',400:'41100',
           511:'51110',513:'51210 52100',514:'51220'}
RULES = {rule.key:rule for code, _, _ in snczi_rows() for rule in options_for(code)}


# Candidate families only. Parcel use is context, never a replacement for cover.
SUGGEST.update({
    101:'11100 11210 11220 12110 12120', 104:'12200 12100 11200',
    105:'14220 11220', 106:'51220 51210',111:'12100 12120',
    112:'14220 14200',121:'13300 11200',122:'14100 33300',
    140:'12200',143:'12200 11100 11200',144:'12200 33300',
    200:'21100 21200 24100',210:'21100 21210 21300',222:'22221 22210',
    241:'22200 24100',280:'21100 21210 21220',
    300:'32100 32110 32111 32112 32121 32122 23100',
    301:'32100 32311 32312 32400',310:'31100 31200 31300 32400',
    312:'31120 31140 31150',313:'31110 31140 31160',316:'31200 31210 31220',
    320:'32210 32220 32311 32312 32320 32400',
    330:'33120 33200 33220 33300 33310 33320 33330',
    351:'33200 33210',400:'41100 41200 42100 42300',
    500:'51100 51210 51220 52100 52200 52300'})
for _id in range(251,261):
    SUGGEST[_id] = '24212 24222 24230'

USES = {
    1110:'',1120:'12100',1200:'',1300:'13100',1310:'13100',1320:'13100',1330:'13100',
    1410:'',1420:'',1500:'',1600:'24410 24420',3133:'14220',
    3421:'14220',3422:'14220',3431:'14210',3432:'14220',3441:'14100',
    3442:'14220',3450:'14200',4111:'12200',4112:'12200',4113:'12200',
    4121:'12220',4122:'12220',4130:'12400',4140:'12300',4150:'12200',
    4200:'12100',4331:'13200',5000:'11100 11210 11220',6100:'13300',
    6200:'',6310:'',6320:'',6600:''}
for _id in (2000,2110,2120,2130,2140,2150,2160,2170,2180,2190,2210,2220,2230,
            2310,2320,2330,2340,2350,2400,2410,2420,2430,2500):
    USES[_id] = '12110'
for _id in (3110,3120,3131,3132,3140,3210,3220,3230,3240,3250,3310,3311,
            3320,3330,3340,3350,3351,3410,3500,4310,4321,4322,4332,4340):
    USES[_id] = '12120'


def propose(key):
    """Cover, attributes and optional parcel uses. Never infer a fire from bare soil."""
    cov, attrs = key[:2]
    uses = key[2] if len(key) > 2 else ()
    flags = set(attrs)
    if 47 in flags:
        return ['33400'], None
    if 42 in flags or (1600 in uses and 200 <= cov <= 320):
        return ['24410','24420','24400'], None
    if 41 in flags and cov in (310,312,313):
        return ['31150'], None
    if 40 in flags and cov in (312,313):
        return ['31130'], None
    if 38 in flags and 200 <= cov <= 301:
        return ['21100','23100'], None
    if 45 in flags and cov in (310,312,313,316,320,330):
        return ['32400','32410','32420','32430'], None
    if 28 in flags and cov < 200:
        return ['13300'], None
    if 37 in flags and cov in (200,210,280):
        return ['21100','21210'], None
    if flags == {31} or flags == {32}:
        dry = 31 in flags
        if cov in (231,232):
            code = ('221' if cov == 231 else '223') + ('10' if dry else '20')
            return [code], options_for(code)[0].key
        if cov in (222,223,224):
            return (['22210'] if dry else ['22221'] if cov == 222 else ['22223','22222']), None
        if cov in (210,280):
            return (['21100'] if dry else ['21210','21300']), None
        if 251 <= cov <= 260:
            return ['24212' if dry else '24222'], None
    if cov in DIRECT:
        code = DIRECT[cov]
        return [code], code if not flags and len(options_for(code)) == 1 else None
    codes = SUGGEST.get(cov,'').split()
    if cov in (101,102,104,105,106,111,112,121,122,140,142,143,144):
        context = [code for use in uses for code in USES.get(use,'').split()]
        codes = list(dict.fromkeys(context + codes))
    return codes, None


def _parcel_uses(db, parcels):
    """Read optional cadastral context. Multiple uses are retained, never added as cover."""
    names = [name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
             if name.upper().endswith(('T_USOS_MULTIPLES_AGRUPADOS','T_USOS_MULTIPLE_AGRUPADOS','T_USOS'))]
    result = defaultdict(set)
    if not parcels:
        return result
    db.execute('CREATE TEMP TABLE parcels (parcel TEXT PRIMARY KEY)')
    db.executemany('INSERT OR IGNORE INTO parcels VALUES (?)', ((v,) for v in parcels.values()))
    for name in sorted(names, key=lambda n:n.upper().endswith('T_USOS')):
        table = '"' + name.replace('"','""') + '"'
        fields = {r[1].upper() for r in db.execute('PRAGMA table_info('+table+')')}
        col = next((v for v in ('USO','ID_USO','ID_USO_MAX') if v in fields), None)
        if not col or 'ID_PARCELA' not in fields:
            continue
        for parcel, use in db.execute('SELECT ID_PARCELA,'+col+' FROM '+table+
                                      ' JOIN parcels ON parcel=ID_PARCELA'):
            if str(use).isdigit():
                result[str(parcel)].add(int(use))
        if result:
            break
    return result


def read_inventory(path, analysis, cancel=lambda:False):
    basin, ref, area = _basin(analysis)
    ds = ogr.Open(str(path), 0)
    if ds is None:
        raise ValueError('No se pudo leer el GeoPackage.')
    names = [layer.GetName() for layer in ds]
    polys = [n for n in names if n.upper().endswith('T_POLIGONOS')]
    if len(polys) != 1:
        raise ValueError('Seleccione un GeoPackage provincial con una tabla T_POLIGONOS.')
    layer = ds.GetLayerByName(polys[0])
    if layer.GetSpatialRef() is None:
        raise ValueError('Falta el sistema de referencia de SIOSE AR.')
    src = layer.GetSpatialRef().Clone()
    src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    crop = basin.Clone()
    crop.Transform(osr.CoordinateTransformation(ref, src))
    layer.SetSpatialFilter(crop)
    transform = osr.CoordinateTransformation(src, ref)
    shapes, parcels = {}, {}
    has_parcel = layer.GetLayerDefn().GetFieldIndex("ID_PARCELA") >= 0
    for feature in layer:
        _check(cancel)
        geom = feature.GetGeometryRef().Clone()
        geom.Transform(transform)
        part = geom.Intersection(basin)
        if part is None:
            raise ValueError('Intersección SIOSE no válida.')
        if part.IsEmpty() or part.GetDimension() != 2 or part.GetArea() <= 0:
            continue
        pid = str(feature.GetField('ID_POLYGON'))
        if pid in shapes or pid == 'None':
            raise ValueError('Identificador de polígono ausente o repetido.')
        if has_parcel and feature.GetField("ID_PARCELA") is not None:
            parcels[pid] = str(feature.GetField("ID_PARCELA"))
        shapes[pid] = (bytes(part.ExportToWkb()), part.GetArea())
    if not shapes:
        raise ValueError('La provincia seleccionada no cubre esta cuenca.')
    values = defaultdict(list)
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as db:
        tables = [n for n, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                  if n.upper().endswith('T_VALORES')]
        if len(tables) != 1:
            raise ValueError('Se requiere una sola tabla T_VALORES.')
        table = '"' + tables[0].replace('"','""') + '"'
        fields = {r[1].upper() for r in db.execute('PRAGMA table_info('+table+')')}
        pct = 'SUPERF_POR_SINREDONDEO' if 'SUPERF_POR_SINREDONDEO' in fields else 'SUPERF_POR'
        db.execute('CREATE TEMP TABLE ids (id TEXT PRIMARY KEY)')
        db.executemany('INSERT INTO ids VALUES (?)', ((k,) for k in shapes))
        db.set_progress_handler(lambda: int(cancel()), 10000)
        uses = _parcel_uses(db, parcels)
        sql = ('SELECT ID_POLYGON, ID_COBERTURA, ID_ATRIBUTOS, '+pct+' FROM '+table+
               ' JOIN ids ON ids.id=ID_POLYGON')
        for pid, cov, raw, percent in db.execute(sql):
            _check(cancel)
            attrs = tuple(sorted({int(v) for v in str(raw or '').split(',') if v.strip()}))
            fraction = float(percent)/100
            if not 0 <= fraction <= 1:
                raise ValueError('Porcentaje de cobertura no válido.')
            if fraction:
                context = tuple(sorted(uses.get(parcels.get(str(pid)), ())))
                key = (int(cov), attrs, context) if context else (int(cov), attrs)
                values[str(pid)].append((key, fraction))
    areas = defaultdict(float)
    for pid, (_, size) in shapes.items():
        total = sum(v for _, v in values[pid])
        if not math.isclose(total, 1, abs_tol=.001):
            raise ValueError(f'El polígono {pid} suma {total*100:.3f} %. Revise T_VALORES.')
        values[pid] = [(k, v/total) for k,v in values[pid]]
        for k,v in values[pid]:
            areas[k] += v*size
    if sum(areas.values()) > area*1.001:
        raise ValueError('La superficie excede la cuenca. Revise posibles solapes.')
    return shapes, values, areas, area


def make_cover(inventory, selected, wkt):
    shapes, values, areas, _ = inventory
    if set(selected) != set(areas) or any(v not in RULES for v in selected.values()):
        raise ValueError('Revise todas las correspondencias antes de calcular.')
    features = []
    rules = {}
    for pid, (geometry, _) in shapes.items():
        mix = tuple(sorted((selected[k], f) for k,f in values[pid]))
        if mix not in rules:
            if len(mix) == 1:
                rule = RULES[mix[0][0]]
            else:
                def band(name, label):
                    return PoBand(label, '—', tuple(sum(getattr(RULES[k], name).values[i]*f
                                  for k,f in mix) for i in range(4)))
                rule = PoRule(str(len(rules)), 'MIX', ' + '.join(f'{k} {f:.4%}' for k,f in mix),
                              band('flat','< 3 %'), band('steep','≥ 3 %'))
            rules[mix] = (str(len(rules)), rule)
        code, rule = rules[mix]
        features.append(SimpleNamespace(geometry_wkb=geometry, po_code=code, siose_rule=rule))
    return SimpleNamespace(features=features, buffered_features=(), crs_wkt=wkt)
