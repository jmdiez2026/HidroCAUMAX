"""Reusable Spanish reference sections for the satellite report, rendered offline."""
from html import escape


def _table(headers, rows):
    head = ''.join(f'<th scope="col">{escape(title)}</th>' for title in headers)
    body = ''.join('<tr>' + ''.join(f'<td>{escape(value)}</td>' for value in row) + '</tr>'
                   for row in rows)
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _sources(*references):
    items = ''.join(f'<li><a href="{escape(url)}">{escape(label)}</a></li>'
                    for label, url in references)
    return f'<h3>Fuentes y documentación</h3><ul>{items}</ul>'


_S2_DOC = ('Copernicus · Reflectancia, bandas y clasificación de escena de Sentinel-2 L2A',
           'https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/S2L2A.html')

_S2_QUALITY = """
<h3>Cómo elegir las dos escenas</h3>
<ul>
<li>Compara la misma zona y, si buscas cambios interanuales, elige fechas de la misma fase
del ciclo vegetal. Entre agosto y diciembre pueden cambiar el follaje, las labores agrícolas
y la longitud de las sombras.</li>
<li>La nubosidad del catálogo describe la tesela completa. Si hay varias teselas, la cifra
precedida de «hasta» corresponde al máximo. Examina la cobertura dentro de la cuenca.</li>
<li>La opción <strong>Excluir nubes y sombras</strong> utiliza la clasificación de escena
de Sentinel-2. Descarta píxeles sin datos, defectuosos, con sombra de nube, nubes probables
o cirros. Aún pueden quedar sombras del relieve, nieve o bruma.</li>
</ul>
"""

_CHANGE = """
<h3>Cómo leer la diferencia y las superficies</h3>
<p>HidroCAUMAX calcula el índice por píxel con reflectancias de superficie de nivel L2A.
Requiere reflectancias válidas y no negativas y un denominador positivo. El índice es
adimensional y varía entre −1 y +1. El mapa <strong>Diferencia</strong> muestra
<strong>Δ = B − A</strong>, entre −2 y +2. Intercambiar las fechas invierte el signo.
Los tonos anaranjados indican descenso, los claros rodean el cero y los verdes azulados
indican aumento.</p>
<p>Con la tolerancia inicial de 0,050, un píxel pertenece a una de estas tres clases.</p>
""" + _table(('Clase', 'Condición', 'Ejemplo de B − A'), (
    ('Descenso', 'Δ < −0,050', '−0,080'),
    ('Estable', '−0,050 ≤ Δ ≤ +0,050', '+0,050'),
    ('Aumento', 'Δ > +0,050', '+0,080'),
)) + """
<p>La tolerancia es un criterio de clasificación que puedes ajustar. Cambiarla modifica
el reparto en hectáreas y porcentajes. Los valores del índice, el mapa continuo de
diferencias y el cambio medio permanecen iguales.</p>
<ul>
<li>Elige <strong>Cuenca</strong>, <strong>Solo buffer</strong> o <strong>Cuenca y buffer</strong>
cuando estén disponibles. Resaltar una zona atenúa visualmente el exterior.</li>
<li>Las medias comparables y los porcentajes de cambio usan los píxeles válidos en ambas
fechas. Si la cobertura común es del 70 %, queda un 30 % de la zona sin evaluar.
Cada clase ocupa tantos píxeles como cumplan la condición, multiplicados por el área
del píxel en m² y divididos por 10 000 para obtener hectáreas.</li>
<li>Revisa los aumentos y descensos por separado. Una media cercana a cero puede ocultar
cambios importantes de signo opuesto en dos laderas.</li>
</ul>
"""

_NDVI = """
<h2>NDVI · Verdor de la cubierta vegetal</h2>
<p>Las hojas verdes absorben buena parte de la luz roja y reflejan una proporción mayor
del infrarrojo cercano. El índice de vegetación de diferencia normalizada aprovecha ese
contraste para seguir el desarrollo de la vegetación.</p>
<p><strong>NDVI = (B08 − B04) / (B08 + B04)</strong>. B08 corresponde al infrarrojo
cercano y B04 al rojo. Ambas bandas tienen píxeles de 10 m.</p>
<h3>Valores orientativos</h3>
<p>Estas referencias, basadas en ejemplos de la NASA, ayudan a reconocer cubiertas.
Los intervalos intermedios admiten mezclas y transiciones. La especie, la estación,
el suelo visible y el sensor influyen en el valor.</p>
""" + _table(('NDVI', 'Qué conviene comprobar en color natural'), (
    ('Por debajo de 0', 'Agua, nieve, nubes residuales o sombras profundas.'),
    ('De 0 a 0,10', 'Suelo desnudo, roca o vegetación muy escasa.'),
    ('De 0,20 a 0,30', 'Pastizales o matorral con suelo visible entre plantas.'),
    ('De 0,60 a 0,80', 'Cubiertas verdes densas, como un bosque con follaje desarrollado.'),
)) + """
<h3>Cómo interpretar un cambio</h3>
<p>Un paso de 0,65 a 0,42 da un cambio de −0,23. Comprueba si coincide con parcelas
cosechadas, pérdida estacional de hojas o una perturbación forestal. Contrasta el NDMI
y la lluvia previa si investigas estrés hídrico. Para distinguir una anomalía del ciclo
normal, compara también con otros años de la misma época.</p>
<p>En cubiertas densas el NDVI puede saturarse. Un aumento pequeño puede coexistir
con crecimiento adicional. El valor 0,65 tampoco equivale a un 65 % de cubierta.</p>
"""

