"""Semantic links between national native SAR and harmonised CODIIGE.

These are *possible* source signatures, not a reconstruction of native
components. CODIIGE collapses land use, cover and attributes. Several
CODIIGE classes are activity complexes, not native cover codes at all.
The native catalogue and WFS descriptions are documented by IGN.
"""
from .siose_ar import HERBACEOUS_GUIDANCE, PERMANENT_CROP_GUIDANCE, PERMANENT, permanent_crop_review
from .siose_wfs import CATALOG, candidate_rules, default_rule, tagged, profile_status
from .siose_ar import NAMES, RULES, candidate_keys, POOL_GUIDANCE, SALT_GUIDANCE, GREEN_GUIDANCE, RAIL_GUIDANCE, VEGETATION_GUIDANCE, WOODY_GUIDANCE, ASSOCIATED_CROPS, HORTICULTURE_GUIDANCE, PROTECTED_GUIDANCE, SPECIAL_CROP_GUIDANCE, CROPS, FOREST_COVERS, FOREST_GUIDANCE, MULTIFUNCTION_GUIDANCE, DEHESA_GUIDANCE, RURAL_GUIDANCE, OPEN_URBAN_GUIDANCE, ARTIFICIAL_STATE_GUIDANCE, ROAD_COVERS, ROAD_GUIDANCE
from .siose_ar import GRASS_GUIDANCE, GRASS_COVERS, grass_review
from .siose_ar import OVER_WATER_COVERS, OVER_WATER_GUIDANCE, TEMPORARY_STREAM_GUIDANCE, NAVE_GUIDANCE, ENERGY_GUIDANCE, VESSEL_GUIDANCE, MINING_GUIDANCE, WETLAND_COVERS, WETLAND_GUIDANCE, PORT_AIR_COMPONENTS, PORT_AIR_GUIDANCE, URBAN_COMPONENTS, RECREATION_COMPONENTS, INDUSTRY_COMPONENTS, INDUSTRY_USE_CODES, UTILITY_COMPONENTS, UTILITY_USE_CODES, COMMUNITY_COMPONENTS, COMMUNITY_USE_CODES

# Candidate native covers; attributes/uses are needed for refinement.
# CODIIGE-CT Annex B includes nut crops (native 224) in 232, not residual 235.
NATIVE = {
111:'101 102 104 111 121',112:'101 102 104 111 121',113:'101 102 104 111 121',114:'102 101 104 111 112 121',
121:'101 104 111 121',122:'101 104 111 200 210',123:'132 133 101 104 111',130:'101 104 111 121',140:'101 102 104 111 112 121',150:'101 102 104 111 144 200 210 222 223 224 280',161:'140 141 142 143 144 145',162:'101 104 111 121 511 513 515 523',163:'101 102 104 111 121 300',171:'101 104 106 111 121',172:'133 101 104 111 121',
210:'200 210 280',220:'200 210 222 223 224 231 232 241 251 252 253 254 255 256 257 258 259 260 280',231:'222',232:'223 224',233:'231',234:'232',235:'200 241',236:'251 252 253 254 255 256 257 258 259 260',240:'290',250:'200 210 222 223 224 231 232 241 251 252 253 254 255 256 257 258 259 260 280 290',260:'200 210 290 300 301 302 310 320',
311:'310 312 313',312:'316 310',313:'310 312 313 316',320:'300',330:'320 301',340:'301 302 310 312 313 316 320 300',351:'331',352:'330 351 354',353:'300 310 312 313 316 320 330',354:'330',411:'400',412:'412',413:'421',414:'423',511:'511 515',512:'513',513:'514',514:'105 106 515',515:'523',516:'335',}
CONTEXT={
111:'11100 provisional, continuo residencial y >80 % sellado real. 11200 solo justificado; copa de árbol no demuestra suelo verde.',112:'11200 provisional, discontinuo residencial y 30–80 % sellado. 11100 solo justificado; ensanche no mide densidad.',113:'11200 provisional; 11210/11220 CLC español no son las clases de densidad homónimas de Urban Atlas. 11100 solo con tejido continuo y >80 %; toda alternativa con nota.',114:'Zona verde artificial',121:'Uso de parcela ganadera o agrícola',122:'Instalación artificial de actividad forestal, incluido vivero; no bosque anexo',123:'Extracción minera',130:'Actividad industrial y grado de sellado',140:'Dotaciones, deporte y zonas verdes',150:'Huerta de regadío con asentamientos dispersos; verificar fracciones y sellado',161:'Tipo de vía y superficie asociada',162:'Uso portuario',163:'Uso aeroportuario',171:'Tipo de instalación y sellado',172:'Residuo o instalación edificada',
210:'Secano/regadío, cultivo, barbecho/abandono y laboreo R/N',220:'Cultivo forzado 36: material, fracción cubierta y drenaje; no extender P₀ cero a suelo descubierto',231:'Régimen hídrico 31/32',232:'Especie y régimen hídrico',233:'Régimen 31/32',234:'Régimen 31/32',235:'200 solo con producto y estructura leñosa acreditados; 241 otros permanentes. 211/212/222 condicionadas.',236:'Composición y régimen hídrico',240:'Prados permanentes de siega o pastoreo, incluidos lindes arbolados',250:'Mezcla de cultivos, riego, laboreo',260:'Mezcla agrícola/natural, dehesa 42, laboreo',
311:'Caducifolias, perennifolias, plantación 40, ribera 41',312:'Coníferas; 310 solo si se verifica especie',313:'Mezcla real de frondosas y coníferas',320:'Bioclima, pastizal natural y abandono; no es prado de siega 240',330:'Densidad y bioclima del matorral',340:'Fracciones de arbolado, matorral, herbazal y suelo desnudo; no incluye mosaicos agrícolas',351:'Arenales, playas o dunas',352:'Litología, afloramiento y pendiente',353:'Incendio 47; fecha, fuente y estado de recuperación obligatorios',354:'Sustrato, erosión, vegetación escasa',411:'Tipo y permanencia del humedal',412:'Turbera',413:'Marisma',414:'Salina',511:'Curso natural o canal',512:'Lago o laguna; naturaleza y permanencia',513:'Embalse',514:'Balsa, piscina, estanque o pequeña canalización; verificar tipo',515:'Mar',516:'Glaciar o nieve perpetua',}

