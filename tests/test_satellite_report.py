"""Offline satellite reports use values and labels from the selected comparison."""
from html.parser import HTMLParser
import unittest

from caumax_consulta.satellite_report import render


def product(key):
    return dict(id=key, label='Satélite · ' + key, resolution=20, note='Fuente del catálogo')


ROWS = (
    dict(label='A', day='2026-08-13', valid_pct=86., acquisitions=[dict(cloud=9.1), dict(cloud=15.5)]),
    dict(label='B', day='2026-12-06', valid_pct=68.),
)
STATS = dict(valid_cells=40, cells=100, valid_pct=40., valid_ha=1.6, zone_ha=4., pixel_m2=400.,
             mean_a=.1256, mean_b=.1841, change=.0585, threshold=.075,
             loss_pct=25., stable_pct=25., gain_pct=50., loss_ha=.4, stable_ha=.4, gain_ha=.8)


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)


class SatelliteReportTests(unittest.TestCase):
    def test_product_guides_are_standalone_printable_and_use_the_correct_units(self):
        for key, expected in {
            's2_rgb': 'Rojo · B04', 's2_ndvi': 'NDVI =', 's2_ndmi': 'NDMI =',
            's2_bsi': 'BSI =', 's2_nbr': 'dNBR = NBR anterior − NBR posterior',
            'gibs_lst_day': 'Qué buscar durante el día',
            'gibs_lst_night': 'Qué buscar durante la noche',
            'gibs_cloud_fraction': 'Fracción de nubes (%)', 'gibs_cloud_top': 'Temperatura del tope nuboso (K)',
            'gibs_precipitation': 'Lluvia (mm/h)', 'gibs_snow': 'NDSI en la leyenda de nieve',
            'aemet_ppi': 'Reflectividad (dBZ)', 'aemet_rn1': 'en una hora',
            'aemet_rnn': 'en seis horas', 's1_ssm': 'Saturación superficial (%)', 'h40b': '© EUMETSAT',
        }.items():
            with self.subTest(key=key):
                html = render(product(key))
                for term in (expected, 'lang="es"', '@media print', 'viewport', 'Fuentes y documentación',
                             'ESDAC', 'H40B de Meteosat', 'radar de AEMET', 'SSM de Copernicus'):
                    self.assertIn(term, html)
                self.assertNotIn('Resultados ·', html)
                tags = _Tags()
                tags.feed(html)
                self.assertEqual(tags.tags.count('h1'), 1)
                self.assertFalse(set(tags.tags) & {'img', 'script', 'iframe', 'link', 'object'})

    def test_zone_metrics_are_separate_from_scene_coverage_and_clouds(self):
        html = render(product('s2_ndmi'), ROWS, STATS, 'Solo buffer',
                      [('Lectura de las fechas', 'Primera línea\nSegunda línea')])
        for term in ('Solo buffer', 'Cobertura común del 40,0 %', '40 de 100 píxeles', '1,60 de 4,00 ha',
                     '86,0 % del recorte', 'hasta 15,5 %', '13/08/2026 UTC', '06/12/2026 UTC',
                     '0,1256', '0,1841', '+0,0585', '±0,075', '0,80 ha', '50,0 %',
                     'Primera línea<br>Segunda línea'):
            self.assertIn(term, html)

    def test_physical_data_keep_units_and_skip_index_classes(self):
        for key, unit, delta in (('s1_ssm', ' %', ' puntos porcentuales'), ('h40b', ' mm/h', ' mm/h')):
            with self.subTest(key=key):
                rows = (dict(label='A', day='2026-01-02T00:10Z'), dict(label='B', day='2026-01-02T00:20Z'))
                stats = dict(STATS, mean_a=43.25, mean_b=40., change=-3.25)
                html = render(product(key), rows, stats, 'Cuenca')
                self.assertIn('43,25' + unit, html)
                self.assertIn('−3,25' + delta, html)
                self.assertIn('02/01/2026 · 00:10 UTC', html)
                self.assertNotIn('Superficie según el cambio', html)

    def test_no_synthetic_means_for_a_single_date_missing_coverage_or_rgb(self):
        single = render(product('s2_ndvi'), ROWS[:1], dict(mean_a=0., valid_pct=100., valid_cells=10))
        self.assertIn('<dd>0,0000</dd>', single)
        self.assertNotIn('<dt>Media B', single)
        self.assertNotIn('<dt>Cambio B − A', single)
        missing = render(product('s2_nbr'), ROWS, dict(valid_pct=0., valid_cells=0, coarse=True))
        self.assertIn('Sin píxeles válidos comunes', missing)
        self.assertIn('La zona es menor que la malla', missing)
        self.assertNotIn('<dt>Media A', missing)
        for key in ('s2_rgb', 'gibs_cloud_top', 'aemet_ppi'):
            html = render(product(key), ROWS, STATS)
            self.assertNotIn('<dt>Media A', html)
            self.assertNotIn('Superficie según el cambio', html)

    def test_external_strings_are_text_not_html(self):
        payload = '<script>alert(1)</script>'
        html = render(dict(product('s2_ndvi'), label=payload, note=payload),
                      [dict(ROWS[0], scene=payload, day=payload)], STATS, payload, [(payload, payload)])
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_independent_basin_values_survive_absence_of_common_pixels(self):
        stats = dict(valid_cells=0, cells=12, valid_pct=0.)
        a = dict(unit='mm/h', mean=0., max=0., min=0., cells=12, valid_cells=6)
        b = dict(a, mean=3.49, max=8.6)
        rows = [dict(ROWS[0], basin=a), dict(ROWS[1], basin=b)]
        html = render(product('h40b'), rows, stats, 'Cuenca')
        self.assertIn('<td>0,00</td><td>0,00</td><td>0,00</td>', html)
        self.assertIn('<td>3,49</td><td>8,60</td><td>0,00</td>', html)
        self.assertIn('6 de 12', html)
        self.assertNotIn('Cambio medio B − A', html)
        self.assertNotIn('<th scope="row">B − A</th>', html)
        stats.update(valid_cells=4, valid_pct=100/3, change=3., max_change=7., min_change=0.)
        html = render(product('h40b'), rows, stats, 'Cuenca')
        self.assertIn('<th scope="row">B − A</th><td>+3,00</td><td>+7,00</td><td>0,00</td><td>4 de 12</td>', html)
        self.assertNotIn('Las medias se calculan sobre los mismos píxeles', html)

    def test_radar_report_bounds_only_the_classified_part_of_the_basin(self):
        basin = dict(unit='dBZ', intervals=dict(mean=[42., None], max=[72, None], min=[12, 18]),
                     cells=10, valid_cells=2)
        rows = [dict(ROWS[0], basin=basin)]
        html = render(product('aemet_ppi'), rows, dict(cells=10, valid_cells=10, valid_pct=100.), 'Cuenca')
        self.assertIn('Estadísticas de la cuenca (dBZ)', html)
        self.assertIn('<td>≥ 42</td><td>≥ 72</td><td>12–18</td><td>2 de 10</td>', html)
        self.assertIn('límites que permite la leyenda', html)
