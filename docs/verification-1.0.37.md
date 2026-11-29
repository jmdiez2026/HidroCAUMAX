# Verificación HidroCAUMAX 1.0.37 — Método Racional

Fecha: 29/11/2026.

## Alcance del cambio

- Compactación **visual** de los seis botones GEA y el botón «Limpiar capas»:
  padding 2 × 6 px, iconos de 18 × 18 px, altura mínima 26 px con adaptación
  al tamaño real de fuente, 3 px entre filas y márgenes verticales de 3 px.
- La etiqueta completa sigue visible en pantalla: ninguna se abrevia.
- La distribución en dos filas y las señales del complemento original CAUMAX
  permanecen sin cambios funcionales.
- «Guardar Cierre» sugiere
  `IC-5.2 Método Racional_Cierre_CursoPrincipal_X347325_Y4682200.shp`
  si las coordenadas consultadas redondean a X=347325, Y=4682200.
  Para otros puntos, X/Y se calculan y el usuario conserva la posibilidad
  de cambiar el nombre propuesto y la carpeta de destino.

## Criterios de validación

- PyQGIS: botones de ambas filas a una misma altura compacta,
  iconos no vacíos y etiquetas completamente visibles.
- PyQGIS: prueba de nombre variable con coordenadas con decimales en coma,
  preservando la geometría y el CRS EPSG:25830 del cierre.
- Regresiones generales de informes, MDT/Esri-D8, rutas y exportación sin
  alteraciones en los cálculos.
- Instalador Windows real validado antes de publicar la versión.

La apariencia debe confirmarse finalmente en QGIS/Windows con la fuente real
del sistema operativo. Las pruebas automáticas no sustituyen esa verificación.
