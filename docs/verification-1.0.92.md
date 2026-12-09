# Verificación de HidroCAUMAX 1.0.92

Revisión: 09/12/2026. Entorno local: QGIS 3.40.6, Qt 5.15.15 y GDAL.

## Método Racional

- La fila **Factor de Intensidad (mm/h)** presenta `Id = precipitación corregida / 24`, con dos decimales y coma decimal. Para `63.91 mm`, muestra **2,66**.
- El campo nativo conserva el multiplicador adimensional `Fa = 3.00`; CAUMAX sigue calculando `I = 63.91 / 24 × 3.00 = 7.98875 → 7,99 mm/h`. La presentación es de solo lectura y no modifica las marcas de edición, la curva de frecuencia ni los datos guardados.
- La búsqueda de ríos comienza plegada; desplegarla conserva la selección y el botón Zoom originales.
- Se retira el separador inferior de 40 píxeles de Variables intermedias. Las cifras tienen margen interior; una prueba de pintado comprueba que el número nativo no aparece detrás del valor redondeado.
- La ventana comienza con el tamaño original y permite ajustar sus cuatro esquinas. Si la pantalla es menor, usa el área útil disponible. Al reducir la altura, se desplazan las variables manteniendo accesibles Resultado y los botones.
- La barra GEA tiene dos filas: **Guardar Cierre → Guardar Divisoria → Generar capas D8** arriba, con D8 azul oscuro; **IC-5.2 Análisis Cuenca** abajo.

Se comprueban señales normales y bloqueadas, edición por teclado, restauración de sesiones, descarga y reinstalación de la integración, posiciones originales de la cuadrícula, arrastre de las cuatro esquinas, pantalla de 540 píxeles de alto y los dos órdenes de carga de los botones.

## Factor R

Se reprodujo la descarga contra el [WCS oficial INES](https://iepnb.gob.es/geoserver/INES/wcs) en una ventana próxima al cierre indicado. Una respuesta válida de **521 × 637 celdas**, Float32, EPSG:25830 y 25 × 25 m ocupaba **4.194.732 bytes** porque incluía cuatro bloques completos de 512 × 512. El límite anterior, **3.703.592 bytes**, no contemplaba correctamente ese relleno.

La petición corregida usa bloques conocidos y compresión DEFLATE sin pérdida; el límite contempla los bloques completos. La respuesta equivalente ocupa **68.902 bytes**. Se cotejaron los valores bit a bit y se conservaron dimensiones y georreferenciación. Esta comprobación utiliza una ventana real próxima al cierre; no calcula ni atribuye un valor medio a la cuenca del usuario, cuya divisoria exacta no está disponible en este entorno.

Se conserva la validación del ráster numérico, malla, CRS y NoData. Las pruebas cubren los dos diálogos, IC-5.2 y SNCZI, incluyendo recorte, edición, exportación y restauración.

La simbología usa **cpt-city `ncl/precip2_17lev`**, con los colores y posiciones exactos de la colección de QGIS. Las referencias anteriores reconocidas como propias se actualizan con su rango guardado. La exportación en **Factor R_Recortes** genera TIFF y QML del mismo nombre; abrir el TIFF como una capa nueva de QGIS recupera su rampa, sin depender de la banda alfa del VRT de visualización.

## Manual y capturas

El manual, las 38 vistas y el índice interactivo proceden de una única generación verificada por sus hashes. Las imágenes siguientes son capturas del formulario original ejecutado con PyQGIS y los controles de HidroCAUMAX. Se rellenan valores de prueba de la captura del usuario; no representan una nueva delimitación geográfica ni un cálculo de caudal.

![Formulario de prueba](verification-1.0.92.png)

![Distribución de la barra GEA](verification-1.0.92-gea.png)
