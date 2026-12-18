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