_NDMI = """
<h2>NDMI · Agua en la vegetación</h2>
<p>El agua de las hojas absorbe radiación en el infrarrojo de onda corta. En una
cubierta vegetal comparable, una menor reflectancia en esa banda respecto al infrarrojo
cercano suele acompañar a un mayor contenido de agua en la vegetación.</p>
<p><strong>NDMI = (B08 − B11) / (B08 + B11)</strong>. HidroCAUMAX combina B08,
infrarrojo cercano de 10 m, con B11, infrarrojo de onda corta de 20 m.
La malla de partida del índice es de 20 m.</p>
<h3>Qué significan los valores de la escala</h3>
<p>Estas referencias proceden de las marcas de la leyenda y de la propia ecuación.
Si B11 es positiva, <strong>B08 / B11 = (1 + NDMI) / (1 − NDMI)</strong>.
Así se puede interpretar el contraste sin imponer umbrales universales de sequía.</p>
""" + _table(('NDMI', 'Relación aproximada', 'Lectura en el terreno'), (
    ('−0,50', 'B08 ≈ 0,33 × B11', 'Predomina B11. Comprueba si hay suelo expuesto o cubierta muy dispersa.'),
    ('0,00', 'B08 = B11', 'Las dos bandas tienen la misma reflectancia. Puede haber mezcla de suelo y vegetación.'),
    ('+0,35', 'B08 ≈ 2,08 × B11', 'Predomina B08. En una masa continua, compara con su referencia estacional.'),
    ('+0,70', 'B08 ≈ 5,67 × B11', 'Contraste elevado. Comprueba la cubierta y descarta agua libre o sombras.'),
)) + """
<h3>Cómo valorar un posible déficit de agua</h3>
<p>Un descenso de 0,35 a 0,20 da Δ = −0,15. Si el NDVI apenas varía y la cubierta
sigue cerrada, investiga si las hojas contienen menos agua. Si también cae el NDVI,
comprueba la pérdida de follaje, las cortas o la cosecha. Revisa las escenas en color
natural y compara la misma masa forestal con fechas equivalentes de otros años.</p>
<p>El NDMI carece de unidades. Para estimar la humedad volumétrica del suelo hacen falta
medidas específicas, por ejemplo sensores de suelo o un producto de humedad del suelo
validado para esa cubierta. La lluvia de los días previos aporta contexto regional.</p>
"""

_NBR = """
<h2>NBR · Cambios asociados a incendios</h2>
<p>La vegetación con follaje desarrollado suele reflejar más infrarrojo cercano que
infrarrojo de onda corta. Tras el fuego pueden disminuir la cobertura y el contenido
de agua, cambiar los materiales visibles y caer el NBR.</p>
<p><strong>NBR = (B08 − B12) / (B08 + B12)</strong>. B08 mide el infrarrojo cercano a
10 m y B12 el infrarrojo de onda corta en torno a 2,2 µm a 20 m. La malla de partida
del índice es de 20 m. Un NBR bajo en una fecha aislada también puede corresponder
a roca, suelo descubierto o vegetación seca.</p>
<h3>El signo del mapa y el del dNBR</h3>
<p>Selecciona A antes del incendio y B después. El mapa representa <strong>B − A</strong>.
La convención de severidad usa <strong>dNBR = NBR anterior − NBR posterior</strong>.
Con ese orden, <strong>dNBR = −(B − A)</strong>. Si eliges B como fecha anterior, el
dNBR cronológico coincide con B − A.</p>
<p>Por ejemplo, con 0,62 antes y 0,14 después, el mapa muestra −0,48 y el dNBR es
+0,48. Comprueba que las fechas encierran el incendio antes de atribuirle el cambio.</p>
<h3>Referencias de severidad por píxel</h3>
<p>La tabla adapta los intervalos orientativos de FIREMON a valores sin multiplicar
por 1 000. La columna central usa A anterior y B posterior. Se trata de referencias
desarrolladas con Landsat. Para aplicarlas a Sentinel-2 hay que contrastarlas con
la vegetación local, imágenes de referencia y observaciones de campo.</p>
""" + _table(('dNBR', 'Mapa B − A', 'Lectura orientativa'), (
    ('Menor de −0,10', 'Mayor de +0,10', 'Aumento del NBR. Revisa posible reverdecimiento o estacionalidad.'),
    ('−0,10 ≤ d < +0,10', '−0,10 < Δ ≤ +0,10', 'Cambio pequeño según esta referencia.'),
    ('+0,10 ≤ d < +0,27', '−0,27 < Δ ≤ −0,10', 'Severidad baja.'),
    ('+0,27 ≤ d < +0,44', '−0,44 < Δ ≤ −0,27', 'Severidad moderada-baja.'),
    ('+0,44 ≤ d < +0,66', '−0,66 < Δ ≤ −0,44', 'Severidad moderada-alta.'),
    ('+0,66 ≤ d ≤ +1,30', '−1,30 ≤ Δ ≤ −0,66', 'Severidad alta.'),
)) + """
<p>En la tabla, d representa el dNBR y Δ el cambio del mapa. Revisa los valores
extremos, especialmente por encima de +1,30 de dNBR, por posibles nubes, agua,
nieve o desajustes entre escenas.</p>
<p>Contrasta las manchas con el perímetro del incendio y con una zona próxima que
no haya ardido. El área de descenso del visor se calcula con la tolerancia elegida.
Para estimar superficie quemada o severidad del suelo se necesita una evaluación
específica. La media de una cuenca no clasifica los daños de cada parcela.</p>
"""

