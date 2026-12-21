"""IGN INSPIRE WFS: SIOSE AR 2017, CODIIGE nomenclature, NOT native SAR codes.

The WFS GML mosaic exposes component percentages, unlike rendered WMS images
and the flattened OGC API Features representation. Local JSON is only a
bounded, reproducible cache of those observations, not a provincial GPKG.
https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Estruc_Cons_Bas_dat_SIOSE_v3.pdf
https://servicios.idee.es/wfs-inspire/ocupacion-suelo
Catalog semantic definitions: IDEE, Guía transformación CODIIGE-CT v2.4, Anexo B (2018).
"""
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit, parse_qs
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from http.client import IncompleteRead, RemoteDisconnected
import hashlib
import json
import math
import time
import xml.etree.ElementTree as ET
from uuid import uuid4
from osgeo import ogr, osr
from .basin_hydrology import _basin, _check
from .clc2000 import _polygons
from .internal_po_rules import options_for

URL = 'https://servicios.idee.es/wfs-inspire/ocupacion-suelo'
FORMAT = 'HidroCAUMAX-SIOSE-WFS-1'
PAGING_REVISION = 2  # 2026-12-19: IGN reports the page length as numberMatched
PAGE_SIZE = 50
# Start conservatively. Only healthy tiles with a verified continuation
# can grow, and an overloaded tile falls back at the very same offset.
MAX_PAGE_SIZE = 200
# The IGN WFS can fail even at COUNT=5 for one complex/dense page.
# Adapt only the failed tile, keep confirmed pages and cap all network work.
MAX_TILE_DEPTH = 4
MAX_WFS_REQUESTS = 1024
WFS_TIMEOUT_SECONDS = 480
MAX_PAGE_ATTEMPTS = 7
TILE_WORKERS = 3
OFFSET = 10000  # Internal tagged namespace; public code is always CODIIGE.
GML = '{http://www.opengis.net/gml/3.2}'
LCV = '{http://inspire.ec.europa.eu/schemas/lcv/4.0}'
WFS = '{http://www.opengis.net/wfs/2.0}'
XLINK = '{http://www.w3.org/1999/xlink}href'
# Ordered candidates; first is an explicit provisional choice, never an
# observed SNCZI subtype. 353 (burnt) deliberately needs human confirmation.
CATALOG = {
111:('Casco','11100 11200'),112:('Ensanche','11200 11100'),113:('Discontinuo','11200 11210 11220 11100'),114:('Zona verde urbana','14100'),
121:('Instalación agrícola o ganadera','12100-granjas 12100'),122:('Instalación forestal','12100 12120 21100-viveros'),123:('Extracción minera','13100 13200'),130:('Industrial','12110 12100'),140:('Servicio dotacional','12120 14200 14210 14220 14100'),150:('Asentamiento agrícola y huerta','21210 24223 24120 11200 11210 11220'),161:('Red viaria o ferroviaria','12200 12210 12220'),162:('Puerto','12300'),163:('Aeropuerto','12400 14200 14220 12100'),171:('Infraestructura de suministro','12120 12100 12110'),172:('Infraestructura de residuos','13200 12120'),
210:('Cultivo herbáceo','21100 21210 21300 24230'),220:('Invernadero','21210 21220 21100-hortalizas-R 21100-hortalizas-N 22100 22200 22210 22221 22222 22223 22300'),231:('Frutal cítrico','22221 22210'),232:('Frutal no cítrico','22210 22223 22222 22220 31100'),233:('Viñedo','22100 22110 22120'),234:('Olivar','22300 22310 22320'),235:('Otros cultivos leñosos','22200 22210 22223 21100-cereales-R 21100-cereales-N 21100-hortalizas-R 21100-hortalizas-N 21210'),236:('Combinación de cultivos leñosos','24212 24222 24230 22100 22200 22210 22221 22222 22223 22300'),240:('Prado','23100 24330'),250:('Combinación de cultivos','24230 24211 24213 24221 24223 24110 24120'),260:('Combinación de cultivos con vegetación','24310 24320 24330 24400 24410 24420'),
311:('Bosque de frondosas','31100 31110 31120 31130 31140 31150 31160 32410 32400-claras'),312:('Bosque de coníferas','31200 31210 31220 32420 32400-claras'),313:('Bosque mixto','31300 32430 32400-claras'),320:('Pastizal o herbazal','32100 32110 32111 32112 32121 32122 33300'),330:('Matorral','32300 32311 32312 32200 32210 32220 32320 33300'),340:('Combinación de vegetación','32400 32410 32420 32430 32100 32110 32111 32112 32121 32122 32300 32311 32312 32200 32210 32220 32320 33300'),351:('Playa, duna o arenal','33110'),352:('Roquedo','33200 33210 33220 33230 33120'),353:('Temporalmente desarbolado por incendios','33400 32400 33300'),354:('Suelo desnudo','33300 33310 33320 33330 33120'),
411:('Zona húmeda y pantanosa','41100 32400-empantanadas'),412:('Turbera','41200'),413:('Marisma','42100'),414:('Salina','42200'),511:('Curso de agua','51110 51120'),512:('Lago o laguna','51210 52100'),513:('Embalse','51220'),514:('Lámina de agua artificial','51220 51210 51120'),515:('Mar','52300'),516:('Glaciar o nieve perpetua','33500'),
}

def tagged(code): return OFFSET + int(code)
def is_wfs_code(code): return int(code) >= OFFSET

