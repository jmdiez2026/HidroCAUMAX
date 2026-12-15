"""Offline contract of the NASA POWER daily point service."""
from datetime import date, timedelta
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import satellite_rain as rain


def window(day, value):
    day = date.fromisoformat(day)
    return {(day - timedelta(days=i)).strftime('%Y%m%d'): value for i in range(1, 31)}


class RainTests(unittest.TestCase):
    def setUp(self):
        self.values = window('2024-03-01', 1)
        self.document = {
            'header': {'time_standard': 'UTC', 'fill_value': -999.0},
            'parameters': {'PRECTOTCORR': {'units': 'mm/day'}},
            'properties': {'parameter': {'PRECTOTCORR': self.values}},
        }
        opener = self.enterContext(patch.object(rain, 'build_opener'))
        self.request = opener.return_value.open
        self.request.side_effect = lambda *a, **k: io.BytesIO(json.dumps(self.document).encode())

    def context(self, days=('2024-03-01',), cancelled=lambda: False):
        return rain.rain_context(40.4001, -3.7001, days, cancelled)

    def test_one_request_for_both_scenes_excludes_scene_day_and_includes_leap_day(self):
        self.values['20240229'] = 5
        self.values['20240301'] = 12
        self.values['20240302'] = 99
        rows = self.context(['2024-03-01', '2024-03-02'])
        self.assertEqual(rows['2024-03-01'], dict(mm7=11., mm30=34., source='NASA POWER'))
        self.assertEqual(rows['2024-03-02'], dict(mm7=22., mm30=45., source='NASA POWER'))
        self.request.assert_called_once()
        req, = self.request.call_args.args
        self.assertTrue(0 < self.request.call_args.kwargs['timeout'] <= 20)
        url = urlsplit(req.full_url)
        self.assertEqual(url.scheme, 'https')
        self.assertEqual(url.netloc, 'power.larc.nasa.gov')
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        self.assertEqual(query, {'parameters': 'PRECTOTCORR', 'community': 'AG', 'format': 'JSON',
                                 'time-standard': 'UTC', 'latitude': '40.4', 'longitude': '-3.7',
                                 'start': '19910130', 'end': '20240301'})

    def test_seasonal_reference_across_new_year_and_tied_midrank(self):
        self.values.clear()
        for year in range(1991, 2021):
            self.values.update(window(f'{year}-01-01', 0 if year <= 2000 else 1))
        self.values.update(window('2023-01-01', 0))
        self.values.update(window('2024-01-01', 1))
        a, b = self.context(['2023-01-01', '2024-01-01']).values()
        self.assertIn('start=19901202', self.request.call_args.args[0].full_url)
        self.assertEqual(a['mm30'], 0.)
        self.assertEqual(a['normal30'], 20.)
        self.assertAlmostEqual(a['percentile30'], 100 * 5 / 30)
        self.assertAlmostEqual(b['percentile30'], 100 * 20 / 30)
        self.values.pop('19901202')
        self.assertEqual(self.context(['2024-01-01'])['2024-01-01'],
                         dict(mm7=7., mm30=30., source='NASA POWER'))

    def test_leap_scene_has_totals_without_manufactured_reference(self):
        self.values.update(window('2024-02-29', 0.1))
        self.assertEqual(self.context(['2024-02-29', '2024-02-29']),
                         {'2024-02-29': dict(mm7=0.7, mm30=3., source='NASA POWER')})
        self.assertIn('start=20240130', self.request.call_args.args[0].full_url)
        self.assertIn('end=20240228', self.request.call_args.args[0].full_url)

    def test_no_fill_for_invalid_days_keep_other_scene(self):
        self.values.update(window('2023-09-11', 0))
        self.document['header']['fill_value'] = 777
        for bad in (777, -999, -0.5, None, False, '0', float('nan'), float('inf')):
            with self.subTest(value=bad):
                self.values['20240202'] = bad
                self.assertEqual(self.context(['2024-03-01', '2023-09-11']),
                                 {'2023-09-11': dict(mm7=0., mm30=0., source='NASA POWER')})
        del self.values['20240202']
        self.assertEqual(self.context(), {})

    def test_cancellation_before_during_and_after_network(self):
        with self.assertRaises(InterruptedError):
            self.context(cancelled=lambda: True)
        self.request.assert_not_called()
        with self.assertRaises(InterruptedError):
            self.context(cancelled=lambda: self.request.called)
        self.assertTrue(self.request.called)
        with patch.object(rain, '_totals', wraps=rain._totals) as totals:
            with self.assertRaises(InterruptedError):
                self.context(cancelled=lambda: totals.called)

    def test_bounded_request_and_bad_payloads(self):
        for invalid in (b'not-json', b'[]', b'{}', b' ' * (rain._MAX_BYTES + 1)):
            self.request.side_effect = lambda *a, **k: io.BytesIO(invalid)
            with self.assertRaises(ValueError):
                self.context()
        self.request.side_effect = TimeoutError
        with self.assertRaisesRegex(RuntimeError, 'NASA POWER'):
            self.context()

    def test_units_and_time_standard_cannot_change_silently(self):
        self.document['header']['time_standard'] = 'LST'
        with self.assertRaises(ValueError):
            self.context()
        self.document['header']['time_standard'] = 'UTC'
        self.document['parameters']['PRECTOTCORR']['units'] = 'mm/hour'
        with self.assertRaises(ValueError):
            self.context()

    def test_invalid_or_out_of_coverage_inputs_do_not_send_requests(self):
        nan = float('nan')
        for lat, lon in ((nan, -4), (30, nan), (91, 0), (0, -181)):
            with self.assertRaises(ValueError):
                rain.rain_context(lat, lon, ['2024-03-01'])
        for days in ([], ['2024-03-01'] * 3, ['20240301'], ['2023-02-29'], '2024-03-01'):
            with self.assertRaises(ValueError):
                self.context(days)
        self.assertEqual(self.context(['1981-01-30', '9999-12-31']), {})
        self.request.assert_not_called()


if __name__ == '__main__':
    unittest.main()
