# Aguacero Bloques: cálculo y procedencia

La pestaña del análisis IC-5.2 toma una instantánea de los cuatro valores actuales
del Método racional: `txtArea` (km²), `txtRainfall` (Pd, mm),
`txtConcentrationTime` (Tc(L), h) y `txtI1Id` (factor de torrencialidad).
El periodo de retorno acompaña a la instantánea como información de procedencia.
En este flujo no se sustituye Pd por otra estimación de la pestaña de lluvias,
y el aguacero no cambia el cálculo nativo ni sus campos.

En **SNCZI**, la misma pestaña toma A y Tc(L) de la morfología de la cuenca
activa, I1/Id de su resultado de torrencialidad y Pd(T) de **Lluvias Máximas**
para el período actualmente consultado en **Caudales Máximos**. Se reutilizan
los estadísticos de lluvia y su interpolación por celda, con la misma opción
de extrapolación. Los cambios de período, MDT, cuenca o resultados de los
rásteres de lluvia e I1/Id actualizan el aguacero. Durante la actualización se
retira el resultado anterior hasta que las entradas correspondan a la cuenca
activa; un dato ausente se conserva como ausente.

## IDF genérica

Se utiliza la rama **Fa** de los apartados 2.2.2.1–2.2.2.4 de la
[Norma 5.2-IC](https://www.boe.es/eli/es/o/2016/02/15/fom298/dof/spa/pdf).
Con A en km², Pd en mm, t en horas y K = I1/Id:

\[
K_A = \begin{cases}1 & A\leq 1\\1-\log_{10}(A)/15 & A>1\end{cases},
\qquad I_d=\frac{P_d K_A}{24},
\]

\[
F_a(t)=K^{3.5287-2.5287t^{0.1}},\qquad
I(t)=I_d F_a(t),\qquad P(t)=I(t)t.
\]

KA se aplica **una sola vez** a Pd sin corregir (`txtRainfall` en IC-5.2;
media espacial Pd(T) en SNCZI). Se conservan
los coeficientes decimales publicados y no se fuerza artificialmente P(24 h)=Pd.
Sin una IDF observada no se determina Fb ni se evalúa max(Fa,Fb); la salida se
identifica como IDF genérica. No se añade otro factor regional ni un
multiplicador de cambio climático.

## Duración y reparto de bloques

La duración del aguacero se selecciona con **Duración (h)**. La opción inicial
**Tc** utiliza el tiempo de concentración actual: D=60×Tc(L), en minutos.
**Otra (h)** permite escribir una duración distinta; al seleccionarla se
inicializa con el Tc vigente y sus flechas avanzan o retroceden un minuto
(1/60 h). Esta duración manual se conserva cuando cambia el Tc de la cuenca.

Siempre se cumple **D=N×Δt**. N comienza en 10. Cambiar N recalcula Δt=D/N;
al introducir otro intervalo se elige el número entero de bloques más próximo
y se vuelve a resolver Δt=D/N, conservando exactamente la duración seleccionada.
El cálculo usa la precisión interna, no el intervalo redondeado en pantalla.
Las configuraciones antiguas se recuperan como **Otra (h)** con su duración
original N×Δt, sin alterar un aguacero guardado.

En SNCZI, el icono junto a **Duración (h)** informa, al pasar el ratón o
pulsarlo: «Para cuencas de tamaño >50 km² el escenario D=Tc no necesariamente
es el más desfavorable como ocurre en el Método Racional.» Es un aviso
informativo y la duración inicial sigue siendo Tc.

Tc también se conserva como punto de referencia en la curva y se evalúa I(Tc).
Las muestras de tabla incluyen los tiempos estándar
5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 360, 720 y 1440 min, más Δt, D y Tc.

Se forman los incrementos ΔPi=P(iΔt)−P((i−1)Δt), con P(0)=0. Los cinco
patrones no uniformes son permutaciones de estos incrementos. El patrón uniforme
asigna P(D)/N a cada intervalo. La intensidad de un bloque es ΔPi/(Δt/60).

| Patrón | Colocación |
| --- | --- |
| Máximo central | Máximo en ⌊N/2⌋ + 1. Los incrementos restantes se colocan de mayor a menor, primero antes y luego después del máximo a cada distancia. |
| Máximo al 25 % | Máximo en ceil(N/4); el segundo bloque va hacia el lado con más posiciones libres y después se alterna. |
| Máximo al 75 % | Máximo en ceil(3N/4), con la misma regla de alternancia. |
| Máximo al inicio | Incrementos de mayor a menor. |
| Máximo al final | Incrementos de menor a mayor. |
| Uniforme | La misma precipitación en todos los intervalos. |

Los índices anteriores empiezan en 1. En caso de empate entre incrementos se
mantiene como desempate su índice original. El acumulado se suma con compensación
numérica y se comprueba que la suma de bloques conserva P(D) con tolerancia
relativa 10⁻¹². No se redondean los resultados internos ni se recortan a cero
incrementos negativos: una IDF no creciente genera un error explícito.

## Dominio y reproducción

Se requieren A>0, Pd>0, 0<Tc≤24 h e I1/Id≥1, todos finitos. N es entero
entre 1 y 1440; Δt>0 y D≤24 h. Si se aporta el periodo de retorno, debe ser
finito y mayor que un año. El motor es Python puro y no necesita QGIS ni red.

La fórmula y los patrones se basan en
[design_rainfall_core.js de HidroMet-ESP](https://github.com/jmdiez2026/Hidromet-ESP/blob/775a79e59786e5466a48d1abfe8a416549c3d8cc/streamlit_app/design_rainfall_core.js),
revisión `775a79e59786e5466a48d1abfe8a416549c3d8cc`.
Para un número par de bloques, HidroCAUMAX sitúa el máximo en el segundo
de los dos intervalos centrales. Con A=1 km², Pd=80,4 mm, Tc=5,1 h,
I1/Id=9 y seis bloques de 51 min, el orden es 6, 4, 2, 1, 3, 5.
Las láminas son 3,58 · 5,16 · 9,84 · 28,03 · 6,70 · 4,22 mm.
La reducción areal, opcional en aquella aplicación, se aplica aquí a partir del
área nativa. No se incorporan sus consultas de mapas ni su ajuste climático.
`tests/test_storm_blocks.py` contrasta referencias numéricas del motor original,
los seis patrones, los casos par/impar y la conservación de masa.

Ejemplo de referencia: A=3 km², Pd=84,32 mm, Tc=0,5 h, I1/Id=10, N=5 y
Δt=6 min. Se obtiene P(D)=25,11830254314708 mm e I(D)=50,23660508629416 mm/h.
El orden central de los incrementos es 4, 2, 1, 3, 5. En modo **Otra (h)**,
modificar Tc sin cambiar D, N ni los restantes datos cambia su marcador IDF,
conservando el aguacero. En modo **Tc**, el cambio actualiza también D y Δt.

## Presentación

Duración, Número de bloques, Duración de cada bloque y Patrón de distribución
temporal comparten una fila compacta. La curva IDF y el **Pluviograma Sintético**
se presentan en vertical y sus gráficas tienen el 80 % de la altura anterior.
Las tablas **Valores del pluviograma** y **Valores de la curva IDF** aparecen
debajo de los gráficos, plegadas inicialmente.

**Tipo gráfico** permite elegir **Pluviograma (mm)** o **Hietograma (mm/h)**,
junto a **Etiquetas** y **Acumulada**. Las gráficas conservan ampliación,
desplazamiento y doble clic para recuperar la vista. **Exportar Aguacero e IDF**
guarda los datos y las dos gráficas en los formatos existentes; el plegado de
las tablas no elimina sus valores ni limita su exportación.
