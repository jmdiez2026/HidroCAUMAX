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

NAMES = {"101":"Edificación","102":"Zona verde artificial y arbolado urbano","104":"Zonas pavimentadas o selladas","105":"Piscina","106":"Balsas y estanques","111":"Otras construcciones","112":"Construcción deportiva","121":"Suelo no edificado","122":"Zona abierta","132":"Zonas de extracción","133":"Zonas de vertido","140":"Red de transporte terrestre sin catalogar","141":"Autopistas y autovías","142":"Carreteras","143":"Vías urbanas","144":"Caminos y sendas","145":"Vías de ferrocarril","200":"Cultivos","210":"Cultivos herbáceos","222":"Frutales cítricos","223":"Frutales no cítricos","224":"Frutos secos","231":"Viñedo","232":"Olivar","241":"Otros cultivos permanentes","251":"Viñedo-olivar","252":"Viñedo-frutal","253":"Frutos secos y viñedo","254":"Asociación cítricos-viñedo","255":"Frutos secos y olivar","256":"Olivar-frutal","257":"Asociación olivar-cítricos","258":"Asociación cítricos-frutales","259":"Asociación cítricos-frutales de cáscara","260":"Asociación frutales-frutales de cáscara","280":"Huerta","290":"Prados","300":"Pastizal","301":"Pastizal-matorral","302":"Pasto arbolado","310":"Arbolado","312":"Frondosas caducifolias","313":"Frondosas perennifolias","316":"Coníferas","320":"Matorral","330":"Terrenos con escasa o nula vegetación","331":"Playas, dunas y arenales","335":"Glaciares y nieves permanentes","351":"Acantilados marinos","354":"Coladas lávicas","400":"Coberturas húmedas","412":"Turberas","421":"Marismas","423":"Salinas","500":"Coberturas de agua","511":"Cursos de agua","513":"Lagos y lagunas","514":"Embalses","515":"Canales","522":"Estuarios","523":"Mares y océanos","999":"Desconocido"}
DIRECT = {132:'13100', 133:'13200', 141:'12210',
          335:'33500', 412:'41200', 421:'42100',
          515:'51120', 522:'52200', 523:'52300'}
# Candidate families only. Parcel use is context, never a replacement for cover.
SUGGEST = {
    101: '11100 11210 11220 12110 12120',
    102: '14100 14210',  # El manual incluye césped de campos de golf.
    104: '12200 12100 11200',
    # 105 is the pool itself. Only analogues for verified open water,
    # never an automatic assignment to the surrounding sports/urban site.
    105: '51220 51210',
    106: '51220 51210',
    111: '12100 12120',
    112: '14220 14200',
    121: '11200',  # SNE: unsealed urban land, not necessarily construction.
    122: '',  # ZAB: no identified cover, sometimes a cross-source discrepancy.
    140: '12200',
    142: '12200',
    143: '12200',  # An urban road component is not an entire urban fabric.
    144: '12200',  # Conditional network analogue, not a naturally sparsely vegetated area.
    145: '12200 12220',  # Lineal no equivale a estación o complejo ferroviario.
    200: '21100 21200 24100',
    210: '21100 21210',
    222: '22221 22210',
    223: '22210 22222 22223 22220 31100',
    224: '22210 22223 31100',
    231: '22100',
    232: '22300',
    241: '22200 22210 22223 21100 21210',
    280: '21210 24120 24223',
    290: '23100 24330',  # prado arbolado is an explicit subtype, not inferred
    300: '32100 32110 32111 32112 32121 32122 23100 33300',
    301: '32100 32311 32312 32400 32200 32210 32220 32300 32320 33300',
    302: '23100 24410 24400 24420 32400 31100 31200 31300',
    310: '31100 31130 31150 31200 31300 32400',
    312: '31120 31140 31150 31130 32410 32400',
    313: '31110 31140 31160 31130 32410 32400',
    316: '31200 31210 31220 32420 32400',
    320: '32200 32210 32220 32300 32311 32312 32320 32400 33300',
    330: '33120 33200 33220 33300 33310 33320 33330',
    331: '33110',
    351: '33200 33210',
    354: '33230',
    423: '42200 13100',  # IGN includes both salt pans and salt mines.
    400: '41100 41200 32400',
    500: '51100 51210 51220 52100 52200 52300',
    511: '51110',
    513: '51210 52100',
    514: '51220',
}
RULES = {rule.key:rule for code, _, _ in snczi_rows() for rule in options_for(code)}
# IGN manual v3.9 pp. 14–16: each association identifies two crops,
# not their relative occupations, layout or irrigation. Never split 50/50.
ASSOCIATED_CROPS = {
    251:(231,232), 252:(231,223), 253:(224,231), 254:(222,231),
    255:(224,232), 256:(232,223), 257:(232,222), 258:(222,223),
    259:(222,224), 260:(223,224),
}

USES = {
    1110:'',1120:'12100',1200:'',1300:'13100',1310:'13100',1320:'13100',1330:'13100',
    1410:'',1420:'',1500:'',1600:'',3133:'14220',
    3421:'14220',3422:'14220',3431:'14210',3432:'14220',3441:'14100',
    3442:'14220',3450:'14200',4111:'12200',4112:'12200',4113:'12200',
    4121:'12200',4122:'12220',4130:'12400',4140:'12300',4150:'12200',
    4200:'12100',4331:'13200',5000:'11100 11210 11220',6100:'13300',
    6200:'',6310:'',6320:'',6600:''}
for _id in (2000,2110,2120,2130,2140,2150,2160,2170,2180,2190,2210,2220,2230,
            2310,2320,2330,2340,2350,2400,2410,2420,2430,2500):
    USES[_id] = '12110'
for _id in (3110,3120,3131,3132,3140,3210,3220,3230,3240,3250,3310,3311,
            3320,3330,3340,3350,3351,3410,3500,4310,4321,4322,4332,4340):
    USES[_id] = '12120'


# Estructura de la base de datos SIOSE AR v3.3, anexos I y IV.
# https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar
# Renewable-energy parcel uses identify the activity, not the physical
# ground cover. Only offer the functional industrial analogue for structures.
ENERGY_USE_CODES = frozenset((2400,2410,2420,2430,2441,2442,2443,2444))
USES.update(dict.fromkeys((2441,2442,2443,2444), ''))
ENERGY_GUIDANCE = ('111 OCT incluye paneles solares, molinos, pozos, torres y presas, no una medida de sellado. '
    '2400–2444 identifica actividad energética de parcela; 2442 es solar y 2443 excluye la lámina de agua. '
    '12110 (producción), 12100/12120 (recinto funcional) solo como analogías justificadas. '
    'Distinguir proyección de panel, suelo inferior, pavimento, vegetación, compactación y drenaje; '
    'HRL IMD incluye parques solares y no demuestra impermeabilización efectiva del suelo. '
    'No trasladar el uso energético a cubiertas separadas ni crear fracciones. Justificar actividad, cubierta, geometría, fecha y fuente.')
ATTRS = {26:'abandonado (artificial)',27:'nave',28:'en construcción',29:'ruinas',31:'secano',32:'regadío',
         36:'forzado',37:'barbecho',38:'abandono',40:'plantación',41:'ribera',
         42:'dehesa',43:'desarbolado natural',44:'cortafuegos',45:'corta',
         46:'sobre agua',47:'zona quemada',51:'permanente',52:'estacional',53:'esporádico'}
CROPS = {1:'cereales sin arroz',2:'arroz',3:'leguminosas',4:'hortalizas, raíces y tubérculos',
         5:'tubérculos',6:'oleaginosas',7:'algodón',9:'forraje',10:'viñedo',11:'cítricos',
         12:'frutales no cítricos',13:'frutos secos',14:'pratenses y cespitosas',
         15:'olivar',16:'viña y olivar',17:'barbecho',19:'rotación forestal corta',
         20:'forestal maderable',21:'otras superficies forestales',22:'abandono',
         24:'multifunción',25:'no agrícola o forestal',31:'industrial herbáceo',
         32:'industrial permanente',33:'aromáticas herbáceas',34:'aromáticas leñosas'}