# CODIIGE-CT v2.4, Annex B, pp. 44–48. Neither a broad CLC family
# nor a SIGPAC declaration proves irrigation at observation, species
# or the internal makeup of a mosaic. Keep context for human review.
CONTEXT_ONLY = {
    tagged(111): 'La morfología de casco no cuantifica el sellado. 11100 inicial provisional; cambiar a 11200 exige evidencia de tejido y sellado real. CLC2018 111/112 es contexto, no medición del recinto WFS. Copa de árbol no acredita suelo permeable.',
    tagged(112): 'La trama de ensanche no cuantifica el sellado. 11200 inicial provisional; 11100 exige uso residencial continuo y >80 % de sellado real. CLC2018 111/112 solo contexto. Toda alternativa necesita fuente y fecha.',
    tagged(113): 'La separación del núcleo no cuantifica el sellado. 11200 inicial provisional; 11210/11220 españoles tienen igual P₀ pero no equivalen a clases de densidad homónimas de Urban Atlas. 11100 solo con >80 % sellado y tejido residencial continuo. Toda alternativa exige evidencia.',
    tagged(121): 'Verificar actividad, patios, naves, sellado y drenaje. 12100-granjas es provisional; 12100 industrial/comercial exige justificación. WFS no declara 27 nativo; Catastro currentUse es dominante de parcela y no prueba actividad de cada nave. No es 121 nativo SNE. Separar agua solo con geometría o fracción identificada.',
    tagged(122): 'Instalación forestal, no el 122 nativo ZAB sin cubierta específica. 12100 provisional; 12120 y 21100-viveros exigen justificación. CLC 211 no acredita vivero de secano. Excluir bosque anexo.',
    tagged(123): '123 incluye extracción, preparación primaria e instalaciones/depósitos asociados. 13100 provisional; 13200 solo residuo/estéril acreditado, no acopio útil. Superficies restauradas, huecos inundados en desuso o transformación industrial independiente: identificar cubierta y actividad, elección manual justificada; no deducir fracciones del CLC2018 ni del derecho minero.',
    tagged(130): '12110 hipótesis industrial; 12100 general requiere unidad industrial/comercial acreditada (130 incluye reparación, almacenamiento y distribución). No mide la fracción sellada ni recupera 27. Astillero portuario 12300, obra 13300 o cubierta actual tras abandono solo como revisión manual con evidencia. No inferir fracciones, drenaje ni actividad individual de CLC121, HRL o Catastro.',
    tagged(140): '140 incluye comercio, hotel, oficinas y ocio. 12120 inicial provisional; 14100, 14200/14210/14220 solo con actividad y unidad funcional verificadas. 14210 requiere golf identificado; recintos culturales/religiosos pueden ser 14220. Maniobras militares se clasifican por cubierta real. CLC2018/UA2018 no acredita subtipo, sello ni drenaje. Toda alternativa necesita justificación.',
    tagged(150): 'Huerta y poblamiento disperso: 21210 hipótesis herbácea; 24120 asociación anual/permanente, 24223 mosaico; 112x requiere tejido residencial y sellado acreditados. No confundir invernadero con edificación ni inventar fracciones.',
    tagged(161): '12200 es hipótesis funcional (1 mm), no acredita sellado: CODIIGE 161 incluye caminos y terrenos anexos. 12210 autopista y 12220 complejo ferroviario solo con evidencia. No inferir 33300 por falta de asfalto ni fracciones de una línea BTN/IGR.',
    tagged(163): 'Verificar pista sellada, actividad, recinto y estado en la fecha fuente. Pista no sellada deportiva/agrícola/forestal: CLC 142; militar: 121. Abandono: 124 solo con estructuras conservadas y sin otro uso reconocible. CLC2018 o AIP actual no acreditan estos atributos.',
    tagged(171): '171 agrupa generación, transporte, suministro, depuración, potabilización y desalación. Un punto EDAR Q2017 (estado 31/12/2016) no delimita cubierta ni acredita actividad 2017. 12120 provisional; 12100/12110 solo con justificación del recinto. Paneles solares no equivalen a suelo sellado; WFS no declara tipo, suelo inferior ni fracciones. HRL IMD incluye parques solares; CLC 121 no resuelve el perfil.',
    tagged(172): '172 define vertido; 13200 provisional para residuo sólido/líquido. 12120 solo corrección supervisada de tratamiento/reciclaje (CLC121, no vertedero). CLC132 excluye restauración y laguna biológica de depuración. Verificar cubierta actual; una balsa de residuos no es agua libre CLC512. No deducir fracciones.',
    tagged(210): '21100-cereales-R es hipótesis inicial. Incluye barbecho rotacional y suelo desnudo por transformación; no prueba abandono. 21210 requiere regadío permanente acreditado, 21300 arroz, 24230 mosaico de regímenes. SIGPAC y CLC2018 son indicios incluso con solape completo; verificar cultivo, régimen, geometría, cobertura, fecha y laboreo. Toda alternativa requiere evidencia.',
    tagged(231): '22221 provisional; 22210 solo con secano acreditado. Comprobar riego efectivo y estructura. Ser regable no acredita riego; abandono no declarado. Toda alternativa necesita justificación.',
    tagged(232): '22210 provisional; 22220 si regadío acreditado sin subtipo, 22222/22223 si especie identificada. Incluye frutos secos; 31100 solo con algarrobo y perfil de frondosa espesa acreditados. Toda alternativa necesita justificación.',
    tagged(235): '22200 hipótesis genérica. CLC 211/212 también puede incluir aromáticas y arbustos bajos cultivados; 222 incluye industriales permanentes. Revisar especie, estructura, régimen, laboreo y fecha. No inferir madera ni frutal, ni convertir cultivo en matorral natural.',
    tagged(236): 'Distinguir asociación indivisible y mosaico; acreditar dominancia, régimen, geometría y fecha. 24230 exige ambos regímenes y laboreo; no inventar fracciones. 24212 es hipótesis inicial.',
    tagged(250): 'Verificar composición, riego y laboreo en la fecha de observación. Mezclar cultivos no implica mezclar secano y regadío.',
    tagged(260): 'Comprobar cultivo o pasto, riego, laboreo y uso adehesado en la fecha de observación.',
    tagged(311): 'Frondosas: DA19–21 y origen de plantación no identifican edad, FCC ni sotobosque. 31130/31150 y 32410/claras requieren evidencia contemporánea; CLC2018/MFE son contexto.',
    tagged(312): 'Coníferas: 31200 provisional; 32420/claras requieren comprobar altura, FCC, restos de corta, sotobosque y fecha. CLC2018/MFE son contexto.',
    tagged(313): 'Mezcla forestal: comprobar especies, altura, FCC, regeneración y fecha. 32430/claras no se deducen de un solape CLC2018/MFE.',
    tagged(320): 'Pastizal espontáneo de densidad variable. Verificar piso supraforestal, bioclima, carácter aluvial y cubierta herbácea total; 33300 solo si la vegetación total es escasa y se excluyen otros procesos. HRL 2017 de cubierta y siega no acredita bioclima, pastoreo, permanencia ni riego; CLC2018 solo contexto.',
    tagged(330): 'Verificar formación, bioclima, cobertura arbustiva y cobertura vegetal total por separado. 32312 no implica 33300; este último requiere vegetación total escasa sobre suelo naturalmente desnudo. CLC2018 no decide el subtipo.',
    tagged(340): 'Comprobar vegetación, suelo desnudo y estado de regeneración en la fecha de observación.',
    tagged(352): 'CLC 331 no prueba una rambla ni CLC 332 su litología. Revisar cauce, sustrato y edad de la lava.',
    tagged(354): 'CLC 331 o 333 no identifica rambla, cárcava, xeroestepa ni alta montaña. Revisar vegetación y erosión.',
    tagged(411): '41100 provisional; 32400-empantanadas exige evidencia de estructura leñosa e inundación. CLC 324 no acredita esa fila; distinguir prado húmedo, turbera y régimen mareal. Cualquier cambio exige fuente, fecha y geometría.',
}

def name(code):
    n=int(code)-OFFSET
    return f'CODIIGE {n} · '+CATALOG.get(n,('Sin identificar',''))[0]

def candidate_rules(code):
    from .siose_ar import RULES
    result=[]
    for value in CATALOG.get(int(code)-OFFSET,('', ''))[1].split():
        if value in RULES:
            # Include all tillage variants of a numeric code; explicit variant first.
            result.append(value)
        result.extend(r.key for r in options_for(value))
    # Exact SNCZI subtypes must remain consistent with the CODIIGE
    # description: a reused numeric code is not itself proof of a subtype.
    n=int(code)-OFFSET
    if n in (210, 220):
        # CODIIGE defines nurseries as installations 122; no automatic zero
        # from the reused 21100 code in the herbaceous/greenhouse families.
        result=[k for k in result if k!='21100-viveros']
    if n != 121:
        result=[k for k in result if k!='12100-granjas']
    if n == 240:
        result=[k for k in result if k!='23100-abandonados']
    if n != 411:
        result=[k for k in result if k!='32400-empantanadas']
    return list(dict.fromkeys(result))

def default_rule(code):
    keys=candidate_rules(code)
    return keys[0] if keys and int(code)-OFFSET not in (220,353) else None


