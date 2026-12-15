"""Reproducible AEMET timeline, legend and projected RGBA tests, without a network."""
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import satellite_radar as radar


DAY = '2026-03-15'
MADRID = (-3.72, 40.40, -3.69, 40.43)
PPI = 'aemet_ppi'


def _entry(station, raw, code='PPI'):
    instant = raw[-1] if isinstance(raw, list) else raw
    stamp = datetime.fromisoformat(instant).astimezone(timezone.utc).strftime('%y%m%d%H%M%S')
    suffix = {'PPI': 'Z_005_240', 'RN1': '1HR_CAPPI', 'RNN': '6HR_CAPPI'}[code]
    return {'Nombre radar': station, 'Nombre fichero': f'{station}{stamp}.{code}.{suffix}.png',
            'producto': code, 'Fecha': raw, 'subproducto': suffix}


def _png():
    """Transparent radar, external veil and a 12–18 dBZ echo, respectively."""
    data = np.array([[[0, 0, 0, 0], [255, 255, 255, 179], [0, 0, 252, 255]]], dtype=np.uint8)
    src = gdal.GetDriverByName('MEM').Create('', 3, 1, 4)
    for i, channel in enumerate(data.transpose(2, 0, 1)):
        band = src.GetRasterBand(i + 1)
        band.WriteArray(channel)
        band.SetColorInterpretation(gdal.GCI_RedBand + i)
    path = f'/vsimem/hc_radar_test_{uuid4().hex}.png'
    try:
        gdal.GetDriverByName('PNG').CreateCopy(path, src)
        return bytes(gdal.VSIGetMemFileBuffer_unsafe(path))
    finally:
        gdal.Unlink(path)