PERMANENT = {10:231,11:222,12:223,13:224,15:232,16:251}
HERBACEOUS = {1,2,3,4,5,6,7,9,31,33}
SPECIAL_CROPS = frozenset((31,32,33,34))
SPECIAL_CROP_GUIDANCE = ('CPROD_GRUPO 31/32/33/34 identifica una familia de productos, no la especie ni el laboreo. '
    'Industrial/aromática herbácea: 21100 (analogía cereal/hortaliza) o 21210 según régimen. '
    'Permanentes y aromáticas leñosas: CLC 211 incluye lavanda y arbustos bajos cultivados; 222 incluye '
    'industriales permanentes como lúpulo o mimbre. Justificar especie, estructura, suelo entre filas, riego, '
    'laboreo, geometría, fecha y fuente. No inferir vivero, bosque, matorral natural, ni instalación industrial.')


FOREST_CROPS = frozenset((19,20,21))
FOREST_COVERS = frozenset((310,312,313,316))
FOREST_GUIDANCE = ('DA19–21 declara destino forestal, no especie, altura, FCC, edad ni fase de turno. '
    '40 indica origen de plantación, 41 ribera; 43/45 desarbolado temporal y 44 cortafuegos. '
    '31130 solo para otras frondosas de plantación con estructura acreditada; 31x consolidado o 324x/claras '
    'según cubierta actual. La corta no implica 33300 ni incendio. Verificar sotobosque, restos, '
    'fecha y geometría. No inferir cultivo frutal, regadío o fracciones por el producto.')


def forest_review(key):
    return key[0] < 10000 and (key[0] in FOREST_COVERS or crop_group(key) in FOREST_CROPS
                               or bool(set(key[1]) & {40,41,43,44,45}))


def _forest_transition(cov):
    # 324x represents a transition, not necessarily a bare forest clearing.
    specific = {312:['32410'],313:['32410'],316:['32420']}.get(cov,['32410','32420','32430'])
    return ['32400'] + specific


VEGETATION_GUIDANCE = {
    300: 'Pastizal nativo: puede ser natural o asistido. Distinguir gestión, piso y bioclima. 33300 solo con cubierta vegetal total escasa sobre suelo naturalmente desnudo.',
    301: 'Pastizal-matorral: mezcla con arbustos, incluido erial. 32100 si domina herbazal; 322/323 si formación arbustiva acreditada; 32400 solo transición forestal; 33300 si vegetación total escasa, no solo matorral abierto.',
    320: 'Matorral nativo: distinguir mesófilo, esclerófilo, macaronésico y transición forestal. 33300 exige cubierta vegetal total escasa; no inferirla de la densidad arbustiva.',
}


VINE_OLIVE_GUIDANCE = {
    231: 'Viñedo nativo: 22100/22110/22120 comparten P₀; 31/32 identifica el régimen, no el manejo de calles. Con 38 o DA22, confirmar alineación conservada o cubierta actual antes de asignar fila.',
    232: 'Olivar nativo: 22300/22310/22320 comparten P₀; 31/32 indica régimen, no cubierta de calles. Con 38 o DA22, verificar matorral esclerófilo (323) o mesófilo norte ibérico (322); no convertir en labor abandonada.',
}

FRUIT_GUIDANCE = {
    222: 'Cítricos: 22221 si cumple el perfil histórico; 22210 si secano acreditado. Tras abandono 38/DA22, comprobar si conserva estructura o ha cambiado la cubierta.',
    223: 'Frutales no cítricos: incluye frutos secos y algarrobo. 22220 si regadío acreditado sin subtipo; 22222/22223 requieren especie. 31100 solo si algarrobo y estructura forestal espesa acreditados. Tras abandono, justificar la cubierta actual, no una labor herbácea.',
    224: 'Frutos secos: 22210/22223 según régimen. El algarrobo se incluye aquí en SIOSE AR, pero CLC europeo lo remite a 311; 31100 solo si la especie, estructura forestal espesa, fecha y geometría sustentan el perfil histórico.',
    241: 'Otros cultivos permanentes: no equivale por número a CLC 24100 (asociación anual/permanente). Justificar el cultivo real, régimen o cubierta actual si abandonado.',
}


PERMANENT_CROP_GUIDANCE = ('DA10/11/12/13/15/16 declara el producto del año de referencia, no verifica '
    'por sí solo la cubierta 200, su estructura ni régimen. En 222 sin 31/32, distinguir secano y regadío. '
    '223 incluye frutos secos y algarrobo; 224 también incluye algarrobo. 22220 identifica frutal regado '
    'sin subtipo, 22222/22223 requieren especie; 31100 exige comprobar especie y estructura de frondosa '
    'espesa. 37 en leñosas requiere resolver el estado antes de proponer labor. Justificar cubierta, '
    'régimen, especie cuando proceda, geometría, fecha y fuente. Las filas 221/223 conservan el mismo P₀ '
    'entre regímenes, sin afirmar igualdad física de manejo.')

def permanent_crop_review(key):
    cov, attrs = key[:2]
    crop = crop_group(key)
    return (cov == 200 and crop in PERMANENT
            or cov in (223,224)
            or cov == 222 and not bool(set(attrs) & {31,32})
            or cov in (222,223,224,231,232,241) and 37 in attrs)


ASSOCIATION_GUIDANCE = ('Asociación leñosa indivisible: confirmar disposición y dominancia, régimen y estado. '
                        '24212/24222 solo con mosaico compatible; 24230 con secano y regadío acreditados y laboreo R/N. '
                        '22x si se justifica composición/dominio; no asumir reparto 50/50. Tras abandono, acreditar cubierta actual.')
UNKNOWN_ABANDONMENT_GUIDANCE = ('Cultivo 200 abandonado sin identidad anterior suficiente: no deducir labor ni pasto. '
                                'Identificar la cubierta actual, geometría, fecha y fuente antes de elegir una fila.')
HORTICULTURE_GUIDANCE = ('Huerta 280 nativa: regadío de hortalizas o legumbres, a veces frutales entremezclados. '
                        '21210 si herbácea; 24120 si asociación anual/permanente; 24223 si mosaico de ambos. '
                        'Justifique composición y laboreo; no atribuya al cultivo las edificaciones de la parcela. '
                        'Abandono: acreditar cubierta actual.')
HERBACEOUS_GUIDANCE = ('200/210: 37 o DA17 es barbecho rotacional, no abandono; 38 o DA22 exige comprobar '
    'cubierta actual y sucesión. No inferir vivero, suelo desnudo, rastrojo, cubierta vegetal, laboreo R/N ni regadío '
    'permanente de una declaración. DA2 y barbecho: 21300 solo si se conserva el arrozal en rotación. '
    'Confirmar geometría, fecha, fuente, cultivo, régimen y manejo; las filas son candidatas, no una medición.')

def herbaceous_review(key):
    cov, attrs = key[:2]
    crop = crop_group(key)
    if cov not in (200, 210):
        return False
    flags = set(attrs)
    explicit = cov == 210 or crop in HERBACEOUS | {17} or bool(flags & {37})
    return explicit and (bool(flags & {37,38}) or crop in (17,22)
                         or crop not in (1,4,5) or not (31 in flags and 32 not in flags))


GRASS_COVERS = frozenset((290,300,301,302))
GRASS_GUIDANCE = ('DA14 (pratenses/cespitosas) identifica un grupo de productos, no permanencia, siega, '
    'pastoreo, riego efectivo ni estructura. 200+DA14: 23100 si prado permanente; 21100/21210 como '
    'analogías si cultivo herbáceo en rotación acreditado, con régimen y laboreo. 210 incluye forrajeras '
    'plurianuales en rotación. 290 representa prado permanente de siega/pastoreo; 23100-arbolados y '
    '24330 solo con estructura/mosaico acreditados; 31/32 no cambia ese P₀. 300 puede ser natural o asistido; '
    '301 mezcla matorral y pasto; 302 incluye árboles frutales, no prueba dehesa. 37 en estas cubiertas '
    'requiere resolver la discordancia; 38/DA22 no prueba tierra de labor abandonada. '
    'HRL GRA/HER/GRAME/GRAMD 2017 (10 m) solo contexto de cubierta y siega, no R/N, riego o pastoreo. '
    'Justificar cubierta, manejo, historia, geometría, fecha y fuente; no deducir fracciones.')

def grass_review(key):
    cov, attrs = key[:2]
    crop = crop_group(key)
    return (cov < 10000 and (crop == 14 or
            (cov in GRASS_COVERS and (bool(set(attrs) & {37,38}) or crop in (17,22)))))


