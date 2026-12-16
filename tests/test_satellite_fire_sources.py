"""Validación de parámetros y parsers de fuentes de incendios."""
import unittest
from unittest.mock import patch
from caumax_consulta.satellite_fire_sources import SOURCES, fetch_firms_day, source_manifest

class FireSourcesTests(unittest.TestCase):
    def test_requires_api_key_and_valid_wgs84_bbox(self):
        with self.assertRaisesRegex(ValueError, "clave API"):
            fetch_firms_day((-5, 35, -4, 36), "2025-08-01", "")
        with self.assertRaisesRegex(ValueError, "WGS84"):
            fetch_firms_day((200, 35, 201, 36), "2025-08-01", "test")

    def test_sensor_allowlist_and_date(self):
        with self.assertRaisesRegex(ValueError, "Sensor"):
            fetch_firms_day((-5, 35, -4, 36), "2025-08-01", "test", source="other")
        with self.assertRaises(ValueError):
            fetch_firms_day((-5, 35, -4, 36), "01/08/2025", "test")

    def test_parses_firms_csv_and_records_provenance(self):
        payload = b"latitude,longitude,confidence,frp,acq_date,acq_time,satellite,instrument\n37.1,-5.2,high,12.4,2025-08-01,1230,N20,VIIRS\n"
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size): return payload
        with patch("caumax_consulta.satellite_fire_sources.urlopen", return_value=Response()):
            rows = fetch_firms_day((-6, 36, -4, 38), "2025-08-01", "secret")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["confidence"], "high")
        self.assertNotIn("secret", str(rows))
        manifest = source_manifest(date_before="2025-07-30", date_after="2025-08-01", queried=["firms_viirs"])
        self.assertEqual(manifest["queried"], ["firms_viirs"])
        self.assertGreaterEqual(len(SOURCES), 8)


    def test_errors_are_sanitized_and_non_csv_rejected(self):
        with patch("caumax_consulta.satellite_fire_sources.urlopen", side_effect=OSError("secret")):
            with self.assertRaises(ValueError) as err:
                fetch_firms_day((-5, 35, -4, 36), "2025-08-01", "secret", source="VIIRS_NOAA20_SP")
            self.assertNotIn("secret", str(err.exception))
        from io import BytesIO
        with patch("caumax_consulta.satellite_fire_sources.urlopen", return_value=BytesIO(b"Invalid MAP_KEY")):
            with self.assertRaises(ValueError):
                fetch_firms_day((-5, 35, -4, 36), "2025-08-01", "secret")
