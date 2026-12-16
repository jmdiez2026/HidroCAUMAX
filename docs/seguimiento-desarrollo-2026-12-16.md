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
