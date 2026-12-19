"""One sign convention shared by raster values, statistics and presentation."""

def direction(product, days):
    """Multiplier of B-A: dNBR is chronological earlier minus later."""
    return -1 if product == 's2_nbr' and len(days) == 2 and days[0] < days[1] else 1


def metadata(product, days):
    if product != 's2_nbr' or len(days) != 2:
        return {}
    return {'difference_kind': 'dnbr',
            'difference_order': 'A-B' if direction(product, days) == -1 else 'B-A'}


def label(stats, default='Cambio B − A'):
    if stats.get('difference_kind') == 'dnbr':
        return 'dNBR (' + stats.get('difference_order', 'A-B').replace('-', ' − ') + ')'
    return default


def classes(stats):
    if stats.get('difference_kind') == 'dnbr':
        return (('loss', 'dNBR negativo'), ('stable', 'Estable'), ('gain', 'dNBR positivo'))
    return (('loss', 'Descenso'), ('stable', 'Estable'), ('gain', 'Aumento'))
