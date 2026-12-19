"""Standalone, printable interpretation sheet for a snapshot of the satellite panel."""
from datetime import datetime
from html import escape
from math import isfinite

from .satellite_guide import guide_html
from .satellite_palettes import RADAR_PPI, RADAR_RAIN, palette
from .satellite_reading import basin_change, basin_values


_NUMERIC = ('s2_ndvi', 's2_ndmi', 's2_nbr', 's2_bsi', 's1_ssm', 'h40b')

_STYLE = """
* { box-sizing:border-box }
html { color:#183747; background:#edf2f2; font:100%/1.55 "Segoe UI",system-ui,sans-serif }
body { margin:auto; max-width:64rem; background:#fff; overflow-wrap:anywhere }
header,main,footer { padding:clamp(1rem,5vw,3rem) }
header { background:#103d49; color:white; border-top:6px solid #21b7a3 }
header p { color:#cae7e7; max-width:56rem }
.brand { font-weight:700; letter-spacing:.08em; text-transform:uppercase; font-size:.84rem }
h1,h2,h3,p,ul,dl,figure { margin:0 0 .85rem }
h1,h2,h3 { line-height:1.24; text-wrap:balance }
h1 { font-size:clamp(1.7rem,4vw,2.4rem); margin:.6rem 0 }
h2 { font-size:1.45rem; color:#07594f; margin-top:1.8rem; padding-top:1.25rem; border-top:1px solid #b8d5d3 }
main > :first-child { margin-top:0; padding-top:0; border-top:0 }
h3 { font-size:1.1rem; color:#124861; margin:1.4rem 0 .55rem }
a { color:#035e9d; text-underline-offset:.18em }
a:focus-visible { outline:3px solid #b85600; outline-offset:.2em }
ul { padding-left:1.25rem }
li { margin:.3rem 0 }
dl,.scale { display:flex; flex-wrap:wrap; gap:.6rem; font-variant-numeric:tabular-nums }
dl div { flex:1 1 11rem; padding:.75rem 1rem; background:#ecf6f5; border-left:3px solid #0e7e72 }
dl .b { background:#eef4fa; border-color:#296291 }
dl .delta { background:#f4f1fa; border-color:#7150a2 }
dt,.hint,figcaption,footer { color:#3e5b68; font-size:.92rem }
dd { font-weight:650; font-size:1.37rem; margin:.1rem 0 0 }
table { width:100%; margin:.65rem 0 1.1rem; border-collapse:collapse; font-size:.95rem;
        font-variant-numeric:tabular-nums }
th,td { border-bottom:1px solid #c8d8dc; text-align:left; vertical-align:top; padding:.55rem .65rem }
th { background:#dfefef; color:#124653; line-height:1.35 }
tbody tr:nth-child(even) { background:#f5f8fa }
.scale { padding:0; gap:.4rem; list-style:none }
.scale li { flex:1 1 4.1rem; margin:0; text-align:center; font-size:.9rem }
.scale i { display:block; height:1.3rem; border:1px solid #0003; border-radius:.2rem; margin-bottom:.2rem }
figcaption { font-weight:600; margin-bottom:.4rem }
.alert { color:#76350a; border-left:.25rem solid #b86615; padding:.75rem 1rem; background:#fff6e4 }
footer { border-top:1px solid #c8d8dc; padding-block:1.1rem }
@media (max-width:32rem) {
    th,td { padding:.42rem .25rem; font-size:.87rem }
    table { table-layout:fixed }
}
@page { size:A4; margin:16mm }
@media print {
    html,body,header,main,footer { background:white; color:#172f39; font-size:10pt; padding:0; max-width:none }
    header { padding-block:8pt; border-bottom:1pt solid #aac3c7 }
    header p { color:inherit }
    h1 { font-size:19pt }
    h2 { font-size:14pt; margin-top:10pt; padding-top:8pt }
    h3 { margin-top:10pt }
    h1,h2,h3,figcaption { break-after:avoid }
    figure,dl,tr,li,p { break-inside:avoid }
    .scale i,dl div,th { print-color-adjust:exact; -webkit-print-color-adjust:exact }
    footer { padding-top:6pt }
}
"""

