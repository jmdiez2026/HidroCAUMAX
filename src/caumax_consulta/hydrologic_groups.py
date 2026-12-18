"""Comparable A–D summaries, without changing the existing P0 engine.

IGME conversion follows the published SIOSE2CN code-to-group convention:
https://github.com/pedroiba94/SIOSE2CN/blob/main/Mod4.py
It is a lithological permeability proxy, not a measured soil HSG.
"""
from collections import defaultdict

IGME_SOURCE = 'https://mapas.igme.es/servicios/es/servicio/IGME_Permeabilidad_200/'
HYSOGS_SOURCE = 'https://doi.org/10.3334/ORNLDAAC/1566'
METHOD_SOURCE = 'https://github.com/pedroiba94/SIOSE2CN/blob/main/Mod4.py'
IGME_SUFFIXES = {'MA': 'A', 'A': 'A', 'M': 'B', 'B': 'C', 'MB': 'D'}
DESCRIPTIONS = {
    'A': ('Alta infiltración potencial', 'Menor potencial de escorrentía'),
    'B': ('Infiltración potencial moderada', 'Respuesta intermedia'),
    'C': ('Infiltración potencial lenta', 'Mayor potencial de escorrentía'),
    'D': ('Infiltración potencial muy lenta', 'Alto potencial de escorrentía'),
    'Agua': ('Masa de agua superficial', 'Sin grupo hidrológico de suelo'),
    'Sin datos': ('Superficie sin asignación', 'No clasificada'),
}
COLORS = {'A': '#358b62', 'B': '#9aba55', 'C': '#e4a241', 'D': '#ba534e'}


def igme_group(code, family=''):
    """Only known IGME codes; no implicit assignment of unknown units."""
    if family == 'AGUA' or code == 'AGUA*':
        return 'Agua'
    prefix, _, suffix = str(code).strip().upper().partition('-')
    return IGME_SUFFIXES.get(suffix, 'Sin datos') if prefix in (
        'C', 'Q', 'D', 'V', 'M', 'I', 'E') else 'Sin datos'


def _aggregate(entries):
    totals = defaultdict(lambda: [0., 0.])
    for group, area, percent in entries:
        totals[group][0] += area
        totals[group][1] += percent
    return tuple((group, *totals[group]) for group in DESCRIPTIONS
                 if group in ('A', 'B', 'C', 'D') or group in totals)


def igme_balance(result):
    return _aggregate((igme_group(row.code, row.family), row.area_km2, row.percent)
                      for row in result.rows)


def summarize_igme(result):
    """Four soil groups only, percentages relative to the whole basin."""
    return tuple(row for row in igme_balance(result) if row[0] in COLORS)


def summarize_hysogs(rows):
    # Dual groups are D under the natural undrained assumption. Preserve
    # their original percentages for interpretation rather than hiding them.
    dual = [(group, percent) for group, _, percent in rows if '/' in group]
    values = _aggregate(('D' if group in ('A/D', 'B/D', 'C/D', 'D/D') else
                         group if group in ('A', 'B', 'C', 'D') else 'Sin datos', area, percent)
                        for group, area, percent in rows)
    return values, tuple(dual)


def interpretation(method, rows, dual=()):
    if not rows:
        return 'Pendiente de cálculo de los grupos hidrológicos.'
    def fmt(n):
        return f'{n:.1f}'.replace('.', ',') + ' %'
    shares = {g: p for g, _, p in rows}
    classified = sum(shares.get(g, 0.) for g in 'ABCD')
    if not classified:
        return 'No hay superficie clasificada en grupos A–D. No procede interpretar la respuesta hidrológica.'
    dominant = max('ABCD', key=lambda g: shares.get(g, 0.))
    ab = shares.get('A', 0.) + shares.get('B', 0.)
    cd = shares.get('C', 0.) + shares.get('D', 0.)
    message = (
        f'Predomina el grupo {dominant} ({fmt(shares[dominant])} de la cuenca). '
        f'Los grupos A–B ocupan el {fmt(ab)} y C–D el {fmt(cd)}.\n'
        'Balance hídrico: A–B indican mayor infiltración potencial; C–D una mayor tendencia a '
        'generar escorrentía, a igualdad de cubierta, humedad y pendiente.\n'
        'Durante una sequía, la infiltración puede favorecer el almacenamiento y la recarga; '
        'el caudal de base depende también del acuífero y de su conexión con el cauce.\n'
        'Con lluvia torrencial puede superarse la capacidad de infiltración en todos los grupos. '
        'Las zonas C–D tienden a responder antes, sin que estos porcentajes por sí solos determinen el caudal punta.')
    if dual:
        message += '\nHYSOGs: grupos duales considerados no drenados (D): ' + ', '.join(
            f'{g} {fmt(p)}' for g, p in dual) + '.'
    for g in ('Agua', 'Sin datos'):
        if shares.get(g, 0.) > 0:
            message += f'\n{g}: {fmt(shares[g])}; excluida de A–D.'
    if method == 'igme':
        message += ('\nIGME 1:200.000: equivalencia de SIOSE2CN (muy alta/alta → A; media → B; '
                    'baja → C; muy baja → D). Es una aproximación litológica, no una medición '
                    'del suelo ni de su nivel freático. Pendiente de contraste hidrológico.')
    return message
