# Aguacero Escorrentía

Séptima pestaña común a IC-5.2 y SNCZI. Transforma los bloques del aguacero
activo sin recalcular la IDF, cambiar el patrón temporal ni modificar CAUMAX.
Las magnitudes son láminas de agua (mm), no caudales.

## Formulación

Hipótesis explícita del SCS-CN clásico: Ia = P0′ = 0,2 S. En milímetros,
S = 5 P0′ y CN equivalente = 25400 / (254 + S).
La escorrentía acumulada E(P) es cero para P ≤ P0′; para P > P0′ es
(P − P0′)² / (P + 4 P0′). La escorrentía incremental es Eᵢ − Eᵢ₋₁.
Cᵢ = ΔEᵢ / ΔPᵢ; C acumulado = Eᵢ / Pᵢ. El último C acumulado es el
coeficiente global. Una división por cero es no definida (—).
No se reinicia la abstracción inicial en cada bloque. Se interpola el
momento de cruce del umbral suponiendo intensidad constante en su bloque.

Referencia: USDA NRCS, National Engineering Handbook, Part 650, capítulo 2,
febrero de 2021, sección 650.0204 (ecuaciones 2-1 a 2-4):
https://directives.nrcs.usda.gov/sites/default/files2/1712930818/31754.pdf

## Procedencia del umbral

- IC-5.2: valor efectivo del campo nativo Umbral de Escorrentía Corregido
  Po′ (mm), nunca P0 bruto ni el C del Método Racional. Una consulta guardada
  lo recupera de las entradas efectivas del resultado aceptado.
- SNCZI: P0 medio de la cuenca y su cobertura; se requiere el factor
  corrector total β = βm × FT aportado explícitamente para la cuenca y T.
  P0′ = P0 × β. No se presupone β=1. La corrección se vincula a cuenca y T
  y puede guardarse con la aplicación.

No se añade otra corrección climática al aguacero: se utiliza exactamente
la lluvia de Aguacero Bloques. Si faltan entradas no se muestran resultados
anteriores. La tabla y las dos gráficas se seleccionan mutuamente por intervalo.
El umbral se muestra en naranja.