# Sample published colours at specific values from the NASA GIBS v1.3 XML
# colormaps linked in the guide. These samples are for the scale only.
_LST = ('Temperatura de la superficie (K)', (220, 250, 275, 300, 330),
        ('#4100ff', '#00b3ff', '#66ff12', '#ffff00', '#ff6700'))
_RATES = (.1, 1, 5, 10, 30, 60)
_GIBS = {
    'gibs_lst_day': (_LST,),
    'gibs_lst_night': (_LST,),
    'gibs_cloud_fraction': (('Fracción de nubes (%)', (0, 25, 50, 75, 100),
                             ('#660077', '#0000ff', '#00dc00', '#bb8806', '#ff0005')),),
    'gibs_cloud_top': (('Temperatura del tope nuboso (K)', (200, 230, 260, 280, 300),
                        ('#660777', '#0000aa', '#ffff00', '#6e0000', '#ff0001')),),
    'gibs_precipitation': (
        ('Lluvia (mm/h)', _RATES, ('#00764e', '#c3e400', '#ff4730', '#e70000', '#710000', '#330000')),
        ('Nieve en agua equivalente (mm/h)', _RATES, ('#b1faee', '#4f73c4', '#5f2fe4', '#770bd1', '#69056e', '#3a0330'))),
    'gibs_snow': (('NDSI en la leyenda de nieve', (1, 25, 50, 75, 100),
                   ('#f0f080', '#f0d284', '#f0b489', '#f0968e', '#ff0000')),),
}


def _num(value, decimals=2, sign=False):
    if value is None or not isfinite(value):
        return '—'
    # Avoid a signed negative zero for very small measured changes.
    if not round(float(value), decimals):
        value = 0.
    return format(float(value), ('+' if sign and value else '') + f'.{decimals}f').replace('.', ',').replace('-', '−')


def _pct(value):
    if 0 < value < .05:
        return '&lt;0,1 %'
    if 99.95 <= value < 100:
        return '&gt;99,9 %'
    return _num(value, 1) + ' %'


def _label(number):
    return f'{number:g}'.replace('.', ',').replace('-', '−')


def _scale(title, stops):
    samples = ''.join(
        f'<li><i aria-hidden="true" style="background:{color}"></i>{escape(str(value))}</li>'
        for value, color in stops)
    return (f'<figure><figcaption>{escape(title)}</figcaption>'
            f'<ul class="scale" role="list">{samples}</ul></figure>')


def _scales(key, pair):
    if key == 's2_rgb':
        return (_scale('Color natural de Sentinel-2', (
            ('Rojo · B04', '#b52a31'), ('Verde · B03', '#19845c'), ('Azul · B02', '#276ac1'))) +
            '<p class="hint">La composición reproduce los tres canales visibles. '
            'Para medir cambios de verdor, utiliza el NDVI.</p>')
    if key in _GIBS:
        return (''.join(_scale(title, zip(values, colors)) for title, values, colors in _GIBS[key]) +
                '<p class="hint">Muestras de color para valores de referencia. Consulta la leyenda '
                'de NASA GIBS para ver todos los intervalos y las clases especiales.</p>')
    if key in ('aemet_ppi', 'aemet_rn1', 'aemet_rnn'):
        ppi = key == 'aemet_ppi'
        colors = RADAR_PPI if ppi else RADAR_RAIN
        caption = 'Reflectividad (dBZ)' if ppi else 'Precipitación acumulada (mm)'
        return _scale(caption + ' · Límite inferior de cada clase',
                      ((_label(n), '#' + color) for n, color in colors))
    if key not in _NUMERIC:
        return ''
    name = {'s1_ssm': 'Saturación superficial (%)', 'h40b': 'Intensidad (mm/h)'}.get(key, key[3:].upper())
    change = {'s1_ssm': ' (puntos porcentuales)', 'h40b': ' (mm/h)'}.get(key, '')
    html = _scale(name, ((_label(n), color) for n, color in palette(key)))
    if pair:
        html += _scale(('dNBR (anterior − posterior)' if key == 's2_nbr' else 'Cambio B − A') + change, ((_label(n), c) for n, c in palette(key, True)))
    return (html + '<p class="hint">Los colores corresponden a valores de la escala del visor. '
            'Las muestras tienen el mismo ancho aunque el intervalo entre valores cambie.</p>')


