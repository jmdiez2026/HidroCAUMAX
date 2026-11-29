# Verificación de HidroCAUMAX 1.0.36 (29/11/2026)

## Modificaciones

- Instalación Windows: sin selector de perfil; destino QGIS default.
- Creación inmediata y exclusiva de las cinco carpetas de resultados en `C:\HidroCAUMAX`.
- Instalación de los dos recursos P₀ originales dentro de `ResolucionMejorada`,
  conservando archivos existentes y sin restaurar ni eliminar los resultados antiguos.
- Rampa P₀ visual: 129 tonos interpolados con contraste autoajustado P₂–P₉₈;
  valores verdaderos y NoData intactos. Si faltan muestras o todos los valores
  son constantes, se recupera el rango completo como alternativa segura.
- Botones de análisis SNZI más compactos y alineados.

## Verificaciones exigidas antes de publicar

- Pruebas estáticas de estructura, seguridad del instalador, sintaxis y versión.
- PyQGIS/GDAL con ráster sintético: renderizador continuo, límites P₂–P₉₈,
  variación gradual de colores y conservación byte a byte del GeoTIFF.
- Prueba del EXE en Windows: instalación desde cero, actualizaciones repetidas,
  conservación de P₀ y del auxiliar en `C:\HidroCAUMAX`,
  creación de las cinco carpetas, desinstalación sin eliminar los datos.
- Regresiones previas de cálculo D8, gráficos, PDF, QGIS y migración.

La verificación automática no equivale a una delineación con datos reales de
CAUMAX en el equipo Windows del usuario. La migración de archivos existentes
sigue siendo no destructiva y requiere comprobar el informe en ese equipo.
