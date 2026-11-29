# HidroCAUMAX 1.0.39 — apertura inteligente de proyectos

## Cambios realizados

- El botón «Abrir proyecto» selecciona JSON de `C:\HidroCAUMAX` y reconoce el método por `query.source_kind`, no por la carpeta ni el nombre.
- Para SNCZI recupera datos en el diálogo nativo «Consulta de capas de caudales máximos» y abre el análisis de cuenca guardado.
- Para IC-5.2 recupera los campos conocidos en el diálogo nativo «Método racional» y el análisis completo de cuenca, sin suplantar resultados de cálculo nativo.
- Evita abrir sobre diálogos nativos ocupados, impide mezclas entre métodos y conserva `.hidrocuenca`.
- El botón interno «Abrir Consulta / Abrir Aplicación» rechaza documentos de método distinto.
- «Guardar CUENCA completa» ya no escribe en la carpeta obsoleta Proyectos.
- Manual PDF y vistas previas actualizados, con fuente reproducible `scripts/build_manual.py`.

## Validación automatizada

- 21 pruebas unitarias de clasificación y recuperación, 1 prueba de Qt/PyQGIS offscreen, prueba de instalación en Windows y generación/verificación de ZIP/EXE con SHA-256 en GitHub Actions.
- La prueba de Qt/PyQGIS usa un diálogo modal de CAUMAX simulado; no equivale a una sesión de CAUMAX con los rásteres originales.
- La publicación de la versión final depende del resultado de CI. Antes de validar en un equipo de explotación, realizar copia de seguridad de las aplicaciones y resultados de `C:\HidroCAUMAX`.

## Comprobaciones de aceptación pendientes en el equipo del usuario

1. Abrir un JSON real SNCZI, comprobar punto, período, caudal y datos de cuenca.
2. Abrir un JSON real IC-5.2, comprobar punto, parámetros persistidos y recalcular solo cuando se solicite.
3. Guardar y abrir en ambas carpetas, probar JSON histórico y JSON malformado.
4. Confirmar que las exportaciones P0, Pd-T, SHP y D8 mantienen geometría, rutas, nombres y estilos.
5. Revisar PDF completo desde Ayuda dentro de QGIS/Windows, con sus 16 páginas.
6. Verificar instalación, actualización, limpieza y desinstalación sin afectar datos del usuario.

## Compatibilidad

La edición no modifica el complemento CAUMAX original, sus rásteres ni TauDEM. No se realizará un recálculo hidrológico al recuperar una instantánea del proyecto.
