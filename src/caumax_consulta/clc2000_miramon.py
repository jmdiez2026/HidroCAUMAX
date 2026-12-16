"""Verified national CLC2000 polygon inventory from the MiraMon collection."""

import hashlib
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
import zlib

from .clc2000_source import CLC_ATTRIBUTION, _check_cancelled


MIRAMON_NAME = 'CLC2000 España · IGN v2 · MiraMon'
MIRAMON_DATASET_URL = 'https://www.miramon.cat/SPA/ColleccionsPreferides.htm'
MIRAMON_ATTRIBUTION = (f'{CLC_ATTRIBUTION} · IGN v2 · AEMA · '
                       'Colección MiraMon (CREAF y Dpto. de Geografía UAB)')
_URL = 'https://www.miramon.cat/mmupdate/ColleccionsTipiques/EspanyaAmbCorine2000.mmz'
_STEM = 'Corine_lonlat_wgs84'

# The 2026-10-05 MMZ contains these contiguous raw DEFLATE streams. Fetch
# only the nine files for the CORINE polygon layer. No filenames or paths
# from the server are used. Each entry is (suffix, compressed bytes, bytes,
# SHA-256 of extracted data). A new edition must be verified before use.
_ARCHIVE_SIZE = 403323455
_START = 43011824
_PARTS = (
    ('.arc', 217981172, 263424032, '38cf9c9170a6b62a43eac49c58c03add9639bfb233077b4450b21bd048e7bccb'),
    ('.nod', 3034931, 7865808, '9223bd7b15f8921708539642920b9897ade195e6f006a5673bcccf20af222260'),
    ('.pol', 13328703, 21534520, '401ef1c49345a52da7eaf58a4aca10eaf2d6c35e9e1f81967d93939ec24f9c1a'),
    ('A.dbf', 9158660, 27124827, '0e45c7f8a00b3d1a8181d104bf0520f296e747ec9bc9256f536b17fd162496af'),
    ('A.rel', 2354, 6264, '1d04f848a4c0a23118dd54a50209c0a3a7a70edf77414c2aaab9b948a53ba0ca'),
    ('N.dbf', 785716, 3026865, '3197cd8eaf49b4f596e7b0f225d528be30a0ccba093ad5c38ec2204ed5018f41'),
    ('N.rel', 2171, 5619, 'c60a250703bb1b5a24fedbf0b843802c3446c0efa0e8859ffcc47349eb20a20d'),
    ('P.dbf', 5750355, 21599881, '30301d39860a01a481da953b4d571ad4a6ec98776750d0e11665ef0478044dd9'),
    ('P.rel', 3045, 9070, 'cb7f731d33d11f5309a60b76a7ad9ea6ae854bdfd978ed8f1af1de4333bc09e2'),
)
_CHUNK = 512 * 1024


def _cache_path():
    from qgis.PyQt.QtCore import QStandardPaths
    root = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
    if root:
        return Path(root) / 'HidroCAUMAX' / 'CLC2000' / 'MiraMon_20261005' / (_STEM + '.pol')
    return None


def _verified(folder, cancelled):
    for suffix, _, size, sha in _PARTS:
        _check_cancelled(cancelled)
        path = folder / (_STEM + suffix)
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
            return False
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            while chunk := stream.read(_CHUNK):
                _check_cancelled(cancelled)
                digest.update(chunk)
        if digest.hexdigest() != sha:
            return False
    return True


def _extract(response, folder, cancelled):
    for suffix, compressed, size, sha in _PARTS:
        digest = hashlib.sha256()
        decoder = zlib.decompressobj(-zlib.MAX_WBITS)
        with (folder / (_STEM + suffix)).open('xb') as target:
            while not decoder.eof:
                _check_cancelled(cancelled)
                chunk = decoder.unconsumed_tail
                if not chunk and compressed:
                    chunk = response.read(min(compressed, _CHUNK))
                    if not chunk:
                        return False
                    compressed -= len(chunk)
                # zlib can retain pending output after it consumed the final
                # byte of a highly compressed stream. Drain it in bounded blocks.
                data = decoder.decompress(chunk, min(size + 1, _CHUNK))
                if len(data) > size or decoder.unused_data or (not chunk and not data and not decoder.eof):
                    return False
                target.write(data)
                digest.update(data)
                size -= len(data)
        if compressed or size or digest.hexdigest() != sha:
            return False
    return not response.read(1)


def _download(folder, cancelled):
    length = sum(part[1] for part in _PARTS)
    interval = f'{_START}-{_START + length - 1}'
    request = Request(_URL, headers={'User-Agent': 'HidroCAUMAX QGIS',
                                     'Accept-Encoding': 'identity', 'Range': f'bytes={interval}'})
    _check_cancelled(cancelled)
    with urlopen(request, timeout=30) as response:
        if (response.status != 206
                or response.headers.get('Content-Range') != f'bytes {interval}/{_ARCHIVE_SIZE}'
                or response.headers.get('Content-Length') != str(length)):
            return False
        return _extract(response, folder, cancelled)


def get_miramon_path(cancelled=None):
    """Return a checked .pol or None. Always propagate an explicit cancellation."""
    _check_cancelled(cancelled)
    try:
        path = _cache_path()
        if path is None or path.parent.is_symlink():
            return None
        folder = path.parent
        if _verified(folder, cancelled):
            return path
        folder.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=folder.parent) as temp:
            pending = Path(temp) / folder.name
            pending.mkdir()
            complete = _download(pending, cancelled)
            _check_cancelled(cancelled)
            if not complete:
                return None
            if not folder.exists():
                # Publish the entire new inventory in a single rename.
                try:
                    pending.replace(folder)
                except OSError:
                    # A second worker may have finished the same download.
                    if folder.is_symlink() or not _verified(folder, cancelled):
                        raise
            elif not _verified(folder, cancelled):
                # Repair a damaged cache only after checking the whole download.
                # All files in the release have immutable content. Preserve any
                # derived indexes and never remove the user's cache directory.
                for suffix, *_ in _PARTS:
                    name = _STEM + suffix
                    (pending / name).replace(folder / name)
        return path
    except InterruptedError:
        raise
    except (OSError, HTTPException, ValueError, zlib.error):
        _check_cancelled(cancelled)
        return None
