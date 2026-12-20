# Registro acumulativo de equivalencias y controles SIOSE

## 18/12/2026 · v1.0.200 · CODIIGE 210 y 312 en mosaicos superpuestos

Continuación de [validación v3](validacion_equivalencias_siose_wfs.md) y [refinamiento web](refinamiento_siose_web.md). No se altera la matriz ni sus exportaciones. Esta intervención modifica el control geométrico anterior al cálculo, sin validar empíricamente P₀.

### Decisiones

- Se conservan las fracciones declaradas por unidad [INSPIRE LC, LandCoverValue](https://inspire-mif.github.io/technical-guidelines/data/lc/dataspecification_lc.pdf#page=73). No indican dónde está cada componente dentro del polígono. Una intersección entre dos unidades distintas no constituye un mosaico declarado. No se utilizan colores WMS.
- Correspondencia semántica según [CODIIGE, anexo B](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf) y [catálogo nativo IGN](https://www.siose.es/documents/d/guest/tablas_coberturas_usos_atributos). El 210 herbáceo tiene homónimo nativo 210. El 312 web de coníferas se relaciona con 316 nativo. El 312 nativo designa frondosas caducifolias. Ninguna identidad de etiqueta recupera atributos perdidos.
- **Condicionada, 210.** [CLC 211](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-211.html) admite riego esporádico de apoyo. No basta la presencia de equipos para imponer 21210. Sin régimen, cultivo o laboreo acreditados se mantiene la hipótesis provisional visible. No inferir N o R de la pendiente.
- **Condicionada, 312.** [CLC 312](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-312.html) considera densidad de copa superior al 30 % o al menos 500 pies/ha y dominancia de coníferas superior al 75 %. El porcentaje del componente no mide fracción de cabida cubierta. 31200, 31210 y 31220 comparten perfil histórico, pero hay que supervisar la transición a 32420 o claras si faltan estructura y estado. No se añade evidencia auxiliar sin fecha, geometría, cobertura y atributo compatibles.
- **Control local, no prescripción oficial.** Igual composición y fecha registrada permiten contar una sola vez la intersección. Si difieren, se sustrae de ambas geometrías. Se comparan los originales incluso en solapes triples. Las celdas incompletas quedan sin dato según la tolerancia de cierre de la malla. La media se pondera por área válida y se informa su fracción del total. Sin área válida no se publica una media.

### Sensibilidad sintética en mm

60 % 31200 + 40 % 21100-cereales-R. Se varía únicamente el segundo perfil a 21210-R. Cálculo por componente con [reglas históricas](../src/caumax_consulta/internal_po_rules.py). No se sustituye la tabla por la 5.2-IC de 2018 ni se extrapolan cambios de viveros o invernaderos a este ejemplo.

|Pendiente|Escenario|A|B|C|D|
|---|---|---:|---:|---:|---:|
|<3 %|Secano|67,6|36,6|24,2|18,6|
|<3 %|Incremento con regadío|5,2|1,6|0,8|0,4|
|≥3 %|Secano|65,6|35,0|22,6|17,0|
|≥3 %|Incremento con regadío|3,2|1,2|0,8|0,4|

### Verificación y continuidad

26 pruebas test_siose*.py y 22 test_po*.py. En PyQGIS, check_siose_wfs_auto.py con duplicado y con --conflict (15/16 celdas válidas a 25 m), check_siose_automatic_mdt.py y check_po_four_sources.py. Datos simulados, sin descarga de la geometría del incidente. Pendiente comprobar la respuesta WFS concreta y documentar por separado 260 frente a 340 cuando coexistan cultivo y regeneración.

## 18/12/2026 · Revisión sobre 1b07d79 (v1.0.202 y pruebas) · CODIIGE 260 y 340

**Resultado.** Siguen condicionadas las dos clases. Se modifica la recomendación automática en el código fuente. No se altera el catálogo de perfiles, la pendiente de corte ni la clasificación de suelos. No hay validación empírica.

### Qué se puede deducir

La [guía IDEE CODIIGE-CT v2.4, pp. 45–46 y 51](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=45) admite asociaciones y yuxtaposiciones agrícolas con vegetación en 260, incluidos pastos mantenidos con arbolado disperso. En 340 caben incluso mezclas de matorral, herbáceas y suelo desnudo sin árboles. Que un componente ocupe el 100 % de una unidad del WFS no identifica sus proporciones internas. La leyenda y el color WMS no intervienen.

| Caso | Correspondencia y decisión |
|---|---|
| 260 WFS frente a nativo | El 260 **nativo** identifica una asociación de frutales con frutales de cáscara. No es el 260 CODIIGE. Verificar los componentes y los atributos de la geometría nativa. El uso 1600 identifica dehesa. El atributo 42, en retirada, puede documentar formación adehesada. Su ausencia no la descarta. El 302 por sí solo indica pasto arbolado. [IGN, Estructura SIOSE AR, pp. 21–23](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=21). |
| 260 → familia 243 | Verificar disposición en manchas agrícolas y naturales, régimen y cultivo. [CLC 243](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-243.html) describe un mosaico típico con manchas naturales de más del 25 % y menos del 75 %. Es un criterio cartográfico de esa escala, no un porcentaje recuperado de SIOSE. Distinguir 24310 secano, 24320 regadío y 24330 prados. En las dos primeras, R y N distinguen orientación de laboreo, no régimen hídrico. |
| 260 → familia 244 | [CLC 244](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-244.html) requiere aprovechamiento agrario bajo arbolado forestal. El intervalo habitual de copa del 10–30 % en dehesa no basta. Acreditado el sistema, 24410 corresponde a pastos y 24420 a cultivos. 24400 es genérico. Hay coincidencia numérica de los tres perfiles en el motor, sin identidad semántica. |
| 340 → familia 324 o 333 | Verificar [transición o regeneración](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-324.html) frente a [vegetación escasa](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-333.html), típicamente del 10–50 % de cobertura. Examinar también 321–323. No usar la coincidencia del código 32400 para tratar una clara como matorral de transición. El perfil de zonas empantanadas no es candidato automático de 340. |

La heterogeneidad de las superficies y la estación afectan a la escorrentía en dehesas según [Schnabel, ensayo con lluvia simulada](https://doi.org/10.1111/j.1931-0846.2002.tb00147.x). [Rubio-Delgado y colaboradores, Agricultural Systems 218, 2024](https://doi.org/10.1016/j.agsy.2024.103973) diferencian elementos leñosos agrícolas como setos y sistemas agroforestales convencionales en Europa. Son razones para distinguir estructura y manejo. Ningún estudio proporciona la asignación del recinto español ni sustituye los valores SNCZI.

### Cambio reproducido con geometrías sintéticas

Con solape íntegro, el código anterior promovía 260 a 24400 con CLC 244 y 340 a 33300 con CLC 333. Una declaración R de 2026 con CLC 243 cambiaba 260 a 24320-R. [CLC2018](https://land.copernicus.eu/en/products/corine-land-cover/clc2018) tiene unidad mínima cartográfica de 25 ha. El filtro espacial del 98 % no acredita ni la contemporaneidad con la observación WFS ni el manejo de cada componente.

Ahora esos cruces se conservan como indicios en el contexto de revisión. En estas dos clases no sustituyen las hipótesis iniciales **24310-R** y **32400**, que se señalan como provisionales incluso si la familia auxiliar tiene un único vector de P₀. Las decisiones documentadas por el usuario siguen disponibles. Al volver a evaluar el estado, una nota automática antigua «Auxiliar WFS» por sí sola ya no otorga ese estatus a 260 o 340. No se reescriben los archivos previos. La comprobación de la justificación humana sigue siendo responsabilidad del revisor. El resto de clases no hereda esta excepción.

### Sensibilidad del P₀ básico

[Guía SNCZI, anejo II, tabla 2, pp. 292–294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=276). Diferencias en mm del segundo perfil menos el primero, orden A/B/C/D. Son variaciones locales, no medias de cuenca.

| Cambio | Pendiente <3 % | Pendiente ≥3 % según el motor |
|---|---|---|
| 24310-R → 24320-R | +17 / +6 / +3 / +3 | +11 / +5 / +3 / +3 |
| 24310-R → 24310-N | 0 / 0 / 0 / 0 | +2 / +2 / +2 / +2 |
| 24310-R → 24410 | +50 / +16 / +4 / 0 | +27 / +8 / +5 / +3 |
| 32400 transición → 32400 claras | −35 / −17 / −14 / −11 | −35 / −17 / −14 / −11 |
| 32400 transición → 33300 | −17 / −9 / −10 / −9 | −51 / −20 / −14 / −10 |

Amplitud máxima menos mínima en la matriz v3, sin interpretación probabilística.

| CODIIGE | Alternativas | Vectores distintos | <3 % A/B/C/D | ≥3 % A/B/C/D |
|---|---:|---:|---|---|
| 260 | 8 | 6 | 90 / 36 / 9 / 4 | 44 / 18 / 9 / 7 |
| 340 | 21 | 9 | 80 / 38 / 14 / 11 | 52 / 20 / 14 / 11 |

**Límite del 3 %.** La transcripción web de la p. 293 muestra >3 en 24420, frente a ≥3 en 24400 y 24410. Pendiente cotejar el signo en el facsímil. Se conserva y prueba la convención existente de incluir el 3 % en la banda superior. Para 24420, a 2 % se obtienen 80/35/17/10 y a 3 % y 4 % se obtienen 53/23/14/9. No se presenta la convención como corrección normativa.

La [Resolución de 26 de marzo de 2018, BOE-A-2018-7489](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia viveros 21100 y otras zonas de irrigación 21220 e incorpora la ponderación de cubiertas de invernadero. No traslada esos cambios a 243xx, 244xx ni 324xx. Se conserva la [base histórica](precision_generacion_po.md).

### Control y continuidad

- Cotejo de la matriz [XLSX v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx) con el catálogo de 46 clases y sus 178 alternativas WFS. En el [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf) se han comprobado las ocho cifras de cada una de las 29 alternativas revisadas. No se modifican filas, valores o estados de la matriz, por lo que se conservan ambos ficheros.
- 31 pruebas SIOSE, 19 de reglas y una de pestañas compartidas IC-5.2/SNCZI. Además, check_siose_wfs_auto.py y check_siose_automatic_mdt.py en PyQGIS. En el [ensayo de ráster y registro](../tests/test_siose_wfs_auxiliary.py) dos áreas iguales de grupo C llano dan (13 + 22)/2 = 17,5 mm. Una selección supervisada sintética 24410 da (17 + 22)/2 = 19,5 mm. No se ha consultado un recinto real ni calibrado el modelo.
- Pendiente para la siguiente revisión: 250 y 236, distinguir mezcla de cultivos anuales y permanentes, asociaciones de leñosos y regímenes hídricos mixtos. Revisar la fecha de SIGPAC frente a la observación del polígono antes de cambiar hipótesis de estas otras clases.

## 18/12/2026 · CODIIGE 236 y 250 · Composición agrícola y régimen hídrico

Base de revisión [92fbaec](https://github.com/jmdiez2026/HidroCAUMAX/commit/92fbaecc1659bd588dfcaa4dd74251da1f96944e). Se han examinado 18 alternativas de la matriz v3. La revisión resuelve qué puede deducir el programa de los atributos disponibles. La correspondencia de cada recinto sigue sujeta a la evidencia de ese recinto.

### Qué identifica realmente cada fuente

- **236 WFS, condicionada.** La [guía CODIIGE-CT, anexo B, pp. 45 y 51](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=45) admite asociaciones y mosaicos de frutales, viña u olivo sin separación de los monocultivos. Un cruce con CLC 223 no demuestra olivar puro. Los códigos **nativos 251 a 260** distinguen combinaciones concretas, desde viñedo con olivar hasta frutales con frutales de cáscara. No hay inversa única. Con el atributo nativo 31 se propone 24212 y con 32 se propone 24222. Hay que supervisar la estructura y el régimen. La presencia simultánea de 31 y 32 no se resuelve escogiendo uno. Véase [IGN, Estructura de la base SIOSE AR, pp. 21–22](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=21).
- **250 WFS, pendiente de supervisión.** Puede reunir prados, cultivos anuales y permanentes. Para reconstruir la mezcla se necesitan los componentes nativos, sus proporciones y su disposición. Por ejemplo, 210 herbáceo, 290 prado, 231 viñedo y 232 olivar pertenecen al catálogo nativo. Los dos últimos códigos no se deben trasladar por homonimia a CODIIGE. La asociación de anuales y permanentes en la misma parcela puede justificar [CLC 241](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-241.html). Las pequeñas parcelas yuxtapuestas pueden justificar [CLC 242](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-242.html). Mezclar cultivos no implica mezclar secano y regadío.
- **Riego y laboreo.** El atributo opcional de regadío en CODIIGE representa la fracción regada del cultivo. El porcentaje de cobertura del componente WFS tiene otro denominador, la unidad cartográfica. El lector de [declaraciones SIGPAC](https://sigpac-hubcloud.es/html/mvt/descServicio.html) usa geometría, año del expediente y régimen declarado S/R. No extrae el producto declarado. R en SIGPAC indica regadío, mientras que R y N en los perfiles de laboreo distinguen máxima pendiente y curvas de nivel. La pendiente por sí sola no acredita la práctica.
- **Criterio para revisar.** Exigir concordancia de la fecha de observación, geometría, cobertura y atributo que distingue las alternativas. Comprobar la persistencia si cambia la fecha. Una coincidencia de año o incluso un recubrimiento total de [CLC2018, unidad mínima de 25 ha](https://land.copernicus.eu/en/products/corine-land-cover/clc2018) no aporta el desglose que falta. No se usa el WMS visual.

### Perfiles equivalentes y sensibilidad

[Guía SNCZI, anejo II, tabla 2, pp. 291–292](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=275). P₀ básico en mm, siempre en orden A/B/C/D. La igualdad entre códigos es **numérica exacta** en las ocho posiciones. No demuestra que los usos sean idénticos.

| Condición que hay que documentar | Perfil | Pendiente <3 % | Pendiente ≥3 % |
|---|---|---|---|
| Anuales y permanentes en secano | 24110 = 24213 | 66 / 29 / 15 / 10 | 39 / 20 / 12 / 8 |
| Anuales y permanentes en regadío | 24120 = 24223 | 106 / 48 / 22 / 15 | 75 / 33 / 18 / 14 |
| Mosaico de permanentes en secano | 24212 | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |
| Mosaico de permanentes en regadío | 24222 | 95 / 42 / 22 / 15 | 80 / 34 / 19 / 14 |
| Anuales con prados en secano | 24211-R | 30 / 19 / 13 / 10 | 26 / 15 / 9 / 6 |
| Anuales con prados en secano | 24211-N | 30 / 19 / 13 / 10 | 28 / 17 / 11 / 8 |
| Anuales con prados en regadío | 24221-R | 47 / 25 / 16 / 13 | 37 / 20 / 12 / 9 |
| Anuales con prados en regadío | 24221-N | 47 / 25 / 16 / 13 | 42 / 23 / 14 / 11 |
| Mosaico de secano y regadío | 24230-R | 37 / 22 / 14 / 11 | 31 / 17 / 10 / 8 |
| Mosaico de secano y regadío | 24230-N | 37 / 22 / 14 / 11 | 34 / 20 / 13 / 10 |

En el motor, 22100, 22210 y 22300 comparten vector con 24212, y 22223 con 24222. Solo si se acreditan la composición anual y permanente y un régimen común puede resultar indiferente para P₀ la diferencia entre asociación y mosaico 24110/24213 o 24120/24223. En cambio, confundir 24221-R con 24223 cambia P₀ en +59/+23/+6/+2 mm por debajo del 3 % y +38/+13/+6/+5 mm a partir del 3 %.

| CODIIGE | Alternativas | Vectores distintos | Máximo menos mínimo <3 % | Máximo menos mínimo ≥3 % |
|---|---:|---:|---|---|
| 236 | 8 | 4 | 58 / 20 / 8 / 4 | 49 / 17 / 9 / 6 |
| 250 | 10 | 8 | 76 / 29 / 9 / 5 | 49 / 18 / 9 / 8 |

Son amplitudes de escenarios de la matriz, sin probabilidades ni interpretación como error observado. La [actualización de la 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) afecta a viveros 21100, otras zonas de irrigación 21220 y ponderación de cubiertas de invernadero. Se mantiene la tabla histórica para estos perfiles agrícolas.

En un olivar de Córdoba, [Gómez y colaboradores, 2009](https://doi.org/10.1016/j.still.2008.05.005) observaron durante siete años coeficientes medios anuales de escorrentía de 11,9 % sin laboreo con herbicida, 3,1 % con laboreo convencional y 1,2 % con cebada de cubierta. En seis emplazamientos de España, Francia y Portugal, [Gómez y colaboradores, 2011](https://doi.org/10.1111/j.1475-2743.2011.00367.x) encontraron reducciones en dos, sin reducción significativa general. La especie por sí sola no describe el manejo ni la respuesta. Esos coeficientes anuales no se convierten en P₀ de evento ni permiten asignar la dirección del laboreo.

### Corrección, pruebas y continuidad

En el ensayo de solape íntegro con CLC 242, observación sintética de 2016 y SIGPAC R de 2026, el programa cambiaba 236 a 24222 y 250 al primer candidato 24221-R sin acreditar prado ni laboreo. Ahora conserva como hipótesis visibles **24212 para 236 y 24230-R para 250**. Mantiene los indicios para revisión incluso si la fecha falta o coincide. Se conservan las elecciones humanas para el mismo inventario. Una hipótesis humana sin fuente sigue siendo provisional. Al revisar 236, 250, 260 y 340, una antigua sugerencia automática no prevalece como si la hubiera documentado el usuario. No se reescriben archivos previos ni se cambia la regla de fecha de las demás clases.

- [Pruebas de alternativas y ráster](../tests/test_siose_wfs_auxiliary.py). Se comprobaron los diez códigos nativos, los pares de perfiles, el orden de las alternativas y las coberturas parciales o contradictorias. En celdas de 25 m con 60 % de 236 y 40 % de 250, cuatro grupos de igual superficie dan 59,8/29,2/17/12,8 mm al 2 % y 49,6/23,6/13/9,2 mm al 3 %. Medias de 29,70 y 23,85 mm. Superficie contabilizada del 100 % en ambos escenarios sintéticos.
- Pasaron 35 pruebas SIOSE, 19 de reglas internas y CLC y 2 de [diálogos compartidos](../tests/test_basin_analysis_tabs.py) en IC-5.2 y SNCZI. También pasaron los controles PyQGIS `check_siose_wfs_auto.py` y `check_siose_automatic_mdt.py`. No se hizo validación empírica.
- [XLSX v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx) cotejado con 46 clases, 178 alternativas y 62 códigos nativos posibles. Se comprobaron en el [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf) los vectores de las 18 alternativas. El cambio afecta al uso de indicios durante el cálculo. Se conservan matriz y exportaciones al no variar filas, valores ni estados.
- Próxima revisión propuesta para 231, 232 y 235 CODIIGE. Distinguir especie, riego efectivo frente a superficie regable y desfase de campaña antes de revisar los perfiles de frutales.

## 18/12/2026 · CODIIGE 231, 232 y 235 · Especie, frutos secos y riego

Continuación de [5b0adec](https://github.com/jmdiez2026/HidroCAUMAX/commit/5b0adec79db2a9d38dfd05ae6fcec0f39a1f05cd). Se revisaron las ocho candidaturas WFS de estas tres clases y se corrigió una asociación nativa. Se mantiene la tabla histórica.

### Alcance de las equivalencias

La [guía CODIIGE-CT v2.4, anexo B, pp. 44–45](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=44), el [catálogo nativo IGN, coberturas y atributos](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=20) y el [manual SIOSE AR v3.4, apartados 224 y 241](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.4.pdf) permiten separar las clases siguientes.

| WFS | Relación nativa | Decisión sobre el uso español |
|---|---|---|
| 231 cítrico | 222, coincidencia de categoría | 22221 identifica el cítrico. Contrastar con 22210 si se acredita secano. La categoría por sí sola no prueba el riego. |
| 232 no cítrico | 223 o 224. No se recupera cuál de los dos desde 232 | 22210 en secano. Distinguir 22222 tropical de 22223 otros frutales en regadío por especie acreditada. El motor nativo propone para 224 con atributo 32 únicamente 22223. |
| 235 otros leñosos | 241 como posibilidad condicionada al tipo de cultivo permanente | Supervisar especie, aprovechamiento y régimen. 22200 es una aproximación. Revisar 22210 o 22223 solo si procede la analogía con frutales. Se excluye la producción maderera. |

**Corrección bidireccional de la matriz.** CODIIGE asigna expresamente los frutos secos a frutal no cítrico. El código nativo 224 comprende, entre otros, almendro y pistacho. Por ello se retira 224 de 235, categoría residual que incluye chumbera y morera. Se conserva 224 en 232 y como posible componente de una combinación 250. La [familia europea CLC 222](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-222.html) admite frutos secos, cítricos, tropicales e incluso morera industrial. No discrimina su subtipo español. Los códigos 231 y 232 **nativos** siguen designando viñedo y olivar.

### Evidencia y cambio de cálculo

El [INE, EEEA 2023, p. 2](https://www.ine.es/dyngs/Prensa/mEEEA2023.pdf#page=2) diferencia la capacidad de regar de la aplicación efectiva de agua durante una campaña. Es una distinción estadística que no determina por sí sola el subtipo CLC. El lector de [FEGA](https://sigpac-hubcloud.es/html/mvt/descServicio.html) usa el sistema de explotación declarado y año de expediente. No utiliza el producto ni mide el aporte de agua. Los atributos nativos 31 y 32 identifican secano y regadío regado. Su ausencia en la observación WFS no justifica imputar ninguno de ellos. El color WMS no interviene.

Ensayo sintético con recubrimiento íntegro por CLC2018 222, observación de 2016 y SIGPAC de 2026. La propuesta anterior era provisional, pero ya cambiaba el perfil calculado. El cambio actual deja la declaración en el contexto de revisión y evita esa sustitución. Ni la coincidencia del año ni el filtro geométrico del 98 % bastan como prueba. Para cambiar el perfil se debe revisar la geometría, cobertura efectiva, campaña y atributo decisivo. Se preservan las decisiones del usuario para el mismo inventario. Una hipótesis sin fuente sigue siendo provisional.

| Clase y declaración posterior | Propuesta anterior | Hipótesis inicial conservada | Pendiente de comprobación |
|---|---|---|---|
| 231 S | 22210 | 22221 | Secano efectivo en la fecha del polígono |
| 232 R | 22223 | 22210 | Especie y régimen histórico |
| 235 S | 22210 | 22200 | Tipo de leñoso y pertinencia del perfil frutal |

### Sensibilidad local de P₀ en mm

Se cotejaron 48 valores del motor con la transcripción de la [Guía SNCZI, anejo II, tabla 2, p. 291](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=275), incluyendo 22220 como control externo a las ocho candidaturas. No se añade esa fila a la selección WFS. La [tabla 2.3 de la 5.2-IC consolidada](https://cdn.transportes.gob.es/portal-web-transportes/carreteras/normativa_tecnica/07_drenaje/52ic_fom2982016_err_fom1852017_res180326_consolidado.pdf#page=31) coincide aquí. La [resolución de 26 de marzo de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia viveros 21100 y otras zonas de irrigación 21220 e incorpora la ponderación de invernaderos. No se extrapola a esta familia.

| Perfil | <3 % A/B/C/D | ≥3 % A/B/C/D |
|---|---|---|
| 22210 | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |
| 22200, 22220, 22221, 22222 y 22223 | 95 / 42 / 22 / 15 | 80 / 34 / 19 / 14 |
| Segunda fila menos primera | +20 / +8 / +3 / +1 | +18 / +6 / +4 / +4 |

La igualdad numérica entre 22222 y 22223 permite acotar el P₀ si solo falta decidir entre esos dos usos. No permite identificar la especie. La diferencia respecto a 22210 mide sensibilidad tabular. No expresa un efecto causal del riego ni una corrección observada de la media de cuenca.

En almendros de Lanjarón, [Durán Zuazo y colaboradores, 2012](https://doi.org/10.14295/cs.v3i2.110) observaron diferencias de escorrentía entre tipos de cubierta en parcelas con pendiente del 35 %. En clementinos del este español, [Keesstra y colaboradores, 2019](https://doi.org/10.1016/j.catena.2018.11.007) estudiaron la respuesta al acolchado con lluvia simulada. El [metaanálisis internacional de Liu y colaboradores, 2021](https://doi.org/10.1016/j.catena.2020.105085), basado en 85 publicaciones, identifica dependencia del tipo de cubierta, pendiente y clima. Estas medidas no se trasladan como factores de ajuste al umbral de evento.

### Reproducción y continuidad

- [Pruebas WFS](../tests/test_siose_wfs_auxiliary.py) con campaña distinta, coincidente y fecha ausente. Control de 31/32 contradictorios y de los cinco perfiles en ráster sintético de 25 m con cuatro grupos y pendientes del 2 % y 3 %. [Revisión compartida](../tests/test_basin_analysis_tabs.py) en IC-5.2 y SNCZI con propuesta automática anterior y elección humana documentada.
- Pasaron 38 pruebas SIOSE, 19 de reglas internas y CLC, 2 de diálogos y los controles PyQGIS check_siose_wfs_auto.py y check_siose_automatic_mdt.py. Sin ensayo en cuencas reales.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx) corregido en D28 de WFS CODIIGE y D28 de SIOSE nativo. Comprobadas 46 clases, 178 candidaturas y 62 coberturas nativas contra el módulo. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf) corregido en páginas 9 y 22. Se preserva la versión base impresa de la matriz y se registra aquí la enmienda.
- Siguiente revisión propuesta para 121 y 122. Distinguir actividad agraria, vivero, edificación y sellado antes de asignar el perfil a instalaciones mixtas. Queda abierta la recuperación de especie y riego para los casos sin documentación contemporánea.

## 18/12/2026 · CODIIGE 121 y 122 · Granjas, instalaciones forestales y viveros

Base [76152e4](https://github.com/jmdiez2026/HidroCAUMAX/commit/76152e4ac0b4e6ea18e9d3fc24751c8daa7a3fd7). Cinco candidaturas WFS, cuatro filas históricas y tres vectores distintos de P₀. Se corrige una inferencia automática de cero y se precisa el alcance de ambas clases. La evidencia disponible no identifica la actividad de cada recinto.

### Distinguir cobertura, uso y actividad

- **121 WFS, condicionada.** La [guía CODIIGE-CT v2.4, anexo B, pp. 47–48](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=47) abarca instalaciones agrícolas, ganaderas y piscifactorías. Excluye los campos de cultivo. La lámina de agua artificial de una piscifactoría puede figurar separadamente como 514. Solo se pondera si se identifica por geometría o fracción declarada, sin contarla dos veces. [CLC 121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) también admite explotaciones ganaderas intensivas. Ni esa familia ni una nave aislada justifican clasificar toda la unidad como industrial. Revisar patios, corrales, naves, función y drenaje efectivo.
- **122 WFS, condicionada.** Incluye viveros y excluye el bosque anexo. [CLC 211](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-211.html) incluye viveros de frutales, entre otras tierras arables, y excluye los vitícolas. [CLC 324](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-324.html) admite viveros forestales situados dentro del bosque. No existe una correspondencia única de la palabra vivero con 21100. Identificar producción en suelo o contenedor, secano, captación de lluvia y superficies afectadas antes de elegir una analogía.
- **SIOSE AR nativo.** El [IGN, estructura v3.3, anexos de coberturas y usos](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=20) distingue 101 edificación, 104 pavimento o sellado, 106 balsas y estanques, 111 otras construcciones, 121 suelo no edificado y 122 zona abierta. Los dos últimos números no equivalen a los homónimos WFS. Los usos 1120 infraestructuras agrícolas, 1200 silvicultura y 1410 acuicultura aportan contexto. El motor propone la variante granjas cuando corresponde por 1120. Estos usos no miden el área impermeable. No se asigna agua por toda la extensión de una explotación ni se deducen atributos de una imagen WMS.

El [MAPA, códigos de buenas prácticas, anexo 7](https://www.mapa.gob.es/dam/mapa/contenido/desarrollo-rural/temas/gestion-sostenible-de-regadios/2.-actuaciones_2022/2.1.1.1.plan-nacional-de-regadios/programa-de-vigilancia-ambiental-del-pnr/anejo_7_codigos_bpa.pdf#page=66) diferencia lluvia limpia de aguas de corrales y ordeño. El [estudio de patios ganaderos en Gales, 2021](https://doi.org/10.1111/wej.12700) documenta la conducción a humedales de tratamiento. Un [estudio de vivero en contenedor en EE. UU., 2019](https://doi.org/10.1016/j.scitotenv.2019.02.326) separó siete episodios de riego y cinco de precipitación. Estas diferencias de drenaje justifican examinar el recinto. Ninguno de estos trabajos proporciona una conversión directa a P₀ español.

### Perfiles, pendiente y cambio normativo

Se cotejaron 16 valores de la transcripción de la [Guía SNCZI, anejo II, tabla 2, p. 290](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274) con las dos bandas del motor. Valores en mm, A/B/C/D. El sufijo de la clave interna distingue filas que comparten cinco cifras.

| Fila | <3 % | ≥3 % |
|---|---|---|
| 12100-granjas | 24 / 14 / 8 / 6 | 24 / 14 / 8 / 6 |
| 12100 industrial y comercial | 6 / 4 / 3 / 3 | 6 / 4 / 3 / 3 |
| 12120 equipamiento y servicios | 6 / 4 / 3 / 3 | 6 / 4 / 3 / 3 |
| 21100-viveros en secano, SNCZI histórico | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| 21100-viveros, 5.2-IC actualizada en 2018, solo comparación | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |

**Equivalencia numérica exacta** entre el 12100 industrial y 12120. En cambio, confundir los dos 12100 modifica el umbral en 18/10/5/3 mm en valor absoluto para ambas pendientes. Pasar de instalación a vivero histórico resta 6/4/3/3 mm. La [resolución de 26 de marzo de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia la fila de viveros de la 5.2-IC, además de 21220 y el tratamiento de cubiertas de invernadero. El motor conserva el cero histórico. No se interpreta ese valor como medición de impermeabilidad total ni se aplica como valor de la normativa de carreteras actualizada.

### Cambio reproducido y límites

Con geometrías sintéticas de observación de 2016 y un solape del 100 % con CLC2018 211, la versión anterior seleccionaba 21100-viveros para 122 porque solo quedaba una candidatura de esa familia. El filtro espacial no demuestra que exista un vivero de secano en la fecha del polígono. Se conserva el indicio, pero la propuesta sigue siendo **12100 provisional**. En 121 se mantiene **12100-granjas provisional**. Los cruces 121 con 512 y 122 con 324 requieren inspección. No se consideran prueba de incompatibilidad por carecer de fila directa en las candidaturas.

El diálogo y la escritura de resultados exigen justificación para aplicar 21100-viveros tanto en WFS como en nativo. Una nota automática o la de otro uso no basta. Se solicita fuente y fecha. El programa comprueba que exista una justificación distinta de los mensajes automáticos y de las hipótesis sin fuente. El revisor debe comprobar la veracidad, la fecha y el alcance espacial. Las decisiones justificadas se conservan sobre el mismo inventario. No se reescriben proyectos guardados. Al recalcular, una elección manual anterior de vivero sin respaldo requiere revisión y una propuesta automática se evalúa de nuevo.

### Verificaciones y continuación

- 41 pruebas SIOSE, 19 de reglas internas y CLC y 3 de [diálogos comunes](../tests/test_basin_analysis_tabs.py) superadas. Se ejercitó el botón de aceptación en IC-5.2 y SNCZI con y sin justificación.
- En el [ensayo sintético de ráster](../tests/test_siose_wfs_auxiliary.py) las cinco variantes se probaron al 2 % y al 3 %. Una mezcla de 60 % granjas y 40 % viveros históricos da 14,4/8,4/4,8/3,6 mm. El cero conserva su área y la fracción válida es 100 %. Media de 7,8 mm con igual área por grupo.
- Cuatro ejecuciones PyQGIS superadas. [Control WFS](../tests/check_siose_wfs_auto.py) normal, con --conflict y con --forestry, además de [cambio automático de MDT](../tests/check_siose_automatic_mdt.py). En --forestry, 122 con CLC 211 y grupo C da 3 mm provisionales a 25 m y al reabrir sin red a 5 m. No hubo validación empírica.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx) actualizado en Validación WFS, O11:P12. Se cotejaron las 46 clases, 178 candidaturas, 62 coberturas nativas y 46 fichas de validación con los módulos. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf) corregido en p. 2 y comprobado en sus 31 páginas. No cambian el catálogo ni los valores.
- Próxima revisión propuesta para 514, 512 y 513 WFS. Separar estanques de acuicultura, balsas artificiales, canales, lagos y embalses. Revisar en particular si la etiqueta de acuicultura se ha confundido con la geometría de agua.

## 18/12/2026 · CODIIGE 512, 513 y 514 · Agua, vasos y recintos

Base [6d0ceda](https://github.com/jmdiez2026/HidroCAUMAX/commit/6d0ceda5d6f06c6fdb566a61a9a7dcc7ccae693f). Se completa la revisión documental propuesta tras 121 y 122. La clasificación web es la del WFS SIOSE AR 2017, sin extraer atributos del color del WMS. Las flechas implícitas en cada fila son posibilidades de interpretación, sin reconstrucción de atributos nativos ausentes.

| CODIIGE web | Cobertura nativa compatible | Perfil de cinco cifras | Alcance de la decisión |
|---|---|---|---|
| 512 Lago o laguna | 513 | 51210 continental o 52100 costera | Condicionada. Comprobar influencia mareal y comunicación marina, que puede ser intermitente. La proximidad al litoral no basta. |
| 513 Embalse | 514 | 51220 | Correspondencia funcional exacta para la lámina represada en un cauce. Excluir el hormigón de la presa y otras obras diferenciadas. |
| 514 Lámina artificial | 515 Canal | 51120 | Condicionada a identificar la conducción. El 511 web también admite canales. |
| 514 Lámina artificial | 106 Balsa o estanque, 105 Piscina | 51220 o 51210 | Analogías del perfil de agua libre. El tipo de vaso y su estado durante el episodio requieren supervisión. |

### Criterio y límites de la evidencia

- [IDEE, CODIIGE-CT v2.4, anexo B, p. 48 del PDF](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=48) separa las depresiones naturales, el represamiento y las láminas sobre depósitos construidos. El 514 web incluye el agua de las piscifactorías y pequeñas canalizaciones. El **514 nativo** designa embalses. Véanse [IGN, Manual de fotointerpretación SIOSE AR v3.9, pp. 3–4](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=10) y [p. 32](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=39).
- [IGN, estructura de la base, tablas de coberturas, atributos y usos](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=20). El uso acuícola 1410 no cuantifica la superficie inundada. Los atributos 51, 52 y 53 describen permanencia, sin certificar llenado en una fecha. No se asigna agua a edificios, caminos, taludes o al conjunto de la explotación por su actividad.
- Las guías europeas de Copernicus ayudan a interpretar la generalización. [CLC 142](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-142.html) incluye piscinas con su infraestructura deportiva. [CLC 512](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-512.html) admite estanques temporalmente secos si están cubiertos de agua la mayor parte del año y puede agrupar diques. [CLC 511](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-511.html) aplica un ancho cartográfico que no debe trasladarse a una celda del MDT. [CLC 521](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-521.html) admite comunicación solo con marea alta. Estas familias europeas no acreditan por sí solas la subclase española.
- [Martínez Álvarez et al. (2008), Agricultural Water Management](https://www.sciencedirect.com/science/article/pii/S0378377408000917) estudian la evaporación regional de balsas de riego del sureste español. Sus balances no calibran P₀ de evento. [USACE, HEC-HMS, Reservoir Modeling Concepts and Equations](https://www.hec.usace.army.mil/confluence/hmsdocs/hmstrm/reservoir-modeling/reservoir-modeling-concepts-and-equations) distingue entrada, almacenamiento y salida. Un umbral cero sobre agua no implica vertido inmediato a la red.

La documentación más reciente aclara las categorías. Para transferir evidencia a 2017 se exige comprobar fecha de observación, correspondencia geométrica, fracción cubierta y atributo decisivo. No se incorporó cartografía auxiliar en esta revisión. Si falta evidencia del estado del vaso, queda pendiente su supervisión. Una fracción declarada en una unidad mixta se pondera una sola vez, sin localizarla artificialmente dentro del polígono.

### P₀ histórico y normalización de códigos

[Guía SNCZI, anejo II, tabla 2, p. 290](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274) y [p. 294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=278). Vectores en mm por orden A/B/C/D. El laboreo no interviene.

| Perfil | Pendiente < 3 % | Pendiente ≥ 3 % |
|---|---|---|
| 51120 canal, 51210 lago, 51220 embalse, 52100 laguna costera | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| 14220 resto de instalaciones deportivas y recreativas | 53 / 23 / 14 / 10 | 53 / 23 / 14 / 10 |
| 11220 urbanizaciones exentas o ajardinadas | 24 / 14 / 8 / 6 | 24 / 14 / 8 / 6 |

La guía imprime 51120 para canales y también para embalses. Repite filas de lagos y embalses con mención al almacenamiento. La [resolución de 26 de marzo de 2018 sobre la 5.2-IC](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) corrige en esa norma el embalse a 51220 y agrupa las duplicidades sin cambiar los valores. Se conserva la normalización ya existente en el motor y la parametrización histórica del SNCZI.

**Consecuencia cuantitativa.** Las seis combinaciones web tienen equivalencia numérica exacta para las dos bandas. El 51220 inicial de 514 solo representa ese perfil común. Para 105 nativo se retiran las propuestas de recinto 14220 y 11220. Si antes se aplicó una de ellas sobre una lámina libre ahora comprobada, la reducción local en mm es el vector de su fila. En una superficie mixta, la reducción media se pondera por la fracción afectada. Es una sensibilidad teórica, sin estimar errores observados.

### Cambios, pruebas y continuación

- En 105 se ofrecen 51220 y 51210 como analogías sin selección automática. Se pide justificación al aceptar y al escribir, también al recalcular decisiones antiguas sin respaldo. El programa comprueba que exista una nota específica distinta de los mensajes automáticos. Corresponde al revisor verificar su contenido. Se conserva la lectura de propuestas históricas.
- Al recalcular el mismo inventario, una elección manual alternativa de agua sin fuente se conserva como hipótesis. Antes se confundía con una recomendación automática y podía volver al subtipo predeterminado. El aviso distingue la estabilidad del valor de la certeza del uso. En ambos diálogos se reprodujo además la transferencia de la nota de un embalse al elegir un canal. Ahora cada opción de 512, 513 y 514 y de la piscina nativa tiene su propia nota durante la edición. Al volver a la opción original se recupera su texto.
- Superadas 44 pruebas SIOSE, 19 de reglas internas y CLC y 4 del [diálogo común](../tests/test_basin_analysis_tabs.py) en IC-5.2 y SNCZI. El [ensayo de ráster](../tests/test_siose_wfs_auxiliary.py) cubre las seis posibilidades al 2 % y al 3 %. Con 75 % de 12100-granjas y 25 % de 514 se obtienen 18 / 10,5 / 6 / 4,5 mm, con media de 9,75 mm para áreas iguales de los cuatro grupos. El cero es dato válido.
- Cinco ejecuciones PyQGIS satisfactorias. [WFS](../tests/check_siose_wfs_auto.py) normal, `--conflict`, `--forestry`, `--water` y [cambio de MDT](../tests/check_siose_automatic_mdt.py). En el caso 514, el canal elegido y sus 0 mm se mantienen al reabrir sin red y pasar de 25 a 5 m. Datos sintéticos, sin contraste con cuencas ni ráster oficial.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx) con 29 celdas actualizadas. Cotejadas 46 clases web, 178 candidaturas web, 46 fichas, 62 coberturas nativas y 178 alternativas nativas. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf) actualizado en pp. 7, 21 y 24. Las otras 28 páginas se compararon mediante renderizado. La versión de portada identifica la base de la matriz.
- Próxima revisión propuesta para CODIIGE 411, 413 y 414. Diferenciar humedad estacional, vegetación de marisma, influencia mareal y salinas en explotación o abandonadas.

## 18/12/2026 · CODIIGE 411, 413 y 414 · Humedales, marismas y salinas

Base [657beec](https://github.com/jmdiez2026/HidroCAUMAX/commit/657beec3eeef3d8047f713b8abaf0643a7c807e5). Continuación de la revisión del agua libre. Se han contrastado los catálogos y perfiles y ensayado el motor con geometrías sintéticas. Queda aplazado el contraste empírico.

### Qué determina la clase y qué falta comprobar

| WFS 2017 | SIOSE AR nativo compatible | Fila o perfil | Decisión |
|---|---|---|---|
| 411 zona húmeda y pantanosa | 400, categoría más amplia | 41000 impreso, 41100 en el motor | Condicionada. Mantener 2 mm provisionales. La inundación estacional por sí sola tampoco prueba turba. |
| 411 con indicio CLC 324 | Verificar cobertura real y vegetación del polígono | 32400-empantanadas | Supervisión obligatoria para cambiar a esta fila. Justificar simultáneamente régimen de inundación y estructura leñosa compatibles con la particularidad pantanosa. |
| 413 marisma | 421 si se confirma el carácter mareal | 42100 | Exacta para marisma litoral compatible. Si solo hay inundación fluvial interior, revisar 41100. Coincidencia numérica exacta entre ambas filas. |
| 414 salina | 423 en su acepción de evaporación | 42200 | Correspondencia directa para salina de evaporación activa o en abandono reciente con estructura reconocible. Verificar cambios de estado. |
| Sin inferencia desde 414 | 423 también admite mina de sal | 13100 | Solo con extracción de sal a cielo abierto comprobada en superficie. No aplicar a galerías subterráneas por su proyección ni a todas las instalaciones de una parcela. |

**Definiciones nacionales.** [IDEE, CODIIGE-CT v2.4, anexo B, pp. 49 y 51 del PDF](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=49) admite influencia fluvial o mareal en 413 y recoge salinas interiores y marítimas en 414. El [IGN, Manual de fotointerpretación SIOSE AR v3.9, pp. 28–29](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=35) restringe la marisma nativa 421 a un contexto mareal y excluye cultivos. Su 423 abarca también minas de sal. Estos manuales ayudan a interpretar las etiquetas, sin acreditar el estado local en 2017.

**Criterios europeos.** [CLC 411](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-411.html) comprende también humedales salinos interiores. [CLC 324](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-324.html) reúne sucesión forestal, degradación, regeneración y otras situaciones. El criterio de cobertura leñosa superior al 50 % aparece en la particularidad de márgenes de turberas arbolados. No constituye un umbral general del SNCZI ni habilita un cambio automático por densidad. [CLC 421](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-421.html) identifica marismas costeras. [CLC 423](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-423.html) corresponde a llanuras intermareales, distintas del **423 nativo**.

[CLC 422](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-422.html) contempla los diques y depósitos del complejo salinero y admite el abandono reciente. Tras abandono prolongado y recolonización, revisar la vegetación y la conexión mareal antes de proponer marisma. No aplicar una antigüedad fija ni atribuir 42100 a toda salina interior abandonada. [CLC 131](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-131.html) incluye expresamente explotaciones a cielo abierto de sal gema. La correspondencia con 13100 es una propuesta condicionada de HidroCAUMAX. El WFS 414 no recibe esta alternativa.

**Literatura y alcance.** El [estudio de Agua Amarga, España, Catena, 2022](https://www.sciencedirect.com/science/article/pii/S0341816222004155) documenta la colonización por vegetación de marisma después del abandono y los cambios de alimentación hídrica. [Almeida et al., Ocean & Coastal Management 92, 2014, pp. 40–49](https://doi.org/10.1016/j.ocecoaman.2014.02.008) combinan vegetación, fotografías y cartografía histórica en el Algarve. Ambos respaldan revisar la trayectoria y el estado actual. No proporcionan una calibración de P₀. Para resolver un recinto se pide fuente, fecha de observación compatible, geometría, superficie efectiva y atributo discriminante. Los colores WMS, la salinidad por sí sola y la antigüedad nominal del producto no lo resuelven.

### Sensibilidad de P₀ y control normativo

Valores históricos en mm por orden A/B/C/D según la Guía SNCZI, anejo II, tabla 2, [p. 290](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274) y [p. 294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=278). El laboreo no interviene.

| Fila | < 3 % | ≥ 3 % |
|---|---|---|
| 41000 histórico / 41100 interno, humedal | 2 / 2 / 2 / 2 | 2 / 2 / 2 / 2 |
| 32400 zonas empantanadas | 60 / 24 / 14 / 10 | 60 / 24 / 14 / 10 |
| 32400 matorral boscoso de transición | 75 / 34 / 22 / 16 | 75 / 34 / 22 / 16 |
| 32400 claras de bosques | 40 / 17 / 8 / 5 | 40 / 17 / 8 / 5 |
| 42100 marisma | 2 / 2 / 2 / 2 | 2 / 2 / 2 / 2 |
| 42200 salina | 5 / 5 / 5 / 5 | 5 / 5 / 5 / 5 |
| 13100 extracción minera | 16 / 9 / 6 / 5 | 16 / 9 / 6 / 5 |
| 42300 llanura intermareal | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |

La [tabla de la 5.2-IC publicada por Transportes](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384#page=35) emplea 41100 para humedales y conserva los 2 mm. La [resolución de 26 de marzo de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) enumera cambios para viveros, irrigación, lagos y embalses. No atribuirle la diferencia 41000/41100. Se mantiene la identificación interna previa y no se modifica ningún umbral ni grupo hidrológico.

### Fallos reproducidos, controles y pruebas

- En la base anterior, un polígono sintético puro 411 con coincidencia espacial completa con CLC2018 324 seleccionaba automáticamente 32400-empantanadas. El filtrado dejaba una única opción de esa familia dentro de las candidaturas. No acreditaba cuál de las tres filas 32400 describía el terreno. Ahora la geometría y el indicio se conservan para revisión y la hipótesis sigue en 41100. Cambiar a la variante empantanada supone **+58/+22/+12/+8 mm** en la superficie afectada.
- El 423 nativo sin atributos seleccionaba automáticamente 42200. Ahora requiere documentar la decisión. Si se demuestra minería a cielo abierto, 13100 supone **+11/+4/+1/0 mm** respecto a la evaporación. La opción de mina no se propaga al WFS 414. Pasar de salina a marisma documentada resta 3 mm en cada grupo.
- La interfaz y la escritura de resultados controlan que exista justificación específica. El software separa notas al cambiar de opción y descarta como respaldo las etiquetas automáticas. La veracidad y representatividad espacial y temporal del texto requieren revisión humana. Se mantienen legibles los registros anteriores. Al recalcular se reevalúan recomendaciones automáticas y se pide revisar la salina nativa sin respaldo.
- Superadas 47 pruebas SIOSE, 19 de reglas internas y CLC y 5 de [interfaz compartida](../tests/test_basin_analysis_tabs.py) en IC-5.2 y SNCZI. El [ensayo de ráster](../tests/test_siose_wfs_auxiliary.py) cubre los cuatro grupos a 2 % y 3 %. Con 60 % de 413 y 40 % de 414 la media es 3,2 mm y la cobertura válida es del 100 %.
- Seis comprobaciones PyQGIS satisfactorias. [Flujo WFS](../tests/check_siose_wfs_auto.py) normal, `--wetland`, `--water`, `--forestry`, `--conflict` y [cambio de MDT](../tests/check_siose_automatic_mdt.py). En `--wetland` se simula una recomendación auxiliar antigua en el registro portable. Al reabrir sin red y recalcular a 5 m se mantienen los 2 mm provisionales comprobados a 25 m.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx) cotejado con el motor en las 46 clases web, 178 alternativas web, 46 fichas, 62 coberturas nativas y 179 alternativas nativas. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf) revisado en pp. 6, 7, 23 y 31, con las otras 27 páginas idénticas al renderizar. La portada conserva la versión base.
- Siguiente conjunto propuesto para CODIIGE 351, 352 y 354. Investigar ramblas frente a arenales, roca desnuda, espacios con vegetación escasa y cambios de perfil con la pendiente.

## 19/12/2026 · CODIIGE 351, 352 y 354 · Arenales, roquedos y suelo desnudo

Base [b6b81a3](https://github.com/jmdiez2026/HidroCAUMAX/commit/b6b81a3309606b812ed90f35da9b0287b7d831f6), versión 1.0.203. Se continúa la investigación propuesta después de los humedales. No se modifica la descarga WFS ni se contrasta P₀ con cuencas reales.

### Diferencias de significado que afectan al perfil

| WFS 2017 | Nativo compatible | CLC / fila SNCZI | Grado de correspondencia |
|---|---|---|---|
| 351 playa, duna o arenal | 331 | 33110 | Directa en la clase definida, con verificación de la extensión y el sustrato. Un código CLC 331 a tres cifras por sí solo no permite aplicar 152 mm. |
| 352 roquedo | 330, 351 (acantilado), 354 (lava) | 33200/33210/33220/33230 y 33120 | Condicionada. Solo 33200 es la hipótesis inicial. Distinguir roca maciza, bloques sueltos, afloramiento, edad de la lava y cauce torrencial con gravas. |
| 354 suelo desnudo | Principalmente 330 | 33300/33310/33320/33330 y 33120 | Condicionada. Mantener 33300 provisional. Para 33320 verificar erosión activa y para 33120 verificar el cauce y su régimen. Las alternativas para parcelas abiertas no prueban 354. |

El [IDEE, CODIIGE-CT v2.4, anexo B, p. 46 del PDF](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=46) incluye tanto roca aflorante como cauces torrenciales pedregosos en 352. El 351 se refiere a depósitos arenosos. El 354 incluye aridez y erosión. El [IGN, Manual de fotointerpretación SIOSE AR v3.9, pp. 24–27](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=31) emplea 330 para terreno con vegetación escasa o ausente, incluyendo canchales. El 351 nativo identifica acantilados y el 354 nativo coladas. Su homonimia numérica con WFS no permite intercambiar códigos.

Las [definiciones Copernicus de CLC 331](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-331.html) comprenden playas, gravas y lechos de cursos episódicos con cobertura vegetal muy escasa. [CLC 332](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-332.html) incluye taludes de derrubios, afloramientos y materiales volcánicos. [CLC 333](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-333.html) agrupa condiciones de vegetación dispersa y relieve, con cobertura habitual del 10–50 %. Estos límites pertenecen a la nomenclatura CLC europea y su unidad cartográfica. No se transfieren como reglas de píxel al cálculo.

La [caracterización hidromorfológica del MITECO, 2019](https://www.miteco.gob.es/content/dam/miteco/es/agua/temas/estado-y-calidad-de-las-aguas/protocolo-caracterizacion-hmf-abril-2019_tcm30-496596.pdf#page=83) respalda distinguir el espacio activo de un cauce torrencial. El [estudio de cambios históricos de la Rambla de Cervera, Geomorphology](https://www.sciencedirect.com/science/article/abs/pii/S0169555X13003437) documenta estrechamiento, colonización vegetal y cambios de superficie del lecho mediante fotografías históricas. Refuerza la necesidad de comprobar la fecha y extensión antes de aplicar 33120. [Shanafield y Cook, Journal of Hydrology, 2014](https://www.sciencedirect.com/science/article/pii/S0022169414000900) revisan pérdidas de transmisión e infiltración en cursos intermitentes y efímeros. La infiltración del lecho y el tránsito del hidrograma requieren procesos distintos del umbral tabular local. Los artículos no calibran ni sustituyen los perfiles SNCZI.

**Evidencia necesaria.** Para la rama 33120 se necesita identificar inequívocamente lecho activo y régimen torrencial con cobertura de poca vegetación, mediante cartografía hidrogeomorfológica u observación compatible en fecha y superficie. Para 33230 debe verificarse la edad geológica cuaternaria del material y su afloramiento efectivo, no solo el origen volcánico regional. El [IGME, cartografía de rocas volcánicas de Canarias](https://info.igme.es/SidPDF/173000/280/173280_0000002.pdf#page=6) distingue rangos cronológicos y tipos de material. Para 33320, verificar cárcavas o erosión activa real. Los productos de otra fecha o escala se mantienen como contexto, y en mosaicos no se proyecta una clase auxiliar sobre componentes sin geometría propia. No se incorporaron nuevas capas auxiliares ni colores WMS.

El [Documento técnico SIOSE AR v1.3, p. 15 del PDF](https://www.siose.es/documents/d/guest/documento_tecnico_siose_ar_v1-3#page=15) establece una escala utilizable 1:1.000–1:5.000 según las fuentes. Las [especificaciones del IGN](https://www.siose.es/web/guest/especificaciones-tecnicas-ar) indican 1 m² como mínimo técnico permitido, sin unidad mínima cartográfica fija. El polígono vectorial no tiene píxel propio. La malla de P₀ al MDT elegido es una discretización de cálculo y no mejora la precisión temática ni la localización de las fracciones dentro de un mosaico.

### Perfiles históricos comprobados

Valores en mm, A/B/C/D, según [SNCZI, anejo II, tabla 2, p. 294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=278).

| Perfil | <3 % | ≥3 % |
|---|---|---|
| 33110 | 152 / 152 / 152 / 152 | 152 / 152 / 152 / 152 |
| 33120, 33320 | 15 / 8 / 6 / 4 | 15 / 8 / 6 / 4 |
| 33200, 33210 | 2 / 2 / 2 / 2 | 2 / 2 / 2 / 2 |
| 33220 | 4 / 4 / 4 / 4 | 2 / 2 / 2 / 2 |
| 33230 | 5 / 5 / 5 / 5 | 3 / 3 / 3 / 3 |
| 33300, 33310, 33330 | 58 / 25 / 12 / 7 | 24 / 14 / 8 / 6 |

La transcripción indexada de la p. 294 de la Guía SNCZI identifica la fila de pendiente baja de coladas cuaternarias como 22230, mientras que la fila de pendiente alta figura como 33230. La [tabla publicada de la 5.2-IC](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384#page=35) utiliza 33230 en ambas pendientes, con 5 y 3 mm. La imagen de la página histórica no se pudo recuperar, por lo que queda pendiente distinguir una errata de impresión de una transcripción defectuosa. Se conserva la normalización ya existente en el motor. La [resolución de 26 de marzo de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) no enumera cambios para estas filas. Se mantienen los valores históricos y no se modifica la clasificación A–D.

**Sensibilidad teórica.** Confundir 33110 y 33120 altera P₀ en 137/144/146/148 mm. Pasar de 33200 a 33120 aumenta 13/6/4/2 mm. Pasar de 33300 a 33120 reduce 43/17/6/3 mm con pendiente <3 % y 9/6/2/2 mm con pendiente ≥3 %. El signo y magnitud corresponden al área afectada. La igualdad entre 33120 y 33320 tampoco convierte un cauce en una cárcava. El laboreo no interviene.

### Fallo reproducido y modificación

Con la base 1.0.203 se reprodujo el solape completo de CLC2018 331 sobre observaciones sintéticas independientes 352 y 354. El filtro daba una única candidatura SNCZI 33120 y elevaba su estatus a auxiliar, aunque la familia CLC no resolvía el subtipo. Se mantienen 33200 y 33300 como hipótesis iniciales, respectivamente. El indicio, la geometría y los porcentajes quedan disponibles en el flujo común. Las alternativas siguen disponibles en Ajustar uso, y una elección manual sin fuente queda provisional. Al aportar una justificación se conserva el estado supervisado, cuya veracidad debe comprobar el revisor. La elección documentada se conserva sobre el mismo inventario. No se han cambiado las candidaturas nativas.

### Verificación y continuación

- 49 pruebas SIOSE, 19 de reglas internas y CLC y 6 de interfaz superadas. La [prueba de ambos diálogos](../tests/test_basin_analysis_tabs.py) reproduce una selección automática anterior y verifica el recálculo de la propuesta y la posibilidad de elegir otra como hipótesis.
- [Ensayos de ráster](../tests/test_siose_wfs_auxiliary.py) para las once candidaturas de las tres clases, al 2 % y al 3 %, en A–D. Una mezcla declarada de 50 % de 351 y 50 % de 352 supervisado como 33120 produce 83,5/80/79/78 mm y mantiene el 100 % de cobertura. Datos sintéticos.
- Siete comprobaciones PyQGIS satisfactorias. [Flujo WFS](../tests/check_siose_wfs_auto.py) normal, `--bare`, `--wetland`, `--water`, `--forestry`, `--conflict` y [cambio de MDT](../tests/check_siose_automatic_mdt.py). En `--bare`, 352 con CLC 331 da 2 mm provisionales a 25 m y al reabrir sin red a 5 m, aun simulando una antigua recomendación automática 33120 en el registro portable. Se adaptó la función de simulación al nuevo argumento de progreso incorporado en v1.0.203.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx) con seis celdas de validación actualizadas y cotejo con las 46 clases web, 178 alternativas web, 46 fichas, 62 coberturas nativas y 179 alternativas nativas. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf) actualizado en p. 6, con las otras 30 páginas idénticas al renderizar. No cambia la versión base impresa.
- El conjunto siguiente revisa CODIIGE 111, 112 y 113. Separa grado de sellado, tejido discontinuo, jardines y espacios abiertos con criterios geométricos y temáticos verificables.

## 19/12/2026 · CODIIGE 111, 112 y 113 · Casco, ensanche y tejido discontinuo

Base [0287e30](https://github.com/jmdiez2026/HidroCAUMAX/commit/0287e30126bf0bfa50d8b723fbdb3d10bf7ad0fa), versión 1.0.208. Los ficheros de equivalencias no cambiaron desde la lectura inicial de 1.0.205. La revisión se limita a la equivalencia de usos urbanos y a su sensibilidad tabular. No se realiza contraste empírico con cuencas ni con el ráster MITECO.

### Significado de las tres clases

| WFS 2017 | Definición CODIIGE decisiva | Fila inicial | Estado |
|---|---|---|---|
| 111 casco | Trama consolidada irregular, viales estrechos, pocas zonas verdes y edificios entre medianeras que suelen formar manzanas compactas | 11100 | Condicionada. La morfología hace plausible el tejido continuo, pero no mide el porcentaje impermeable. |
| 112 ensanche | Planeamiento regular, viales más anchos y mayor superficie verde que el casco. Puede contener edificios aislados o entre medianeras y no tiene por qué formar manzanas compactas | 11200 | Condicionada. La regularidad no determina si el sellado supera el 80 %. |
| 113 discontinuo | Planeamiento regular de extrarradio. Se distingue del ensanche por conectar con casco-ensanche mediante una vía | 11200 | Condicionada. La separación espacial no fija el sellado ni distingue 11200, 11210 y 11220. |

Las definiciones proceden de [IDEE, CODIIGE-CT v2.4, anexo B, pp. 46–47](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=46). CODIIGE describe forma urbana y posición. No establece los umbrales de impermeabilización de CLC.

[Copernicus CLC 111](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-111.html) exige más del 80 % de elementos impermeables y uso predominantemente residencial. La guía advierte que debe considerarse la superficie real bajo las copas. [CLC 112](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-112.html) abarca 30–80 % de elementos impermeables en un patrón discontinuo con vegetación y suelo desnudo. Sus reglas incluyen generalización y una unidad cartográfica mínima de 25 ha. Por ello, que un polígono WFS esté completamente dentro de un CLC 111 o 112 no prueba el porcentaje de ese polígono detallado.

El [modelo SIOSE AR](https://www.siose.es/modelo-de-datos-ar) conserva cubiertas y porcentajes en su base relacional. Las [tablas y rótulos nativos](https://www.siose.es/web/guest/rotulos-ar) distinguen edificación, zonas verdes artificiales, pavimento o sellado, otras construcciones, suelo no edificado y zona abierta. Esas fracciones permiten una reconstrucción más detallada cuando están disponibles. El WFS armonizado distribuye códigos CODIIGE y sus porcentajes de mosaico, sin recuperar automáticamente la composición nativa interna de cada clase urbana.

### Evidencia admisible y decisión

La evidencia suficiente debe corresponder a la geometría estudiada y a una fecha compatible con SIOSE AR 2017. Puede proceder de cubiertas nativas con porcentajes o de una medición de superficie impermeable. [Copernicus HRL Imperviousness 2018](https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness/imperviousness-density-2018) ofrece densidad aproximada de sellado de 0–100 % a 10 m y 100 m. Para usarla como apoyo debe hacerse una estadística zonal sobre el polígono WFS, controlar píxeles de borde y documentar fecha y cobertura. Esta consulta no está automatizada en la versión revisada. La ortofoto permite supervisión visual, pero no se convierte en porcentaje por el color de un WMS.

CLC2018 sigue almacenado como indicio de familia. Ya no puede cambiar por sí solo 111 a 11200 ni 112/113 a 11100. Las propuestas iniciales se mantienen hasta que el usuario aporta evidencia. Los subtipos 11200, 11210 y 11220 tienen igual P₀ histórico, aunque su significado cartográfico sea distinto.

### Sensibilidad de P₀ y norma conservada

Valores en mm por A/B/C/D según [Guía SNCZI, anejo II, tabla 2](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf). No dependen de la banda de pendiente en estas filas.

| Perfil | <3 % | ≥3 % |
|---|---|---|
| 11100 tejido urbano continuo | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 |
| 11200, 11210 y 11220 | 24 / 14 / 8 / 6 | 24 / 14 / 8 / 6 |

Confundir continuo y discontinuo modifica localmente P₀ en 23/13/7/5 mm para A/B/C/D. El efecto medio de cuenca es esa diferencia multiplicada por la fracción afectada. Es sensibilidad teórica de la tabla, no error observado. La [actualización 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) no enumera cambios para estas filas. Se conserva la tabla histórica SNCZI sin sustituirla silenciosamente.

### Pruebas y continuación

- Se reproduce con geometría sintética el solape completo de CLC2018 111 y 112 sobre cada código 111–113. El indicio y las candidaturas compatibles se conservan, pero la propuesta no cambia y el estado continúa provisional.
- Los cuatro grupos A–D y las dos bandas de pendiente se comprueban para 11100, 11200, 11210 y 11220. Las geometrías y el 100 % del área se mantienen.
- Superadas 66 pruebas de SIOSE, reglas internas y equivalencias, más 12 pruebas del componente común en los diálogos IC-5.2 y SNCZI. Las comprobaciones son sintéticas y documentales. No constituyen validación hidrológica empírica.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx) actualiza nueve celdas de resumen y validación. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf) actualiza la p. 2 y conserva las otras 30 páginas idénticas al renderizar. La portada mantiene la versión base impresa.
- Próximo conjunto propuesto para 140, 150, 171 y 172. Distinguir dotaciones, asentamientos agrícolas, infraestructuras de suministro, residuos, fracción sellada y balsas identificadas.

## 19/12/2026 · CODIIGE 140, 150, 171 y 172 · Dotaciones, huertas e infraestructuras

Base [f51bcdc](https://github.com/jmdiez2026/HidroCAUMAX/commit/f51bcdc429f30a8082b97d7526809049ab5c7eff), v1.0.211, matriz v3. Se comprobaron los SHA de los módulos y las matrices frente a main; se conservaron los cambios concurrentes de interfaz y de escenarios posincendio. Esta revisión es documental y de regresión sintética, no una calibración con cuencas reales.

Durante la comprobación previa a la publicación, main avanzó a [4cc34fd](https://github.com/jmdiez2026/HidroCAUMAX/commit/4cc34fdfa512b2535128033437a3a330cd6c2dcc), v1.0.212, por cambios ajenos a las equivalencias. Se verificó que los ficheros objeto de esta revisión no habían cambiado; se toma ese árbol como base de publicación sin modificar los módulos nuevos ni cambiar la versión de la aplicación.

### Criterio y fuentes

| CODIIGE WFS 2017 | Propuesta inicial | Condiciones y límites de la equivalencia |
|---|---|---|
| 140 servicios y dotaciones | 12120 | La clase funcional incluye servicios comerciales, hoteles, oficinas, ocio y equipamientos públicos. 14100 requiere jardín urbano; 14210, golf; 14220, otro recinto de deporte/ocio; 14200 es la familia general, no prueba de golf. Distinguir actividad y superficie funcional. |
| 150 asentamientos agrícolas | 21210-R | CODIIGE describe huerta irrigada, hortalizas y legumbres, a veces frutales, con vivienda dispersa. No mide la proporción de edificación frente a huerta ni el laboreo. 24223 requiere mezcla de anuales y permanentes en regadío; 11200 requiere tejido residencial discontinuo y sellado del 30–80 %. 21210-N requiere acreditar el criterio N. |
| 171 suministro | 12120 | Incluye producción y transporte de energía, agua y fluidos, también depuración, potabilización y desalación. 12120/12100 es hipótesis de servicio técnico; 12110 requiere acreditar complejo productor industrial. La actividad no implica impermeabilización total. |
| 172 eliminación o tratamiento de residuos | 13200 | Incluye depósitos sólidos y líquidos. Distinguir vertedero, balsa de residuos, depuración o planta de reciclaje; 12120 para tratamiento según la actividad. Una balsa de residuos no acredita agua libre ni un P₀ de cero. CLC 512 no es alternativa SNCZI de esta clase. Para instalaciones restauradas, comprobar cubierta vigente. |

Las definiciones se contrastaron con el [anexo B, pp. 48–49 de la guía IDEE CODIIGE-CT v2.4](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf). Las directrices internacionales de [CLC 121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html), [CLC 132](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-132.html), [CLC 142](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-142.html), [CLC 242](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-242.html) y [CLC 212](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-212.html) distinguen el uso funcional, el regadío y los mosaicos. CLC 242 admite edificios dispersos bajo su criterio del 30 % de superficie ocupada; ello no mide la fracción de edificios ni el sellado en la geometría más detallada del WFS. CLC 132 comprende balsas de residuos líquidos y lodos, pero no plantas de depuración biológica o reciclaje clasificadas en 121.

El [Manual de Fotointerpretación SIOSE AR v3.9 (IGN), pp. 4 y 7](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf) distingue la cobertura nativa 133 (vertederos y balsas de residuos) de 106 (balsas de agua) y 105 (piscinas). El enlace nativo existente 172→133/101/104 se conserva como conjunto indicativo, no como prueba de fracciones. Los demás enlaces nativos y todas las candidaturas históricas SNCZI permanecen sin cambios.

La [guía MITECO de sistemas urbanos de drenaje sostenible, 2019, pp. 20–21](https://www.miteco.gob.es/content/dam/miteco/es/agua/temas/concesiones-y-autorizaciones/guia-adaptacion-riesgo-inundacion-sistemas-urbano-drenaje-sostenible_tcm30-533204.pdf), [Jacobson (2011), revisión de impactos hidrológicos de impermeabilización](https://www.epa.gov/system/files/documents/2025-10/jacobson-2011-identificationquantificationhydrologicalimpactsimperviousnessurbancatchments.pdf) y [Roy y Shuster (2009), conectividad impermeable](https://media.clear.uconn.edu/projects/TMDL/library/papers/RoyShuster_2009.pdf) sustentan que uso urbano no equivale a fracción impermeable efectiva. La conectividad y la disposición de superficies también importan. No se utilizan estos trabajos para recalibrar P₀ ni inferir porcentajes sin datos.

**Evidencia admisible:** geometría y fecha compatibles, actividad comprobada, fracciones de composición o medición de cubiertas, régimen hídrico y laboreo si procede. La clasificación CLC2018 es contexto a 1:100.000, no resolución de estas alternativas en el recinto WFS 2017, aunque el solape geométrico sea completo. La ortofoto y los atributos nativos pueden apoyar la supervisión; un WMS visual no declara atributos. Las cuatro clases quedan condicionadas con hipótesis provisional de cálculo, no exactas.

### P₀ histórico y sensibilidad

Valores en mm, A/B/C/D, de la tabla 2 del anejo II de la [Guía SNCZI](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf), contrastados con las filas implementadas. R/N son perfiles de laboreo del motor, no atributos suministrados por CODIIGE 150.

| Perfil | Pendiente menor del 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 12120, 12100 | 6 / 4 / 3 / 3 | 6 / 4 / 3 / 3 |
| 12110 | 12 / 7 / 5 / 4 | 12 / 7 / 5 / 4 |
| 14100, 14220 | 53 / 23 / 14 / 10 | 53 / 23 / 14 / 10 |
| 14200, 14210 | 79 / 32 / 18 / 13 | 79 / 32 / 18 / 13 |
| 21210-R | 47 / 25 / 16 / 13 | 37 / 20 / 12 / 9 |
| 21210-N | 47 / 25 / 16 / 13 | 42 / 23 / 14 / 11 |
| 24223 | 106 / 48 / 22 / 15 | 75 / 33 / 18 / 14 |
| 11200 | 24 / 14 / 8 / 6 | 24 / 14 / 8 / 6 |
| 13200 | 20 / 11 / 8 / 6 | 20 / 11 / 8 / 6 |

La amplitud máxima menos mínima de las candidaturas es 73/28/15/10 mm para 140; para 150, 82/34/14/9 mm con pendiente inferior al 3 % y 51/19/10/8 mm con pendiente igual o superior al 3 %; para 171, 6/3/2/1 mm; para 172, 14/7/5/3 mm. El cambio de P₀ medio es la diferencia local multiplicada por la fracción de superficie afectada si el resto permanece constante. No representa incertidumbre estadística ni error medido. La [modificación oficial de 2018 de la 5.2-IC](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) no enumera cambios para estas filas; no se sustituye la tabla histórica.

### Modificación comprobada

En la base, CLC 141 podía cambiar automáticamente 140 a 14100, y CLC 112/242 convertía 150 a 11200/24223; CLC 121 podía promover 172 a 12120. Un solape total no resuelve el uso ni la composición. Se protegen las cuatro clases como contextuales en el motor WFS: conservan la propuesta inicial y el estado provisional, guardan las candidaturas y el indicio, y requieren supervisión para promover la equivalencia. Se revisan recomendaciones de automatismos anteriores manteniendo las decisiones expresamente documentadas y las hipótesis manuales. No se cambian valores tabulares, clasificación A–D ni el motor CLC nativo.

### Verificación y continuación

- 68 pruebas del núcleo (SIOSE, auxiliares, CLC, reglas internas), incluyendo los diez cruces de familia CLC2018, un mosaico mixto y los 14 perfiles candidatos evaluados a 2 % y 3 % en los cuatro grupos.
- 13 pruebas de interfaz ejecutadas; 12 superadas, incluido el caso nuevo en ambos diálogos IC-5.2/SNCZI, con restauración de propuestas provisionales antiguas y conservación de decisiones documentadas. La prueba general de pestañas falla en ambos modos por el nombre accesible de HYSOGs de la base v1.0.211: el código añade «(250x250m)», la expectativa anterior no lo incluye. No se modifica esa interfaz en esta revisión.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 12 celdas descriptivas actualizadas, sin cambios de valores numéricos; las 46 filas de resumen y 46 de validación cotejadas con el código. Se mantienen 178 alternativas WFS, 62 coberturas y 179 alternativas nativas. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): página 3 actualizada y las otras 30 páginas idénticas al renderizar. Se conserva la versión base impresa.
- Avance técnico-documental estimado: 85 %, no proporción de clases inequívocas ni validación empírica. Esta última sigue aplazada. Próxima revisión propuesta: 161, 162 y 163, separando infraestructura lineal, recintos ferroviarios, muelles, láminas de agua portuarias y mezclas pavimentadas de aeropuertos.

## 19/12/2026 · CODIIGE 161, 162 y 163 · Transporte terrestre, puertos y aeródromos

Base [c574fae](https://github.com/jmdiez2026/HidroCAUMAX/commit/c574faeffb5ec749611e4382d6c8f58d77fa76c1), v1.0.215. Se verificaron los SHA de los ficheros locales objeto de revisión y se sincronizaron los módulos de prueba modificados desde el commit anterior. No se altera el cálculo de grupos A–D ni se realiza contraste empírico con cuencas o el ráster MITECO.

Antes de publicar, main avanzó a [6135ba4](https://github.com/jmdiez2026/HidroCAUMAX/commit/6135ba4cffcd36b5a5a8db675139731cd231324d), v1.0.217. Se integraron por fusión de tres vías exclusivamente las nuevas reglas de transporte en el módulo WFS, conservando los cambios ajenos de paginación, caché y demás módulos. Las matrices identifican la base de investigación inicial v1.0.215, no una nueva versión de software.

### Fuentes, decisiones y condiciones

La [guía IDEE CODIIGE-CT v2.4, anexo B, p. 48](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=48) agrupa toda la infraestructura de transporte terrestre, incluido el terreno anexo, en 161; distingue puerto (162, con usos comerciales, militares, pesqueros o deportivos, también fluviales y lacustres) y aeropuerto (163, incluso deportivo o militar). No declara el material de firme o el sellado de la pista.

| Código WFS | Decisión | Estado y requisito |
|---|---|---|
| 161 | 12200 inicial; 12210 autopistas/autovías; 12220 complejo ferroviario | Condicionada. CLC 122 no distingue perfiles a cinco cifras. Separar vía, estación/cochera y terreno asociado. Caminos no tratados no se consideran necesariamente impermeables; revisar cubierta real sin asignar 33300 por defecto. |
| 162 | 12300 | Perfil coincidente entre los candidatos funcionales; no equivalencia exacta de cada cubierta. Los terrenos y dársenas pueden agruparse a escala CLC; no inferir superficie de agua. Conservar 511/512/515 WFS o coberturas nativas acuáticas cuando se identifiquen por separado. |
| 163 | 12400 inicial; 14200/14220 y 12100 condicionados | Condicionada. 12400 para aeropuerto con pista sellada; CLC 142 para pista no sellada de actividad deportiva/agrícola/forestal; CLC 121 para pista militar no sellada. Las tres alternativas requieren fuente, fecha, actividad y límite del recinto. Son aproximaciones SNCZI de familias documentadas, no valores universales de pistas no selladas. |

[Copernicus CLC 122](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-122.html) agrupa vías y elementos accesorios, incluidos terraplenes y vegetación. Su umbral cartográfico habitual de anchura es 100 m; admite cierta exageración a partir de 80 m. No es una medición de anchura o impermeabilización de cada vía SIOSE. [CLC 123](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-123.html) permite incluir dársenas rodeadas de obras de protección para alcanzar la superficie cartográfica mínima; las láminas mayores se separan. Los límites de generalización CLC (25 ha y 100 m) no se trasladan como umbrales de exclusión al WFS de detalle. [CLC 124](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-124.html) incorpora zonas verdes internas y excluye las pistas no selladas en los supuestos de 142 y 121 señalados.

El [IGN, manual de fotointerpretación SIOSE AR v3.9, p. 9](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=16) distingue 144 (caminos y sendas) y 145 (vías ferroviarias y terrenos asociados). El [catálogo nativo de usos, estructura v3.3, p. 23](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=26) separa 4121 (vía) de 4122 (infraestructura ferroviaria); el [manual v3.4, p. 51](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.4.pdf#page=59) ejemplifica 4122 mediante estaciones y cocheras. Se corrige el enlace 4121→12200; 4122 conserva 12220 como candidato. La cobertura 145 ofrece 12200/12220 sin asignación directa; 12220 exige justificar complejo y fecha. Los enlaces dependen de la extensión, no de la simple existencia de un uso de parcela en el inventario.

En el enlace semántico nativo de 162 se añaden 101 (edificación) y 513 (lago/laguna), compatibles con terminales y puerto lacustre; 163 añade 101 por la existencia de terminales. Son posibilidades de cubierta, no reconstrucciones observadas de la composición. El WFS no atribuye estas fracciones automáticamente.

**Fundamento hidrológico, sin recalibración.** [Ghataora y Rushton (2012), Movement of Water through Ballast and Subballast for Dual-Line Railway Track](https://doi.org/10.3141/2289-11) muestran la circulación y retención de agua en la estructura ferroviaria y la relevancia de su drenaje. [North Carolina DENR, Stormwater BMP Manual, capítulo 13, revisión 2012](https://files.nc.gov/ncdeq/Energy%20Mineral%20and%20Land%20Resources/Stormwater/BMP%20Manual/DWQ%20BMP%20Manual%20Airports%20Version%204.3.pdf) distingue pistas pavimentadas con descarga hacia zonas vegetadas y superficies conectadas directamente al drenaje. El [texto español 5.2-IC](https://publicaciones.transportes.gob.es/norma-5-2-ic-de-la-instruccion-de-carreteras-drenaje-superficial) distingue plataforma y obras de drenaje. Estas fuentes sustentan las limitaciones de un uso agregado: no proporcionan porcentajes españoles para un recinto WFS 2017, ni nuevos P₀.

### Sensibilidad tabular

Valores en mm, A/B/C/D, idénticos en ambas bandas de pendiente para estas filas, ver [SNCZI, anejo II, tabla 2, p. 290](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274).

| Perfil | P₀ menor del 3 % | P₀ igual o superior al 3 % |
|---|---|---|
| 12200, 12210 | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 |
| 12220 | 12 / 7 / 5 / 4 | 12 / 7 / 5 / 4 |
| 12300 | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 |
| 12400 | 24 / 14 / 8 / 6 | 24 / 14 / 8 / 6 |
| 14200 | 79 / 32 / 18 / 13 | 79 / 32 / 18 / 13 |
| 14220 | 53 / 23 / 14 / 10 | 53 / 23 / 14 / 10 |
| 12100 | 6 / 4 / 3 / 3 | 6 / 4 / 3 / 3 |

Confundir vía lineal y complejo altera localmente P₀ en 11/6/4/3 mm. Las alternativas aeroportuarias comprenden una amplitud de 73/28/15/10 mm; pasar de 12400 a 14220 aumenta 29/9/6/4 mm y a 12100 reduce 18/10/5/3 mm. La mezcla explícita 60 % 162 y 40 % 515 da 0,6 mm en los cuatro grupos; no se estima el porcentaje de agua a partir de CLC123. En promedio de cuenca la diferencia local se pondera por la superficie afectada. Son sensibilidades del motor, no predicciones observadas. La [modificación oficial de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) no enumera cambios en estas filas; se conserva la tabla histórica.

### Implementación y pruebas

- 161 y 163 se protegen como indicios de contexto. Antes, 163 solo tenía 12400 y figuraba como perfil coincidente. Ahora 12400 sigue siendo la propuesta de cálculo provisional; CLC2018 121 o 142 no permite promover las alternativas. La selección de otra fila exige justificación específica, en el diálogo y antes de escribir el ráster. Un log histórico de 145 sin justificación permanece legible, pero no puede producir otro ráster con 12220 sin revisión; una elección ya documentada se conserva. 162 conserva una única fila funcional, con advertencia de agua en su explicación.
- 88 pruebas superadas sobre la base inicial y **93 superadas tras la integración de v1.0.217**, en los módulos SIOSE, reglas internas, CLC y ambos diálogos (IC-5.2 y SNCZI). Incluyen 4 cruces de familia auxiliar, los 8 perfiles candidatos de 161–163 para A–D a 2 % y 3 %, mezcla portuaria con porcentajes explícitos, pruebas de bloqueo de escritura sin justificación, distinción de uso nativo 4121/4122 y revisión supervisada en ambos diálogos. Las pruebas corresponden a geometrías sintéticas; no validan por sí solas el comportamiento de cuencas reales.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases, 17 perfiles coincidentes, 27 condicionadas, 2 de supervisión obligatoria; 181 alternativas WFS, 62 coberturas nativas, 180 alternativas nativas. Todas las filas cotejadas con el código. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): regenerado en 33 páginas, comprobada la presencia de cada fila y sus valores. Se mantienen los perfiles y el registro de fuentes; se actualizan fecha de portada y totales.
- Avance técnico-documental estimado: 86 % (estimación cualitativa, no porcentaje de correspondencias inequívocas). Continuación propuesta: 114, 123 y 130, distinguiendo parques, céspedes y superficies selladas; explotación minera frente a restauración; usos industriales y fracción impermeable.

## 19/12/2026 · CODIIGE 114, 123, 130 y SIOSE nativo 102/132/133 · Zonas verdes, extracción y complejos industriales

Base [5018356](https://github.com/jmdiez2026/HidroCAUMAX/commit/50183568e80c9c7c4f56e46e9e6eefe627b25edf), v1.0.223. Se comprobaron los SHA de los ficheros objeto de revisión frente a main; se sincronizaron seis módulos ya modificados por otros trabajos para ejecutar las pruebas de integración. No se modifica la versión de aplicación, los grupos A–D ni las fases ajenas a las equivalencias.

Antes de publicar, main avanzó a [b9bbce7](https://github.com/jmdiez2026/HidroCAUMAX/commit/b9bbce78fddd65ceb37f8f72d1b4846a805a3002), v1.0.224, por cambios de satélite. Se verificó que los 15 ficheros objeto de esta revisión conservaban sus SHA de partida; se publica sobre ese nuevo árbol sin sobrescribir los avances ajenos. Las matrices identifican la base de investigación v1.0.223. Las 97 pruebas se ejecutaron sobre la base de equivalencias y componentes comunes sincronizados, no sobre la nueva funcionalidad satélite.

### Fuentes y decisiones

La [guía IDEE CODIIGE-CT v2.4, anexo B, p. 47](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=47) distingue vegetación urbana gestionada (114), recinto extractivo con tratamiento, depósitos de residuos e instalaciones anexas (123) y actividad industrial (130). No describe la compactación, las fracciones selladas, el estado de restauración o la extensión de las escombreras dentro de cada recinto.

| Código | Propuesta inicial | Decisión, condición y evidencia |
|---|---|---|
| WFS 114 | 14100 | Coincidencia funcional entre candidatos enumerados, no medida de infiltración. CLC 141 comprende parques urbanos y elementos asociados. Un recinto deportivo diferenciado exige comprobar actividad y extensión; no se deduce golf del código WFS. |
| WFS 123 | 13100 | Pasa de perfil coincidente a **condicionada**. 13100 para recinto extractivo y primera transformación; 13200 para depósito de estériles o residuos mineros, solo con justificación de existencia, geometría y fecha. CLC2018 es contexto, incluso con ≥98 % de solape. CLC 512, 332 o 324 incompatibles son indicios de revisión, no nuevas candidaturas automáticas. |
| WFS 130 | 12110 | Coincidencia funcional, no fracción de impermeabilización. No se añade 12100 (general) como si fuera otro uso cuando 130 identifica actividad industrial. Verificar instalaciones, patios y cubierta actual si existe abandono. |
| Nativo 102 | 14100 / 14210 | El IGN incluye césped de campos de golf en esta cobertura. Uso 3431 identifica golf y 3441 parque urbano. Se ofrece 14210 como alternativa condicionada, con fuente, fecha y recinto; ninguna se selecciona automáticamente solo por ser césped. |
| Nativo 132 / 133 | 13100 / 13200 | Mantienen su perfil directo cuando son coberturas explícitas sin otros atributos contradictorios. No son equivalentes entre sí. Las instalaciones 101, 104 y 111 y los depósitos 133 son enlaces posibles a WFS 123 asociados a extracción; no reconstruyen composición ni proporciones. |

[Copernicus CLC 131](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-131.html) recoge extracción, preparación primaria y elementos funcionales. Separa los vertidos de estériles como [CLC 132](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-132.html), que comprende también residuos líquidos; una balsa de residuos no acredita agua libre. Las explotaciones abandonadas/reclamadas se cartografían por cubierta actual; si una explotación sigue activa, CLC puede incluir láminas de agua asociadas menores de 25 ha, mientras que los huecos inundados en desuso se tratan como CLC 512. No se traslada la unidad cartográfica CLC de 25 ha como filtro para eliminar cubiertas WFS de detalle. Se conserva el polígono y cualquier porcentaje declarado por el WFS; no se inventan los porcentajes de la explotación, lago, escombrera o terreno regenerado.

[CLC 141](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-141.html) permite caminos, estanques y dotaciones pequeñas dentro de parques; [CLC 142](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-142.html) delimita instalaciones de deporte y ocio por su función, incluido golf. [CLC 121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) permite áreas vegetadas y no selladas asociadas, y distingue recintos abandonados con estructuras artificiales persistentes de los que ya presentan otra cubierta. Ninguna de dichas clases declara el porcentaje impermeable efectivo.

El [Manual de Fotointerpretación SIOSE AR v3.9, p. 2](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=9) incluye césped de campos de golf y cementerios en 102, y la [p. 6](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=13) identifica 132 como terreno de extracción. La [estructura nativa v3.3, pp. 17, 20 y 22](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar) diferencia cobertura 132 de 133, usos 1300–1330 de industrias extractivas y 3431/3441. El enlace nativo→WFS no es biunívoco; el hecho de que 102 incluya césped de golf no prueba que cada parque CODIIGE 114 sea un campo de golf.

**Fundamento hidrológico sin recalibración.** [Gregory et al. (2006), Journal of Soil and Water Conservation 61(3), 117–124](https://doi.org/10.1080/00224561.2006.12435870) comprobaron la reducción de infiltración relacionada con compactación urbana en suelos arenosos de Florida. [Moreno-de las Heras, Merino-Martín y Nicolau (2009), Catena 77, 39–47](https://doi.org/10.1016/j.catena.2008.12.005) analizaron la influencia de la cubierta herbácea sobre la hidrología de suelo minero restaurado en ambiente mediterráneo-continental español. [Vidal-Macua et al. (2020), Science of the Total Environment 717, 137250](https://doi.org/10.1016/j.scitotenv.2020.137250) evaluaron la recuperación vegetal en minas de Teruel mediante series Landsat y señalaron la influencia de forma del terreno, agua y erosión. Estas evidencias justifican comprobar cubierta y compactación en fecha compatible; no cuantifican P₀ del recinto WFS 2017, no permiten sustituir el grupo A–D o inventar un valor de infiltración y no son calibración con cuencas.

### P₀ tabular e impacto

[Guía SNCZI, anejo II, tabla 2, p. 290](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274), contrastada con las filas del motor. Valores en mm, A/B/C/D; los cuatro perfiles y el de golf no dependen de la banda de pendiente:

| Perfil SNCZI | P₀ <3 % | P₀ ≥3 % |
|---|---|---|
| 14100 | 53 / 23 / 14 / 10 | 53 / 23 / 14 / 10 |
| 13100 | 16 / 9 / 6 / 5 | 16 / 9 / 6 / 5 |
| 13200 | 20 / 11 / 8 / 6 | 20 / 11 / 8 / 6 |
| 12110 | 12 / 7 / 5 / 4 | 12 / 7 / 5 / 4 |
| 14210 | 79 / 32 / 18 / 13 | 79 / 32 / 18 / 13 |

Confundir extracción y depósito modifica localmente el P₀ tabular en 4/2/2/1 mm. Cambiar de parque urbano a golf lo modifica en 26/9/4/3 mm. El cambio medio de cuenca es la diferencia multiplicada por la proporción de superficie afectada si todo lo demás permanece constante; no es error medido. La [resolución 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia viveros, otras zonas de irrigación (incluidos invernaderos) y nomenclatura/refundición de embalses y lagos, sin cambiar estas filas. Se conserva la tabla histórica SNCZI.

### Implementación y verificación

- Se añade 13200 a la matriz WFS 123, manteniendo 13100 como hipótesis inicial. No se promueve 13200 automáticamente desde CLC2018; el usuario debe justificar cobertura, fuente, geometría y fecha. Se mantienen los indicios incompatibles, la geometría y los porcentajes originales; se impide trasladar una nota de extracción a la alternativa de depósito.
- Se añade 14210 a las candidaturas del 102 nativo (sin automatismo); se exige justificación también antes de escribir ráster, se distinguen notas por elección y se remite a revisión una propuesta antigua no justificada. Las decisiones documentadas se preservan. Se mejoran las advertencias de 114 y 130 sin cambiar sus candidatos ni P₀. Se amplían únicamente los enlaces nativos semánticamente sustentados de 123.
- 97 pruebas del núcleo (SIOSE WFS/nativo, auxiliares, CLC, reglas internas y ambos diálogos IC-5.2/SNCZI). Incluyen cinco familias CLC de contexto de mina, rechazo de alternativas sin evidencia, prueba de perfiles en A–D con pendiente 2 % y 3 %, mezcla con porcentaje declarado, cobertura de 100 %, validación de las candidaturas nativas y bloqueo antes de escribir el ráster. Se ejecutan sobre geometrías sintéticas; no prueban validez hidrológica empírica.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases, 16 perfiles coincidentes, 28 condicionadas, 2 de supervisión obligatoria; 182 candidaturas WFS, 62 coberturas nativas, 181 candidaturas nativas. Las seis hojas se cotejaron con el código, 33 registros de fuentes/control y encabezados/celdas comprobados. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): 35 páginas; todas las filas y vectores cotejados con el código y renderizado revisado.
- Avance técnico-documental estimado: 87 %. No es proporción de correspondencias inequívocas ni validación empírica. El próximo conjunto propuesto es 320/330, específicamente distinción bioclimática y altitudinal de herbazales naturales, matorral mesófilo, esclerófilo y macaronésico, sin repetir la revisión de densidad forestal ni de mosaicos ya registrada.

## 19/12/2026 · CODIIGE 320/330 y nativo 290/300/301/320 · Herbazales y matorrales

Base [2e33e7e](https://github.com/jmdiez2026/HidroCAUMAX/commit/2e33e7e9a65aee872b8e225a5f5cb92d8bc81474), v1.0.225. Continúa [80250aa](https://github.com/jmdiez2026/HidroCAUMAX/commit/80250aa1baec60d302a705adcd4b1556c6c3a5f9); los cuatro cambios intermedios de satélite/versión se respetan. Revisión temática distinta de las previas de densidad forestal y mosaico.

### Definiciones y decisión

- [IDEE CODIIGE-CT v2.4, anexo B, p. 45](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=45): 320 corresponde al pasto herbáceo permanente espontáneo, de densidad variable, incluido el supraforestal no mantenido y pastoreo extensivo; puede contener leñosas dispersas, sin ser dehesa. 330 describe formación dominada por arbustos, climática o sucesional, incluidas mezclas con herbáceas y suelo desnudo. Ninguno declara el piso, bioclima, fracción de cubierta total o estado de recuperación.
- [CLC 321](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-321.html) se refiere a herbazales naturales de predominio herbáceo, con cobertura de al menos el 50 % y manejo escaso o moderado. [CLC 322](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-322.html) incluye landas y matorral mesófilo, formación baja y cerrada, templada, atlántica o alpina, entre otras; [CLC 323](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-323.html) corresponde a formaciones esclerófilas con terreno naturalmente desnudo inferior al 50 %. [CLC 333](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-333.html) define cubierta vegetal total escasa de 10–50 %, herbácea/leñosa, sobre sustrato naturalmente desnudo. Excluye bosques abiertos que cumplen criterio de arbolado, repoblación/corta reciente, dunas móviles y otras cubiertas específicas. En el límite del 50 % hay que revisar la definición completa y la incertidumbre de la observación: no se aplica un corte automático. No se convierte la unidad mínima cartográfica de CLC en un filtro de los polígonos WFS.
- La descripción española de [IGME, estudio minero-ambiental de Navarra, pp. 123–124](https://info.igme.es/SidPDF/124000/3/124003_0000028.pdf#page=129) discrimina 32311 (habitualmente cobertura arbustiva superior al 50 %, porte medio/bajo y espeso) de 32312 (matorral abierto, claros y porte bajo). Es una referencia descriptiva regional; **la cobertura de arbustos no es la cobertura vegetal total**. Un matorral abierto puede tener estrato herbáceo continuo. No se deduce 33300 de 32312 ni se asigna automáticamente 32311 por un porcentaje aislado.
- [IGN SIOSE AR manual v3.9, pp. 17, 19, 20 y 23](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=24): 290 prado de origen o gestión humana, aprovechable por siega/pastoreo, se vincula a CODIIGE 240; no se mantiene como enlace normal de 320. 300 pastizal incluye forraje natural/asistido; 301 pastizal-matorral incorpora arbustos y eriales (puede corresponder a 321, 322, 323, 324 o 333 bajo condiciones). 320 nativo describe estructura dominada por matas según definición MFE; la frase SIOSE de esa página que alude a coníferas es incongruente con el título y con la definición MFE, por lo que no se usa para inferir arbolado.
- **Decisión:** se añaden 33300 a las alternativas de WFS 320 y 330, y de nativo 300/301/320. Al 301 nativo se añaden 32200/32210/32220, 32300/32320 (la mezcla puede contener esos tipos de matorral; no se inventa el bioclima). No se promueven automáticamente; 32400 requiere transición forestal acreditada, no simple mezcla de hierbas con matas. No se añaden indiscriminadamente los subtipos erosivos 33320 de P₀ muy distinto. Si un 330 es en realidad herbazal dominante o transición forestal, se documenta y se elige manualmente la fila apropiada fuera de la hipótesis inicial; no se interpreta un error de clasificación como regla universal.
- Evidencia auxiliar exigible: formación/piso bioclimático (mapa de vegetación/MFE, información de hábitat, reconocimiento), extensión efectiva, ortofoto o cobertura vegetal de fecha de observación compatible; el MDT ayuda al piso pero la elevación por sí sola no determina la comunidad. Una ortofoto permite estimar estructura/cubierta, pero no siempre diferenciar especies; la imagen de otra estación o año puede confundir vegetación estival agostada con suelo desnudo. No se confunde WMS visual con atributo WFS ni se inventan fracciones internas.

**Hidrología.** [Mayor, Bautista y Bellot (2009), Earth Surface Processes and Landforms 34, 1677–1687](https://doi.org/10.1002/esp.1875) realizaron simulaciones de lluvia en micrositios vegetados y desnudos, con suelos húmedos y secos del sureste de España, para distinguir mecanismos de infiltración, escorrentía y erosión. [Dunkerley (2002), Journal of Arid Environments 51, 199–219](https://doi.org/10.1006/jare.2001.0941) midió la variabilidad espacial de infiltración en vegetación discontinua de Australia: dentro de la misma formación existen gradientes y zonas comparables al terreno entre manchas. Se justifica distinguir cobertura total, estructura de parches y contexto; no se transfieren tasas o umbrales de esos estudios al P₀ SNCZI, no se asigna grupo A–D a partir de cubierta vegetal y no se calibra una cuenca.

### P₀ histórico e impacto por pendiente

[Guía SNCZI, anejo II, tabla 2, pp. 293–294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf), valores comprobados frente a las filas del motor. A/B/C/D en mm; a 3 % el motor usa la banda ≥3 % (convención preexistente). Los valores de 32100 se reutilizan para subfilas del SNCZI: no se confunde 32100 genérico con alpino/aluvial.

| Regla histórica | P₀ <3 % | P₀ ≥3 % |
|---|---|---|
| 32100 natural genérico | 80 / 35 / 17 / 10 | 53 / 23 / 14 / 9 |
| 32100-alpinos, 32100-llanuras, 32110, 32111 | 120 / 55 / 22 / 14 | 70 / 33 / 18 / 13 |
| 32112, 32122 mediterráneos | 57 / 25 / 12 / 7 | 24 / 14 / 8 / 6 |
| 32121 otros templado-oceánicos | 79 / 35 / 17 / 10 | 53 / 23 / 14 / 9 |
| 32200, 32210 mesófilos | 76 / 34 / 22 / 16 | 76 / 34 / 22 / 16 |
| 32220 fayal-brezal, 32300, 32312 | 60 / 24 / 14 / 10 | 60 / 24 / 14 / 10 |
| 32311 denso o medianamente denso | 75 / 34 / 22 / 16 | 75 / 34 / 22 / 16 |
| 32320 xerófilo macaronésico | 40 / 17 / 8 / 5 | 40 / 17 / 8 / 5 |
| 33300 vegetación escasa | 58 / 25 / 12 / 7 | 24 / 14 / 8 / 6 |

Entre supraforestal templado y mediterráneo la diferencia es 63/30/10/7 mm en llano y 46/19/10/7 en pendiente. Entre matorral denso y abierto es 15/10/8/6 mm. En pendiente, confundir 32312 con 33300 reduce el perfil en 36/10/6/4 mm. La amplitud de 330 en pendiente aumenta a 24–76 / 14–34 / 8–22 / 5–16 mm; los extremos pueden pertenecer a perfiles distintos. El cambio medio de cuenca sería la diferencia local multiplicada por la fracción de superficie afectada si las demás variables se mantienen constantes. Son sensibilidades de filas, no errores medidos. La [resolución 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia determinados usos (viveros, invernaderos/otras zonas irrigadas y embalses), no estas filas. Se conserva SNCZI histórico.

### Implementación y controles

- WFS 320 y 330 pasan a contexto auxiliar: no se promociona CLC2018 322/323/333 ni un subtipo 321. Se mantienen los valores iniciales provisionales (32100 y 32300), se preservan los porcentajes y geometría WFS, las alternativas requieren nota específica que no se arrastra desde otra fila. Se exige justificación también antes de escribir ráster; hipótesis antiguas sin documentación requieren revisión; propuestas automáticas anteriores se recalculan. Se conserva la nota documentada de una elección compatible.
- 101 pruebas de SIOSE WFS, nativo, auxiliares, SNCZI/CLC y diálogos de ambos métodos (IC-5.2/SNCZI). Incluyen 17 candidatos WFS 320/330, nuevos candidatos nativos, cuatro grupos y ambas bandas (2 % y 3 %), cruces auxiliares compatibles/incompatibles, mezcla sin desglose, rechazo de justificaciones automáticas y persistencia de notas por perfil. Pruebas sintéticas, no contraste hidrológico con cuencas ni MITECO.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases (16 perfiles coincidentes, 28 condicionadas, 2 de supervisión obligatoria), 184 candidaturas WFS, 62 coberturas nativas, 189 candidaturas nativas, 42 registros de fuentes y control. Se cotejan todas las celdas con el código. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): 36 páginas, tablas regeneradas y renderizado de las secciones modificadas revisado.
- Avance técnico-documental estimado: 88 %, una estimación cualitativa de madurez, no porcentaje de equivalencias inequívocas ni validación empírica. Siguiente conjunto propuesto: revisar clases agrícolas 233/234 por manejo de calles y la distinción entre equivalencia hidrológica tabular y estado hidrológico observado (sin alterar los vectores coincidentes).

## 19/12/2026 · CODIIGE 233/234 y nativo 231/232 · Viñedo, olivar y abandono

Base [2b18ca7](https://github.com/jmdiez2026/HidroCAUMAX/commit/2b18ca7731eff78bfe9863d3261e701449afb2e2), v1.0.227. Continúa [93f172a](https://github.com/jmdiez2026/HidroCAUMAX/commit/93f172a8dc0122e88fc0a0c84cb0e3a1fb3fd698); se respetan los cambios intermedios. Esta revisión distingue coincidencia de perfil histórico, estado de manejo y cambio de cubierta por abandono.

### Fuentes y decisiones

- [IDEE CODIIGE-CT v2.4, anexo B, p. 45](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=45): 233 identifica cultivo de vid y 234 de olivo, independientemente de destino o forma de cultivo; 236 abarca asociación cuando no se pueden separar monocultivos. No declara régimen hídrico, cubierta de calles, laboreo ni abandono. 233/234 conservan 22100/22300 genéricos, con las variantes de secano y regadío de igual P₀. No se asigna automáticamente un subtipo ni se interpreta el código como observación hidrológica.
- [IGN, SIOSE AR manual v3.9 pp. 10, 13–14](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=17) y [estructura v3.3](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar): 231/232 **nativos** (no CODIIGE) son viñedo/olivar; 31 corresponde a secano (puede incluir riego esporádico), 32 a regadío, 38 a cultivo abandonado y DA grupo 22 a abandono. El uso de parcela 6200 por sí solo no acredita el abandono del componente. El 200 genérico con DA10 (viña) o DA15 (olivo) y 38 sí permite identificar el tipo de cultivo abandonado.
- [Copernicus 221](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-221.html) incluye viñedos recientemente abandonados que conservan las alineaciones o instalaciones características; admite tanto suelo desnudo como cubierta herbácea entre líneas. [CLC 223](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-223.html) excluye olivares abandonados: 323, o 322 únicamente en el norte ibérico en ese caso. [CLC 324](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-324.html) contempla transición forestal pero remite olivares abandonados a 323. No se presume que cualquier abandono haya producido matorral o transición forestal. 32100 y pasto de tierras abandonadas solo si hay cubierta herbácea actual acreditada; otras reconversiones se pueden justificar explícitamente. [CLC 241](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-241.html) y [243](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-243.html) son asociaciones o mosaicos reales; una simple cubierta de calles no prueba mezcla de cultivos ni vegetación seminatural. Se conservan las fracciones WFS.
- La rama nativa anterior aplicaba 21100-abandonadas o 23100-abandonados también al 231/232 con 38 o DA22. Se corrige esa hipótesis: **ninguna fila por defecto si se declara abandono**. Para viña, 22100 solo si la estructura original aún es reconocible; 32100, 32200/32210, 32300/32311/32312, 32400 y 23100-abandonados requieren demostrar formación/cubierta actual. Para olivo, se ofrecen 32300/32311/32312 y 32200/32210 (solo matorral mesófilo del norte ibérico). Si hay una reconversión diferente comprobada, el usuario puede seleccionar otra fila con justificación. No se inventan especie, estado de sucesión o fracción vegetal; incendios siguen teniendo prioridad y las contradicciones se remiten a revisión.
- [Gómez et al. (2011), Soil Use and Management 27, 502–514](https://doi.org/10.1111/j.1475-2743.2011.00367.x), seis sitios de Francia, España y Portugal durante 3–4 años: el efecto de cultivos de cobertura sobre la escorrentía anual no fue uniforme, aunque redujeron la erosión. [Rodrigo-Comino et al. (2018), Pedosphere, estudio archivado en UGR](https://digibug.ugr.es/handle/10481/86446), 105 simulaciones de lluvia en cultivos y parcelas abandonadas de España: en bancales de cítricos y olivos se recuperó cubierta densa; en laderas de almendro y viña la cubierta escasa y costras/surcos favorecieron erosión. Ambos trabajos justifican supervisar la estructura y el manejo y descartan una corrección universal de P₀ por abandono o cubierta de calles. No se transfieren sus resultados de parcela a una cuenca ni se recalibra el P₀.
- Evidencia auxiliar para cambios: ortofoto o reconocimiento con fecha compatible con la observación WFS, geometría completa y cubierta identificada; SIGPAC para cultivo declarado y régimen en campaña pertinente (no prueba estado físico del suelo); MFE y cartografía vegetal si acreditan formación actual. Una ortofoto no siempre determina manejo, especie o régimen. CLC2018 de tres cifras o WMS visual no es prueba de estos atributos. Los perfiles coincidentes 233/234 no reciben una nueva asignación automática por solape CLC.

### Sensibilidad tabular de P₀

[Guía SNCZI, anejo II, tabla 2, pp. 290–294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274). A/B/C/D en mm; se conserva el criterio de pendiente ≥3 % del motor.

| Fila histórica | P₀ <3 % | P₀ ≥3 % |
|---|---|---|
| 22100, 22110, 22120; 22300, 22310, 22320 | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |
| 21100-abandonadas (antigua hipótesis injustificada para leñosos) | 20 / 14 / 11 / 8 | 16 / 10 / 7 / 5 |
| 23100-abandonados (pasto acreditado) | 58 / 25 / 12 / 7 | 24 / 14 / 8 / 6 |
| 32100 pastizal natural | 80 / 35 / 17 / 10 | 53 / 23 / 14 / 9 |
| 32200/32210 mesófilo | 76 / 34 / 22 / 16 | 76 / 34 / 22 / 16 |
| 32300/32312 esclerófilo genérico/abierto | 60 / 24 / 14 / 10 | 60 / 24 / 14 / 10 |
| 32311 denso; 32400 transición | 75 / 34 / 22 / 16 | 75 / 34 / 22 / 16 |

Confundir viña todavía reconocible con labor abandonada reduciría el P₀ tabular en 55/20/8/6 mm (<3 %) y 46/18/8/5 mm (≥3 %). Entre los tipos candidatos para olivar abandonado la amplitud es 60–76 / 24–34 / 14–22 / 10–16 mm en ambas bandas; no es intervalo estadístico. El efecto medio de cuenca sería la diferencia local multiplicada por la fracción afectada a igualdad de los demás factores. La [modificación 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia viveros, otras áreas de irrigación/invernaderos y códigos de masas de agua, no estas filas. Se conserva la tabla SNCZI histórica.

### Implementación, ensayos y estado

- Las advertencias WFS 233/234 y sus matrices distinguen igualdad del vector, manejo no observado y posible abandono. El flujo nativo impide aceptar automáticamente o generar/recalcular un ráster cuando falta justificación para abandono de viña/olivo. Se preserva la lectura de registros antiguos con la anterior propuesta, pero las elecciones no documentadas deben revisarse antes de calcular de nuevo. Una nota documentada sigue siendo responsabilidad de quien supervisa; el programa no puede certificar su veracidad. No se cambia la clasificación A–D.
- 107 pruebas superadas en el núcleo (SIOSE WFS/nativo, auxiliares, CLC, reglas internas y ambos diálogos IC-5.2/SNCZI). Incluyen los seis vectores coincidentes, 14 candidaturas nativas adicionales, grupos A–D, pendientes 2 % y 3 %, mezcla declarada, prioridad de incendio, conflicto 31/32, lectura histórica, bloqueo de generación sin justificación y conservación de notas por elección. Advertencias de socket limitado y recurso SVG no disponible en la copia de prueba; no impidieron los ensayos. No se ejecutó contraste de cuencas reales/MITECO.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases (16 perfiles coincidentes, 28 condicionadas, 2 de supervisión obligatoria), 184 candidatos WFS, 62 coberturas nativas, 189 candidatos nativos sin atributos y 14 filas condicionadas adicionales (203 filas de alternativas nativas), 50 fuentes/control. Las seis hojas se cotejaron celda a celda con el código. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): 39 páginas, apéndice específico 4.1 de abandono; render y límites de página revisados.
- Avance técnico-documental estimado: 89 %. No es un porcentaje medido de exactitud temática ni una validación empírica. Siguiente conjunto propuesto: otros cultivos permanentes nativos 222/223/224 y CODIIGE 231/232/235 **con abandono o sustitución de arbolado explícito**, sin repetir la revisión de regadío ya realizada; verificar diferenciación entre frutal de secano y transición de cubierta.

## 19/12/2026 · CODIIGE 231/232/235 y nativo 222/223/224/241 · Frutales, algarrobos y otros permanentes

Base [0e24ea5](https://github.com/jmdiez2026/HidroCAUMAX/commit/0e24ea533ab7250362c7718d8fb57d49f8a25940), aplicación v1.0.227. Integración sobre [2ca7685](https://github.com/jmdiez2026/HidroCAUMAX/commit/2ca76855cf446fffe8a25b80e803a342868c20b8), v1.0.228, publicado durante esta revisión: se conservan todas las mejoras de WFS, teselas, buffer y alternativa nativa. Se amplía la revisión sobre abandono y cambios de cubierta, sin repetir la revisión de regadío ni la de viña/olivo.

### Evidencia documental y reglas adoptadas

- [IDEE CODIIGE-CT v2.4, anexo B, p. 45](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=45): 231 cítrico; 232 no cítrico incluye frutales de pepita, hueso, frutos secos y tropicales; 235 otros leñosos (p. ej., chumbera, morera); 236 asociación real de leñosos, no plantaciones madereras. No declara abandono, especie individual, laboreo, cubierta entre líneas o permeabilidad. Se conservan 22221, 22210 y 22200 como hipótesis iniciales, no como correspondencias exactas.
- [IGN SIOSE AR manual de fotointerpretación v3.9, pp. 12–14](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=19): coberturas nativas 222 (cítricos), 223 (no cítricos), 224 (frutos secos), incluida la producción de fruto del **algarrobo**; 241 otros permanentes. [Estructura v3.3](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar) identifica atributo 38 y DA22 abandono; 200 con atributo 38 y DA11/12/13 permite identificar antiguo cultivo. El uso 6200 de parcela no demuestra abandono de cada cubierta.
- [Copernicus CLC 222](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-222.html): admite frutales recientemente abandonados que conservan las estructuras; cuando estas desaparecen, contempla 324. Excluye algarrobo (remite a 311), castaño y nogal para aprovechamiento maderero (311), y vivero (211). [CLC 311](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-311.html) incluye algarrobos y masa olivo-algarrobo; sus condiciones forestales de cubierta, altura y dominancia no prueban por sí mismas la fila hidrológica histórica de masa espesa. En [MAPA ESYRCE 2019, catálogo p. 171 del PDF](https://www.mapa.gob.es/dam/mapa/contenido/estadisticas/temas/estadisticas-agrarias/2.agricultura/1.-encuesta-sobre-superficies-y-rendimientos-de-cultivos--esyrce/2019/boletin2019.pdf#page=171) se clasifica algarrobo como otro leñoso; la discrepancia temática entre fuentes impide una traducción universal por especie. **Se añade 31100 como candidatura condicionada, nunca automática**, para CODIIGE 232 y nativo 224 (incluido 200 con DA13). La evidencia debe acreditar especie y estructura forestal compatible con la fila histórica, con geometría y fecha. No basta 311 de CLC2018 ni la especie algarrobo por sí sola; un cultivo abierto o una especie distinta puede requerir otro perfil documentado.
- [Copernicus CLC 241](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-241.html): cultivos anuales asociados a permanentes. La igualdad numérica con el 241 nativo es accidental: se retira 24100 como propuesta ordinaria para esa cobertura. 22200/22210/22223 son únicamente candidaturas si se justifica cultivo y régimen compatible; una asociación anual/permanente acreditada sigue seleccionable manualmente.
- Ante 38 o DA22 en 222/223/224/241, se sustituye el antiguo par de hipótesis labor abandonada/pasto abandonado por candidaturas supervisadas según cubierta **observada**: perfil agrícola conservado (incluye la excepción 31100 condicionada), pastizal, matorral, transición forestal o pasto procedente de abandono. No se usa 21100-abandonadas por defecto; no se presupone recolonización forestal. [CLC 324](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-324.html) da fundamento temático al cambio, no una regla temporal automática. El WFS no declara abandono: sin fuente compatible se mantienen las hipótesis iniciales, sin convertir un solape visual en atributo.
- [Abrisqueta et al. (2007), Agricultural Water Management 93, 11–18](https://doi.org/10.1016/j.agwat.2007.06.002) compararon tratamientos de laboreo y microcuencas en albaricoqueros de regadío localizado en ladera durante tres años: la gestión afecta al balance hídrico y la escorrentía. [Duan et al. (2020), Journal of Hydrology 582, 124290](https://doi.org/10.1016/j.jhydrol.2019.124290) estudiaron la respuesta a 356 episodios naturales de lluvia bajo diferentes cubiertas de un frutal en China. La cubierta del suelo es hidrológicamente relevante, pero no aporta una conversión universal de estos ensayos a P₀ SNCZI. [Rodrigo-Comino et al. (2018), Pedosphere](https://doi.org/10.1016/S1002-0160(17)60441-7): la recuperación del suelo bajo abandono difiere entre cítricos en bancal y almendros en ladera. No se transfieren tasas o resultados de parcela a la aplicación ni a los grupos A–D.

### Sensibilidad tabular

[Guía SNCZI, anejo II, tabla 2, pp. 291–294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=275), valores del motor cotejados con las filas históricas en las revisiones previas. En mm, orden A/B/C/D; se conserva el criterio de pendiente ≥3 % del motor.

| Candidatura condicionada | P₀ <3 % | P₀ ≥3 % |
|---|---|---|
| 22210 secano | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |
| 22200, 22221, 22222, 22223 | 95 / 42 / 22 / 15 | 80 / 34 / 19 / 14 |
| 31100 frondosas (excepción acreditada) | 90 / 47 / 31 / 23 | 90 / 47 / 31 / 23 |
| 32400, 32311 | 75 / 34 / 22 / 16 | 75 / 34 / 22 / 16 |
| 32200, 32210 | 76 / 34 / 22 / 16 | 76 / 34 / 22 / 16 |
| 32300, 32312 | 60 / 24 / 14 / 10 | 60 / 24 / 14 / 10 |
| 32100 | 80 / 35 / 17 / 10 | 53 / 23 / 14 / 9 |
| 23100-abandonados | 58 / 25 / 12 / 7 | 24 / 14 / 8 / 6 |
| 21100-abandonadas (antigua hipótesis no adecuada a leñoso) | 20 / 14 / 11 / 8 | 16 / 10 / 7 / 5 |
| 24100 (solo asociación anual/permanente real) | 66 / 29 / 15 / 10 | 39 / 20 / 12 / 8 |

El paso 22210→31100 aumenta el P₀ tabular en 15/13/12/9 mm en llano y 28/19/16/13 mm en pendiente; la gama 232 pasa a 75–95/34–47/19–31/14–23 y 62–90/28–47/15–31/10–23, respectivamente. Son extremos de candidaturas, no una incertidumbre probabilística. En pendiente, confundir 22210 con pasto de tierra abandonada reduce el vector en 38/14/7/4 mm. La repercusión media de cuenca sería esta diferencia local multiplicada por la fracción afectada, si lo demás permanece constante. Se conserva la tabla histórica. La [modificación 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia determinados usos de vivero, otras zonas irrigadas/invernaderos y masas de agua, no las filas de esta revisión.

### Implementación y pruebas

- Candidatura 31100 en 232 WFS/224 nativo y 200+DA13; el control antes de generar ráster impide usarla sin justificación y las notas no se arrastran entre perfiles. Auxiliares siguen siendo contexto, no medición de especie o densidad. Otros permanentes 241 nativos sin dato adicional requieren justificación para todas las candidaturas. Abandono leñoso explícito 222/223/224/241 exige supervisión también al recalcular. Los registros históricos se pueden leer; las elecciones antiguas no documentadas deben revisarse. Una justificación textual no certifica por sí misma la veracidad de una observación; su comprobación corresponde al usuario. Los casos genéricos 200+DA22 sin tipo anterior y las asociaciones abandonadas 251–260 se reservan para la siguiente revisión.
- 114 pruebas del núcleo completo tras integrar las mejoras de v1.0.228, incluidas candidaturas abandonadas, cuatro grupos y pendiente 2 %/3 %, fracciones mixtas, preservación de geometría, bloqueo sin nota de generación, lectura histórica y aislamiento de notas al cambiar perfil. Advertencias de socket limitado y SVG ausente en la copia de prueba no invalidan los ensayos. No se contrasta con cuencas reales/MITECO.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases (16 perfiles coincidentes, 28 condicionadas, 2 de supervisión obligatoria), 185 candidaturas WFS, 62 coberturas nativas, 191 candidaturas nativas sin atributos + 57 condicionadas al abandono explícito, 58 fuentes y controles. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): 43 páginas. Regeneración con datos del motor, cotejo celda a celda de las seis hojas y renderizado de las secciones modificadas; límites de página revisados.
- Madurez técnica-documental estimada: 90 %. No es un porcentaje de exactitud temática ni una validación empírica. Siguiente conjunto propuesto: asociaciones de leñosos nativas 251–260 con abandono y 200 genérico sin identidad del antiguo cultivo, especialmente evitar confundir código compuesto con fracciones internas no observadas.

## 19/12/2026 · CODIIGE 236 · Asociaciones leñosas nativas 251–260 y abandono genérico 200

Base [1ac4717](https://github.com/jmdiez2026/HidroCAUMAX/commit/1ac4717bf308e647aac1265ab9e03585f28718e8), aplicación v1.0.230. Integración sobre [3c31981](https://github.com/jmdiez2026/HidroCAUMAX/commit/3c31981787591eb20246ffcd27a6e67997021f07), publicado durante esta revisión. Se preservan los cambios concurrentes previos; no se ejecuta validación en cuencas reales ni se interviene en las restantes fases del proyecto.

### Fundamento documental y decisiones

- [IDEE CODIIGE-CT v2.4, anexo B p. 45](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=45) incluye en 236 tanto asociación como mosaico leñoso que no puede separarse en monocultivos. No proporciona fracciones ni demuestra un régimen hídrico. [Manual IGN SIOSE AR v3.9 pp. 14–16](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=21) distingue 251 viñedo-olivar, 252 viñedo-frutal, 253 frutos secos-viñedo, 254 cítricos-viñedo, 255 frutos secos-olivar, 256 olivar-frutal, 257 olivar-cítricos, 258 cítricos-frutales, 259 cítricos-frutales de cáscara, 260 frutales-frutales de cáscara. Se conservan las geometrías y fracciones originales: **no se inventa una división 50/50**. Los dos usos son conocidos en nativo, no su proporción o laboreo.
- [CLC 242](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-242.html) caracteriza mosaicos de parcelas pequeñas, incluyendo permanentes; un permanente dominante puede generalizarse a 22x. [CLC 221](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-221.html) y [CLC 222](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-222.html) contemplan prioridades cartográficas por asociación, densidad y dominancia; [CLC 241](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-241.html) exige anuales y permanentes, no dos leñosos. Ni las prioridades ni el umbral cartográfico europeo del 50 % prueban el perfil hidrológico español de un recinto fino. Se añade 22200/22221/22222 a las alternativas WFS 236 de manera condicionada. 24212 sigue siendo una hipótesis inicial explícita y no una asignación exacta; cualquier alternativa exige justificación específica. CLC2018/SIGPAC son contexto, incluso con solape completo.
- Nativo 251–260: ofrecer candidaturas 24212/24222 si mosaico compatible, 24230-R/N solo si ambos regímenes acreditados, y los 22x compatibles con los componentes identificados; 31/32 restringen candidaturas sin convertirlas en aprobación automática. [Estructura de datos IGN](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Estructura_base_datos_SIOSE_AR.pdf#page=21): 200 con DA16 identifica asociación viña-olivo; atributo 38 o DA22 acredita abandono, no la cubierta posterior. La actividad 6200 de parcela no demuestra abandono de cada componente y 1600 no sustituye la composición identificada.
- Abandono 251–260/200+DA16: revisión obligatoria de estructura reconocible del antiguo viñedo/frutal, pasto, matorral o transición forestal. [CLC 223](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-223.html) excluye olivares abandonados: no se propone 22300 sin más; revisar 323 o 322 según bioclima/cubierta. No se propone 21100-abandonadas ni un mosaico activo simplemente por tratarse de una asociación. Para 200+38 o DA22 sin identidad anterior suficiente se elimina la propuesta ordinaria de labor/pasto abandonado: identificar primero cubierta actual. Los perfiles fuera de propuesta siguen siendo seleccionables con evidencia.
- [Moreno-de-las-Heras et al. (2019), Geomorphology 333, 73–91](https://doi.org/10.1016/j.geomorph.2019.02.014): síntesis mediterránea, la recuperación vegetal y la degradación de estructuras de bancales influyen sobre conectividad hidrológica y erosión, con resultados dependientes del contexto. [García-Ruiz et al. (2010), Geomorphology 120, 248–257](https://doi.org/10.1016/j.geomorph.2010.03.038): cambios de cubierta y efectos hidrológicos/geomorfológicos dependientes de escala en Pirineos. No hay fundamento para fijar un P₀ universal por edad de abandono ni trasladar directamente resultados de estos estudios a los valores tabulados.

### Sensibilidad tabular

[Guía SNCZI, anejo II, tabla 2, p. 292](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=276). Orden A/B/C/D; mm. Criterio del motor ≥3 % conservado.

| Candidatura condicionada | P₀ <3 % | P₀ ≥3 % |
|---|---|---|
| 24212 mosaico leñoso secano; 22100, 22300, 22210 | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |
| 24222 mosaico leñoso regadío; 22200/22221/22222/22223 | 95 / 42 / 22 / 15 | 80 / 34 / 19 / 14 |
| 24230-R mezcla de regímenes | 37 / 22 / 14 / 11 | 31 / 17 / 10 / 8 |
| 24230-N mezcla de regímenes | 37 / 22 / 14 / 11 | 34 / 20 / 13 / 10 |
| 32100 | 80 / 35 / 17 / 10 | 53 / 23 / 14 / 9 |
| 32200/32210 | 76 / 34 / 22 / 16 | 76 / 34 / 22 / 16 |
| 32300/32312 | 60 / 24 / 14 / 10 | 60 / 24 / 14 / 10 |
| 32311/32400 | 75 / 34 / 22 / 16 | 75 / 34 / 22 / 16 |
| 23100-abandonados (pasto acreditado) | 58 / 25 / 12 / 7 | 24 / 14 / 8 / 6 |
| 21100-abandonadas (no propuesta de leñoso) | 20 / 14 / 11 / 8 | 16 / 10 / 7 / 5 |

24222 frente a 24212 aumenta P₀ en 20/8/3/1 mm en llano y 18/6/4/4 mm en pendiente; 24212 frente a 24230-R difiere en 38/12/5/3 y 31/11/5/2 mm. La amplitud total de las 11 candidaturas WFS 236 permanece 37–95 / 22–42 / 14–22 / 11–15 mm en llano y 31–80 / 17–34 / 10–19 / 8–14 mm en pendiente; son extremos tabulares, no incertidumbre probabilística. En pendientes cambiar R por N en 24230 aumenta 3/3/3/2 mm. La repercusión media de cuenca escala con la fracción afectada manteniendo el resto fijo. No se altera la tabla histórica; la [modificación 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia determinados viveros, otras áreas de irrigación/invernaderos y masas de agua, no estas filas.

### Implementación y control

- Candidatos específicos de las diez asociaciones; abandono de leñosos o cultivo desconocido requiere evidencia al generar y al recalcular. Los registros históricos se conservan legibles; elecciones sin justificación se revisan. Justificar una elección no certifica que la observación sea verdadera; el usuario debe verificar la fuente. Incendio explícito mantiene su prioridad. Se bloquean combinaciones contradictorias de régimen y barbecho, y no se presume la cubierta impermeable de un cultivo protegido.
- 134 pruebas superadas del núcleo SIOSE/CLC/ráster y ambos diálogos (GDAL y QGIS offscreen): identidad de componentes, conflicto, atribución explícita, ausencia de datos, lectura histórica, bloqueo sin nota, aislamiento de notas, cuatro grupos y pendiente, mezcla de fracciones 60/40 declaradas, nueva cobertura y pruebas concurrentes sintéticas. Advertencias de socket limitado, SVG ausente y deprecaciones en el entorno de pruebas; sin fallos.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases CODIIGE (16 perfiles coincidentes, 28 condicionadas, 2 de supervisión obligatoria), 188 candidaturas WFS, 62 coberturas nativas, 223 alternativas nativas sin atributos y 165 adicionales condicionadas (388 filas en detalle), 67 fuentes y controles. Las seis hojas coinciden celda a celda con el motor, sin errores de fórmulas. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): 53 páginas, con sección 4.1 de abandono; render y límites comprobados.
- Madurez técnica-documental estimada: 91 %. No es exactitud cartográfica, ni calibración, ni validación hidrológica empírica. Siguiente conjunto propuesto: huertas nativas 280 y WFS 150 cuando coexisten edificios, cubierta protegida, actividad hortícola y vegetación; distinguir la cubierta efectiva y no repetir la revisión genérica de regadío.

## 19/12/2026 · CODIIGE 150/220 · Huerta nativa 280 y cultivo protegido 36

Base [99dbafce](https://github.com/jmdiez2026/HidroCAUMAX/commit/99dbafce9960d3e7e254516368cbcf5769a1e0c0), aplicación v1.0.233. Revisión incremental sobre los cambios de asociaciones leñosas de [c97f268](https://github.com/jmdiez2026/HidroCAUMAX/commit/c97f26810fb6e8dfb5ec4079cfdfc20c65f52dbb); no se interviene en las demás fases.

### Fuentes y decisiones

- [IDEE CODIIGE-CT, pp. 44 y 48](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=48): 150 describe asentamientos dispersos con pequeñas huertas de hortalizas/legumbres regadas, a veces mezcladas con frutales; 220 comprende cultivos forzados bajo estructuras o láminas de protección, incluidos leñosos. No declara la superficie cubierta ni la conectividad del drenaje. 150 conserva 21210-R **solo como hipótesis provisional**; se añade 24120 (asociación anual/permanente) y 11210/11220 (variantes de tejido discontinuo), sin deducir fracciones ni tipo de tejido a partir del código WFS. Toda alternativa exige justificación específica. 24223 se reserva al mosaico anual/permanente regado. 220 añade alternativas 22100, 22200/22221/22222 y 22300 condicionadas a identidad y cubierta efectiva; no tiene propuesta automática. 
- [Manual IGN SIOSE AR v3.9, pp. 10–11 y 17](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=17): el atributo 36 identifica cultivo protegido bajo plástico/invernadero con instalación de riego permanente; no cuantifica proporción sellada. La cubierta 280 nativa tiene horticultura de regadío, ocasionalmente frutales entremezclados ([definición de huerta](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=23)); no equivale automáticamente a 21100 ni a asentamiento. Los candidatos 21210-R/N, 24120 y 24223 requieren acreditar la composición. Se bloquea la combinación 280/36 con atributo 31 secano, protección sobre cubierta incompatible o arroz, y se exige revisar el abandono y la cubierta actual. Atributo 47 incendio mantiene su prioridad. Una asociación leñosa protegida no proporciona fracciones; se pide supervisión sin perfil propuesto. Si aparece 36 en un cultivo individual conocido, se propone 21220 condicionado más los perfiles de cultivo expuesto compatibles. 
- [CLC 112](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-112.html), [CLC 242](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-242.html), [CLC 241](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-241.html) y [CLC 212](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-212.html): distinguen tejido discontinuo, mosaico, asociación en parcela y regadío/invernaderos mediterráneos. Los umbrales europeos son de generalización cartográfica, no mediciones de sellado ni de fracción impermeable de cada polígono fino. No contar invernaderos como edificios residenciales. No trasladar sin prueba el criterio europeo de 211/212 de regadío a subtipos españoles SNCZI.
- [Carvajal et al. (2014), Agricultural Water Management 131, 146–155](https://doi.org/10.1016/j.agwat.2013.09.006): aprovechamiento de escorrentía de cubiertas de invernadero en Almería. [la Cecilia et al. (2026), Communications Earth & Environment 7, 523](https://doi.org/10.1038/s43247-026-03522-y): diferentes rutas de drenaje o captación del agua de cubierta. Estos estudios sustentan la importancia del manejo y la conectividad, no calibran P₀ de SNCZI ni justifican inferir un coeficiente de salida. 
- Las equivalencias inversas a 150 son componentes potenciales del complejo, y a 220 dependen de la protección declarada. CLC2018/WMS no permite demostrar por sí solo fracción cubierta, especie, fecha, captación ni laboreo. No se inventan fracciones; las del WFS se conservan.

### Sensibilidad tabular y diferencia normativa

Valores históricos de la [Guía SNCZI, anejo II, tabla 2](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274), orden A/B/C/D (mm); se conserva el criterio de pendiente del motor.

| Candidatura | <3 % | ≥3 % |
|---|---|---|
| 21210-R herbáceo regado | 47 / 25 / 16 / 13 | 37 / 20 / 12 / 9 |
| 21210-N | 47 / 25 / 16 / 13 | 42 / 23 / 14 / 11 |
| 24120 / 24223 | 106 / 48 / 22 / 15 | 75 / 33 / 18 / 14 |
| 11200/11210/11220 | 24 / 14 / 8 / 6 | 24 / 14 / 8 / 6 |
| 21100-hortalizas-R | 29 / 19 / 14 / 11 | 23 / 13 / 8 / 6 |
| 21100-hortalizas-N | 29 / 19 / 14 / 11 | 25 / 16 / 11 / 8 |
| 22100 / 22210 / 22300 | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |
| 22200 / 22221 / 22222 / 22223 | 95 / 42 / 22 / 15 | 80 / 34 / 19 / 14 |
| 21220 histórico | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |

24120/24223 frente a 21210-R: +59/23/6/2 mm en llano y +38/13/6/5 mm en pendiente; 11200 frente a 21210-R: −23/11/8/7 y −13/6/4/3 mm (todos los componentes negativos). El rango 150 permanece 24–106/14–48/8–22/6–15 mm en llano y 24–75/14–33/8–18/6–14 mm en pendiente; 220, 0–95/0–42/0–22/0–15 y 0–80/0–34/0–19/0–14. Son límites entre candidatos, no incertidumbre probabilística.

La [resolución 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489), tabla 2.3, cambia explícitamente 21220 a 47/25/16/13 en llano, 37/20/12/9 con R o 42/23/14/11 con N en pendiente. Ante cubierta significativa de invernadero, prescribe ponderación: parte cubierta por plástico/vidrio 0, resto valor de esa tabla. Ejemplo estrictamente ilustrativo con 60 % cubierto acreditado y 40 % restante: 18,8/10/6,4/5,2 mm llano; 14,8/8/4,8/3,6 con R y 16,8/9,2/5,6/4,4 con N en pendiente. Ese 60 % no es una inferencia ni una calibración. La misma aritmética para componentes históricos explícitos 60 % 21220 + 40 % 21210 reproduce las cifras porque 21210 histórico y 21220 residual 2018 coinciden numéricamente. **Se conserva SNCZI histórico**, no se implementa una sustitución normativa. No se asigna automáticamente cero a toda la unidad por ser protegida.

### Implementación y control

- Revisión obligatoria de 280 y 36; bloqueos de generación y recálculo ante falta de justificación humana para estos casos y WFS220, incluso para 21220 escogido fuera de propuesta. Los textos automáticos de hipótesis/auxiliares no bastan. Se conserva legibilidad de decisiones históricas y se exige revisar las antiguas no documentadas. La nota de usuario no certifica por sí misma la observación: verificar fuente, fecha, geometría, cobertura y atributo. 
- 137 pruebas del núcleo SIOSE/CLC/ráster y diálogos GDAL/QGIS offscreen superadas. Se prueban las nuevas candidaturas y perfiles, los cuatro grupos y pendiente 2 %/3 %, fracciones 60/40 explícitas sintéticas, bloqueo de generación sin evidencia, lectura histórica, conflictos y aislamiento de notas. Advertencias de socket limitado, SVG ausente y deprecaciones de la copia de prueba; no son fallos de cálculo. No se ejecuta contraste con cuencas reales/MITECO.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases (16 perfiles coincidentes, 28 condicionadas, 2 obligatorias), 196 candidaturas WFS, 62 coberturas nativas, 220 candidaturas sin atributos + 165 abandono + 25 protección (410 filas de detalle); 77 fuentes y controles acumulados, no necesariamente 77 publicaciones distintas. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): 58 páginas y nueva sección 4.2. Cotejo de seis hojas, fórmulas y render de las zonas modificadas.
- Madurez técnica-documental estimada: 92 %. No es exactitud cartográfica ni validación empírica. Siguiente revisión: grupos de cultivo DA31/32/33/34, industriales y aromáticas herbáceas/leñosas; no inferir madera o permanencia desde nomenclatura, 200 genérico y 241.

## 19/12/2026 · CODIIGE 235/210 · Cultivos industriales, aromáticos y medicinales DA31–34

Base [d6945ec](https://github.com/jmdiez2026/HidroCAUMAX/commit/d6945ec6467040e8fd84866880327538cfa7e371), aplicación v1.0.234. Continúa [da1c976](https://github.com/jmdiez2026/HidroCAUMAX/commit/da1c9767088ce6c144821a27a6bb50cf20f6fe44), sin intervenir en otras fases ni ejecutar contraste con cuencas reales/MITECO.

### Fundamento documental y decisiones

- [IGN, Estructura de la base de datos SIOSE AR v3.3, Anexo IV, p. 25](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Estructura_base_datos_SIOSE_AR.pdf#page=28): CPROD_GRUPO resume la declaración de productos del año de referencia; 31 industriales herbáceos, 32 industriales permanentes, 33 aromáticas/medicinales herbáceas, 34 aromáticas/medicinales leñosas. Se conserva el campo DA_CPROD_GRUPO del inventario nativo, sin reconstruirlo del WFS. [Manual de fotointerpretación IGN v3.9 pp. 11 y 14](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=18): 210 incluye industriales y aromáticas herbáceas, también algunas plantas plurianuales/semipermanentes; 241 es otros cultivos permanentes. El [Anexo B CODIIGE-CT pp. 44–45](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=45) delimita cultivo herbáceo labrado/rotación y leñoso persistente (excluye árboles explotados por madera); 235 incluye chumbera, morera y otros leñosos. Ni carácter industrial de producto ni tallo leñoso implica suelo industrial o bosque.
- [CLC 211](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-211.html) incluye plantas aromáticas/medicinales, lavanda industrial, arbustos bajos cultivados y ciertos cultivos plurianuales; excluye lúpulo, mimbre y permanentes de rosa. [CLC 222](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-222.html) incluye industrias agrícolas permanentes (p. ej. morera, té), lúpulo, mimbre y rosas permanentes; excluye madera de frondosas y algunos herbáceos plurianuales. Por tanto, ni 241 nativo ni DA32/34 implican frutal de manera unívoca. [CLC 212](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-212.html) requiere infraestructura de riego arable y excluye ciertos sistemas como goteo del criterio europeo de clasificación; ese criterio no debe usarse automáticamente para elegir el subtipo español 21210 de P₀. 
- Nativo 200/210 + DA31/33: analogías condicionadas 21100-cereales-R/N o hortalizas-R/N, y 21210-R/N según régimen 31/32; ninguna es una observación exacta de cereal u hortaliza. Se excluye vivero y labor abandonada de candidaturas activas. DA32/34 sobre 200/241: ofrecer 22200 genérico y 22210/22223 por régimen cuando se acredite una plantación industrial permanente compatible, o 21100/21210 si la especie y manejo justifican cultivo arable bajo. 210 con DA32 permite únicamente analogías arables supervisadas; 210 con DA34 información contradictoria, sin candidatura. 241 sin producto declarado amplía sus posibilidades a 211/212, siempre supervisadas. 31/33 frente a cobertura discordante no genera candidatura automática. 
- Las cuatro familias requieren supervisión; 36 mantiene el control explícito de protección, 37 o 38 sin cubierta actual acreditada devuelve revisión sin propuesta ordinaria. Incendio explícito conserva prioridad. La cobertura, producto y régimen son datos distintos; no inferir vivero, bosque, matorral espontáneo, instalación industrial o asociación 24100. Los perfiles fuera de propuesta permanecen seleccionables con evidencia específica, y los registros históricos son legibles pero no habilitan cálculo sin justificación.
- WFS235: 22200 conserva su carácter provisional, no es una equivalencia temática exacta. Se añaden seis candidaturas (21100-cereales-R/N, 21100-hortalizas-R/N y 21210-R/N) además de 22200/22210/22223. Todas las alternativas a 22200 requieren nota de evidencia, incluso al recalcular. El 200 genérico solo puede enlazar a 235 con estructura leñosa/producto acreditados. Se amplía compatibilidad de régimen auxiliar con las nuevas familias, pero el motor sigue tratando CLC2018/SIGPAC como contexto para 235 incluso con solape completo y campaña coincidente; no cambia el valor inicial por ese indicio. 210 conserva las candidaturas generales anteriores; se aclara la condición de analogía industrial/aromática sin introducir una falsa fila nueva. No se obtiene producto, fracción ni régimen de imágenes WMS.
- [Durán Zuazo et al. (2008), The Open Agriculture Journal 2, 15–21, IFAPA](https://www.juntadeandalucia.es/agriculturaypesca/ifapa/servifapa/registro-servifapa/f4d7ae4f-7214-4d12-a10d-250c6ce25501/download): ensayos de franjas de salvia, romero y tomillo en almendral con pendiente 35 %, respuesta dependiente de especie y manejo. [Durán Zuazo et al. (2008), Catena 73, 107–116](https://doi.org/10.1016/j.catena.2007.09.006) analizaron intensidad de cosecha de aromáticas espontáneas y escorrentía/erosión; no equivale a parcela de aromáticas cultivada. [Romano et al. (2016), ASABE](https://doi.org/10.13031/aim.20162460165): ensayos de lluvia simulada en Italia, configuración transversal/longitudinal y diferencias entre especies. Fundamentan pedir condición del suelo entre hileras y manejo, no calibrar un P₀ universal de lavanda ni asignar matorral natural a una plantación. Los ensayos de parcela no son validación de cuenca.

### Sensibilidad tabular

[Guía SNCZI, anejo II, tabla 2, pp. 290–291](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274); valores de las filas históricas implementadas, mm y orden A/B/C/D. No son P₀ medidos para aromáticas ni industrias específicas.

| Perfil candidato | <3 % | ≥3 % |
|---|---|---|
| 21100-cereales-R | 34 / 21 / 14 / 12 | 29 / 17 / 10 / 8 |
| 21100-cereales-N | 34 / 21 / 14 / 12 | 32 / 19 / 12 / 10 |
| 21100-hortalizas-R | 29 / 19 / 14 / 11 | 23 / 13 / 8 / 6 |
| 21100-hortalizas-N | 29 / 19 / 14 / 11 | 25 / 16 / 11 / 8 |
| 21210-R | 47 / 25 / 16 / 13 | 37 / 20 / 12 / 9 |
| 21210-N | 47 / 25 / 16 / 13 | 42 / 23 / 14 / 11 |
| 22210 | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |
| 22200/22223 | 95 / 42 / 22 / 15 | 80 / 34 / 19 / 14 |

22200 frente a 21100-hortalizas-R aumenta 66/23/8/4 mm en llano y 57/21/11/8 mm en pendiente; 22210 frente a 21100-cereales-R aumenta 41/13/5/2 y 33/11/5/2 mm. Las nueve candidaturas de 235 amplían el rango en llano de 75–95/34–42/19–22/14–15 a 29–95/19–42/14–22/11–15 mm; en pendiente de 62–80/28–34/15–19/10–14 a 23–80/13–34/8–19/6–14 mm. Estos límites son extremos de perfiles tabulados y no expresan probabilidades. En mezcla sintética declarada 60 % 21100-hortalizas-R y 40 % 22223 se obtienen 55,4/28,2/17,2/12,6 mm llano y 45,8/21,4/12,4/9,2 mm en pendiente. No se infieren fracciones de cultivos reales. No se modifica la tabla histórica SNCZI: [5.2-IC 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia determinados viveros/21220/masas de agua, no los perfiles de esta tabla.

### Control y continuidad

- 139 pruebas del núcleo SIOSE/CLC/ráster y diálogos GDAL/QGIS offscreen superadas. Se comprueba lectura DA_CPROD_GRUPO en GPKG sintético, candidaturas y contradicciones, protección, incendio, lectura de decisiones anteriores, bloqueo de generación sin justificación, precandidaturas de régimen, solape auxiliar, aislamiento de notas en ambos diálogos, ocho valores A–D/pendiente y mezcla explícita 60/40. Advertencias de socket limitado, SVG ausente y deprecaciones en la copia de prueba; sin errores de cálculo. La nota de usuario no verifica por sí sola el atributo, fecha o fuente.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases (16 perfiles coincidentes, 28 condicionadas, 2 de supervisión obligatoria), 202 candidaturas WFS, 62 coberturas nativas; 226 nativas sin atributos + 165 por abandono + 25 por protección + 66 DA31–34 (482 filas de detalle); 87 referencias/controles acumulados. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): nueva sección 4.3 de firmas DA31–34 (64 páginas). Cotejo de seis hojas y renderizado de secciones revisadas.
- Madurez técnica-documental estimada: 93 %. No es exactitud cartográfica, validación de campo ni calibración. Siguiente conjunto propuesto: grupos DA19/20/21 de rotación forestal corta, madera y otras superficies forestales; distinguir plantación de cultivos, árboles jóvenes, matorral transicional, destino de madera/biomasa y cobertura real (no confundir con 235).

## 19/12/2026 · CODIIGE 311–313 · Rotación forestal DA19–21 y estados de cubierta nativos

Base [3e7786e](https://github.com/jmdiez2026/HidroCAUMAX/commit/3e7786e02216391e2355017c4eca86b99ff68a7d), aplicación v1.0.234. Revisión incremental de estado de masa, plantación y corta; no se interviene en la tabla de grupos hidrológicos ni en otras fases.

### Fuentes y decisiones

- [IGN, Estructura SIOSE AR v3.3, anexo IV](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=28): CPROD_GRUPO expresa la familia de productos agrícolas declarados para el año de referencia; 19 forestal de rotación corta, 20 forestal maderero, 21 otras superficies forestales. No expresan especie, edad, FCC ni altura de la masa. No se convierten en 235 ni en 222 por el destino comercial.
- [IGN, Manual de fotointerpretación v3.9, pp. 18–22](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=28): las cubiertas 310/312/313/316 incluyen plantaciones, repoblaciones y estados jóvenes. 40 es origen de plantación; 41, ribera; 43, temporalmente desarbolado por fenómenos naturales; 44, cortafuegos; 45, corta reciente; 47, incendio. Ninguno mide la estructura actual. Atributo 40 no acredita por sí solo 31130; 41 tampoco garantiza condición de bosque consolidado. 43 y 45 requieren revisar regeneración, cubierta y especie; 44 exige distinguir herbazal y matorral/claras; no se presume incendio. 47 mantiene prioridad. Los desarbolados temporales no se convierten automáticamente en 333 (vegetación escasa natural).
- [IDEE CODIIGE-CT, pp. 44–46](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=46): 235 excluye árboles para producción de madera. 311–313 admiten FCC desde 10 %, altura potencial de 5 m en madurez y dominancia desde 70 %. [CLC 311](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-311.html), [312](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-312.html) y [324](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-324.html): el bosque consolidado utiliza habitualmente altura efectiva de 5 m y FCC mayor de 30 % o 500 pies/ha; dominancia superior al 75 %; 311/312 pueden incluir masas de rotación 8–20 años para madera o energía; las cortas y repoblaciones jóvenes pueden pertenecer a 324. No se deduce edad ni intervalo de rotación a partir de DA19. El MFE y CLC2018 son contexto de revisión, no activan por sí mismos un cambio automático de 311/312/313 a 324, ni distinguen claras de matorral boscoso.
- [Fernández et al. (2004), Forest Ecology and Management 195, 85–95](https://doi.org/10.1016/j.foreco.2004.02.052): en Galicia el tratamiento de los restos de corta y la cubierta del suelo condicionaron fuertemente la erosión después de la tala de eucalipto. [Schmidt-Walter y Lamersdorf (2012), BioEnergy Research 5, 546–562](https://doi.org/10.1007/s12155-012-9237-8): en plantaciones alemanas de rotación corta, el sauce pasó de 7,5 m antes de cosechar a unos 3 m tras el rebrote. Los estudios justifican observar fase de rotación, cubierta del suelo, residuos y fecha; ni erosión ni balance estacional son medidas de P₀ de evento.
- En las cuatro cubiertas arbóreas nativas se exige justificación específica, incluidas las combinaciones sin atributos. DA19–21 sobre cubierta incompatible no generan una hipótesis sin identificar la cobertura. La cubierta forestal explícita prevalece sobre la etiqueta productiva para acotar candidaturas. No se infieren proporciones, ni se reconstruye DA_CPROD_GRUPO ausente desde WFS. En WFS311/312/313 se mantienen 31100/31200/31300 como hipótesis iniciales, no correspondencias exactas; todo ajuste requiere justificar especie, altura, densidad, sotobosque y fase de aprovechamiento, fuente/fecha/geometría. Las decisiones históricas manuales documentadas se conservan; las antiguas automáticas se recalculan como provisionales. La nota de usuario no constituye verificación independiente.

### Sensibilidad tabular

[Guía SNCZI, anejo II, tabla 2](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274), mm en orden A/B/C/D:

| Perfil candidato | <3 % | ≥3 % |
|---|---|---|
| 31100/31110/31120/31140/31160; 31200/31210/31220; 31300 | 90 / 47 / 31 / 23 | 90 / 47 / 31 / 23 |
| 31130 | 94 / 42 / 22 / 15 | 79 / 34 / 19 / 14 |
| 31150 | 76 / 34 / 22 / 16 | 76 / 34 / 22 / 16 |
| 32400/32410/32420/32430 | 75 / 34 / 22 / 16 | 75 / 34 / 22 / 16 |
| 32400-claras | 40 / 17 / 8 / 5 | 40 / 17 / 8 / 5 |

Bosque consolidado frente a claras: +50/30/23/18 mm para A–D, ambas pendientes. 31130 menos 31100: +4/−5/−9/−8 mm en llano y −11/−13/−12/−9 en pendiente. WFS311: 40–94/17–47/8–31/5–23 mm en llano, 40–90/17–47/8–31/5–23 mm en pendiente; WFS312/313: 40–90/17–47/8–31/5–23 en ambas pendientes. Extremos de alternativas tabuladas, no probabilidades. Ejemplo estrictamente sintético 60 % 31130 y 40 % claras (fracciones expresamente declaradas): 72,4/32/16,4/11 mm en llano; 63,4/27,2/14,6/10,4 en pendiente. No se infieren fracciones de unidades reales ni se introduce un nuevo P₀ calibrado. La [modificación 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia determinados viveros, invernaderos y masas de agua, no las filas forestales anteriores. Se conserva SNCZI histórico.

### Implementación y control

- Revisión de candidaturas nativas, controles al generar/recalcular, contexto auxiliar WFS, registro de alternativas, notas independientes en los diálogos. 139 pruebas del núcleo SIOSE/CLC/ráster y diálogos GDAL/QGIS offscreen superadas. Se prueban firmas DA y atributos forestales, las alternativas y sus valores A–D/pendiente, conflictos, bloqueo sin nota, antigua decisión, MFE contextual y aislamiento de notas. Advertencias de socket limitado, SVG ausente y deprecaciones en la copia de prueba; no son fallos de cálculo.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases WFS (16 perfiles coincidentes, 28 condicionadas, 2 de supervisión obligatoria), 202 candidaturas WFS, 62 coberturas nativas; 240 candidaturas generales + 165 abandono + 25 protección + 66 cultivos especiales + 200 forestales (696 filas de detalle con firmas representativas, no todos los atributos posibles). 96 entradas de fuentes/controles acumulados. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): 80 páginas, sección forestal nueva. No validación HTTP WFS end-to-end ni contraste hidrológico con cuencas reales/MITECO.
- Madurez técnica-documental estimada: 94 %. No es un porcentaje de exactitud cartográfica ni validación empírica. Siguiente conjunto propuesto: DA24 multiuso/DA25 no agrícola y discordancias con la cubierta nativa; verificar primero el significado oficial y el estado del registro.

## 19/12/2026 · DA24/25 nativos · Usos de parcela, pasto arbolado 302 y dehesa

Base [b0279cd](https://github.com/jmdiez2026/HidroCAUMAX/commit/b0279cd5b9510c7a96ebac2f7370f999ef5c80a3), versión de aplicación 1.0.238. Se conserva la revisión SIOSE anterior [a176be1](https://github.com/jmdiez2026/HidroCAUMAX/commit/a176be1bd52d5ee9c41e65cf521d8f22101048aa) y los cuatro commits ajenos posteriores; no se modifican sus módulos ni su numeración.

### Fuentes y decisiones

- [IGN, Estructura SIOSE AR v3.3, anexo IV](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=28): 24 = multifunción, 25 = no agrícola o forestal. El grupo se obtiene de la declaración de agricultores del año de referencia; la documentación no proporciona una composición física equivalente para estos dos grupos. Las tablas de usos de parcela expresan actividades y ocupación por uso, no sustituyen T_VALORES ni asignan ese uso a cada componente de cubierta. [FAO, LCCS, cap. 2](https://www.fao.org/4/y7220e/y7220e06.htm) y [Copernicus EAGLE v3.1.2](https://land.copernicus.eu/en/technical-library/explanatory-documentation-of-the-eagle-concept-3_1_2/@@download/file#page=22) distinguen la cubierta física y la función socioeconómica. No inferir cultivo, estado de abandono, riego, laboreo, sellado ni fracciones a partir de DA24/25.
- [IGN, Manual AR v3.9, pp. 18–20 y 37](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=27): el atributo 42 de formación adehesada se retira de SIOSE AR 2017; el uso 1600 identifica dehesa. La cobertura 302 incluye pastos con presencia notable de árboles, incluso especies frutales, mezclas forestales y matorral o tierra calma arbolada. Por tanto 302 no identifica inequívocamente 24410 ni 23100-arbolados. No exigir 42 en 2017 como condición necesaria.
- [CLC 244](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-244.html) requiere pasto o labor asociados espacialmente a árboles forestales; las dehesas suelen tener FCC de 10–30 %. Excluye prados arbolados sin función agroforestal (231), arable/pasto mezclado con frutales (241), determinadas formaciones abandonadas (323/324) y coberturas arbóreas superiores a 30 % (31x). Estos son criterios generales de clasificación CLC, no mediciones de una unidad SIOSE AR ni umbrales de P₀ calibrados. La existencia de DA24, 1600 o 42 no acredita por sí sola el 244. 
- [Cerdà et al. (1998), Earth Surface Processes and Landforms 23:195–209](https://produccioncientifica.usal.es/documentos/5ddfc0232999525d8968c286), DOI 10.1002/(SICI)1096-9837(199803)23:3<195::AID-ESP830>3.0.CO;2-I: ensayos de lluvia simulada en Extremadura, 56,6 mm/h durante 1 h, parcelas de 0,25 m²; la sequía, presión de pastoreo, cubierta y repelencia al agua bajo copas afectan la infiltración local. [Lunka y Patil (2016), Hydrological Processes 30:945–958](https://doi.org/10.1002/hyp.10630), estudio de Gales: configuración de arbolado y exclusión de ganado modifican intercepción, infiltración y densidad aparente. No trasladar magnitudes de esos ensayos a toda dehesa española ni a umbrales SNCZI sin calibración. [Carreira et al. (2023), revisión portuguesa](https://dspace.uevora.pt/rdpc/bitstream/10174/39319/1/2023_carreira_etal_review.pdf): el montado comprende interacciones de suelo, pasto, árboles y ganado, no una única cubierta física.
- 200 genérico + DA24/25 sin atributos que identifiquen un estado de cultivo concreto: sin candidatura, incluso con 31/32. Atributo 36 (protegido) o 37 (barbecho) siguen sus controles previos. 210 + 31/32 conserva candidatos herbáceos de secano/regadío pero excluye 21100-viveros; 232 + DA25 conserva olivar como candidato condicionado, no confirma continuidad agrícola. Una cobertura artificial o hídrica explícita con DA25 se mantiene como tal; no se deduce cuál es el subtipo. Toda firma DA24/25 obliga a justificar el perfil al generar y recalcular; 25 con cobertura agrícola requiere resolver discordancia.
- Se corrige una inferencia previa: 1600 en una parcela no hace agroforestal cada componente de la parcela. Para 200/210, 290–302 o forestal/matorral se incorporan perfiles 244 compatibles como alternativas, conservando las candidaturas de la cubierta observada. No se proponen 244 para edificaciones, embalses, olivar aislado, huertas o asociaciones leñosas, ni al interpretar 36, 37, 38, 43–45 o 47. Los candidatos 244 no implican descomposición o reparto nuevo. 302 sin atributos también requiere supervisión; ofrece 23100-arbolados, 24400/24410/24420, 32400/claras o 31100/31200/31300 solo cuando se acredite la estructura y el aprovechamiento correspondiente. El WFS 260 conserva su tratamiento anterior y no reconstruye DA24/25, 1600, 42 ni porcentajes internos; las fuentes CLC2018/MFE son contexto, no una inferencia de uso del componente. No se añade 244 a 101 por la actividad de la parcela.
- Las decisiones históricas de estos casos son legibles si constaban como propuesta, pero se bloquea generar/recalcular sin nota de evidencia. Ambos diálogos comparten el control; el texto de una elección no se transfiere automáticamente a otra. Una nota no demuestra por sí misma la validez del atributo, la fecha, la geometría y la cobertura.

### Sensibilidad tabular

[Guía SNCZI, anejo II, tabla 2, pp. 290–293](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274), mm en orden A/B/C/D:

| Perfil candidato | <3 % | ≥3 % |
|---|---|---|
| 23100-arbolados (prados arbolados) | 120 / 55 / 22 / 14 | 70 / 33 / 18 / 13 |
| 24400/24410/24420 (agroforestal) | 80 / 35 / 17 / 10 | 53 / 23 / 14 / 9 |
| 31100/31200/31300 (bosque consolidado) | 90 / 47 / 31 / 23 | 90 / 47 / 31 / 23 |
| 32400 (transición) | 75 / 34 / 22 / 16 | 75 / 34 / 22 / 16 |
| 32400-claras | 40 / 17 / 8 / 5 | 40 / 17 / 8 / 5 |
| 21100-cereales-R | 34 / 21 / 14 / 12 | 29 / 17 / 10 / 8 |
| 21100-hortalizas-R | 29 / 19 / 14 / 11 | 23 / 13 / 8 / 6 |
| 21210-R | 47 / 25 / 16 / 13 | 37 / 20 / 12 / 9 |
| 22310 (olivar secano) | 75 / 34 / 19 / 14 | 62 / 28 / 15 / 10 |

Prado arbolado menos agroforestal: +40/+20/+5/+4 mm en llano y +17/+10/+4/+4 mm en pendiente. Familia 302 ampliada: extremos de candidaturas 40–120/17–55/8–31/5–23 mm en llano y 40–90/17–47/8–31/5–23 en pendiente; no son intervalos probabilísticos. Ejemplo estrictamente sintético: parcela con DA24/25 y uso 1600, porcentajes originales expresos 60 % 21100-cereales-R y 40 % 31100, da 56,4/31,4/20,8/16,4 mm en llano y 53,4/29/18,4/14 mm en pendiente. Si se impusiera 24400 a toda la parcela se obtendría 80/35/17/10 y 53/23/14/9 respectivamente, variación no justificada de +23,6/+3,6/−3,8/−6,4 y −0,4/−6/−4,4/−5 mm. No son medidas de una cuenca; es sensibilidad de asignación. La [modificación 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) cambia determinados viveros, invernaderos y masas de agua, no las filas de pasto arbolado y agroforestal. El catálogo histórico y el corte de pendiente se conservan.

### Implementación y control

- 141 pruebas del núcleo SIOSE/CLC/ráster y diálogos GDAL/QGIS offscreen superadas. Se comprueba lectura nativa DA24/1600 desde GeoPackage sintético y fracciones 60/40, cubiertas discordantes, ausencia de hipótesis cuando falta identidad, no promoción artificial/hídrica a 244, perfiles A–D para ambas pendientes, antigua decisión legible y bloqueo sin evidencia, cambio de notas en los dos diálogos. Las advertencias de SVG ausente en la copia de pruebas, sockets y deprecaciones no ocasionan fallo de las pruebas. No se hace contraste hidrológico real/MITECO ni consulta WFS HTTP integral.
- [Excel v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx): 46 clases, 202 candidaturas WFS, 62 coberturas nativas; 247 candidaturas generales + 165 abandono + 25 protección + 66 cultivos especiales + 200 forestales + 67 registros DA24/25/dehesa (incluyen dos firmas sin propuesta, sin valores de P₀): 770 registros detallados. 104 entradas acumuladas de fuentes y controles. [PDF v3](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf): 87 páginas, sección 4.5.
- Madurez técnica-documental estimada: 95 %; no exactitud cartográfica ni validación empírica. Siguiente revisión: usos HILUCS y cubiertas en recintos de ganadería, instalaciones agrícolas/forestales y suelos no edificados (especialmente 1120, WFS121/122; revisar qué falta respecto de la revisión inicial de actividades).

## 19/12/2026 — instalaciones primarias, suelo urbano no edificado y estado de la cubierta

Base remota examinada: v1.0.243, commit `4df0be03f785c16c6692ad81113cc29522429cd5`. Se mantienen la tabla histórica SNCZI y los perfiles A–D, el criterio de pendiente del 3 % y las decisiones históricas legibles; no se cambia la versión del complemento en esta revisión.

### Evidencia y decisión

| Caso | Decisión | Evidencia necesaria para cerrar |
|---|---|---|
| CODIIGE WFS 121 / 122 | Hipótesis provisionales históricas: granja / instalación industrial-comercial; no confundir actividad de recinto con cubierta de cada componente. | Actividad, cubierta, superficies selladas, agua, gestión de patios y drenaje; vivero acreditado y su estructura si procede. |
| Nativo 121 SNE | El suelo urbano no edificado no es automáticamente obra (13300); 11200 condicionado a contexto urbano discontinuo, estructura y sellado acreditados. | Cubierta actual, fecha, entorno, geometría. 28 acredita estado de obra, no impermeabilidad. |
| Nativo 122 ZAB | Sin candidato automático: posible incoherencia urbano-rústica; no equiparar a 14100 ni 33300 por el nombre; retirar equivalencias inversas automáticas con 113/354. | Identificación de la superficie mediante evidencia coetánea y espacialmente coincidente. |
| Nativo 101/104/111/121 con atributo de uso 1120, 1200 o 1410 | Candidatos funcionales condicionados, no imponerlos a cultivos, árboles ni láminas de agua explícitas. | Distinguir granja, nave/almacén, instalación de servicios, vivienda, terreno pavimentado, suelo no sellado y agua. Uso de parcela no mide la fracción de ninguno. |
| Nativo 26 / 28 / 29 | Abandono artificial / construcción / ruinas son estados distintos. 28 permite proponer 13300 en cubiertas artificiales, con supervisión. 28 junto a 26 o 29 es discordante: sin propuesta. | Estado actual, cubierta y fecha; una ruina no equivale por defecto a suelo desnudo; 26 tampoco es abandono agrícola (38). |

La [especificación IGN AR v3.9 pp. 1, 3, 5–6](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=12) distingue SNE y ZAB de manera expresa, así como dichos atributos. Sus [pp. 34–36](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=42) muestran que 1120 incluye viviendas agrícolas, granjas, almacenes y bodegas; 1200 comprende bosques, viveros, depósitos; 1410 es acuicultura, sin fracción explícita de agua. La [guía CODIIGE v2.4](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=47) precisa 121 (instalaciones primarias, incluida piscicultura, no los campos), 122 (instalaciones forestales, viveros, no bosque anexo) y 354 (suelo desnudo natural o por erosión). [CLC 121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) permite superficies pavimentadas y no pavimentadas dentro de recintos funcionales, así como instalaciones agrarias; [CLC 133](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-133.html) diferencia obras activas y solares abandonados. Vero y Doody (2021), [DOI 10.1002/jeq2.20285](https://doi.org/10.1002/jeq2.20285), revisan las vías de aportación de agua y contaminantes desde patios de granjas, dependientes de infraestructura, gestión y lluvia; Arnáez et al. (2004), [DOI 10.1016/j.catena.2003.09.002](https://doi.org/10.1016/j.catena.2003.09.002), presentan 28 simulaciones de lluvia en pistas forestales no asfaltadas del NE de España: la respuesta varía con las condiciones de superficie. No se derivan valores SNCZI de estos estudios.

### Sensibilidad de asignación (mm de P₀; orden A/B/C/D)

| Perfil histórico SNCZI | Pendiente <3 % | Pendiente ≥3 % |
|---|---|---|
| 12100-granjas | 24/14/8/6 | 24/14/8/6 |
| 12100 industria/comercio; 12120 equipamiento | 6/4/3/3 | 6/4/3/3 |
| 11200 / 13300 | 24/14/8/6 | 24/14/8/6 |
| 14100 | 53/23/14/10 | 53/23/14/10 |
| 33300 | 58/25/12/7 | 24/14/8/6 |
| 51220 (analogía de lámina libre acreditada) | 0/0/0/0 | 0/0/0/0 |

La diferencia granjas menos industria es +18/+10/+5/+3 mm en ambos tramos. La identidad numérica 11200/13300/granjas no acredita identidad semántica. Ejemplo estrictamente sintético: si una geometría contiene 40 % granja, 40 % industria y 20 % lámina de agua con fracciones originales acreditadas, la ponderación es 12/7,2/4,4/3,6 mm; atribuir todo a granja daría 24/14/8/6 mm. No son resultados observados. La [modificación 5.2-IC de 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) incorpora para viveros 75/34/19/14 en llano y 62/28/15/10 en pendiente; no sustituir el valor histórico de las filas de otras zonas de irrigación ni aplicar ese perfil a todo el recinto forestal por WFS 122. La tabla histórica sigue intacta.

### Implementación, prueba y exportación

- Revisados motor nativo, equivalencias WFS, validación/auxiliares y ambos diálogos. Las hipótesis que exigen justificación no se consolidan sin nota específica de la decisión; decisiones anteriores legibles, no reutilizadas silenciosamente si carecen de evidencia. No se convierte una superficie de actividad HILUCS en una cubierta homogénea. Se preservan las fracciones originales.
- 145 pruebas del núcleo SIOSE/CLC/ráster y diálogos GDAL/QGIS offscreen superadas. Se prueban firmas sin candidato, estados incompatibles, discrepancias WFS–nativo, perfiles condicionados, regeneración y notas. Advertencias de SVG ausente en la copia de prueba, sockets y deprecaciones no ocasionaron fallos. No se ejecutó descarga WFS HTTP integral ni validación de campo.
- Excel v3: 46 clases WFS (16 con perfil coincidente, 28 provisionales, 2 de supervisión obligatoria), 202 alternativas WFS; 62 coberturas nativas; 810 registros detallados nativos (244 generales, 165 abandono, 25 protección, 66 cultivos especiales, 200 forestales, 67 DA24/25/dehesa, 43 instalaciones y estados; cinco firmas sin propuesta, sin P₀). 112 referencias/controles. Las seis hojas se compararon celda a celda con los datos preparados, sin discrepancias; PDF v3, 92 páginas.
- Madurez técnica-documental estimada: 96 %, no exactitud cartográfica ni validación empírica. Próxima revisión: cubiertas lineales/caminos no pavimentados nativos y atribución de perfil según cubierta, no por uso; comprobar contra revisiones previas de transporte antes de añadir reglas. No se realiza contraste MITECO/cuencas reales ni otras fases del proyecto.

## 2026-12-19 (segunda revisión): redes viarias y caminos, cubierta frente a función

Base revisada: main a5e40caae794c05bcef0b2773e94cf649cefd290 (v1.0.252). Se conserva la tabla histórica SNCZI, sin sustituir sus parámetros por los de la instrucción 5.2-IC ni por CN estadounidenses.

| Caso | Decisión | Evidencia para resolver |
|---|---|---|
| WFS 161 (red viaria y ferroviaria) | 12200 provisional; toda decisión, incluidas alternativas 12210/12220, exige justificación. No es una medición de superficie impermeable. | Distinguir calzada, ferrocarril, caminos, márgenes y otras cubiertas; geometría, firme y fecha. |
| Nativo 140 RTT | Red genérica; 12200 condicionado. Puede considerar 12220 con contexto ferroviario verificado. | No trasladar automáticamente el uso de una parcela a cada cubierta. |
| Nativo 142 CAR / 143 VIU / 144 CAM | 12200 analogía funcional condicionada; 12210 sólo si se acredita su perfil. Retirada la sugerencia automática de tejido urbano para 143 y de 33300 para 144. No heredar 12220 del uso 4122. | Tipo de vía, firme, drenaje y proporción de las cubiertas; tramo natural o sin tratamiento no equivale automáticamente a suelo natural escasamente vegetado. |
| Nativo 104 con usos de transporte 4111/4112/4113/4121/4122/4150 | Exigir justificación al generar y recalcular, sin deducir una cubierta homogénea por actividad. | Evidencia del componente y de su superficie. |
| Nativo 141 AUT | Mantiene 12210 (autopistas/autovías definidas); no se extiende esa equivalencia a caminos. | El catálogo de estructura identifica 141; el manual presenta una errata al repetir 140 para AUT. |
| Obra, abandono y contradicciones | 142+28 admite analogía 13300 en construcción; 140+26/28 no tiene propuesta por discordancia. | Comprobar el estado contemporáneo real. |

**Fuentes.** [IGN, manual fotointerpretación SIOSE AR v3.9, pp. 7–9](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=15) permite carreteras catalogadas con partes sin asfaltar, distingue vías urbanas y caminos/sendas incluso naturales. [IGN, estructura de base de datos, p. 17](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=20) identifica 141 AUT. [Manual, pp. 57–58](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=64) precisa usos de transporte, distintos de cubierta. [Copernicus CLC 122](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-122.html) contempla firmes artificiales (incluido macadam) y terrenos asociados; su umbral cartográfico de anchura no debe trasladarse a la geometría SIOSE AR. [CLC 333](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-333.html) caracteriza superficies naturales de vegetación escasa: no es sinónimo de camino sin asfalto. El catálogo BTN25 del IGN contempla FIRME (0623L02: 01 pavimentado, 02 tratamiento superficial, 03 sin tratamiento, 98 desconocido); una línea no establece anchura, fracción de superficie ni fecha de observación del firme. Sólo podría auxiliar tras comprobar correspondencia temporal y espacial; no se automatiza.

**Fundamento hidrológico.** Jordán-López et al. (2009), [DOI 10.1016/j.scitotenv.2008.09.047](https://doi.org/10.1016/j.scitotenv.2008.09.047), 36 simulaciones a 90 mm/h, observaron coeficientes estacionarios de escorrentía distintos en talud de desmonte (85,9 %), relleno lateral (58,6 %) y plataforma (21,5 %). No son P₀. Kastridis (2020), [DOI 10.3390/f11111201](https://doi.org/10.3390/f11111201), explica la compactación, interceptación del flujo subsuperficial y conectividad mediante cunetas. USDA NRCS NEH630 cap. E (junio 2025) distingue caminos de tierra, grava y pavimento: CN A–D 72/82/87/89, 76/85/89/91 (con derecho de vía), y pavimento sin márgenes con drenaje 98/98/98/98. No se convierte ni importa ninguno de estos valores a la tabla SNCZI; sirven para evidenciar que el firme/drenaje es determinante.

| Perfil histórico SNCZI (mm; A/B/C/D) | Pendiente inferior al 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 12200 / 12210 | 1/1/1/1 | 1/1/1/1 |
| 12220 | 12/7/5/4 | 12/7/5/4 |
| 11200 / 13300 | 24/14/8/6 | 24/14/8/6 |
| 33300 | 58/25/12/7 | 24/14/8/6 |
| 31200 | 90/47/31/23 | 90/47/31/23 |

Confundir 33300 con 12200 aumenta P₀ en +57/+24/+11/+6 mm en llano y +23/+13/+7/+5 mm en pendiente. Ejemplo aritmético sintético (no cuenca real): 20 % de 12200 con 80 % de 31200 da 72,2/37,8/25/18,6 mm; si se sustituye incorrectamente 12200 por 33300, 83,6/42,6/27,2/19,8 mm en llano y 76,8/40,4/26,4/19,6 mm en pendiente. El objetivo es acotar el efecto de clasificación, no asignar el P₀ real de una pista sin evidencia. No se pudo recuperar el escaneo primario de la tabla histórica para cotejo directo en esta sesión; valores iguales a los perfiles históricos del repositorio. La [modificación 5.2-IC 2018](https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489) se mantiene como referencia separada.

**Implementación y validación.** Revisados módulos nativos y WFS, control auxiliar, diálogos y pruebas. Se exige nota específica en decisiones condicionadas al generar/recalcular; alternativas retiradas permanecen accesibles manualmente si se justifican. No se modifican fracciones, grupos A–D ni tabla de P₀. 155 pruebas de diez módulos superadas (GDAL/QGIS offscreen); avisos de SVG ausente y sockets de la copia de prueba no impidieron ejecución. No hubo validación en campo, descarga HTTP WFS integral, contraste de cuencas ni MITECO. Matriz v3: 46 WFS (16 coincidencias de perfil, 28 provisionales, 2 supervisión obligatoria), 202 alternativas WFS, 62 coberturas nativas, 828 registros nativos detallados (241 generales, 165 abandono, 25 protección, 66 cultivos especiales, 200 forestales, 67 DA24/25/dehesa, 43 instalaciones/estados, 21 redes/caminos, seis firmas sin candidato), 120 fuentes/controles; 95 páginas PDF. Madurez técnica-documental cualitativa ~97 %, no medida de precisión empírica. Siguiente revisión: comprobar firmas sin candidato y atributos nativos de geometrías superpuestas para identificar nuevas oportunidades sin forzar equivalencias.

## 2026-12-20: vegetación sobre agua y cauces estacionales

Base de esta revisión: main c475153fd09bad11e5b5c0f1f524074dd7346649 (v1.0.254). Se mantiene la tabla histórica SNCZI y los cuatro grupos A–D.

| Firma | Decisión | Evidencia necesaria |
|---|---|---|
| Nativo 46 (sobre agua) con 300, 301, 302, 310, 312, 313, 316 o 320 | Equivalencia vegetal condicionada; 51110 sólo como analogía hidrológica si se acredita que toda la superficie de la firma es cauce. Sin propuesta automática ni 51120. | Distinguir la proyección vertical del dosel, la superficie del cauce y la ribera terrestre. Si la firma contiene ambos, corregir geometría o fracciones antes de asignar un perfil único. |
| 46 junto a 47 (quemado), combinación compatible | 33400 condicionado si se acredita suelo quemado; 51110 condicionado si se acredita cauce. | Confirmar superficie y estado contemporáneos. |
| 46 en cubiertas incompatibles o con atributos desconocidos | Sin propuesta; supervisión y corrección de datos. | Catálogo nativo y observación válida de la firma. |
| Nativo 511+52 o 511+53 | 51110, P₀ histórico cero, requiere justificación de cauce estacional/efímero. | La intermitencia no equivale a pérdida de transmisión nula; el perfil tabulado no calibra esa pérdida. |
| Nativo 511+51 | Perfil de cauce permanente sin cambios. | Mantener alcance de la categoría. |
| WFS 511 | 51110/51120 coinciden en perfil; WFS no declara permanencia ni atributo nativo 46. | No inferir el atributo ni fracciones ocultas. |
| Nativo 999 con uso 6320 | Sin propuesta. | El uso hídrico no prueba la cubierta física. |

**Fuentes.** [IGN, manual de fotointerpretación SIOSE AR v3.9, pp. 18–23](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9): atributo 46 para vegetación natural situada sobre parte o totalidad de un curso de agua; ejemplos 312+41+46 y 320+46; distingue 51 permanente, 52 estacional, 53 efímero. [Copernicus CLC 311](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-311.html) incluye bosques de galería; [CLC 511](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-511.html) incluye cursos naturales/artificiales y reglas cartográficas para bancos de sedimento, no una indicación de fracción impermeable. La guía CODIIGE de cobertura terrestre distingue cursos continuos, estacionales y esporádicos. IGR-Hidrografía y PNOA sólo pueden auxiliar cuando fecha, geometría, cobertura y atributo correspondan: una línea de red no determina área de lecho; una visualización rasterizada de la red no es evidencia independiente de fracciones de agua. Demarchi et al. (2016), [DOI 10.3390/rs8020097](https://doi.org/10.3390/rs8020097), muestran utilidad de LiDAR e imágenes de muy alta resolución para separar unidades de espacio fluvial, no validación de P₀. Segura-Beltrán y Sanchis-Ibor (2013), [DOI 10.1016/j.geomorph.2013.06.021](https://doi.org/10.1016/j.geomorph.2013.06.021), documentan variabilidad temporal de la geometría del cauce; Martín-Vide et al. (1999), [DOI 10.1016/S0022-1694(99)00134-1](https://doi.org/10.1016/S0022-1694(99)00134-1), evidencian pérdidas de transmisión en cauces efímeros. No se transfieren parámetros de esos estudios a la tabla SNCZI.

| Perfil SNCZI (mm, A/B/C/D) | Pendiente inferior al 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 31150 | 76/34/22/16 | 76/34/22/16 |
| 32100 | 80/35/17/10 | 53/23/14/9 |
| 31100 | 90/47/31/23 | 90/47/31/23 |
| 51110 / 51120 | 0/0/0/0 | 0/0/0/0 |

Ejemplo sintético: 20 % de 31150 y 80 % de 32100 resulta 79,2/34,8/18/11,2 mm en llano y 57,6/25,2/15,6/10,4 mm en pendiente; si se acredita que ese 20 % corresponde íntegramente a cauce 51110, resulta 64/28/13,6/8 y 42,4/18,4/11,2/7,2 mm. Diferencia 15,2/6,8/4,4/3,2 mm; no es una cuenca real. Los perfiles se verifican contra la tabla histórica del repositorio; no se pudo abrir el documento histórico primario directamente. La [norma 5.2-IC consolidada](https://www.boe.es/buscar/act.php?id=BOE-A-2016-2405) coincide para 31150, 32100, 51110 y 51120 consultados; ello no acredita identidad de todas las filas ni autoriza sustituir la tabla histórica.

**Implementación y pruebas.** Se revisaron cinco módulos y tres archivos de pruebas. Los dos diálogos exigen nota específica en decisiones condicionadas, incluso al recuperar selecciones antiguas; no se crean cubiertas, fracciones ni grupos adicionales. La nota acredita que se consignó una justificación, no su veracidad. 158 pruebas de diez módulos superadas con el widget de main v1.0.254, QGIS/GDAL offscreen (avisos de sockets no impidieron ejecutar). No hubo descarga HTTP WFS integral, campo, contraste de cuencas o MITECO.

**Matriz v3 actualizada.** 46 clases WFS (16 coincidencias de perfil, 28 provisionales, 2 supervisión obligatoria), 202 alternativas, 62 coberturas nativas; 931 registros detallados (241 generales, 165 abandono, 25 protección, 66 cultivos especiales, 200 forestales, 67 DA24/25/dehesa, 43 instalaciones/estados, 21 redes/caminos, 103 relativos a vegetación/cauces; 11 firmas sin propuesta en total), 132 fuentes/controles; 105 páginas PDF. Madurez cualitativa técnica-documental ~97 %, no precisión empírica. Siguiente revisión: atributo nativo 27, nave frente a instalación agropecuaria/industrial; distinguir morfología constructiva de actividad y superficie impermeable.

## 20/12/2026 — Naves: tipología, actividad, sellado y conectividad

Base: main 34a8ff446139a6534b1c32e5797ebb05cce54263 (v1.0.254), que ya incorporaba una primera exigencia de justificación de 27 en ambos diálogos. Se amplían candidaturas y documentación sin sustituir el avance previo ni modificar la tabla histórica SNCZI.

**Hallazgos documentales.** El [manual IGN AR v3.9 pp. 1–4, 34–35, 41 y 60](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=8) indica 27 como nave entre atributos artificiales; EDF 101 admite construcciones para alojar personas, animales, maquinaria o materiales; 104 identifica pavimento y 111 otras construcciones (depósitos, torres, etc.). No especifica porcentaje impermeable efectivo o red de drenaje de una nave. 1120 incluye viviendas agrícolas, alojamiento animal, almacenamiento y transformación vinculada a la explotación; 2310 elaboración de alimentos/bebidas/etc.; 4200 almacenamiento independiente y logística. La [estructura AR v3.3 pp. 1 y 4](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=7) separa cubiertas de usos de parcela, contiene el porcentaje de edificación LiDAR y distingue las etiquetas BTN Nave y Granja. Estas referencias no equivalen a actividad ni a fracción de escorrentía conectada. [CODIIGE CT Anexo B p.47](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=47) abarca instalaciones primarias agrícolas/ganaderas, incluidas piscifactorías, en 121; 130 incluye actividades de transformación y almacenamiento. [CLC 121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) reúne complejos industriales, comerciales, servicios, instalaciones agroindustriales y superficies no selladas asociadas. No resuelve la fila española de P₀.

**Precaución importante con datos auxiliares.** En la documentación de [Catastro INSPIRE Edificios p.23](https://www.catastro.hacienda.gob.es/webinspire/documentos/Conjuntos%20de%20datos.pdf#page=23), currentUse se obtiene por el uso de mayor superficie de los inmuebles de la parcela, por lo que un valor agricultural/industrial no prueba la actividad de cada nave. footprint es huella sobre rasante; officialArea es superficie bruta de plantas, no superficie sellada horizontal. Una huella georreferenciada contemporánea puede ayudar a identificar geometría, sin medir patios ni conectar drenajes. [HRL IMD 2018, manual p.13](https://land.copernicus.eu/en/technical-library/hrl-imperviousness-2018-user-manual/@@download/file#page=13) estima densidad de sellado a 10 m; para WFS 2017 debe comprobarse estabilidad del objeto entre fechas, cobertura y geometría (IBU binario tampoco mide fracción de edificación). Ni IMD, ni LiDAR, ni Catastro por sí solos permiten decidir granja/industria/conectividad. No se automatiza esa inferencia ni se toma WMS como atributo.

| Firma | Decisión |
|---|---|
| 101+27 sin uso o con 1120/2310/4200, incluso simultáneos | Ofrecer explícitamente 12100-granjas y 12100 industrial/comercial, además de 12110/12120 y otros perfiles ya disponibles. Todas las elecciones son condicionadas y requieren justificar actividad, cubierta, sellado, drenaje y geometría/fecha/fuente. No hay perfil por defecto. |
| 101+26/27 o 101+27/29 | Supervisar cubierta reconocible o transformación actual; no convertir automáticamente abandono en cultivo o terreno desnudo. |
| 101+27/28 | 13300 condicionado a obra activa; 26 y 28 simultáneos, sin propuesta. |
| 104/111/102/121 con 27 | No convertir por el atributo en EDF ni propagar perfiles de nave; preservar candidaturas de la cubierta física con supervisión. |
| 122+27, 210+27, 101+27/47 y 210+27/47 | Sin propuesta por cubierta desconocida o incompatibilidad artificial/cultivo/incendio vegetal; identificar antes de asignar. No forzar 33400. |
| WFS 121 / 130 | Se conservan 12100-granjas provisional y 12110 de perfil coincidente respectivamente. No reconstruyen 27 ni sellado o conexión. La alternativa industrial/comercial para 121 sigue exigiendo justificación. |

**Fundamento hidrológico.** Farreny et al. (2011), [DOI 10.1016/j.watres.2011.03.036](https://doi.org/10.1016/j.watres.2011.03.036), estudiaron cuatro cubiertas en Barcelona: estimaciones de abstracción inicial de 3,8 mm para grava plana y ≤0,8 mm para cubiertas inclinadas; superficies inclinadas lisas presentaron coeficientes >0,9. Estas magnitudes sólo describen tejados experimentales, no P₀ del recinto SNCZI ni pendiente del MDT. [JRC BREF granjas porcino/aviar (2017), cap. 4](https://www.mapa.gob.es/dam/mapa/contenido/ganaderia/temas/ganaderia-y-medio-ambiente/ecogan/listado-registro-ecogan-e-informes/docbrefbatspoultryandpigsippc.pdf#page=716) y [USDA NRCS, Roof Runoff Structure](https://www.nrcs.usda.gov/sites/default/files/2024-07/NRCS%20WI%20Conservation%20Choices%20booklet.pdf#page=26) distinguen captación y destino de aguas de tejado frente a patios y deyecciones. Almacenamiento, drenaje, conexión a cauce e infiltración posterior requieren evidencia adicional; no se convierten en nuevos P₀ por analogía.

| Perfil histórico SNCZI (A/B/C/D en mm) | Pendiente inferior al 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 12100-granjas | 24/14/8/6 | 24/14/8/6 |
| 12100 industria/comercio | 6/4/3/3 | 6/4/3/3 |
| 12110 industria | 12/7/5/4 | 12/7/5/4 |
| 12120 equipamiento | 6/4/3/3 | 6/4/3/3 |
| 13300 obra activa | 24/14/8/6 | 24/14/8/6 |

Coincidencia de cifras de estas filas con [5.2-IC consolidada 2018, tabla 2.3 p.16](https://cdn.mitma.gob.es/portal-web-drupal/carreteras/52ic_fom2982016_err_fom1852017_res180326_consolidado.pdf#page=29); no identidad general de tablas. Se conserva el histórico SNCZI del motor; el PDF primario histórico no se pudo abrir directamente en esta revisión. Diferencia granja menos industrial/comercial: 18/10/5/3 mm en ambas pendientes, y granja menos industrial: 12/7/3/2 mm. Ejemplo aritmético sintético (sin datos de una cuenca real): con 20 % de EDF+27 y 80 % de pastizal 32100, perfil granja: 68,8/30,8/15,2/9,2 mm a 2 % y 47,2/21,2/12,8/8,4 mm a 3–4 %; perfil industrial/comercial: 65,2/28,8/14,2/8,6 y 43,6/19,2/11,8/7,8; perfil industrial: 66,4/29,4/14,6/8,8 y 44,8/19,8/12,2/8. Diferencias granja–industrial/comercial = 3,6/2/1/0,6 mm. No se atribuye ese 20 % a una explotación real.

**Implementación.** En EDF+27 se ofrecen explícitamente las dos filas del código duplicado 12100 incluso sin uso de parcela. Se mantienen candidaturas previas, supervisión de 27 en los dos diálogos y control al generar/recalcular. 27 no se transmite a WFS. Se muestran advertencias actualizadas sobre Catastro y HRL; no se introducen nuevos criterios automáticos de fuente auxiliar. La nota de supervisión registra justificación, no verifica que sea verdadera.

**Pruebas/exportación.** 161 pruebas de diez módulos GDAL/QGIS offscreen superadas, incluido control de 27 en ambos diálogos, notas antiguas/vacías, cuatro grupos y pendiente 2/3/4 %, fracciones originales, coincidencia CLC2018 insuficiente. No se ejecutó descarga WFS HTTP integral ni evaluación de campo. Matriz v3: 46 CODIIGE (16 perfiles coincidentes, 28 provisionales, 2 supervisión obligatoria), 202 alternativas WFS, 62 coberturas nativas, 994 registros detallados (63 nuevos de nave y estados, 16 firmas sin propuesta en total), 144 referencias/controles, PDF 112 páginas. Se verificaron las seis hojas del Excel celda a celda frente a datos generados y ausencia de errores de fórmula. Madurez cualitativa técnica-documental 97 %, no precisión empírica. Siguiente revisión: distinguir cubiertas no edificatorias de captación/almacenamiento energético (paneles solares y otras construcciones) en 111/171 sin inferir sellado total, atendiendo revisiones previas.

## 20/12/2026 — Otras construcciones, fotovoltaica e instalaciones energéticas

Base: main 23f52bcf5785d1dbb2eb3edf468a33ed6f63de91 (v1.0.254). Se mantiene el histórico SNCZI y A–D. Esta revisión distingue actividad energética, cubierta física y escorrentía efectiva; no adjudica un P₀ específico universal a los parques solares.

**Evidencia cartográfica.** [IGN, manual de fotointerpretación AR v3.9, pp. 4 y 43–44](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=51) y [tablas AR de usos/cubiertas](https://www.siose.es/documents/d/guest/tablas_coberturas_usos_atributos#page=7): OCT 111 incluye estructuras diversas (paneles, molinos, pozos, torres, presas); 2400–2444 identifica tipo de actividad energética de parcela, 2441 eólica, 2442 solar, 2443 hidroeléctrica excluyendo lámina de agua y 2444 otras renovables. No proporciona, por el mero código, porcentaje de sellado ni conectividad al drenaje. [CODIIGE CT Anexo B p.48](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=48): WFS 171 engloba instalaciones y superficies asociadas a generación y suministro de energía, agua y fluidos. [CLC 121, nomenclatura oficial Copernicus](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) incluye instalaciones industriales y energéticas, incluidas renovables, y zonas no selladas asociadas. Es una unidad funcional, no prueba de una fila española concreta de P₀. [HRL Imperviousness, ficha técnica Copernicus](https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness/?tab=technical_summary) incluye grandes parques solares abiertos en su definición cartográfica de densidad de impermeabilidad; por ello ese indicador no demuestra que el suelo bajo los módulos esté físicamente sellado. No aplicar HRL 2018 directamente a WFS 2017 sin verificar fechas, límites, cambios y atributo. No reconstruir porcentajes a partir del WMS.

| Firma | Decisión |
|---|---|
| 111 sin uso definido | 12100/12120 condicionados; identificar estructura y suelo, sin propuesta automática. |
| 111 o 101 con uso energético 2400–2444 | 12100 industrial/comercial, 12110 industrial y 12120 equipamiento son analogías condicionadas; se mantienen las alternativas previas compatibles de 101. |
| 104 o 121 con uso energético | Supervisar cubierta existente sin convertirla en OCT ni heredar el perfil energético. |
| 300/320 o agua 514 como componentes separados | Conservar las candidaturas de la cubierta propia y la fracción original; el uso energético no las convierte en superficie artificial. |
| 111+28, obra activa | 13300 condicionado a evidencia de obra activa. |
| 111+26/29 | Supervisar estado y cubierta efectiva; abandono no demuestra suelo desnudo. |
| 111+47, 111+26/28 o 999 con uso energético | Sin propuesta; resolver discordancia o identificar cubierta. No asignar incendio vegetal a una estructura por defecto. |
| WFS 171 | 12120 provisional; cualquier alternativa 12100 industrial/comercial o 12110 exige justificación específica, incluso si comparte P₀ con el inicial. Ni CLC121 ni HRL IMD prueban el perfil. |

**Fundamento hidrológico.** Cook y McCuen (2013), [DOI 10.1061/(ASCE)HE.1943-5584.0000530](https://doi.org/10.1061/(ASCE)HE.1943-5584.0000530), estudian mediante modelización la redistribución de precipitación por paneles y la importancia de la vegetación frente al suelo desnudo/grava. Yavari Bajehbaj et al. (2024), [DOI 10.1016/j.jhydrol.2024.131474](https://doi.org/10.1016/j.jhydrol.2024.131474), documentan heterogeneidad de humedad en dos parques de Pensilvania: mayor humedad en línea de goteo y menor bajo los paneles; los espacios entre filas favorecen infiltración. En España, la [DIA BOE-A-2023-2588](https://www.boe.es/buscar/doc.php?id=BOE-A-2023-2588) exige restauración de suelo compactado, cubierta herbácea bajo módulos y entre filas y seguimiento de drenaje/escorrentía. Esta evidencia diferencia proyección de panel y sellado del suelo; no proporciona un P₀ SNCZI transferible ni condiciones de un recinto de 2017. Para elegir una analogía: comprobar actividad, geometría, fecha, pavimento, suelo bajo panel, vegetación, compactación y drenaje; si sólo existe la proyección de panel, no calcular por duplicado el área de suelo bajo ella ni inventar nueva fracción.

| Perfil histórico SNCZI (A/B/C/D en mm) | Pendiente inferior al 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 12100 industrial/comercial | 6/4/3/3 | 6/4/3/3 |
| 12110 industria | 12/7/5/4 | 12/7/5/4 |
| 12120 equipamiento | 6/4/3/3 | 6/4/3/3 |
| 12100 granjas (fila distinta, no analogía por uso energético) | 24/14/8/6 | 24/14/8/6 |
| 32100 pastizal natural | 80/35/17/10 | 53/23/14/9 |

Se ha recuperado la [guía histórica SNCZI, anejo II tabla 2, p.290](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274): coinciden las tres filas funcionales energéticas con el motor y con [5.2-IC consolidada 2018, tabla 2.3](https://cdn.mitma.gob.es/portal-web-drupal/carreteras/52ic_fom2982016_err_fom1852017_res180326_consolidado.pdf#page=29). El 12100 de granjas es otra fila, no se confunde por compartir código. No implica identidad general de tablas: se conservan diferencias de invernaderos 21220 y viveros ya documentadas. En la transcripción indexada de ciertas filas aparecen <3 y >3; se mantiene la convención del motor de ≥3 para el tramo superior, pendiente la inspección facsimilar de esos signos. No se modifica la tabla.

Ejemplo aritmético sintético (no datos de cuenca): si se declaran como componentes originales 20 % de OCT y 80 % de pastizal natural 32100, con 12120/12100 industrial-comercial se obtienen 65,2/28,8/14,2/8,6 mm a 2 % y 43,6/19,2/11,8/7,8 mm a 3–4 %. Con 12110 resultan 66,4/29,4/14,6/8,8 y 44,8/19,8/12,2/8,0 mm: diferencia +1,2/+0,6/+0,4/+0,2 mm. Es el promedio lineal de perfiles originales, no prescripción de porcentaje de panel ni calibración hidrológica.

**Implementación y pruebas.** Cinco módulos y tres archivos de pruebas revisados. Se requiere nota específica en ambos diálogos al aplicar/regenerar una equivalencia nativa energética condicionada, también con decisiones antiguas sin nota; WFS 171 exige nota para toda alternativa al inicial. Las fuentes auxiliares no activan por sí solas el cambio. La nota registra el fundamento declarado, no comprueba su veracidad. No se cambian geometrías, fracciones, pendiente, grupos o tabla. 164 pruebas en diez módulos QGIS/GDAL offscreen superadas. Se mantienen los avisos no bloqueantes de recursos SVG y sockets del entorno de pruebas. No se efectuó descarga HTTP WFS integral, campo, contraste de cuencas o MITECO; no se abre Clark/ModClark ni delineado.

**Exportaciones v3.** 46 clases WFS (16 coincidencias de perfil, 28 provisionales, 2 supervisión obligatoria), 202 alternativas WFS, 62 coberturas nativas, 1057 registros detallados (63 nuevos, 19 firmas sin propuesta acumuladas), 155 referencias/controles, PDF 120 páginas. Se verificaron los valores de las seis hojas del Excel contra los datos generados y la maquetación de las nuevas páginas del PDF. Madurez cualitativa técnica-documental ~97 %, no medida de precisión empírica. Siguiente revisión: contrastar balsas/estanques nativos 105/106 y las clases hídrico-artificiales correspondientes con instalaciones de almacenamiento o tratamiento, distinguiendo agua libre, vaso seco, cubiertas y fecha de observación; comprobar primero lo ya resuelto sobre estas firmas.

## 20/12/2026 — Balsas, estanques, depósitos de residuos y tratamiento

Base: main 3a7ae9fea554f88ff23541f077db4e66de547fb9 (v1.0.254). Se revisan las firmas BET 106 y ZEV 133, el conflicto 47 en cubiertas artificiales de vaso/vertido y WFS 172/514. Es una ampliación de las revisiones anteriores de piscinas 105, cauces y composición de recintos; no una reapertura de los perfiles de agua ya cotejados ni un cambio de grupos hidrológicos.

**Nomenclaturas.** [IGN, manual AR v3.9 p.4](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=11) identifica BET 106 como construcción de balsa o estanque, no demuestra lámina libre actual. [P.7](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=14) incluye en ZEV 133 depósitos, escombreras y balsas de residuos. [Estructura AR, usos 4321/4322/4331/4332/4340](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Estructura_base_datos_SIOSE_AR.pdf#page=26) distingue actividad de parcela; 4321 corresponde a depuración/potabilización. No identifica por sí solo el líquido, la cubierta ni el componente físico. La nomenclatura oficial de [CLC 512](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-512.html) admite masas temporalmente secas si están ocupadas por agua la mayor parte del año y excluye depósitos de vertido líquido; [CLC 132](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-132.html) abarca residuos sólidos/líquidos, pero no balsas de decantación o lagunaje de tratamiento biológico ni vertederos restaurados; [CLC 121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) engloba recintos funcionales industriales/servicios (incluido tratamiento). Son correspondencias de familia, no prescripción de un P₀ independiente ni prueba de fecha, cubierta o capacidad.

| Firma | Decisión |
|---|---|
| 106 sin atributos, con 51/52/53 o uso 1410 | 51210/51220 son analogías condicionadas de lámina libre; requerir nota, incluso si coinciden numéricamente. Los atributos de permanencia, si se declaran, tampoco identifican la superficie inundada en la fecha efectiva. No inferir agua por acuicultura. |
| 106+4321 | Añadir 12120 como alternativa condicionada de vaso de tratamiento acreditado; no basta el uso de parcela. Se mantienen candidaturas hídricas si realmente hay lámina libre de agua no correspondiente a vertido. |
| 106+4321 y estado 26/29; 106 con 4331/4332 | No transmitir automáticamente perfil de depuración ni residuo a una construcción. Supervisar cubierta, actividad, estado y fecha; si corresponde a depósito de residuos, corregir la firma física. |
| 106+28 o 133+28 | 13300 condicionado a obra activa comprobada; 26 y 28 simultáneos, sin propuesta. |
| 105/106/133 +47 | Discordancia de incendio vegetal con piscina, vaso construido o vertido; sin propuesta. Identificar realmente la cubierta quemada. |
| 133 sin atributos ni usos dudosos | 13200, correspondencia de cubierta/función. Con atributos, o usos 4321/4322/4331/4332/4340, supervisar la correspondencia; no sustituir por agua aun cuando el residuo sea líquido. |
| WFS 172 | 13200 provisional; 12120 y cualquier alternativa al inicial requiere evidencia antes de aplicar o regenerar. CLC 512 es contexto, no candidatura. |
| WFS 514 | Conservar coincidencia de perfil histórico 0 mm para candidatos de agua. No garantiza llenado, capacidad libre o desagüe; distinguir vaso, recinto, taludes y cubierta. |
| 111/104/999 en parcelas 4321 | Mantener candidaturas propias de cubierta; desconocido sin propuesta. No transmitir perfil de lámina de agua a depósitos, estructuras o pavimento. |

**Evidencia auxiliar y base hidrológica.** [IGME-CSIC, inventario de balsas de lodos](https://mapas.igme.es/servicios/es/servicio/IGME_InventarioBalsas/) es información histórica de 2002; solo indicio georreferenciado cuando se comprueba vigencia, perímetro, atributo y relación con la firma 2017. La ausencia de coincidencia no demuestra agua libre ni ausencia de residuos. Pekel et al. (2016), [DOI 10.1038/nature20584](https://doi.org/10.1038/nature20584), y [JRC GSW Monthly History v1.4](https://developers.google.com/earth-engine/datasets/catalog/JRC_GSW1_4_MonthlyHistory), 30 m, 1984–2021, permiten examinar meses de 2017 cuando haya observación válida: no agua y sin dato son estados distintos, una celda mixta no permite certificar fracciones a 25 m ni reproyectar a mayor detalle real. Tampoco detecta composición química, actividad, desagüe o capacidad. En España, [Remote Sensing 16, 3257 (2024)](https://doi.org/10.3390/rs16173257) obtiene relaciones volumen–área–cota específicas de charcas ganaderas a partir de levantamientos del vaso y fotogrametría; el área superficial por sí sola no determina almacenamiento. Janke et al. (2022), [DOI 10.1016/j.scitotenv.2022.153722](https://doi.org/10.1016/j.scitotenv.2022.153722), muestran relevancia del almacenamiento previo en la retención de episodios. No transferir parámetros de esos estudios al P₀ tabulado. La capacidad libre, la altura de vertido y el sistema de desagüe son cuestiones distintas del umbral cartográfico. No se convierte WMS en atributo ni se automatizan fuentes auxiliares nuevas.

| Perfil histórico SNCZI en mm (A/B/C/D) | Pendiente inferior al 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 51210/51220 | 0/0/0/0 | 0/0/0/0 |
| 12120 | 6/4/3/3 | 6/4/3/3 |
| 13200 | 20/11/8/6 | 20/11/8/6 |
| 13300 | 24/14/8/6 | 24/14/8/6 |

Perfiles comprobados en el motor y coincidentes con [tabla 2.3 5.2-IC consolidada, p.16](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384#page=29) y [p.23](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384#page=36). No se recuperó directamente la imagen de la tabla primaria histórica en esta ejecución; se conserva el histórico SNCZI, incluyendo la normalización de la errata de 51120/51220 documentada anteriormente y las diferencias para invernaderos/viveros. Ejemplo aritmético sintético (no datos de cuenca): si las fracciones originales son 25 % BET y 75 % ZEV, BET como agua confirmada resulta 15/8,25/6/4,5 mm; como planta de tratamiento acreditada, 16,5/9,25/6,75/5,25 mm; diferencia 1,5/1/0,75/0,75 mm. El perfil puro de vertido menos tratamiento difiere en 14/7/5/3 mm. El uso del cero erróneo para todo el depósito perdería 20/11/8/6 mm. No se inventan fracciones o se modela retención con estos números.

**Implementación, registro y pruebas.** Cinco módulos operativos/de matriz y tres archivos de pruebas. Los dos diálogos exigen nota específica en decisiones condicionadas 106/133 y alternativa WFS 172, al aplicar y regenerar, también tras recuperar decisiones antiguas sin evidencia; cada opción conserva su propia nota. No se transmite una nota de solape CLC auxiliar como prueba de actividad o agua. La nota acredita consignación de justificación, no su veracidad. No se cambian geometrías, fracciones, grupo ni tabla. 167 pruebas de diez módulos QGIS/GDAL offscreen superadas. La primera ejecución amplia falló solo por recursos SVG no materializados del repositorio; restauradas las copias idénticas a main, la repetición de las 167 pruebas pasó. Avisos de socket del entorno no bloqueantes. No se efectuó petición HTTP WFS integral, campo, comparación de cuencas o MITECO; no se abre Clark/ModClark ni delineado.

**Exportaciones v3.** 46 clases WFS (16 coincidencias de perfil, 28 provisionales, 2 supervisión obligatoria), 202 alternativas WFS, 62 coberturas nativas, 1102 registros detallados (45 nuevos de vasos/vertidos, 26 firmas sin propuesta en total), 167 fuentes/controles, PDF 126 páginas (suplemento 4.11 de seis páginas que prevalece para estas firmas; se preservan las páginas anteriores y se actualiza portada). Las seis hojas del Excel se verificaron celda a celda frente a los datos generados; no se detectaron errores de fórmula. Se revisó visualmente la portada y las seis páginas nuevas y las zonas modificadas en Excel. Madurez cualitativa técnica-documental ~97 %, no medida de precisión empírica. Siguiente revisión: examinar primero el historial de 132 extracción minera y CODIIGE 123, centrarse en casos de transformación primaria, extracción activa/restauración y superficie física efectiva aún no cubiertos, sin duplicar decisiones ya tomadas.

## 20/12/2026 — Extracción minera, acopio útil, estériles y restauración

Base: main 21e203d5239354546a3d2d4b20953d83ab6740a2 (v1.0.254). Se mantiene la revisión previa de WFS 123 (13100 provisional, 13200 condicionada) y se amplía a la cubierta nativa física, usos mineros, estados de abandono/ruina/incendio incompatibles y evidencia exigida para toda elección WFS distinta de la inicial.

**Nomenclaturas y evidencia.** [IGN, manual AR v3.9 pp. 6–7](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=13) identifica 132 ZEX como extracción y [133 ZEV](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=14) incluye almacenamiento y vertidos de materiales. [Estructura AR, clasificación de usos p.23 del PDF](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=23) separa 1300–1330 actividad extractiva de 2160 metalurgia y 2170 fabricación no metálica. [CODIIGE CT Anexo B p.47](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=47) abarca en 123 extracción, operaciones preparatorias, residuos e instalaciones asociadas; no identifica los componentes ni su estado. [CLC 131](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-131.html) incluye preparación primaria y almacenamiento asociado del material útil extraído; no los estériles depositados, que corresponden a [CLC 132](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-132.html). Excluye explotaciones abandonadas/reclamadas donde otra cubierta sea efectiva, como una cantera inundada en desuso. El [manual de cambios CLC](https://land.copernicus.eu/en/technical-library/manual-of-corine-land-cover-changes/@@download/file#page=21) distingue transiciones por restauración según cobertura conseguida, por ejemplo 231, 324, 333 o 512. La escala y unidad mínima CLC no son umbrales de exclusión de componentes originales de SIOSE AR a 25 m. Ni el [Catastro minero MITECO](https://www.miteco.gob.es/es/energia/mineria-explosivos/catastro.html), que registra derechos, ni un proyecto de restauración conforme al [RD 975/2009](https://www.boe.es/buscar/act.php?id=BOE-A-2009-9841) prueban que toda su superficie esté explotada o restaurada en 2017. Comprobar fecha, límites, evidencia de cubierta y estado efectivo (ortofoto contemporánea, documentación de ejecución y atributo pertinente); no se automatiza ninguna inferencia de un derecho, del plan o de WMS.

| Firma | Decisión |
|---|---|
| 132 sin atributo/uso discordante | 13100 directo para superficie extractiva identificada. Con uso 1300–1330, 2160/2170 o atributos, condicionado a justificación de la cubierta y el estado. |
| 132+26 o 29 | Sin propuesta: identificar cubierta efectiva y adoptar manualmente el perfil pertinente con evidencia; el abandono por sí solo no prueba terreno desnudo, prado o agua. |
| 132+28 | 13300 condicionado a obra activa comprobada. 26/28 o 47 discordantes: sin propuesta. |
| 133+1300–1330 | 13200/13100 condicionados cuando no consta abandono, ruina ni uso de tratamiento/vertido incompatible. 13100 solo material útil extraído y almacenado en el recinto funcional; 13200 residuo/estéril. No inferir el carácter útil del material. Con 4321/4322/4331/4332/4340 no ofrecer automáticamente el acopio útil. |
| 101/104/111 con uso minero | 13100 como candidatura condicionada de componente de preparación primaria vinculado. Mantener candidatos de cubierta y actividad industrial independiente; no proponer 13100 en abandono/ruina. No transmitir el perfil a prado, agua, SNE ni cubierta desconocida. |
| WFS 123 | 13100 provisional, 13200 condicionada a residuo; cualquier otra elección manual exige justificación específica, incluso al recuperar/regenerar una regla antigua. No añadir restauración como candidato automático. |

**Fundamento hidrológico.** Zapico et al. (2018), [DOI 10.1016/j.ecoleng.2017.11.011](https://doi.org/10.1016/j.ecoleng.2017.11.011), examinaron la restauración geomorfológica en El Machorro (Alto Tajo) durante 2012–2017, evidenciando la importancia del relieve reconstruido y su estabilidad a lo largo del tiempo. [Soil water balance dynamics on reclaimed mine land in the southwestern United States (2017)](https://doi.org/10.1016/j.jaridenv.2016.10.003) documentó reducción de la conductividad saturada superficial al aumentar densidad aparente y necesidad de representar la estratificación del suelo. Clark y Zipper (2016), [DOI 10.1016/j.catena.2016.01.004](https://doi.org/10.1016/j.catena.2016.01.004), observaron mayor infiltración superficial en la zona reforestada que en la revegetada con herbáceas de su mina experimental. Son fundamentos de la diferenciación entre cubierta, suelo reconstruido, compactación y estado de recuperación, no una calibración de P₀ SNCZI ni criterio universal para cambiar grupo hidrológico. No se contrasta ninguna cuenca de HidroCAUMAX.

| Perfil histórico SNCZI en mm (A/B/C/D) | Pendiente inferior al 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 13100 extracción | 16/9/6/5 | 16/9/6/5 |
| 13200 residuos y escombreras | 20/11/8/6 | 20/11/8/6 |
| 12110 industria | 12/7/5/4 | 12/7/5/4 |
| 13300 construcción | 24/14/8/6 | 24/14/8/6 |
| 23100 prados y praderas | 120/55/22/14 | 70/33/18/13 |
| 32400 matorral boscoso de transición | 75/34/22/16 | 75/34/22/16 |
| 33300 vegetación escasa | 58/25/12/7 | 24/14/8/6 |
| 51210 lámina libre | 0/0/0/0 | 0/0/0/0 |

Comprobados en el motor y cotejados con [5.2-IC consolidada, tabla 2.3 pp.16, 18, 22–23](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384#page=29). 23100 pastos de tierras abandonadas es otra fila (58/25/12/7 y 24/14/8/6), y 32400 claras no equivale a matorral boscoso de transición. No se recuperó directamente la imagen de la tabla primaria histórica SNCZI en esta ejecución; se mantiene su transcripción en el motor, con las diferencias previamente documentadas (invernaderos/viveros y normalización de 51120/51220). No hay sustitución por la tabla 2018.

Ejemplo aritmético sintético (no datos de cuenca): si 60 % corresponde a extracción activa y 40 % a antigua 132+26, tras reclasificar de manera explícita esa fracción como prado mantenido, P₀ medio = 57,6/27,4/12,4/8,6 mm a 2 % y 37,6/18,6/10,8/8,2 a 3–4 %. Si la cubierta confirmada fuera vegetación escasa, 32,8/15,4/8,4/5,8 y 19,2/11/6,8/5,4 mm. Diferencias A–D = 24,8/12/4/2,8 y 18,4/7,6/4/2,8 mm respectivamente. En la fracción pura, 13200 menos 13100 = 4/2/2/1 mm en ambas pendientes. No se inventan fracciones ni se modela capacidad de almacenamiento.

**Implementación y pruebas.** Cinco módulos operativos/de matriz y tres archivos de pruebas revisados. Los dos diálogos requieren nota específica en cualquier decisión nativa minera condicionada y alternativa WFS 123 (incluida elección externa al catálogo) al aplicar/generar; una aprobación antigua sin nota permanece insuficiente. No se usa un mero solape como evidencia de actividad. La nota registra el fundamento declarado, no comprueba su veracidad. No se modifican la tabla histórica, las fracciones, geometrías, pendientes ni A–D. 170 pruebas de diez módulos QGIS/GDAL offscreen superadas. Se mantienen avisos no bloqueantes deprecación y sockets del entorno. Sin petición HTTP WFS integral, campo, comparación de cuencas o MITECO; no se abre Clark/ModClark ni delineado.

**Exportaciones v3.** 46 clases WFS (16 coincidencias de perfil, 28 provisionales, 2 supervisión obligatoria), 202 alternativas WFS, 62 coberturas nativas, 1165 registros detallados (63 nuevos, 6 sin propuesta nuevos y 32 acumulados), 180 fuentes/controles, PDF 134 páginas (ocho nuevas en suplemento 4.12 que prevalece para estas firmas; anteriores preservadas salvo portada). Se verificaron los valores de las seis hojas del Excel y ausencia de errores de fórmula, así como la maquetación de las zonas modificadas y páginas nuevas. Madurez cualitativa técnica-documental ~97 %, no medida de precisión empírica. Siguiente revisión: partir de la ya realizada de CODIIGE 411/413/414 y examinar específicamente las firmas nativas de humedal/turbera (400/412) con permanencia, alteración, uso de parcela y discordancias de cubierta; distinguir humedal mineral, suelo orgánico y vegetación en inundación episódica, sin imponer estado de saturación.

## 20/12/2026 — HUM/HTU nativos: humedales, turba, inundación y alteración

Base: main 9aadae3bf91eef003cf7cb4b63afc2837cadda31 (v1.0.254). Se amplía la revisión de 18/12 para WFS 411/413/414: ahora los controles de cubierta nativa 400/412 y toda alternativa WFS 411/412, incluidas las externas a catálogo. Se conserva la clase WFS 412 como perfil único; no es certificación de condiciones hidrológicas reales.

**Definiciones y decisiones.** [IGN, manual de fotointerpretación AR v3.9 p.28](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=35) distingue 400 HUM (humedal de agua dulce o salobre, vegetación herbácea o arbustiva/semileñosa característica), 412 HTU (acumulación de turba) y 421 marisma, 423 salina. Los [atributos 51–53 de agua](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=37) no describen el régimen de toda zona húmeda ni su nivel freático. [Estructura AR](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=22) separa atributos de cubierta y usos; 6310 áreas naturales terrestres y 6320 áreas de agua ([tabla de usos](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Estructura_base_datos_SIOSE_AR.pdf#page=26)) no prueban sustrato, fracción ni drenaje. [CODIIGE CT Anexo B p.49](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=49) diferencia humedal y turbera. [CLC 411](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-411.html) incluye ciertos humedales herbáceos, fens y turberas drenadas; excluye los prados húmedos gestionados y bosques. [CLC 412](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-412.html) incluye turberas naturales, extracción de turba activa y abandono sin desarrollo de sucesión vegetal. Si aparece sucesión significativa o bosque, se identifica la cubierta efectiva y no se conserva 412 automáticamente. Los criterios de espesor de turba y cubierta arbórea de CLC se refieren a su nomenclatura, no a parámetros universales de infiltración; no trasladar a fracciones individuales el mínimo cartográfico CLC.

| Firma | Decisión |
|---|---|
| 400 HUM | 41100, 41200 o 32400-empantanadas, condicionadas a evidencia de estructura y sustrato. Se retiran 42100, 42200, 42300 de las propuestas generales: no deducir conexión mareal, actividad salinera o superficie intermareal. 32400-empantanadas requiere estructura leñosa e inundación acreditadas, no un simple solape 324. |
| 412 HTU sin contexto discordante | 41200 directa de nomenclatura (perfil tabular). Con uso de parcela queda condicionada, incluso si es natural, extractivo o agrícola; no convertir automáticamente en 41100, 13100 o 23100. |
| 400/412 con 51/52/53, 46, 47, producto declarado u otro atributo discordante | Sin propuesta; identificar cubierta actual con nota. No deducir quemado 33400 de una firma atípica (la turba sí puede arder), ni asignar P₀ cero por humedad. |
| WFS 411 | 41100 provisional; 32400-empantanadas u otra alternativa manual solo con justificación de sustrato/estructura, estado, geometría, fecha y fuente. |
| WFS 412 | 41200, perfil único catalogado, no almacenamiento disponible. Toda alternativa manual requiere justificación. No elevar el solape CLC auxiliar a evidencia de alteración o turba. |

**Evidencia auxiliar y fundamento hidrológico.** El [HRL Water and Wetness 2018](https://land.copernicus.eu/en/technical-library/hrl-water-wetness-2018-user-manual/@@download/file#page=13), síntesis 2012–2018 de 10 m, aporta indicios de agua/humedad temporal/permanente, no espesor de turba, vegetación, uso, drenaje o estado exacto en 2017; hace falta comprobar observaciones válidas y geometría. El [IEZH](https://www.miteco.gob.es/es/biodiversidad/servicios/banco-datos-naturaleza/informacion-disponible/inventario_esp_zonas_humedas.html) delimita sitios inventariados a 1:50.000: su edición posterior requiere comprobar vigencia y no acredita composición interna ni ausencia de otros humedales. No se usa el ráster P₀ MITECO. Chico et al. (2019), [DOI 10.19189/MaP.2018.AJB.378](https://doi.org/10.19189/MaP.2018.AJB.378), identificaron cuatro turberas de cobertura no cartografiadas en la Cordillera Cantábrica mediante investigación de campo, incluido espesor de turba. Holden y Burt (2003), [DOI 10.1046/j.1365-2745.2003.00748.x](https://doi.org/10.1046/j.1365-2745.2003.00748.x), documentan predominio de escorrentía por exceso de saturación, con flujos preferentes relevantes; Holden et al. (2011), [DOI 10.1016/j.jhydrol.2011.03.010](https://doi.org/10.1016/j.jhydrol.2011.03.010), estudian distintos niveles freáticos según drenaje/restauración. Constituyen evidencia de que cubierta orgánica no equivale por sí sola a capacidad de almacenamiento para un episodio ni a grupo D. No validan P₀ SNCZI en cuencas reales. No se automatizan fuentes auxiliares nuevas ni se extraen atributos de WMS.

| Perfil histórico SNCZI en mm (A/B/C/D) | Pendiente inferior al 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 41100 (41000 impreso en SNCZI) | 2/2/2/2 | 2/2/2/2 |
| 41200 turberas y prados turbosos | 248/99/25/16 | 248/99/25/16 |
| 32400-empantanadas | 60/24/14/10 | 60/24/14/10 |

Perfiles comprobados en motor y cotejados con [5.2-IC consolidada, tabla 2.3](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384#page=35); se mantiene la transcripción histórica, incluido 41000/41100 y las divergencias ya registradas de 21220, viveros, 51120/51220. No se recuperó la imagen primaria de la tabla SNCZI en esta ejecución ni se sustituye por IC 2018. La diferencia turbera menos humedal es 246/97/23/14 mm, sin efecto de pendiente. Ejemplo estrictamente sintético: 70 % HUM y 30 % HTU → HUM 41100: 75,8/31,1/8,9/6,2 mm; HUM 32400-empantanadas: 116,4/46,5/17,3/11,8 mm; diferencia 40,6/15,4/8,4/5,6 mm a 2/3/4 %. No son fracciones inferidas ni capacidad de almacenamiento. Grupo A–D se conserva según el criterio de suelo seleccionado.

**Código y pruebas.** Cinco módulos operativos/de matriz y tres archivos de pruebas revisados. La nota obligatoria en 400, 412 con atributos/usos, y alternativas WFS 411/412 es específica de cada elección: no permite reutilizar un mero solape o hipótesis antigua como prueba. El perfil 41200 sigue directo para 412 HTU sin contexto discordante. En ambos diálogos se advierte que hace falta acreditar cubierta y estado; en el generador también se exige justificación. Decisiones guardadas anteriores pueden visualizarse sin que ello acredite su validez. El registro de una nota no comprueba por sí mismo la veracidad científica de su contenido. Se preservan fracciones, geometría, pendiente, tabla y grupos A–D. No se ha contrastado ninguna cuenca real/MITECO, ni se ha probado la descarga HTTP WFS integral, ni se ha abierto Clark/ModClark/delineado.

**Exportaciones v3.** 46 clases WFS (16 coincidencias de perfil, 28 provisionales, 2 supervisión obligatoria), 202 alternativas WFS, 62 cubiertas nativas, 1.229 registros nativos (239 base sin atributos; 66 nuevos y dos alternativas base netas retiradas; 17 nuevos sin propuesta con 49 acumulados), 193 fuentes/controles, PDF 142 páginas (suplemento 4.13, ocho páginas; se señalan las tablas anteriores supersedidas). Se cotejaron celda a celda los datos de las seis hojas del Excel y se revisó la maquetación de las zonas modificadas y suplemento de PDF. Madurez cualitativa técnica-documental ~97 %, no medida de precisión empírica. Siguiente revisión: partir de las ya documentadas de WFS 162/163 y examinar específicamente los componentes nativos de recintos portuarios/aeroportuarios, su relación con uso de parcela, firmes y cubiertas verdes/hídricas, sin propagar un perfil funcional a toda cubierta.

**Resultado de regresión:** 173 pruebas de diez módulos QGIS/GDAL offscreen superadas. Primera ejecución: error de ruta de importación del fixture (faltaba tests en PYTHONPATH) y una aserción sensible a mayúscula de una prueba nueva; corregidos y suite repetida íntegramente (100,6 s). Avisos deprecación, recursos SQLite y sockets del entorno no bloqueantes.

## 20/12/2026 — recintos portuarios y aeroportuarios: uso funcional, firme, abandono y cubierta separada

Base: main 0e52dada7d386bf96fdf1c5ace5deb3af1217acc (v1.0.254). Se amplía la revisión de WFS 161/162/163 efectuada anteriormente, sin repetir la regla de partida: ahora se auditan las firmas nativas con usos de parcela 4130/4140 y la supervisión de alternativas WFS 162/163.

**Nomenclatura y decisiones.** [IGN, SIOSE AR manual de fotointerpretación v3.9 p.59](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=66): 4130 incluye transporte aéreo y servicios; 4140 incluye transporte marítimo/fluvial y servicios, entre ellos faros. No son coberturas ni prueba de un recinto aeroportuario/portuario o pista sellada. [CODIIGE CT Anexo B](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=48) agrupa superficies por funcionalidad. [CLC 123](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-123.html) incluye carga sellada o no, muelles, dársenas y estructuras auxiliares; las superficies industriales independientes y grandes superficies de agua pueden quedar fuera según la generalización cartográfica. [CLC 523](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-523.html) distingue agua marina y la generalización portuaria. No imponer a SIOSE la unidad mínima CLC ni inventar fracciones. [CLC 124](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-124.html) incluye aeropuerto civil/militar con pista sellada y superficies asociadas (incluidas zonas verdes); admite abandono si persisten las estructuras y no se reconoce un uso diferente. Pistas no selladas: actividad deportiva, agrícola o forestal en [CLC 142](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-142.html), militar en CLC 121, con perfiles SNCZI específicos condicionados. No deducir perfil 14220 de cualquier césped, ni 12300 de un faro aislado.

| Firma | Decisión |
|---|---|
| WFS 162 | 12300, único perfil catalogado (coincidencia funcional/tabular, no impermeabilidad universal). Toda alternativa manual requiere justificar cubierta y actividad, geometría/fracción, fecha y fuente. Una aprobación auxiliar antigua no acredita la fracción ni la cubierta. |
| WFS 163 | 12400 provisional; 14200/14220 y 12100 únicamente con evidencia de pista no sellada y actividad, u otra cubierta actual en abandono. Toda alternativa a 12400 exige nota. |
| 101/104/111 + 4130/4140 | 12400/12300 condicionadas y otros perfiles compatibles. 14200/14220/12100 como analogías condicionadas de actividad aeroportuaria no sellada; no confundir edificación o pavimento aislado con recinto. |
| 121 SNE + 4140 | 12300 condicionado para carga/terreno operativo portuario identificado, aun no sellado; no inferir actividad del uso. 121 + 4130 no propone 12400. 122 ZAB sigue sin propuesta. |
| 26/29/28/47 en artificiales | Abandono/ruinas retiran propuesta portuaria 12300; aeropuerto 12400 se mantiene únicamente condicionado a estructura reconocible y ausencia de otro uso. Obra 28 → 13300 condicionado; 47 discordante → sin propuesta vegetal automática. |
| Verde, agua, vía, industria independiente | No se propaga 123/124 por uso de parcela. Se mantienen los candidatos de cubierta y se exige justificación específica en componentes nativos ambiguos del recinto, incluidos prados/pastizales. Si hay agua separada identificada se conserva su perfil, no se infiere su fracción. |

**Evidencia auxiliar y fundamento físico.** [RDL 2/2011 art. 69](https://www.boe.es/eli/es/rdlg/2011/09/05/2#a69): los espacios portuarios comprenden tierra y agua, reserva e interacción puerto-ciudad; un límite DEUP no demuestra cubierta, ni su fecha basta para atribuir un estado a 2017. [ENAIRE AIP España](https://aip.enaire.es/AIP/) documenta datos físicos de pista: usar únicamente edición válida en la fecha objeto del análisis; no demuestra la fracción de superficie del recinto ni el drenaje de accesos. [HRL Imperviousness](https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness/?tab=technical_summary) estima densidad de sellado, 20 m en 2015 y 10 m en 2018; no interpolar ambos como medición 2017 ni inferir conexión hidráulica. [NCDEQ, Stormwater Design Manual E-4 Airports, 2018](https://files.nc.gov/ncdeq/Energy%20Mineral%20and%20Land%20Resources/Stormwater/BMP%20Manual/E-4%20%20Airports%2001-29-2018.pdf#page=2) diferencia el drenaje de pistas de otras áreas impermeables del aeropuerto; no transferir coeficientes o porcentajes de diseño estadounidenses a SNCZI. [Estudio de drenaje de pavimentos en aeropuerto de Málaga](https://trid.trb.org/View/966596) señala la importancia de textura y drenaje hacia los márgenes. Gnecco et al. (2007), [DOI 10.1061/40927(243)33](https://doi.org/10.1061/40927(243)33), estudiaron escorrentía de superficies pavimentadas de terminales portuarias comerciales y turísticas en Liguria; evidencia a escala de superficie, no de todo recinto ni calibración del umbral español. Estas fuentes no se incorporan como capas automáticas, ni se reconstruye una cubierta desde WMS.

| Perfil histórico SNCZI en mm (A/B/C/D) | Pendiente inferior al 3 % | Pendiente igual o superior al 3 % |
|---|---|---|
| 12300 portuario | 1/1/1/1 | 1/1/1/1 |
| 12400 aeroportuario | 24/14/8/6 | 24/14/8/6 |
| 14200 instalaciones deportivas y recreativas | 79/32/18/13 | 79/32/18/13 |
| 14220 resto de instalaciones recreativas | 53/23/14/10 | 53/23/14/10 |
| 12100 zonas industriales/comerciales | 6/4/3/3 | 6/4/3/3 |
| 12110 zonas industriales | 12/7/5/4 | 12/7/5/4 |
| 23100 prados y praderas | 120/55/22/14 | 70/33/18/13 |
| 52300 mares y océanos | 0/0/0/0 | 0/0/0/0 |

Comprobados en el motor y cotejados con [5.2-IC consolidada, tabla 2.3](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384). No se recuperó la imagen primaria de SNCZI en esta ejecución; se mantiene su transcripción y las divergencias previamente registradas (21220, viveros, 41000/41100 y normalización de 51120/51220). No hay sustitución por la tabla IC 2018. Diferencia 12400 − 12100 = 18/10/5/3 mm; 14200 − 12400 = 55/18/10/7 mm, ambas pendientes. Ejemplo estrictamente sintético: 60 % 12400 y 40 % 23100 (prado mantenido **identificado separadamente**, no césped aeroportuario genérico): P₀ = 62,4/30,4/13,6/9,2 mm a 2 %; 42,4/21,6/12/8,8 a 3–4 %. Frente a asignar 12400 a toda la celda, diferencias 38,4/16,4/5,6/3,2 y 18,4/7,6/4/2,8. La prueba respeta fracciones originales, no propone inventar proporciones ni convertir estos perfiles en grupos hidrológicos.

**Implementación y pruebas.** Cinco módulos operativos/de matriz y tres archivos de pruebas revisados. Control de nota por selección en ambos diálogos y generador, preservación de cubierta separada, no recuperación de antiguas hipótesis auxiliares como prueba, y fracciones sintéticas A–D/pendientes 2/3/4 %. Se superaron 176 pruebas de diez módulos QGIS/GDAL offscreen (104,716 s). Avisos no bloqueantes deprecación, recursos SQLite y sockets del entorno. Una nota registra la justificación declarada, no verifica externamente su veracidad. No se toca el motor histórico de P₀, selección de criterio A–D, MDT, fracciones ni geometría. No descarga HTTP WFS integral, contraste real/MITECO, Clark, ModClark o delineado.

**Exportaciones v3.** 46 clases WFS (16 coincidencias de perfil, 28 provisionales, 2 supervisión obligatoria), 202 alternativas WFS, 62 coberturas nativas, 1.329 registros detallados (100 nuevos, cuatro nuevos sin propuesta; 53 acumulados), 206 fuentes/controles, PDF 153 páginas (suplemento 4.14, 11 páginas; conservar antecedentes). Se revisaron las seis hojas del Excel y sus valores, con una única representación de celda vacía (cadena vacía/None) equivalente, sin errores de celdas; se inspeccionaron las zonas modificadas y maquetación del suplemento. Madurez cualitativa técnica-documental ~97 %, no medida de precisión empírica. Siguiente revisión: examinar firmas nativas con usos residenciales/comerciales y tejido urbano (incluido 113 WFS) donde los atributos no indican densidad/sellado ni separan caminos, jardines y espacios abiertos; revisar específicamente el soporte del umbral histórico para urbanización abierta/exenta y no repetir los controles de nave, energía, suelo urbano abierto o transporte.

### 20/12/2026 — 4.15. Tejido residencial, comercio, densidad y sellado (base 1.0.254)

**Problema nuevo.** El Anexo B de [CODIIGE CT, p. 47](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=47) discrimina casco 111, ensanche 112 y discontinuo 113 por morfología y relación con núcleo, no por porcentaje de sellado. [Manual IGN AR 3.9](https://www.siose.es/SIOSEtheme-theme/documentos/pdf/Manual_Fotointerpretacion_SIOSE_AR_v3.9.pdf#page=69) y [catálogo nativo](https://www.siose.es/documents/d/guest/tablas_coberturas_usos_atributos#page=8): 5000 residencial incluye varias formas de vivienda; 3110 comercio/reparación, 3120 inmobiliaria, 3131 alojamiento, 3132 restauración, 3140 otros servicios. 3133 camping no se modifica. EDF 101/PAV 104 no identifican por sí solos tejido o actividad.

**Evidencia.** Las guías europeas [CLC111](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-111.html) y [CLC112](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-112.html) distinguen unidad residencial continua (>80 % sellado real) y discontinua (30–80 %), bajo criterios de generalización cartográfica, no de conectividad del drenaje. Copas pueden ocultar pavimento; no deducir permeabilidad. [CLC121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) reconoce unidad económica con elementos no sellados; [CLC141](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-141.html) no convierte automáticamente cualquier jardín privado en verde público; [CLC142](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-142.html) incluye complejos vacacionales y recreativos, no vivienda permanente genérica. [Urban Atlas 2012/18 PUM v6](https://library.land.copernicus.eu/products/Urban_Atlas_Land_Cover-Land_Use_and_Street_Tree_Layer_2012_and_2018_PUM_v6.html): 11210 denso (50–80 %), 11220 medio (30–50 %), 11230 bajo (10–30 %), 11240 muy bajo (<10 %). **Los números 11210/11220 no equivalen a los perfiles españoles homónimos de estructura urbana abierta/urbanizaciones exentas o ajardinadas.** 11300 UA tampoco es 113 CODIIGE. No trasladar atributos entre nomenclaturas; UA se limita a áreas urbanas funcionales y fechas específicas.

Ferrer Juliá et al., [Propuesta metodológica para la adaptación del número de curva, tabla 1](https://www.hidrojing.com/wp-content/uploads/2014/04/Adaptacion-NC-a-nuevas-fuentes-de-datos.pdf#page=3), vincula 11100/12200 con vías pavimentadas y 11200/11210/11220 con área urbana con cubierta herbácea <50 %: analogía hidrológica propuesta, no medida de sellado ni evidencia de que UA homónimo sea equivalente; tampoco prueba calibración oficial de los perfiles. Ebrahimian et al. (2016), [DOI 10.1016/j.jhydrol.2016.02.023](https://doi.org/10.1016/j.jhydrol.2016.02.023), distinguen impermeabilidad total de efectiva/conectada; no transferir coeficientes a SNCZI. [PNOA anual](https://pnoa.ign.es/pnoa-imagen/ortofotos-pnoa-anuales) requiere fecha de vuelo y cobertura pertinente; HRL IMD 2015/2018 no es observación 2017 y no acredita conexión hidráulica. No aplicar auxiliares automáticamente.

| Firma | Decisión |
|---|---|
| WFS 111/112/113 | 11100/11200/11200 iniciales provisionales; toda alternativa requiere nota, incluso 11210/11220 de idéntico P₀. CLC2018 solo contexto, no acredita subtipos españoles ni cambio de sello. |
| 101/104 + 5000 | 11100/11200/11210/11220 opciones condicionadas, no automáticas. 111 conserva candidatos de cubierta; 121 SNE no recibe 11100; 122 sin propuesta. |
| 101/104/111/121 + usos comerciales | 12100/12120 condicionados a unidad funcional; 3131 con 101/104/111 admite 14200/14220 si alojamiento recreativo exclusivo acreditado. No deducir dominancia residencial/comercial en mezcla. |
| Componentes separados | No propagar candidatos urbanos a jardín, verde, cultivo, vía, agua o suelo abierto. Estado 28 obra conserva 13300 condicionado; 47 discordante artificial sin propuesta vegetal. No inventar fracciones. |

| Perfil histórico SNCZI (mm A/B/C/D) | <3 % | ≥3 % |
|---|---|---|
| 11100/12200 | 1/1/1/1 | 1/1/1/1 |
| 11200/11210/11220 | 24/14/8/6 | 24/14/8/6 |
| 12100/12120 | 6/4/3/3 | 6/4/3/3 |
| 12110 | 12/7/5/4 | 12/7/5/4 |
| 14100/14220 | 53/23/14/10 | 53/23/14/10 |
| 14200 | 79/32/18/13 | 79/32/18/13 |

Cotejados con [5.2-IC consolidada, tabla 2.3](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384#page=29); no se reemplaza transcripción histórica ni se corrigen por analogía sus divergencias (21220, viveros, 41000/41100, 51120/51220). No se recuperó la imagen primaria SNCZI hoy. Diferencia 11200 − 11100: 23/13/7/5 mm. Mezcla sintética de 60 % 12200 (vía pavimentada) y 40 % 14100 (verde urbano público identificado separadamente): 21,8/9,8/6,2/4,6 mm a 2/3/4 %, frente a 11200: −2,2/−4,2/−1,8/−1,4. No representar cualquier jardín privado como 14100.

**Cambios y verificación.** Gate en ambos diálogos y generador, nota por perfil, antigua propuesta auxiliar no acredita decisión, aislamiento de cubiertas y prueba sintética A–D/2/3/4 %. Se corrigió el texto de excepción para mantener la palabra «justificación» esperada por dos pruebas anteriores; las dos pruebas y el nuevo ensayo de generación se volvieron a ejecutar satisfactoriamente. La nota almacena evidencia declarada, no verifica externamente su veracidad. Excel: 46 CODIIGE, 202 alternativas WFS, 62 cubiertas nativas, 1.447 registros detallados (118 nuevos, tres sin propuesta; 56 acumulados), 219 fuentes/controles, seis hojas comprobadas valor por valor y sin celdas de error. PDF 167 páginas (suplemento 4.15, 14 páginas), preserva antecedentes; revisadas zonas modificadas. Madurez cualitativa ~97 %, no medida empírica. Sin petición HTTP WFS integral, contraste real/MITECO, ni fases posteriores. Próximo bloque: WFS 140, uso 3133 camping y dotaciones/deporte; distinguir camping, resort, parque y suelo herbáceo sin confundir jardín privado o parcela recreativa con cubierta acreditada.

**Pruebas:** 179 casos ejecutados: 177 superados de inicio, dos fallos por texto de excepción, corregidos; ambos reensayados con éxito junto al nuevo ensayo sintético (3/3). No se repitió la suite completa tras ese cambio textual.

### 4.16 — 20/12/2026 · WFS 114/140 y ocio, deporte, camping y verde urbano (v1.0.256)

Se distinguen 3133 camping acondicionado, 3351 cementerio, 3421 parque temático, 3422 ocio también comercial, 3431 golf, 3432 deporte, 3441 parque urbano, 3442 ocio natural, 3450 incluso plaza/bulevar. El uso no acredita cubierta, material ni drenaje. [CODIIGE CT Anexo B](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=48), [catálogo nativo](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=25), [manual AR v3.9 pp. 53,60–63](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=60). Las guías [CLC141](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-141.html) y [CLC142](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-142.html) distinguen verde urbano y recinto funcional; acceso público no es requisito universal de 141, ni su ausencia prueba 142. Los 25 ha de CLC no son una regla nativa. [CLC121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) distingue actividad comercial. [IGME](https://info.igme.es/SidPDF/141000/929/141929_0000003.pdf#page=142) y [CHJ](https://www.chj.es/es-es/medioambiente/planificacionhidrologica/Documents/Plan-Hidrologico-cuenca-2009-2015/PHJ09_Anejo07_Presiones_13julio.pdf#page=144) aportan contexto, no calibración. [Andrés-Abellán 2005](https://doi.org/10.1007/s10661-005-9130-4), [James 1979](https://doi.org/10.1093/forestscience/25.2.333), [Simpson y Francis 2021](https://doi.org/10.1016/j.ufug.2021.127232) y [Hudepohl 2016](https://doi.org/10.1061/(ASCE)IR.1943-4774.0000992) justifican cautela por compactación, material y drenaje; no se transfieren parámetros.

WFS 114/140 conservan hipótesis 14100/12120; alternativas requieren nota específica, CLC2018 no acredita elección. 102/112 siempre supervisados; 102 + 3431 ofrece 14210, 3441/3450 no prueban golf; 3422 artificial admite 12120/14220 y 3133/3421/3432 artificial compatible 14220. No propagar uso a agua, vía, cubierta natural o cultivo separado; 122/999 sin propuesta cuando cubierta insuficiente. No se altera la tabla P₀ histórica. Perfiles A/B/C/D a <3 y ≥3 %: 12120=6/4/3/3; 12200=1/1/1/1; 14100/14220=53/23/14/10; 14200/14210=79/32/18/13. Cotejo [5.2-IC consolidada tabla 2.3](https://publicaciones.transportes.gob.es/downloadcustom/sample/1384#page=29); persisten divergencias previas 21220, viveros, 41000/41100, 51120/51220. Ejemplo sintético 60% golf+40% vía: 47,8/19,6/11,2/8,2; con 14220: 32,2/14,2/8,8/6,4 mm. Diferencia 15,6/5,4/2,4/1,8. No validación real.

Matrices v3: 46 CODIIGE, 202 alternativas WFS, 62 cubiertas nativas, 1.656 registros (209 nuevos, 5 sin propuesta nuevos y 61 acumulados), 237 fuentes/controles, PDF 188 páginas. Suite 182: 179 inicialmente correctos, tres regresiones por conflicto 47 en cubiertas sin uso recreativo declarado; corregida la condición y 93 pruebas reejecutadas satisfactoriamente (incluidas las tres). Sin repetir suite completa, HTTP WFS integral, contraste real/MITECO ni fases posteriores. Madurez cualitativa ~97 %, no medida empírica. Siguiente: industria manufacturera WFS 130, catálogo nativo 2000–2500 y segregación de cubiertas.

### 4.17 — 20/12/2026 · WFS 130 y producción manufacturera (v1.0.257)

**Ambigüedad nueva y cambio de criterio.** [CODIIGE CT Anexo B p.47](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf#page=47) define 130 incluyendo elaboración, reparación, almacenamiento y distribución; no identifica exclusivamente manufactura. 12110 pasa de coincidencia tabular entre candidatos (antes solo uno) a hipótesis inicial condicionada. Se añade 12100 general cuando se documenta unidad industrial/comercial; 12120 (servicio), 12300 (astillero portuario), 13300 (obra) u otra cubierta actual solo mediante revisión manual justificada, no equivalencias automáticas. Se excluye 12100-granjas de los candidatos WFS 130. CLC2018/HRL no convierten una hipótesis en decisión, ni la clase WFS recupera 27. Toda alternativa necesita motivo específico. La nota almacena evidencia declarada, sin verificar externamente su autenticidad.

**Nativo.** [Catálogo AR v3.3 pp.20–22](https://www.siose.es/documents/d/guest/estructura_base_datos_siose_ar#page=23) y [manual AR v3.9 pp.37–44](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=44): 19 códigos de uso parcelario (2000, 2110–2190, 2210–2230, 2310–2350, 2500). 2000 es producción secundaria genérica, 2500 residual; energía 2400–2444 permanece en revisión previa. 2170 fabricación mineral no equivale a extracción minera; 2310 elaboración de alimentos no equivale a granja/cultivo; 2220 incluye fabricación de vehículos y astilleros, de ahí 12300 como alternativa condicionada solo con recinto portuario acreditado. 2140 refinado no equivale a terminal del puerto. EDF 101/PAV 104/OCT 111/SNE 121 son componentes, nunca medición de fachada, sello o red de drenaje. [Manual SNE p.5](https://www.siose.es/documents/d/guest/manual_fotointerpretacion_siose_ar_v3-9#page=12): superficie sin asfalto/cemento, puede conservar vegetación natural. 12110/12100 en esas cuatro cubiertas requieren supervisión de unidad efectiva; 121 en abandono/ruinas no recibe nuevas hipótesis industriales por antiguo uso; estructuras conservadas no prueban actividad. 28 obra conserva 13300; 47 discordante artificial con declaración industrial no genera propuesta de vegetación quemada. 122/999 no permiten identificar cubierta. 102,112,106,132,133,143,200,290,310,515 conservan identidad separada; no se inventan fracciones; uso industrial no cambia automáticamente su perfil.

[CLC121](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-121.html) distingue recinto funcional con áreas de materias primas útiles, pavimento, suelo estabilizado o verde asociado; tolera abandono si permanecen estructuras y no se reconoce otra utilización. [CLC123](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-123.html) incluye astilleros y terminales en puerto, no toda industria de fabricación; [CLC133](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-133.html) excluye obra abandonada donde debe identificarse cubierta actual. El criterio 25 ha pertenece a generalización CLC; no es umbral de parcela SIOSE ni autoriza mezclar componentes. IMD 2018 [DOI](https://doi.org/10.2909/3bf542bd-eebd-4d73-b53c-a0243f2ed862) 10 m, referencia 2018, intervalo 2017–2019, no medición 2017 exacta ni conectividad/actividad; Catastro actual no prueba uso de cada nave. Exigir geometría, fecha, fuente y atributo realmente pertinentes, no WMS visual.

**Evidencia hidrológica.** García-Haba et al. (2023), [DOI 10.1016/j.jwpe.2023.103658](https://doi.org/10.1016/j.jwpe.2023.103658), ensayo de pavimento poroso y colmatación con distintas clases de sedimento: el material nominal no fija su infiltración efectiva. Rujner et al. (2022), [DOI 10.2166/wst.2022.381](https://doi.org/10.2166/wst.2022.381), muestran dependencia de conexión de superficies y almacenamiento/humedad en drenaje comercial; no se transfieren cifras a SNCZI ni se calibra una cuenca. El contraste bibliográfico no es contraste hidrológico del motor.

| Perfil histórico SNCZI (mm A/B/C/D) | <3 % | ≥3 % |
|---|---|---|
| 12110 | 12/7/5/4 | 12/7/5/4 |
| 12100 / 12120 | 6/4/3/3 | 6/4/3/3 |
| 12200 / 12300 | 1/1/1/1 | 1/1/1/1 |
| 13100 | 16/9/6/5 | 16/9/6/5 |
| 13200 | 20/11/8/6 | 20/11/8/6 |
| 13300 | 24/14/8/6 | 24/14/8/6 |

Cotejados con [5.2-IC consolidada tabla 2.3 p.16](https://cdn.mitma.gob.es/portal-web-drupal/carreteras/52ic_fom2982016_err_fom1852017_res180326_consolidado.pdf#page=29). No se altera tabla histórica ni se corrigen por analogía sus divergencias (21220, viveros, 41000/41100, 51120/51220); no se ha recuperado la imagen primaria SNCZI hoy. Rango catalogado WFS 130 A/B/C/D=6–12/4–7/3–5/3–4 en ambas bandas; no intervalo estadístico. Mezcla sintética de 70% unidad 12110 y 30% vía 12200: 8,7/5,2/3,8/3,1 mm a 2/3/4 %. Con 12100: 4,5/3,1/2,4/2,4; diferencia 4,2/2,1/1,4/0,7; con astillero 12300 verificado 1/1/1/1. Promedio tabulado espacial, no simulación de pérdidas locales conectadas.

**Pruebas y documentación.** Suite específica 192 pruebas (incluidos cambios contemporáneos de WFS y ambos diálogos), todas superadas; tres nuevas pruebas dirigidas, actualización de expectativas antiguas de 130 y control de rasters sintéticos. Matriz v3: 46 CODIIGE (15 perfiles coincidentes, 29 condicionados, 2 obligatorios), 203 alternativas WFS (1 nueva), 62 cubiertas nativas, 2.073 registros detallados (417 nuevos, 7 nuevos sin propuesta; 68 acumulados), 250 fuentes/controles (+13), PDF 224 páginas (suplemento 4.17 de 36 páginas). Madurez técnica estimada ~97 %, no medida de precisión empírica. Sin petición HTTP WFS integral, sin contraste real/MITECO, sin abrir otras fases. Próxima línea: usos de parcela 4200/4310–4340 de almacenamiento/logística, servicios de agua y gestión ambiental; distinguir depósito útil, tratamiento, red y superficie efectiva, así como actividad de tratamiento versus residuo.
