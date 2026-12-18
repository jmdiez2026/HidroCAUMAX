# Refinamiento automático de usos SIOSE AR vía web para P₀

HidroCAUMAX **1.0.193** · 18/12/2026

La matriz v3 conserva las 46 clases CODIIGE y 178 candidaturas de la versión 1.0.192. Se ha corregido el enlace de los frutos secos nativos en ambos sentidos. Esta revisión añade una etapa automática de evidencias auxiliares para evitar asignar la misma equivalencia a todos los polígonos de un código general cuando sus características son diferentes. El ráster P₀ utiliza siempre los polígonos y porcentajes originales SIOSE AR WFS, las filas SNCZI y el grupo hidrológico seleccionado. No se alteran las tablas de P₀ ni se usa CLC como raster principal de SIOSE.

## Orden de trabajo y fuentes

| Evidencia | Consulta | Inferencia admisible | Límite |
|---|---|---|---|
| SIOSE AR | [WFS INSPIRE IGN](https://servicios.idee.es/wfs-inspire/ocupacion-suelo) | Código CODIIGE, geometría, fracción | No se presume un atributo omitido. |
| CLC2018 | [Servicio vectorial IGN](https://serviciosgis2.ign.es/servicios/rest/services/SIOSE/CLC_2018/FeatureServer/0) | Familia CLC compatible próxima a la época SIOSE AR 2017 | 1:100.000, tres cifras; no demuestra el subtipo ni el laboreo. |
| FEGA SIGPAC | [Cultivo Declarado OGC API](https://sigpac-hubcloud.es/ogcapi/collections/cultivo_declarado) y [especificación de campos](https://sigpac-hubcloud.es/html/mvt/descServicio.html) | Régimen realmente declarado (`parc_sistexp`: S/R); año de declaración (`exp_ano`) | Campaña disponible, no necesariamente 2017. No se emplea el coeficiente de potencial de riego como riego observado. No se guardan identificadores de agricultores o expedientes. |
| MFE25 | [MITECO, producto oficial](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/biodiversidad/mfe.html); [catálogo de copias regionales Living Atlas](https://services1.arcgis.com/nCKYwcSONQTkPA4K/arcgis/rest/services) | Cobertura arbórea FCCARB y categoría UsoMFE; solo registros de origen MFE25 | Las fechas son regionales y distintas de SIOSE. No se interpreta la FCC como densidad de tallos ni se inventa el subtipo de matorral. Disponibilidad según servicio. |

La fuente CLC2018 se utiliza como indicio de familia, no como una validación independiente de SIOSE (parte de la producción CLC se ha apoyado en SIOSE). Los criterios temáticos de CLC se documentan en las [guías Copernicus](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/). Las filas de P₀ continúan procediendo de la [Guía SNCZI, anejo II, tabla 2](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf).

## Reglas operativas

1. Descargar las cubiertas y porcentajes WFS de la extensión de estudio. Si hay clases con perfiles P₀ distintos, intentar las fuentes auxiliares pertinentes. Acotar extensión, paginación, volumen y tiempo; no aceptar respuestas parciales como válidas. Las fuentes fallidas se registran como no disponibles.
2. **Por polígono homogéneo SIOSE:** para exigir evidencia correspondiente a al menos el 98 % de la superficie consultada, intersectar las geometrías auxiliares. El umbral 98 % es una decisión conservadora de implementación, no norma oficial. Se descartan los solapes auxiliares ambiguos. No se reemplaza una geometría SIOSE por la CLC.
3. Restringir únicamente las alternativas existentes en la matriz. Si las evidencias son incompatibles, mantener hipótesis provisional para revisión, mostrando el conflicto. Si no queda un perfil P₀ único, no simular su determinación exacta.
4. Si el mismo código CODIIGE aparece en polígonos diferentes, se conservan contextos diferenciados. No se impone el régimen de explotación de un recinto a toda la cuenca. Si el código WFS corresponde a un mosaico cuyos componentes carecen de geometrías individuales, mantener el porcentaje original y la incertidumbre.
5. Conservar evidencia, decisión y procedencia en el JSON de equivalencias y en el archivo WFS portable. Las decisiones manuales se reutilizan únicamente sobre el mismo inventario (huella SHA-256). La revisión de una hipótesis sin aportar evidencia no equivale a certificar el uso. Los proyectos portables conservan la capacidad de cálculo sin red. En archivos antiguos de la caché activa se intenta actualizar la evidencia automática; se reintentan fallos en sesiones posteriores, no en cada cambio de MDT.
6. Invernadero (220), incendio (353) y clase desconocida exigen supervisión. **No se cambian los grupos hidrológicos A–D.**

**Agua 512, 513 y 514.** Los perfiles candidatos dan 0 mm para A–D en ambas bandas de pendiente. Ese valor se incluye en la media. El 514 web abarca distintas láminas artificiales. Si identifica un canal, elija 51120 en Ajustar uso. Al recalcular el mismo inventario se conserva la elección y, si falta fuente, sigue siendo una hipótesis. El 514 nativo indica embalse. Para piscina nativa 105, documente la fecha, la fuente y el área con agua libre antes de usar las analogías 51220 o 51210. Evite extenderlas al recinto completo. Si el vaso está vacío o cubierto, revise la superficie efectiva. P₀ cero no predice la salida del vaso. Véase el [registro de decisiones y diferencias normativas](registro_equivalencias_siose.md).

**Instalaciones 121 y 122.** La familia CLC se muestra como indicio. Para 121 se propone provisionalmente 12100-granjas y para 122, 12100 industrial/comercial. La familia 211 no activa por sí sola el cero histórico de viveros. En Ajustar uso, elegir 21100-viveros requiere una justificación específica tanto en el inventario WFS como en el nativo. Documentar la fuente, fecha, extensión y condición de secano. Los proyectos anteriores siguen siendo legibles. Al recalcular se revisan las sugerencias automáticas, y una hipótesis manual de vivero sin justificar exige revisión. Véase el [registro de diferencias entre SNCZI y 5.2-IC](registro_equivalencias_siose.md).

**Frutales y otros leñosos 231, 232 y 235.** CLC 222 y la declaración SIGPAC se muestran para revisión. El régimen declarado no sustituye al riego efectivo en la fecha de observación. Incluso una campaña coincidente puede carecer de información de especie o manejo. Sin decisión manual se mantienen las hipótesis provisionales 22221, 22210 y 22200, respectivamente. El 224 nativo de frutos secos pertenece a 232 cuando se describe el cultivo individual. En combinaciones puede ser un componente de 250. Se elimina el antiguo enlace con 235.

**Excepción para 236, 250, 260 y 340.** Un solo componente WFS puede describir una combinación. En estas clases CLC2018 y las declaraciones agrícolas recientes se conservan como contexto de revisión. No cambian automáticamente el perfil provisional aunque cubran toda la geometría. En 236 se debe documentar el régimen de los leñosos. En 250 hay que distinguir la composición, el riego y, donde proceda, el laboreo. La coincidencia de año con SIGPAC no acredita por sí sola estos atributos. Véanse [decisiones, pruebas y sensibilidad por pendiente](registro_equivalencias_siose.md).

### Ejemplos

- **210 cultivo herbáceo:** CLC2018 211 y declaración SIGPAC S → alternativas 21100 de secano; CLC2018 212 y declaración R → 21210 de regadío. El cultivo específico y laboreo R/N requieren dato adicional; la letra R de regadío en SIGPAC no significa laboreo R en SNCZI. CLC2018 213 con SIGPAC regadío puede apoyar arrozal, sin prometer estabilidad histórica.
- **231 frutal cítrico.** Contrastar 22221 con 22210 si se acredita secano. Una declaración posterior no cambia la propuesta de la fecha de referencia.
- **312 bosque de coníferas:** con FCC ≥35 % y categoría MFE arbolado se restringen candidatos a 312xx; con FCC 10–25 % y MFE ralo o disperso, a las variantes 324xx/claras compatibles. Los márgenes 25–35 % son deliberadamente prudentes frente al criterio general CLC de cabida de copa (no umbrales de calibración hidrológica); la densidad sola no separa claras de matorral boscoso. Si CLC2018 contradice la categoría de copa, se conserva la incertidumbre.
- **Control de cálculo:** dos polígonos de igual superficie, herbáceo secano y regadío, grupo C, pendiente <3 %: P₀ = (14 + 16)/2 = 15 mm. Pruebas sintéticas verifican el cálculo raster, el mosaico original, la protección contra evidencias incompatibles y el recálculo offline.

## Estado de validación

Se han comprobado las definiciones y campos de los servicios públicos. Las pruebas programáticas reproducen polígonos, declaraciones y coberturas auxiliares sintéticas; la consulta HTTP end-to-end y su cobertura efectiva en todas las regiones requieren comprobarse en una instalación QGIS con acceso a estos servidores. No es una homologación oficial ni una calibración mediante cuencas reales. Donde no exista información compatible o sea insuficiente, se conserva una hipótesis explícita o se requiere ajuste. El contraste hidrológico real se reserva para la fase autorizada por el usuario.

- [Precisión y controles de generación de P₀ CLC/SIOSE (1.0.194)](precision_generacion_po.md).
