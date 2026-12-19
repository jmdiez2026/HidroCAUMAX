"""Interpret dates, masks and regional precipitation without any remote requests."""
import unittest

import numpy as np

from caumax_consulta.satellite_reading import basin_values, colour_observation, reading


class InterpretationTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(label='A', day='2026-08-13', valid_pct=74., acquisitions=[dict(cloud=9.1)]),
            dict(label='B', day='2026-12-06', valid_pct=68., acquisitions=[dict(cloud=15.5)])]
        self.stats = dict(valid_cells=16771, valid_pct=46.3, mean_a=.1256, mean_b=.1841,
                          change=.0585, threshold=.05, gain_pct=61.9, loss_pct=24.2,
                          stable_pct=13.9, gain_ha=416.32, stable_ha=93.36, loss_ha=163.16)

    def report(self, key='s2_ndmi', zone='Cuenca', rain=None, land=None, masked=True):
        return '\n'.join(' '.join(row) for row in reading(
            key, self.rows, self.stats, zone, 41., -4., land or {}, rain, masked))

    def test_summer_winter_example_limits_to_common_coverage(self):
        report = self.report(land=dict(cover='Coníferas', cover_pct=55., soil='B', soil_pct=80.))
        for value in ('13/08/2026', '06/12/2026', '0,1256', '0,1841', '+0,0585',
                      '9,1 %', '15,5 %', '46,3 %', 'menos de la mitad', '61,9 %', '416,32 ha',
                      'verano', 'invierno', 'Coníferas', 'HYSOGs B', 'vegetación'):
            self.assertIn(value, report)
        self.assertNotIn('NASA POWER', report)

    def test_no_common_samples_and_no_synthetic_means(self):
        self.stats = dict(valid_pct=0., valid_cells=0)
        report = self.report(masked=False, rain={})
        self.assertIn('Sin píxeles válidos comunes', report)
        self.assertIn('sin filtrar', report)
        self.assertNotIn('NDMI medio', report)
        self.assertNotIn('0,0 mm', report)

    def test_reversed_burn_dates_follow_chronology(self):
        self.rows = [dict(self.rows[1], label='A'), dict(self.rows[0], label='B')]
        text = self.report('s2_nbr')
        self.assertIn('B es anterior', text)
        self.assertIn('dNBR cronológico +0,0585', text)
        self.assertIn('posible incendio', text)

    def test_rain_has_its_own_reference_and_contrasts_with_change(self):
        rain = {self.rows[0]['day']: dict(mm7=5., mm30=13., normal30=48., percentile30=5.),
                self.rows[1]['day']: dict(mm7=14., mm30=98., normal30=67., percentile30=96.)}
        text = self.report(rain=rain)
        self.assertIn('13,0 mm', text)
        self.assertIn('1991–2020', text)
        self.assertIn('especialmente seco', text)
        self.assertIn('especialmente lluvioso', text)
        self.assertIn('coincidencia', text)
        self.assertIn('regional', text)
        self.assertLess(text.index('Contexto de la cuenca'), text.index('Lluvia previa · NASA POWER'))
        self.assertNotIn('especialmente seco', self.report(rain={self.rows[1]['day']:dict(mm7=4., mm30=7.)}))

    def test_tolerance_is_distinct_from_historical_normality(self):
        self.stats.update(stable_pct=100., stable_ha=672.84, gain_pct=0., loss_pct=0., threshold=.4)
        text = self.report('s2_ndvi', 'Solo buffer', land=dict(cover='Tierras de labor', cover_pct=66.))
        self.assertIn('dentro de la tolerancia', text)
        self.assertIn('Solo buffer', text)
        self.assertNotIn('cosecha', text)
        self.assertNotIn('más verdor', text)

    def test_single_colour_image_green_is_not_vegetation_cover(self):
        data = np.array([[[1, 0, 0]], [[2, 0, 1]], [[0, 0, 0]], [[255, 255, 0]]], dtype=np.uint8)
        row = colour_observation(data, data[3] > 0)
        self.assertEqual(row['green_pct'], 50.)
        self.rows = [dict(self.rows[0], **row)]
        self.stats = dict(valid_pct=100., valid_cells=2)
        text = self.report('s2_rgb')
        self.assertIn('canal verde', text)
        self.assertNotIn('Cambio B', text)

    def test_gibs_colours_do_not_yield_fake_precipitation_or_temperature(self):
        self.stats = dict(valid_pct=100., valid_cells=2, coarse=True)
        text = self.report('gibs_precipitation')
        self.assertIn('leyenda', text)
        self.assertIn('tasa', text)
        self.assertIn('menor que la malla', text)
        self.assertNotIn('mm en', text)

    def test_class_bounds_are_rounded_outwards_and_never_averaged_to_a_point(self):
        sample = dict(unit='mm/h', intervals={'mean': [.413914, .438442],
                                              'max': [53.0884, None], 'min': [.1, .1059]})
        self.assertEqual(basin_values(sample), ('0,4139–0,4385', '≥ 53,0884', '0,1–0,1059'))

    def test_basin_only_with_partial_radar_coverage_and_no_signal(self):
        sample = dict(covered_cells=10, cells=12, valid_cells=3, valid_pct=25., unit='mm',
                      intervals=dict(mean=[1, 2], min=[.5, 1], max=[2, 4]))
        self.rows[0]['basin'] = sample
        self.rows[1]['basin'] = dict(sample, valid_cells=0, intervals={})
        self.stats = dict(valid_cells=10, valid_pct=100 * 10 / 12)
        text = self.report('aemet_rn1')
        self.assertIn('Media 1–2 mm · Máximo 2–4 mm · Mínimo 0,5–1 mm', text)
        self.assertIn('25,0 % de la cuenca', text)
        self.assertIn('Sin ecos cuantificables', text)
        self.assertNotIn('Media 0,00 mm', text)
