# Seguimiento técnico — 16 de diciembre de 2026

## Requisitos confirmados por JM

- Buffer de 20 m para MDT de 2 × 2 m (descartados 25 m).
- Buffer de 10 m para resolución inferior a 2 m. Recuperar los criterios de resoluciones superiores y confirmar el tipo de buffer antes de modificarlo.
- Clasificación automática de la probabilidad de zona quemada en imágenes satelitales, seguida de supervisión y corrección manual por JM. No confundir probabilidad de zona quemada con severidad dNBR. No presentar categorías como probabilidades estadísticas calibradas sin validación.
- Cuando la Vista 3D a 5 × 5 m exceda 8192 píxeles por lado o 20 millones de celdas, indicar al usuario que seleccione un tamaño de celda mayor de 5 × 5 m.
- Aplicar y verificar cambios comunes en IC-5.2 y SNCZI según AGENTS.md.

## Estado y propuestas de implementación

- Aviso Vista 3D modificado en commit 5478e3e06b2f8d6c981083fdf91a83722536c6ea, en esta rama. El visor todavía fija el paso a 5 m; adaptar para admitir 25 m sin alterar el MDT hidrológico. Pruebas pendientes.
- Buffers: localizada función _clip_buffer_metres de basin_dialog.py; actualmente usa 1000 m para 500 m y 500 m para MDT mejorado. P0 interno tiene control independiente. Confirmar alcance antes de cambiar. Sin implementación ni pruebas.
- Satélite: NBR Sentinel-2 y lectura cronológica dNBR existentes; guía contiene intervalos orientativos FIREMON de severidad. No equivalen a probabilidad de zona quemada. Propuesta de categorías: muy alta, alta, media, baja y muy baja. Conservar clasificación automática y versión corregida, con trazabilidad; superficies por clase e intersección con cuenca como propuestas. Algoritmo y umbrales de probabilidad pendientes de recuperar/confirmar. Sin implementación ni pruebas.

## Contexto pendiente

La conversación de voz del 16/12/2026 a partir de las 13:00 no está disponible en este chat. Este registro recoge solamente acuerdos recuperados y propuestas explícitamente diferenciadas; no garantiza que contenga todos los requisitos de aquella conversación. No publicar ni fusionar cambios sin verificar ambos diálogos.
