# Verificación de HidroCAUMAX 1.0.35
Fecha: 29/11/2026.

## Cambios consolidados
- Diálogo SNZI >50 km² con cuatro botones compactos, D8 sin selector de resolución duplicado.
- Controles P₀/Pd compactos, selección de rampas y SVG aprobados (P₀ 2; Pd recorte 2, exportación 3, rampa 2).
- Perfiles Qci y aportación específica limitados espacialmente a datos oficiales; eje horizontal hasta la última celda válida. No se estiman valores en cabecera sin cobertura.
- Gráficos Qci/Pd compactados; guardado de consulta Caudales SNZI.
- Informe PDF: tablas, gráficas, mapas de los recortes GeoTIFF P₀/Pd-T, D8, criterios y notas de procedencia. PNG incrustados como recursos Qt de impresión.
- Manual completo de 17 páginas con miniaturas PNG sincronizadas por SHA-256.
- Resultados en C:\\HidroCAUMAX tras migración previa verificada. Código QGIS sin traslado.

## Pruebas automáticas previas a publicación
- 26 pruebas locales y 95 subtests: superados; ZIP validado (155 archivos).
- Sintaxis de todos los archivos Python del paquete: correcta.
- PDF manual A4 de 17 páginas; se verificaron los límites de página.
- PyQGIS del workflow valida los contratos de interacción, reportes con ráster sintético y objeto de imagen real en PDF.

## Límites
- El test sintético no sustituye la ejecución real del algoritmo Esri-D8 ni la validación del trazado, área y caudales de una cuenca CAUMAX >50 km² en QGIS/Windows.
- La migración no debe borrar fuentes antiguas ni cambiar rutas absolutas ya guardadas por QGIS sin verificar los proyectos.
- Publicar fuente y ZIP no actualiza automáticamente el plugin en el equipo del usuario.