PROTECTED_GUIDANCE = ('Cultivo protegido (36 nativo o CODIIGE 220): verificar material, fracción realmente cubierta, '
                      'captación, drenaje y fecha. 21220 SNCZI histórico da 0 mm; no extenderlo a suelo descubierto. '
                      'La 5.2-IC de 2018 pondera la cubierta impermeable y el resto con otros valores. '
                      'No deducir impermeabilización total, ni reparto de superficie sin dato.')
WOODY_GUIDANCE = {**VINE_OLIVE_GUIDANCE, **FRUIT_GUIDANCE,
                  **dict.fromkeys(ASSOCIATED_CROPS, ASSOCIATION_GUIDANCE)}


SALT_GUIDANCE = ('423 nativo · justificar salina de evaporación 42200 o extracción de sal a cielo abierto '
                 '13100. Revisar abandono y cubierta actual. No extrapolar al subsuelo.')


POOL_GUIDANCE = ('Piscina · verificar lámina libre y fecha. 51220 y 51210 son analogías de P₀, '
                 'no identifican el vaso como embalse o lago.')

VESSEL_GUIDANCE = ('106 BET es la construcción de una balsa o estanque, no garantiza agua libre actual. '
    'Justificar estado, fecha, fuente y superficie del vaso; separar taludes, cubierta y suelo seco solo con fracciones originales. '
    '51210/51220 son analogías del agua libre, no del depósito vacío. Con 4321, 12120 solo si se acredita vaso de tratamiento, no por el uso de parcela. '
    '133 es depósito de residuos o estériles, incluso líquidos: 13200, nunca inferir agua limpia por el aspecto. '
    'El perfil 0 mm no representa capacidad libre de almacenamiento ni desagüe.')

def vessel_review(key):
    cov = key[0]
    uses = key[2] if len(key)>2 else ()
    # BET requires review even when no water/state attribute is reported.
    # A true waste deposit has a direct CLC 132 profile; treatment use or
    # uncertain condition requires distinguishing the actual component.
    return cov == 106 or (cov == 133 and (bool(set(uses) & {4321,4322,4331,4332,4340})
                                          or bool(key[1])))

GREEN_GUIDANCE = ('102 nativo incluye jardines particulares, parques, césped de golf y cementerios; no identifica parque CLC 141. '
                  '14210 solo si se verifica campo de golf y unidad funcional, no por césped ni por uso de parcela aislado. '
                  'El verde artificial cartográfico es vegetación gestionada, no necesariamente césped sintético. '
                  'No deducir riego, compactación, drenaje ni fracciones.')

RAIL_GUIDANCE = ('145 nativo · vías de tren y terreno asociado. 12200 para vía lineal; '
                 '12220 solo para complejo ferroviario (estación/cochera). El uso 4121 distingue '
                 'la vía del 4122 de infraestructura; comprobar geometría y fecha.')

ROAD_COVERS = frozenset((140,142,143,144))
ROAD_USES = frozenset((4111,4112,4113,4121,4122,4150))
ROAD_GUIDANCE = ('140/142/143/144 no aseguran firme sellado; 144 incluye caminos y sendas naturales. '
    '12200 (1 mm A–D) es analogía funcional condicionada, no medida de infiltración; no deducir 33300 '
    'por ausencia de asfalto, ni 11200 por una calle. 12220 solo en un complejo ferroviario acreditado. '
    '4111 incluye vías y terrenos asociados; 4112/4113 son estacionamiento/servicio, no firme. '
    'Verificar firme, cubierta, compactación, drenaje, geometría, fecha y fuente. Una línea BTN/IGR '
    'no acredita superficie ni fracción pavimentada.')


def road_review(key):
    cov = key[0]
    uses = key[2] if len(key)>2 else ()
    return cov in ROAD_COVERS or (cov == 104 and bool(set(uses) & ROAD_USES))


OVER_WATER_COVERS = frozenset((300,301,302,310,312,313,316,320))
OVER_WATER_GUIDANCE = ('46 (sobre agua) identifica vegetación natural que cubre parte o todo un curso, '
    'no porcentaje de agua bajo la copa. Distinguir suelo de ribera y cauce; 51110 solo como analogía '
    'hidrológica si se acredita toda la superficie de la firma como cauce. Si es mixta, corregir '
    'geometría/fracciones en origen; no sumar agua dos veces ni inferir reparto. Verificar fecha, '
    'geometría, suelo, cubierta, permanencia y fuente. Un eje hidrográfico no mide superficie.')
TEMPORARY_STREAM_GUIDANCE = ('511 con 52/53: cauce estacional/esporádico. 51110 conserva P₀ histórico '
    'de 0 mm en A–D, no prueba agua permanente ni ausencia de infiltración en el lecho. Verificar '
    'estado y geometría del cauce; no deducir suelo desnudo o un nuevo P₀ de la permanencia. '
    'Las pérdidas de transmisión no se calibran con esta tabla.')


def over_water_review(key):
    return 46 in key[1]


def temporary_stream_review(key):
    return key[0] == 511 and bool(set(key[1]) & {52,53})


def channel_review(key):
    return over_water_review(key) or temporary_stream_review(key)


def crop_group(key):
    return key[3] if len(key)>3 else None


def abandoned_vine_olive(key):
    # Native woody crop type, only when component attributes identify abandonment.
    cov, attrs = key[:2]
    crop = crop_group(key)
    if 38 not in attrs and crop != 22:
        return None
    if cov == 200 and crop in (10,15):
        cov = PERMANENT[crop]
    return cov if cov in VINE_OLIVE_GUIDANCE else None


def woody_association(key):
    cov = key[0]
    if cov == 200 and crop_group(key) == 16:
        cov = 251
    return cov if cov in ASSOCIATED_CROPS else None


def unidentified_abandoned_crop(key):
    cov, attrs = key[:2]
    crop = crop_group(key)
    return (cov == 200 and (38 in attrs or crop == 22)
            and crop not in HERBACEOUS | set(PERMANENT) | {14,17})


def protected_crop(key):
    return 200 <= key[0] <= 280 and 36 in key[1]


def special_crop(key):
    return key[0] < 10000 and crop_group(key) in SPECIAL_CROPS


def _special_crop_codes(key):
    cov, attrs = key[:2]
    crop = crop_group(key)
    flags = set(attrs)
    # Product group is an annual declaration, not observation of current
    # cover. Never infer the successor cover from a former industrial crop.
    if flags & {37,38}:
        return []
    # The source coverage 210 identifies arable herbaceous land; 32 alone
    # does not prove a woody plantation. Generic 200 and 241 can be either
    # low-growing arable crops or verified permanent agricultural planting.
    permanent = crop in (32,34) and cov in (200,241)
    dry = (['22210'] if permanent else []) + ['21100']
    wet = (['22223'] if permanent else []) + ['21210']
    if 36 in flags:
        return ['21220'] + wet
    if 31 in flags:
        return dry
    if 32 in flags:
        return wet
    return (['22200'] if permanent else []) + dry + wet


MULTIFUNCTION_GUIDANCE = ('DA24 multifunción y DA25 no agrícola o forestal son grupos declarativos de producto, '
    'no clases físicas. No identifican cultivo, riego, laboreo, sellado ni fracciones. DA25 con cubierta agrícola '
    'requiere comprobar la discordancia en la fecha de referencia. Con 200 genérico sin identidad no proponer '
    'una fila de cultivo. Justificar cubierta, manejo, geometría, fecha y fuente.')
DEHESA_GUIDANCE = ('1600 es uso de la parcela, 42 atributo histórico de dehesa (retirado en AR 2017). '
    '302 identifica pasto arbolado, no necesariamente dehesa. 24410/24420 solo con aprovechamiento de pastos '
    'o cultivos bajo árboles forestales acreditado en el recinto. 23100-arbolados si prado arbolado sin ese '
    'uso. 31x si bosque consolidado; 32400/claras si estructura transicional acreditada. '
    'No extender el uso 1600 a todas las cubiertas del recinto: mantener porcentajes originales; '
    'verificar cubierta, FCC, composición, manejo, geometría, fecha y fuente.')


def multifunction_review(key):
    return key[0] < 10000 and crop_group(key) in (24,25)


def dehesa_review(key):
    cov, attrs = key[:2]
    uses = key[2] if len(key)>2 else ()
    return cov < 10000 and (cov == 302 or 42 in attrs or (1600 in uses and 200 <= cov <= 320))


