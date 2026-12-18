# Escrutinio de generación de P₀ interno CLC y SIOSE AR — 1.0.194

## Método de cálculo reproducible

1. La malla de salida conserva exactamente la alineación, origen, CRS métrico y
   resolución del MDT activo. Se rechaza un MDT incompatible con la divisoria.
2. El grupo hidrológico se obtiene según el criterio activo: HYSOGs por vecino
   más próximo (grupos duales D en condición no drenada) o IGME por centro de
   celda. La equivalencia IGME A–D no se recalibra aquí. Para celdas parciales
   cuyo centro está fuera de la máscara y por eso no recibe grupo IGME, se
   recupera el grupo de mayor superficie únicamente con cobertura completa,
   sin solapes y sin empate. Un centro interior no clasificado permanece así.
3. La pendiente local se obtiene del MDT con ventana Horn 3×3 y halo real.
   El 3 % pertenece al tramo superior de la tabla. No se asignan umbrales
   dependientes de pendiente si no hay elevaciones suficientes.
4. En ambos usos del suelo (CLC y SIOSE), se asigna el perfil SNCZI para
   **todas las resoluciones**, calculando intersecciones exactas en celdas
   atravesadas por límites de clases o de la divisoria. Las interiores se
   rasterizan directamente. Así un uso estrecho no desaparece aunque no
   contenga ningún centro de celda. Se conserva la geometría de cada parte.
5. Para SIOSE se ponderan también las fracciones declaradas del mosaico
   original. Las evidencias auxiliares de la versión anterior no inventan
   fracciones, ni sustituyen un uso confirmado. Esta ponderación representa
   composición pero no ubicación espacial desconocida de los componentes.
6. Cada celda con cobertura válida tiene P₀ = suma de los P₀ de los usos por
   sus respectivas fracciones de superficie dentro de la máscara original.
   No se extrapolan valores de una parte conocida a una parte sin datos.
   Duplicados de una clase se unen; solapes positivos entre clases
   incompatibles se rechazan incluso si coinciden numéricamente con huecos.
7. La media de cuenca sólo pondera áreas reales de intersección con la
   divisoria. El buffer opcional es sólo contexto: se calcula en celdas
   exteriores con cobertura completa dentro del buffer y no participa en
   estadísticas. Por diseño, las celdas que cortan la divisoria conservan su
   P₀ de la parte interior tanto con buffer como sin buffer.
8. Se verifica la conservación de superficie y momento P₀×superficie entre
   tabla de clases, áreas válidas y malla. NoData no equivale a P₀=0;
   los ceros de la tabla se preservan. El GeoTIFF almacena Float32, de modo
   que su media numérica puede diferir en el redondeo de almacenamiento.
   La malla de índices y las fracciones permiten reproducir los resultados
   y las ediciones posteriores.

## Diferencia con la norma 5.2-IC

Se mantiene la tabla histórica SNCZI acordada (Guía metodológica, Anejo II,
tabla 2) y no se cambia silenciosamente la versión normativa. En ella los
perfiles de viveros (21100) y otras zonas de irrigación (21220) del motor
existente tienen 0 mm. La resolución BOE-A-2018-7489, de 26 de marzo de
2018, actualiza ambos perfiles en el marco de la 5.2-IC. Además establece
un tratamiento ponderado específico para la superficie cubierta de
invernadero. El resultado avisa cuando las clases discrepantes intervienen.
No procede usar 0 mm generalizadamente para viveros o zonas de irrigación
si el marco de cálculo es la 5.2-IC actualizada. La elección de cambiar
la tabla de referencia debe ser explícita y requeriría actualizar también
la matriz de equivalencias y controles asociados.

Referencia oficial: https://www.boe.es/buscar/doc.php?id=BOE-A-2018-7489

## Ensayos

`tests/test_po_precision.py`: igualdad entre CLC y SIOSE si representan los
mismos usos, mallas 500/25/5/2/0,5 m, franjas subpíxel, mosaico SIOSE anidado
en un cruce espacial, conservación del buffer, duplicados, solape con
hueco compensatorio, separación NoData/0 mm, cuatro grupos y pendiente a
ambos lados del 3 %, bordes parciales IGME y aviso normativo. Se contrastan
media directa del GeoTIFF, tabla y recálculo del índice de clases.

La mayor precisión geométrica no convierte las clases HYSOGs/IGME, el
laboreo supuesto ni las equivalencias de uso sin atributos decisivos en
observaciones de campo. Se mantienen los controles de revisión SIOSE.
La validación empírica de cuencas reales y el contraste con MITECO quedan
fuera de esta fase, al igual que una prueba de descarga WFS en vivo.
