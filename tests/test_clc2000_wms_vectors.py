"""Check the historical WMS vector source and the original CLC class codes."""

from email.message import Message
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import clc2000_wms_vectors as source


class _Response(BytesIO):
    def __init__(self, data, mime=source._KML_FORMAT):
        super().__init__(data)
        self.headers = Message()
        self.headers['Content-Type'] = mime


def _kml(code='211'):
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document><Folder><name>corine2000</name><Placemark><name>polygon</name>
    <description><![CDATA[<ul class="textattributes">
      <li><strong><span class="atr-name">id_polygon</span>:</strong>
          <span class="atr-value">official-id</span></li>
      <li><strong><span class="atr-name">codigo_n3</span>:</strong>
          <span class="atr-value">{code}</span></li>
    </ul>]]></description>
    <MultiGeometry>
      <Point><coordinates>-4.5,42.1,0</coordinates></Point>
      <Polygon><outerBoundaryIs><LinearRing>
        <coordinates>-4.5,42.1,0 -4.4,42.1,0 -4.4,42.2,0 -4.5,42.2,0 -4.5,42.1,0</coordinates>
      </LinearRing></outerBoundaryIs></Polygon>
    </MultiGeometry>
  </Placemark></Folder></Document>
</kml>'''.encode()


class HistoricalWmsVectorsTests(unittest.TestCase):
    extent = (375000, 4654000, 380000, 4659000)

    def test_requests_vector_kml_and_preserves_coded_polygon_without_label_point(self):
        with patch.object(source, 'urlopen', return_value=_Response(_kml())) as fetch:
            result = source.fetch_historical_wms_vectors(self.extent)
        request = fetch.call_args.args[0]
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(urlsplit(request.full_url).scheme, 'https')
        params = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(params['LAYERS'], ['corine2000'])
        self.assertEqual(params['FORMAT'], ['application/vnd.google-earth.kml+xml'])
        self.assertEqual(params['FORMAT_OPTIONS'], ['kmscore:100'])
        self.assertEqual(params['CRS'], ['EPSG:25830'])
        self.assertEqual(result['crs']['properties']['name'], 'EPSG:4326')
        self.assertEqual(len(result['features']), 1)
        self.assertEqual(result['features'][0]['properties']['clc_code'], '211')
        self.assertEqual(result['features'][0]['geometry']['type'], 'MultiPolygon')
        self.assertEqual(result['features'][0]['geometry']['coordinates'][0][0][0], [-4.5, 42.1])

    def test_deduplicates_whole_polygons_across_tiles_and_rejects_conflicts(self):
        extent = (375000, 4654000, 379000, 4654200)
        with patch.object(source, '_MAX_IMAGE_SIDE', 48):
            with patch.object(source, 'urlopen', side_effect=[_Response(_kml()), _Response(_kml())]) as fetch:
                result = source.fetch_historical_wms_vectors(extent)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(len(result['features']), 1)
            with patch.object(source, 'urlopen',
                              side_effect=[_Response(_kml()), _Response(_kml('312'))]):
                with self.assertRaisesRegex(RuntimeError, 'contradictorios'):
                    source.fetch_historical_wms_vectors(extent)

    def test_rejects_unexpected_or_incomplete_payloads_and_checks_cancellation_before_access(self):
        for response, text in (
            (_Response(b'<ServiceException/>', 'text/xml'), 'no devolvió'),
            (_Response(_kml()[:-6]), 'no es válida'),
            (_Response(_kml('999')), 'sin código'),
        ):
            with self.subTest(text=text):
                with patch.object(source, 'urlopen', return_value=response):
                    with self.assertRaisesRegex(RuntimeError, text):
                        source.fetch_historical_wms_vectors(self.extent)
        with patch.object(source, 'urlopen') as fetch:
            with self.assertRaises(InterruptedError):
                source.fetch_historical_wms_vectors(self.extent, cancelled=lambda: True)
            fetch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