# The native parcel-use taxonomy distinguishes extractive activity from
# basic metallurgy / non-metallic manufacture. It is not a land-cover map.
MINING_USE_CODES = frozenset((1300,1310,1320,1330))
MINING_GUIDANCE = ('132 ZEX identifica la superficie de extracción; 1300–1330 son usos de parcela, no superficie activa ni proyección del subsuelo. '
    '13100 para extracción activa o instalaciones de preparación primaria vinculadas, con actividad, cubierta y geometría acreditadas. '
    '133 ZEV puede incluir acopio: 13100 solo para material útil extraído en almacenamiento asociado, 13200 para residuos/estériles. '
    'No inferir acopio útil de uso minero ni de la apariencia. 132+26/29: identificar cobertura vigente; no proponer 13100 por la antigua actividad. '
    'Una fábrica independiente, cubierta restaurada o hueco inundado en desuso exige identificar la cobertura efectiva. '
    'No extender el derecho minero ni un plan de restauración a la superficie realmente explotada o rehabilitada. '
    'Justificar estado, actividad, cubierta, geometría, fecha y fuente; preservar fracciones.')

def mining_review(key):
    cov, attrs = key[:2]
    uses = key[2] if len(key)>2 else ()
    return ((cov == 132 and (bool(attrs) or bool(uses) or crop_group(key) is not None))
            or (cov in (101,104,111,121,133) and bool(set(uses) & MINING_USE_CODES)))

RURAL_USE_CODES = frozenset((1120,1200,1410))
RURAL_ARTIFICIAL = frozenset((101,104,111,121))
RURAL_GUIDANCE = ('1120 infraestructuras agrícolas incluye viviendas, granjas, bodegas y almacenes; '
    '1200 silvicultura incluye bosque, viveros y depósitos; 1410 acuicultura no acredita agua libre. '
    'Son usos de parcela, no porcentaje sellado ni identidad de cada cubierta. 12100-granjas y '
    '12100 industrial/comercial son alternativas condicionadas. Separar agua, suelo y vegetación '
    'solo con geometría o fracción declarada. Identificar actividad, cubierta, estado, drenaje, fecha y fuente.')
OPEN_URBAN_GUIDANCE = ('121 nativo SNE es suelo urbano sin asfaltar/cementar, con o sin vegetación; '
    '11200 solo si el contexto residencial discontinuo y su sellado se acreditan. '
    '13300 exige obra activa, no un solar vacío. 122 nativo ZAB carece de cubierta específica '
    'y puede ser una incoherencia del cruce urbano-rústico: sin propuesta hasta identificar superficie. '
    'No son CODIIGE 121/122 ni terreno naturalmente desnudo 33300. Justificar cubierta, geometría, fecha y fuente.')
ARTIFICIAL_STATE_GUIDANCE = ('26 (abandono artificial), 29 (ruinas) y 28 (en construcción) '
    'son estados, no medidas de sellado. No aplicar 21100-abandonadas ni 33300 por ese atributo. '
    'Si subsisten estructuras y uso reconocible, revisar el perfil funcional; si cambió la cubierta, '
    'identificarla con evidencia de fecha, superficie y fuente. 13300 solo para obra activa.')


NAVE_GUIDANCE = ('27 (nave) describe una tipología, no la actividad. En EDF 101: 12100-granjas, '
    '12110 industrial y 12100 industrial/comercial son alternativas condicionadas, incluso si falta uso. '
    'El uso 1120 incluye granjas, bodegas y viviendas; Catastro currentUse resume el uso dominante de la '
    'parcela, no necesariamente el de esa nave. En otras cubiertas, 27 no cambia la identidad física. '
    'Delimite cubierta, patios, sellado y drenaje; no extender la huella a toda la parcela ni deducir '
    'P₀ de material o pendiente del tejado. Justifique actividad, geometría, fecha y fuente.')


def nave_review(key):
    return key[0] < 200 and 27 in key[1]


def energy_review(key):
    cov = key[0]
    uses = key[2] if len(key)>2 else ()
    # OCT alone does not distinguish an elevated panel, tower or foundation.
    return cov == 111 or (cov in (101,104,121) and bool(set(uses) & ENERGY_USE_CODES))


def rural_review(key):
    cov = key[0]
    uses = key[2] if len(key)>2 else ()
    return cov in RURAL_ARTIFICIAL and bool(set(uses) & RURAL_USE_CODES)


def artificial_state_review(key):
    return key[0] < 200 and bool(set(key[1]) & {26,28,29})


def open_urban_review(key):
    return key[0] in (121,122)


WETLAND_COVERS = frozenset((400,412))
WETLAND_GUIDANCE = ('400 HUM: humedal con vegetación característica de agua dulce o salobre. 41100 si herbáceo; '
    '41200 solo con turba y comunidad acreditadas; 32400-empantanadas solo con estructura leñosa e inundación verificadas. '
    'No inferir marisma mareal, salina o llanura intermareal. 412 HTU identifica turbera, no almacenamiento disponible. '
    'Drenaje, extracción, sucesión vegetal o incendio requieren revisar cubierta y fecha. '
    '51/52/53 son atributos de coberturas de agua, no régimen de HUM/HTU; el uso de parcela no redefine cubierta. '
    'Justificar tipo, sustrato, vegetación, alteración, geometría, fecha y fuente.')

def wetland_review(key):
    return key[0] == 400 or (key[0] == 412 and (
        bool(key[1]) or (len(key)>2 and bool(key[2])) or crop_group(key) is not None))


PORT_AIR_USES = frozenset((4130,4140))
PORT_AIR_COMPONENTS = frozenset((101,102,104,111,112,121,122,290,300,301,302,330))
PORT_AIR_GUIDANCE = ('4130/4140 incluyen servicios aéreos o marítimos/fluviales, no acreditan pista sellada ni recinto portuario (pueden incluir faros). '
    '12300 solo para componente portuario funcional identificado, incluso carga no sellada. '
    '12400 si aeropuerto de pista sellada o estructuras conservadas sin otro uso reconocible; pista no sellada deportiva/agrícola/forestal: 142; militar: 121. '
    'No propagar a las cubiertas verdes, agua, vías o industria independiente. Un límite DEUP o AIP actual no prueba el estado de 2017. '
    'Justificar actividad, cubierta, estado, geometría, fecha y fuente.')

def port_air_review(key):
    return key[0] in PORT_AIR_COMPONENTS and len(key)>2 and bool(set(key[2]) & PORT_AIR_USES)


# IGN v3.9 pp.45-46,62-63: parcel use does not measure continuous
# urban fabric, sealed share of real ground, or drainage connectivity.
URBAN_USE_CODES = frozenset((5000,3110,3120,3131,3132,3140))
COMMERCIAL_USE_CODES = URBAN_USE_CODES - {5000}
URBAN_COMPONENTS = frozenset((101,102,104,111,112,121,122,290,300,301,302,330))
URBAN_PROFILES = frozenset(('11100','11200','11210','11220'))
URBAN_GUIDANCE = ('5000 residencial y 3110/3120/3131/3132/3140 comerciales identifican usos de parcela, no el sellado del recinto. '
    '11100 solo con tejido residencial continuo y >80 % sellado real; 11200 con tejido discontinuo y 30–80 %. '
    '11210/11220 españoles no son las clases de densidad homónimas de Urban Atlas; comparten P₀ con 11200. '
    '12100/12120 solo si se verifica unidad de actividad comercial/equipamiento; alojamiento recreativo exclusivo puede corresponder a 142. '
    'EDF, PAV y copa de árbol no demuestran densidad o conectividad hidráulica del recinto. '
    'No transmitir el perfil a jardín, vía, agua o cultivo separados ni deducir fracciones. '
    'Justificar actividad, cubierta, sellado del suelo, geometría, fecha y fuente.')

def urban_review(key):
    return key[0] in URBAN_COMPONENTS and len(key)>2 and bool(set(key[2]) & URBAN_USE_CODES)


def urban_profile_review(code, rule):
    # A building or pavement by itself cannot identify a settlement profile.
    return code in (101,104,111,121) and rule in URBAN_PROFILES


