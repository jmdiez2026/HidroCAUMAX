"""Verify official MAPA attributes on an offline projected sample grid."""

import unittest
from unittest.mock import patch

import numpy as np

from caumax_consulta import agroclimate_source as agro
from caumax_consulta.map_services import _AGRO_LAYERS


def feature(value, xmin, xmax, identifier):
    return {
        'objectid': identifier,
        'properties': {'Attribute': value},
        'geometry': {
            'type': 'Polygon',
            'coordinates': [[[xmin, 0], [xmax, 0], [xmax, 2000], [xmin, 2000], [xmin, 0]]],
        },
    }


class AgroclimateSourceTests(unittest.TestCase):
    def test_complete_source_catalogue_and_published_open_intervals(self):
        self.assertEqual(tuple(agro.AGROCLIMATE_BY_KEY), tuple(item[0] for item in _AGRO_LAYERS))
        self.assertEqual(len(agro.AGROCLIMATE_VARIABLES), 17)
        self.assertEqual(agro._class_value(1, '−2 a 0 ºC'), agro.AgroClass(1, '−2 a 0 ºC', -2, 0))
        self.assertEqual(agro._class_value(2, '0,5 - 0,75 P/ETP').upper, .75)
        self.assertEqual(agro._class_value(3, 'Mayor de 0,75 P/ETP').lower, .75)
        self.assertIsNone(agro._class_value(4, 'Más de 6 ºC').upper)

    def test_coverage_mask_only_limits_use_of_authentic_polygon_attributes(self):
        coverage = np.array([[True, True, True], [False, True, True]])
        with patch.object(agro, '_mask', return_value=coverage.copy()), patch.object(
                agro, '_info', side_effect=lambda _, x, y: [feature('14', 0, 1000, 1)] if x < 1000
                else [feature('16', 1000, 3000, 2)]) as identify:
            source = agro.get_source('temperature_mean', (0, 0, 3000, 2000))
        self.assertEqual(identify.call_count, 2)
        np.testing.assert_equal(source.values, np.array([[14., 16., 16.], [np.nan, 16., 16.]]))
        self.assertEqual(source.transform, (0, 1000, 0, 2000, 0, -1000))
        self.assertEqual(source.classes, ())

    def test_factor_r_samples_real_point_values_on_cell_centres(self):
        coverage = np.array([[False, True], [True, True]])
        with patch.object(agro, '_mask', return_value=coverage), patch.object(
                agro, '_factor_point', side_effect=lambda x, y: x / 1000 + y / 10000) as identify:
            source = agro.get_source('r_factor', (0, 0, 2000, 2000))
        self.assertEqual({call.args for call in identify.call_args_list}, {(1500, 1500), (500, 500), (1500, 500)})
        np.testing.assert_allclose(source.values, np.array([[np.nan, 1.65], [.55, 1.55]]))
        self.assertIn('muestreo de valores numéricos publicados', source.provenance)

    def test_cancelled_source_does_not_contact_service(self):
        with patch.object(agro, '_read') as request, self.assertRaises(InterruptedError):
            agro.get_source('aridity', (0, 0, 1000, 1000), cancelled=lambda: True)
        request.assert_not_called()
