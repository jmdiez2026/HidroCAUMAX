"""Offline controls for the HidroMET daily rainfall transfer to the rational method."""
from copy import deepcopy
import json
import math
from pathlib import Path
import tempfile
import unittest

from caumax_consulta.hidromet_rainfall import load_package, quantiles, selected_pd, validate_package


FIXTURE = Path(__file__).parent / 'fixtures' / 'hidromet.hidromet'


class HidrometRainfallTests(unittest.TestCase):
    def setUp(self):
        self.package = load_package(FIXTURE)

    def test_curves_and_aggregates_use_the_requested_period_without_rounding(self):
        # Independent controls calculated with Gumbel, the negative real
        # branch of Lambert W, and the inverse gamma distribution.
        for years, g, s, lp in (
                (2, 59.86420672930663, 71.34366612381018, 58.107587697639715),
                (37.5, 111.77371257830757, 161.32663006548017, 128.1669126502225),
                (500, 153.41771622539937, 256.69057376437996, 211.82223513590006)):
            with self.subTest(years=years):
                actual = quantiles(self.package, years)
                expected = dict(gumbel=g, sqrt_et_max=s, log_pearson_iii=lp,
                                min=min(g, s, lp), mean=(g+s+lp)/3, max=max(g, s, lp))
                self.assertEqual(actual.keys(), expected.keys())
                for name, value in expected.items():
                    self.assertAlmostEqual(actual[name], value, places=8)

    def test_normal_and_negative_log_pearson_iii(self):
        lp = self.package['distributions']['log_pearson_iii']
        for skew, q10, q100, q500 in (
                (0, 93.29136309928225, 133.08104149129727, 160.54511465935585),
                (-1.2, 87.29275172727851, 98.77071526448782, 102.21269603729073)):
            with self.subTest(skew=skew):
                lp.update(skew=skew, normal=skew == 0)
                for row, value in zip(self.package['references'], [q10, q100]):
                    row['log_pearson_iii'] = value
                fit = validate_package(self.package)
                self.assertAlmostEqual(quantiles(fit, 500)['log_pearson_iii'], q500, places=8)

    def test_log_pearson_iii_near_normal_and_exponential_limits(self):
        for skew, q500 in ((.0005, 160.57825088763474), (-.01, 159.8839727096397),
                           (.02, 161.876446433555), (.0200001, 161.87645312039535),
                           (2., 355.30151018332043), (-2., 84.71725662433452)):
            with self.subTest(skew=skew):
                self.package['distributions']['log_pearson_iii']['skew'] = skew
                self.assertAlmostEqual(quantiles(self.package, 500)['log_pearson_iii'], q500, places=7)

    def test_sqrt_probability_mass_at_zero(self):
        self.package['distributions']['sqrt_et_max']['k'] = .5
        self.assertEqual(quantiles(self.package, 2)['sqrt_et_max'], 0.)
        self.assertGreater(quantiles(self.package, 10)['sqrt_et_max'], 0.)

    def test_manual_rain_applies_only_at_its_original_period(self):
        state = dict(package=self.package, period=10., manual=0., choice='cedex')
        self.assertIsNone(selected_pd(None, 10))
        self.assertEqual(selected_pd(state, 10), 0.)
        self.assertIsNone(selected_pd(state, 100))
        state.update(manual=None)
        self.assertIsNone(selected_pd(state, 10))
        for key, value in quantiles(self.package, 37.5).items():
            state.update(choice=key, manual=71.2)
            self.assertEqual(selected_pd(state, 10), 71.2)
            self.assertEqual(selected_pd(state, 37.5), value)
            self.assertEqual(state['manual'], 71.2)
        for manual in (-1, float('nan'), True):
            with self.assertRaises(ValueError):
                selected_pd(dict(state, manual=manual), 10)
        with self.assertRaises(ValueError):
            selected_pd(dict(state, choice='unknown'), 100)

    def test_period_range_is_inclusive_and_rejects_non_numbers(self):
        for period in (None, '100', 1.99, 500.1, math.inf, math.nan, True):
            with self.subTest(period=period), self.assertRaises(ValueError):
                quantiles(self.package, period)

    def test_validation_retains_metadata_without_aliases(self):
        self.package['station'] = {'name': 'Día de ensayo'}
        self.package['sample'].pop('filled_years')
        self.package['extra'] = {'source': 'Prueba'}
        recovered = validate_package(self.package)
        self.assertEqual(recovered, self.package)
        recovered['extra']['source'] = 'Otra'
        self.assertEqual(self.package['extra']['source'], 'Prueba')

    def test_inconsistent_metadata_controls_and_parameters_are_rejected(self):
        for path, invalid in (
                ('schema', 'otro'), ('version', True), ('variable', 'prec'), ('unit', 'mm/h'),
                ('method', 'MLE'), ('sample.n', 3), ('sample.n', 31), ('sample.first_year', 2025),
                ('sample.filled_years', [2001, 2001]), ('sample.filled_years', [1900]),
                ('station.name', '  '), ('station.lon', 181), ('station.lat', -91),
                ('references', []), ('references', self.package['references'][:1]),
                ('references', self.package['references'] * 2),
                ('distributions.gumbel.scale', 0), ('distributions.gumbel.location', True),
                ('distributions.sqrt_et_max.k', -1), ('distributions.sqrt_et_max.alpha', '1'),
                ('distributions.log_pearson_iii.log_base', '10'),
                ('distributions.log_pearson_iii.normal', True),
                ('distributions.log_pearson_iii.mean', 800),
                ('distributions.log_pearson_iii.sigma', math.inf)):
            with self.subTest(path=path, invalid=invalid):
                data = deepcopy(self.package)
                keys = path.split('.')
                obj = data
                for key in keys[:-1]:
                    obj = obj[key]
                obj[keys[-1]] = invalid
                with self.assertRaises(ValueError):
                    validate_package(data)
        for model in self.package['distributions']:
            data = deepcopy(self.package)
            data['references'][0][model] += .01
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, 'no coincide'):
                validate_package(data)

    def test_json_reader_accepts_utf8_bom_and_rejects_corruption(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Consulta.hidromet'
            raw = json.dumps(self.package, ensure_ascii=False)
            path.write_text(raw, encoding='utf-8-sig')
            self.assertEqual(load_package(path), self.package)
            for bad in (raw[:-1], '{"schema":"otro",' + raw[1:], '{"extra":NaN,' + raw[1:],
                        ' ' * (1024*1024) + raw):
                path.write_text(bad, encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_package(path)