# Parcel uses from IGN AR 3.3, Annex II / manual 3.9 pp. 46,51–56.
# They do not measure vegetation, ground sealing or hydraulic connectivity.
RECREATION_USES = frozenset((3133,3351,3421,3422,3431,3432,3441,3442,3450))
RECREATION_COMPONENTS = frozenset((101,102,104,111,112,121,122,290,300,301,302,330))
RECREATION_GUIDANCE = ('Justificación de uso recreativo: 3133 camping acondicionado, excluye acampada natural; '
    '3421 parque de atracciones/temático/acuático, 3422 ocio también comercial, 3431 golf, 3432 deporte, '
    '3441 parque urbano, 3442 recreación al aire libre, 3450 incluso plaza o bulevar, 3351 cementerio. '
    '102 ZAU es vegetación gestionada; 112 DEP es construcción deportiva, no material ni drenaje. '
    '14100 verde urbano, 14210 golf y 14220 resto recreativo requieren unidad funcional acreditada; '
    '14200 es genérico y comparte P₀ con golf, no acredita su identidad. '
    'No transmitir actividad de parcela a agua, vía, verde natural, suelo sellado o cultivo separados. '
    'Verificar actividad, cubierta, estado, ubicación urbana, compactación, drenaje, geometría, fecha y fuente.')

def recreation_review(key):
    return key[0] in (102,112) or (key[0] in RECREATION_COMPONENTS and len(key)>2
                                   and bool(set(key[2]) & RECREATION_USES))


# IGN AR v3.9 pp.37–44: these are parcel activities, not cover attributes.
# 2400–2444 are intentionally handled by the separate energy review.
INDUSTRY_USE_CODES = frozenset((2000,2110,2120,2130,2140,2150,2160,2170,2180,2190,
                               2210,2220,2230,2310,2320,2330,2340,2350,2500))
INDUSTRY_COMPONENTS = frozenset((101,104,111,121))
INDUSTRY_GUIDANCE = ('Justificación industrial: 2000 es producción secundaria genérica, 2110–2190 materias primas '
    'transformadas, 2210–2230 productos pesados, 2310–2350 ligeros/alimentos y 2500 otras industrias. '
    '2170 transforma minerales: no demuestra extracción. 2310 elabora alimentos: no demuestra granja/cultivo. '
    '2220 puede ser fábrica de automóviles o astillero: 12300 solo si recinto portuario acreditado. '
    '12110 es perfil funcional industrial; 12100 si unidad industrial/comercial general acreditada. '
    'EDF, PAV, OCT y SNE no miden fracción sellada ni drenaje; SNE es superficie sin asfaltar/cementar. '
    'En abandono/ruinas verificar estructuras y cubierta actual; 13300 solo obra real. '
    'Conservar agua, vías, residuos, extracción, cultivo y vegetación separadas, sin inventar fracciones. '
    'Justificar actividad, cubierta, estado, extensión, geometría, fecha, fuente y drenaje.')

def industry_review(key):
    return key[0] in INDUSTRY_COMPONENTS and len(key)>2 and bool(set(key[2]) & INDUSTRY_USE_CODES)


# Catalog AR v3.3: desalination is 4322 (manual v3.9 p.61 repeats 4321).
# Services/activities are not observations of the covered surface.
UTILITY_USE_CODES = frozenset((4200,4310,4321,4322,4331,4332,4340))
UTILITY_COMPONENTS = frozenset((101,104,111,121,122,133))
UTILITY_GUIDANCE = ('Justificación de logística y servicios: 4200 almacenamiento independiente; 4310 distribución, '
    '4321 depuración/potabilización, 4322 desalación, 4331 vertido, 4332 tratamiento/reciclaje, 4340 otros servicios. '
    '12100/12120 solo unidad funcional compatible; 13200 para residuos o componente integrado en vertedero acreditado, '
    'no para acopio útil ni planta de reciclaje por sí sola. Un vaso biológico de depuración puede corresponder a CLC121; '
    'residuo líquido a CLC132 y agua libre limpia a CLC512. No deducir agua libre, sello, conectividad ni fracciones. '
    'Abandono/ruinas: verificar cubierta actual; 122/999 no identifican cubierta. '
    'Justificar actividad, cubierta, estado, extensión, geometría, fecha, fuente y drenaje.')

def utility_review(key):
    return key[0] in UTILITY_COMPONENTS and len(key)>2 and bool(set(key[2]) & UTILITY_USE_CODES)


# IGN AR v3.3, Annex II: tertiary activities describe parcel use, not
# cover, effective imperviousness or hydraulic connection. CLC121 excludes
# outdoor military training grounds, places of worship and restored sites.
COMMUNITY_USE_CODES = frozenset((3210,3220,3230,3240,3250,3310,3311,3320,3330,3340,3350,3410,3500))
COMMUNITY_COMPONENTS = frozenset((101,104,111,121,122))
COMMUNITY_GUIDANCE = ('Justificación de servicios: 3210–3250 financieros, técnicos y administrativos; '
    '3310 administración/defensa, 3311 penitenciario, 3320 educación, 3330 sanitario/social, '
    '3340 religioso, 3350 otros comunitarios, 3410 cultural y 3500 terciario genérico. '
    '12100/12120 solo unidad funcional compatible; CLC141 para verde urbano y CLC142 para recinto cultural/religioso '
    'acreditado (museo, monasterio, etc.), no golf por defecto. Campo de maniobras militar: cubierta real, '
    'no CLC121 por su uso. No deducir sello, fracción ni drenaje, ni transmitir el uso a componentes separados. '
    '122/999 no identifican cubierta; en abandono o ruinas verificar estructuras y cubierta actual. '
    'Justificar actividad, cubierta, estado, ubicación, geometría, fecha, fuente y drenaje.')

def community_review(key):
    return key[0] in COMMUNITY_COMPONENTS and len(key)>2 and bool(set(key[2]) & COMMUNITY_USE_CODES)


def native_review_required(key):
    # All choices for indivisible associations and unknown abandoned
    # crops need evidence, including on an automatic resolution change.
    return bool(abandoned_woody_crop(key) or woody_association(key)
                or unidentified_abandoned_crop(key) or herbaceous_review(key) or grass_review(key) or permanent_crop_review(key) or protected_crop(key) or special_crop(key) or forest_review(key) or multifunction_review(key) or dehesa_review(key) or nave_review(key) or energy_review(key) or vessel_review(key) or mining_review(key) or rural_review(key) or artificial_state_review(key) or open_urban_review(key) or road_review(key) or channel_review(key) or wetland_review(key) or port_air_review(key) or urban_review(key) or recreation_review(key) or industry_review(key) or utility_review(key) or community_review(key) or key[0] == 280)


def _association_candidates(cov, regime=None, *, abandoned=False):
    # 31/32 constrain the component's stated regime, not the physical
    # groundcover or a measured irrigation fraction. European CLC's
    # dominance/generalisation rules are conditional, not a local split.
    if abandoned:
        rows = []
    else:
        rows = ['24212'] if regime == 31 else ['24222'] if regime == 32 else ['24212','24222','24230']
    for crop in ASSOCIATED_CROPS[cov]:
        if crop in (231,232):
            if abandoned and crop == 232:
                continue  # CLC 223 excludes abandoned olives.
            base = '221' if crop == 231 else '223'
            rows.append(base+('10' if regime == 31 else '20' if regime == 32 else '00'))
        else:
            if regime != 32:
                rows.append('22210')
            if regime != 31:
                rows.extend({222:['22221'],223:['22222','22223'],224:['22223']}[crop])
    # Recent abandonment can retain vineyard/orchard structure, but
    # never assume continuing agriculture or the direction of succession.
    if abandoned:
        rows += ['32100','32200','32210','32300','32311','32312','32400','23100']
    return list(dict.fromkeys(rows))


def abandoned_woody_crop(key):
    vine_olive = abandoned_vine_olive(key)
    if vine_olive:
        return vine_olive
    cov, attrs = key[:2]
    crop = crop_group(key)
    if 38 not in attrs and crop != 22:
        return None
    if cov == 200 and crop in (11,12,13,16):
        cov = PERMANENT[crop]
    return cov if cov in FRUIT_GUIDANCE or cov in ASSOCIATED_CROPS else None