_RGB = """
<h2>Color natural · Interpretación visual de Sentinel-2</h2>
<p>La composición utiliza tres bandas visibles de 10 m. Permite reconocer límites de
parcelas, masas forestales, caminos, láminas de agua y sombras antes de estudiar
un cambio con un índice.</p>
""" + _table(('Canal de la imagen', 'Banda de Sentinel-2', 'Longitud de onda aproximada'), (
    ('Rojo', 'B04', '665 nm'), ('Verde', 'B03', '560 nm'), ('Azul', 'B02', '492 nm'),
)) + """
<h3>Cómo se forma el color</h3>
<p>HidroCAUMAX utiliza la misma curva de visualización en las dos fechas. Para cada
banda divide la reflectancia por 0,32 y limita el cociente al intervalo de 0 a 1.
El valor del canal es <strong>redondeo(255 × √cociente)</strong>. Así, una reflectancia
de 0,08 se representa con un valor de 128 y, a partir de 0,32, el canal se satura en 255.
La transparencia identifica los huecos de la imagen.</p>
<p>El porcentaje de predominio verde se calcula como <strong>100 × píxeles con
G &gt; R y G &gt; B / píxeles válidos de esa imagen</strong>. Se cuenta por separado para
cada fecha en el recorte, incluido el buffer. Los empates quedan fuera del numerador.
El resultado describe el color visible. La iluminación, la bruma y la saturación
afectan al recuento e impiden identificarlo directamente con la superficie forestal.</p>
<h3>Qué hacer con dos fechas</h3>
<p>Usa <strong>Cortina</strong> para comprobar si coinciden caminos y lindes y
<strong>Lado a lado</strong> para localizar cambios de tono. Revisa que la misma zona
sea visible en ambas escenas. Para medir cambios, elige NDVI para verdor, NDMI para
agua en la vegetación o NBR para estudiar un incendio. HidroCAUMAX reserva la resta
B − A para esos índices. El GeoTIFF en color contiene canales de visualización de
8 bits y transparencia.</p>
"""

_BSI = """
<h2>BSI · Suelo desnudo y exposición a la erosión hídrica</h2>
<p>El índice de suelo desnudo ayuda a localizar superficies con poca protección
vegetal. Combina la respuesta del suelo en el infrarrojo de onda corta y el rojo
con la señal del infrarrojo cercano y del azul.</p>
<p><strong>BSI = ((B11 + B04) − (B08 + B02)) / ((B11 + B04) + (B08 + B02))</strong>.
HidroCAUMAX calcula el índice de Sentinel-2 L2A en una malla de partida de 20 m.
B11 mide el infrarrojo de onda corta a 20 m. B04, B08 y B02 miden, respectivamente,
el rojo, el infrarrojo cercano y el azul a 10 m.</p>
<h3>Cómo interpretar el valor</h3>
<p>En la tabla, S = B11 + B04 y V = B08 + B02. Los ejemplos se deducen de la
fórmula y muestran cómo varía el contraste. El límite que distingue el suelo
desnudo de otras cubiertas depende de las condiciones locales.</p>
""" + _table(('BSI', 'Relación entre las señales', 'Lectura'), (
    ('−0,20', 'S equivale a dos tercios de V', 'Predomina la segunda suma. Comprueba si hay cubierta vegetal.'),
    ('0,00', 'S = V', 'Las dos sumas se equilibran. Varias cubiertas pueden dar el mismo valor.'),
    ('+0,20', 'S equivale a 1,5 veces V', 'Predomina la primera suma. Busca suelo visible en la imagen en color.'),
)) + """
<h3>Qué revisar antes de una lluvia intensa</h3>
<ul>
<li>Busca zonas donde el BSI aumente de A a B y el NDVI descienda en las mismas
fechas. Una cosecha, el laboreo o la pérdida de cubierta tras un incendio pueden
exponer el suelo. Contrasta el cambio con la imagen en color y el uso de la parcela.</li>
<li>Examina la pendiente y la longitud de las laderas expuestas, la proximidad de los
cauces y la intensidad de las lluvias. Si las manchas coinciden con laderas largas
y pendientes, conviene comprobar en campo la protección del suelo y los indicios
de erosión.</li>
<li>La humedad del suelo, las rocas, los tejados, los caminos, los restos de cosecha
y la bruma pueden alterar el BSI. Compara superficies semejantes en fechas con
condiciones de humedad similares.</li>
</ul>
<p>El BSI sirve para orientar la inspección. Para estimar la pérdida media anual
de suelo, el modelo RUSLE considera la erosividad de la lluvia, la erodibilidad del
suelo, la topografía, la cubierta y el manejo, y las prácticas de conservación.
El BSI por sí solo no permite obtener toneladas por hectárea ni el umbral de
escorrentía Po.</p>
"""


_GIBS_SITE = 'https://gibs.earthdata.nasa.gov'
_BASIN_CLASSES = """
<h3>Media, máximo y mínimo de la cuenca</h3>
<p>El contorno rojo sigue la divisoria. Para cada fecha se cuentan los píxeles
con centro dentro de ella y con un color reconocido en la leyenda. Si la cuenca
no contiene ningún centro, se usan los píxeles que la tocan y el resultado es
orientativo. El buffer solo aporta contexto visual.</p>
<p>Cuando un color representa un intervalo, HidroCAUMAX calcula la media de
los límites inferiores y la de los superiores. Ambos valores acotan la media
de los píxeles con datos. Se aplica el mismo criterio al máximo y al mínimo.
Una clase abierta conserva su límite conocido. Si cada color representa un
único valor, se muestra una sola cifra para cada estadístico.</p>
<p>Los píxeles transparentes, sin señal o sin un valor asignado quedan fuera
del cálculo. Comprueba cuántos píxeles aportan datos antes de extrapolar los
resultados al conjunto de la cuenca.</p>
"""

