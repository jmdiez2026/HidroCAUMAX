# Registro acumulativo de equivalencias y controles SIOSE

## 18/12/2026 · v1.0.200 · CODIIGE 210 y 312 en mosaicos superpuestos

Continuación de [validación v3](validacion_equivalencias_siose_wfs.md) y [refinamiento web](refinamiento_siose_web.md). No se altera la matriz ni sus exportaciones. Esta intervención modifica el control geométrico anterior al cálculo, sin validar empíricamente P₀.

### Decisiones

- Se conservan las fracciones declaradas por unidad [INSPIRE LC, LandCoverValue](https://inspire-mif.github.io/technical-guidelines/data/lc/dataspecification_lc.pdf#page=73). No indican dónde está cada componente dentro del polígono. Una intersección entre dos unidades distintas no constituye un mosaico declarado. No se utilizan colores WMS.
- Correspondencia semántica según [CODIIGE, anexo B](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf) y [catálogo nativo IGN](https://www.siose.es/documents/d/guest/tablas_coberturas_usos_atributos). El 210 herbáceo tiene homónimo nativo 210. El 312 web de coníferas se relaciona con 316 nativo. El 312 nativo designa frondosas caducifolias. Ninguna identidad de etiqueta recupera atributos perdidos.
- **Condicionada, 210.** [CLC 211](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-211.html) admite riego esporádico de apoyo. No basta la presencia de equipos para imponer 21210. Sin régimen, cultivo o laboreo acreditados se mantiene la hipótesis provisional visible. No inferir N o R de la pendiente.
- **Condicionada, 312.** [CLC 312](https://land.copernicus.eu/content/corine-land-cover-nomenclature-guidelines/html/index-clc-312.html) considera densidad de copa superior al 30 % o al menos 500 pies/ha y dominancia de coníferas superior al 75 %. El porcentaje del componente no mide fracción de cabida cubierta. 31200, 31210 y 31220 comparten perfil histórico, pero hay que supervisar la transición a 32420 o claras si faltan estructura y estado. No se añade evidencia auxiliar sin fecha, geometría, cobertura y atributo compatibles.
- **Control local, no prescripción oficial.** Igual composición y fecha registrada permiten contar una sola vez la intersección. Si difieren, se sustrae de ambas geometrías. Se comparan los originales incluso en solapes triples. Las celdas incompletas quedan sin dato según la tolerancia de cierre de la malla. La media se pondera por área válida y se informa su fracción del total. Sin área válida no se publica una media.

### Sensibilidad sintética en mm

60 % 31200 + 40 % 21100-cereales-R. Se varía únicamente el segundo perfil a 21210-R. Cálculo por componente con [reglas históricas](../src/caumax_consulta/internal_po_rules.py). No se sustituye la tabla por la 5.2-IC de 2018 ni se extrapolan cambios de viveros o invernaderos a este ejemplo.

|Pendiente|Escenario|A|B|C|D|
|---|---|---:|---:|---:|---:|
|<3 %|Secano|67,6|36,6|24,2|18,6|
|<3 %|Incremento con regadío|5,2|1,6|0,8|0,4|
|≥3 %|Secano|65,6|35,0|22,6|17,0|
|≥3 %|Incremento con regadío|3,2|1,2|0,8|0,4|

### Verificación y continuidad

26 pruebas test_siose*.py y 22 test_po*.py. En PyQGIS, check_siose_wfs_auto.py con duplicado y con --conflict (15/16 celdas válidas a 25 m), check_siose_automatic_mdt.py y check_po_four_sources.py. Datos simulados, sin descarga de la geometría del incidente. Pendiente comprobar la respuesta WFS concreta y documentar por separado 260 frente a 340 cuando coexistan cultivo y regeneración.