def conflicts(key):
    cov, attrs = key[:2]
    from .siose_wfs import is_wfs_code, candidate_rules
    if is_wfs_code(cov):
        return [] if candidate_rules(cov) and not attrs else ['Código o atributo CODIIGE sin catalogar']
    flags = set(attrs)
    crop = crop_group(key)
    problems = []
    if cov == 999 or str(cov) not in NAMES:
        problems.append('Cobertura desconocida')
    if flags - ATTRS.keys():
        problems.append('Atributo sin catalogar')
    if {31,32} <= flags:
        problems.append('Secano y regadío simultáneos')
    if 31 in flags and (cov == 280 or protected_crop(key)):
        problems.append('Secano incompatible con la definición nativa de huerta o cultivo forzado')
    if 36 in flags and (not 200 <= cov <= 280 or crop == 2):
        problems.append('Revisar compatibilidad de cubierta o arroz con cultivo forzado')
    if crop in FOREST_CROPS and not 290 <= cov <= 354:
        problems.append('Producto forestal declarado y cubierta discordantes: revisar la cubierta actual')
    if crop in (32,34) and (cov not in (200,210,241) or (crop == 34 and cov == 210)):
        problems.append('Grupo industrial permanente/aromática leñosa y cobertura discordantes')
    if cov == 280 and crop in (1,2,6,7,9,31,33):
        problems.append('Grupo de cultivo no compatible con la definición habitual de huerta')
    if cov in WETLAND_COVERS and (flags & {51,52,53} or crop is not None):
        problems.append('Atributo de permanencia de agua o producto declarado discordante con HUM/HTU')
    if len(flags & {51,52,53}) > 1:
        problems.append('Permanencias incompatibles')
    if 46 in flags and cov not in OVER_WATER_COVERS:
        problems.append('46 (sobre agua) requiere identificar vegetación natural sobre un curso')
    if ((flags & {26,27,28,29} and cov >= 200)
            or (flags & {31,32,36,37,38} and not 200 <= cov <= 302)
            or (flags & {40,41,42,43,44,45} and not 200 <= cov <= 354)
            or (flags & {51,52,53} and cov < 400 and cov not in (105,106))):
        problems.append('Atributo atípico para esta cobertura')
    if 28 in flags and flags & {26,29}:
        problems.append('Estado en construcción y abandono/ruinas simultáneos: identificar cubierta actual')
    if ({37,38} <= flags or (37 in flags and crop == 22) or (38 in flags and crop == 17)):
        problems.append('Barbecho y abandono simultáneos: identificar estado actual')
    if ((crop == 17 and cov not in (200,210,280))
            or (37 in flags and (cov in (222,223,224,231,232,241) or woody_association(key)
                                 or crop in PERMANENT or cov in GRASS_COVERS))):
        problems.append('Barbecho incompatible con la cobertura')
    if 47 in flags and (cov < 200 or cov >= 400 or cov == 335):
        problems.append('Incendio sobre cobertura atípica')
    if crop is not None and crop not in CROPS:
        problems.append('Grupo de cultivo sin catalogar')
    if ((crop in PERMANENT and cov not in (200,PERMANENT[crop])
             and not (cov == 223 and crop == 13))
            or (crop in HERBACEOUS and cov not in (200,210,280))
            or (crop == 2 and 31 in flags)
            or (crop == 14 and cov not in (200,210,290,300,301,302))):
        problems.append('Cultivo y cobertura o régimen incompatibles')
    if flags & {43,44,45} and flags & {40,41,42}:
        problems.append('Revisar el estado actual del arbolado')
    return problems


def propose(key):
    """Physical cover first; a parcel declaration is context, not a component."""
    cov, attrs = key[:2]
    if (27 in attrs or energy_review(key) or mining_review(key) or cov in (105,106,132,133) or cov in WETLAND_COVERS or (cov < 200 and (port_air_review(key) or urban_review(key) or industry_review(key) or utility_review(key) or community_review(key) or (cov in (101,104,111,112,121,122) and len(key)>2 and bool(set(key[2]) & RECREATION_USES))))) and conflicts(key):
        # Explicit fire cannot resolve a contradictory construction or
        # mineral-extraction or waste-deposit signature as burnt vegetation.
        return [], None
    if over_water_review(key):
        if conflicts(key):
            return [], None
        # 46 describes vertical coincidence, not the share of the ground
        # occupied by water. Do not propagate parcel use or invent a split.
        codes, _ = _propose_cover(key)
        return list(dict.fromkeys(codes + ['51110'])), None
    codes, default = _propose_cover(key)
    multi = multifunction_review(key)
    dehesa = dehesa_review(key)
    if not (multi or dehesa):
        return codes, default
    if 47 in attrs or conflicts(key):
        return codes, None
    if multi and cov == 200 and not set(attrs) & {36,37}:
        # A generic crop plus a non-specific declaration cannot identify
        # annual/permanent cultivation, mosaic or a forest profile.
        return [], None
    uses = key[2] if len(key)>2 else ()
    if (42 in attrs or 1600 in uses) and not set(attrs) & {36,37,38,43,44,45} and crop_group(key) not in (17,22):
        # The IGN use describes a parcel, not each component's geometry.
        # Add conditional analogies only to geometrically compatible cover.
        if cov in (200,210):
            agro = ['24420','24400']
        elif cov in (290,300,301,302):
            agro = ['24410','24400']
        elif cov in FOREST_COVERS or cov == 320:
            agro = ['24400','24410','24420']
        else:
            agro = []
        codes = list(dict.fromkeys(agro + codes))
    return codes, None


