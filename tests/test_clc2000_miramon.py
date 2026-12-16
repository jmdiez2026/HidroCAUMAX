"""Verify the bounded CLC2000-only MMZ download without a network or GIS session."""

import hashlib
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import clc2000_miramon as source


def _deflate(data):
    compressor = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    return compressor.compress(data) + compressor.flush()


class MiraMonDownloadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'inventory' / (source._STEM + '.pol')
        self.data = {'.arc': b'abc' * 1000, '.pol': bytes(range(250)), 'P.dbf': b'CODE_00_5'}
        self.parts = tuple((suffix, len(_deflate(data)), len(data), hashlib.sha256(data).hexdigest())
                           for suffix, data in self.data.items())
        self.payload = b''.join(map(_deflate, self.data.values()))
        self.interval = f'50-{49 + len(self.payload)}'
        self.enterContext(patch.multiple(source, _ARCHIVE_SIZE=9999, _START=50,
                                         _PARTS=self.parts, _CHUNK=23))
        self.enterContext(patch.object(source, '_cache_path', return_value=self.path))
        self.network = self.enterContext(patch.object(source, 'urlopen'))
        self.network.return_value = self.response()

    def response(self, data=None, status=206, **headers):
        response = BytesIO(self.payload if data is None else data)
        response.status = status
        response.headers = {'Content-Length': str(len(self.payload)),
                            'Content-Range': f'bytes {self.interval}/9999', **headers}
        return response

    def test_only_the_polygon_bundle_is_requested_and_reused_offline(self):
        self.assertEqual(source.get_miramon_path(), self.path)
        request = self.network.call_args.args[0]
        self.assertEqual(request.full_url, source._URL)
        self.assertEqual(request.get_header('Range'), f'bytes={self.interval}')
        self.assertEqual(request.get_header('Accept-encoding'), 'identity')
        self.assertEqual({p.name: p.read_bytes() for p in self.path.parent.iterdir()},
                         {source._STEM + suffix: data for suffix, data in self.data.items()})
        self.network.side_effect = AssertionError('The verified cache must work offline')
        self.assertEqual(source.get_miramon_path(), self.path)
        self.network.assert_called_once()

    def test_ignored_range_wrong_archive_or_incomplete_body_never_becomes_a_layer(self):
        for reason, response in (
            ('whole file', self.response(status=200)),
            ('wrong offset', self.response(**{'Content-Range': 'bytes 0-5/9999'})),
            ('new edition', self.response(**{'Content-Range': f'bytes {self.interval}/10000'})),
            ('wrong length', self.response(**{'Content-Length': '12'})),
            ('truncated', self.response(self.payload[:-1])),
            ('extra bytes', self.response(self.payload + b'other data')),
            ('corrupt stream', self.response(b'\xff' + self.payload[1:])),
        ):
            with self.subTest(reason=reason):
                self.network.return_value = response
                self.assertIsNone(source.get_miramon_path())
                self.assertEqual(list(self.root.iterdir()), [])

    def test_output_is_bounded_and_all_component_digests_are_checked(self):
        suffix, packed, size, sha = self.parts[-1]
        for expected_size, expected_sha in ((size - 1, sha), (size + 1, sha), (size, '0' * 64)):
            parts = (*self.parts[:-1], (suffix, packed, expected_size, expected_sha))
            with self.subTest(size=expected_size), patch.object(source, '_PARTS', parts):
                self.network.return_value = self.response()
                self.assertIsNone(source.get_miramon_path())
                self.assertEqual(list(self.root.iterdir()), [])

    def test_same_size_corruption_is_detected_and_repaired_after_reconnection(self):
        self.assertEqual(source.get_miramon_path(), self.path)
        dbf = self.path.with_name(source._STEM + 'P.dbf')
        dbf.write_bytes(b'?' * len(self.data['P.dbf']))
        extra = self.path.parent / 'other.txt'
        extra.write_bytes(b'preserve')
        self.network.side_effect = OSError('offline')
        self.assertIsNone(source.get_miramon_path())
        self.assertEqual(self.path.read_bytes(), self.data['.pol'])
        self.network.side_effect = None
        self.network.return_value = self.response()
        self.assertEqual(source.get_miramon_path(), self.path)
        self.assertEqual(dbf.read_bytes(), self.data['P.dbf'])
        self.assertEqual(extra.read_bytes(), b'preserve')

    def test_cancellation_before_and_during_extraction_does_not_publish_partial_data(self):
        with self.assertRaises(InterruptedError):
            source.get_miramon_path(lambda: True)
        self.network.assert_not_called()
        stream = self.network.return_value
        with self.assertRaises(InterruptedError):
            source.get_miramon_path(lambda: stream.tell() > self.parts[0][1])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_cancelling_cache_validation_preserves_existing_inventory(self):
        self.assertEqual(source.get_miramon_path(), self.path)
        checks = iter((False, False, True))
        with self.assertRaises(InterruptedError):
            source.get_miramon_path(lambda: next(checks, True))
        self.assertEqual(source.get_miramon_path(), self.path)
        self.network.assert_called_once()

    def test_missing_cache_directory_configuration_skips_download(self):
        with patch.object(source, '_cache_path', return_value=None):
            self.assertIsNone(source.get_miramon_path())
        self.network.assert_not_called()