_GIBS_HELP = """
<h3>Cómo comparar imágenes de NASA GIBS</h3>
<ul>
<li>Abre la leyenda de la NASA y localiza el intervalo que corresponde al color.
Usa <strong>Cortina</strong> para alternar sobre un punto o <strong>Lado a lado</strong>
para comparar la distribución espacial.</li>
<li>HidroCAUMAX guarda la imagen de GIBS como GeoTIFF en color con transparencia.
Cada intervalo de la leyenda puede agrupar varios valores físicos. Los canales rojo,
verde y azul codifican ese color, de modo que restarlos no permite recuperar el cambio
en unidades físicas. Para calcular B − A, descarga el producto científico original,
aplica sus indicadores de calidad y compara valores válidos en la misma malla.</li>
<li>Una fecha del catálogo puede tener huecos en la cuenca. El porcentaje de
cobertura del visor indica píxeles visibles. Revisa las categorías especiales de la
leyenda antes de interpretar una mancha como una observación válida.</li>
<li>La resolución de salida describe la imagen dibujada por el servicio. Ampliar
el visor ayuda a inspeccionar los colores y conserva el detalle disponible en esa
imagen. Para estudiar una parcela pequeña, comprueba el tamaño de la observación
original.</li>
</ul>
"""


def _temperature(day):
    period = 'diurna' if day else 'nocturna'
    advice = ("""
<h3>Qué buscar durante el día</h3>
<p>Compara superficies con altitud, orientación e iluminación parecidas. Una parcela
con suelo expuesto puede calentarse más que un bosque próximo. Si coincide una zona
cálida con un descenso del NDMI, revisa la cubierta en color natural, las lluvias
recientes y la fecha de la última cosecha antes de atribuirlo a sequía.</p>
<p>La temperatura del paso del satélite puede quedar lejos de la máxima diaria.
Las nubes reducen las observaciones disponibles y favorecen la selección de días
despejados.</p>
""" if day else """
<h3>Qué buscar durante la noche</h3>
<p>Busca diferencias entre fondos de valle, laderas y superficies urbanizadas.
Compara varias noches despejadas con condiciones meteorológicas semejantes y
contrasta el patrón con estaciones de la zona.</p>
<p>Una superficie próxima a 273,15 K puede encontrarse cerca del punto de congelación
del agua. Para valorar heladas necesitas conocer la temperatura del aire o del cultivo,
la duración del enfriamiento y el momento de la observación. El paso nocturno puede
preceder en horas a la mínima de la noche.</p>
""")
    return f"""
<h2>Temperatura superficial {period} · Aqua MODIS</h2>
<p>MODIS estima la temperatura de la superficie terrestre visible al sensor en
condiciones despejadas. Según la cubierta, la señal procede de copas, suelo, nieve
o tejados. La temperatura del aire a dos metros puede ser distinta. El producto
MYD11_L2 y la imagen de partida del visor tienen resolución nominal de 1 km.</p>
<h3>De kelvin a grados Celsius</h3>
<p><strong>T (°C) = T (K) − 273,15</strong>. La escala de la NASA agrupa el extremo
frío por debajo de 200 K y el cálido desde 350 K. Las siguientes equivalencias sirven
para situar los colores de la leyenda.</p>
""" + _table(('Temperatura en la escala', 'Equivalencia en °C'), (
        ('260 K', '−13,15 °C'), ('273,15 K', '0 °C'), ('290 K', '16,85 °C'), ('320 K', '46,85 °C'),
    )) + advice


_CLOUD_FRACTION = """
<h2>Nubosidad diurna · Aqua MODIS</h2>
<p>Esta capa muestra la fracción de la zona observada que MODIS clasifica como nubosa
durante el paso diurno. Si f es la fracción entre 0 y 1, la escala se expresa como
<strong>nubosidad (%) = 100 × f</strong>.</p>
<h3>Ejemplos de la leyenda</h3>
""" + _table(('Color', 'Intervalo', 'Lectura'), (
    ('Violeta', '0–5 %', 'Predominan las zonas despejadas.'),
    ('Verde vivo', '50–56 %', 'Las nubes ocupan en torno a la mitad de la zona observada.'),
    ('Rojo vivo', '95–100 %', 'La cubierta de nubes es casi completa.'),
)) + """
<p>La imagen de partida de GIBS tiene resolución nominal de 2 km. El producto de
nubes MYD06_L2 reúne observaciones a escalas de 1 y 5 km. La fracción de nubes
puede resumir varios píxeles del sensor.</p>
<h3>Cómo aprovecharla en la cuenca</h3>
<p>Examina qué sectores quedaron cubiertos y si coinciden con huecos en otras capas.
MODIS y Sentinel-2 pueden pasar a horas distintas. Para interpretar los huecos de
Sentinel-2, consulta también su propia máscara.</p>
<p>Una fracción del 50 % describe extensión espacial. La duración de la nubosidad
y la probabilidad de lluvia necesitan información temporal adicional.</p>
"""