def _propose_cover(key):
    """Cover, attributes and optional parcel uses. Never infer a fire from bare soil."""
    cov, attrs = key[:2]
    from .siose_wfs import is_wfs_code, candidate_rules
    if is_wfs_code(cov):
        return list(dict.fromkeys(RULES[k].code for k in candidate_rules(cov))), None
    uses = key[2] if len(key) > 2 else ()
    flags = set(attrs)
    if 47 in flags:
        return ['33400'], None
    if conflicts(key):
        return [], None
    crop = crop_group(key)
    if special_crop(key):
        return _special_crop_codes(key), None
    if protected_crop(key):
        # The IGN attribute describes protected irrigated cultivation, not
        # its sealed fraction or outlet. Abandonment / fallow / associations
        # require inspection before even proposing a current cover.
        if flags & {37,38} or crop in (17,22) or woody_association(key):
            return [], None
        effective = PERMANENT.get(crop,cov) if cov == 200 else cov
        if effective == 200:
            ordinary = ['21210'] if crop in HERBACEOUS else ['21200']
        else:
            ordinary = {
                210:['21210'], 280:['21210','24120','24223'],
                222:['22221'], 223:['22222','22223'], 224:['22223'],
                231:['22120'], 232:['22320'], 241:['22200','22223'],
            }.get(effective,[])
        # These ordinary profiles are only conditional candidates, e.g.
        # when actual exposed agricultural surfaces are documented.
        return ['21220'] + ordinary, None
    if cov == 280:
        if 38 in flags or crop == 22:
            # Previously could assume abandoned arable land even for a
            # mixed orchard. Require identification of the actual cover.
            return [], None
        if 37 in flags or crop == 17:
            return ['21210'], None
        return ['21210','24120','24223'], None
    woody = abandoned_woody_crop(key)
    if woody == 231:
        # CLC 221 includes recently abandoned vineyards retaining alignments.
        # Subsequent cover needs observation; a former crop is not a present cover.
        return ['22100','32100','32200','32210','32300','32311','32312','32400','23100'], None
    if woody == 232:
        # CLC 223 excludes abandoned olive groves: 323 or northern Iberian 322.
        # Other conversions remain available with a documented manual override.
        return ['32300','32311','32312','32200','32210'], None
    if woody in FRUIT_GUIDANCE:
        # A recently abandoned orchard can retain the original CLC class;
        # succession is a distinct, observed state, not inferred from age.
        fruit = {
            222:['22221','22210'], 223:['22210','22222','22223'],
            224:['22210','22223','31100'], 241:['22200','22210','22223'],
        }[woody]
        return fruit + ['32100','32200','32210','32300','32311','32312','32400','23100'], None
    if woody in ASSOCIATED_CROPS:
        return _association_candidates(woody, abandoned=True), None
    if unidentified_abandoned_crop(key):
        return [], None
    if 43 in flags or 45 in flags:
        # CLC 324 includes recent cuts/regrowth; CLC 333 excludes these.
        return _forest_transition(cov), None
    if 44 in flags:
        return ['32400','32100'], None
    if 38 in flags or crop == 22:
        if cov in GRASS_COVERS:
            # The current mapped grass/woody cover is not abandoned arable
            # land. Pasture on former cropland is a conditional subtype;
            # keep actual vegetation alternatives rather than inventing tillage.
            current = ['23100','32100'] if cov == 290 else SUGGEST[cov].split()
            return list(dict.fromkeys(['23100'] + current)), None
        return (['21100','23100'] if 200 <= cov <= 302 else []), None
    if 41 in flags and cov in (310,312,313):
        # Riparian formation and plantation can coexist; neither determines
        # the historical profile without observing the current stand.
        return list(dict.fromkeys(['31150'] + (['31130'] if 40 in flags else []) + SUGGEST[cov].split())), None
    if 40 in flags and cov in (310,312,313):
        return list(dict.fromkeys(['31130'] + SUGGEST[cov].split())), None
    if 28 in flags and cov < 200:
        return ['13300'], None
    if cov == 122:
        # ZAB has no specific cover. A parcel use cannot resolve the
        # source mismatch; typed evidence can support a manual override.
        return [], None
    association = woody_association(key)
    if association:
        regime = 31 if 31 in flags else 32 if 32 in flags else None
        return _association_candidates(association, regime), None
    if 37 in flags or crop == 17:
        codes = ['21100'] if 31 in flags else ['21210'] if 32 in flags else ['21100','21210']
        # A known paddy may be temporarily fallow; DA17 alone does not
        # identify rice. Both ordinary profiles and 21300 remain conditional.
        if crop == 2 and cov in (200,210):
            codes = ['21300'] + codes
        return codes, None
    if crop == 2:
        return ['21300'], None
    if cov == 200 and crop in PERMANENT:
        cov = PERMANENT[crop]
    if crop == 14 and cov == 200:
        # A declaration of grass products alone does not distinguish
        # permanent meadow and temporary sown grass in crop rotation.
        arable = ['21100'] if 31 in flags else ['21210'] if 32 in flags else ['21100','21210']
        return ['23100'] + arable, None
    if cov in (200,210,280) and (crop in HERBACEOUS or cov != 200):
        return (['21100'] if 31 in flags else ['21210'] if 32 in flags else ['21100','21210']), None
    if flags & {31,32}:
        dry = 31 in flags
        if cov in (231,232):
            code = ('221' if cov == 231 else '223') + ('10' if dry else '20')
            auto = (flags <= {31,32} and key[0] == cov and crop in (None,10,15)
                    and not set(uses) - {1110,1500})
            return [code], code if auto else None
        if cov in (222,223,224,241):
            codes = (['22210','21100'] if dry and cov == 241 else ['22210'] if dry else ['22221'] if cov == 222 else
                     ['22223','21210'] if cov == 241 else ['22223'] if cov == 224 else ['22223','22222','22220'])
            # Carob is a semantic exception in European CLC, not an
            # inference of a dense historical broadleaf forest profile.
            if cov in (223,224):
                codes = codes + ['31100']
            return codes, None
    if cov == 132 and flags & {26,29}:
        # CLC 131 excludes reclaimed/abandoned extraction sites. The old
        # activity cannot identify the new cover; document a manual choice.
        return [], None
    if cov == 133 and flags & {26,29} and set(uses) & {4331,4332,4340}:
        # Closure or abandonment does not identify the surface after restoration.
        return [], None
    if cov == 133 and set(uses) & MINING_USE_CODES and not flags & {26,29}:
        # ZEV also includes material storage. CLC 131 includes stockpiled
        # extracted product, CLC 132 barren residues. Never infer the
        # material from extractive parcel use, nor offer product storage
        # based on a waste-treatment parcel code.
        if not set(uses) & {4321,4322,4331,4332,4340}:
            return ['13200','13100'], None
    if cov == 106:
        # A treatment lagoon is a functional CLC 121 possibility only
        # with explicit activity; a parcel code alone is not enough.
        codes = ['51220','51210']
        if 4321 in uses and not flags & {26,29}:
            codes.append('12120')
        return codes, None
    if cov in DIRECT:
        code = DIRECT[cov]
        return [code], code if not flags and not uses and crop is None and len(options_for(code)) == 1 else None
    codes = SUGGEST.get(cov,'').split()
    if cov in (101,102,104,111,112,121,122,140,142,143,144,145):
        context = [code for use in uses if use not in (ENERGY_USE_CODES | PORT_AIR_USES | URBAN_USE_CODES | RECREATION_USES | INDUSTRY_USE_CODES | UTILITY_USE_CODES | COMMUNITY_USE_CODES)
                   for code in USES.get(use,'').split()]
        if flags & {26,29} and set(uses) & MINING_USE_CODES:
            # Abandonment/ruins do not prove an active extraction facility.
            context = [code for code in context if code != '13100']
        if cov in (101,111) and set(uses) & ENERGY_USE_CODES:
            # Functional 121 candidates for identified structures, not for
            # each ground component of a renewable-energy parcel.
            context.extend(('12110','12100','12120'))
        if cov in RURAL_ARTIFICIAL and set(uses) & {1200,1410}:
            context.append('12100')
        if cov == 121:
            # SNE can belong to a functional urban complex. A future land
            # use, mining, or a route on the parcel is not an active site.
            context = [c for c in context if c.startswith(('11','121','14'))]
        # A parcel's principal activity does not erase its green cover or transport network.
        if cov in (102,112):
            context = [c for c in context if c.startswith('14')]
        if cov in (140,145):
            context = [c for c in context if c.startswith('122')]
        elif cov in (142,143,144):
            # A railway-service or motorway use of the parcel cannot
            # turn an identified separate footpath/road into that complex.
            context = [c for c in context if c == '12200']
        # Port/airport usage refers to the parcel; only compatible
        # artificial components can propose these functional analogies.
        # Retained airport structures after abandonment remain conditional.
        transport = []
        if cov in (101,104,111,121) and 4140 in uses and not flags & {26,29}:
            transport.append('12300')
        if cov in (101,104,111) and 4130 in uses:
            transport.append('12400')
            if not flags & {26,29}:
                transport.extend(('14200','14220','12100'))
        # Native covers are components, not a reconstruction of CLC.
        # Only compatible artificial components receive new conditional
        # complex-level candidates. Explicit green/road/water stays separate.
        urban = []
        if cov in (101,104) and 5000 in uses:
            urban.extend(('11100','11200','11210','11220'))
        if cov in (101,104,111,121) and set(uses) & COMMERCIAL_USE_CODES:
            urban.extend(('12100','12120'))
        if cov in (101,104,111) and 3131 in uses:
            # 3131 includes hotels and holiday resorts; not proof of
            # an independently mapped, exclusively recreational unit.
            urban.extend(('14200','14220'))
        recreation = []
        rec_uses = set(uses) & RECREATION_USES
        if rec_uses and not flags & {26,29}:
            # General leisure can be commerce (e.g. a disco) or a
            # dedicated recreational unit; 3450 includes paved squares.
            if cov in (101,104,111,121) and 3422 in rec_uses:
                recreation.extend(('12120','14220'))
            if cov in (101,104,111,121) and rec_uses & {3133,3421,3432}:
                recreation.append('14220')
            if cov == 102:
                if 3431 in rec_uses:
                    recreation.append('14210')
                else:
                    # Explicitly different recreational use is not evidence
                    # of golf. A manual override remains available.
                    codes = [c for c in codes if c != '14210']
                if rec_uses & {3133,3351,3421,3422,3432,3442}:
                    recreation.append('14220')
                # 3441 and 3450 may qualify as urban green only if the
                # actual vegetated urban unit is identified; never 14200
                # simply because a plaza or boulevard is a leisure use.
        industry = []
        if cov in INDUSTRY_COMPONENTS and set(uses) & INDUSTRY_USE_CODES:
            # General production use alone does not demonstrate a particular
            # cover or a complete functional site. For abandoned/ruined SNE,
            # do not propose an active industrial profile from former use.
            if cov != 121 or not flags & {26,29}:
                industry.extend(('12110','12100'))
            if 2220 in uses and not flags & {26,29}:
                # The native use includes shipyards AND motor vehicles.
                # A port analogue requires evidence of the actual dockyard.
                industry.append('12300')
        utility = []
        service_uses = set(uses) & UTILITY_USE_CODES
        if cov in (101,104,111,121) and service_uses:
            if cov != 121 or not flags & {26,29}:
                if service_uses - {4331}:
                    utility.extend(('12100','12120'))
                if 4331 in service_uses and not flags & {26,29}:
                    # CLC 132 includes buildings/roads associated with a
                    # dump; integration must be established, not inferred.
                    utility.append('13200')
        # A generic declared utility cannot identify ZAB/unknown or a
        # separately mapped road, crop, vegetation, water or sport cover.
        community = []
        community_uses = set(uses) & COMMUNITY_USE_CODES
        if cov in (101,104,111,121) and community_uses and (cov != 121 or not flags & {26,29}):
            # A cultural/religious use can identify a CLC142 functional
            # compound, but does not measure vegetation or seal; 121
            # remains an alternative only for a compatible unit.
            if community_uses & {3340,3410} and not flags & {26,29}:
                community.append('14220')
            if community_uses - {3340,3410}:
                community.extend(('12100','12120'))
        if cov == 102 and community_uses and 3431 not in rec_uses:
            # Managed green on community parcels is not golf. Culture/
            # worship can qualify as a 142 unit if function/location
            # are documented; otherwise keep green as such.
            codes = [c for c in codes if c != '14210']
            if community_uses & {3340,3410} and not flags & {26,29}:
                community.append('14220')
        codes = list(dict.fromkeys(transport + urban + recreation + industry + utility + community + context + codes))
    if cov == 101 and 27 in flags:
        # A nave may be agricultural, industrial, commercial or another
        # type of building. No parcel-level use is required to list an
        # alternative; a decision always needs independent justification.
        # Do not extend these alternatives to adjacent pavement/green
        # cover or other structures merely carrying the attribute.
        codes = list(dict.fromkeys(codes + ['12100']))
    return codes, None


