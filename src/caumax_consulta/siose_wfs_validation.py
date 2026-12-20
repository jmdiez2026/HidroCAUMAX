"""Documentary hydrological review of every WFS CODIIGE land-cover class.

Rules use SNCZI Appendix II, table 2 (not a new calibrated P0 model). Ranges
are enumerations of catalogued possibilities, not confidence intervals.
IDEE Guide v2.4 (2018), Annex B; Copernicus CLC nomenclature guidelines.
"""
from .siose_wfs import CATALOG, tagged, candidate_rules, default_rule, profile_status

# Original synthesis for each class: applicability, distinguishing evidence.
# CLC references are family identifiers in the Copernicus nomenclature.
AUDIT = {
111: ('111,112', '11100 provisional: tejido residencial continuo y >80 % de sellado real; 11200 si tejido discontinuo y 30–80 %. Casco no cuantifica sellado. Toda alternativa requiere evidencia.', 'Verificar sellado de suelo bajo copas, actividad, geometría y fecha. CLC2018 111/112 no decide automáticamente ni mide drenaje conectado.'),
112: ('111,112', '11200 provisional: tejido residencial discontinuo y 30–80 % de sellado; 11100 solo con tejido residencial continuo y >80 %. Ensanche no resuelve umbral. Alternativas justificadas.', 'Ortofoto de fecha pertinente o HRL validado en geometría, cobertura y atributo; HRL 2018 no es una observación 2017. CLC2018 solo contexto.'),
113: ('111,112', '11200/11210/11220 españoles comparten P₀. 11210/11220 de Urban Atlas son clases de densidad distintas. 11100 solo con tejido residencial continuo y >80 %. Toda alternativa requiere justificación.', 'Verificar actividad, estructura y sellado real, geometría, fecha y fuente. No equiparar coberturas de copas, porcentajes de sellado y conectividad. CLC2018 no distingue subtipos españoles.'),
114: ('141', '14100 para verde urbano funcional, no superficie homogénea permeable. Parque en núcleo/contiguo frente a parque recreativo exterior CLC142; toda alternativa requiere justificación.', 'Verificar unidad, ubicación urbana, actividad, cubierta, geometría y fecha. No inferir riego, compactación, drenaje ni sellado; separar cubiertas identificadas.'),
121: ('121,512', '12100-granjas provisional para recintos agrícolas/ganaderos. 12100 industrial/comercial exige justificación. No es SNE nativo. Separar agua de piscifactoría solo con geometría o fracción identificada.', 'Actividad, cubierta, sellado, drenaje, fecha y fuente. CLC 121 no decide fila ni porcentajes; currentUse catastral resume uso dominante de parcela, no actividad de cada nave. WFS no recupera 27.'),
122: ('121,211,324', '12100 provisional para instalaciones forestales, sin bosque anexo. 12120 y 21100-viveros requieren justificación. El 122 nativo ZAB no identifica instalación.', 'CLC 211 no basta. Comprobar actividad, riego, sustrato, sellado, drenaje, geometría y fecha. Cero de vivero SNCZI histórico.'),
123: ('131,132', '13100 provisional para extracción, preparación primaria y acopio útil asociado. 13200 solo estéril/residuo. CLC 131 excluye canchal natural, vertidos y restauración. Actividad industrial independiente o hueco inundado en desuso: elección manual con evidencia, no candidatura automática.', 'Distinguir producto y residuo, actividad efectiva, cubierta, estado, geometría, fecha y fuente. Derecho minero/plan de restauración no mide superficie activa/rehabilitada. CLC2018 no acredita fracciones.'),
130: ('121 (123 solo revisión manual)', '12110 inicial provisional; 130 incluye reparación, acopio y distribución, no solo transformación. 12100 general con unidad industrial/comercial acreditada. Astilleros portuarios, obra o reconversión tras abandono requieren revisión manual, no inferencia de 130.', 'Verificar actividad, cubierta, extensión, estado, geometría y fecha. No inferir 27, fracción sellada, drenaje ni subconjunto de uso de CLC121, HRL o Catastro. Toda alternativa exige justificación.'),
140: ('121,141,142', '12120 inicial provisional para equipamiento/comercio; 14100 verde urbano; 14210 golf acreditado; 14220 recintos deportivos, culturales o religiosos acreditados. 14200 genérico no demuestra golf. No equiparar administración, museo, monasterio o recinto militar por uso.', 'Verificar actividad, ubicación urbana, límite funcional, suelo, firme, drenaje y fecha. Camping acondicionado no acampada natural; maniobras militares según cubierta real, no CLC121. UA2018 12100 no separa equipamiento/industria ni acredita sello efectivo. CLC2018 solo contexto.'),
150: ('112,212,241,242', '21210 hipótesis herbácea; 24120 requiere asociación anual/permanente; 24223 un mosaico regado. 11200/11210/11220 requieren tejido residencial y sellado 30–80 %. No contar invernaderos como edificios residenciales.', 'Justificar toda alternativa: composición, disposición, sellado, riego, laboreo, fecha y geometría. No asignar fracciones por CLC2018.'),
161: ('122', '12200 provisional (1 mm A–D), no impermeabilidad medida. 12210 autopista/autovía y 12220 complejo ferroviario con justificación. 140/142/143/144 nativos no aseguran sellado; 144 no equivale a 33300.', 'Tipo de vía, firme, cubierta, compactación, drenaje, geometría y fecha. CLC2018 solo contexto; BTN/IGR lineal no prueba superficie o fracción sellada.'),
162: ('123', '12300 funcional, incluso carga no sellada y dársenas generalizadas. DEUP no prueba cubierta ni sellado. No inferir agua ni transformar industria independiente en puerto.', 'Alternativas solo justificadas: actividad, cubierta, geometría/fracción original y fecha; conservar mosaicos WFS.'),
163: ('121,124,142', '12400 para aeropuerto con pista sellada y terrenos asociados; abandonado solo si estructuras conservadas sin otro uso reconocible. Pista no sellada: 142 deportiva/agrícola/forestal o 121 militar; alternativas condicionadas.', 'Fuente y fecha, firme, actividad, estado, geometría; AIP actual no acredita 2017. Toda alternativa a 12400 exige justificación.'),
171: ('121', '12120 provisional para servicio técnico; 12100/12110 requieren justificación (12110 si complejo productor industrial). Incluye depuración, potabilización y desalación; distinguir estructura, agua libre y vaso biológico. Panel solar no mide suelo sellado; no deducir fracciones.', 'Actividad, geometría y fecha, suelo bajo paneles, vegetación, pavimento, drenaje. CLC121/HRL IMD solo contexto; EDAR Q2017 son puntos activos a 31/12/2016, no perímetro ni cubierta 2017.'),
172: ('121,132,512', '13200 provisional para vertido sólido/líquido. 12120 solo corrección documentada de tratamiento/reciclaje; CODIIGE172 define vertido, CLC132 excluye reciclaje, lagunas biológicas y restauración. CLC512 no acredita agua libre.', 'Verificar residuo, actividad, estado, cubierta, geometría y fecha. Clausura no identifica cubierta superficial ni red de drenaje. No deducir fracciones ni cero.'),
210: ('211,212,213,242', '21100-cereales-R hipótesis inicial; barbecho rotacional no es abandono. 21210 exige infraestructura de riego permanente; 21300 arroz; 24230 mosaico de ambos regímenes. Toda alternativa justificada. Viveros CODIIGE 122.', 'CLC2018/SIGPAC son indicios; verificar campaña 2017, geometría, cobertura, cultivo, régimen, estado y laboreo. ESPACIO SiAR 2016–17 aporta indicios históricos, no laboreo ni abandono. DA31/33 nativos no identifican por sí solos la fila cereal/hortaliza.'),
220: ('211,212,221,222,223', 'Supervisión obligatoria. CODIIGE incluye cultivos leñosos forzados. 21220 histórico = 0 mm; no inferir cubierta total. 211/212 o 22x solo con cubierta y cultivo efectivos documentados. 2018: valores distintos y ponderación por superficie.', 'Material, porcentaje cubierto, captación y drenaje, cultivo, geometría, fecha y fuente. No extender el cero a suelo descubierto.'),
231: ('222', '22221 provisional para cítricos; 22210 solo con secano acreditado. Toda alternativa justificada. Tras abandono, solo mantener el perfil si conserva estructura; supervisar cubierta actual.', 'Régimen hídrico real, estructura, fecha y fuente; no inferir por especie.'),
232: ('222,311', '22210 provisional; 22220 si regadío acreditado sin subtipo, 22223 otros frutales regados, 22222 tropicales si especie identificada. Toda alternativa justificada. Copernicus excluye algarrobo de 222; 31100 solo con especie y estructura de frondosa espesa acreditadas. Tras abandono revisar cubierta.', 'Especie, régimen, cubierta, geometría, fecha y fuente; CLC2018 311 no prueba 31100. MAPA: detalle obligatorio de cultivar desde 2019, no evidencia retrospectiva 2017.'),
233: ('221', '22100/22110/22120 comparten P₀. No inferir régimen ni manejo. CLC 221 admite abandono reciente con alineación conservada.', 'Comprobar estructura, estado y fecha; una cubierta de calles o un cambio de uso no se deduce del CODIIGE.'),
234: ('223', '22300/22310/22320 comparten P₀. No inferir régimen ni manejo. CLC 223 excluye olivares abandonados (323 o 322 en norte ibérico).', 'Comprobar estado, formación actual, geometría y fecha; no traducir abandono en labor herbácea.'),
235: ('211,212,222', '22200 hipótesis genérica; CLC 222 incluye industriales permanentes. CLC 211 admite lavanda/aromáticas y arbustos bajos cultivados; 21100/21210 son analogías condicionadas, no frutal por defecto. No confundir 241 nativo con CLC 24100.', 'Todas las alternativas requieren especie, estructura, suelo entre filas, régimen, laboreo, geometría, fecha y fuente. No inferir madera ni matorral natural.'),
236: ('221,222,223,242', '24212/24222 solo con mosaico compatible y régimen acreditado; 24230 si coexisten ambos y se justifica laboreo. En asociación indivisible, 22x solo con composición/dominancia acreditadas. Abandono requiere revisar cubierta.', 'Composición y disposición, régimen, laboreo, geometría y fecha. CLC2018 no acredita fracciones ni asociación; no dividir 50/50.'),
240: ('231,243', '23100 prado permanente; 23100-arbolados y 24330 si arbolado/mosaico real acreditado. Mismo P₀ histórico; toda alternativa requiere nota. No deducir riego ni pastoreo.', 'Confirmar permanencia y manejo, geometría, fecha, fuente. HRL GRA/HER/GRAME/GRAMD 2017 (10 m) solo contexto de cubierta/siega; no acredita rotación, riego o laboreo R/N por sí solo.'),
250: ('241,242', '24211/24221 anual con pradera; 24213/24223 anual con permanente en mosaico; 24110/24120 asociación en una misma parcela. 24230 solo aproxima si falta composición o se mezclan regímenes.', 'Régimen, cultivo anual/prados/permanentes y asociación frente a mosaico.'),
260: ('243,244', '24310 secano natural, 24320 regadío natural, 24330 prados con vegetación natural, 24400/24410/24420 si sistema agroforestal o dehesa. No asumir que toda mezcla es dehesa.', 'Fracción natural, cultivo y estructura agro-silvo-pastoral.'),
311: ('311,324', '31100 provisional; 31130 otras frondosas de plantación y 31150 galería; 32410/claras requieren distinguir corta o regeneración de bosque consolidado. La producción de madera no es cultivo 235.', 'CODIIGE: FCC ≥10 %, altura potencial 5 m; CLC: altura actual 5 m, FCC >30 % o 500 pies/ha, dominancia >75 %. Revisar fase, cubierta y fecha; MFE/CLC2018 solo contexto.'),
312: ('312,324', '31200/31210/31220 tienen mismo P₀ en coníferas consolidadas; la clase admite poco arbolado. 32420 o claras si es transición, corta o regeneración.', 'Altura, FCC, sotobosque, restos, fecha y geometría; 31200 provisional. MFE/CLC2018 solo contexto; no prueban fase de corta.'),
313: ('313,324', '31300 bosque mixto sin predominio suficiente de una sola clase de hoja; 32430 o claras si es vegetación de transición o bosque abierto.', 'Altura, FCC, dominancia, regeneración, fecha y geometría; 31300 provisional. MFE/CLC2018 solo contexto.'),
320: ('321,333', '32100 es hipótesis genérica; 32111/32121 templado-oceánicos, 32112/32122 mediterráneos; alpino o aluvial si procede. 33300 solo si vegetación total escasa (CLC 333: 10–50 %) sobre suelo naturalmente desnudo.', 'Justificar bioclima, piso supraforestal, condición aluvial, cubierta y gestión en fecha compatible. CLC2018 y HRL 2017 solo contexto de cubierta; no acreditan bioclima, pastoreo, riego ni prado mantenido.'),
330: ('322,323,333', '32300 hipótesis; 32311 denso, 32312 abierto; 32210 mesófilo húmedo; 32220 fayal-brezal y 32320 xerófilo macaronésicos. 33300 solo si cubierta vegetal total escasa (10–50 %), no por escasez de arbustos.', 'Justificar formación, bioclima, cobertura arbustiva y vegetal total, geometría y fecha. CLC2018 solo contexto; excluir transición forestal y otros procesos.'),
340: ('321,322,323,324,333', '32400 es solo una aproximación cuando predomina arbolado/matorral en transición. Si predomina herbazal, matorral sin arbolado o suelo desnudo, elegir su familia o ponderar fracciones observadas.', 'Fracciones y estructura de la vegetación; no inventar porcentajes internos de un mosaico agregado.'),
351: ('331', '33110: 152 mm tabulados para arenales y dunas. No usar CLC 331 para inferir este perfil.', 'Verificar depósito arenoso, continuidad y contexto geomorfológico.'),
352: ('331,332', '33200 provisional. CLC 331 no acredita 33120. Confirmar roquedo, canchal o rambla y edad cuaternaria de lava.', 'Litología y geomorfología. La roca fracturada no define grupo hidrológico. Justificar subtipo y fecha.'),
353: ('334,324,333', '33400 si incendio reciente y quemado identificable; otras familias solo tras recuperación observada. La fecha 2017 no demuestra el estado actual.', 'Incendio fechado, severidad, regeneración y cubierta actual; supervisión obligatoria.'),
354: ('331,333', '33300 provisional. No inferir rambla o cárcava de CLC 331/333. Distinguir xeroestepa, alta montaña y erosión activa. Revisar 352 si predomina roca. SNE/ZAB urbanos no identifican suelo natural desnudo.', 'Cubierta vegetal, sustrato, erosión, relieve y cauce. Comprobar fecha y área.'),
411: ('411,324', '41100 provisional. CLC 324 no demuestra el subtipo pantanoso. Toda alternativa exige justificación; no deducir marisma, turba ni prado de un solape.', 'Fecha, cobertura/estructura leñosa, régimen de inundación, geometría, fuente. SNCZI imprime 41000; motor 41100.'),
412: ('412', '41200 turbera y prado turboso; perfil único catalogado, no almacenamiento disponible. Toda alternativa requiere evidencia: turba drenada, extracción abandonada con sucesión o bosque no se deducen de humedad.', 'Confirmar sustrato, cubierta, espesor cuando proceda, alteración, geometría, fecha y fuente. Nivel freático fuera de la equivalencia tabular.'),
413: ('421', '42100 para marisma litoral. Si solo hay inundación fluvial, revisar humedal interior 41100. Ambos dan 2 mm.', 'Conexión marina, mareas y vegetación.'),
414: ('422', '42200 para salina de evaporación activa o en abandono reciente. El 423 nativo incluye minas.', 'Fecha, diques, balsas y recolonización. Verificar el uso actual tras un abandono prolongado.'),
511: ('511', '51110 cauce natural y 51120 canal tienen P₀ histórico cero. CODIIGE admite caudal constante, estacional y esporádico. Ese perfil no acredita agua permanente ni ausencia de pérdidas de transmisión.', 'WFS no reconstruye 46/52/53 nativos. Verificar cauce, vegetación de ribera, superficie, lecho y fecha; eje lineal no mide área.'),
512: ('512,521', '51210 lago/laguna continental y 52100 laguna costera comparten P₀ cero.', 'Verificar origen, mareas y conexión con el mar, aunque sea intermitente.'),
513: ('512', '51220 para embalse. El 51120 de la errata histórica se reserva para canales. P₀ cero no implica salida.', 'Identificar vaso y gestión de almacenamiento.'),
514: ('511,512', '51220 y 51210 como analogías para agua libre. 51120 para un canal identificado. No inferir un embalse. En piscinas/balsas, verificar agua y fecha sin extender el perfil al vaso seco, cubierto o recinto.', 'El uso acuícola no mide agua libre. Separar obras y taludes solo con geometría o fracción declarada; el cero no modela almacenamiento ni desagüe.'),
515: ('523', '52300 mar, cero tabulado. No es una superficie terrestre generadora de escorrentía del proyecto.', 'Revisar máscara de divisoria litoral.'),
516: ('335', '33500 glaciar/nieve permanente, cero tabulado. Fusión y almacenamiento nival precisan un modelo distinto.', 'Distinguir nieve temporal; el P₀ no es un modelo de deshielo.'),
}


