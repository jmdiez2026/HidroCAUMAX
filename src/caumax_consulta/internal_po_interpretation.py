"""Interpretación local y reproducible a partir de las superficies calculadas."""

from collections import Counter


def _n(value, decimals=1):
    return f'{value:.{decimals}f}'.replace('.', ',')


def interpret_internal_po(stats, info):
    """Use percentages of the basin, not percentages of the row count."""
    rows = (info or {}).get('rows') or []
    mean = (stats or {}).get('mean_mm')
    if not rows or mean is None:
        return ''
    groups, uses = Counter(), Counter()
    steep = classified = 0.
    for row in rows:
        fraction = row['percent']
        groups[row['group']] += fraction
        uses[row['description']] += fraction
        if row['slope'] != '—':
            classified += fraction
            if '≥' in row['slope']:
                steep += fraction
    group, share = groups.most_common(1)[0]
    use, cover = uses.most_common(1)[0]
    lines = [f'El grupo hidrológico {group} ocupa el {_n(share)} % de la cuenca. '
             f'El uso más extenso es «{use}» ({_n(cover)} %).']
    if info.get('soil_method'):
        from .po_soil import NAMES
        lines.insert(0,'Criterio aplicado: '+NAMES[info['soil_method']]+'.')
    if classified:
        lines.append(f'La pendiente interviene en la asignación del Po en el {_n(classified)} % '
                     f'de la cuenca. De la superficie sujeta a ese criterio, el '
                     f'{_n(100 * steep / classified)} % tiene una pendiente ≥ 3 %.')
    low = min(row['po'] for row in rows)
    text = f'El umbral básico medio es de {_n(mean, 2)} mm. '
    if low < max(row['po'] for row in rows):
        first = sum(row['percent'] for row in rows if row['po'] == low)
        text += (f'Con lluvia uniforme, el modelo prevé el inicio de la escorrentía en el '
                 f'{_n(first)} % de la cuenca con menor Po al superar los {_n(low, 2)} mm.')
    else:
        text += 'El modelo asigna el mismo umbral a toda la superficie con datos.'
    lines.append(text)
    if stats.get('status') == 'partial':
        lines.append(f'La media excluye el {_n(100 * (1 - stats["valid_fraction"]), 2)} % sin datos.')
    if stats.get('edited_clip_path'):
        lines.append('Los umbrales incluyen las modificaciones guardadas en el ráster.')
    return '\n'.join(lines)
