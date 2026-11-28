# HidroCAUMAX 1.0.33 — Verificación y límites

Fecha: 28 de noviembre de 2026.

## Alcance

- 135 archivos del ZIP instalable inspeccionados; integridad ZIP correcta.
- 106 módulos Python/SVG verificados sintácticamente.
- 31 verificaciones de estructura y conexión reportadas para el paquete instalable.
- 13 pruebas de regresión adicionales sobre el contrato de botones, selectores D8, cotas hipsométricas, opacidad, metadatos e iconos; 13 correctas.
- Ráster P₀ inspeccionado con rasterio: EPSG:25830, celdas de 100 metros.
- Comparación de contenido Git: 103 archivos sin diferencias, 21 archivos modificados y 11 archivos nuevos respecto a main v1.0.30, antes de añadir la prueba y esta documentación.

## Limitaciones

El contenedor de validación **no dispone de QGIS/PyQt/GDAL de escritorio**, ni de la instalación original de CAUMAX en Windows. Las pruebas estáticas no demuestran que los algoritmos D8 en la cuenca violeta, la exportación de MDT y direcciones, la selección hipsométrica, el perfil Qci-n o el diálogo funcionen correctamente en una instalación QGIS real. Requieren una sesión de prueba manual en Windows, con cuenca violeta (>50 km²) y cuenca racional (<50 km²), generación D8 25/5 m y revisión de capas, transparencia, limpieza y PDF.

La rama principal se sincroniza aquí con el código **de vista previa**, no con una versión certificada para explotación.