def profile_ranges(code):
    """Eight pairs (A..D for <3 %, then A..D for ≥3 %)."""
    from .siose_ar import RULES
    profiles = [RULES[k].flat.values + RULES[k].steep.values
                for k in candidate_rules(tagged(code))]
    if not profiles:
        return ()
    return tuple((min(v[i] for v in profiles), max(v[i] for v in profiles)) for i in range(8))


def tooltip(code):
    categories, explanation, evidence = AUDIT[code]
    ranges = profile_ranges(code)
    fmt = lambda pairs: ' / '.join(str(lo) if lo == hi else f'{lo}–{hi}' for lo,hi in pairs)
    return (f'Familia CLC: {categories}\n{explanation}\nComprobar: {evidence}\n'
            f'P₀ entre candidatos (mm; A/B/C/D):\n<3 %: {fmt(ranges[:4])}\n≥3 %: {fmt(ranges[4:])}')


def rows():
    """Audit records for the UI, manuals and regression tests."""
    result = []
    for c, (label, _) in sorted(CATALOG.items()):
        categories, guidance, evidence = AUDIT[c]
        ranges = profile_ranges(c)
        result.append([str(c), label, categories, default_rule(tagged(c)),
                       {'stable':'Perfil coincidente', 'provisional':'Condicionada',
                        'required':'Supervisión obligatoria'}[profile_status(tagged(c))],
                       *[str(lo) if lo == hi else f'{lo}–{hi}' for lo,hi in ranges],
                       guidance, evidence])
    return result