def profile_status(code):
    """Hydrological identifiability among catalogued candidates, not a validation rating."""
    from .siose_ar import RULES
    keys = candidate_rules(code)
    if not default_rule(code):
        return 'required'
    profiles = {(RULES[k].flat.values, RULES[k].steep.values) for k in keys}
    return 'stable' if len(profiles) == 1 else 'provisional'


# Retain the historical name for compatibility: these are warnings about
# any single-profile functional class, not just water.
WATER_GUIDANCE = {
    tagged(114): '14100 representa el jardín urbano funcional, no solo el césped. Pueden existir caminos y estanques asociados; no deducir compactación, riego o sellado ni extenderlo a un recinto deportivo. Toda alternativa requiere justificar actividad, cubierta, geometría, fecha y fuente.',

    tagged(162): '12300 es el perfil funcional portuario, incluso con carga no sellada y dársenas generalizadas. Un límite DEUP comprende usos diversos y no prueba cubierta. Separar agua, industria independiente u otra cubierta solo con identificación, fracción o geometría y fecha; no aplicar cero a todo el puerto. Toda alternativa necesita justificación.',
    tagged(233): '22100/22110/22120 tienen el mismo P₀. No inferir riego, laboreo, cubierta de calles ni abandono. 221 admite viñedo recientemente abandonado con estructura reconocible; comprobar cubierta y fecha si cambió.',
    tagged(234): '22300/22310/22320 tienen el mismo P₀. No inferir riego o cubierta de calles. Si se acredita abandono, revisar formación actual (323 o 322 en el norte ibérico); no convertir automáticamente en tierra de labor.',
    tagged(240): '23100, 23100-arbolados y 24330 comparten P₀, no estructura ni manejo. Alternativas solo con prueba de arbolado o mosaico. HRL GRA/HER/GRAME/GRAMD 2017 aporta contexto de cubierta/siega, no acredita pastoreo ni permanencia por sí solo. No deducir riego o laboreo R/N.',
    tagged(412): '41200 identifica el perfil histórico de turbera, no su almacenamiento disponible ni nivel freático. Drenaje, extracción y sucesión pueden cambiar la clase; no inferirlos del solape CLC2018 o de humedad observada. Toda alternativa necesita fuente, fecha, cubierta y geometría.',
    tagged(413): 'Verificar influencia marina. El humedal interior comparte los 2 mm de la marisma.',
    tagged(414): 'Salina de evaporación. Revisar abandono y recolonización. No inferir extracción minera.',
    tagged(511): '51110/51120 coinciden en P₀ histórico (0 mm). CODIIGE incluye cauces naturales y artificiales de caudal constante, estacional o esporádico. WFS no declara permanencia ni vegetación sobre agua (46); no deducir agua permanente ni pérdidas de transmisión. Distinguir suelo de ribera y cauce con geometría y fecha.',
    tagged(512): 'Distinguir lago o laguna continental de laguna costera. Verificar conexión marina.',
    tagged(513): 'Embalse por represamiento. El P₀ no determina la laminación ni el desagüe.',
    tagged(514): 'Agua artificial. El perfil de 0 mm no identifica tipo de vaso, llenado, capacidad libre ni desagüe. No extender a taludes, cubiertas o residuos líquidos; no confundir agua cartográfica con almacenamiento disponible.',
}


def choice_reason(code, rule):
    status = profile_status(code)
    if not rule or rule != default_rule(code):
        raise ValueError(f'La cubierta {name(code)} requiere una elección explícita.')
    if status == 'stable':
        if code in WATER_GUIDANCE:
            return 'Perfil P₀ coincidente · ' + WATER_GUIDANCE[code]
        return 'Perfil P₀ coincidente entre las alternativas CODIIGE catalogadas.'
    if status == 'provisional':
        if code == tagged(130):
            return 'Provisional WFS · ' + CONTEXT_ONLY[code]
        return 'Provisional WFS · CODIIGE generalizado; revisar uso y laboreo.'
    raise ValueError(f'La cubierta {name(code)} requiere supervisión.')


AUTO_PREFIXES = ('Provisional WFS','Perfil P₀ coincidente','Auxiliar WFS')
HYPOTHESIS_PREFIX = 'Hipótesis WFS'
UNCONFIRMED_PREFIXES = AUTO_PREFIXES + (HYPOTHESIS_PREFIX,)


def has_user_evidence(note):
    return bool(note and note.strip() and not note.strip().startswith(UNCONFIRMED_PREFIXES))


def decision_status(code, rule, note):
    # A click without an external reason never converts an automatic
    # hypothesis into a documented correspondence.
    if has_user_evidence(note):
        return 'supervisada'
    # Older logs may have treated a single overlapping CLC family as proof.
    if note.startswith('Auxiliar WFS') and code not in CONTEXT_ONLY and code not in (tagged(114),tagged(162),tagged(412)):
        return 'auxiliar'
    if rule in candidate_rules(code) and profile_status(code)=='stable':
        return 'stable'
    return 'provisional'


