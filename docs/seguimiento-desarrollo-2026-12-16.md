# Seguimiento técnico — 16 de diciembre de 2026

## Requisitos confirmados por JM

- Buffer de 20 m para MDT de 2 × 2 m (descartados 25 m).
- Buffer de 10 m para resolución inferior a 2 m. Recuperar los criterios de resoluciones superiores y confirmar el tipo de buffer antes de modificarlo.
- Clasificación automática de la probabilidad de zona quemada en imágenes satelitales, seguida de supervisión y corrección manual por JM. No confundir probabilidad de zona quemada con severidad dNBR. No presentar categorías como probabilidades estadísticas calibradas sin validación.
- Antes de elegir el clasificador de zonas quemadas, consultar todos los recursos disponibles para cada zona y fecha. Documentar las fuentes consideradas, su cobertura, cuáles se usan y por qué se descartan las demás. Conservar la propuesta automática y la revisión de JM por separado.
- Cuando la Vista 3D a 5 × 5 m exceda 8192 píxeles por lado o 20 millones de celdas, indicar al usuario que seleccione un tamaño de celda mayor de 5 × 5 m.
- Aplicar y verificar cambios comunes en IC-5.2 y SNCZI según AGENTS.md.

## Estado y propuestas de implementación

- Aviso Vista 3D modificado en commit 5478e3e06b2f8d6c981083fdf91a83722536c6ea, en esta rama. El visor todavía fija el paso a 5 m; adaptar para admitir 25 m sin alterar el MDT hidrológico. Pruebas pendientes.
- Buffers: localizada función _clip_buffer_metres de basin_dialog.py; actualmente usa 1000 m para 500 m y 500 m para MDT mejorado. P0 interno tiene control independiente. Confirmar alcance antes de cambiar. Sin implementación ni pruebas.
- Satélite: NBR Sentinel-2 y lectura cronológica dNBR existentes; guía contiene intervalos orientativos FIREMON de severidad. No equivalen a probabilidad de zona quemada. Propuesta de categorías: muy alta, alta, media, baja y muy baja. Conservar clasificación automática y versión corregida, con trazabilidad; superficies por clase e intersección con cuenca como propuestas. Algoritmo y umbrales de probabilidad pendientes de recuperar/confirmar. Sin implementación ni pruebas.

## Contexto pendiente

La conversación de voz del 16/12/2026 a partir de las 13:00 no está disponible en este chat. Este registro recoge solamente acuerdos recuperados y propuestas explícitamente diferenciadas; no garantiza que contenga todos los requisitos de aquella conversación. No publicar ni fusionar cambios sin verificar ambos diálogos.

## Incendios forestales y fuentes de contraste

Revisión inicial del 16 de diciembre de 2026. Se han contrastado la documentación y los métodos con el código de Satélite. Quedan pendientes el procesamiento de escenas, el entrenamiento, la calibración, las pruebas y la integración en QGIS. Las decisiones técnicas siguientes son propuestas.

### Qué debe indicar el mapa

Estimar si la vegetación de cada celda ardió entre las fechas seleccionadas. La severidad del cambio espectral y el riesgo de un incendio futuro responden a preguntas distintas. Mantener los cinco niveles de probabilidad propuestos, de muy baja a muy alta. Separar las celdas sin observación válida de ambos extremos de la escala.

