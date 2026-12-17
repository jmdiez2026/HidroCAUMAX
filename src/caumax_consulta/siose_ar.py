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


def propose(key):
    """Return candidate codes and an optional unique preselection."""
    cov, attrs = key
    flags = set(attrs)
    if 47 in flags:
        return ['33400'], None
    if 42 in flags:
        return ['24410','24420'], None
    if 41 in flags and cov in (310,312,313):
        return ['31150'], None
    if 40 in flags and cov in (312,313):
        return ['31130'], None
    if 38 in flags:
        return ['21100','23100'], None
    if flags == {31} or flags == {32}:
        dry = 31 in flags
        if cov in (231,232):
            code = ('221' if cov == 231 else '223') + ('10' if dry else '20')
            return [code], options_for(code)[0].key
        if cov in (222,223,224):
            return (['22210'] if dry else ['22221'] if cov == 222 else ['22223','22222']), None
        if cov in (210,280):
            return (['21100'] if dry else ['21210','21300']), None
    if cov in DIRECT and not flags:
        code = DIRECT[cov]
        options = options_for(code)
        return [code], options[0].key if len(options) == 1 else None
    return SUGGEST.get(cov,'').split(), None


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
    shapes = {}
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
        sql = ('SELECT ID_POLYGON, ID_COBERTURA, ID_ATRIBUTOS, '+pct+' FROM '+table+
               ' JOIN ids ON ids.id=ID_POLYGON')
        for pid, cov, raw, percent in db.execute(sql):
            _check(cancel)
            attrs = tuple(sorted({int(v) for v in str(raw or '').split(',') if v.strip()}))
            fraction = float(percent)/100
            if not 0 <= fraction <= 1:
                raise ValueError('Porcentaje de cobertura no válido.')
            if fraction:
                values[str(pid)].append(((int(cov), attrs), fraction))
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
