"""Interpret the measured zone, keeping land, weather and scene metadata separate."""
from datetime import date
from math import ceil, floor

import numpy as np


def _num(value, decimals=1, *, sign=False):
    rounded = round(value, decimals)
    return format(rounded or 0., ('+' if sign and rounded else '') + f'.{decimals}f').replace('.', ',')


def _pct(value):
    if 0 < value < .05:
        return '<0,1 %'
    if 99.95 <= value < 100:
        return '>99,9 %'
    return _num(value) + ' %'


def basin_change(stats):
    """Only numeric weather data support a per-pixel difference."""
    if 'min_change' in stats and 'max_change' in stats:
        return dict(mean=stats['change'], max=stats['max_change'], min=stats['min_change'],
                    unit='mm/h', valid_cells=stats['valid_cells'], cells=stats['cells'])


def basin_values(basin, *, change=False):
    """Display the same figures in the viewer and the printable report."""
    digits = 4 if basin['unit'] == 'mm/h' else 2

    def endpoint(number, rounding):
        factor = 10 ** digits
        rounded = rounding(round(number * factor, 9)) / factor
        return _num(rounded, digits).rstrip('0').rstrip(',')

    def value(key):
        bounds = basin.get('intervals', {}).get(key)
        if not bounds:
            number = basin[key]
            if number is None:
                return '—'
            return _num(number, 4 if 0 < abs(number) < .1 else 2, sign=change)
        low, high = bounds
        if low == high:
            return _num(low, 2) if low is not None else '—'
        # Round outwards so the displayed interval still contains the possible
        # values. A class with no upper bound must stay open in the summary.
        if low is None:
            return '≤ ' + endpoint(high, ceil)
        if high is None:
            return '≥ ' + endpoint(low, floor)
        return endpoint(low, floor) + '–' + endpoint(high, ceil)

    return tuple(value(key) for key in ('mean', 'max', 'min'))


def _weather_summary(basin, *, change=False):
    values = basin_values(basin, change=change)
    return ' · '.join(label + ' ' + value + ' ' + basin['unit']
                      for label, value in zip(('Media', 'Máximo', 'Mínimo'), values))


def _weather_observation(row, key):
    basin = row['basin']
    if not basin['covered_cells']:
        return 'Sin datos dentro de la divisoria.'
    if not basin['valid_cells']:
        if key.startswith('aemet_'):
            return 'Sin ecos cuantificables en la cuenca. La falta de señal no equivale a cero.'
        return 'Sin valores de la leyenda que se puedan cuantificar en la cuenca.'
    text = _weather_summary(basin)
    if basin['valid_cells'] < basin['cells']:
        text += '\nDatos cuantificables en el ' + _pct(basin['valid_pct']) + ' de la cuenca.'
    return text


def colour_observation(data, mask):
    """Describe rendered colours only. Never convert a GIBS palette back to science data."""
    red, green, blue = data[:3]
    green_pixels = int(np.count_nonzero(mask & (green > red) & (green > blue)))
    return dict(green_pct=100 * green_pixels / int(mask.sum()))


_GUIDE = {
    's2_bsi': 'El BSI ayuda a localizar suelo expuesto. Contrasta el NDVI con la pendiente y las lluvias para evaluar el riesgo de erosión hídrica.',
    's1_ssm': 'SSM estima el porcentaje de saturación de los primeros centímetros del suelo. Comprueba la cobertura en masas forestales densas.',
    'h40b': 'La tasa estimada en mm/h corresponde al instante de observación. Contrasta el núcleo de lluvia con el radar de AEMET.',
    'opera_rate': 'Intensidad instantánea. Para obtener mm de un intervalo estima la duración de la tasa.',
    'opera_acrr': 'Lluvia de la hora anterior. Dos ventanas separadas por menos de una hora se solapan.',
    'euradclim_1h': 'Acumulado horario de radar ajustado con pluviómetros.',
    'euradclim_24h': 'Acumulado de las 24 horas anteriores ajustado con pluviómetros.',
    'aemet_ppi': 'La reflectividad se expresa en dBZ. Un eco intenso puede corresponder a precipitación fuerte o granizo.',
    'aemet_rn1': 'Precipitación estimada por radar en los 60 minutos anteriores a la hora UTC seleccionada.',
    'aemet_rnn': 'Precipitación estimada por radar en las 6 horas anteriores a la hora UTC seleccionada.',
    's2_ndvi': 'El NDVI indica el verdor de la cubierta vegetal. Compáralo en la misma fase del ciclo anual.',
    's2_ndmi': 'El NDMI responde al agua de la vegetación. La humedad del suelo requiere otra medición.',
    's2_nbr': 'El NBR ayuda a localizar cambios de vegetación tras un incendio. Usa A antes del fuego y B después.',
    's2_rgb': 'En color natural, observa la continuidad de las manchas y los límites de las parcelas.',
    'gibs_lst_day': 'Compara la temperatura de la superficie de día con cielo despejado. El aire puede tener otra temperatura.',
    'gibs_lst_night': 'Compara el enfriamiento nocturno de la superficie en zonas despejadas.',
    'gibs_cloud_fraction': 'Compara la fracción de cielo cubierto según la leyenda de nubosidad.',
    'gibs_cloud_top': 'Compara la temperatura del techo nuboso. Por sí sola no determina la lluvia caída.',
    'gibs_precipitation': 'IMERG representa una tasa de precipitación. El acumulado diario exige integrar el tiempo.',
    'gibs_snow': 'Observa los límites de la cubierta de nieve y contrasta las zonas de sombra o nubosidad.',
}


