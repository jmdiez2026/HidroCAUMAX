"""Check that IGME class attributes and complete polygons survive retrieval."""

import unittest
from unittest.mock import patch

from caumax_consulta import igme_hydrogeology_source as source


def _official_feature(identifier):
    return {
        'geometry': {'type': 'Polygon', 'coordinates': [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
        'properties': {
            'OBJECTID': identifier, 'LITO_PERME': 'D-1', 'LITOL': '12',
            'DES_LITOL': 'Margas y arcillas', 'DES_PERME': 'Formaciones de baja permeabilidad',
            'DES_EDAD': 'OLIGOCENO-MIOCENO', 'EDAD': 'm2,m3', 'PERME': '8',
        },
    }


def _official_page(*identifiers):
    return {'type': 'FeatureCollection', 'crs': {'properties': {'name': 'EPSG:25830'}},
            'features': [_official_feature(identifier) for identifier in identifiers]}


class IgmeHydrogeologySourceTests(unittest.TestCase):
    def test_reads_all_identifier_pages_and_keeps_official_class_fields(self):
        query_results = [{'objectIds': [9, 3, 5]}, _official_page(5, 3), _official_page(9)]
        with patch.object(source, '_PAGE_SIZE', 2), patch.object(source, '_query', side_effect=query_results) as http:
            result = source.fetch_hydrogeology((310000, 4600000, 320000, 4610000))
        self.assertEqual(http.call_args_list[0].args[0]['inSR'], 25830)
        self.assertEqual(http.call_args_list[1].args[0]['outSR'], 25830)
        self.assertEqual(http.call_args_list[1].args[0]['objectIds'], '3,5')
        self.assertEqual(http.call_args_list[2].args[0]['objectIds'], '9')
        self.assertEqual(result['crs']['properties']['name'], 'EPSG:25830')
        self.assertEqual([feature['id'] for feature in result['features']], [3, 5, 9])
        properties = result['features'][0]['properties']
        self.assertEqual(properties['code'], 'D-1,12')
        self.assertEqual(properties['name'], 'Margas y arcillas')
        self.assertEqual(properties['description'], 'Formaciones de baja permeabilidad')

    def test_incomplete_download_never_returns_partial_coverage(self):
        query_results = [{'objectIds': [3, 5]}, _official_page(3)]
        with patch.object(source, '_query', side_effect=query_results):
            with self.assertRaisesRegex(RuntimeError, 'incompleta'):
                source.fetch_hydrogeology((310000, 4600000, 320000, 4610000))

    def test_geojson_without_the_requested_projected_crs_is_rejected(self):
        page = _official_page(3)
        page.pop('crs')
        with patch.object(source, '_query', side_effect=[{'objectIds': [3]}, page]):
            with self.assertRaisesRegex(RuntimeError, 'sistema de coordenadas'):
                source.fetch_hydrogeology((310000, 4600000, 320000, 4610000))

    def test_no_coverage_and_cancelled_queries(self):
        with patch.object(source, '_query', return_value={'objectIds': []}) as http:
            result = source.fetch_hydrogeology((310000, 4600000, 320000, 4610000))
            self.assertEqual(result['features'], [])
            http.assert_called_once()
        with patch.object(source, '_query') as http:
            with self.assertRaises(InterruptedError):
                source.fetch_hydrogeology((310000, 4600000, 320000, 4610000), cancelled=lambda: True)
            http.assert_not_called()
