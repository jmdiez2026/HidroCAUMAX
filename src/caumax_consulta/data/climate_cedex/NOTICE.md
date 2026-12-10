# Capas CEDEX incorporadas para Ccc

Origen: Centro de Estudios Hidrográficos del CEDEX, estudio «Impacto del cambio
climático en las precipitaciones máximas en España» (2021, adenda 2022,
actualización 2024). Descargadas del catálogo público oficial el 10/12/2026.

- Catálogo: https://ceh.cedex.es/web/Imp_CClimatico_Pmax.htm
- T=10/100/500: https://ceh.cedex.es/web/Imp_SQRT_R_meanrelc_sig010_M4500.asp
- T=1000: https://ceh.cedex.es/web/Imp_SQRT_R_meanrelc_sig010_M4500_adenda.asp
- Aviso del titular: https://www.cedex.es/aviso-legal

Se incorporan únicamente los mapas numéricos de tasas porcentuales medias
significativas SQRT-R (alfa 0,10, M4500), para RCP4.5/RCP8.5, los horizontes
2011–2040/2041–2070/2071–2100 y T=10/100/500/1000 años: 24 combinaciones.
No se sustituyen por tasas medias no significativas ni percentiles.

Los GeoTIFF usan compresión DEFLATE sin pérdida. La preparación verificó
igualdad bit a bit con los valores Float32 leídos por GDAL de los ASCII
originales, además de máscara NoData, rejilla y CRS. También contrastó la
lectura GDAL con los números de los ASCII (incluida su coma decimal). No se
ha interpolado, remuestreado ni modificado ningún valor durante la conversión.
Cada Ccc se calcula después con las fórmulas del complemento y la cuenca real.

`catalogue.json` registra URLs, SHA-256, tamaños y geometría. `source_metadata`
conserva los PRJ y metadatos XML originales, incluidas sus fechas y procedencia.
El script `scripts/prepare_climate_cedex.py` permite repetir la conversión a
partir de los originales. Las capas faltantes o alteradas producen un error;
el cálculo no depende de la red ni reemplaza datos ausentes por Ccc=1.

Los documentos de origen consultados no incluyen una licencia específica
Creative Commons; no se les atribuye ninguna. Se conserva la titularidad y
se remite al aviso del CEDEX para sus condiciones de uso y reutilización.
Esta incorporación no implica participación, patrocinio o aprobación de
HidroCAUMAX por CEDEX. Los informes y documentos del estudio no se reproducen.