CONTEXT.update({
    210: '21100-cereales-R provisional; verificar cultivo, régimen, geometría, cobertura, fecha y laboreo. 21210 exige riego permanente, 21300 arroz, 24230 mezcla de regímenes; barbecho no es abandono. CLC2018/SIGPAC solo indicios. Toda alternativa con evidencia.',
    121: 'Granjas/instalaciones del sector primario: actividad, drenaje y sellado. 12100-granjas provisional; 12100 justificada. WFS no declara 27; currentUse catastral resume uso dominante de parcela. No confundir con SNE nativo; agua separada solo si está identificada.',
    122: 'Instalaciones forestales, incluidos viveros, sin bosque anexo. 12100 provisional; 12120/21100-viveros solo justificadas. 122 nativo ZAB no indica instalación.',
    354: 'Sustrato, erosión, vegetación escasa, relieve. No inferir suelo natural desnudo de SNE/ZAB urbanos.',
    114: 'Verde urbano funcional: 14100 único perfil; no inferir riego, compactación, drenaje ni sellado. Toda alternativa justificada; vínculos nativos solo como componentes.',
    123: '13100 provisional (extracción, preparación primaria, acopio útil); 13200 residuo acreditado. Resto, incluido terreno restaurado, requiere elección manual con evidencia. Derecho minero no prueba cubierta.',
    130: '12110 provisional; 12100 solo unidad industrial/comercial general justificada. Incluye reparación, almacenamiento y distribución. 2220 astillero puede exigir 12300 manual. No recupera 27, sellado o drenaje; SNE solo contexto funcional. Separar cubiertas.',
    140: '12120 provisional; 14100 verde urbano, 14210 golf, 14220 recintos recreativos/culturales/religiosos, 14200 genérico. Maniobras militares: cubierta efectiva, no 121. UA2018/CLC2018 no prueban subtipo, sello o drenaje.',
    150: 'Fracciones y disposición de huerta/vivienda, riego, laboreo y sellado; verificar toda alternativa',
    161: '12200 provisional; 12210/12220 con fuente. Firme, tipo, cubierta, geometría, fecha y fracciones; BTN/IGR lineal no mide sellado; no inferir 33300 por suelo sin asfalto.',
    162: '12300 funcional; carga incluso no sellada. DEUP no prueba cubierta. Agua e industria independiente separadas solo con fracción/geometría acreditadas. Toda alternativa exige nota.',
    163: 'Pista sellada, actividad, recinto y estado. Pista no sellada: 142 deportiva/agrícola/forestal o 121 militar. Abandono: conservar 124 solo con estructuras y sin otro uso reconocido. AIP actual no demuestra estado 2017.',
    171: '12120 provisional; 12100/12110 con evidencia. Suministro/depuración/desalación: diferenciar instalaciones, lagunas biológicas y agua libre. EDAR Q2017 es punto a 31/12/2016, no cubierta; panel no mide sello. No inferir fracciones.',
    172: '13200 provisional para vertido; 12120 solo corrección de tratamiento/reciclaje acreditado. CLC132 excluye laguna biológica y restauración. No inferir agua libre o estado tras clausura.',
    231: '22221 provisional, 22210 solo secano acreditado. Riego efectivo y estructura conservada; abandono no declarado. Alternativa justificada.',
    232: '22210 provisional. 22220 regadío acreditado sin subtipo; 22222/22223 con especie identificada. Algarrobo 31100 solo con estructura forestal espesa. Alternativas justificadas.',
    235: '200 solo con identidad y estructura leñosa acreditadas; 241 otros permanentes. Industriales/aromáticas: especie, cubierta, régimen, laboreo. No inferir madera.',
    236: 'Asociación o mosaico; comprobar disposición, dominancia y riego. 24230 solo con dos regímenes y laboreo; 22x condicionado. No inferir proporciones.',
    233: 'Régimen 31/32 y manejo no declarados; mismo P₀. Abandono reciente: 221 si conserva alineación; revisar cubierta actual.',
    234: 'Régimen 31/32 y manejo no declarados; mismo P₀. Abandono acreditado: 323 o 322 norte ibérico, con supervisión.',
    311: 'DA19–21/40/41: verificar especie, altura, FCC, sotobosque, fase de turno, fecha. CLC2018/MFE solo contexto.',
    312: 'Coníferas: verificar altura, FCC, fase de turno y suelo; 32420/claras condicionadas. CLC2018/MFE solo contexto.',
    313: 'Mezcla real de frondosas y coníferas; verificar porte, FCC, regeneración y fecha. CLC2018/MFE solo contexto.',
    240: 'Prado permanente de siega/pastoreo. 23100-arbolados y 24330 solo con justificación; mismo P₀. HRL 2017 GRA/HER/GRAME/GRAMD aporta contexto, no asegura permanencia, pastoreo, riego ni R/N.',
    320: 'Pastizal espontáneo: bioclima, piso y cubierta vegetal total; no prado mantenido 290/240. 33300 solo con vegetación escasa acreditada. HRL 2017 no acredita bioclima, pastoreo ni riego.',
    260: 'Composición, geometría, cubierta y manejo. DA24/25 no se reconstruyen; 1600 nativo es contexto de parcela, 302 no garantiza dehesa.',
    330: 'Bioclima, tipo, cobertura arbustiva y vegetal total; 33300 no equivale a matorral abierto 32312.',
    411: 'Humedal: 41100 provisional; 32400-empantanadas solo con evidencia leñosa e inundación. Toda alternativa requiere justificación.',
    412: 'Turbera 41200: no inferir almacenamiento, drenaje, extracción, sucesión vegetal ni cambio por solape. Toda alternativa requiere fuente y fecha.',
    514: 'Agua artificial, perfil cero coincidente; verificar estado, agua libre y geometría. No inferir líquido limpio, vaso lleno, capacidad disponible ni fracciones.',
    511: 'Curso natural o canal, permanente/estacional/esporádico. P₀ histórico coincide (0 mm); no implica ausencia de infiltración en el lecho. WFS no declara 46/52/53; no deducir agua bajo vegetación.',
})


