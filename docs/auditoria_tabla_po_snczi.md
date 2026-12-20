# Auditoría numérica de P₀ histórico SNCZI y 5.2-IC consolidada
Fecha: 20/12/2026. Base de trabajo: main 17ae361feb665573116e1be575caea1071ac7b6d (1.0.261).

## Fuentes, método y resultado
- [MITECO, Guía metodológica SNCZI, Anejo II, Tabla 2, pp. impresas 290–294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf#page=274), páginas PDF 274–278. Se recuperó la tabla textual completa: 38 + 37 + 27 + 36 + 40 = 178 filas. Transcripción de los cuatro valores enteros de cada fila a fixture `tests/fixtures/snczi_po_historico.csv`, que conserva página, código impreso, identificador estable del perfil, pendiente y laboreo. Los valores se extrajeron antes de comparar con el motor, no del motor.
- [Ministerio de Transportes, 5.2-IC consolidada, tabla 2.3, pp. impresas 16–23](https://cdn.mitma.gob.es/portal-web-drupal/carreteras/52ic_fom2982016_err_fom1852017_res180326_consolidado.pdf#page=29), páginas PDF 29–36, `tests/fixtures/ic52_po_consolidada.csv`, 177 filas. El cotejo usa código y denominación, incluyendo subtipos homónimos, pendiente y R/N; no se igualan solo por código ni por coincidencia numérica.
- Resultado: **178/178 filas, 712/712 valores del SNCZI histórico coinciden con el motor**, 172 bandas normalizadas comunes con los mismos valores en ambas publicaciones (688 valores). Los otros seis registros históricos y cinco modernos no tienen el mismo perfil/banda. No constituye homologación SIOSE–CLC ni validación hidrológica empírica. La matriz conserva ambos conjuntos de datos separados.
- La auditoría se refiere al texto tabular oficial recuperado; no se ha contrastado la imagen de cada signo de las páginas impresas. No hay modificación de los valores del motor.

## Diferencias y actuación
| Perfil | SNCZI (A/B/C/D mm) | 5.2-IC consolidada (A/B/C/D mm) |
|---|---|---|
| 21100 viveros, sin pendiente histórica | 0/0/0/0 | <3%: 75/34/19/14; ≥3%: 62/28/15/10 |
| 21220 otras zonas de irrigación | 0/0/0/0 | <3% 47/25/16/13; ≥3% R 37/20/12/9; ≥3% N 42/23/14/11 |
| 24100 asociación anual/permanente genérica | <3% 66/29/15/10; ≥3% 39/20/12/8 | Sin fila genérica; 24110 secano y 24120 regadío conservados |
| 51210 / 51220 variantes de almacenamiento | 0/0/0/0 en ambas | Sin las variantes explícitas; códigos principales conservados |
| 33230 coladas lávicas, 41100 humedales, 51220 embalses | Corrección documentada de cuatro filas impresas: 22230 (<3%), 41000 y 51120 (dos embalses) | Códigos 33230, 41100, 51220 correctos; valores coinciden |

La nota de la 5.2-IC en 21220 establece la ponderación según la superficie realmente cubierta, con umbral cero para dicha fracción. No asignar cero al recinto completo sin prueba; no interpretar el cero histórico como medida de infiltración, caudal generado o ausencia de almacenamiento. El 51120 de entrada debe seguir significando canal artificial; no se crean alias automáticos para 22230 o 41000. Diez filas de la p. 293 tienen signo >3% y su complementaria <3%; el motor conserva el criterio operativo ≥3% de la 5.2-IC para cubrir exactamente 3%. Es una convención explícita ya implementada, no corrección numérica de la tabla.

## WFS 122 y 220: evidencia y límites
WFS 122 identifica instalación forestal, no necesariamente vivero de secano y nunca solo por CLC 211. Perfil 12100 inicial provisional; 21100-viveros requiere justificación. WFS 220 exige revisión obligatoria. Para cubierta protegida, identificar geometría, material, superficie efectivamente cubierta, recogida, derivación de escorrentía y fecha, además de cultivo; no inferir estas variables del WMS. No convertir la nota de una fuente auxiliar en prueba de atributo: son condiciones a comprobar por usuario.

- Comisión Europea, EIP-AGRI, *Circular horticulture: Water* (2019), [p. 7 PDF](https://ec.europa.eu/eip/agriculture/sites/default/files/fg27_mini-paper_water_2019_en.pdf#page=7): diversidad de captación y almacenamiento y dificultad de captación en cubiertas planas de Almería. No acredita la fracción ni drenaje de una parcela concreta en 2017.
- Pitton et al., 2022, [DOI 10.17660/ActaHortic.2022.1335.82](https://doi.org/10.17660/ActaHortic.2022.1335.82): vivero californiano con zonas de producción revestidas y canales, mediciones de riego 2016–2017. No trasladar estimaciones de riego a pérdidas iniciales por lluvia.
- USDA ARS, [ensayo de producción en contenedores](https://www.ars.usda.gov/research/publications/publication/?seqNo115=161449): densidades, riego y episodios acumulados durante semanas; el trabajo informa mecanismos dependientes de manejo y estación, no calibra P₀ de evento en España.

Ilustración sintética (no una cuenca): si en el 60% de una unidad la cubierta protegida admite P₀ histórico cero y el 40% restante es 21210, el promedio tabulado es 18,8/10/6,4/5,2 mm a 2%; a 3% y 4%, 14,8/8/4,8/3,6 mm con R y 16,8/9,2/5,6/4,4 con N. Con 100% cero se subestimaría el umbral medio en esos mismos valores; no representa la generación conectada de escorrentía. No introducir fracciones no observadas.

## Regresión y continuación
Tres nuevas pruebas: las 178 filas completas frente a motor; correcciones de códigos sin alias peligrosos; separación exhaustiva de discrepancias 5.2-IC. Las filas fuente son un registro de auditoría, no una segunda tabla de cálculo. Mantener el código histórico y uso supervisado en ambos diálogos. Las matrices no confunden correspondencia de perfil con identificación exacta de cobertura. Siguiente: comprobación de la evidencia SIGPAC/parcelas históricas para distinguir regadío declarado de regadío efectivo, y revisión de decisiones de cero para subáreas, sin contraste con cuencas reales/MITECO.