def _when(day):
    try:
        if len(day) == 10:
            moment = datetime.strptime(day, '%Y-%m-%d').strftime('%d/%m/%Y')
        else:
            moment = datetime.strptime(day, '%Y-%m-%dT%H:%MZ').strftime('%d/%m/%Y · %H:%M')
        return f'<time datetime="{escape(day)}">{moment} UTC</time>'
    except ValueError:
        return escape(day)


def _observations(rows):
    items = []
    for row in rows:
        meta = []
        if row.get('valid_pct') is not None:
            meta.append(_pct(row['valid_pct']) + ' del recorte con datos')
        clouds = [tile['cloud'] for tile in row.get('acquisitions', ()) if tile.get('cloud') is not None]
        if clouds:
            qualifier = 'hasta ' if len(clouds) > 1 else ''
            meta.append(qualifier + _pct(max(clouds)) + ' de nubes por tesela')
        if row.get('scene'):
            meta.append(escape(row['scene']))
        detail = ' · '.join(meta) or '—'
        items.append(f'<tr><th scope="row">{row["label"]}</th><td>{_when(row["day"])}</td><td>{detail}</td></tr>')
    return ('<h3>Observaciones</h3><table><thead><tr><th scope="col">Imagen</th>'
            '<th scope="col">Fecha UTC</th><th scope="col">Datos del recorte completo</th></tr></thead>'
            '<tbody>' + ''.join(items) + '</tbody></table>')


def _coverage(stats, pair):
    if not stats:
        return ''
    details = []
    if stats.get('valid_pct') is not None:
        details.append(('Cobertura común del ' if pair else 'Cobertura del ') + _pct(stats['valid_pct']))
    if stats.get('valid_cells') is not None:
        total = ' de ' + str(int(stats['cells'])) if stats.get('cells') is not None else ''
        details.append(f"{int(stats['valid_cells'])}{total} píxeles válidos")
    if stats.get('valid_ha') is not None:
        total = ' de ' + _num(stats['zone_ha']) if stats.get('zone_ha') is not None else ''
        details.append(_num(stats['valid_ha']) + total + ' ha')
    if stats.get('pixel_m2'):
        details.append(_num(stats['pixel_m2']) + ' m² por píxel')
    html = '<p>' + ' · '.join(details) + '</p>' if details else ''
    if stats.get('valid_cells') == 0:
        note = 'Sin píxeles válidos comunes en la zona seleccionada.' if pair else 'Sin píxeles válidos en esta zona.'
        html += f'<p class="alert">{note}</p>'
    elif stats.get('valid_pct', 100) < 50:
        html += '<p class="alert">Se observa menos de la mitad de la zona. Evita extrapolar al conjunto.</p>'
    if stats.get('coarse'):
        html += '<p class="alert">La zona es menor que la malla. Los datos son orientativos.</p>'
    return html


def _classes(stats):
    threshold = stats.get('threshold')
    if threshold is None:
        return ''
    rows = []
    from .satellite_difference import classes
    for key, title in classes(stats):
        ha, pct = stats.get(key + '_ha'), stats.get(key + '_pct')
        if ha is None or pct is None:
            return ''
        text = '&lt;0,01' if 0 < ha < .005 else _num(ha)
        rows.append(f'<tr><th scope="row">{title}</th><td>{text} ha</td><td>{_pct(pct)}</td></tr>')
    return ('<h3>Superficie según el cambio</h3>'
            f'<p>La clase estable incluye las diferencias dentro de la tolerancia de <strong>±{_num(threshold, 3)}</strong>, '
            'incluidos los límites. Los porcentajes se calculan sobre la superficie válida común.</p>'
            '<table><thead><tr><th scope="col">Clase</th><th scope="col">Superficie</th>'
            '<th scope="col">Proporción</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>')