_CLOUD_TOP = """
<h2>Temperatura del tope nuboso diurno · Aqua MODIS</h2>
<p>MODIS estima la temperatura de la parte superior de las nubes a partir de la
radiación infrarroja. En una atmósfera donde la temperatura disminuye con la altura,
un tope más frío suele indicar una nube más alta. Varias capas superpuestas,
nubes semitransparentes o inversiones térmicas complican esa relación.</p>
<h3>Cómo leer la escala de la NASA</h3>
<p><strong>T (°C) = T (K) − 273,15</strong>. Estos son tres intervalos concretos
de la leyenda. Los extremos de la escala agrupan un abanico amplio de temperaturas.</p>
""" + _table(('Color', 'Temperatura del tope', 'Equivalencia aproximada'), (
    ('Violeta', '150–220 K', 'De −123 a −53 °C'),
    ('Verde vivo', '255–260 K', 'De −18 a −13 °C'),
    ('Rojo vivo', '290–350 K', 'De +17 a +77 °C'),
)) + """
<h3>Cómo contrastar un episodio</h3>
<p>Localiza los núcleos fríos y consulta la fracción de nubes y la precipitación
de la misma hora. Una nube alta y fría puede ser un cirro sin precipitación en
superficie. Para reconstruir el episodio conviene consultar también radar y
pluviómetros. La hora y la posición del núcleo pueden cambiar entre dos pasos.</p>
<p>La imagen de GIBS parte de 2 km por píxel. El producto MYD06_L2 contiene campos
de 1 y 5 km. Para estimar la altura del tope utiliza el campo de altura o un perfil
atmosférico local.</p>
"""

_PRECIPITATION = """
<h2>Tasa de precipitación · GPM IMERG</h2>
<p>La leyenda expresa la intensidad en mm/h y distingue lluvia y nieve mediante
dos escalas de color. La tasa asociada a la nieve se expresa en agua equivalente.
La paleta muestra valores desde 0,1 mm/h y distingue precipitación insignificante
y ausencia de datos.</p>
<h3>Cómo pasar de intensidad a lámina de agua</h3>
<p>Con las tasas numéricas originales, <strong>P (mm) = Σ Iᵢ (mm/h) × Δtᵢ (h)</strong>.
Para un intervalo de media hora se multiplica por 0,5. Los siguientes ejemplos
suponen una tasa representativa de todo ese intervalo.</p>
""" + _table(('Tasa', 'Duración', 'Lámina estimada'), (
    ('0,2 mm/h', '30 min', '0,1 mm'), ('2 mm/h', '30 min', '1 mm'),
    ('10 mm/h', '30 min', '5 mm'), ('20 mm/h', '30 min', '10 mm'),
)) + """
<p>El selector de GIBS trabaja por fecha. Esa imagen no permite reconstruir la
duración del episodio. Para obtener un día completo, selecciona las 48 estimaciones
de media hora de IMERG del intervalo correspondiente, comprueba las horas UTC y
los huecos y suma sus láminas. Evita multiplicar por 24 una tasa aislada.</p>
<h3>Resolución y aplicación hidrológica</h3>
<p>La malla de IMERG es de 0,1° × 0,1°. En la península ibérica una celda cubre
aproximadamente 11 km de norte a sur y 8–9 km de este a oeste. La imagen de GIBS
se dibuja a 2 km. Una cuenca pequeña puede ocupar solo una fracción de la celda
original. Contrasta los máximos con los pluviómetros o el radar de la zona.</p>
<p>La tasa de un episodio tampoco establece la precipitación máxima diaria
asociada a un periodo de retorno. Esa estimación requiere una serie de máximos
y un análisis de frecuencia.</p>
"""

_SNOW = """
<h2>Cubierta de nieve · NDSI de Aqua MODIS</h2>
<p>La nieve tiende a reflejar con intensidad la luz visible y a absorber radiación
en el infrarrojo de onda corta. El producto MYD10_L2 de 500 m aprovecha esa
diferencia y aplica filtros de calidad antes de identificar la nieve.</p>
<p><strong>NDSI = (verde − infrarrojo de onda corta) / (verde + infrarrojo de onda corta)</strong>.
En MODIS intervienen la banda 4, verde, y la banda 6, infrarrojo de onda corta.
El cociente teórico va de −1 a +1. La capa de nieve muestra la parte positiva
en una escala de 1 a 100 y reserva códigos para las categorías especiales.</p>
<h3>Cómo leer los colores</h3>
""" + _table(('Valor o color', 'Interpretación'), (
    ('0, verde', 'El producto no identifica nieve en esa observación.'),
    ('1–20', 'Contraste positivo débil. Revisa los bordes de la cubierta y los píxeles mixtos.'),
    ('21–40, 41–60 y 61–80', 'Intervalos intermedios de la leyenda. Un valor 60 representa un NDSI cercano a 0,60.'),
    ('81–100', 'Contraste espectral alto, compatible con nieve visible.'),
    ('Azul claro y azul oscuro', 'Comprueba la leyenda para separar nubes, aguas interiores y océano.'),
)) + """
<h3>Cómo seguir el deshielo</h3>
<p>Compara laderas de orientación semejante en zonas visibles los dos días.
Observa si el límite de la cubierta asciende en altitud y comprueba la temperatura.
El arbolado puede ocultar nieve y las nubes interrumpir la observación.</p>
<p>El valor 60 tampoco significa que el 60 % de la celda esté nevado. Para estimar
agua disponible para la fusión hacen falta datos de espesor y densidad o un producto
de equivalente en agua de la nieve.</p>
"""