def decision_note(code, rule, note='', *, manual=False):
    if (rule == '21220' or code == tagged(220)) and not has_user_evidence(note):
        raise ValueError('Justifique material, fracción cubierta, captación, drenaje, fecha y fuente; 21220 histórico asigna 0 mm.')
    if code in (tagged(111),tagged(112),tagged(113)) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique tejido urbano, sellado real, actividad, geometría, fecha y fuente; Urban Atlas no identifica el subtipo CLC español.')
    if code in (tagged(114),tagged(140)) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique uso recreativo, actividad, cubierta, situación urbana, drenaje, geometría, fecha y fuente; un verde o un recinto deportivo no prueba golf.')
    if code == tagged(130) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique actividad industrial/comercial, cubierta, estado, geometría, fecha y fuente; no deduzca sellado ni drenaje.')
    if code == tagged(150) and needs_justification(code, rule) and not has_user_evidence(note):
        raise ValueError('Justifique composición, sellado, geometría, riego y laboreo cuando proceda, fecha y fuente de la huerta.')
    if rule == '32400-empantanadas' and not has_user_evidence(note):
        raise ValueError('Justifique la vegetación y el régimen hídrico de la zona empantanada.')
    if code in (tagged(411), tagged(412)) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Falta justificación de tipo de humedal/turbera, sustrato, vegetación, alteración, geometría, fecha y fuente.')
    if rule == '21100-viveros' and not has_user_evidence(note):
        raise ValueError('Justifique el vivero de secano antes de aplicar el P₀ histórico de 0 mm.')
    if code == tagged(123) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique depósito de estériles, acopio útil, transformación independiente o cubierta restaurada/inundada, actividad, geometría, fecha y fuente; no solo derecho minero.')
    if code in (tagged(121),tagged(122)) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique actividad, cubierta, sellado, drenaje, geometría, fecha y fuente de la instalación.')
    if code == tagged(171) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique actividad energética o servicio, cubierta del suelo, sellado, drenaje, geometría, fecha y fuente.')
    if code == tagged(172) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique depósito de residuos o tratamiento, cubierta, geometría, fecha y fuente; no deduzca agua libre.')
    if code == tagged(161) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique tipo de vía o complejo, firme, geometría, fecha y fuente del recinto de transporte.')
    if code == tagged(162) and rule != '12300' and not has_user_evidence(note):
        raise ValueError('Justifique cubierta y actividad del puerto, fracción/geometría, fecha y fuente; límite DEUP no basta.')
    if code == tagged(163) and rule != '12400' and not has_user_evidence(note):
        raise ValueError('Justifique pista no sellada o cubierta actual tras abandono, actividad, geometría, fecha y fuente del aeródromo.')
    if code in (tagged(311),tagged(312),tagged(313)) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique especie, altura, FCC, cubierta actual, fase de turno, geometría, fecha y fuente forestal.')
    if code == tagged(240) and needs_justification(code,rule) and not has_user_evidence(note):
        raise ValueError('Justifique prado permanente, arbolado o mosaico, manejo, geometría, fecha y fuente; siega detectada no acredita permanencia ni pastoreo.')
    if code in (tagged(320), tagged(330)) and needs_justification(code, rule) and not has_user_evidence(note):
        raise ValueError('Justifique formación vegetal, cobertura, bioclima o piso, fuente, geometría y fecha del recinto.')
    if code == tagged(232) and rule == '31100' and not has_user_evidence(note):
        raise ValueError('Justifique especie, estructura forestal espesa, geometría, fecha y fuente del perfil 31100.')
    if code in (tagged(231),tagged(232)) and needs_justification(code, rule) and not has_user_evidence(note):
        raise ValueError('Justifique régimen hídrico, especie cuando proceda, cubierta, geometría, fecha y fuente del frutal.')
    if code == tagged(210) and needs_justification(code, rule) and not has_user_evidence(note):
        raise ValueError('Justifique cultivo, régimen hídrico, estado, laboreo, geometría, cobertura, fecha y fuente; barbecho no es abandono y riego declarado no prueba arroz ni infraestructura permanente.')
    if code == tagged(235) and needs_justification(code, rule) and not has_user_evidence(note):
        raise ValueError('Justifique especie, estructura y cubierta entre filas, régimen, laboreo, geometría, fecha y fuente del cultivo. Las filas arables son analogías condicionadas.')
    if code == tagged(236) and needs_justification(code, rule) and not has_user_evidence(note):
        raise ValueError('Justifique composición, disposición, régimen, laboreo cuando proceda, geometría y fecha de la asociación leñosa.')
    if note and note.strip():
        return note.strip()
    if not rule or rule not in candidate_rules(code) or needs_justification(code) or rule=='33400':
        raise ValueError('La equivalencia requiere fuente o motivo explícito.')
    if profile_status(code)=='stable':
        if code in WATER_GUIDANCE:
            if manual and rule != default_rule(code):
                # Same P₀, different meaning: retain the user's choice on
                # this snapshot without upgrading its evidence status.
                return HYPOTHESIS_PREFIX + ' · ' + WATER_GUIDANCE[code]
            return 'Perfil P₀ coincidente · ' + WATER_GUIDANCE[code]
        return 'Perfil P₀ coincidente · variante catalogada; uso exacto no verificado.'
    return ((HYPOTHESIS_PREFIX+' · alternativa escogida por el usuario sin evidencia externa.')
            if manual else 'Provisional WFS · CODIIGE generalizado; revisar uso y laboreo.')


def needs_justification(code, rule=None):
    # A family-level overlay cannot prove these specific historical rows.
    from .siose_ar import urban_profile_review
    return (rule in ('21100-viveros', '21220', '32400-empantanadas')
            or urban_profile_review(code,rule)
            or (code in (tagged(111),tagged(112),tagged(113),tagged(114),tagged(140)) and rule is not None and rule != default_rule(code))
            or (code in (tagged(121),tagged(122),tagged(130),tagged(171),tagged(172)) and rule is not None and rule != default_rule(code))
            or (code in (tagged(123),tagged(411),tagged(412)) and rule is not None and rule != default_rule(code))
            or (code == tagged(161) and rule is not None and rule != '12200')
            or (code == tagged(162) and rule is not None and rule != '12300')
            or (code == tagged(163) and rule is not None and rule != '12400')
            or (code in (tagged(311),tagged(312),tagged(313),tagged(320),tagged(330)) and rule is not None and rule != default_rule(code))
            or (code == 290 and rule in ('23100-arbolados','24330'))
            or (code in (300, 301, 320) and rule == '33300')
            or (code == 301 and rule in ('32200', '32210', '32220', '32300', '32320'))
            or (code in (tagged(232),223,224,200) and rule == '31100')
            or (code in (tagged(150),tagged(210),tagged(231),tagged(232),tagged(235),tagged(236),tagged(240)) and rule is not None and rule != default_rule(code))
            or (code == 241 and rule is not None)
            or (code in (102,112) and rule is not None)
            or (code == 145 and rule == '12220')
            or (is_wfs_code(code) and profile_status(code) == 'required'))


def _reference():
    ref=osr.SpatialReference(); ref.ImportFromEPSG(4258)
    # WFS GML default EPSG:4258 is latitude, longitude.
    ref.SetAxisMappingStrategy(osr.OAMS_AUTHORITY_COMPLIANT)
    return ref

def _request_geometry(analysis):
    basin,ref,_=_basin(analysis)
    basin.Segmentize(max(1,math.sqrt(basin.GetArea())/100))
    if basin.Transform(osr.CoordinateTransformation(ref,_reference()))!=0:
        raise ValueError('No se pudo transformar la divisoria para consultar SIOSE AR.')
    if basin.IsEmpty() or not basin.IsValid():
        raise ValueError('Divisoria no válida tras transformar a EPSG:4258.')
    return basin

def bounds_for(analysis):
    basin=_request_geometry(analysis)
    xmin,xmax,ymin,ymax=basin.GetEnvelope()
    return (xmin-1e-7,ymin-1e-7,xmax+1e-7,ymax+1e-7)

def _class(element):
    href=element.get(XLINK,'') if element is not None else ''
    if not href.startswith(('https://registro.idee.es/codelist/CODIIGEValue/','http://registro.idee.es/codelist/CODIIGEValue/')) or not href.rsplit('/',1)[-1].isdigit():
        raise ValueError('Clase no identificada como CODIIGE en WFS SIOSE AR.')
    return int(href.rsplit('/',1)[-1])

def _tile_intersects(shape,tile):
    if shape is None:
        return True
    a,b,c,d=tile
    ring=ogr.Geometry(ogr.wkbLinearRing)
    for x,y in ((a,b),(c,b),(c,d),(a,d),(a,b)):
        ring.AddPoint_2D(x,y)
    polygon=ogr.Geometry(ogr.wkbPolygon)
    polygon.AddGeometry(ring)
    return bool(shape.Intersects(polygon))


class PaginationError(ValueError):
    """The service did not demonstrate a continuous, complete partition."""


class TemporaryWfsResponse(ValueError):
    """Incomplete XML or an exception document instead of a feature page."""


def _next_offset(root):
    link=root.get('next')
    if not link:
        return None
    official=urlsplit(URL)
    parsed=urlsplit(urljoin(URL,link))
    # Do not request the provided URL. Inspect only its offset and rebuild the
    # query against our fixed official host and the original bounding box.
    if (parsed.scheme not in ('http','https') or parsed.hostname!=official.hostname
            or parsed.path!=official.path or parsed.username or parsed.password):
        raise PaginationError('Enlace WFS de paginación ajeno al servicio oficial.')
    offsets=[value for key,items in parse_qs(parsed.query).items()
             if key.upper()=='STARTINDEX' for value in items]
    if len(offsets)!=1 or not offsets[0].isdigit():
        raise PaginationError('El enlace siguiente del WFS carece de STARTINDEX válido.')
    return int(offsets[0])


