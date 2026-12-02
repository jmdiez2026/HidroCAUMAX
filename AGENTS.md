# HidroCAUMAX

## Diálogos de análisis de cuenca

- Aplica por defecto cada cambio de un componente común en los dos diálogos de análisis de cuenca, IC-5.2 del Método Racional y SNZI de capas de caudales máximos. Sigue cualquier excepción que indique el usuario.
- Implementa el cambio en el componente compartido. Si el mismo control o flujo existe por duplicado, comprueba los dos accesos y aplica el cambio en ambos.
- Limita los cambios de los componentes propios de un método al diálogo correspondiente. Conserva el contexto de cada consulta, sus resultados y los cálculos nativos.
- Verifica una modificación de un componente común en los dos accesos antes de publicar.