_SSM = """
<h2>Humedad superficial del suelo · Sentinel-1</h2>
<p>El producto europeo SSM de Copernicus estima el grado de saturación de los
primeros centímetros del suelo. El radar de Sentinel-1 emite microondas en banda C
y mide la señal que vuelve al sensor. La respuesta del terreno cambia con su
humedad, su rugosidad y la vegetación que lo cubre.</p>
<h3>Cómo leer el porcentaje</h3>
<p>La escala relativa va de 0 % a 100 %. El extremo inferior corresponde a la
referencia seca y el superior a la referencia húmeda. Un SSM del 60 % sitúa la
observación en esa escala. Para convertirlo a contenido volumétrico de agua hay
que conocer las propiedades del suelo y la calibración local.</p>
<p><strong>Cambio = SSM de B − SSM de A</strong>, en puntos porcentuales.
Al pasar del 35 % al 55 % se ganan 20 puntos. Al pasar del 55 % al 35 % se
pierden 20. Si solo coinciden algunos píxeles, esa diferencia de medias
describe únicamente la superficie común.</p>
<h3>Qué indica antes de un aguacero</h3>
<ul>
<li>Busca la última observación válida anterior a la lluvia. Una superficie
ya húmeda puede favorecer una respuesta más rápida ante nuevas precipitaciones.
Comprueba las lluvias previas, el tipo de suelo y el estado de la cubierta.</li>
<li>Contrasta el dato con el NDMI, que responde al agua de la vegetación.
Tras una lluvia breve la capa superficial puede humedecerse mientras sigue
seco el suelo a la profundidad de las raíces.</li>
<li>El producto diario tiene una malla nominal de 1 km. Puede haber días sin
observaciones sobre la cuenca. El arbolado denso, el relieve abrupto, la nieve
y el suelo helado limitan la interpretación.</li>
</ul>
<p>Comprueba el comportamiento de la misma zona en otras fechas antes de inferir
sequía o saturación. La elección de una condición antecedente de escorrentía
requiere información adicional. Un porcentaje aislado carece de equivalencia
directa con Po o con la capacidad de infiltración en mm/h.</p>
"""

_H40B = """
<h2>Intensidad de precipitación · Meteosat H40B</h2>
<p>El producto H40B de H SAF estima la tasa de precipitación en superficie.
Combina observaciones infrarrojas del instrumento FCI de Meteosat de tercera
generación con estimaciones de microondas de satélites de órbita baja.
HidroCAUMAX consulta los valores numéricos mediante el servicio WCS de EUMETView.</p>
<h3>Estadísticas dentro de la divisoria</h3>
<p>La media, el máximo y el mínimo de cada instante incluyen las tasas de 0 mm/h.
Se excluyen los datos ausentes y el buffer. Se usan los centros de píxel dentro de
la divisoria roja. Si ninguno cae dentro, los píxeles que la tocan dan una
estimación orientativa.</p>
<p>El cambio medio B − A se calcula solo con los píxeles válidos en ambas fechas.
Si la cobertura varía, puede diferir de la resta de las dos medias.</p>
<p>El sensor adquiere imágenes cada 10 minutos en una malla de unos 2 km en el
punto situado bajo el satélite. La huella puede ser mayor en la cuenca. Comprueba
las horas UTC disponibles y el intervalo real entre ellas.</p>
<h3>Intensidad y lluvia acumulada</h3>
<p>La intensidad R se expresa en mm/h. Para estimar una lámina de lluvia hay que
integrar las intensidades durante todo el episodio. Si cada observación representa
su intervalo, <strong>P ≈ Σ (R × duración en horas)</strong>.</p>
""" + _table(('Tasa supuesta constante', 'Lluvia en 10 minutos', 'Lluvia en 30 minutos'), (
    ('3 mm/h', '0,5 mm', '1,5 mm'),
    ('12 mm/h', '2 mm', '6 mm'),
    ('30 mm/h', '5 mm', '15 mm'),
)) + """
<p>El mapa de cambio expresa <strong>R de B − R de A</strong> en mm/h.
Si A marca 3 mm/h y B marca 12 mm/h, la tasa ha aumentado 9 mm/h. La lluvia
caída entre los dos instantes depende de lo que ocurrió durante ese intervalo.</p>
<h3>Seguimiento de un episodio</h3>
<ul>
<li>Compara los núcleos intensos en observaciones consecutivas. Un aumento en
una ladera y un descenso en otra pueden deberse al desplazamiento de la tormenta.</li>
<li>Contrasta la posición y la hora con el radar de AEMET. La relación entre
temperatura del tope nuboso y lluvia en superficie varía entre tipos de nube.
Una célula convectiva pequeña puede quedar suavizada al promediar el píxel.</li>
<li>Para verificar la cantidad caída, compara acumulados sobre el mismo intervalo
con pluviómetros. Conserva los huecos como datos ausentes.</li>
</ul>
<p>© EUMETSAT · Producto H40B de H SAF, elaborado en colaboración con el consorcio
H SAF y su agencia coordinadora. Distribución mediante EUMETView.</p>
"""