def _epsg4258(value):
    # Standard EPSG URN and HTTP forms, with authority-compliant lat/lon order.
    return (value in ('EPSG:4258','http://www.opengis.net/def/crs/EPSG/0/4258',
                      'https://www.opengis.net/def/crs/EPSG/0/4258')
            or (value.startswith('urn:ogc:def:crs:EPSG:') and value.rsplit(':',1)[-1]=='4258'))


def parse_page(payload,cancelled,*,include_next=False):
    if b'<!DOCTYPE' in payload.upper() or b'<!ENTITY' in payload.upper():
        raise ValueError('Respuesta XML no válida.')
    try:
        root=ET.fromstring(payload)
    except ET.ParseError as exc:
        raise TemporaryWfsResponse('Respuesta WFS XML incompleta o no válida.') from exc
    if root.tag != WFS+'FeatureCollection':
        if root.tag.rsplit('}',1)[-1] in ('ExceptionReport','ServiceExceptionReport','html','HTML'):
            raise TemporaryWfsResponse('El servidor devolvió una excepción en lugar de polígonos WFS.')
        raise ValueError('El WFS no devolvió una colección de polígonos SIOSE AR.')
    records={}
    for member in root.findall(WFS+'member'):
        _check(cancelled)
        unit=member.find(LCV+'LandCoverUnit')
        if unit is None: raise ValueError('Unidad WFS no reconocida.')
        pid=unit.get(GML+'id')
        geom_container=unit.find(LCV+'geometry')
        if not pid or geom_container is None or len(geom_container)!=1:
            raise ValueError('Falta geometría o identificador WFS SIOSE AR.')
        xml=geom_container[0]
        if not _epsg4258(xml.get('srsName','')):
            raise ValueError('Sistema de coordenadas WFS inesperado.')
        geom=ogr.CreateGeometryFromGML(ET.tostring(xml,encoding='unicode'))
        if geom is None or geom.IsEmpty() or geom.GetDimension()!=2:
            raise ValueError('Geometría WFS no válida.')
        geom=_polygons(geom if geom.IsValid() else geom.MakeValid()); geom.FlattenTo2D()
        if geom.IsEmpty(): raise ValueError('Geometría WFS sin superficie.')
        obs=unit.findall('.//'+LCV+'LandCoverObservation')
        if len(obs)!=1: raise ValueError('Observación de cubierta WFS ausente o múltiple.')
        components=defaultdict(float)
        for component in obs[0].findall('.//'+LCV+'LandCoverValue'):
            code=_class(component.find(LCV+'class'))
            percent=component.findtext(LCV+'coveredPercentage')
            if percent is None: raise ValueError('Falta el porcentaje de una cubierta WFS.')
            p=float(percent)
            if not math.isfinite(p) or not 0<=p<=100: raise ValueError('Porcentaje WFS inválido.')
            if p: components[code]+=p
        total=math.fsum(components.values())
        # Whole-number service percentages can have limited rounding error.
        if not components or abs(total-100)>max(1,0.5*len(components)):
            raise ValueError(f'El mosaico WFS {pid} suma {total:.2f} %, no 100 %.')
        data={'wkb':bytes(geom.ExportToWkb()).hex(),'parts':[[c,v/total] for c,v in sorted(components.items())],
              'observation_date':obs[0].findtext(LCV+'observationDate')}
        if pid in records: raise ValueError('Identificador repetido en una página WFS.')
        records[pid]=data
    count=int(root.get('numberReturned','-1'))
    if count!=len(records): raise ValueError('Respuesta WFS incompleta.')
    raw_matched=root.get('numberMatched','unknown')
    matched=None if raw_matched=='unknown' else int(raw_matched)
    if matched is not None and matched < 0:
        raise PaginationError('Número de polígonos WFS inválido.')
    return (records,matched,_next_offset(root)) if include_next else (records,matched)


def _collect_pages(read,cancelled):
    """Follow explicit next offsets, tolerating the observed page-local count.

    The real IGN service returned numberMatched=numberReturned on successive
    pages with STARTINDEX=0,2,4 and a next link. Treating that count as the
    total terminates at the first page. Never accept repeated IDs, skipped
    offsets, a changing credible total or an empty page before that total.
    """
    data={}; start=0; total=None; page_local=False
    while True:
        _check(cancelled)
        batch,matched,next_start=read(start)
        end=start+len(batch)
        if data.keys() & batch.keys():
            raise PaginationError('Paginación WFS repetida; se rechaza la descarga parcial.')
        if matched is not None:
            if total is not None and matched!=total:
                raise PaginationError('Número total de polígonos WFS cambiante.')
            if matched<end or (next_start is not None and matched<=end):
                if matched!=len(batch):
                    raise PaginationError('Número de polígonos WFS incompatible con la página.')
                page_local=True; total=None
            elif not page_local:
                total=matched
        data.update(batch)
        if next_start is not None:
            if not batch or next_start!=end:
                raise PaginationError('El enlace siguiente del WFS omite o repite posiciones.')
            start=next_start
            continue
        if not batch:
            if total is not None and end<total:
                raise PaginationError('Paginación WFS incompleta.')
            return data
        if total is not None:
            if end==total:
                return data
            if end>total:
                raise PaginationError('Paginación WFS excede el total declarado.')
        elif page_local:
            # The next link is authoritative when matched counts this page.
            # Its absence on a nonempty terminal page ends the chain.
            return data
        # Unknown total or omitted link before a credible total: continue
        # until an explicit terminal page or the bounded request limit.
        start=end


def _contains_bounds(saved, actual):
    """Use the same EPSG:4258 tolerance for the cache hint and final clipping."""
    return (len(saved) == 4 and all(math.isfinite(v) for v in saved)
            and actual[0] >= saved[0]-1e-7 and actual[1] >= saved[1]-1e-7
            and actual[2] <= saved[2]+1e-7 and actual[3] <= saved[3]+1e-7)


def current_paging_cache(path, *, analysis=None):
    try:
        record=json.loads(Path(path).read_text(encoding='utf-8'))
        return (record.get('format')==FORMAT and record.get('paging_revision')==PAGING_REVISION
                and (analysis is None or _contains_bounds(record.get('bounds', ()), bounds_for(analysis))))
    except (OSError,ValueError,TypeError,AttributeError):
        return False

def _nearby_tiles(folder, partial, bounds):
    """Index only verified rectangular leaves, never a basin's bounding box."""
    a,b,c,d=bounds
    indexes=[]
    for path in folder.glob('.SIOSE_AR_WFS_*_tiles/coverage.json'):
        try:
            indexes.append((path.stat().st_mtime_ns,path))
        except OSError:
            continue
    # Prefer recent refreshes; bound index reads on long-lived installations.
    for _,index in sorted(indexes,reverse=True)[:64]:
        if index.parent==partial:
            continue
        try:
            record=json.loads(index.read_text(encoding='utf-8'))
            if (record.get('paging_revision')!=PAGING_REVISION or record.get('source')!=URL
                    or record.get('format')!=FORMAT or record.get('year')!=2017):
                continue
            for tile in record['tiles']:
                i,j,k,l=tile
                if i<c and j<d and k>a and l>b:
                    yield tuple(tile),index.parent
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            continue


