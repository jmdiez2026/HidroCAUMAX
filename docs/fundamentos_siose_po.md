# Cálculo de P₀ con SIOSE AR: método y equivalencias

**Versión 1.0.193 · 18/12/2026.**

La etapa [refinamiento automático por evidencias web](refinamiento_siose_web.md) utiliza CLC2018, SIGPAC Cultivo Declarado y FCCARB del MFE25 para acotar alternativas compatibles por polígono homogéneo; no reemplaza la geometría SIOSE ni traslada automáticamente atributos de fecha distinta como datos observados de 2017.

El WMS de ocupación del suelo se emplea para visualización. Para calcular P₀ se consulta el WFS INSPIRE oficial del IGN, que entrega geometrías y porcentajes del mosaico de SIOSE AR 2017 con nomenclatura CODIIGE. No es necesario descargar el GeoPackage provincial. La nomenclatura nativa de SIOSE contiene atributos que no se recuperan necesariamente de CODIIGE: las correspondencias nativas de la matriz son alternativas compatibles, no códigos observados.

## Catálogo de trabajo

| Estado de las clases WFS | Número |
|---|---:|
| Perfil P₀ idéntico entre las alternativas catalogadas | 18 |
| Propuesta provisional: alternativas con distinto P₀ | 26 |
| Supervisión obligatoria | 2 |
| Total | 46 |

Se documentan 178 reglas alternativas SNCZI y 62 clases SIOSE nativas. Las clases 220 (invernaderos), 353 (incendios) y cualquier código desconocido requieren una decisión del usuario. Las demás propuestas no se consideran aprobadas hasta que haya una decisión expresa. «Estable» significa que las alternativas catalogadas comparten el perfil P₀; no es una equivalencia oficial ni una garantía de exactitud temática. La tabla permite examinar los criterios de pendiente, laboreo y grupo hidrológico aplicables.

El motor combina polígonos, porcentajes de cobertura, MDT y grupos hidrológicos seleccionados (HYSOGs o IGME experimental). En los mosaicos se asume que las fracciones declaradas son representativas del reparto del polígono, sin deducir la localización exacta de cada componente. Recortar y rasterizar a una malla más fina no aumenta por sí solo el detalle temático de SIOSE ni de las fuentes de grupos hidrológicos. Se calcula el P₀ medio sobre la superficie válida dentro de la divisoria; las decisiones, la cobertura y los avisos deben acompañar el resultado. La alternativa [IGME](fundamentos_grupos_hidrologicos.md) no está calibrada para infiltración superficial.

## Comprobaciones y límites

- Una muestra archivada de una consulta real del WFS, cercana a X=345870, Y=4718200 (ETRS89 / UTM 30N), cubre los 10.000 m² del área de prueba con siete polígonos intersectados sin solapes.
- Mezcla sintética de 60 % coníferas y 40 % cereal llano, grupo C: P₀ = 0,60 × 31 + 0,40 × 14 = 24,2 mm.
- Se ha comprobado el cálculo y la regeneración a 5 m desde un proyecto portable con datos WFS previamente archivados, sin conexión.
- Queda pendiente el contraste hidrológico con cuencas reales y el ráster MITECO, así como la validación temática independiente de las equivalencias provisionales. Las comprobaciones técnicas no sustituyen esa validación.

## Matrices y referencias

- [Revisión por clase, criterios de elección y rangos de P₀](validacion_equivalencias_siose_wfs.md)

- [HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.xlsx)
- [HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf](HidroCAUMAX_Equivalencias_SIOSE_WFS_v3.pdf)
- [IGN · WFS INSPIRE Ocupación del suelo](https://servicios.idee.es/wfs-inspire/ocupacion-suelo)
- [IDEE · Guía de transformación CODIIGE-CT v2.4 (2018), anexo B](https://www.idee.es/resources/documentos/Guia_transformacion_CODIIGE-CT.pdf)
- [IGN · SIOSE AR: tablas de coberturas, usos y atributos](https://www.siose.es/documents/d/guest/tablas_coberturas_usos_atributos)
- [MITECO · Guía SNCZI, anejo II, tabla 2, pp. 290–294](https://www.miteco.gob.es/content/dam/miteco/es/agua/publicaciones/guia_snczi_baja_optimizada_tcm30-422920.pdf)
- [Norma 5.2-IC Drenaje superficial](https://www.boe.es/eli/es/o/2016/02/15/fom298/dof/spa/pdf)