def _basin_table(rows, stats):
    basin = rows[0]['basin']
    unit = escape(basin['unit'])
    body = []
    samples = [(row['label'], row['basin']) for row in rows]
    change = basin_change(stats)
    if change:
        samples.append(('B − A', change))
    for label, sample in samples:
        values = basin_values(sample, change=label == 'B − A')
        cells = ''.join(f'<td>{escape(v)}</td>' for v in values)
        body.append(f'<tr><th scope="row">{escape(label)}</th>{cells}'
                    f'<td>{sample["valid_cells"]} de {sample["cells"]}</td></tr>')
    html = (f'<h3>Estadísticas de la cuenca ({unit})</h3>'
            '<table><thead><tr><th>Imagen</th><th>Media</th><th>Máximo</th><th>Mínimo</th>'
            '<th>Píxeles con valor</th></tr></thead><tbody>' + ''.join(body) + '</tbody></table>'
            '<p class="hint">Cada fecha utiliza sus propios píxeles válidos dentro de la divisoria. '
            'El buffer queda fuera de las estadísticas.</p>')
    if 'intervals' in basin:
        html += ('<p class="hint">Los intervalos indican los límites que permite la leyenda. '
                 'El cálculo abarca únicamente los colores con valor asignado.</p>')
    if change:
        html += '<p class="hint">B − A utiliza únicamente píxeles válidos en ambas fechas.</p>'
    return html


def _values(key, stats, rows):
    if 'basin' in rows[0]:
        return _basin_table(rows, stats)
    if stats.get('valid_cells') == 0:
        return ''
    if key not in _NUMERIC:
        return '<p>La comparación de esta imagen en color es visual.</p>'
    metric = {'s1_ssm': ' %', 'h40b': ' mm/h'}.get(key, '')
    change_unit = ' puntos porcentuales' if key == 's1_ssm' else metric
    tiny = key == 'h40b' and any(0 < abs(stats.get(k) or 0) < .1 for k in ('mean_a', 'mean_b', 'change'))
    decimals = 2 if metric and not tiny else 4
    cards = []
    for row in rows:
        label = row['label']
        mean = stats.get('mean_' + label.lower())
        if mean is not None:
            cards.append(f'<div class="{label.lower()}"><dt>Media {label}</dt>'
                         f'<dd>{_num(mean, decimals)}{metric}</dd></div>')
    pair = len(rows) == 2
    if pair and stats.get('change') is not None:
        change = _num(stats['change'], decimals, sign=True)
        from .satellite_difference import label
        cards.append(f'<div class="delta"><dt>{label(stats)}</dt><dd>{change}{change_unit}</dd></div>')
    if not cards:
        return ''
    html = '<dl>' + ''.join(cards) + '</dl>'
    if pair:
        html += '<p class="hint">Las medias se calculan sobre los mismos píxeles válidos en A y B.</p>'
        if not metric:
            html += _classes(stats)
    if key == 'h40b':
        peaks = []
        for row in rows:
            peak = stats.get('peak_' + row['label'].lower())
            if peak is not None:
                peaks.append(f"{row['label']} · {_num(peak)} mm/h")
        if peaks:
            html += '<p>Máximo espacial en cada instante · ' + ' · '.join(peaks) + '</p>'
    return html


def render(product, rows=(), stats=None, zone='', sections=()):
    """Render a local HTML document without accessing the network, QGIS or the filesystem."""
    key = product['id']
    title = escape(product.get('label') or key)
    rows = tuple(row for row in rows if row.get('label') in ('A', 'B'))
    sections = tuple(sections)
    stats = stats or {}
    resolution = product.get('resolution')
    grid = f'<p>Paso de malla de referencia · {_label(resolution)} m</p>' if resolution else ''
    note = escape(product.get('note', ''))
    credit = escape(product.get('credit', ''))
    if credit and credit not in note:
        note = f'{note} · {credit}' if note else credit
    case = ''
    if rows:
        pair = len(rows) == 2
        case = (f'<h2>Resultados · {escape(zone or "Recorte completo")}</h2>' +
                _coverage(stats, pair) + _values(key, stats, rows) + _observations(rows))
    reading = ''
    if sections:
        reading = '<h2>Interpretación de la consulta</h2>'
        for heading, description in sections:
            body = escape(description).replace('\n', '<br>')
            reading += f'<h3>{escape(heading)}</h3><p>{body}</p>'
    scales = _scales(key, len(rows) == 2)
    if scales:
        scales = '<h2>Escala de color</h2>' + scales
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>{title} · HidroCAUMAX</title>
<style>{_STYLE}</style>
</head>
<body>
<header>
<div class="brand">HidroCAUMAX · Satélite</div>
<h1>{title}</h1>
<p>{note}</p>{grid}
</header>
<main>
{case}
{scales}
{reading}
{guide_html(key)}
</main>
<footer>HidroCAUMAX · Explicación detallada · Horas en tiempo universal coordinado (UTC)</footer>
</body>
</html>"""
