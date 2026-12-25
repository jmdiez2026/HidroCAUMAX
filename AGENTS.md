# HidroCAUMAX

## Diálogos de análisis de cuenca

- Aplica por defecto cada cambio de un componente común en los dos diálogos de análisis de cuenca, IC-5.2 del Método Racional y SNZI de capas de caudales máximos. Sigue cualquier excepción que indique el usuario.
- Implementa el cambio en el componente compartido. Si el mismo control o flujo existe por duplicado, comprueba los dos accesos y aplica el cambio en ambos.
- Limita los cambios de los componentes propios de un método al diálogo correspondiente. Conserva el contexto de cada consulta, sus resultados y los cálculos nativos.
- Verifica una modificación de un componente común en los dos accesos antes de publicar.

## Manual de usuario

- Cuando cambies una función, un control o el contenido de un proyecto, actualiza en el mismo cambio los pasos y ejemplos afectados en `scripts/build_manual.py` o `scripts/manual_*.py`. Revisa las capturas de `scripts/manual_assets/` y la edición, revisión y fecha de la portada.
- Genera la ayuda con `python scripts/build_manual.py`. Comprueba las páginas modificadas, el índice y los enlaces del visor con `tests/test_manual_dialog.py` en QGIS. Antes de distribuir el complemento, verifica que el PDF, las vistas PNG y `pages.json` corresponden a esa generación.

## Publicación en GitHub

- Publica los cambios solicitados para HidroCAUMAX en el repositorio `jmdiez2026/HidroCAUMAX` cuando estén validados. Si el cambio se instala en QGIS, usa la publicación del complemento y comprueba el índice que consulta «Actualizar». Sigue cualquier excepción que indique el usuario.
- Para cada actualización validada del complemento, incrementa la revisión de `src/caumax_consulta/metadata.txt` y publica en `main` para activar GitHub Actions. Deja que ese proceso genere y publique el paquete para QGIS. Omite la generación y entrega local del ZIP salvo petición expresa del usuario.