def _contained_tile(tile, nearby, cancelled):
    a,b,c,d=tile
    for outer,folder in nearby:
        i,j,k,l=outer
        if not (i<=a and j<=b and k>=c and l>=d):
            continue
        _check(cancelled)
        token=hashlib.sha256(repr(outer).encode()).hexdigest()[:24]
        try:
            saved=json.loads((folder/(token+'.json')).read_text(encoding='utf-8'))
            if (saved.get('format')!=FORMAT or saved.get('paging_revision')!=PAGING_REVISION
                    or tuple(saved['bounds'])!=outer or not isinstance(saved['features'],dict)):
                continue
            # A larger leaf can include distant polygons. Do not copy their
            # classes into the smaller request's evidence or change geometry.
            result={}
            for pid,item in saved['features'].items():
                _check(cancelled)
                geom=ogr.CreateGeometryFromWkb(bytes.fromhex(item['wkb']))
                x0,x1,y0,y1=geom.GetEnvelope()
                if x0<=c and x1>=a and y0<=d and y1>=b:
                    result[pid]=item
            if result:
                return result
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            continue
    return None


def fetch(analysis,folder,cancelled=lambda:False,progress=lambda value:None,*,force_refresh=False):
    bounds=bounds_for(analysis)
    # A rectangle may include many irrelevant polygons (or a failing WFS
    # page). Use the actual requested geometry with a conservative ~0.1 m
    # margin. Keep the rectangular page cache so interrupted older downloads
    # remain resumable, but distinguish final shape-limited snapshots.
    shape=_request_geometry(analysis) if analysis is not None else None
    mask_id=hashlib.sha256(bytes(shape.ExportToWkb())).hexdigest()[:24] if shape is not None else None
    if shape is not None:
        margin=shape.Buffer(1e-6,8)
        if margin is not None and not margin.IsEmpty() and margin.IsValid():
            shape=margin
        else:
            shape=None
            mask_id=None
    # Tile bounding boxes (about 4–5 km) to bound the number of polygons per call.
    key=hashlib.sha256(repr(bounds).encode()).hexdigest()[:24]+f'_p{PAGING_REVISION}'
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True)
    # A fresh consultation must bypass both the final cache and tile checkpoints.
    # Keep prior snapshots intact for saved projects and approved equivalences.
    if force_refresh:
        key += '_refresh_' + uuid4().hex[:12]
    rectangular=folder/f'SIOSE_AR_WFS_{key}.json'
    target=folder/f'SIOSE_AR_WFS_{key}_mask_{mask_id}.json' if mask_id else rectangular
    for candidate in dict.fromkeys((rectangular,target)):
        if candidate.is_file():
            try:
                data=json.loads(candidate.read_text(encoding='utf-8'))
                expected_mask=mask_id if candidate!=rectangular else None
                if (data.get('format')==FORMAT and data.get('paging_revision')==PAGING_REVISION
                        and tuple(data.get('bounds',()))==bounds and data.get('features')
                        and data.get('query_mask')==expected_mask):
                    return upgrade_cached(candidate,analysis,cancelled)
            except (ValueError,OSError,TypeError,AttributeError): pass
    lat0,lon0,lat1,lon1=bounds
    rows=max(1,math.ceil((lat1-lat0)/.045)); cols=max(1,math.ceil((lon1-lon0)/.055))
    if rows*cols>256: raise ValueError('Cuenca demasiado extensa para consulta SIOSE AR WFS; utilice GeoPackage.')
    deadline=time.monotonic()+WFS_TIMEOUT_SECONDS; features={}; requests=0; total_bytes=0
    partial=folder/f'.SIOSE_AR_WFS_{key}_tiles'
    partial.mkdir(exist_ok=True)
    nearby=[] if force_refresh else list(_nearby_tiles(folder,partial,bounds))
    budget=Lock()
    # Optional thread-safe counters. Qt progress still runs on the coordinator.
    report_page=getattr(progress,'page_read',None)
    class TemporaryFailure(RuntimeError): pass
    class DownloadBudget(RuntimeError): pass
    def page(tile,start,count):
        nonlocal requests,total_bytes
        query={'SERVICE':'WFS','VERSION':'2.0.0','REQUEST':'GetFeature','TYPENAMES':'lcv:LandCoverUnit','BBOX':','.join(map(str,tile))+',urn:ogc:def:crs:EPSG::4258','COUNT':count,'STARTINDEX':start}
        retry_after=0
        single_attempts=0
        for attempt in range(MAX_PAGE_ATTEMPTS):
            _check(cancelled)
            query['COUNT']=count
            with budget:
                remaining=deadline-time.monotonic()
                if remaining<=0 or requests>=MAX_WFS_REQUESTS:
                    raise DownloadBudget('Límite de tiempo o peticiones WFS agotado.')
                requests+=1
            if count == 1:
                single_attempts += 1
            try:
                with urlopen(Request(URL+'?'+urlencode(query),headers={'User-Agent':'HidroCAUMAX QGIS','Accept':'application/gml+xml'}),timeout=min(35,remaining)) as response:
                    body=bytearray()
                    while True:
                        _check(cancelled)
                        chunk=response.read(128*1024)
                        if not chunk: break
                        body.extend(chunk)
                        with budget: total_bytes+=len(chunk)
                        if total_bytes>384*1024**2 or time.monotonic()>deadline:
                            raise DownloadBudget('Límite de descarga WFS agotado.')
                        if len(body)>64*1024**2: raise TemporaryFailure('Página WFS demasiado grande.')
                # Proxies can return truncated XML or OWS exceptions even
                # with HTTP 200: parse_page rejects these before checkpointing.
                return (*parse_page(bytes(body),cancelled,include_next=True),count)
            except HTTPError as exc:
                size_rejected=exc.code in (400,413,422) and count>1
                if not size_rejected and exc.code not in (408,429,500,502,503,504): raise
                failure=f'HTTP {exc.code}: {exc.reason}'
                try:
                    retry_after=max(0,int(exc.headers.get('Retry-After','0')))
                except (ValueError,TypeError,AttributeError):
                    retry_after=0
                exc.close()
            except (URLError,TimeoutError,IncompleteRead,RemoteDisconnected,TemporaryFailure,TemporaryWfsResponse) as exc:
                failure=str(exc)
            if attempt + 1 >= MAX_PAGE_ATTEMPTS or single_attempts >= 2:
                break
            # COUNT=5 itself can exceed the backend's limit. Try down to a
            # single complete feature at the exact same offset, not a skip.
            # A large probe must leave enough attempts to fall back through
            # 50, 25, 12, 6, 3 and 1 while retaining the original retry budget.
            count=min(PAGE_SIZE,max(1,count//2))
            until=min(deadline,time.monotonic()+max(min(4,2**attempt),retry_after))
            while time.monotonic()<until:
                _check(cancelled); time.sleep(.2)
        raise TemporaryFailure(f'{failure}; tesela {tile}, STARTINDEX={start}, {attempt+1} intentos; COUNT={count}')
    completed=0.0
    completed_leaves=0
    failures=[]
    ready, deferred=deque(), deque()
    def merge(data):
        for pid,entry in data.items():
            if features.setdefault(pid,entry)!=entry: raise RuntimeError('Polígonos WFS contradictorios entre teselas.')
    def tile_fetch(tile,depth,weight,*,retry_known=False):
        _check(cancelled)
        token=hashlib.sha256(repr(tile).encode()).hexdigest()[:24]
        checkpoint=partial/(token+'.json')
        pages=partial/(token+'_pages')
        data=None
        subdivided=False
        had_failure=False
        if checkpoint.is_file():
            try:
                saved=json.loads(checkpoint.read_text(encoding='utf-8'))
                if (saved.get('format')==FORMAT and saved.get('paging_revision')==PAGING_REVISION
                        and tuple(saved.get('bounds',()))==tile):
                    if isinstance(saved.get('features'),dict):
                        data=saved['features']
                    elif saved.get('subdivided') is True:
                        subdivided=True
                    elif saved.get('deferred') is True:
                        had_failure=True
            except (ValueError,OSError,TypeError): pass
        if subdivided and depth<MAX_TILE_DEPTH:
            # Resume the same child partition instead of repeating a known
            # failed parent and losing time before reaching finished children.
            return 'split',None
        if data is None and had_failure and not retry_known:
            # Query unknown/healthy leaves before a previously blocked leaf.
            # Otherwise repeated 503s at the first leaf starve the rest of
            # the basin on every press of Reintentar P₀.
            return 'defer',None
        def remember_failure(exc):
            _save_cache(checkpoint,{'format':FORMAT,'paging_revision':PAGING_REVISION,
                'bounds':tile,'deferred':True,'error':str(exc)[:700]},cancelled)
        reused=data is not None
        if data is None and nearby and not pages.exists() and not had_failure:
            data=_contained_tile(tile,nearby,cancelled)
            if data is not None:
                reused=True
                _save_cache(checkpoint,{'format':FORMAT,'paging_revision':PAGING_REVISION,
                    'bounds':tile,'features':data},cancelled)
        if data is None:
            preferred_count=PAGE_SIZE
            ceiling=MAX_PAGE_SIZE
            streak=0
            grow_after=3
            probing=False
            def adjust(count, returned, next_start, *, cached=False):
                # Replay the same policy for checkpoints. Increase COUNT only
                # on the following request, never recompute the next offset.
                nonlocal preferred_count, ceiling, streak, grow_after, probing
                if report_page:
                    report_page(returned,cached=cached)
                if count<preferred_count or (returned<count and next_start is not None):
                    # Obey smaller pages (including a silent server cap) and
                    # avoid repeated large probes against a struggling tile.
                    ceiling=PAGE_SIZE
                if probing and count < preferred_count:
                    grow_after=min(24, grow_after*2)
                probing=False
                if count!=preferred_count:
                    streak=0
                preferred_count=min(ceiling,count)
                if PAGE_SIZE<=count<ceiling and returned==count and next_start is not None:
                    preferred_count=min(ceiling,count*2)
                if 0 < returned == count < PAGE_SIZE and next_start is not None:
                    streak+=1
                    if streak>=grow_after:
                        preferred_count=min(PAGE_SIZE, count*2)
                        probing=True
                        streak=0
                else:
                    streak=0
            pages.mkdir(exist_ok=True)
            def read(start):
                _check(cancelled)
                page_file=pages/(str(start)+'.json')
                if page_file.is_file():
                    try:
                        saved=json.loads(page_file.read_text(encoding='utf-8'))
                        batch=saved.get('features')
                        matched=saved.get('matched')
                        next_start=saved.get('next')
                        count=saved.get('count')
                        if (saved.get('format')==FORMAT and saved.get('paging_revision')==PAGING_REVISION
                                and tuple(saved.get('bounds',()))==tile and saved.get('start')==start
                                and isinstance(batch,dict) and type(count) is int and 1<=count<=MAX_PAGE_SIZE
                                and (matched is None or type(matched) is int and matched>=0)
                                and (next_start is None or type(next_start) is int and next_start==start+len(batch))):
                            adjust(count, len(batch), next_start, cached=True)
                            return batch,matched,next_start
                    except (ValueError,OSError,TypeError,AttributeError): pass
                batch,matched,next_start,count=page(tile,start,preferred_count)
                # Atomic checkpoints contain only fully parsed pages.
                # _collect_pages still verifies continuity and duplicate IDs.
                _save_cache(page_file,{'format':FORMAT,'paging_revision':PAGING_REVISION,
                    'bounds':tile,'start':start,'features':batch,'matched':matched,
                    'next':next_start,'count':count},cancelled)
                adjust(count, len(batch), next_start)
                return batch,matched,next_start
            try:
                data=_collect_pages(read,cancelled)
            except DownloadBudget as exc:
                remember_failure(exc)
                raise
            except (TemporaryFailure,PaginationError) as exc:
                if depth>=MAX_TILE_DEPTH:
                    remember_failure(exc)
                    return 'failure',str(exc)
                if time.monotonic()>=deadline:
                    remember_failure(exc)
                    raise DownloadBudget(str(exc)) from exc
                _save_cache(checkpoint,{'format':FORMAT,'paging_revision':PAGING_REVISION,
                    'bounds':tile,'subdivided':True,'error':str(exc)[:700]},cancelled)
                return 'split',None
            _save_cache(checkpoint,{'format':FORMAT,'paging_revision':PAGING_REVISION,'bounds':tile,'features':data},cancelled)
            # Once the complete leaf is committed, remove only its redundant
            # per-page checkpoints. Never remove other tiles or final snapshots.
            for saved_page in pages.glob('*.json'):
                saved_page.unlink(missing_ok=True)
            try: pages.rmdir()
            except OSError: pass
        return ('cached' if reused else 'downloaded'),data
    progress(0)
    for y in range(rows):
        for x in range(cols):
            tile=(lat0+(lat1-lat0)*y/rows,lon0+(lon1-lon0)*x/cols,lat0+(lat1-lat0)*(y+1)/rows,lon0+(lon1-lon0)*(x+1)/cols)
            ready.append((tile,0,1))
    exhausted=None
    # Breadth-first: intact neighbours are queried before spending the
    # request budget recursively on one problematic part of the basin.
    # On restart, known failed leaves are postponed until unknown leaves
    # and cached checkpoints have been processed.
    verified=[]
    cached=0
    report=getattr(progress,'details',None)
    if report:
        report('tiles',0,0,0)
    # Only the coordinator touches the OGR mask, work queues, merged
    # polygons and Qt progress. Page offsets within a tile stay serial.
    with ThreadPoolExecutor(max_workers=TILE_WORKERS) as pool:
        while ready or deferred:
            _check(cancelled)
            retry_known=not ready
            queue=deferred if retry_known else ready
            batch=[]
            for _ in range(min(len(queue),TILE_WORKERS,max(1,MAX_WFS_REQUESTS-requests))):
                tile,depth,weight=queue.popleft()
                if not _tile_intersects(shape,tile):
                    completed+=weight
                    continue
                batch.append((tile,depth,weight,pool.submit(tile_fetch,tile,depth,weight,retry_known=retry_known)))
            for tile,depth,weight,future in batch:
                try:
                    state,data=future.result()
                except DownloadBudget as exc:
                    exhausted=str(exc)
                    continue
                if state=='split':
                    a,b,c,d=tile; m=(a+c)/2; n=(b+d)/2
                    for child in ((a,b,m,n),(a,n,m,d),(m,b,c,n),(m,n,c,d)):
                        ready.append((child,depth+1,weight/4))
                elif state=='defer':
                    deferred.append((tile,depth,weight))
                elif state=='failure':
                    failures.append((tile,data))
                else:
                    merge(data)
                    completed+=weight
                    completed_leaves+=1
                    verified.append(tile)
                    cached+=int(state=='cached')
                    if report:
                        report('tiles',len(features),completed_leaves,cached)
                    progress(min(90,90*completed/(rows*cols)))
            if exhausted:
                break
    if failures or exhausted:
        details=failures[0][1] if failures else exhausted
        extra=f' · {exhausted}' if exhausted and failures else ''
        pending=len(ready)+len(deferred)+len(failures)+int(exhausted is not None)
        raise RuntimeError(f'WFS SIOSE AR no disponible: {details}{extra}. '
            f'{completed_leaves} teselas completas verificadas; {pending} pendientes o por subdividir. '
            'Se conservan las páginas y teselas completas; pulse Reintentar P₀.')
    if not features: raise ValueError('El WFS no contiene cubiertas en la cuenca.')
    record={'format':FORMAT,'paging_revision':PAGING_REVISION,'source':URL,'year':2017,'bounds':bounds,'features':features}
    if mask_id is not None:record['query_mask']=mask_id
    if report:
        report('auxiliary',len(features),completed_leaves,cached)
    progress(91)
    record=_enrich(analysis,record,cancelled,deadline)
    result=_save_cache(target,record,cancelled)
    try:
        _save_cache(partial/'coverage.json',dict(format=FORMAT,paging_revision=PAGING_REVISION,
                    source=URL,year=2017,tiles=verified),cancelled)
    except OSError:
        pass  # The geographic index is optional.
    progress(100)
    return result


def _enrich(analysis,record,cancelled,deadline):
    features=record['features']
    from . import siose_wfs_auxiliary as ancillary
    from . import siose_wfs_attributes as attributes
    codes={c for entry in features.values() for c,_ in entry['parts']}
    ambiguous=any(profile_status(tagged(c))=='provisional' for c in codes)
    def query(key,fn,limit):
        _check(cancelled)
        remaining=deadline-time.monotonic()
        if remaining<=3:
            return {'status':'not_requested'}
        try:
            return fn(analysis,cancelled,timeout=min(limit,remaining))
        except InterruptedError:
            raise
        except (OSError,ValueError,RuntimeError,KeyError,TypeError):
            _check(cancelled)
            if key=='auxiliary_clc2018':
                return {'status':'unavailable','source':ancillary.SOURCE,'url':ancillary.URL}
            return {'status':'unavailable'}
    sources=[('auxiliary_clc2018',ambiguous,ancillary.fetch,25),
             ('auxiliary_sigpac',codes & attributes.AGRICULTURAL,attributes.fetch_sigpac,22),
             ('auxiliary_mfe',codes & attributes.FOREST,attributes.fetch_mfe,22)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs={key:pool.submit(query,key,fn,limit) for key,needed,fn,limit in sources if needed}
        observations={key:jobs[key].result() if key in jobs else {'status':'not_requested'}
                      for key,*_ in sources}
    return dict(record,auxiliary_revision=1,auxiliary_timestamp=time.time(),**observations)

def _save_cache(target,record,cancelled):
    temp=target.with_name(uuid4().hex[:16]+'.tmp')
    try:
        temp.write_text(json.dumps(record,ensure_ascii=False),encoding='utf-8')
        _check(cancelled);temp.replace(target)
    finally:temp.unlink(missing_ok=True)
    return target


def upgrade_cached(path,analysis,cancelled=lambda:False):
    # Used only on live cache paths, never on a portable archive's copy.
    target=Path(path);record=json.loads(target.read_text(encoding='utf-8'))
    if record.get('format')!=FORMAT or not record.get('features'):
        raise ValueError('Inventario WFS no válido.')
    if record.get('auxiliary_revision')==1:
        # Keep a consistent snapshot during changes of MDT, but allow a
        # failed source to be retried on a later live-cache session.
        failed=any((record.get(k) or {}).get('status')=='unavailable'
                   for k in ('auxiliary_clc2018','auxiliary_sigpac','auxiliary_mfe'))
        if not failed or time.time()-float(record.get('auxiliary_timestamp',0))<3600:return target
    record=_enrich(analysis,record,cancelled,time.monotonic()+70)
    return _save_cache(target,record,cancelled)



def inventory(record,analysis,cancelled):
    basin,ref,area=_basin(analysis)
    actual=bounds_for(analysis); saved=record['bounds']
    if not _contains_bounds(saved,actual):
        raise ValueError('El recorte WFS guardado no cubre esta extensión.')
    transform=osr.CoordinateTransformation(_reference(),ref)
    shapes={};values={};areas=defaultdict(float)
    geometries=[]
    for pid,item in record['features'].items():
        _check(cancelled)
        geom=ogr.CreateGeometryFromWkb(bytes.fromhex(item['wkb']));geom.Transform(transform)
        part=geom.Intersection(basin)
        if part is None: raise ValueError('Intersección WFS no válida.')
        if part.IsEmpty() or part.GetDimension()!=2 or part.GetArea()<=0: continue
        size=part.GetArea();parts=[((tagged(code),()),float(f)) for code,f in item['parts']]
        if any(not 0<f<=1 for _,f in parts) or not math.isclose(sum(f for _,f in parts),1,abs_tol=1e-6):
            raise ValueError('Fracciones WFS no válidas.')
        part=_polygons(part)
        geometries.append((part.GetEnvelope(),pid,part,size))
        values[pid]=parts
    if not geometries: raise ValueError('El WFS no cubre la cuenca.')
    # Compare original footprints even after a cut, including triple overlaps.
    # No priority by page order, area, class or assumed land use.
    remaining={pid:g for _,pid,g,_ in geometries}
    def signature(pid):
        return sorted(values[pid]),record['features'][pid].get('observation_date')
    active=[]
    for bounds,pid,part,size in sorted(geometries,key=lambda x:(x[0][0],x[1])):
        _check(cancelled)
        xmin,xmax,ymin,ymax=bounds
        active=[item for item in active if item[0][1]>xmin]
        for other_bounds,other_id,other,other_size in active:
            if other_bounds[2]>=ymax or other_bounds[3]<=ymin:
                continue
            overlap=other.Intersection(part)
            if overlap is None:
                raise ValueError('Error al comprobar solapes WFS SIOSE AR.')
            if overlap.GetDimension()!=2 or overlap.GetArea()<=0:
                continue
            remaining[pid]=_polygons(remaining[pid].Difference(other))
            if signature(pid)!=signature(other_id):
                remaining[other_id]=_polygons(remaining[other_id].Difference(part))
        active.append((bounds,pid,part,size))
    for pid in sorted(remaining):
        part=remaining[pid]
        size=part.GetArea()
        if size<=0:
            del values[pid]
            continue
        shapes[pid]=(bytes(part.ExportToWkb()),size)
        for k,f in values[pid]: areas[k]+=size*f
    if not shapes:
        raise ValueError('Solape WFS con observaciones incompatibles en toda la superficie disponible.')
    if sum(areas.values())>area*1.001:
        raise ValueError('Superficie WFS incoherente tras resolver solapes.')
    return shapes,values,areas,area


