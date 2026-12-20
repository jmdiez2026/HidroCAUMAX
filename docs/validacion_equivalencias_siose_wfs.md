# Validación documental de la equivalencia SIOSE AR — CLC — SNCZI

**HidroCAUMAX · matriz v3 iniciada en 1.0.192; revisión 19/12/2026 sobre 1.0.227.**

La fuente WFS INSPIRE proporciona el código CODIIGE de cada componente y su porcentaje en el mosaico. Se comprueba cada clase de cubierta frente a las definiciones IDEE y CLC internacionales; se conservan las filas y valores de P₀ básico de la tabla 2 del anejo II de la Guía SNCZI. La equivalencia de un código es distinta de la determinación de un grupo hidrológico del suelo. No se modifica la clasificación A–D en esta revisión.

## Evidencia y jerarquía

1. **[IDEE, Guía CODIIGE-CT v2.4 (2018), anexo B](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf).** Define los 46 códigos de entrada. No deben confundirse con los códigos de cobertura nativos SIOSE AR.
2. **[Copernicus, nomenclatura CLC y criterios de interpretación](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/).** Contempla 44 clases de nivel 3; la clasificación española CLC2000 contiene detalle adicional. Una coincidencia de familia no identifica automáticamente el subtipo SNCZI a cinco cifras.
3. **[MITECO, Guía SNCZI, anejo II, tabla 2, pp. 290–294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf)** y **[Norma 5.2-IC](https://www.boe.es/eli/es/o/2016/02/15/fom298/dof/spa/pdf)**: fuente de los perfiles P₀ por pendiente y grupo. No se promedian tablas normativas diferentes.
4. **[IGME, Estudio de la peligrosidad por inundaciones en el Pla de Sant Jordi (Mallorca), tabla 8 y tabla 9](https://info.igme.es/SidPDF/166000/799/166799_0000002.pdf#page=105).** Contraste independiente y local SIOSE–CLC2000. Corrobora familias como infraestructura, industria, cultivos y humedales. No valida universalmente las equivalencias de SIOSE AR WFS ni es la fuente de valores digitales P₀ del motor. Por ejemplo, la playa del estudio local recibe 15 mm, mientras que la fila 33110 de la tabla SNCZI objetivo contiene 152 mm. No se sustituye el valor SNCZI. Se evita generalizar asociaciones locales de ensanches, matorrales y frutales.
5. **[IGN, tablas de coberturas, usos y atributos SIOSE](https://www.siose.es/documents/d/guest/tablas_coberturas_usos_atributos).** La relación con códigos nativos es de posibilidades semánticas, no una inversión única de CODIIGE. **[SIOSE2CN](https://github.com/pedroiba94/SIOSE2CN/blob/main/data/master_lookup.csv)** proporciona otro método de contraste; sus hipótesis de regadío y valores de CN/P₀ no se importan automáticamente.
6. Fuentes complementarias para una decisión verificable: [SIGPAC](https://sigpac.mapa.gob.es/fega/visor/), [Mapa Forestal de España](https://www.miteco.gob.es/es/biodiversidad/servicios/banco-datos-naturaleza/informacion-disponible/mfe.html), [Copernicus HRL imperviousness](https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness) y ortofoto PNOA. Se proponen como evidencias, no como cruces automáticos ya implementados. Compatibilizar fechas del dato; la muestra WFS archivada tiene fecha de observación de 2016, aunque la serie se denomine 2017.

## Principios de decisión

- **15 clases con perfil P₀ coincidente** entre candidatos enumerados; **29 condicionadas** y **2 de supervisión obligatoria** (invernadero e incendio). Se enumeran 203 reglas tras las revisiones (incluida industria 130 el 20/12/2026), de transporte, minería, vegetación, frutales, asociaciones leñosas, huertas, invernaderos y cultivos industriales/aromáticos de 19/12/2026. La coincidencia del vector de ocho valores no implica coincidencia cartográfica exacta.
- El WFS no revela necesariamente riego, laboreo, densidad de copa ni sellado. No se deduce uno de estos atributos de un código general. Se muestran condiciones y amplitud de P₀ de las alternativas para que el usuario decida explícitamente. Códigos desconocidos exigen decisión justificada o no se calcula.
- No se confunde una huerta con asentamientos dispersos con una urbanización ni todo bosque CODIIGE con bosque denso CLC. El catálogo distingue superficies agrícolas, estructuras mixtas, usos artificiales y recuperación de incendios. Las diferencias de sellado, regadío, cubierta vegetal o laboreo pueden ser decisivas.
- Los perfiles y rangos son de la tabla elegida; no son intervalos estadísticos ni mediciones de infiltración, y no reemplazan el contraste hidrológico. No se modifica el modelo de grupos. La validación empírica con cuencas reales y el ráster MITECO se aplaza por petición del usuario.

## Matriz de revisión de 46 clases
Orden de P₀ en los rangos: A / B / C / D, mm. «Inicial» indica una hipótesis; no una homologación automática.

### 111 · Casco

- Familias CLC: 111,112. Inicial: 11100. Estado: Condicionada.
- Alternativas SNCZI: 11100, 11200.
- P₀ <3 %: 1–24 / 1–14 / 1–8 / 1–6; ≥3 %: 1–24 / 1–14 / 1–8 / 1–6.
- Decisión: 11100 solo si el recinto presenta tejido residencial continuo y más del 80 % de sellado. 11200 si el sellado está entre 30 y 80 %. Casco describe morfología, no ese porcentaje.
- Evidencia: Medir el sellado en la geometría y fecha del WFS. CLC2018 111/112 es un indicio 1:100.000 y no decide automáticamente.

### 112 · Ensanche

- Familias CLC: 111,112. Inicial: 11200. Estado: Condicionada.
- Alternativas SNCZI: 11200, 11100.
- P₀ <3 %: 1–24 / 1–14 / 1–8 / 1–6; ≥3 %: 1–24 / 1–14 / 1–8 / 1–6.
- Decisión: 11200 si el recinto presenta tejido residencial discontinuo y 30–80 % de sellado. 11100 solo si supera el 80 %. La trama regular de ensanche no resuelve el umbral.
- Evidencia: Medir el sellado en la geometría y fecha del WFS. Ortofoto o HRL 2018 compatible. CLC2018 se conserva como contexto.

### 113 · Discontinuo

- Familias CLC: 111,112. Inicial: 11200. Estado: Condicionada.
- Alternativas SNCZI: 11200, 11210, 11220, 11100.
- P₀ <3 %: 1–24 / 1–14 / 1–8 / 1–6; ≥3 %: 1–24 / 1–14 / 1–8 / 1–6.
- Decisión: 11200/11210/11220 comparten P₀ y requieren tejido residencial discontinuo con 30–80 % de sellado. 11100 solo si supera el 80 %. La separación del núcleo no fija el sellado.
- Evidencia: Medir el sellado en la geometría y fecha del WFS. CLC2018 no distingue los subtipos españoles ni decide el cambio a 11100.

### 114 · Zona verde urbana

- Familias CLC: 141. Inicial: 14100. Estado: Perfil coincidente.
- Alternativas SNCZI: 14100.
- P₀ <3 %: 53 / 23 / 14 / 10; ≥3 %: 53 / 23 / 14 / 10.
- Decisión: 14100 para jardín urbano funcional con vegetación gestionada y elementos asociados. No equivale a todo recinto deportivo ni a una superficie homogénea permeable.
- Evidencia: Verificar uso, límites, caminos, agua y compactación; separar cubiertas identificadas, sin deducir riego ni sellado. El 102 nativo incluye césped de golf: 14210 solo para campo acreditado, no automáticamente desde CODIIGE 114.

### 121 · Instalación agrícola o ganadera

- Familias CLC: 121,512. Inicial: 12100-granjas. Estado: Condicionada.
- Alternativas SNCZI: 12100-granjas, 12100.
- P₀ <3 %: 6–24 / 4–14 / 3–8 / 3–6; ≥3 %: 6–24 / 4–14 / 3–8 / 3–6.
- Decisión: 12100-granjas para granjas con patios. 12100 si procede el perfil industrial o comercial. Separar agua de piscifactoría solo si se identifica.
- Evidencia: Comprobar uso, sellado y agua. CLC 121 por sí solo no decide la fila.

### 122 · Instalación forestal

- Familias CLC: 121,211,324. Inicial: 12100. Estado: Condicionada.
- Alternativas SNCZI: 12100, 12120, 21100-viveros.
- P₀ <3 %: 0–6 / 0–4 / 0–3 / 0–3; ≥3 %: 0–6 / 0–4 / 0–3 / 0–3.
- Decisión: 12100/12120 para instalaciones forestales, sin el bosque anexo. 21100-viveros exige justificar un vivero de secano.
- Evidencia: CLC 211 no basta. Comprobar uso, fecha y riego. El cero es del SNCZI histórico.

### 123 · Extracción minera

- Familias CLC: 131,132. Inicial: 13100. Estado: Condicionada.
- Alternativas SNCZI: 13100, 13200.
- P₀ <3 %: 16–20 / 9–11 / 6–8 / 5–6; ≥3 %: 16–20 / 9–11 / 6–8 / 5–6.
- Decisión: CODIIGE incluye extracción, tratamiento primario y depósitos. 13100 para recinto extractivo; 13200 únicamente para depósito de estériles identificado. CLC 131 excluye canchal natural, vertido y cubierta restaurada.
- Evidencia: Fuente, fecha y geometría del depósito. CLC2018 132 no lo demuestra por sí solo; no inferir agua ni restauración.

### 130 · Industrial

- Familias CLC: 121. Inicial: 12110. Estado: Perfil coincidente.
- Alternativas SNCZI: 12110.
- P₀ <3 %: 12 / 7 / 5 / 4; ≥3 %: 12 / 7 / 5 / 4.
- Decisión: 12110 es la fila específica de uso industrial. 12100 es general; no una alternativa temática si está identificado el uso industrial. CLC 121 incluye zonas verdes y superficies no selladas asociadas.
- Evidencia: Verificar cubierta, extensión y fecha, especialmente instalaciones abandonadas. No deducir fracción sellada ni conectividad del código.

### 140 · Servicio dotacional

- Familias CLC: 121,141,142. Inicial: 12120. Estado: Condicionada.
- Alternativas SNCZI: 12120, 14200, 14210, 14220, 14100.
- P₀ <3 %: 6–79 / 4–32 / 3–18 / 3–13; ≥3 %: 6–79 / 4–32 / 3–18 / 3–13.
- Decisión: 12120 para equipamiento; 14100 para jardín urbano; 14210 para golf y 14220 para otro recinto deportivo/recreativo. 14200 es general, no demuestra golf.
- Evidencia: Verificar actividad, límite funcional y superficies en fecha compatible. CLC2018 solo como contexto.

### 150 · Asentamiento agrícola y huerta

- Familias CLC: 112,212,241,242. Inicial: 21210-R. Estado: Condicionada.
- Alternativas SNCZI: 21210-R, 21210-N, 24223, 24120, 11200, 11210, 11220.
- P₀ <3 %: 24–106 / 14–48 / 8–22 / 6–15; ≥3 %: 24–75 / 14–33 / 8–18 / 6–14.
- Decisión: 21210 hipótesis herbácea; 24120 requiere asociación anual/permanente; 24223 un mosaico regado. 11200/11210/11220 requieren tejido residencial y sellado 30–80 %. No contar invernaderos como edificios residenciales.
- Evidencia: Justificar toda alternativa: composición, disposición, sellado, riego, laboreo, fecha y geometría. No asignar fracciones por CLC2018.

### 161 · Red viaria o ferroviaria

- Familias CLC: 122. Inicial: 12200. Estado: Condicionada.
- Alternativas SNCZI: 12200, 12210, 12220.
- P₀ <3 %: 1–12 / 1–7 / 1–5 / 1–4; ≥3 %: 1–12 / 1–7 / 1–5 / 1–4.
- Decisión: 12200 para vía lineal; 12210 para autopista/autovía; 12220 solo complejo ferroviario. SIOSE nativo 4121 distingue vía de 4122 infraestructura. CLC 122 no discrimina.
- Evidencia: Geometría, función, firme y terrenos asociados. No inferir sellado total; separar caminos/sendas sin tratamiento solo con evidencia.

### 162 · Puerto

- Familias CLC: 123. Inicial: 12300. Estado: Perfil coincidente.
- Alternativas SNCZI: 12300.
- P₀ <3 %: 1 / 1 / 1 / 1; ≥3 %: 1 / 1 / 1 / 1.
- Decisión: 12300 para recinto portuario funcional. CLC 123 puede incluir dársenas por generalización. No asignar cero al recinto ni inferir la fracción de agua.
- Evidencia: Separar agua identificada por geometría/fracción original y fecha; conservar mosaicos WFS.

### 163 · Aeropuerto

- Familias CLC: 121,124,142. Inicial: 12400. Estado: Condicionada.
- Alternativas SNCZI: 12400, 14200, 14220, 12100.
- P₀ <3 %: 6–79 / 4–32 / 3–18 / 3–13; ≥3 %: 6–79 / 4–32 / 3–18 / 3–13.
- Decisión: 12400 para aeropuerto con pista sellada y terrenos asociados. Pista no sellada: CLC 142 deportiva/agrícola o 121 militar; 14200/14220 y 12100 son perfiles condicionados, no equivalencias automáticas.
- Evidencia: Fuente, fecha, pista sellada o no, actividad y límite del recinto. Toda alternativa a 12400 exige justificación.

### 171 · Infraestructura de suministro

- Familias CLC: 121. Inicial: 12120. Estado: Condicionada.
- Alternativas SNCZI: 12120, 12100, 12110.
- P₀ <3 %: 6–12 / 4–7 / 3–5 / 3–4; ≥3 %: 6–12 / 4–7 / 3–5 / 3–4.
- Decisión: 12120 provisional para servicios técnicos (incluye depuradoras, potabilizadoras, desalinizadoras y suministro energético); 12100 industrial/comercial y 12110 condicionados, este último si se acredita complejo productor industrial. Toda alternativa al inicial requiere nota específica aunque el P₀ coincida. No equivale a sellado total.
- Evidencia: Actividad, perímetro, pavimento, suelo bajo paneles, vegetación, compactación, drenaje y agua separados; verificar geometría y fecha. CLC 121 no discrimina perfiles SNCZI y HRL IMD incluye parques solares abiertos, por lo que tampoco prueba el sellado efectivo del suelo. EDAR Q2017 es un inventario de puntos activos a 31/12/2016, no perímetro ni cubierta 2017. No reconstruir fracciones ni sustituir la tabla histórica. Véase [registro acumulativo](registro_equivalencias_siose.md).

### 172 · Infraestructura de residuos

- Familias CLC: 121,132,512. Inicial: 13200. Estado: Condicionada.
- Alternativas SNCZI: 13200, 12120.
- P₀ <3 %: 6–20 / 4–11 / 3–8 / 3–6; ≥3 %: 6–20 / 4–11 / 3–8 / 3–6.
- Decisión: 13200 provisional para vertido sólido/líquido; 12120 solo corrección supervisada de tratamiento/reciclaje. CODIIGE 172 define vertido; CLC132 excluye el reciclaje, lagunas biológicas y restauración. CLC512 no acredita agua libre.
- Evidencia: Verificar actividad, cubierta, estado, geometría y fecha, sin suponer cubierta superficial al clausurar. No asignar cero a una balsa de residuos. Véase registro 4.18.

### 210 · Cultivo herbáceo

- Familias CLC: 211,212,213,242. Inicial: 21100-cereales-R. Estado: Condicionada.
- Alternativas SNCZI: 21100-cereales-R, 21100-cereales-N, 21100-hortalizas-R, 21100-hortalizas-N, 21100-abandonadas, 21210-R, 21210-N, 21300, 24230-R, 24230-N.
- P₀ <3 %: 20–47 / 14–25 / 11–16 / 8–13; ≥3 %: 16–47 / 10–25 / 7–16 / 5–13.
- Decisión: 21100-cereales-R hipótesis inicial; barbecho rotacional no es abandono. 21210 exige infraestructura de riego permanente; 21300 arroz; 24230 mosaico de ambos regímenes. Toda alternativa justificada. Viveros CODIIGE 122.
- Evidencia: CLC2018/SIGPAC son indicios; verificar campaña 2017, geometría, cobertura, cultivo, régimen, estado y laboreo. ESPACIO SiAR 2016–17 aporta indicios históricos, no laboreo ni abandono. DA31/33 nativos no identifican por sí solos la fila cereal/hortaliza. Véase registro §4.21.

### 220 · Invernadero

- Familias CLC: 211,212,221,222,223. Inicial: ninguna. Estado: Supervisión obligatoria.
- Alternativas SNCZI: 21210-R, 21210-N, 21220, 21100-hortalizas-R, 21100-hortalizas-N, 22100, 22200, 22210, 22221, 22222, 22223, 22300.
- P₀ <3 %: 0–95 / 0–42 / 0–22 / 0–15; ≥3 %: 0–80 / 0–34 / 0–19 / 0–14.
- Decisión: Supervisión obligatoria. CODIIGE incluye cultivos leñosos forzados. 21220 histórico = 0 mm; no inferir cubierta total. 211/212 o 22x solo con cubierta y cultivo efectivos documentados. 2018: valores distintos y ponderación por superficie.
- Evidencia: Material, porcentaje cubierto, captación y drenaje, cultivo, geometría, fecha y fuente. No extender el cero a suelo descubierto.

### 231 · Frutal cítrico

- Familias CLC: 222. Inicial: 22221. Estado: Condicionada.
- Alternativas SNCZI: 22221, 22210.
- P₀ <3 %: 75–95 / 34–42 / 19–22 / 14–15; ≥3 %: 62–80 / 28–34 / 15–19 / 10–14.
- Decisión: 22221 identifica cítricos; 22210 si secano acreditado. Tras abandono, solo mantener el perfil si conserva estructura; supervisar cubierta actual.
- Evidencia: Régimen hídrico real, estructura, fecha y fuente; no inferir por especie.

### 232 · Frutal no cítrico

- Familias CLC: 222,311. Inicial: 22210. Estado: Condicionada.
- Alternativas SNCZI: 22210, 22223, 22222, 31100.
- P₀ <3 %: 75–95 / 34–47 / 19–31 / 14–23; ≥3 %: 62–90 / 28–47 / 15–31 / 10–23.
- Decisión: 22210 si secano, 22223 otros frutales regados, 22222 tropicales. Copernicus excluye algarrobo de 222; 31100 solo con especie y estructura de frondosa espesa acreditadas. Tras abandono revisar cubierta.
- Evidencia: Especie, régimen, cubierta, geometría, fecha y fuente; CLC2018 311 no prueba 31100.

### 233 · Viñedo

- Familias CLC: 221. Inicial: 22100. Estado: Perfil coincidente.
- Alternativas SNCZI: 22100, 22110, 22120.
- P₀ <3 %: 75 / 34 / 19 / 14; ≥3 %: 62 / 28 / 15 / 10.
- Decisión: 22100/22110/22120 comparten P₀. No inferir régimen ni manejo. CLC 221 admite abandono reciente con alineación conservada.
- Evidencia: Comprobar estructura, estado y fecha; una cubierta de calles o un cambio de uso no se deduce del CODIIGE.

### 234 · Olivar

- Familias CLC: 223. Inicial: 22300. Estado: Perfil coincidente.
- Alternativas SNCZI: 22300, 22310, 22320.
- P₀ <3 %: 75 / 34 / 19 / 14; ≥3 %: 62 / 28 / 15 / 10.
- Decisión: 22300/22310/22320 comparten P₀. No inferir régimen ni manejo. CLC 223 excluye olivares abandonados (323 o 322 en norte ibérico).
- Evidencia: Comprobar estado, formación actual, geometría y fecha; no traducir abandono en labor herbácea.

### 235 · Otros cultivos leñosos

- Familias CLC: 211,212,222. Inicial: 22200. Estado: Condicionada.
- Alternativas SNCZI: 22200, 22210, 22223, 21100-cereales-R, 21100-cereales-N, 21100-hortalizas-R, 21100-hortalizas-N, 21210-R, 21210-N.
- P₀ <3 %: 29–95 / 19–42 / 14–22 / 11–15; ≥3 %: 23–80 / 13–34 / 8–19 / 6–14.
- Decisión: 22200 hipótesis genérica; CLC 222 incluye industriales permanentes. CLC 211 admite lavanda/aromáticas y arbustos bajos cultivados; 21100/21210 son analogías condicionadas, no frutal por defecto. No confundir 241 nativo con CLC 24100.
- Evidencia: Todas las alternativas requieren especie, estructura, suelo entre filas, régimen, laboreo, geometría, fecha y fuente. No inferir madera ni matorral natural.

### 236 · Combinación de cultivos leñosos

- Familias CLC: 221,222,223,242. Inicial: 24212. Estado: Condicionada.
- Alternativas SNCZI: 24212, 24222, 24230-R, 24230-N, 22100, 22200, 22210, 22221, 22222, 22223, 22300.
- P₀ <3 %: 37–95 / 22–42 / 14–22 / 11–15; ≥3 %: 31–80 / 17–34 / 10–19 / 8–14.
- Decisión: 24212/24222 solo con mosaico compatible y régimen acreditado; 24230 si coexisten ambos y se justifica laboreo. En asociación indivisible, 22x solo con composición/dominancia acreditadas. Abandono requiere revisar cubierta. 24212 es hipótesis inicial, no equivalencia exacta.
- Evidencia: Composición y disposición, régimen, laboreo, geometría y fecha. CLC2018 no acredita fracciones ni asociación; no dividir 50/50.

### 240 · Prado

- Familias CLC: 231,243. Inicial: 23100. Estado: Perfil coincidente.
- Alternativas SNCZI: 23100, 23100-arbolados, 24330.
- P₀ <3 %: 120 / 55 / 22 / 14; ≥3 %: 70 / 33 / 18 / 13.
- Decisión: 23100 prados y praderas permanentes, incluidos arbolados de lindes; 24330 si forman mosaico con vegetación natural. Mismo perfil tabulado.
- Evidencia: Confirmar prado mantenido, no pastizal espontáneo ni tierra abandonada.

### 250 · Combinación de cultivos

- Familias CLC: 241,242. Inicial: 24230-R. Estado: Condicionada.
- Alternativas SNCZI: 24230-R, 24230-N, 24211-R, 24211-N, 24213, 24221-R, 24221-N, 24223, 24110, 24120.
- P₀ <3 %: 30–106 / 19–48 / 13–22 / 10–15; ≥3 %: 26–75 / 15–33 / 9–18 / 6–14.
- Decisión: 24211/24221 anual con pradera; 24213/24223 anual con permanente en mosaico; 24110/24120 asociación en una misma parcela. 24230 solo aproxima si falta composición o se mezclan regímenes.
- Evidencia: Régimen, cultivo anual/prados/permanentes y asociación frente a mosaico.

### 260 · Combinación de cultivos con vegetación

- Familias CLC: 243,244. Inicial: 24310-R. Estado: Condicionada.
- Alternativas SNCZI: 24310-R, 24310-N, 24320-R, 24320-N, 24330, 24400, 24410, 24420.
- P₀ <3 %: 30–120 / 19–55 / 13–22 / 10–14; ≥3 %: 26–70 / 15–33 / 9–18 / 6–13.
- Decisión: 24310 secano natural, 24320 regadío natural, 24330 prados con vegetación natural, 24400/24410/24420 si sistema agroforestal o dehesa. No asumir que toda mezcla es dehesa.
- Evidencia: Fracción natural, cultivo y estructura agro-silvo-pastoral.

### 311 · Bosque de frondosas

- Familias CLC: 311,324. Inicial: 31100. Estado: Condicionada.
- Alternativas SNCZI: 31100, 31110, 31120, 31130, 31140, 31150, 31160, 32410, 32400-claras.
- P₀ <3 %: 40–94 / 17–47 / 8–31 / 5–23; ≥3 %: 40–90 / 17–47 / 8–31 / 5–23.
- Decisión: 31100/31110/31120/31140/31160 para frondosa forestal consolidada; 31130 plantación especial, 31150 galería; 32410/claras cuando la estructura es abierta/transicional.
- Evidencia: MFE: contexto de densidad de copas, especie, ribera y plantación. CODIIGE admite bosque desde 10 %; CLC exige habitualmente >30 % de copas o 500 pies/ha; distingue frondosas y coníferas a partir de >75 % de dominancia. Verificar edad, fase de rotación y cubierta efectiva; cualquier alternativa exige justificación. MFE y CLC2018 no cambian el perfil inicial automáticamente.

### 312 · Bosque de coníferas

- Familias CLC: 312,324. Inicial: 31200. Estado: Condicionada.
- Alternativas SNCZI: 31200, 31210, 31220, 32420, 32400-claras.
- P₀ <3 %: 40–90 / 17–47 / 8–31 / 5–23; ≥3 %: 40–90 / 17–47 / 8–31 / 5–23.
- Decisión: 31200/31210/31220 tienen mismo P₀ en coníferas consolidadas; la clase admite poco arbolado. 32420 o claras si es transición, corta o regeneración.
- Evidencia: Fracción de cabida cubierta, altura, estrato inferior y fase de corta/regeneración; la dominancia de coníferas no acredita bosque cerrado. MFE y CLC2018 son contexto; cualquier alternativa exige justificación.

### 313 · Bosque mixto

- Familias CLC: 313,324. Inicial: 31300. Estado: Condicionada.
- Alternativas SNCZI: 31300, 32430, 32400-claras.
- P₀ <3 %: 40–90 / 17–47 / 8–31 / 5–23; ≥3 %: 40–90 / 17–47 / 8–31 / 5–23.
- Decisión: 31300 bosque mixto sin predominio suficiente de una sola clase de hoja; 32430 o claras si es vegetación de transición o bosque abierto.
- Evidencia: Densidad de copas, altura y estado de regeneración; no asumir bosque cerrado por mezcla de especies. MFE y CLC2018 son contexto; cualquier alternativa exige justificación.

### 320 · Pastizal o herbazal

- Familias CLC: 321,333. Inicial: 32100. Estado: Condicionada.
- Alternativas SNCZI: 32100, 32100-alpinos, 32100-llanuras, 32110, 32111, 32112, 32121, 32122, 33300.
- P₀ <3 %: 57–120 / 25–55 / 12–22 / 7–14; ≥3 %: 24–70 / 14–33 / 8–18 / 6–13.
- Decisión: 32100 es hipótesis genérica; 32111/32121 templado-oceánicos, 32112/32122 mediterráneos; alpino o aluvial si procede. 33300 solo si vegetación total escasa (CLC 333: 10–50 %) sobre suelo naturalmente desnudo.
- Evidencia: Justificar bioclima, piso supraforestal, condición aluvial, cubierta y gestión en fecha compatible. CLC2018 solo contexto; no prado mantenido.
- Véase [fundamento, fuentes y diferencias de P₀](registro_equivalencias_siose.md).

### 330 · Matorral

- Familias CLC: 322,323,333. Inicial: 32300. Estado: Condicionada.
- Alternativas SNCZI: 32300, 32311, 32312, 32200, 32210, 32220, 32320, 33300.
- P₀ <3 %: 40–76 / 17–34 / 8–22 / 5–16; ≥3 %: 24–76 / 14–34 / 8–22 / 5–16.
- Decisión: 32300 hipótesis; 32311 denso, 32312 abierto; 32210 mesófilo húmedo; 32220 fayal-brezal y 32320 xerófilo macaronésicos. 33300 solo si cubierta vegetal total escasa (10–50 %), no por escasez de arbustos.
- Evidencia: Justificar formación, bioclima, cobertura arbustiva y vegetal total, geometría y fecha. CLC2018 solo contexto; excluir transición forestal y otros procesos.
- Véase [fundamento, fuentes y diferencias de P₀](registro_equivalencias_siose.md).

### 340 · Combinación de vegetación

- Familias CLC: 321,322,323,324,333. Inicial: 32400. Estado: Condicionada.
- Alternativas SNCZI: 32400, 32400-claras, 32410, 32420, 32430, 32100, 32100-alpinos, 32100-llanuras, 32110, 32111, 32112, 32121, 32122, 32300, 32311, 32312, 32200, 32210, 32220, 32320, 33300.
- P₀ <3 %: 40–120 / 17–55 / 8–22 / 5–16; ≥3 %: 24–76 / 14–34 / 8–22 / 5–16.
- Decisión: 32400 es solo una aproximación cuando predomina arbolado/matorral en transición. Si predomina herbazal, matorral sin arbolado o suelo desnudo, elegir su familia o ponderar fracciones observadas.
- Evidencia: Fracciones y estructura de la vegetación; no inventar porcentajes internos de un mosaico agregado.

### 351 · Playa, duna o arenal

- Familias CLC: 331. Inicial: 33110. Estado: Perfil coincidente.
- Alternativas SNCZI: 33110.
- P₀ <3 %: 152 / 152 / 152 / 152; ≥3 %: 152 / 152 / 152 / 152.
- Decisión: 33110: 152 mm tabulados para arenales y dunas. No usar CLC 331 para inferir este perfil.
- Evidencia: Verificar depósito arenoso, continuidad y contexto geomorfológico.

### 352 · Roquedo

- Familias CLC: 331,332. Inicial: 33200. Estado: Condicionada.
- Alternativas SNCZI: 33200, 33210, 33220, 33230, 33120.
- P₀ <3 %: 2–15 / 2–8 / 2–6 / 2–5; ≥3 %: 2–15 / 2–8 / 2–6 / 2–4.
- Decisión: 33200 provisional. CLC 331 no acredita 33120. Confirmar roquedo, canchal o rambla y edad cuaternaria de lava.
- Evidencia: Litología y geomorfología. La roca fracturada no define grupo hidrológico. Justificar subtipo y fecha.

### 353 · Temporalmente desarbolado por incendios

- Familias CLC: 334,324,333. Inicial: ninguna. Estado: Supervisión obligatoria.
- Alternativas SNCZI: 33400, 32400, 32400-claras, 33300.
- P₀ <3 %: 15–75 / 8–34 / 6–22 / 4–16; ≥3 %: 15–75 / 8–34 / 6–22 / 4–16.
- Decisión: 33400 si incendio reciente y quemado identificable; otras familias solo tras recuperación observada. La fecha 2017 no demuestra el estado actual.
- Evidencia: Incendio fechado, severidad, regeneración y cubierta actual; supervisión obligatoria.

### 354 · Suelo desnudo

- Familias CLC: 331,333. Inicial: 33300. Estado: Condicionada.
- Alternativas SNCZI: 33300, 33310, 33320, 33330, 33120.
- P₀ <3 %: 15–58 / 8–25 / 6–12 / 4–7; ≥3 %: 15–24 / 8–14 / 6–8 / 4–6.
- Decisión: 33300 provisional. No inferir rambla o cárcava de CLC 331/333. Distinguir xeroestepa, alta montaña y erosión activa. Revisar 352 si predomina roca.
- Evidencia: Cubierta vegetal, sustrato, erosión, relieve y cauce. Comprobar fecha y área.

### 411 · Zona húmeda y pantanosa

- Familias CLC: 411,324. Inicial: 41100. Estado: Condicionada.
- Alternativas SNCZI: 41100, 32400-empantanadas.
- P₀ <3 %: 2–60 / 2–24 / 2–14 / 2–10; ≥3 %: 2–60 / 2–24 / 2–14 / 2–10.
- Decisión: 41100 provisional. CLC 324 no demuestra el subtipo pantanoso. Justificar 32400-empantanadas con datos de vegetación leñosa e inundación.
- Evidencia: Fecha, cobertura leñosa, régimen de inundación y geometría. SNCZI imprime 41000. El motor identifica esta fila como 41100.

### 412 · Turbera

- Familias CLC: 412. Inicial: 41200. Estado: Perfil coincidente.
- Alternativas SNCZI: 41200.
- P₀ <3 %: 248 / 99 / 25 / 16; ≥3 %: 248 / 99 / 25 / 16.
- Decisión: 41200 turbera y prado turboso. Los valores elevados oficiales no deben reinterpretarse como capacidad de almacenamiento universal de turba saturada.
- Evidencia: Confirmar turba y no simple humedal; almacenamiento y nivel freático fuera de la equivalencia tabular.

### 413 · Marisma

- Familias CLC: 421. Inicial: 42100. Estado: Perfil coincidente.
- Alternativas SNCZI: 42100.
- P₀ <3 %: 2 / 2 / 2 / 2; ≥3 %: 2 / 2 / 2 / 2.
- Decisión: 42100 para marisma litoral. Si solo hay inundación fluvial, revisar humedal interior 41100. Ambos dan 2 mm.
- Evidencia: Conexión marina, mareas y vegetación.

### 414 · Salina

- Familias CLC: 422. Inicial: 42200. Estado: Perfil coincidente.
- Alternativas SNCZI: 42200.
- P₀ <3 %: 5 / 5 / 5 / 5; ≥3 %: 5 / 5 / 5 / 5.
- Decisión: 42200 para salina de evaporación activa o en abandono reciente. El 423 nativo incluye minas.
- Evidencia: Fecha, diques, balsas y recolonización. Verificar el uso actual tras un abandono prolongado.

### 511 · Curso de agua

- Familias CLC: 511. Inicial: 51110. Estado: Perfil coincidente.
- Alternativas SNCZI: 51110, 51120.
- P₀ <3 %: 0 / 0 / 0 / 0; ≥3 %: 0 / 0 / 0 / 0.
- Decisión: 51110 cauce natural y 51120 canal tienen P₀ cero. El código es de cubierta de agua, no una relación lluvia-caudal directa en todo el cauce.
- Evidencia: Comprobar cauce seco con sedimentos si se estudia otro momento.

### 512 · Lago o laguna

- Familias CLC: 512,521. Inicial: 51210. Estado: Perfil coincidente.
- Alternativas SNCZI: 51210, 52100.
- P₀ <3 %: 0 / 0 / 0 / 0; ≥3 %: 0 / 0 / 0 / 0.
- Decisión: 51210 lago/laguna continental y 52100 laguna costera comparten P₀ cero.
- Evidencia: Verificar origen, mareas y conexión con el mar, aunque sea intermitente.

### 513 · Embalse

- Familias CLC: 512. Inicial: 51220. Estado: Perfil coincidente.
- Alternativas SNCZI: 51220.
- P₀ <3 %: 0 / 0 / 0 / 0; ≥3 %: 0 / 0 / 0 / 0.
- Decisión: 51220 para embalse. El 51120 de la errata histórica se reserva para canales. P₀ cero no implica salida.
- Evidencia: Identificar vaso y gestión de almacenamiento.

### 514 · Lámina de agua artificial

- Familias CLC: 511,512. Inicial: 51220. Estado: Perfil coincidente.
- Alternativas SNCZI: 51220, 51210, 51120.
- P₀ <3 %: 0 / 0 / 0 / 0; ≥3 %: 0 / 0 / 0 / 0.
- Decisión: 51220 y 51210 como analogías para agua libre. 51120 para un canal identificado. No inferir un embalse. En piscinas, verificar agua y fecha sin extender el perfil a todo el recinto.
- Evidencia: El uso acuícola no mide la superficie de agua. Separar obras y taludes.

### 515 · Mar

- Familias CLC: 523. Inicial: 52300. Estado: Perfil coincidente.
- Alternativas SNCZI: 52300.
- P₀ <3 %: 0 / 0 / 0 / 0; ≥3 %: 0 / 0 / 0 / 0.
- Decisión: 52300 mar, cero tabulado. No es una superficie terrestre generadora de escorrentía del proyecto.
- Evidencia: Revisar máscara de divisoria litoral.

### 516 · Glaciar o nieve perpetua

- Familias CLC: 335. Inicial: 33500. Estado: Perfil coincidente.
- Alternativas SNCZI: 33500.
- P₀ <3 %: 0 / 0 / 0 / 0; ≥3 %: 0 / 0 / 0 / 0.
- Decisión: 33500 glaciar/nieve permanente, cero tabulado. Fusión y almacenamiento nival precisan un modelo distinto.
- Evidencia: Distinguir nieve temporal; el P₀ no es un modelo de deshielo.


### Huerta y cultivo protegido nativos: 280 y atributo 36

El [manual IGN v3.9](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9) distingue la cubierta de huerta regada 280 de la actividad de la parcela y define el atributo 36 para cultivo protegido. Sin conocer estructura anual/permanente, cubierta efectiva, material, drenaje y fecha, no se puede atribuir a un recinto completo el perfil histórico 21220 (cero en A–D). Véase sección 4.2 del PDF v3 y el [registro acumulativo](registro_equivalencias_siose.md). En particular, el 220 web no es sinónimo de herbáceo protegido. Se conservan las fracciones declaradas y no se reconstruye la geometría de cubierta mediante imágenes WMS.


### DA31–34: plantas industriales, aromáticas y medicinales

Véase la matriz 4.3 del PDF v3 y el [registro](registro_equivalencias_siose.md). Producto declarado no equivale a cubierta observada. La familia europea 211 admite lavanda/aromáticas, la 222 industriales permanentes, pero las filas españolas 21100-cereales/hortalizas y 22200/frutales son perfiles tabulados que no nombran toda esa diversidad. Son **analogías condicionadas**, no homologación exacta. La evidencia de CLC2018/SIGPAC se conserva como contexto sin comprobar automáticamente el cultivo, estructura, suelo entre filas, régimen de riego ni laboreo. No se transforma una cubierta agrícola en bosque o matorral por la mera presencia de tallos leñosos, ni en instalación industrial por el destino de su cosecha.

### Control transversal: plantaciones, cortas y rotación forestal

DA19–21 son familias declaradas del año de referencia, no observaciones de especie, altura o densidad. Las cubiertas nativas arbóreas 310/312/313/316 incluyen masas jóvenes, por lo que todas requieren decisión documentada; atributos 40/41/43/44/45 no equivalen automáticamente a plantación especial, galería, matorral ni vegetación escasa. Se mantienen los perfiles históricos SNCZI y el estado provisional WFS. Véase [registro acumulativo, referencias y sensibilidad A–D](registro_equivalencias_siose.md).

### Control transversal: DA24/25 y uso de parcela 1600

DA24/25 no identifican una cubierta física. No se reconstruyen ni del WFS 260 ni del color WMS. 1600 describe el uso de la parcela, 42 es atributo histórico retirado en 2017. 302 pasto arbolado puede tener distintas estructuras y no prueba 24410. Los perfiles 244xx solo son alternativas con aprovechamiento y arbolado forestal acreditados. Se conservan las candidaturas de la cubierta de cada componente y sus fracciones originales. La revisión nativa de estos casos exige supervisión también al recalcular. Dos firmas de 200 sin identidad suficiente se documentan sin candidatura, no como P₀ cero. WFS 260 mantiene la propuesta provisional y sus alternativas. Véanse [registro acumulativo, referencias y sensibilidad](registro_equivalencias_siose.md).

### Control transversal: instalaciones y estados artificiales

WFS 121/122 no describe todos los componentes de un recinto primario; no confundir con nativo 121 (SNE) ni 122 (ZAB). El primero no acredita obra; el segundo no tiene correspondencia automática sin identificación de la cubierta. Exigir justificación al generar o recalcular los perfiles de instalaciones condicionados. Los usos de parcela 1120/1200/1410 no cuantifican sellado ni agua. Los atributos 26/28/29 describen estado, no P₀; no resolver obra y abandono/ruina discordantes por prioridad arbitraria. Se preserva la tabla SNCZI; 2018 se documenta por separado. [Registro acumulativo](registro_equivalencias_siose.md).

### Control transversal: redes y caminos

CODIIGE 161 no aporta firme ni fracción sellada de cada componente. 12200 es candidato provisional y sus alternativas requieren justificación explícita incluso al recalcular. Los códigos de cubierta nativos 142/143/144 no son intercambiables ni prueban pavimentación, trama urbana, vegetación escasa natural ni ferrocarril mediante uso de parcela. El código genérico 140 admite consideración ferroviaria condicionada a evidencia. No se aprueba automáticamente con CLC2018; una fuente lineal BTN25 tampoco permite convertir longitud en superficie sin evidencia de anchura y geometría concordante. La tabla SNCZI permanece intacta. 155 pruebas del conjunto SIOSE/CLC/ráster y diálogos superadas; no se ejecutó contraste de cuencas ni petición WFS integral en vivo. [Registro acumulativo](registro_equivalencias_siose.md).

### 2026-12-20 — control de vegetación sobre cauce

WFS 511 sigue siendo una coincidencia de perfil histórico para 51110/51120 (0 mm en A/B/C/D), no una identificación de permanencia, área de cauce o pérdida de transmisión. El modelo nativo distingue 46 (vegetación sobre agua) y 51/52/53 (permanente/estacional/efímero). No se trasladan esos atributos a WFS por inferencia. Las propuestas nativas de la firma compatible con 46 son condicionadas y requieren justificación explícita, sin combinar automáticamente una fracción vegetal con una fracción de agua; 51110 sólo procede si la superficie completa se confirma como cauce. Se rechazan firmas contradictorias. La asistencia cartográfica requiere geometría, año y atributos compatibles. 158 pruebas offscreen superadas; no se ha realizado validación HTTP WFS integral, de campo ni de cuencas/MITECO. El registro del 20-12-2026 documenta bibliografía, impacto numérico y diferencias de alcance entre la tabla histórica y 5.2-IC. 

### 20/12/2026 — nave y contexto catastral

La coincidencia espacial CLC 121, el sellado HRL IMD o la huella de edificio no identifican un uso SNCZI de granja o industria. Catastro currentUse resume el uso dominante de inmuebles de la parcela, no la actividad individual de la nave. WFS 121 sigue provisional y 130 coincide en perfil histórico (no validación empírica); no trasladar a ellos el atributo 27 nativo. En EDF 101+27 se incorporan las dos filas 12100 como candidatas condicionadas con nota al generar/recalcular, no perfiles automáticos. Se mantienen los otros candidatos y la revisión de estados. Las alternativas para otras cubiertas no se amplían por 27. 161 pruebas de diez módulos superadas, entre ellas ponderaciones sintéticas de cuatro grupos y pendientes a ambos lados de 3 %, y controles de supervisión. Sin descarga HTTP WFS integral, campo ni contraste MITECO/cuencas. Fuentes, condiciones y diferencias numéricas en el registro acumulativo.

### 20/12/2026 — control de vaso, depósito y tratamiento

La clase 172 sigue provisional (13200, 20/11/8/6 mm A–D); 12120 (6/4/3/3 mm) requiere evidencia de actividad y cubierta efectivas, no de mero solape CLC; no aceptar antiguas aprobaciones sin nota para recalcular alternativas. 514 mantiene perfil 0 mm coincidente, no justifica asignarlo a un vaso seco, cubierto, residuo líquido o toda una parcela de tratamiento. BET nativo 106 requiere supervisar lámina libre y fecha para elegir 51210/51220; 106+4321 permite 12120 condicionado a vaso de tratamiento. ZEV 133 no se convierte en agua por su aspecto, y 105/106/133 +47 discordantes quedan sin candidatura. Se mantienen las fracciones declaradas, el histórico SNCZI y los cuatro grupos. La bibliografía no calibra P₀ ni confirma cada recinto. 167 pruebas offscreen superadas, incluido control de nota/evidencia en ambos diálogos, recálculo y síntesis A–D a 2/3/4 %. Sin descarga HTTP WFS integral, contraste real/MITECO ni fases posteriores. [Registro acumulativo](registro_equivalencias_siose.md).

### 20/12/2026 — control de extracción, residuos y restauración

123 WFS conserva 13100 provisional (16/9/6/5 mm A–D); 13200 (20/11/8/6 mm) y cualquier otra elección requieren nota específica, también al regenerar. En 132 nativo, el abandono/ruina no permite determinar una cubierta posterior y el incendio vegetal discordante queda sin propuesta. 133+uso minero hace explícita la distinción condicionada entre acopio útil y residuos; las estructuras de preparación primaria de una explotación se distinguen de la actividad industrial independiente. No se trasladan perfiles a fracciones verdes o hídricas separadas. Fuentes históricas/documentales no verifican empíricamente el estado de cada recinto ni se usan para modificar grupos A–D. Se mantienen los perfiles SNCZI y pendiente de corte al 3 %. 170 pruebas offscreen superadas, incluido control de nota en ambos diálogos, recálculo y ejemplo de fracciones originales en A–D y 2/3/4 %. Sin descarga HTTP WFS integral, contraste real/MITECO ni fases posteriores. [Registro acumulativo](registro_equivalencias_siose.md).

### 20/12/2026 — control de HUM/HTU y WFS 411/412

WFS 411→41100 provisional (2/2/2/2 mm A–D); 32400-empantanadas (60/24/14/10 mm) exige acreditar estructura leñosa e inundación. WFS 412→41200 (248/99/25/16 mm) es perfil único catalogado, no validación de almacenamiento. Toda alternativa distinta de la inicial exige justificación, incluso si se recupera una aprobación antigua o el solape CLC2018 parece compatible. Nativo 400 queda condicionado a revisión explícita y 412 con uso/atributo requiere nota. Atributo de permanencia de agua o incendio discordante queda sin propuesta; no inventar fracciones ni extender a un prado, bosque o agua separada la identidad de turba por el uso de parcela. Pendiente sin efecto para estos perfiles. No forzar grupo D ni sustituir SNCZI por 5.2-IC; no contraste real/MITECO ni fases posteriores. Fuentes, condiciones y sensibilidad A–D en [registro acumulativo](registro_equivalencias_siose.md).

173 pruebas de diez módulos QGIS/GDAL offscreen superadas: A–D, 2/3/4 %, fracciones originales, recuperación de hipótesis y ambas variantes del diálogo.

### 20/12/2026 — revisión de recintos funcionales 162/163 y usos de parcela 4130/4140

162 CLC 12300 (1/1/1/1 mm) es coincidencia tabular del perfil, no sellado medido. 163 CLC 12400 (24/14/8/6 mm) sigue provisional; pistas no selladas 14200/14220 o 12100 solo con prueba de actividad, firme y fecha. Toda alternativa manual a 12300/12400 necesita justificación; los controles nativos no trasladan perfiles a cubiertas separadas. AIP, DEUP y HRL no acreditan automáticamente condición 2017 ni fracciones. Se conserva la tabla histórica y A–D. Ensayos sintéticos 2/3/4 % y cuatro grupos, controles de ambas variantes de diálogo, generación y supervisión: 176 pruebas superadas. No se evalúa precisión empírica de P₀, no descarga HTTP WFS integral, ni contraste real/MITECO. [Registro acumulativo](registro_equivalencias_siose.md), suplemento 4.14.

### 20/12/2026 — revisión residencial/comercial y sellado
111/112/113 mantienen 11100/11200/11200 provisionales, no equivalencias exactas. Alternativas 11100/112xx solo justificadas; 11210/11220 de Urban Atlas son clases de densidad y no perfiles españoles. 5000 residencial y usos comerciales nativos no identifican cubierta, densidad ni conectividad. El motor histórico se conserva; prueba sintética A–D y pendientes 2/3/4 %; validación de nota por selección en ambos diálogos y al generar. No contraste hidrológico real/MITECO ni petición HTTP WFS integral. Véanse [registro](registro_equivalencias_siose.md) y suplemento 4.15.

### 20/12/2026 · WFS 114/140 y ocio/deporte
Conservar hipótesis iniciales 14100/12120, alternativas justificadas, sin deducir golf, sellado, material ni drenaje de actividad o CLC auxiliar. 102/112 supervisados, usos 3133/3351/3421–3450 condicionados a cubierta y unidad efectiva; persistir nota por perfil. Véase registro acumulativo §4.16, matriz v3 y fuentes (18 nuevas). Cuatro grupos A–D, pendiente invariante en perfiles recreativos; no se altera SNCZI. Suite 182 (tres regresiones iniciales corregidas y 93 reensayos satisfactorios).

### 20/12/2026 · WFS 130 y producción manufacturera
Se añade 12100 condicionado a 12110 inicial, por amplitud de CODIIGE 130. 15 perfiles coincidentes, 29 condicionados y 2 obligatorios, 203 alternativas catalogadas. Para astillero portuario, obra o reconversión se requiere elección manual con evidencia. Rango 130 A/B/C/D 6–12/4–7/3–5/3–4 mm en ambas bandas; no confianza estadística. 192 pruebas sintéticas/funcionales superadas, sin validación empírica. Fuentes y decisiones en registro §4.17.

#### 20/12/2026 · Servicio dotacional 140 y usos terciarios nativos
Mantener 12120 provisional; 14100, 14200, 14210 y 14220 son alternativas sujetas a evidencia de actividad y unidad. Los usos 3210–3250, 3310/3311/3320/3330/3340/3350/3410/3500 del catálogo IGN no miden cubierta. CLC121 excluye maniobras al aire libre; CLC142 incluye determinados recintos culturales y de culto. 14220 requiere unidad acreditada, no equivale automáticamente a 3340 o 3410. El 102 con uso comunitario no acredita golf; 122/999 quedan sin propuesta. Fuente primaria SNCZI Anejo II p.290 recuperada: 12100/12120 = 6/4/3/3; 14100/14220 = 53/23/14/10; 14200/14210 = 79/32/18/13; 12200 = 1/1/1/1 (mm, ambas pendientes). Véase registro 4.19 con fuentes, casos sintéticos y límites. No se altera la tabla histórica.

### 20/12/2026: control numérico exhaustivo del SNCZI
Véase [auditoría de las fuentes y divergencias](auditoria_tabla_po_snczi.md): 178 filas históricas y 712 valores A–D coinciden con el motor, 172 bandas compartidas con 5.2-IC. No es una homologación de las clases ni prueba de atributos WFS. WFS 122/220: conservar justificación obligatoria para perfil cero y diferenciar cubierta real y zona descubierta. No incorporar cuantías modernas al cálculo histórico.

### 20/12/2026 · Revisión 4.23 (v1.0.269)
WFS 231/232 conservan 22221/22210 como propuestas provisionales; toda alternativa requiere justificación. WFS232 incorpora 22220 (frutales regados, subtipo no determinado), numéricamente idéntico a 22221/22222/22223. 31100 sigue condicionado a especie y estructura de frondosa espesa. DA10/11/12/13/15/16 no se reconstruyen desde WFS; detalle PAC/REGEPA obligatorio desde 2019 no acredita 2017. 204 alternativas catalogadas; 46 clases: 15 coincidencias de perfil, 29 provisionales, 2 de supervisión obligatoria. Véase registro §4.23.

### 20/12/2026 · Revisión 4.24: prados y pastizales
WFS240 conserva las tres filas coincidentes en P₀ (23100, 23100-arbolados y 24330); las dos alternativas requieren justificación específica. WFS320 permanece provisional y no se convierte en prado por detección de siega. DA14 nativo no identifica permanencia, régimen o cubierta: 200 dispone de prado o herbácea en rotación según evidencia; 210+DA14 admite rotación. 290–302 con 37/DA17 discordante quedan sin propuesta, 38/DA22 no implica labor abandonada. HRL GRA/HER/GRAME/GRAMD 2017 a 10 m auxiliares de cubierta/siega; informe de validación limita GRAME/GRAMD a 2018 y 2021. No inferir pastoreo, riego ni R/N. Véase registro §4.24 para fuentes y sensibilidad A–D/pendiente.
