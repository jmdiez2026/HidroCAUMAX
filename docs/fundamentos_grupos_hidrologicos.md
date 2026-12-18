# Grupos hidrológicos del suelo en HidroCAUMAX

**Nota técnica de la versión 1.0.190 (18/12/2026).** Criterios para el cálculo de P₀ de evento; la alternativa IGME es experimental y queda pendiente de contraste.

## Criterios disponibles y alcance

- **HYSOGs250m (predeterminado):** cartografía global que estima el potencial de infiltración mediante propiedades del suelo, profundidad y nivel freático. Los grupos duales se tratan como D cuando no se especifica drenaje artificial. Su resolución nominal no mejora por rasterizarlos a una malla más fina.
- **IGME 1:200.000 (comparación experimental):** se replica la aproximación de [SIOSE2CN](https://github.com/pedroiba94/SIOSE2CN/blob/main/Mod4.py) sobre el [mapa oficial](https://mapas.igme.es/gis/rest/services/Cartografia_Tematica/IGME_Permeabilidad_200/MapServer/0).
  
| Clase cualitativa IGME | Grupo provisional |
|---|---|
| Muy alta / alta | A |
| Media | B |
| Baja | C |
| Muy baja | D |

No se asignan las masas de agua, áreas sin información ni solapes incompatibles a D de forma automática. Esta correspondencia se adopta para comparar resultados, no como una equivalencia física demostrada. Los grupos A–D representan potencial de escorrentía de suelo bajo condiciones húmedas; un mapa litológico/hidrogeológico de acuíferos no necesariamente refleja el horizonte superficial que controla la infiltración durante una tormenta.

## Infiltración final y conductividad hidráulica

El esquema histórico de Musgrave/TR-55 distingue capacidades finales f en mm/h: A >7,62; B entre 3,81 y 7,62; C entre 1,27 y 3,81; D <1,27. Son criterios orientativos de infiltración, diferentes de la clasificación USDA-NRCS moderna, que usa conductividad saturada de la capa limitante, profundidad y nivel freático. Véase [TR-55](https://infosys.ars.usda.gov/svn/code/third_party/climate/dat2par/tr55t.pdf) y [USDA-NRCS, Hydrologic Soil Groups](https://directives.nrcs.usda.gov/sites/default/files2/1749747316/Subpart%20C%20%E2%80%93%20Hydrologic%20Soil%20Groups.pdf).

Bouwer (1966) estudia conductividad y aire atrapado durante la infiltración. Una hipótesis aproximada es f ≈ 0,5 Ksat; no es una constante universal, ni corresponde aplicar ese factor directamente a los umbrales de Ksat del NRCS. Véase [Bouwer, 1966](https://doi.org/10.1029/WR002i004p00729). Para Ksat en m/día, bajo esa hipótesis, f en mm/h ≈ 0,5 × 1000/24 × Ksat. La hipótesis debe evaluarse sobre suelo superficial, no trasladarse automáticamente a conductividad de una unidad acuífera.

El [informe técnico IGME](https://info.igme.es/SidPDF/141000/855/141855_0000001.pdf) describe intervalos de conductividad asociados a clases de permeabilidad para aplicaciones hidrogeológicas. Una clase baja (0,01–1 m/día en esa escala de referencia) abarcaría aproximadamente 0,21–20,83 mm/h al aplicar el factor 0,5: prácticamente los cuatro grupos históricos. Por tanto, ni la clase cualitativa ni una conversión única justifican una asignación más precisa sin datos edáficos y de campo.

[Mongil y Navarro (2012)](https://doi.org/10.18172/CIG.1279) comparan métodos de clasificación en tres parcelas. La discrepancia entre la conductividad estimada por textura y la infiltración final medida ilustra que el criterio de agrupación puede alterar sustancialmente el resultado. Se trata de tres parcelas, no de una calibración universal de Bouwer ni de las clases IGME.

## Plan de validación pendiente

1. Revisar propiedades hidráulicas superficiales y perfil edáfico (textura, pedregosidad, profundidad limitante, compactación, nivel freático) frente al sustrato IGME.
2. Contrastar HYSOGs, IGME, otras fuentes de Ksat del suelo y observaciones de infiltración. Por ejemplo, [EU-SoilHydroGrids](https://esdac.jrc.ec.europa.eu/public_path/shared_folder/dataset/47_soil_hydraulic_properties/eu_soilhydrogrids_further_information_30052017.pdf) estima propiedades hidráulicas a diferentes profundidades; las estimaciones también tienen incertidumbre.
3. Una vez autorizada la campaña de cuencas reales, comparar superficie A–D, P₀ y sensibilidad de caudales, con el ráster MITECO como referencia de comparación, no como verdad de campo.
4. Mantener el origen de cada grupo y las equivalencias de usos SIOSE AR–CLC/SNCZI trazables. Los valores P₀ se determinan mediante la tabla 2.4 de la [Norma 5.2-IC](https://www.boe.es/eli/es/o/2016/02/15/fom298/dof/spa/pdf).

Para HYSOGs véanse [Ross et al. (2018)](https://www.nature.com/articles/sdata201891) y el [conjunto de datos ORNL DAAC](https://doi.org/10.3334/ORNLDAAC/1566). Esta nota es un complemento del manual, no una validación definitiva del método.