El [sistema europeo EFFIS](https://forest-fire.emergency.copernicus.eu/about-effis/technical-background/rapid-damage-assessment) combina detección inicial, información de cubierta y focos térmicos con verificación y corrección visual. Es un precedente para el flujo de dos fases pedido por JM. Sus perímetros pueden omitir islas sin quemar y también incluyen quemas prescritas.

### Qué consultar para cada incendio

| Recurso | Utilidad y precaución |
| --- | --- |
| [Sentinel-2 L2A](https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/S2L2A.html) | Comparar reflectancias anteriores y posteriores sobre malla común de 20 m por las bandas B11 y B12. Comprobar fechas, cobertura, nubes, sombras, nieve, saturación y humo. Usar otras fechas despejadas para contrastar la persistencia del cambio. |
| [NASA HLS](https://hls.gsfc.nasa.gov/algorithms/) y [radar Sentinel-1](https://iris.cnr.it/handle/20.500.14243/534267) | HLS armoniza Landsat y Sentinel-2 a 30 m. Con nubosidad persistente, evaluar radar de geometría comparable. Distinguir la retrodispersión radar del producto de humedad SSM. Conservar la resolución de cada producto. |
| [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/api/area/) y EFFIS | Contrastar lugar y fecha con focos VIIRS y MODIS. La API de FIRMS requiere clave. Un foco ocupa una escala mayor que la celda de 20 m. Su ausencia tampoco descarta fuego. Identificar cuándo EFFIS reutiliza esos focos o la misma escena. |
| [Copernicus CLMS](https://land.copernicus.eu/en/products/vegetation/burnt-area-v4-daily-300m) y [ESA FireCCIS311](https://climate.esa.int/en/catalogue/d441079fc77f49fabeb41330612b252f/) | Contraste regional a unos 300 m. CLMS diario v4 desde 2025 y FireCCIS311 para 2019–2024. Evitar asignar la confianza de una celda grande a todas las celdas pequeñas que contiene. |
| [EGIF del MITECO](https://www.miteco.gob.es/es/biodiversidad/temas/incendios-forestales/estadisticas-datos.html) y [Copernicus EMS](https://mapping.emergency.copernicus.eu/about/how-to-harvest-cems-mapping-data/) | Consultar partes de incendio y delimitaciones disponibles. Distinguir el punto de inicio del perímetro y la fecha de observación de la de publicación. Comprobar la procedencia de la imagen usada para cada límite. |
| [REDIAM](https://www.juntadeandalucia.es/medioambiente/portal/acceso-rediam/observacion-caracterizacion-territorio/observacion/accidentes-desastres-naturales/areas-recorridas-fuego) y [Generalitat de Catalunya](https://agricultura.gencat.cat/ca/serveis/cartografia-sig/bases-cartografiques/boscos/incendis-forestals/) | Buscar también el inventario autonómico correspondiente. Dar prioridad para validación a límites GPS, de campo o de imágenes independientes tras comprobar fecha, calidad y licencia. |
| [MFE25](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/biodiversidad/mfe.html), [SIGPAC](https://sigpac.mapa.gob.es/fega/visor/), [agua superficial del JRC](https://global-surface-water.appspot.com/download) y [PNOA histórico](https://centrodedescargas.cnig.es/CentroDescargas/catalogo.do?Serie=PNOAH) | Revisar cambios por cosecha, tala, sequía, suelo expuesto o variación de embalses. Comprobar la fecha del vuelo y las sombras de relieve con el MDT. Incluir observaciones de campo de JM cuando existan. |

### Cómo comparar los métodos

1. Partir del NBR de Sentinel-2 que ya calcula `satellite_sentinel.py`. En `satellite_reading.py` el dNBR es anterior menos posterior. Verificar el orden aunque se inviertan A y B. La máscara general `_clear` admite agua y nieve. Aplicar controles específicos de incendios sin alterar los otros usos de Satélite.
2. Comparar una referencia sencilla de dNBR con cambios conjuntos de NBR, MIRBI, NDVI y NDMI. El [estudio mediterráneo de Tiengo et al.](https://www.mdpi.com/2072-4292/17/5/830) justifica probar NBR con MIRBI. [BAIS2](https://custom-scripts.sentinel-hub.com/custom-scripts/sentinel-2/bais2/) requeriría añadir B06, B07 y B8A a la descarga actual.
3. Evaluar un bosque aleatorio inspirado en [Sentinel2BAM](https://doi.org/10.1016/j.isprsjprs.2024.08.019) con series de NBR y focos térmicos. Comparar con y sin cada fuente auxiliar sobre los mismos incendios. Revisar las herramientas abiertas [BAMT](https://github.com/ekhiroteta/BAMT) para preparar referencias y evaluar resultados. Registrar los datos disponibles, las ausencias y las fuentes dependientes entre sí.
4. Separar [incendios completos](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupKFold.html) entre entrenamiento, [calibración](https://scikit-learn.org/stable/modules/calibration.html) y prueba. Reservar zonas y campañas distintas. Incluir muestras sin incendio y falsas alarmas difíciles. Comprobar representatividad y ponderar el muestreo si procede. Evitar usar el mismo perímetro para predecir y validar.
5. Medir omisiones, falsas detecciones, solapamiento de superficies y error en hectáreas por incendio. Para cada nivel, comparar la probabilidad prevista con la proporción verificada de zona quemada, el tamaño de muestra y su incertidumbre. Revisar curva de fiabilidad y puntuación de Brier. Sin validación suficiente, mostrar indicios cualitativos y evitar porcentajes o cortes arbitrarios.

### Casos de prueba propuestos

- [Valverde de la Sierra, León, 2022](https://mapping.emergency.copernicus.eu/activations/EMSR620/). Contrastar las delimitaciones sucesivas con las fechas reales de las escenas.
- Almonaster la Real, Huelva, 2020. REDIAM documenta el uso de Pléiades. Comprobar si se dispone de una delimitación independiente y revisar bordes e islas interiores.
- [ESFire30](https://connectsci.au/wf/article/35/9/WF26035/275906/ESFire30-unravelling-four-decades-of-wildfire). El artículo identifica [datos de validación](https://doi.org/10.5281/zenodo.18646713) en áreas de Galicia, Extremadura y Valencia. Revisar 2017 y 2022 por coincidencia con Sentinel-2 y respetar la escala Landsat. Los ficheros de referencia están pendientes de inspección.

### Supervisión por JM

Conservar la clasificación automática con fechas, escenas, fuentes, máscara de calidad, versión del modelo y criterios aplicados. Permitir a JM comparar antes y después, comprobar por qué se asignó cada nivel, confirmar, corregir o dejar pendiente una zona. Guardar la revisión como capa independiente con historial. Calcular las hectáreas de ambas versiones dentro de la cuenca y detallar la superficie sin datos. Verificar el mismo flujo en IC-5.2 y SNCZI antes de publicar.


## Inventario consolidado de los trabajos mencionados en los chats disponibles

Este inventario reúne los acuerdos recuperables en el chat actual y los antecedentes técnicos visibles en ramas y commits de GitHub. No representa una recuperación del historial privado de otros chats ni del chat de voz.

### Vista 3D y ventanas

- Aviso de resolución: commit `5478e3e06b2f8d6c981083fdf91a83722536c6ea`, rama `fix/aviso-resolucion-vista3d`. Mensaje para indicar una resolución superior a 5 × 5 m cuando se excedan 8192 píxeles por lado o 20 millones de celdas. La adaptación del visor para elegir automáticamente o permitir 25 m está pendiente; no cambiar el MDT hidrológico.
- Redimensionamiento desde los cuatro lados y las cuatro esquinas: commit `4a331d660aea8512535712b3e5bbdee044df5a23`. Se conectó el helper `dialog_edge_resize` desde `native_dialog_resize.py`. Falta comprobar en QGIS los ocho puntos y verificar que los controles interiores se adaptan.
- No dar por terminada ninguna de estas dos tareas solo por existir un commit; falta prueba funcional en QGIS.

### Satélite e incendios: antecedentes encontrados en GitHub

- La rama `satelite-incendios-humedad-vegetacion` contiene el commit `a64738a9c42620e60f1cc5e585cd1ecb15903cd9` (15-12-2026): dNBR cronológico, humedad SMAP y fechas relativas. Su mensaje registra 57 pruebas del módulo Satélite y 17 de barra de herramientas superadas localmente en QGIS, con consultas de red simuladas. Verificar su relación con la rama de trabajo antes de integrar.
- La rama `feature/dnbr-severidad-incendios` contiene `satellite_fire_severity.py` y `tests/test_satellite_fire_severity.py` (commits `559ff09b1510416650fa32957c552f231500657b` y `6c1fc2e64104bf1cd7fa1aab2a7271427f057f12`). Implementa dNBR = NBR antes − NBR después y siete clases orientativas de regeneración/severidad. Incluye pruebas de signo, umbrales y no inferencia automática de P0. Es severidad espectral, NO probabilidad de zona quemada ni clasificación supervisada. No asumir que está integrado en `fix/aviso-resolucion-vista3d` o en `main`.
- El módulo Sentinel-2 actual descarga B04, B03, B02, B08, B11, B12 y SCL; calcula RGB, NDVI, NDMI, NBR y BSI. La SCL se usa para excluir clases de nubes/sombras según la máscara existente. La máscara general no es aún una máscara específica de incendios (por ejemplo, agua/nieve requieren tratamiento explícito).
- El comparador actual permite A/B, cortina, lado a lado y diferencia. El dNBR cronológico se describe en la interpretación, pero no existe en el diálogo actual una herramienta de clasificación probabilística automática ni un editor supervisado de polígonos/píxeles.
- El resumen de fuentes y metodología de la sección anterior es documentación de diseño, no conectores ya programados. No afirmar que HidroCAUMAX consulta automáticamente FIRMS, EFFIS, EGIF, REDIAM, CLMS, FireCCIS311, HLS, Sentinel-1, PNOA o inventarios autonómicos.

### Buffers y cálculos hidrológicos

- Confirmado: MDT 2 × 2 m → buffer 20 m (se descarta 25 m); resolución inferior a 2 m → buffer 10 m.
- Pendiente: recuperar reglas para resoluciones superiores a 2 m y definir si el cambio afecta al buffer de recorte, a otros buffers o a ambos. La función localizada `_clip_buffer_metres()` no debe alterarse sin revisar todos sus consumidores.
- El buffer configurable del panel Satélite y el buffer independiente de P0 interno no deben modificarse por inferencia.
- Los componentes comunes deben comprobarse en IC-5.2 y SNZI según `AGENTS.md`; conservar los cálculos específicos de cada método.

### Clasificación de zonas quemadas: especificación pendiente de implementar

1. Buscar y evaluar los recursos pertinentes para cada zona y fechas disponibles; registrar fuente, fecha, resolución, cobertura, licencia, dependencia entre fuentes y limitaciones.
2. Generar primero una clasificación automática de probabilidad de zona quemada en cinco niveles: muy baja, baja, media, alta y muy alta. Mantener una clase separada «sin datos/no concluyente».
3. No confundir la probabilidad de que haya ardido con la severidad dNBR, el riesgo futuro de incendio ni los efectos hidrológicos.
4. Mostrar después una fase de supervisión de JM que permita confirmar, reclasificar o marcar como inciertas las zonas; conservar sin sobrescribir el resultado automático y el historial de ediciones.
5. Solo llamar «probabilidad» a los niveles si el modelo está calibrado y validado en incendios independientes. Hasta entonces, denominarlos niveles de evidencia/confianza, sin porcentajes ficticios.
6. Evaluar por incendios completos separados entre entrenamiento, calibración y prueba; medir precisión, exhaustividad, falsas alarmas, omisiones, IoU/Dice, error de superficie y calibración (Brier/curvas de fiabilidad).
7. Probar cambios espectrales NBR/dNBR, MIRBI, NDVI, NDMI y, tras evaluar su utilidad y escala, radar Sentinel-1, focos térmicos y productos de área quemada. Evitar fuga de información y doble contabilización de fuentes derivadas de la misma escena.
8. Exportar capas automáticas y supervisadas, superficies por clase en ha y %, fuentes/fechas/calidad y metadatos del modelo. Mantener resolución nativa; no fingir precisión de 20 m al incorporar referencias de 300 m o 30 m.

### Estado real a la fecha de este registro

- Documentación de requisitos y fuentes: registrada en esta rama.
- Código de clasificación dNBR/severidad: existe en otra rama; integración y pruebas en la rama de trabajo pendientes.
- Clasificación probabilística automática: no implementada.
- Herramienta de supervisión y corrección manual: no implementada.
- Integración de los recursos externos enumerados: no implementada.
- Adaptación funcional de Vista 3D y pruebas del redimensionamiento: pendientes.
- Cambio de buffers: parcialmente especificado; implementación pendiente.
- No fusionar a `main` ni afirmar pruebas no ejecutadas en este entorno.


## Actualización de código — integración base dNBR

- Rama nueva: `feature/incendios-integracion-base`, creada desde el seguimiento consolidado.
- Integrado `src/caumax_consulta/satellite_fire_severity.py` desde la rama previa `feature/dnbr-severidad-incendios`. Implementa el cálculo convencional dNBR = NBR antes − NBR después y siete clases orientativas de regeneración/severidad.
- Integrado `tests/test_satellite_fire_severity.py`, con pruebas del signo cronológico, límites de clase, valores sin datos y separación respecto de P0.
- Esta integración reutiliza una implementación existente; no equivale a desarrollar el clasificador probabilístico solicitado.
- No se han ejecutado las pruebas en un entorno QGIS/Python de este chat. Deben ejecutarse en CI o localmente antes de integrar.
- Pendiente inmediato: módulo independiente de detección de probabilidad/evidencia de zona quemada, incorporación de MIRBI y demás variables, conectores/consulta de fuentes, entrenamiento/calibración con incendios independientes y herramienta de supervisión de JM.


## Primer incremento de clasificación automática — 16/12/2026

- Añadido `src/caumax_consulta/satellite_burn_classification.py`.
- El motor combina dNBR (NBR antes − NBR después) con cambios pre/post de NDVI, NDMI y MIRBI cuando se proporcionan. Admite una máscara de validez y apoyo térmico auxiliar de baja influencia.
- Devuelve cinco clases ordinales, una puntuación heurística y código -1 para ausencia de datos. No convierte ausencia de observación en «probabilidad muy baja».
- La puntuación se etiqueta expresamente como evidencia heurística no calibrada. Los cortes actuales son provisionales y no deben publicarse como probabilidades estadísticas ni utilizarse para inferencia automática de P0.
- Añadidas pruebas en `tests/test_satellite_burn_classification.py` para orden relativo de evidencia, NoData, apoyo térmico y validación de dimensiones/fechas.
- No se ha conectado todavía al diálogo Satélite, ni se consultan automáticamente los servicios externos. Tampoco existe aún el editor supervisado de JM ni almacenamiento separado de ediciones.
- No se han ejecutado estas pruebas en QGIS en este entorno. Deben ejecutarse en el entorno de pruebas del proyecto y revisarse con incendios históricos independientes antes de usar las clases como probabilidad.


## Segundo incremento: modelo de supervisión no destructiva

- Añadido `src/caumax_consulta/satellite_burn_review.py`.
- `BurnReview` mantiene una matriz automática inmutable, una matriz revisada independiente y una matriz de estado (sin tocar, confirmada, corregida).
- Permite confirmar una selección, asignar una de las cinco clases, marcar píxeles como excluidos/no concluyentes y revertir una selección a la clasificación automática.
- Cada operación añade un registro con secuencia, fecha UTC, acción, número de píxeles y distribución de clases anterior/posterior.
- Añadido `tests/test_satellite_burn_review.py`.
- Este incremento es el modelo de datos y auditoría; todavía no es una herramienta gráfica QGIS. No guarda aún el historial en GeoPackage ni GeoTIFF y no está conectado al diálogo Satélite.


## Integración funcional inicial en el diálogo Satélite — beta

- Añadido `satellite_burn_dialog.py`: interfaz QGIS/Qt para visualizar las cinco clases, seleccionar clase y radio de pincel, pintar/corregir píxeles, confirmar la clasificación automática y revertir toda la supervisión.
- La interfaz conserva la matriz automática y la matriz revisada por separado mediante `BurnReview`. Las correcciones se registran en el historial.
- Añadido el botón «Clasificar / supervisar incendio» al diálogo Satélite. Solo se muestra tras descargar dos fechas del producto Sentinel-2 NBR.
- Al abrir la revisión, el programa ordena cronológicamente las dos observaciones aunque el usuario haya invertido A/B en el comparador, y calcula dNBR como NBR anterior menos NBR posterior.
- La ventana guarda en una subcarpeta `revision_incendios` dos GeoTIFF georreferenciados (`clasificacion_automatica.tif` y `clasificacion_supervisada.tif`) y `historial_revision.json`.
- El motor conectado usa NBR/dNBR como variable base. NDVI, NDMI, MIRBI y focos térmicos están admitidos por la función clasificadora, pero aún no se descargan ni combinan desde el diálogo. No se conectan todavía automáticamente FIRMS, EFFIS, Landsat/HLS ni inventarios nacionales.
- La clasificación sigue siendo evidencia heurística no calibrada; no presentar los nombres de clase como probabilidades estadísticas hasta validación.
- Pendiente: ejecutar pruebas en entorno QGIS real; probar pintado, guardado y reapertura de GeoTIFF; añadir carga de capas de resultado en el proyecto QGIS; ampliar a polígonos/edición vectorial si se requiere; incorporar fuentes auxiliares; validar con incendios independientes; verificar ambos accesos de análisis IC-5.2 y SNZI donde corresponda.
- Esta es una integración beta y no modifica `main` ni el número de versión oficial 1.0.152.


## Incremento adicional: índices auxiliares, fuentes y métricas de validación

- Sentinel-2 incorpora el producto MIRBI calculado como `10·B12 − 9,8·B11 + 2` a partir de reflectancia corregida; se añade prueba del cálculo.
- Al descargar dos fechas del producto NBR, el flujo guarda también NDVI, NDMI y MIRBI co-registrados como GeoTIFF auxiliares. La clasificación automática consume ahora los cuatro índices (dNBR, cambios NDVI, NDMI y MIRBI), no solo NBR.
- Se ha actualizado la limpieza segura de descargas para reconocer y retirar los GeoTIFF auxiliares de incendio cuando se sustituye una descarga NBR, sin confundirlos con las filas del manifiesto.
- Añadido `satellite_fire_sources.py`: catálogo de Sentinel-2, FIRMS VIIRS/MODIS, EFFIS, CLMS, HLS, Sentinel-1, EGIF y Copernicus EMS. Incluye consulta CSV diaria a NASA FIRMS mediante clave API aportada en tiempo de ejecución; la clave no se guarda en resultados.
- Añadido `satellite_burn_validation.py`: métricas de precisión, exhaustividad, F1, IoU, especificidad y Brier para referencias independientes.
- La interfaz de supervisión muestra el catálogo de fuentes y guarda también `puntuacion_evidencia_heuristica.tif`, además de las dos clasificaciones y el historial.
- Añadidas/actualizadas pruebas para MIRBI, fuentes FIRMS, validación, catálogo de productos y clasificación.
- Limitaciones: el catálogo no implica que EFFIS, CLMS, HLS, Sentinel-1, EGIF o EMS ya se consulten automáticamente; FIRMS dispone de cliente API pero aún no está cableado a la consulta por cuenca/fecha en la interfaz. No se ha descargado ni validado un conjunto histórico español. Las métricas están implementadas, pero no se han calculado sobre incendios reales. No se han ejecutado pruebas en QGIS en este entorno.


### Revisión final de alcance de los cinco puntos solicitados

1. **Índices:** conectado dNBR + NDVI + NDMI + MIRBI al flujo NBR; MIRBI tiene rampa propia. Implementado en código, pendiente de ejecutar pruebas.
2. **Fuentes externas:** catálogo documentado y cliente NASA FIRMS implementado con API key. La consulta FIRMS todavía no se dispara automáticamente desde la interfaz ni se integra espacialmente como evidencia contextual. EFFIS, CLMS, HLS, Sentinel-1, EGIF y EMS aún no tienen conectores de descarga en el flujo.
3. **Edición cartográfica:** disponible una herramienta raster básica con pincel, confirmación, reclasificación, exclusión y reversión. No es todavía un editor vectorial de polígonos ni tiene zoom/pan avanzado.
4. **Pruebas QGIS:** se han añadido pruebas unitarias de MIRBI, fuentes, validación y clasificación. No hay ejecución de CI para estos commits ni ejecución local QGIS desde este entorno; la interfaz debe probarse antes de entregar una beta instalable.
5. **Validación histórica:** implementadas métricas de evaluación, pero no se ha descargado ni procesado todavía un conjunto de incendios históricos independientes. No hay resultados de precisión ni calibración. La puntuación sigue siendo heurística y no probabilidad estadística.

No se considera terminado el conjunto de cinco puntos. Mantener la versión estable intacta y no publicar una versión beta como validada hasta ejecutar las pruebas y contrastar incendios reales.

## Continuación verificada — clasificación automática y supervisada

- Conservado el visor NBR general (una o dos fechas). Para dos fechas se genera una pila de incendio separada, con NBR, NDVI, NDMI y MIRBI calculados de las cuatro bandas reflectantes de una misma adquisición por píxel. MIRBI queda como variable interna, no como producto normalizado [-1,1] en el visor. Se exige SCL y se admiten muestras nativas de clases 4 y 5; se excluyen agua, sombras, nieve, nubes y clases inciertas. El remuestreo puede representar muestras válidas parciales en celdas gruesas; no equivale a máscara de fracción terrestre al 100 %. SWIR tiene resolución nativa 20 m.
- Las bandas se recortan a cuenca/buffer; se verifican forma, georreferencia, CRS, fecha, procedencia y NoData. La puntuación y los cinco niveles se calculan cronológicamente en el trabajador de descarga y se guardan automáticamente en `revision_incendios/propuesta_automatica`. Si falla la pila de incendio, el NBR normal sigue disponible y se informa del motivo. El resultado previo no se reutiliza para otras fechas.
- Supervisión: vista automática inmutable, vista revisada y estado; pincel, selección de polígonos raster por centros de píxel, zoom con rueda, desplazamiento con botón central, confirmar, asignar, excluir y revertir. No se convierte NoData en una clase válida. Cada operación almacena máscara comprimida, fecha y acción. Se generan versiones separadas de GeoTIFF con simbología, estado de revisión, puntuación e historial. Se puede abrir una revisión guardada sin repetir la descarga; se conservan las escenas originales frente a limpieza automática.
- NASA FIRMS: consulta desde la ventana de supervisión de un día y sensor NRT o SP (VIIRS y MODIS), con MAP_KEY introducida en tiempo de ejecución. Se comprueba el CSV, extensión y fecha, se rechazan redirecciones y no se guarda la clave. Los focos se muestran como marcadores contextuales y se incluyen en la procedencia; no se usan como etiquetas de píxeles de 20 m ni como incremento automático del score. Documentación oficial: https://firms.modaps.eosdis.nasa.gov/api/area/ y https://firms.modaps.eosdis.nasa.gov/api/data_availability/. Pruebas simuladas; falta consulta real con MAP_KEY.
- Evaluación: se permite importar un GeoTIFF binario independiente y alineado, con 0/no quemado, 1/quemado y NoData/no evaluado. Se calculan métricas de los cuatro umbrales de clase (sin seleccionar uno con el conjunto de prueba), para clasificación automática y supervisada; se excluyen NoData y zonas excluidas y se declara cobertura evaluada. No se interpreta el score como probabilidad estadística.
- Casos históricos candidatos de Copernicus EMS (productos cartográficos vectoriales): [EMSR580 Sierra de la Culebra, Zamora](https://mapping.emergency.copernicus.eu/activations/EMSR580/), [EMSR620 Valverde de la Sierra, León](https://mapping.emergency.copernicus.eu/activations/EMSR620/) y [EMSR617 Santa Cruz del Valle, Ávila](https://mapping.emergency.copernicus.eu/activations/EMSR617/). API oficial: https://mapping.emergency.copernicus.eu/about/how-to-harvest-cems-mapping-data/. Verificar fechas y superficie realmente observada antes de rasterizar, separar incendios completos para ajuste y evaluación y contrastar con cartografía independiente. Los paquetes no se han descargado ni procesado.
- Resultado de pruebas locales con QGIS 3.40.6-Bratislava, GDAL 3.10.3, Python del sistema y Qt offscreen: 19 de clasificación/supervisión/validación (incluye creación real de la ventana Qt, GeoTIFF y reapertura), 13 Sentinel-2, 20 GeoTIFF/salida, 11 diálogo Satélite, 4 FIRMS, 9 interpretación de imágenes, 3 funciones de severidad y 1 prueba de accesos IC-5.2 normal/manual y SNCZI. Total 80 pruebas satisfactorias (datos sintéticos y red simulada; no confundir con validación científica). El entorno contiene archivos de código recuperados de la rama; no es una instalación completa de la versión distribuible.
- Pendiente: descarga y validación histórica con datos independientes, calibración por incendio y estación; conectores automáticos EFFIS, EMS, CLMS, HLS, Sentinel-1, EGIF y fuentes autonómicas; consulta FIRMS real con credencial; revisión visual sobre imagen real y publicación posterior de una beta instalable. La clasificación semántica y la severidad dNBR siguen independientes; no se deriva P0 automáticamente.


## Versión 1.0.154 — continuación en main

- Habilitación de MDT local nativo de 0,5 m, con validación de cobertura y georreferenciación. Se mantienen los proveedores nativos de 2, 5 y 25 m. La Vista 3D conserva 5 m de inicio y permite 25 m previa confirmación cuando la extensión impide 5 m.
- Recortes externos de P0: margen 20 m a 2 m y 10 m por debajo de 2 m; no modifica el recorte de P0 interno, Pd ni Satélite.
- Se añade importación de referencia vectorial: perímetro quemado y superficie realmente inspeccionada, ambos en capas de polígonos, que se reproyectan a la cuadrícula de clasificación mediante centros de píxel. Las zonas fuera de cobertura quedan sin evaluar. Se registra procedencia. Consulta de metadatos de Copernicus EMS por activación pública conocida con enlace oficial al producto final.
- No se ha ejecutado una evaluación histórica real ni calibrado el clasificador; sigue pendiente incorporar automáticamente EFFIS, EGIF, HLS, CLMS, Sentinel-1 y fuentes regionales, además de contrastar FIRMS real con credencial. No se deriva P0 de la clasificación. La nueva versión se publica por main, no por una rama beta.


## Versión 1.0.155 — consulta de fuentes y calibración experimental

- Se integra búsqueda automática en segundo plano al abrir una nueva revisión. Resultados y estados persistibles, con opción de actualizar y revisar. El alcance se distingue: escenas coincidentes por extensión/fechas (Sentinel-1, HLS, CLMS), catálogo/contexto (EFFIS, EGIF, inventarios autonómicos). Si una API no responde, se conserva explícitamente esa limitación. No se confunde un punto, una frecuencia municipal o una resolución nativa 300 m con una etiqueta de 20 m.
- Fuentes oficiales: https://documentation.dataspace.copernicus.eu/APIs/STAC.html ; https://cmr.earthdata.nasa.gov/search/site/docs/search/api.html ; https://forest-fire.emergency.copernicus.eu/applications/data-and-services ; https://datos.gob.es/es/accessible-apidata ; https://servicio.mapa.gob.es/incendios/Search/Publico ; https://portalrediam.cica.es/geonetwork/srv/api/records/b981340dee7a02586990f7a31e12f13d11b0ef74 .
- Pruebas reales de metadatos en ventana histórica 01/06–01/07/2022, caja aproximada Sierra de la Culebra: Sentinel-1 devolvió 12 escenas, CLMS 2 productos candidatos, EFFIS 15 capas WMS de áreas quemadas, datos.gob.es 1 ficha EGIF oficial y 50 candidatos de catálogo general. No implica presencia de quemado en cada celda ni cobertura evaluada. CMR HLS y EMS devolvieron timeout/error de acceso; se conserva consulta alternativa HLS STAC; CLMS vía su API directa no respondió y se emplea CDSE STAC. No se han descargado rasters/granules ni perímetros históricos.
- Calibración: histogramas de 10 intervalos con datos binarios independientes, ajuste monótono PAVA ponderado por incendio, soporte mínimo de 20 píxeles por intervalo en al menos dos eventos de entrenamiento. Se exige al menos tres casos de ajuste, dos de prueba, misma estación posterior y resolución métrica <=30 m; detecta duplicados por identificador/huella y solape espacial/temporal. Se evalúa Brier medio por incendio frente a frecuencia climatológica aprendida solo del ajuste y fiabilidad por intervalo. No se aplica si no supera el criterio y 90 % de cobertura de cada caso de prueba o faltan ambas clases allí. Los modelos guardan casos, métricas y limitaciones, se recomputan al abrir; la salida experimental independiente tiene NoData donde faltan intervalos respaldados. No se modifica la puntuación heurística ni la supervisión. Los casos sintéticos verifican la lógica exclusivamente; una calibración científica real necesita cartografías de referencia independientes con cobertura conocida, huellas de incendios inequívocas y comprobación de transferibilidad. No se aplican probabilidades al P0 automáticamente.
- Las descargas externas autenticadas y la preparación de reflectancias HLS, radar Sentinel-1 corregido y mapas CLMS, el archivo histórico EFFIS bajo solicitud y las referencias EGIF/autonómicas completas siguen sujetos a licencias, credenciales, disponibilidad y control de calidad. La búsqueda de catálogo por sí sola no incorpora las fuentes como variables al algoritmo espectral. Se permite importar mapas independientes; todavía no se dispone de cinco casos reales preparados para respaldar una calibración estadística.