def candidate_keys(key):
    """Distinguish different SNCZI rows sharing a CLC code. Never infer tillage."""
    cov, attrs = key[:2]
    from .siose_wfs import is_wfs_code, candidate_rules
    if is_wfs_code(cov):
        return candidate_rules(cov)
    codes, _ = propose(key)
    crop = crop_group(key)
    if not codes or '33400' in codes:
        return codes
    if abandoned_woody_crop(key):
        return ['23100-abandonados' if c == '23100' else c for c in codes]
    if (38 in attrs or crop == 22) and cov in GRASS_COVERS and '23100' in codes:
        # Preserve current candidates, adding the specific historical
        # abandoned-pasture row only for supervised former arable land.
        normal = []
        for c in codes:
            if c == '23100':
                if cov != 301:
                    normal.append('23100-arbolados' if cov == 302 else '23100')
            else:
                normal.extend(r.key for r in options_for(c))
        return list(dict.fromkeys(['23100-abandonados'] + normal))
    if (38 in attrs or crop == 22) and set(codes) == {'21100','23100'}:
        return [c + ('-abandonadas' if c == '21100' else '-abandonados') for c in codes]
    if (43 in attrs or 45 in attrs) and '32400' in codes:
        return ['32400-claras'] + codes
    result = []
    for code in codes:
        keys = [r.key for r in options_for(code)]
        if code == '21100':
            keys = [k for k in keys if k != '21100-abandonadas']
            if special_crop(key) or multifunction_review(key) or dehesa_review(key) or cov in (210,241) or (cov == 200 and (crop in HERBACEOUS | {14,17} or 37 in attrs)):
                keys = [k for k in keys if k != '21100-viveros']
            if 37 not in attrs and crop in (1,4,5):
                family = 'cereales' if crop == 1 else 'hortalizas'
                keys = [k for k in keys if family in k]
        elif code == '23100':
            keys = ['23100-arbolados'] if cov == 302 else ['23100','23100-arbolados'] if cov == 290 else ['23100']
        elif code == '12100':
            keys = (['12100-granjas','12100'] if (len(key)>2 and 1120 in key[2])
                    or (cov == 101 and 27 in attrs) else ['12100'])
        elif code == '32400':
            keys = ['32400-empantanadas'] if cov == 400 else ['32400']
        result.extend(keys)
    if cov in FOREST_COVERS | {302} and any(c.startswith('324') for c in codes):
        result.append('32400-claras')
    return list(dict.fromkeys(result))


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

    return result


def read_inventory(path, analysis, cancel=lambda:False):
    if Path(path).suffix.lower() == '.json':
        import json
        record = json.loads(Path(path).read_text(encoding='utf-8'))
        from .siose_wfs import FORMAT, inventory
        if record.get('format') == FORMAT:
            return inventory(record,analysis,cancel)
        if record.get('format') != 'HidroCAUMAX-SIOSE-AR-1' or not record.get('packages'):
            raise ValueError('Inventario provincial SIOSE AR no válido.')
        shapes, values, areas = {}, {}, defaultdict(float)
        _, _, area = _basin(analysis)
        for package in record['packages']:
            _check(cancel)
            file = Path(package['path'])
            stat = file.stat()
            if stat.st_size != package['size'] or stat.st_mtime_ns != package['mtime_ns']:
                raise ValueError('Un GeoPackage provincial ha cambiado; reconstruya la selección oficial.')
            try:
                part = read_inventory(file, analysis, cancel)
            except ValueError as exc:
                if str(exc) == 'La provincia seleccionada no cubre esta cuenca.':
                    continue
                raise
            for pid, geom in part[0].items():
                key = str(package['province']) + ':' + pid
                if key in shapes:
                    raise ValueError('Identificador SIOSE AR repetido en el inventario provincial.')
                shapes[key], values[key] = geom, part[1][pid]
            for key, size in part[2].items():
                areas[key] += size
        if not shapes:
            raise ValueError('Los GeoPackage no intersectan la divisoria.')
        if sum(areas.values()) > area*1.001:
            raise ValueError('La superficie excede la cuenca. Revise posibles solapes entre provincias.')
        return shapes, values, areas, area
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
        if not {'ID_POLYGON','ID_COBERTURA','ID_ATRIBUTOS',pct} <= fields:
            raise ValueError('Faltan campos de identificación o porcentaje en T_VALORES.')
        if pct != 'SUPERF_POR' and 'SUPERF_POR' in fields:
            pct = 'COALESCE(SUPERF_POR_SINREDONDEO, SUPERF_POR)'
        crop_col = 'DA_CPROD_GRUPO' if 'DA_CPROD_GRUPO' in fields else 'NULL'
        db.execute('CREATE TEMP TABLE ids (id TEXT PRIMARY KEY)')
        db.executemany('INSERT INTO ids VALUES (?)', ((k,) for k in shapes))
        db.set_progress_handler(lambda: int(cancel()), 10000)
        uses = _parcel_uses(db, parcels)
        sql = ('SELECT ID_POLYGON, ID_COBERTURA, ID_ATRIBUTOS, '+pct+', '+crop_col+' FROM '+table+
               ' JOIN ids ON ids.id=ID_POLYGON')
        for pid, cov, raw, percent, crop in db.execute(sql):
            _check(cancel)
            attrs = tuple(sorted({int(v) for v in str(raw or '').split(',') if v.strip()}))
            if percent is None:
                raise ValueError(f'Falta el porcentaje del polígono {pid}.')
            fraction = float(percent)/100
            if not 0 <= fraction <= 1:
                raise ValueError('Porcentaje de cobertura no válido.')
            if fraction:
                context = tuple(sorted(uses.get(parcels.get(str(pid)), ())))
                key = (int(cov), attrs, context) if context else (int(cov), attrs)
                if crop not in (None, ''):
                    key = (int(cov), attrs, context, int(crop))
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
        components = values.get(pid, ())
        # Missing cover cannot be silently assigned the value of the only
        # remaining component, in particular a zero-threshold profile.
        if (not components or any(k not in selected or not 0 < f <= 1 for k, f in components)
                or not math.isclose(math.fsum(f for _, f in components), 1., abs_tol=1e-6)):
            raise ValueError(f'El polígono {pid} no tiene un reparto completo de coberturas. Revise las fracciones antes de calcular P₀.')
        combined = defaultdict(float)
        for k,f in components:
            combined[selected[k]] += f
        mix = tuple(sorted(combined.items()))
        if mix not in rules:
            if len(mix) == 1:
                rule = RULES[mix[0][0]]
            else:
                def band(name, label):
                    return PoBand(label, '—', tuple(sum(getattr(RULES[k], name).values[i]*f
                                  for k,f in mix) for i in range(4)))
                flat = band('flat','< 3 %')
                steep = band('steep','≥ 3 %')
                if not any(RULES[k].needs_slope for k,_ in mix):
                    flat = steep = PoBand('—','—',flat.values)
                rule = PoRule(str(len(rules)), 'MIX', ' + '.join(f'{k} {f:.4%}' for k,f in mix),
                              flat, steep)
            rules[mix] = (str(len(rules)), rule)
        code, rule = rules[mix]
        features.append(SimpleNamespace(geometry_wkb=geometry, po_code=code, siose_rule=rule,
                                        fractions=[(RULES[k],f) for k,f in mix] if len(mix)>1 else ()))
    return SimpleNamespace(features=features, fractional_edges=True, buffered_features=(), crs_wkt=wkt, siose_coverage_audit=True)
