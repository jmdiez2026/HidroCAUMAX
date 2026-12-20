# SIOSE AR 2017 y umbral de escorrentía

## Cuándo revisar el riego

El [WFS de ocupación del suelo del IGN](https://www.idee.es/csw-codsi-idee/srv/api/records/spaignwfs_ocupacion-suelo) ofrece SIOSE AR 2017 con la nomenclatura CODIIGE. La [colección de cultivo declarado de SIGPAC](https://sigpac-hubcloud.es/ogcapi/collections/cultivo_declarado) corresponde a la campaña en uso. El año de consulta puede diferir del año del expediente.

HidroCAUMAX lee el año del expediente en `exp_ano` y el régimen declarado en `parc_sistexp`, según la [descripción de los campos de SIGPAC](https://sigpac-hubcloud.es/html/mvt/descServicio.html). La S identifica secano y la R regadío. El coeficiente de regadío del recinto expresa su capacidad potencial. Para comprobar si una parcela se regó se necesita evidencia del aporte de agua en la campaña estudiada, como explica el [informe de regadíos de ESYRCE](https://www.mapa.gob.es/dam/mapa/contenido/estadisticas/temas/estadisticas-agrarias/2.agricultura/1.-encuesta-sobre-superficies-y-rendimientos-de-cultivos--esyrce/informes-sectoriales/regadios2024.pdf).

| Indicio en un polígono de cultivo herbáceo CODIIGE 210 | Propuesta de HidroCAUMAX |
|---|---|
| Solo declaración S o R, incluida la campaña 2017 | Conserva la hipótesis inicial de la tabla y muestra el régimen declarado para revisión. |
| CLC2018 y declaración compatibles | Conserva la hipótesis inicial y muestra las alternativas compatibles como indicios. Riego permanente, cultivo, estado y laboreo requieren comprobación por separado; toda alternativa requiere una nota documentada. |
| Declaración y familia CLC incompatibles | Informa del conflicto y mantiene la hipótesis inicial. |
| Elección manual justificada en la misma cobertura | Conserva la elección vinculada al inventario revisado. |

El cruce automático exige una coincidencia espacial mínima del 98 % en un polígono de una sola cubierta. Las superficies solapadas se comprueban antes de sumar. La ausencia de una declaración no implica secano. Para documentar otra decisión, selecciona **Ajustar uso** e indica el cultivo, el régimen observado, la fecha y la fuente.

## Qué superficie recibe P₀ cero

El indicador de **Ajustar uso** suma las superficies de las cubiertas con 0 mm para los cuatro grupos hidrológicos en ambas bandas de pendiente. Utiliza los porcentajes declarados dentro de la cuenca y excluye la franja exterior. La superficie queda registrada en `zero_profile_area_m2` del fichero de equivalencias. La asignación de invernadero y vivero requiere justificación. Cuando falta parte del reparto de un polígono, se detiene el cálculo para que se revise el dato.

Por ejemplo, en una hectárea con 60 % de cubierta justificada como 21220 y 40 % de 21210-R, se contabilizan 0,60 ha a 0 mm. Con pendiente inferior al 3 %, la media ponderada es 18,8 mm en A, 10 mm en B, 6,4 mm en C y 5,2 mm en D. El porcentaje por sí solo no localiza cada componente dentro del polígono. Se conserva la [tabla histórica auditada](auditoria_tabla_po_snczi.md).

## Descarga y cálculo

Si el servicio reduce su capacidad, el complemento reintenta la misma posición con menos objetos. Después de tres páginas completas con continuación, prueba a duplicar el tamaño de la siguiente petición hasta un máximo de 50. Si la ampliación da error, espacia los intentos. **Reintentar P₀** reutiliza páginas verificadas. Una página repetida, un salto de posición o una cobertura insuficiente impiden presentar un resultado completo.

El cálculo conserva la intersección exacta de parcelas y celdas. A partir de 2.048 parcelas, cuando el proveedor admite lectura aleatoria y la malla está orientada al norte, agrupa la búsqueda de candidatos en bloques de 8 × 8 celdas. En un ensayo sintético con 49 km², 4.900 parcelas y 78.400 celdas de 25 m, la preparación y la clasificación espacial pasaron de 22,14 a 11,94 segundos. Coincidieron los códigos y las fracciones celda por celda. La medición excluye la red, no representa la duración total de un estudio ni acredita la precisión hidrológica en campo.