def rows():
    """One row per WFS class and every candidate SNCZI variant in detail."""
    summary=[];detail=[]
    for code,(label,_) in sorted(CATALOG.items()):
        keys=candidate_rules(tagged(code));active=default_rule(tagged(code))
        status={'required':'Supervisión obligatoria','stable':'P₀ idéntico entre propuestas',
                'provisional':'Provisional; revisar'}[profile_status(tagged(code))]
        r=RULES.get(active)
        candidates='; '.join(dict.fromkeys(RULES[k].code for k in keys))
        summary.append([str(code),label,NATIVE[code],r.code if r else None,r.label if r else None,status,
            *(r.flat.values if r else (None,)*4),*(r.steep.values if r else (None,)*4),candidates,CONTEXT[code]])
        for k in keys:
            r=RULES[k]
            detail.append([str(code),label,k,r.code,r.label,'Propuesta inicial' if k==active else 'Alternativa justificada' if code in (111,112,113,114,123,130,140,163,171,172,210,231,232,240,411,412) else 'Alternativa',*r.flat.values,*r.steep.values,r.steep.tillage])
    native=[]
    for c,label in sorted(NAMES.items(),key=lambda x:int(x[0])):
        codes=[str(code) for code,values in NATIVE.items() if c in values.split()]
        keys=candidate_keys((int(c),()))
        native.append([c,label,'; '.join(codes) or 'Sin enlace directo', '; '.join(dict.fromkeys(RULES[k].code for k in keys)) or 'Supervisión obligatoria', '; '.join(keys), HORTICULTURE_GUIDANCE if c=='280' else PROTECTED_GUIDANCE if c=='210' else WOODY_GUIDANCE[int(c)] if int(c) in WOODY_GUIDANCE else '200 + DA10/11/12/13/15/16 y 38: consultar alternativas de abandono. Si solo 38 o DA22 sin tipo anterior, no proponer labor ni pasto; identificar cubierta actual. Con 36 verificar fracción cubierta y drenaje.' if c=='200' else VEGETATION_GUIDANCE[int(c)] if int(c) in VEGETATION_GUIDANCE else GREEN_GUIDANCE if c=='102' else POOL_GUIDANCE if c=='105' else SALT_GUIDANCE if c=='423' else RAIL_GUIDANCE if c=='145' else 'Terreno de extracción; no extender 13100 a depósitos de estériles, agua o terreno restaurado sin identificar la cubierta.' if c=='132' else 'Depósito de residuos o estériles, no terreno de extracción; comprobar extensión y cubierta actual.' if c=='133' else 'Los atributos, usos y cultivo pueden modificar la correspondencia; consultar el motor nativo.'])
    for row in native:
        if int(row[0]) in FOREST_COVERS:
            row[5] = FOREST_GUIDANCE
        elif row[0] in ('200','210','241'):
            row[5] += ' Con DA19–21 discordante no deducir cultivo ni bosque; revisar cubierta.'
        if row[0] in ('200','210','241'):
            row[5] += ' ' + SPECIAL_CROP_GUIDANCE + ' ' + MULTIFUNCTION_GUIDANCE
        if row[0] in ('200','210'):
            row[5] += ' ' + HERBACEOUS_GUIDANCE
        if row[0] in ('200','222','223','224','231','232','251'):
            row[5] += ' ' + PERMANENT_CROP_GUIDANCE
        if row[0] == '302':
            row[5] = DEHESA_GUIDANCE
        if int(row[0]) in GRASS_COVERS | {200,210}:
            row[5] += ' ' + GRASS_GUIDANCE
        if row[0] in ('101','104','111'):
            row[5] = RURAL_GUIDANCE + ' ' + ARTIFICIAL_STATE_GUIDANCE
        if row[0] == '101':
            row[5] += ' ' + NAVE_GUIDANCE
        elif row[0] in ('104','111'):
            row[5] += ' 27 no identifica EDF ni permite extender un perfil de nave a esta cubierta.'
        if row[0] == '111':
            row[5] += ' ' + ENERGY_GUIDANCE
        elif row[0] in ('101','104'):
            row[5] += ' Usos 2400–2444: supervisar actividad, cubierta, sellado, drenaje y fecha; el uso de parcela no prueba sellado.'
        if row[0] in ('121','122'):
            row[5] = OPEN_URBAN_GUIDANCE
        if int(row[0]) in ROAD_COVERS:
            row[5] = ROAD_GUIDANCE
        if row[0] == '104':
            row[5] += ' Con uso de transporte, justificar recinto, firme y fecha antes de calcular.'
        if int(row[0]) in OVER_WATER_COVERS:
            row[5] += ' Con 46 (sobre agua), revisar cauce/suelo y superficie; no inferir fracciones ni aplicar 51110 automáticamente.'
        if row[0] in ('106','133'):
            row[5] = VESSEL_GUIDANCE
        if row[0] == '132':
            row[5] = MINING_GUIDANCE
        elif row[0] == '133':
            row[5] += ' Con uso 1300–1330, 13100 solo para acopio de producto útil acreditado, no vertido. Supervisar.'
        elif row[0] in ('101','104','111'):
            row[5] += ' Usos 1300–1330 no prueban superficie activa: 13100 solo para preparación primaria vinculada, si es compatible con la cubierta y el estado. Supervisar.'
        elif row[0] == '121':
            row[5] += ' Usos 1300–1330 no convierten SNE en extracción: identificar la cubierta efectiva.'
        if int(row[0]) in WETLAND_COVERS:
            row[5] = WETLAND_GUIDANCE
        if row[0] == '511':
            row[5] = TEMPORARY_STREAM_GUIDANCE
        if row[0] == '999':
            row[5] = 'Cubierta desconocida: sin propuesta. Uso de parcela, incluso 6320 (agua), no identifica la cubierta. Exigir evidencia antes de asignar P₀.'
        if row[0] == '121':
            row[5] += ' CODIIGE 113/121 solo como componentes de un recinto funcional acreditado. Uso energético no convierte SNE en cubierta industrial.'
        if int(row[0]) in PORT_AIR_COMPONENTS:
            row[5] += ' 4130/4140 son usos de parcela, no cubierta ni sellado. Componentes funcionales 123/124 condicionados; pista no sellada o abandono según actividad/estado. Justificar fecha, geometría y cubierta; no propagar a verde ni agua.'
        if int(row[0]) in URBAN_COMPONENTS:
            row[5] += ' 5000 y 3110/3120/3131/3132/3140: uso, no sellado; no propagar a cubiertas separadas. UA 11210/11220 no son CLC español; supervisar.'
        if int(row[0]) in RECREATION_COMPONENTS:
            row[5] += ' 3133/3351/3421–3450: uso recreativo no identifica cubierta. 3441 parque urbano, 3450 plaza/bulevar; 14210 solo golf acreditado. Justificar unidad y drenaje.'
        if int(row[0]) in INDUSTRY_COMPONENTS:
            row[5] += ' 2000/2110–2350/2500: actividad, no sellado. 2170 transformación, 2310 alimentos, 2220 fábrica/astillero (12300 condicionado); 12110/12100 justificar unidad y estado.'
        if int(row[0]) in UTILITY_COMPONENTS or row[0] == '106':
            row[5] += ' 4200/4310–4340 son usos: distinguir actividad, depósito útil, residuo, tratamiento y cubierta; justificar recinto, geometría y fecha. 122 sin cubierta, 133 clausurado requiere revisar cubierta actual.'
        if int(row[0]) in COMMUNITY_COMPONENTS:
            row[5] += ' 3210–3250/3310–3350/3410/3500: uso, no cubierta. 3340/3410: 14220 condicionado; maniobras: cubierta efectiva.'
        if row[0] == '102':
            row[5] += ' Uso comunitario sin golf acreditado: no proponer 14210; 3340/3410 admiten 14220 condicionado.'
        if row[0] == '112':
            row[5] += ' DEP construcción deportiva no acredita césped natural/sintético ni tipo de firme.'
        if row[0] in ('511','513','515','523'):
            row[5] += ' En parcela portuaria, conservar agua identificada; no hereda 12300.'
        # A reverse link to a complex is conditional, not standalone cover.
        if '150' in row[2].split('; '):
            row[5] += ' CODIIGE 150 solo con contexto de huerta/asentamiento.'
        if '220' in row[2].split('; '):
            row[5] += ' CODIIGE 220 solo si cultivo protegido (36).'
    return summary,detail,native

