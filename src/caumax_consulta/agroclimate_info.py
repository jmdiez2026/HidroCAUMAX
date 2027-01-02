"""Interpretation of the MAPA/SIGA agroclimatic variables."""

from math import isfinite


def format_value(value):
    if isinstance(value, str):
        return value
    if value is None or not isfinite(value):
        return '—'
    if value and abs(value) < .005:
        return f'{value:.2g}'.replace('.', ',')
    return f'{value:,.2f}'.rstrip('0').rstrip('.').replace(',', '\N{NARROW NO-BREAK SPACE}').replace('.', ',')


# Definitions follow the MAPA/SIGA characterization sheets and distinguish the
# monthly means in the temperature maps from absolute extreme observations.
DESCRIPTIONS = {
    'papadakis': (
        'Clasificación agroclimática de J. Papadakis. Combina los tipos de invierno y verano '
        'con los regímenes térmico y de humedad. La clase dominante identifica el tipo de '
        'clima que ocupa mayor superficie con datos dentro de la cuenca.'),
    'summer': (
        'Tipo de verano de Papadakis. Resume la suficiencia de calor y la duración de la '
        'estación de crecimiento. Ayuda a identificar las condiciones térmicas estivales '
        'que limitan o favorecen el desarrollo de los cultivos.'),
    'temperature_min': (
        'Media de las temperaturas mínimas del mes más frío. Los valores menores indican '
        'condiciones invernales más frías. Para evaluar episodios concretos de helada se '
        'necesitan series de temperaturas diarias.'),
    'temperature_mean': (
        'Temperatura media anual del mapa agroclimático. Describe el nivel térmico general '
        'de la cuenca y permite comparar cuencas de distinto clima o altitud.'),
    'temperature_max': (
        'Media de las temperaturas máximas del mes más cálido. Los valores mayores '
        'caracterizan veranos más cálidos y ayudan a valorar la exposición al calor.'),
    'thermal_regime': (
        'Régimen térmico de Papadakis, obtenido de la combinación de los tipos de '
        'invierno y verano. Resume las condiciones térmicas del año relevantes para los cultivos.'),
    'moisture_regime': (
        'Régimen de humedad según Papadakis. Clasifica la disponibilidad de agua y su '
        'distribución estacional. La clase dominante resume el comportamiento de la mayor '
        'parte de la superficie con datos.'),
    'rainfall': (
        'Precipitación media anual. Expresa la cantidad media de agua recibida en un año. '
        'Sirve para caracterizar el aporte climático de agua y su distribución espacial.'),
    'dry_period': (
        'Duración media del período con déficit de agua, cuando la evapotranspiración '
        'potencial supera a la real según el modelo. Un período más largo indica que el '
        'déficit se prolonga durante más meses.'),
    'cold_period': (
        'Duración media del período frío. El MAPA lo define con los meses cuya temperatura '
        'media de las mínimas es inferior a 7 °C. Un valor mayor indica una estación fría más larga.'),
    'warm_period': (
        'Duración media del período cálido. El MAPA cuenta los meses cuya temperatura '
        'media de las máximas supera 30 °C. Un valor mayor indica una exposición más prolongada al calor.'),
    'winter': (
        'Tipo de invierno de Papadakis. Resume la severidad térmica invernal y ayuda '
        'a interpretar las limitaciones climáticas para la vegetación y los cultivos sensibles al frío.'),
    'r_factor': (
        'Factor de erosividad de la lluvia de la USLE. Representa la capacidad de la '
        'lluvia para provocar erosión. Para estimar pérdidas de suelo se combina con '
        'la erosionabilidad, el relieve, la cubierta y las prácticas de conservación.'),
    'evapotranspiration': (
        'Evapotranspiración potencial media anual estimada por el método de Thornthwaite. '
        'Expresa la demanda atmosférica de agua con disponibilidad suficiente. Compárala '
        'con la precipitación para interpretar el balance hídrico climático.'),
    'turc_rainfed': (
        'Índice de potencialidad agrícola de Turc para secano. Los valores mayores '
        'indican mayor potencial climático bajo las condiciones de secano del modelo.'),
    'turc_irrigated': (
        'Índice de potencialidad agrícola de Turc para regadío. Los valores mayores '
        'indican mayor potencial bajo las condiciones de riego del modelo.'),
    'aridity': (
        'Índice de aridez, definido como precipitación anual dividida entre la '
        'evapotranspiración potencial anual. Los valores más bajos indican mayor aridez climática.'),
}
