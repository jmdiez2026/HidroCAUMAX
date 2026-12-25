# HidroCAUMAX

## Diálogos de análisis de cuenca

- Hasta nuevo aviso, «Análisis de cuenca» se refiere únicamente al diálogo que abre «Cuenca delineado». Aplica cambios en el Método Racional o en la consulta de máximos cuando el usuario nombre esos accesos.
- Para un cambio solicitado en varios accesos, utiliza el componente compartido y comprueba cada acceso afectado.
- Limita los cambios de los componentes propios de un método al diálogo correspondiente. Conserva el contexto de cada consulta, sus resultados y los cálculos nativos.
- Verifica que los cambios en componentes compartidos respeten el alcance solicitado antes de publicar.

## Encuadre del mapa

- Conserva el centro, la escala, la rotación y el SRC del lienzo de QGIS al seleccionar, resaltar, editar, cargar resultados o abrir una sesión de HidroCAUMAX. El usuario desplaza o encuadra el mapa con controles de navegación explícitos.
- Transforma las coordenadas del clic al SRC de cálculo y las geometrías de presentación al del lienzo. Usa `register_layer` al publicar capas del complemento para preservar también la vista al incorporar la primera capa.

## Manual de usuario

- Cuando cambies una función, un control o el contenido de un proyecto, actualiza en el mismo cambio los pasos y ejemplos afectados en `scripts/build_manual.py` o `scripts/manual_*.py`. Revisa las capturas de `scripts/manual_assets/` y la edición, revisión y fecha de la portada.
- Genera la ayuda con `python scripts/build_manual.py`. Comprueba las páginas modificadas, el índice y los enlaces del visor con `tests/test_manual_dialog.py` en QGIS. Antes de distribuir el complemento, verifica que el PDF, las vistas PNG y `pages.json` corresponden a esa generación.

## Publicación en GitHub

- Publica los cambios solicitados para HidroCAUMAX en el repositorio `jmdiez2026/HidroCAUMAX` cuando estén validados. Si el cambio se instala en QGIS, usa la publicación del complemento y comprueba el índice que consulta «Actualizar». Sigue cualquier excepción que indique el usuario.
- Para cada actualización validada del complemento, incrementa la revisión de `src/caumax_consulta/metadata.txt` y publica en `main` para activar GitHub Actions. Deja que ese proceso genere y publique el paquete para QGIS. Omite la generación y entrega local del ZIP salvo petición expresa del usuario.