def native_abandoned_woody_rows():
    """Additional export rows for explicit native abandonment signatures."""
    rows = []
    for cov in (231,232,222,223,224,241,*ASSOCIATED_CROPS):
        label = f'{NAMES[str(cov)]} abandonado (38 o DA22); supervisar'
        for key in candidate_keys((cov,(38,))):
            r = RULES[key]
            rows.append([str(cov),label,key,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows

def native_protected_rows():
    """Conditional candidates of actual irrigated protected-crop signatures."""
    rows = []
    for cov in (200,210,222,223,224,231,232,241,280):
        label = f'{NAMES[str(cov)]} protegido (36); supervisar'
        for key in candidate_keys((cov,(36,))):
            r=RULES[key]
            rows.append([str(cov),label,key,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows

def native_special_crop_rows():
    """Active, unprotected DA31–34 signatures, without declared regime.
    The runtime restricts these by coverage, regime and contradictory attributes.
    All rows are conditional analogies; no exact SNCZI subtype follows from DA.
    """
    rows = []
    for group, covers in ((31,(200,210)),(32,(200,210,241)),(33,(200,210)),(34,(200,241))):
        for cov in covers:
            label = f'{NAMES[str(cov)]}, DA{group}: {CROPS[group]}; supervisar'
            for key in candidate_keys((cov,(),(),group)):
                r=RULES[key]
                rows.append([str(cov),label,key,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_forest_rows():
    """Examples of native forest product and stand/harvest attribute signatures.
    They are not exhaustive combinations; actual runtime retains attributes and cover.
    """
    result=[]
    for cov in sorted(FOREST_COVERS):
        for group in (19,20,21):
            sig=(cov,(),(),group)
            label=f'{NAMES[str(cov)]}, DA{group}: {CROPS[group]}; supervisar'
            for k in candidate_keys(sig):
                r=RULES[k]
                result.append([str(cov),label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
        for flags in ((40,),(41,),(40,41),(43,),(44,),(45,)):
            if 41 in flags and cov==316:
                continue
            label=f'{NAMES[str(cov)]}, atributo {"+".join(map(str,flags))}; supervisar'
            for k in candidate_keys((cov,flags)):
                r=RULES[k]
                result.append([str(cov),label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return result

def native_multifunction_rows():
    """Representative DA24/25 and 1600/42 signatures, never inferred from WFS."""
    scenarios = [
        ((200,(),(),24),'DA24; sin identidad del cultivo'),
        ((200,(32,),(),25),'DA25; regadío no identifica cultivo'),
        ((210,(31,),(),24),'DA24; herbáceo secano'),
        ((210,(32,),(),25),'DA25; discordancia con herbáceo regado'),
        ((232,(31,),(),25),'DA25; discordancia con olivar'),
        ((101,(),(1600,),25),'DA25 y uso 1600; edificación'),
        ((302,(),(),24),'DA24; pasto arbolado'),
        ((302,(),(1600,),25),'DA25 y uso 1600; pasto arbolado'),
        ((210,(31,),(1600,),24),'DA24 y uso 1600; herbáceo secano'),
        ((301,(42,)),'atributo histórico 42; pastizal-matorral'),
        ((313,(),(1600,)),'uso 1600; frondosas perennifolias'),
        ((210,(36,),(1600,),24),'DA24 y uso 1600; cultivo protegido'),
        ((232,(),(1600,)),'uso 1600; olivar'),
        ((514,(),(1600,),25),'DA25 y uso 1600; embalse'),
    ]
    rows=[]
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}; supervisar'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_rural_rows():
    """Representative parcel-use and artificial-state signatures; not inferred from WFS."""
    scenarios = [
        ((101,(),(1120,)), '1120, edificación agrícola'),
        ((104,(),(1120,)), '1120, pavimento identificado'),
        ((111,(),(1120,)), '1120, otras construcciones'),
        ((121,(),(1120,)), '1120, SNE no sellado'),
        ((101,(),(1200,)), '1200, instalación forestal'),
        ((104,(),(1410,)), '1410, pavimento acuícola'),
        ((106,(),(1410,)), '1410, balsa explícita'),
        ((121,(),(6100,)), 'SNE, uso 6100 no prueba obra activa'),
        ((121,(28,)), 'SNE, obra en construcción'),
        ((122,(),(1120,)), 'ZAB, uso 1120 no resuelve la cubierta'),
        ((122,(),(5000,)), 'ZAB, uso residencial no resuelve cubierta'),
        ((101,(26,),(1120,)), 'infraestructura agrícola abandonada'),
        ((111,(29,),(1200,)), 'ruinas en parcela silvícola'),
        ((101,(26,28)), 'estados contradictorios'),
        ((121,(29,)), 'SNE/ruinas, verificar cubierta'),
    ]
    rows = []
    for sig,description in scenarios:
        c = str(sig[0]); label = f'{NAMES[c]}, {description}; supervisar'
        keys = candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_road_rows():
    """Illustrative native signatures, not a reconstruction from WFS 161."""
    scenarios = [
        ((140,(),(4111,)), 'uso 4111, vía sin tipo ni firme identificado'),
        ((140,(),(4122,)), 'uso 4122, posible complejo ferroviario'),
        ((142,(),(4111,)), 'uso 4111, carretera no asegura firme'),
        ((143,(),(5000,)), 'uso residencial no convierte una calle en tejido'),
        ((144,(),(4111,)), 'uso 4111, incluye sendero no tratado'),
        ((144,(),(4122,)), 'parcela ferroviaria no convierte camino en complejo'),
        ((144,(),(1200,)), 'uso forestal no acredita firme ni vegetación'),
        ((144,(26,)), 'camino abandonado, identificar cubierta actual'),
        ((142,(28,)), 'carretera en obra activa'),
        ((140,(26,28)), 'estados contradictorios'),
        ((104,(),(4112,)), 'pavimento de estacionamiento, verificar recinto'),
        ((104,(),(4113,)), 'pavimento de área de servicio, verificar recinto'),
        ((104,(),(4122,)), 'pavimento en parcela de infraestructura ferroviaria'),
    ]
    rows = []
    for sig, description in scenarios:
        c = str(sig[0]); label = f'{NAMES[c]}, {description}; supervisar'
        keys = candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_channel_rows():
    """Conditional ground-surface profiles where canopy obscures a channel.

    The listed signatures do not reconstruct native fractions from CODIIGE.
    """
    scenarios = [
        *[((c,(46,)), '46 sobre agua, comprobar cauce/suelo y superficie')
          for c in sorted(OVER_WATER_COVERS)],
        ((312,(41,46)), '41 formación de ribera + 46 sobre agua'),
        ((302,(46,),(1600,)), '46 + uso 1600, no deducir aprovechamiento sobre cauce'),
        ((312,(46,47)), '46 + incendio 47, identificar superficie actual'),
        ((511,(51,)), '51 permanente, perfil funcional'),
        ((511,(52,)), '52 estacional, supervisar lecho y permanencia'),
        ((511,(53,)), '53 esporádico, supervisar lecho y permanencia'),
        ((511,(52,53)), 'permanencias discordantes'),
        ((330,(46,)), '46 con cubierta escasa/no identificada como vegetación'),
        ((511,(46,)), '46 exige cubierta vegetal, no código de agua'),
        ((999,(46,)), 'cubierta desconocida con 46'),
        ((999,(),(6320,)), 'cubierta desconocida + uso de parcela de agua'),
    ]
    result = []
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            result.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            result.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return result


def native_nave_rows():
    """Representative native 27 signatures, all under supervision."""
    scenarios = [
        ((101,(27,)), '27 nave, actividad no declarada'),
        ((101,(27,),(1120,)), '27 nave, contexto agrícola 1120'),
        ((101,(27,),(4200,)), '27 nave, contexto logístico 4200'),
        ((101,(27,),(2310,)), '27 nave, contexto de fabricación 2310'),
        ((101,(27,),(1120,2310)), '27 nave, usos agrícola y de fabricación'),
        ((101,(26,27),(1120,)), '26 abandono + 27 nave, verificar cubierta'),
        ((101,(27,29)), '27 nave + 29 ruinas, verificar cubierta'),
        ((101,(27,28)), '27 nave + 28 obra activa'),
        ((101,(26,27,28)), '26/28 estados contradictorios'),
        ((101,(27,47)), '27 nave e incendio vegetal 47, discordante'),
        ((210,(27,47)), '27 artificial e incendio vegetal sobre cultivo, discordante'),
        ((104,(27,)), '27 con pavimento, no reconstruir EDF'),
        ((111,(27,)), '27 en otras construcciones, verificar cubierta'),
        ((102,(27,)), '27 en zona verde, no convertir en edificación'),
        ((121,(27,)), '27 en SNE, no convertir en edificación'),
        ((122,(27,)), '27 con ZAB, identificar cubierta'),
        ((210,(27,)), '27 artificial sobre cultivo, discordante'),
    ]
    rows = []
    for sig,description in scenarios:
        c = str(sig[0]); label = f'{NAMES[c]}, {description}; supervisar'
        keys = candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows

def native_energy_rows():
    """Conditional profiles for energy use and other fixed constructions."""
    scenarios = [
        ((111,()), 'OCT sin actividad, identificar estructura y suelo'),
        *[((111,(),(u,)), f'OCT + uso energético {u}, no equivale a sellado')
          for u in (2400,2410,2420,2430,2441,2442,2443,2444)],
        ((111,(28,),(2442,)), 'solar en construcción, acreditar obra activa'),
        ((111,(26,),(2442,)), 'solar abandonada, comprobar cubierta actual'),
        ((111,(47,),(2442,)), 'incendio vegetal sobre OCT, discordante'),
        ((111,(26,28),(2442,)), 'estados contradictorios'),
        ((101,(),(2442,)), 'edificio en parcela solar'),
        ((104,(),(2442,)), 'pavimento separado en parcela solar'),
        ((121,(),(2442,)), 'suelo no sellado en parcela solar'),
        ((300,(),(2442,)), 'herbazal separado, no extensión del uso solar'),
        ((320,(),(2441,)), 'matorral separado, no extensión del uso eólico'),
        ((514,(),(2443,)), 'embalse separado, 2443 excluye lámina de agua'),
        ((999,(),(2442,)), 'cubierta desconocida, uso solar insuficiente'),
    ]
    rows = []
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows

def native_vessel_rows():
    """Explicit physical water/structure/waste signatures; no new areas."""
    scenarios = [
        ((106,()), 'vaso sin estado declarado, supervisar agua libre'),
        *[((106,(a,)), f'atributo {a}, verificar lámina libre y fecha')
          for a in (51,52,53,26,29)],
        ((106,(28,)), 'obra activa, justificar construcción'),
        ((106,(51,52)), 'permanencias incompatibles'),
        ((106,(26,28)), 'estados contradictorios'),
        ((106,(47,)), 'incendio vegetal sobre vaso, discordante'),
        ((106,(),(1410,)), 'acuicultura, agua libre no inferida por uso'),
        ((106,(),(4321,)), 'depuración/potabilización, vaso de tratamiento solo si probado'),
        ((106,(),(4331,)), 'parcela de residuos, identificar agua libre o corregir cubierta'),
        ((106,(),(4332,)), 'tratamiento de residuos, no inferir tipo de vaso'),
        ((106,(26,),(4321,)), 'abandono en parcela de depuración, verificar cubierta'),
        ((105,(47,)), 'incendio vegetal sobre piscina, discordante'),
        ((133,()), 'depósito de residuos, perfil funcional 13200'),
        *[((133,(),(u,)), f'uso {u}, no transforma vertido en agua')
          for u in (4321,4322,4331,4332,4340)],
        ((133,(26,)), 'depósito abandonado, comprobar cubierta vigente'),
        ((133,(28,)), 'obra activa'),
        ((133,(47,)), 'incendio vegetal sobre depósito, discordante'),
        ((133,(26,28)), 'estados contradictorios'),
        ((111,(),(4321,)), 'estructura separada de depuración, no lámina libre'),
        ((104,(),(4321,)), 'pavimento separado, no lámina libre'),
        ((999,(),(4321,)), 'desconocido, uso de depuración insuficiente'),
    ]
    rows = []
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows

def native_mining_rows():
    """Explicit mine-cover and parcel context; no inferred restoration fractions."""
    scenarios = [
        ((132,()), 'extracción identificada, correspondencia directa'),
        *[((132,(),(u,)), f'uso extractivo {u}, corroborar actividad y cubierta')
          for u in (1300,1310,1320,1330)],
        ((132,(26,)), 'abandono, identificar cubierta efectiva'),
        ((132,(29,)), 'ruinas, identificar cubierta efectiva'),
        ((132,(28,)), 'obra activa, justificar construcción'),
        ((132,(26,28)), 'estados contradictorios'),
        ((132,(47,)), 'incendio sobre extracción, discordante'),
        ((132,(),(2160,)), 'metalurgia, distinguir uso y superficie extractiva'),
        ((132,(),(2170,)), 'fabricación de minerales no metálicos, verificar actividad'),
        ((132,(26,),(1330,)), 'cantera abandonada pese al uso de parcela'),
        ((132,(),(1330,2170)), 'extracción y fabricación declaradas, verificar componente'),
        *[((133,(),(u,)), f'uso minero {u}, distinguir acopio útil de residuo; supervisar')
          for u in (1300,1310,1320,1330)],
        ((133,(),(1330,4331)), 'extracción y vertido declarados, no inferir acopio útil'),
        ((133,(26,),(1330,)), 'depósito abandonado, revisar cubierta'),
        ((133,(28,),(1330,)), 'obra activa en recinto minero'),
        ((101,(),(1330,)), 'edificio en parcela minera, preparación primaria solo si acreditada'),
        ((104,(),(1330,)), 'pavimento en parcela minera, no trasladar a todo recinto'),
        ((111,(),(1330,)), 'estructura auxiliar, verificar preparación primaria'),
        ((101,(26,),(1330,)), 'edificio abandonado, no proponer extracción activa'),
        ((111,(29,),(1330,)), 'estructura en ruinas, no proponer extracción activa'),
        ((101,(),(1330,2170)), 'edificación, extracción más industria declaradas'),
        ((104,(),(1330,2170)), 'pavimento, extracción más industria declaradas'),
        ((121,(),(1330,)), 'suelo no edificado, no inferir extracción'),
        ((999,(),(1330,)), 'cubierta desconocida, derecho/uso minero insuficiente'),
        ((290,(),(1330,)), 'prado separado, no hereda uso minero; verificar manejo'),
        ((513,(),(1330,)), 'agua separada, no hereda actividad ni prueba abandono'),
        ((514,(),(1330,)), 'embalse separado, no hereda actividad minera'),
    ]
    rows = []
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_wetland_rows():
    """The HUM and HTU source signatures, not reconstructed water fractions."""
    scenarios = [
        ((400,()), 'humedal dulce/salobre sin atributos: verificar estructura y turba'),
        ((412,()), 'turbera identificada: perfil tabular, no almacenamiento'),
        *[((c,(a,)), f'atributo discordante {a}, identificar cubierta; no propuesta')
          for c in (400,412) for a in (46,47,51,52,53,38,40)],
        *[((c,(52,53)), 'regímenes de agua discordantes') for c in (400,412)],
        *[((c,(),(u,)), f'uso de parcela {u}: no acredita drenaje, cubierta ni manejo')
          for c in (400,412) for u in (6310,6320,1330,1110,1200,1410)],
        ((290,(),(6320,)), 'prado separado en parcela con agua, no hereda régimen'),
        ((300,(),(6320,)), 'pastizal separado, no se presume turba'),
        ((312,(),(6310,)), 'frondosa separada, no presume pantano'),
        ((513,(),(6320,)), 'agua separada, no identifica turba'),
        ((999,(),(6310,)), 'cubierta desconocida; no convertir en humedal por uso'),
    ]
    rows = []
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_port_air_rows():
    """Native parcel-usage signatures, no reconstruction of WFS fractions."""
    scenarios = [
        *[((c,(),(u,)), f'uso de parcela {u}: {desc}')
          for u in (4130,4140)
          for c,desc in ((101,'edificio'),(104,'firme'),(111,'otra construcción'),(121,'suelo urbano no sellado'),
                         (122,'zona abierta indefinida'),(102,'verde artificial separado'),(112,'artificial no edificado'),
                         (290,'prado separado'),(300,'pastizal separado'),(140,'vía separada'),(523,'mar separado'))],
        *[((104,(a,),(u,)), f'uso {u}, atributo {a}: verificar estado actual')
          for u in (4130,4140) for a in (26,28,29,47)],
        ((515,(),(4140,)), 'canal artificial separado en puerto'),
        ((104,(),(4130,4140)), 'dos declaraciones de uso; no inferir actividad dominante'),
    ]
    rows=[]
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_urban_rows():
    """Native parcel-use signatures, not measured densities or a WFS split."""
    scenarios = [
        *[((c,(),(5000,)), f'residencial 5000: {desc}')
          for c,desc in ((101,'edificio'),(104,'pavimento'),(111,'otra construcción'),
                         (121,'suelo urbano no sellado'),(122,'zona abierta indefinida'),
                         (102,'jardín separado'),(112,'estructura deportiva separada'),
                         (105,'piscina separada'),(143,'vía separada'),(290,'prado separado'))],
        *[((c,(),(u,)), f'uso {u}: comercio/servicios o alojamiento; verificar unidad')
          for u in (3110,3120,3131,3132,3140) for c in (101,104,121)],
        ((102,(),(3110,)), 'verde separado en parcela comercial'),
        ((104,(),(5000,3110)), 'uso mixto residencial-comercial, no inferir dominancia'),
        *[((104,(a,),(5000,)), f'residencial 5000, atributo {a}; revisar estado')
          for a in (26,28,29,47)],
        ((999,(),(5000,)), 'cubierta desconocida; no deducir urbanización'),
    ]
    rows=[]
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_recreation_rows():
    """Conditional functional analogues, preserving separate native covers."""
    scenarios = [
        *[((c,(),(u,)), f'{label}; comprobar cubierta y unidad')
          for u,label in ((3133,'3133 camping acondicionado'),(3351,'3351 cementerio'),
                          (3421,'3421 parque temático/acuático'),(3422,'3422 ocio comercial/recreativo'),
                          (3431,'3431 golf'),(3432,'3432 instalación deportiva'),
                          (3441,'3441 parque urbano'),(3442,'3442 zona recreativa natural'),
                          (3450,'3450 plaza/bulevar u otro ocio'))
          for c in (101,102,104,112,121)],
        *[((c,(),(u,)), f'uso {u}; cubierta separada, no propagar')
          for u in (3133,3431,3442) for c in (105,143,290,300,310,122)],
        *[((104,(a,),(3133,)), f'camping 3133, estado {a}; revisar')
          for a in (26,28,29,47)],
        ((102,(),(3431,3441)), 'golf/parque: no deducir dominancia'),
        ((999,(),(3133,)), 'cubierta desconocida; no inferir camping'),
    ]
    rows=[]
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows

def native_industry_rows():
    """Document native manufacturing applications without creating subtypes."""
    names = {2000:'producción secundaria genérica',2110:'textiles',2120:'madera',2130:'pasta/papel',
             2140:'refinado/coque',2150:'química',2160:'metalurgia',2170:'productos minerales',
             2180:'caucho/plástico',2190:'otras materias primas',2210:'maquinaria',2220:'vehículos/astilleros',
             2230:'otros pesados',2310:'alimentos/bebidas',2320:'ropa/cuero',2330:'edición/impresión',
             2340:'eléctricos/ópticos',2350:'otros ligeros',2500:'otra industria'}
    assert set(names) == INDUSTRY_USE_CODES
    scenarios = [*((((c,(),(u,)), f'{u} {label}; comprobar cubierta y unidad'))
                   for u,label in names.items() for c in sorted(INDUSTRY_COMPONENTS)),
                 *[((c,(),(u,)), f'{u} {names[u]}; cubierta separada, no propagar')
                   for u in (2170,2220,2310) for c in (102,106,112,132,133,143,200,290,310,515,999,122)],
                 *[((121,(a,),(2170,)),f'2170 transformación y estado {a}; revisar')
                   for a in (26,28,29,47)],
                 ((101,(26,),(2220,)), '2220 abandonado; comprobar estructuras/cubierta actual'),
                 ((101,(27,),(2310,)), '2310 nave; no deducir granja'),
                 ((104,(),(2220,4140)), '2220+4140; actividad portuaria y recinto a justificar')]
    rows=[]
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows

def native_utility_rows():
    """Targeted signatures; no new native class or quantitative fractions."""
    names={4200:'logística independiente',4310:'distribución energía/fluidos',4321:'depuración/potabilización',
           4322:'desalación',4331:'vertido',4332:'tratamiento/reciclaje',4340:'otros servicios'}
    assert set(names)==UTILITY_USE_CODES
    scenarios=[((c,(),(u,)),f'{u} {label}; verificar unidad/cubierta')
               for u,label in names.items() for c in (101,104,111,121,122)]
    scenarios += [((c,(),(u,)),f'{u} {names[u]}; cubierta separada')
                  for u in (4200,4321,4331,4332) for c in (102,133,143,514,999)]
    scenarios += [((c,(a,),(u,)),f'{u} {names[u]}, estado {a}; revisar')
                  for c,u in ((121,4200),(133,4331),(133,4332)) for a in (26,28,29,47)]
    # Signatures already enumerated in vessel review 4.12 stay in that block.
    earlier = {(c,(),(4321,)) for c in (104,111,999)} | {(133,(),(u,)) for u in (4321,4331,4332)}
    rows=[]
    for sig,description in scenarios:
        if sig in earlier:
            continue
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows

def native_community_rows():
    """Targeted native service signatures (parcel use, not seal/cover)."""
    names={3210:'finanzas/seguros',3220:'servicios técnicos/científicos',3230:'información/comunicación',
           3240:'administración/asistencia',3250:'otros servicios profesionales',3310:'administración/defensa',
           3311:'penitenciario',3320:'educación',3330:'sanidad/social',3340:'religioso',
           3350:'otros servicios comunitarios',3410:'cultural',3500:'otros terciarios'}
    assert set(names)==COMMUNITY_USE_CODES
    scenarios=[((c,(),(u,)),f'{u} {label}; verificar unidad/cubierta')
               for u,label in names.items() for c in (101,104,111,121,122)]
    scenarios += [((c,(),(u,)),f'{u} {names[u]}; cubierta separada')
                  for u in (3310,3320,3340,3410) for c in (102,112,143,300,310,514,999)]
    scenarios += [((121,(a,),(u,)),f'{u} {names[u]}, estado {a}; revisar')
                  for u in (3310,3340,3410) for a in (26,28,29,47)]
    rows=[]
    for sig,description in scenarios:
        c=str(sig[0]); label=f'{NAMES[c]}, {description}'
        keys=candidate_keys(sig)
        if not keys:
            rows.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            rows.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return rows


def native_herbaceous_rows():
    """Explicit native fallow, abandonment and crop/regime combinations.
    Labels record the signature, not reconstructed management or WFS attributes.
    """
    scenarios = []
    for c in (200,210):
        for regime in ((),(31,),(32,)):
            scenarios += [((c,tuple(sorted(regime+(37,)))), '37 barbecho'),
                          ((c,regime,(),17),'DA17 barbecho')]
        scenarios += [((c,(32,37),(),2),'37 + DA2 arroz en rotación; verificar'),
                      ((c,(38,),(),1),'38 + DA1 cereal anterior'),
                      ((c,(38,),(),2),'38 + DA2 arroz anterior'),
                      ((c,(37,38)),'37/38 incompatibles'),
                      ((c,(38,),(),17),'38/DA17 incompatibles'),
                      ((c,(37,),(),22),'37/DA22 incompatibles')]
    scenarios += [((210,(31,),(),g),f'DA{g} {CROPS[g]}, secano; analogías')
                  for g in (3,6,7,9)]
    scenarios += [((210,(32,),(),1),'DA1 cereal + 32, comprobar permanencia/gestión'),
                  ((210,(38,)),'38 abandono sin producto conocido (CHE)'),
                  ((200,(38,)),'38 abandono sin producto conocido (CUL)')]
    result=[]
    for sig, description in scenarios:
        c=str(sig[0]); attrs='/'.join(map(str,sig[1])) or 'sin atributo'
        label=f'{NAMES[c]}, {description} ({attrs}); supervisar'
        keys=candidate_keys(sig)
        if not keys:
            result.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            result.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return result

def native_permanent_crop_rows():
    """Active declaration signatures and unresolved woody fallow.
    Examples are not an exhaustive Cartesian product of native attributes.
    """
    scenarios=[]
    for group,cov in PERMANENT.items():
        for attrs in ((),(31,),(32,)):
            scenarios.append(((200,attrs,(),group),f'DA{group} {CROPS[group]}, declaración sobre CUL'))
        scenarios.append(((200,(37,),(),group),f'DA{group} + 37, resolver estado leñoso'))
        scenarios.append(((cov,(37,),(),group),f'DA{group} + 37, resolver estado leñoso'))
    for cov,group in ((222,11),(223,12),(223,13),(224,13)):
        for attrs in ((),(31,),(32,)):
            scenarios.append(((cov,attrs,(),group),f'DA{group} {CROPS[group]}, cubierta explícita'))
    for attrs in ((),(31,),(32,)):
        scenarios.append(((223,attrs),'LFN, especie sin declarar'))
    result=[]
    for sig,description in scenarios:
        c=str(sig[0]); flags='/'.join(map(str,sig[1])) or 'sin atributo'
        label=f'{NAMES[c]}, {description} ({flags}); '+('supervisar' if permanent_crop_review(sig) else 'perfil según cubierta y régimen declarado')
        keys=candidate_keys(sig)
        if not keys:
            result.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            result.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    return result

def native_grass_rows():
    """Targeted native grass-product, status and management signatures."""
    scenarios=[]
    for cov in (200,210,290,300,301,302):
        for attrs in ((),(31,),(32,)):
            scenarios.append(((cov,attrs,(),14),'DA14 pratenses/cespitosas'))
        if cov in GRASS_COVERS:
            scenarios += [((cov,(37,)),'37 discordante con cubierta de pasto'),
                          ((cov,(38,)),'38 abandono; cubierta e historia actual'),
                          ((cov,(),(),17),'DA17 barbecho discordante'),
                          ((cov,(),(),22),'DA22 abandono; cubierta e historia actual')]
    scenarios += [((200,(37,),(),14),'DA14 y 37, rotación si se acredita'),
                  ((200,(38,),(),14),'DA14 y 38, uso anterior insuficiente para decidir'),
                  ((280,(),(),14),'DA14 y huerta discordantes')]
    result=[]
    for sig,description in scenarios:
        c=str(sig[0]); flags='/'.join(map(str,sig[1])) or 'sin atributo'
        label=f'{NAMES[c]}, {description} ({flags}); supervisar'
        keys=candidate_keys(sig)
        if not keys:
            result.append([c,label,'—','—','Sin propuesta; identificar cubierta',*(None,)*8,'—'])
        for k in keys:
            r=RULES[k]
            result.append([c,label,k,r.code,r.label,*r.flat.values,*r.steep.values,r.steep.tillage])
    r=RULES['23100-arbolados']
    result.append(['290','Prados, sin atributos; arbolado acreditado (4.24)',r.key,r.code,r.label,
                   *r.flat.values,*r.steep.values,r.steep.tillage])
    # Add newly available wooded-meadow subtype to previously exported
    # context signatures, without duplicating their unmodified profiles.
    for generator in (native_abandoned_woody_rows,native_protected_rows,native_special_crop_rows,
        native_forest_rows,native_multifunction_rows,native_rural_rows,native_road_rows,
        native_channel_rows,native_nave_rows,native_energy_rows,native_vessel_rows,native_mining_rows,
        native_wetland_rows,native_port_air_rows,native_urban_rows,native_recreation_rows,
        native_industry_rows,native_utility_rows,native_community_rows,native_herbaceous_rows,
        native_permanent_crop_rows):
        for row in generator():
            if row[0]=='290' and row[2]=='23100-arbolados':
                result.append(row)
    return result