_PPI = """
<h2>Reflectividad radar · AEMET PPI</h2>
<p>La imagen PPI proyecta en el plano horizontal los ecos de un barrido del radar.
El barrido más bajo de AEMET tiene una elevación de 0,5°. El haz gana altura
sobre el terreno a medida que se aleja del radar. Una sierra puede bloquearlo y
una lluvia poco profunda puede quedar por debajo.</p>
<h3>Por qué la escala es logarítmica</h3>
<p>Si Z es el factor de reflectividad en mm⁶/m³, el valor en decibelios se obtiene
con <strong>dBZ = 10 × log₁₀(Z)</strong>. Cada aumento de 10 dBZ multiplica Z por 10.
Las gotas más grandes contribuyen mucho al eco.</p>
""" + _table(('Reflectividad', 'Z en mm⁶/m³', 'Tasa ilustrativa para lluvia'), (
    ('20 dBZ', '100', '0,65 mm/h'),
    ('30 dBZ', '1 000', '2,73 mm/h'),
    ('40 dBZ', '10 000', '11,53 mm/h'),
    ('50 dBZ', '100 000', '48,62 mm/h'),
)) + """
<p>La última columna ilustra la relación de Marshall y Palmer para lluvia
<strong>R = (Z / 200)^(1 / 1,6)</strong> que describe AEMET. La distribución
de tamaños de las gotas y la presencia de hielo pueden alterar mucho esa relación.
Los ejemplos sirven para entender la escala. Para estudiar una cantidad acumulada
consulta los productos de una o seis horas y contrástalos con pluviómetros.</p>
<p>Compara la posición y continuidad de los ecos sobre la cuenca. Una diferencia
de 10 dBZ entre dos imágenes indica una relación de reflectividades. Averigua
la cantidad de lluvia con la serie temporal y los registros de estaciones.</p>
"""


def _radar_accumulation(hours):
    duration = 'una hora' if hours == 1 else 'seis horas'
    use = ('Busca núcleos de precipitación concentrados sobre los cauces o las cabeceras. '
           'Contrasta la hora del máximo con la secuencia de reflectividad PPI.'
           if hours == 1 else
           'Examina si la precipitación persiste sobre las mismas laderas. '
           'Consulta los acumulados de una hora para localizar el periodo de mayor intensidad.')
    return f"""
<h2>Precipitación acumulada en {duration} · Radar AEMET</h2>
<p>La imagen representa la lámina de precipitación estimada por radar durante
{duration}. La escala está en milímetros. Una lámina de 1 mm equivale a un litro
por metro cuadrado. {use}</p>
<h3>Cómo comparar las ventanas de tiempo</h3>
<p>Identifica la hora UTC de cada imagen y el intervalo que representa. Dos
ventanas de {duration} pueden compartir parte del episodio. Sumarlas en ese caso
contaría dos veces la precipitación del tramo común.</p>
<p>Con un acumulado P, la <strong>intensidad media = P / duración en horas</strong>.
Si cayeran 12 mm en {duration}, la intensidad media sería de {12 // hours} mm/h.
Puede haber máximos breves mucho mayores. Para estimarlos hacen falta datos de
intervalos más cortos.</p>
<p>Una diferencia B − A entre acumulados compararía las dos ventanas. Para saber
cuánta lluvia ha caído entre A y B hacen falta intervalos consecutivos, completos
y sin solapamiento. Comprueba las estimaciones cerca de las montañas y lejos
del radar con registros de estaciones de superficie.</p>
"""


_RADAR_HELP = """
<h3>Colores, alcance y transparencia</h3>
<p>HidroCAUMAX muestra la imagen en color de AEMET. Dentro del alcance, el gris
tenue señala las zonas sin eco dibujado. Fuera del alcance el fondo es transparente.
La ausencia de un eco visible no garantiza que hayan caído cero milímetros.</p>
<p>Compara los colores en la misma ubicación con la leyenda del radar y del
producto seleccionado. El campo ESCALA del GeoTIFF original de AEMET relaciona
colores e intervalos. La imagen RGBA carece de los valores brutos necesarios
para calcular una media física o restar sus canales como si fueran mediciones.</p>
<p>Fuente de las imágenes y sus leyendas, Agencia Estatal de Meteorología (AEMET).</p>
"""

_SSM_SOURCE = ('Copernicus · Humedad superficial del suelo en Europa',
               'https://land.copernicus.eu/en/products/soil-moisture/daily-surface-soil-moisture-v1.0')
_H40B_SOURCE = ('EUMETSAT H SAF · Manual del producto H40B',
                'https://hsaf.meteoam.it/service/pdf/SAF_HSAF_PUM_H40B_1_3f.pdf')
_AEMET_SOURCE = ('AEMET · Interpretación de los productos de radar',
                 'https://www.aemet.es/es/eltiempo/observacion/radar/ayuda')
_ESDAC = ('Comisión Europea · ESDAC, evaluación de la erosión hídrica con RUSLE2015',
          'https://esdac.jrc.ec.europa.eu/themes/rusle2015')

_RADAR = {'aemet_ppi': _PPI, 'aemet_rn1': _radar_accumulation(1), 'aemet_rnn': _radar_accumulation(6)}

_RECOMMENDATIONS = f"""
<h2>Qué consultar después</h2>
<ul>
<li><strong>Erosión hídrica.</strong> Cruza las zonas de BSI alto y NDVI bajo
con la pendiente y la lluvia. Prioriza la revisión de laderas expuestas tras
episodios intensos. Consulta también los factores de erosión de
<a href="{_ESDAC[1]}">ESDAC</a>.</li>
<li><strong>Lluvia intensa reciente.</strong> Sigue el desplazamiento del episodio
con <a href="{_H40B_SOURCE[1]}">H40B de Meteosat</a> y contrasta los núcleos con el
<a href="{_AEMET_SOURCE[1]}">radar de AEMET</a>. Compara los acumulados de una y seis
horas con las estaciones locales en las mismas ventanas UTC.</li>
<li><strong>Humedad del suelo.</strong> Revisa la observación válida de
<a href="{_SSM_SOURCE[1]}">SSM de Copernicus</a> más próxima y anterior a la lluvia.
Contrasta el dato con la precipitación previa y el tipo de suelo. El NDMI aporta
información complementaria sobre la vegetación.</li>
</ul>
"""


