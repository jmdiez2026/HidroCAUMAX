"""Bounded decoding and validation for saved raster edits."""
import base64
from math import isfinite
import zlib

import numpy as np


def _require(condition):
    if not condition:
        raise ValueError('Historial de polígonos no válido.')


def polygon_vertices(points):
    # Scene coordinates can be negative in the grey margin around the raster.
    _require(isinstance(points, (list, tuple)) and 3 <= len(points) <= 10000)
    result = []
    for pair in points:
        _require(isinstance(pair, (list, tuple)) and len(pair) == 2)
        _require(all(type(v) in (float, int) and abs(v) <= 100000 and isfinite(v) for v in pair))
        result.append([float(v) for v in pair])
    return result


def pack_bytes(raw):
    return base64.b64encode(zlib.compress(raw)).decode("ascii")


def unpack_bytes(data, size):
    # The compressed input is untrusted. Never allocate from its claimed size.
    _require(isinstance(data, str) and len(data) <= 2 * size + 64)
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(base64.b64decode(data, validate=True), size + 1)
    except (zlib.error, ValueError) as error:
        raise ValueError("Datos comprimidos de revisión no válidos.") from error
    _require(len(raw) == size and decoder.eof and not decoder.unused_data)
    return np.frombuffer(raw, dtype=np.uint8)