def guide(product):
    return _GUIDE.get(product, '')


def _season(day, lat):
    if abs(lat) < 23.5:
        return ''
    seasons = ('invierno', 'primavera', 'verano', 'otoño')
    return seasons[((day.month % 12) // 3 + (2 if lat < 0 else 0)) % 4]


def _observation(row, key, stats, latitude):
    day = date.fromisoformat(row['day'][:10])
    season = _season(day, latitude)
    title = row['label'] + ' · ' + day.strftime('%d/%m/%Y') + (' · ' + season if season else '')
    if 'T' in row['day']:
        title += ' · ' + row['day'][11:16] + ' UTC'
    if 'basin' in row:
        return title, _weather_observation(row, key)
    parts = []
    mean = stats.get('mean_' + row['label'].lower())
    if mean is not None:
        if key == 's1_ssm':
            parts.append('Saturación media del suelo ' + _num(mean, 1) + ' %')
        elif key == 'h40b':
            parts.append('Tasa media ' + _num(mean, 4 if 0 < mean < .1 else 2) + ' mm/h')
            peak = stats.get('peak_' + row['label'].lower())
            if peak is not None:
                parts.append('máxima ' + _num(peak, 2) + ' mm/h')
        else:
            parts.append(key[3:].upper() + ' ' + _num(mean, 4))
    elif key.startswith('aemet_'):
        parts.append(row.get('scene', '').split(' · ')[0])
        if row.get('signal_pct') is not None:
            parts.append('Señal visible en el ' + _pct(row['signal_pct']) + ' del recorte cubierto')
    elif key == 's2_rgb' and row.get('green_pct') is not None:
        parts.append('Predomina el canal verde en el ' + _pct(row['green_pct']) + ' de los píxeles válidos')
    else:
        parts.append('Imagen válida en el ' + _pct(row['valid_pct']) + ' del recorte')
    clouds = [tile['cloud'] for tile in row.get('acquisitions', ()) if tile.get('cloud') is not None]
    if clouds:
        parts.append('nubes por tesela ' + ('hasta ' if len(clouds) > 1 else '') + _pct(max(clouds)))
    return title, ' · '.join(parts) + '.'


def _change(key, stats, days):
    diff = stats.get('change')
    if diff is None:
        if key.startswith('aemet_'):
            return ('Compara los intervalos de la leyenda en A y B. Gris claro indica ausencia de señal '
                    'representada. Los colores por intervalos impiden restar valores exactos.')
        if key == 's2_rgb':
            return 'Compara la misma zona en ambas fotos. Las sombras y la iluminación alteran el color. Usa NDVI para cuantificar cambios de verdor.'
        return 'Compara los colores con la leyenda de la NASA. Estas imágenes carecen de valores brutos para restar A y B.'
    if key == 's1_ssm':
        return 'Cambio medio de saturación de ' + _num(diff, 2, sign=True) + ' puntos porcentuales en el suelo superficial.'
    if key == 'h40b' or key.startswith(('opera_', 'euradclim_')):
        change = basin_change(stats)
        if change:
            return _weather_summary(change, change=True) + '\nSolo se comparan los píxeles comunes.'
        unit = 'mm/h' if key in ('h40b', 'opera_rate') else 'mm'
        return 'Cambio medio de ' + _num(diff, 4 if 0 < abs(diff) < .1 else 2, sign=True) + f' {unit}.'
    text = _num(diff, 4, sign=True) + ' de media. '
    if 'threshold' in stats:
        top = max(('stable', 'gain', 'loss'), key=lambda k: stats[k + '_pct'])
        fraction = stats[top + '_pct']
        if fraction > 50:
            verb = ({'gain': 'disminuye', 'loss': 'aumenta', 'stable': 'se mantiene dentro de la tolerancia'}
                    if stats.get('difference_kind') == 'dnbr' else
                    {'gain': 'aumenta', 'loss': 'disminuye', 'stable': 'se mantiene dentro de la tolerancia'})[top]
            text += (f"El índice {verb} en el {_pct(fraction)} de la superficie común "
                     f"({_num(stats[top + '_ha'], 2)} ha, ±{_num(stats['threshold'], 3)}). ")
        else:
            text += 'El cambio varía dentro de la zona. Ninguna clase supera la mitad de la superficie común. '
        if stats['stable_pct'] == 100:
            return text.strip()
    if abs(diff) < .00005:
        return (text + 'Los cambios locales pueden compensarse en la media.').strip()
    if key == 's2_ndmi':
        text += ('En B, la vegetación podría contener más agua.'
                 if diff > 0 else 'En B, la vegetación podría contener menos agua.')
    elif key == 's2_ndvi':
        text += 'La cubierta de B presenta ' + ('más' if diff > 0 else 'menos') + ' verdor medio.'
    elif key == 's2_bsi':
        text += ('Mayor' if diff > 0 else 'Menor') + ' señal de suelo desnudo en B. Revisa la pendiente, el laboreo y la cubierta vegetal.'
    elif key == 's2_nbr':
        before, after = sorted(days)
        dnbr = diff if stats.get('difference_kind') == 'dnbr' else (-diff if before == days[0] else diff)
        text += (f'dNBR cronológico {_num(dnbr, 4, sign=True)}. ' +
                 ('El descenso del NBR merece contrastarse con el perímetro y la fecha de un posible incendio.'
                  if dnbr > 0 else 'El aumento del NBR puede acompañar la recuperación de la cubierta.'))
    return text.strip()


def _calendar(key, days, lat, lon, stats, land):
    first, last = days
    interval = abs((last - first).days)
    parts = [f'{interval} días entre escenas.' if interval != 1 else 'Un día entre escenas.']
    if last < first:
        parts.append('B es anterior a A. El dNBR utiliza B − A, de forma cronológica.'
                     if key == 's2_nbr' and stats.get('difference_kind') == 'dnbr' else
                     'B es anterior a A. El signo del mapa sigue siendo B − A.')
    if key in ('s2_ndmi', 's2_ndvi', 's2_nbr'):
        a, b = _season(first, lat), _season(last, lat)
        if a != b:
            parts.append('El ciclo estacional puede explicar parte del cambio.')
            if (key == 's2_ndmi' and 36 <= lat <= 44 and -10 <= lon <= 4.5
                    and abs(stats.get('change', 0)) > stats.get('threshold', 0)):
                if ((a == 'verano' and b in ('otoño', 'invierno') and stats['change'] > 0)
                        or (b == 'verano' and a in ('otoño', 'invierno') and stats['change'] < 0)):
                    parts.append('El menor NDMI en verano es compatible con la sequedad estival.')
        elif interval > 300:
            parts.append('Contrasta otras imágenes de la misma época para valorar la variación interanual.')
        cover = land.get('cover', '').lower()
        if any(term in cover for term in ('regadío', 'cultiv', 'labor', 'arroz', 'agrícola', 'viñedo')):
            parts.append('La siembra, la cosecha y el riego también pueden modificar la señal.')
        elif any(term in cover for term in ('bosque', 'forestal', 'matorral')):
            parts.append('En las masas forestales, comprueba si el cambio sigue límites de cortas o laderas en sombra.')
        parts.append('Dos escenas no establecen la normalidad del índice.')
    return ' '.join(parts)


def _precipitation(rows, rain, key, stats):
    lines = []
    for row in rows:
        record = rain.get(row['day'][:10])
        if not record:
            lines.append(row['label'] + ' sin serie completa.')
            continue
        description = (f"{row['label']} · {_num(record['mm7'])} mm en 7 días y "
                       f"{_num(record['mm30'])} mm en 30 días.")
        if record.get('normal30') is not None and record.get('percentile30') is not None:
            p = record['percentile30']
            description += (f" Media de 30 días en 1991–2020, {_num(record['normal30'])} mm. "
                            f"Percentil {_num(p, 0)}.")
            if p <= 10:
                description += ' Periodo especialmente seco.'
            elif p >= 90:
                description += ' Periodo especialmente lluvioso.'
        lines.append(description)
    if len(rows) == 2 and all(r['day'] in rain for r in rows) and key in ('s2_ndmi', 's2_ndvi'):
        change = stats.get('change')
        rain_delta = rain[rows[1]['day']]['mm30'] - rain[rows[0]['day']]['mm30']
        if change and abs(change) > stats.get('threshold', 0.) and abs(rain_delta) >= .1:
            if change * rain_delta > 0:
                lines.append('La fecha con más lluvia previa también tiene un índice mayor. Esa coincidencia por sí sola no identifica la causa.')
            else:
                lines.append('El índice es menor en la fecha con más lluvia previa. Conviene revisar la estacionalidad y la distribución de la lluvia.')
    if rain:
        lines.append('Estimación regional para la celda de referencia. Un mes seco por sí solo no confirma una sequía.')
    return '\n'.join(lines)


def reading(key, rows, stats, zone, latitude, longitude, land, rain, masked):
    """Use individual dates for weather summaries and common pixels for changes."""
    pair = len(rows) == 2
    days = [date.fromisoformat(row['day'][:10]) for row in rows]
    valid = stats['valid_cells']
    coverage = stats['valid_pct']
    sections = [_observation(row, key, stats, latitude) for row in rows]
    if pair:
        from .satellite_difference import label
        sections.append((label(stats), _change(key, stats, days) if valid else
                         'Sin píxeles válidos comunes. No se puede comparar la zona seleccionada.'))
    quality = ('Cobertura común del ' if pair else 'Cobertura del ') + _pct(coverage) + '.'
    if rows and 'basin' in rows[0]:
        quality += ' El cálculo excluye el buffer.'
        if 'intervals' in rows[0]['basin']:
            quality += ' Las cifras proceden de las clases de la leyenda. Se excluyen los píxeles sin valor.'
    if valid and coverage < 50:
        quality += ' Se observa menos de la mitad. Evita extrapolar al conjunto de la zona.'
    elif pair and valid and coverage < 100:
        quality += ' El cambio se refiere solo a los píxeles compartidos.'
    if stats.get('coarse'):
        quality += ' La zona es menor que la malla. La interpretación es orientativa.'
    if key.startswith('s2_') and not masked:
        quality += ' Nubes y sombras sin filtrar.'
    sections.append((zone, quality))
    if valid and pair and 'T' in rows[0]['day']:
        from datetime import datetime
        a, b = [datetime.strptime(r['day'], '%Y-%m-%dT%H:%MZ') for r in rows]
        minutes = round(abs((b - a).total_seconds()) / 60)
        sections.append(('Intervalo', f'{minutes} min entre observaciones.' +
                         (' B es anterior a A.' if b < a else '')))
    elif valid and pair:
        sections.append(('Lectura de las fechas', _calendar(key, days, latitude, longitude, stats,
                                                           land if zone == 'Cuenca' else {})))
    if key not in ('s2_ndvi', 's2_nbr', 's2_rgb') or not pair:
        sections.append(('Qué indica', guide(key)))
    location = f"{_num(abs(latitude), 3)}° {'N' if latitude >= 0 else 'S'} · {_num(abs(longitude), 3)}° {'E' if longitude >= 0 else 'O'}"
    if land.get('cover'):
        location += f". CLC2000 · {land['cover']} ({_pct(land['cover_pct'])})"
    if land.get('soil'):
        location += f". Grupo hidrológico HYSOGs {land['soil']} ({_pct(land['soil_pct'])})"
        rate = {'A': 'rápida', 'B': 'moderada', 'C': 'lenta', 'D': 'muy lenta'}.get(land['soil'])
        if rate:
            location += f". En este grupo, la infiltración suele ser {rate} con el suelo muy húmedo"
    if not land.get('cover') or not land.get('soil'):
        location += '. Sin datos suficientes de ' + ' y '.join(
            label for name, label in (('cover', 'CLC2000'), ('soil', 'HYSOGs')) if not land.get(name))
    sections.append(('Contexto de la cuenca', location + '.'))
    if rain is not None:
        sections.append(('Lluvia previa · NASA POWER', _precipitation(rows, rain, key, stats)))
    return sections