_MODIS_CLOUD = ('NASA MODIS · Productos de nubes y escalas de observación',
                'https://modis.gsfc.nasa.gov/data/dataprod/mod06.php')
_LST_DOC = ('NASA · Temperatura superficial terrestre',
            'https://science.nasa.gov/earth/earth-observatory/global-maps/land-surface-temperature/')

_SENTINEL = {
    's2_bsi': (_BSI, ('ESA APEx · Identificación de suelo desnudo con Sentinel-2',
                      'https://algorithm-catalogue.apex.esa.int/apps/barren_soil'),
               _ESDAC),
    's2_rgb': (_RGB, ('Copernicus · Bandas y composiciones RGB de Sentinel-2',
                      'https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/UserGuides/Sentinel2BandsComposites.html')),
    's2_ndvi': (_NDVI, ('NASA · Interpretación del NDVI y ejemplos de cubiertas',
                        'https://science.nasa.gov/earth/earth-observatory/measuring-vegetation-ndvi-evi/')),
    's2_ndmi': (_NDMI, ('USGS · Fundamento espectral del NDMI',
                        'https://www.usgs.gov/landsat-missions/landsat-normalized-difference-moisture-index')),
    's2_nbr': (_NBR, ('USDA Forest Service · FIREMON, Key y Benson, rangos de dNBR',
                      'https://www.fs.usda.gov/rm/pubs/rmrs_gtr164/rmrs_gtr164_13_land_assess.pdf#page=38'),
               ('MTBS · Elección de escenas y calibración local de la severidad',
                'https://www.mtbs.gov/mapping-methods')),
}

_GIBS = {
    'gibs_lst_day': (_temperature(True), 'MODIS_Aqua_Land_Surface_Temp_Day', 'MODIS_Land_Surface_Temp', _LST_DOC),
    'gibs_lst_night': (_temperature(False), 'MODIS_Aqua_Land_Surface_Temp_Night', 'MODIS_Land_Surface_Temp', _LST_DOC),
    'gibs_cloud_fraction': (_CLOUD_FRACTION, 'MODIS_Aqua_Cloud_Fraction_Day', 'MODIS_Cloud_Fraction', _MODIS_CLOUD),
    'gibs_cloud_top': (_CLOUD_TOP, 'MODIS_Aqua_Cloud_Top_Temp_Day', 'MODIS_Cloud_Top_Temp', _MODIS_CLOUD),
    'gibs_precipitation': (
        _PRECIPITATION, 'IMERG_Precipitation_Rate', 'GPM_Precipitation_Rate',
        ('NASA GPM · Producto IMERG y acceso a los datos', 'https://gpm.nasa.gov/data/imerg'),
        ('NASA GPM · Cómo interpretar cada intervalo de media hora',
         'https://gpm.nasa.gov/resources/faq/how-intensity-precipitation-distributed-within-given-data-value-imerg')),
    'gibs_snow': (
        _SNOW, 'MODIS_Aqua_NDSI_Snow_Cover', 'MODIS_NDSI_Snow_Cover',
        ('NSIDC · Diferencia entre NDSI y fracción de superficie nevada',
         'https://nsidc.org/data/user-resources/help-center/what-ndsi-snow-cover-and-how-does-it-compare-fsc'),
        ('NSIDC · Guía científica de MYD10_L2, versión 6.1',
         'https://nsidc.org/sites/default/files/myd10_l2-v061-userguide_0.pdf')),
}


def _product_guide(key):
    if key == 's1_ssm':
        return _SSM + _sources(
            _SSM_SOURCE, ('Copernicus · Método y limitaciones de SSM',
                          'https://land.copernicus.eu/en/technical-library/'
                          'algorithm-theoretical-basis-document-surface-soil-moisture-version-1/%40%40download/file#page=29'))
    if key == 'h40b':
        return _H40B + _sources(_H40B_SOURCE, ('H SAF · Catálogo de precipitación',
                                                'https://hsaf.meteoam.it/service/product_map.php?data_group=precipitation'))
    if key in _RADAR:
        return _RADAR[key] + _BASIN_CLASSES + _RADAR_HELP + _sources(
            _AEMET_SOURCE, ('AEMET · Imágenes de radar', 'https://www.aemet.es/es/eltiempo/observacion/radar'))
    if key in _SENTINEL:
        body, *references = _SENTINEL[key]
        comparison = '' if key == 's2_rgb' else _CHANGE
        return body + comparison + _S2_QUALITY + _sources(_S2_DOC, *references)
    if key in _GIBS:
        body, layer, legend, *references = _GIBS[key]
        return body + _BASIN_CLASSES + _GIBS_HELP + _sources(
            ('NASA GIBS · Leyenda oficial en color', f'{_GIBS_SITE}/legends/{legend}_H.png'),
            ('NASA GIBS · Valores e intervalos de la paleta', f'{_GIBS_SITE}/colormaps/v1.3/{legend}.xml'),
            ('NASA GIBS · Metadatos de la capa', f'{_GIBS_SITE}/layer-metadata/v1.0/{layer}.json'),
            *references)
    return '<p>La ficha de interpretación de este producto todavía no está disponible.</p>'


def guide_html(key: str) -> str:
    """Return an offline guide with references and follow-up checks for one product."""
    return _product_guide(key) + _RECOMMENDATIONS
