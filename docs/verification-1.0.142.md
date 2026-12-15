# Comprobación de HidroCAUMAX 1.0.142

Pruebas realizadas con QGIS 3.44.15 para Windows, en perfiles de prueba aislados. Las pruebas de los diálogos compartidos cubren IC-5.2 del Método Racional y SNCZI. El recorrido con una aplicación histórica se hizo sobre una copia y con las solicitudes de red detenidas.

## Lista de comprobación

| Estado | Petición | Qué se comprobó |
| --- | --- | --- |
| Hecho | Lluvias Máximas antes de Caudales Máximos | Se mantiene el orden y la separación de las series de referencia y externas. |
| Hecho | Recortes en QGIS | Una segunda pulsación retira el recorte temporal. Las exportaciones, originales y ediciones vinculadas a estudios guardados se conservan. |
| Hecho | Po interno en la malla del MDT | Se recalculan las clases por uso CLC2000, suelo HYSOGs y pendiente. La tabla distingue el laboreo donde corresponde. Se muestran media, mediana, extremos y desviación típica. |
| Hecho | Tabla y mapa | La selección permite localizar el grupo, el uso o la clase. El recuadro de interpretación funciona localmente. La ficha de Po indica el grupo, el uso, la superficie y el valor. |
| Hecho | Herramientas de Po | Se verificaron la selección de fuente, los recortes, el cambio de tamaño del buffer interno, la edición, la rampa y la exportación. Las tres fuentes comparten el buscador CLC-SNCZI. Otro clic en la misma celda anula la selección. |
| Hecho | Método Racional | Se comprobaron los campos editables con un cambio a 25 m. El área de 12,575625 km² se presenta como 12,58 km² y el Tc del curso completo como 3,73 h. El fondo de Tc(L10-85) es más claro que el de Tc(L). |
| Hecho | Cruz verde | Se comprobó su coincidencia con el extremo aguas arriba de la línea del curso principal en las cuatro mallas y al volver a la inicial. |
| Hecho | Consulta al detener el ratón | Tras un segundo se consulta primero la capa activa visible y luego las demás visibles. Hay pruebas de superposición, huecos, valores cero, celdas sin dato, entidades vectoriales y cancelación al desplazar el mapa. |
| Hecho | Guardar APLICACIÓN | El archivo .hidrocuenca se trasladó a otra carpeta. Se recuperaron los diez originales de cálculo personalizados con las mismas huellas SHA-256 y una cuenca mínima de prueba de 12,75 km². Se comprobó la recuperación de Po editado tanto en IC-5.2 como en SNCZI. |
| Hecho | Apertura de proyectos anteriores | Se conservan las aplicaciones JSON. Al convertir una aplicación antigua se reconoce el origen del Po antes de trasladar las rutas. La apertura inicial respeta el caudal aceptado y las ediciones originales. |
| Hecho | Manual ilustrado | El PDF contiene 63 páginas y 63 marcadores. Las páginas 32 y 33 reproducen las dos láminas de Geomorphons. Las páginas 7 y 45 explican la consulta rápida con el ratón. |

## Recorrido real de una consulta guardada

Esta cuenca es distinta de la usada en el ejemplo de 12,58 km². El periodo de retorno era de 100 años. La tabla muestra valores redondeados para facilitar la comparación entre los diálogos.

| MDT | Área (km²) | Tc(L) (h) | Pd (mm) | Po (mm) | Q (m³/s) | Cruz en el extremo |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 2 m al abrir | 18,06 | 3,84 | 65,48 | 20,45 | 9,90 | Sí |
| 500 m | 17,50 | 3,41 | 65,57 | 20,43 | 9,96 | Sí |
| 25 m | 17,35 | 3,20 | 65,49 | 20,47 | 10,14 | Sí |
| 5 m | 18,09 | 3,65 | 65,51 | 20,38 | 9,91 | Sí |
| 2 m al volver | 18,06 | 3,84 | 65,48 | 20,45 | 9,90 | Sí |

La prueba comparó el resultado guardado completo, incluida la serie de frecuencia, antes y después del recorrido. Se verificó que el archivo original permaneció idéntico. En dos ciclos de guardado y reapertura se recuperaron las seis precipitaciones y el Po de cada variante. El JSON de partida carecía de tablas CLC2000 e IGME. Su conservación se comprobó en ensayos independientes.

## Criterios y límites

- Una malla fina del MDT no aporta detalle adicional a la cartografía de usos o suelos. Para códigos ambiguos la tabla ofrece una asignación inicial revisable en **Ajustar uso y laboreo**. Con CLC 211 se parte de cereales de secano y con 243 de secano con vegetación natural. Cuando procede se presupone laboreo R. Se usa D para un grupo dual sin información de drenaje artificial.
- Las pendientes se clasifican en menor del 3 % y mayor o igual al 3 % en las filas que distinguen ambas condiciones. Las celdas sin datos válidos quedan fuera del cálculo de la media. El cálculo interno requiere una cuenca y un MDT.
- El archivo portable incluye los datos locales de la aplicación ya consultados o generados y los originales de cálculo personalizados compatibles. No incorpora servicios de mapas por internet, consultas aún pendientes ni los programas QGIS y CAUMAX. El límite es de 6.000 archivos y 12 GiB antes de comprimir. Las capas de cálculo personalizadas deben ser archivos locales compatibles. No se admiten VRT como originales personalizados.
- Al abrir una aplicación histórica, el informe nativo de CAUMAX requiere volver a calcular las variables intermedias. Una MCO que necesite un nuevo ajuste queda pendiente tras cambiar de terreno.
- Para consultar la superficie de una clase del Po interno debe estar abierto el análisis. Los mapas base sin datos hidrológicos consultables quedan fuera de la ficha.