class RadarTests(unittest.TestCase):
    def setUp(self):
        self.net = self.enterContext(patch.object(radar, 'urlopen'))
        self.cancel = lambda: False
        self.progress = []
        self.scene = dict(product=PPI, station='TJV', date=DAY + 'T09:10Z',
                          filename='TJV260315091000.PPI.Z_005_240.png')

    def search(self, entries, product=PPI, bounds=MADRID):
        self.net.return_value = io.BytesIO(json.dumps([{'Elementos': entries}]).encode())
        return radar.search(product, bounds, DAY, DAY, 100., self.cancel)

    def test_orders_deduplicates_and_prefers_nearest_at_last_observation(self):
        entries = [_entry('ATP', DAY + 'T10:00:00+01:00'),
                   _entry('TJV', DAY + 'T10:00:00+01:00'),
                   _entry('TJV', DAY + 'T09:50:00+01:00'),
                   _entry('TJV', DAY + 'T09:00:00+00:00'),
                   _entry('ATP', DAY + 'T09:40:00+01:00'),
                   _entry('GLD', DAY + 'T12:00:00+01:00')]
        scenes = self.search(entries)
        self.assertEqual([s['date'] for s in scenes], [DAY + 'T08:50Z', DAY + 'T09:00Z'])
        self.assertEqual({s['station'] for s in scenes}, {'TJV'})
        self.assertIn('Torrejón de Velasco', scenes[0]['detail'])
        self.assertTrue(self.net.call_args.args[0].full_url.endswith('/timeline/PPI/PB'))

    def test_newer_reporting_station_beats_stale_nearest_without_mixing(self):
        entries = [_entry('TJV', DAY + 'T10:00:00+01:00'),
                   _entry('ATP', DAY + 'T10:10:00+01:00'),
                   _entry('ATP', DAY + 'T09:50:00+01:00')]
        scenes = self.search(entries)
        self.assertEqual([s['station'] for s in scenes], ['ATP', 'ATP'])
        self.assertEqual([s['date'] for s in scenes], [DAY + 'T08:50Z', DAY + 'T09:10Z'])

    def test_accumulations_use_utc_end_of_interval_even_across_midnight(self):
        for code, start in [('RN1', '2026-03-15T23:00:00+01:00'),
                            ('RNN', '2026-03-15T18:00:00+01:00')]:
            with self.subTest(code=code):
                inside = _entry('TJV', [start, '2026-03-16T00:00:00+01:00'], code)
                outside = _entry('TJV', [start, '2026-03-16T01:00:00+01:00'], code)
                scenes = self.search([inside, outside], 'aemet_' + code.lower())
                self.assertEqual([s['date'] for s in scenes], [DAY + 'T23:00Z'])
                self.assertEqual(scenes[0]['filename'], inside['Nombre fichero'])
                self.assertTrue(self.net.call_args.args[0].full_url.endswith(f'/timeline/{code}/PB'))

    def test_skip_missing_timezone_unknown_station_wrong_product_and_outside_dates(self):
        valid = _entry('TJV', DAY + 'T10:00:00+01:00')
        bad = [{**valid, 'Fecha': raw} for raw in ('2026-03-15T10:00:00', 'n/a', [], None)]
        bad.extend([_entry('ZZZ', DAY + 'T10:10:00+01:00'),
                    _entry('TJV', DAY + 'T10:20:00+01:00', 'RN1'),
                    _entry('TJV', DAY + 'T00:20:00+01:00'),
                    {**valid, 'Nombre radar': 'ATP'}])
        self.assertEqual(self.search(bad), [])

    def test_canaries_and_unreachable_area(self):
        with self.assertRaises(ValueError):
            radar.search(PPI, (13., 52., 14., 53.), DAY, DAY, 0., self.cancel)
        self.net.assert_not_called()
        scenes = self.search([_entry('LPA', DAY + 'T10:00:00+00:00')],
                             bounds=(-16.3, 28.1, -16.1, 28.3))
        self.assertEqual(scenes[0]['station'], 'LPA')
        self.assertTrue(self.net.call_args.args[0].full_url.endswith('/timeline/PPI/CAN'))

    def test_reject_unsafe_names_unknown_station_or_cross_product_before_network(self):
        cases = [dict(station='ZZZ'), dict(product='aemet_rn1')]
        for name in ('TJV../../x.png', 'https://other.invalid/file.png',
                     'TJV260315091000.PPI.Z_005_240.png?param=1',
                     'TJV260315091000.PPI.Z_005_240.png\n',
                     'TJV260315091000.RN1.1HR_CAPPI.png',
                     'ATP260315091000.PPI.Z_005_240.png'):
            cases.append(dict(filename=name))
        for invalid in cases:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                radar.fetch(PPI, {**self.scene, **invalid}, {}, False, self.cancel, self.progress.append)
        self.net.assert_not_called()

    def test_legend_intervals_and_quiet_distinguished_from_unrecognised(self):
        self.assertEqual(radar.category(PPI, (0, 0, 252)), '12–18 dBZ')
        self.assertEqual(radar.category(PPI, (200, 0, 90)), '≥ 72 dBZ')
        for product in ('aemet_rn1', 'aemet_rnn'):
            self.assertEqual(radar.category(product, (0, 30, 255)), '0,5–1 mm')
            self.assertEqual(radar.category(product, (255, 0, 255)), '≥ 256 mm')
        self.assertIn('Sin señal', radar.category(PPI, radar.QUIET))
        self.assertIn('sin clase', radar.category(PPI, (1, 2, 3)))

    def test_projection_preserves_echo_and_separates_quiet_from_outside(self):
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(3857)
        x0, y0 = radar._mercator(-3.7, 40.4)
        x1, y1 = radar._mercator(-3.67, 40.41)
        dx = (x1 - x0) / 3.
        grid = dict(width=5, height=1, gt=(x0 - dx, dx, 0., y1, 0., y0 - y1),
                    wkt=crs.ExportToWkt())
        coords = [[-3.67, 40.4], [-3.67, 40.41], [-3.7, 40.41], [-3.7, 40.4]]
        self.net.side_effect = [io.BytesIO(json.dumps(coords).encode()), io.BytesIO(_png())]
        result = radar.fetch(PPI, self.scene, grid, False, self.cancel, self.progress.append)
        self.assertEqual(result.shape, (4, 1, 5))
        self.assertEqual(result.dtype, np.uint8)
        np.testing.assert_equal(result[3, 0], [0, 100, 0, 255, 0])
        np.testing.assert_equal(result[:3, 0, 1], radar.QUIET)
        np.testing.assert_equal(result[:3, 0, 3], [0, 0, 252])
        self.assertEqual(self.progress[-1], 100.)
        for call, resource in zip(self.net.call_args_list, ('bounds-radar', 'imagen-radar')):
            self.assertTrue(call.args[0].full_url.endswith(f'/{resource}/PPI/' + self.scene['filename']))

    def test_bad_image_and_cancel(self):
        with self.assertRaises(ValueError):
            radar._project(b'<html>error</html>', [], {})
        with self.assertRaises(InterruptedError):
            radar.fetch(PPI, self.scene, {}, False, lambda: True, self.progress.append)
        self.net.assert_not_called()


if __name__ == '__main__':
    unittest.main()
