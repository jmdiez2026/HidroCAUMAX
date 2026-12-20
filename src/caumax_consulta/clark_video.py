"""Self-contained Motion JPEG MP4 writer. One sample per chunk, millisecond time base."""
from struct import pack
from qgis.PyQt.QtCore import QBuffer, QIODevice, QSaveFile


def _box(name, *parts):
    body = b''.join(parts)
    return pack('>I4s', len(body)+8, name) + body


def _ints(*values):
    return pack('>'+'I'*len(values), *values)


def _metadata(width, height, delay, sizes, offsets):
    count = len(sizes)
    duration = count * delay
    matrix = _ints(65536,0,0,0,65536,0,0,0,1<<30)
    timing = _ints(0,0,0,1000,duration)
    movie = _box(b'mvhd', timing, _ints(65536,1<<24,0,0), matrix, bytes(24), _ints(2))
    track = _box(b'tkhd', _ints(7,0,0,1,0,duration), bytes(16), matrix, _ints(width<<16,height<<16))
    media = _box(b'mdhd', timing, pack('>HH',0x55c4,0))
    handler = _box(b'hdlr', bytes(8), b'vide', bytes(12), b'ModClark\0')
    source = _box(b'dinf', _box(b'dref', _ints(0,1), _box(b'url ',_ints(1))))
    jpeg = _box(b'jpeg', _ints(0,1), bytes(16), pack('>HH',width,height),
                _ints(72<<16,72<<16,0), b'\0\1', bytes(32), pack('>HH',24,65535))
    samples = _box(b'stbl', _box(b'stsd',_ints(0,1),jpeg),
                   _box(b'stts',_ints(0,1,count,delay)), _box(b'stsc',_ints(0,1,1,1,1)),
                   _box(b'stsz',_ints(0,0,count,*sizes)),
                   _box(b'co64',_ints(0,count),pack('>'+'Q'*count,*offsets)))
    info = _box(b'minf', _box(b'vmhd',_ints(1,0,0)), source, samples)
    return _box(b'moov', movie, _box(b'trak',track,_box(b'mdia',media,handler,info)))


def save_mp4(path, frames, delay):
    output = QSaveFile(str(path))
    if not output.open(QIODevice.WriteOnly):
        raise OSError(output.errorString())

    def write(data):
        if output.write(data) != len(data):
            raise OSError(output.errorString())

    sizes, offsets = [], []
    try:
        write(_box(b'ftyp', b'isom', _ints(512), b'isomiso2mp41'))
        start = output.pos()
        write(pack('>I4sQ',1,b'mdat',0))
        for image in frames:
            buffer = QBuffer()
            buffer.open(QIODevice.WriteOnly)
            if not image.save(buffer,'JPEG',91):
                raise OSError('No se pudo codificar el fotograma.')
            offsets.append(output.pos())
            sizes.append(buffer.size())
            write(buffer.data())
        if not sizes:
            raise ValueError('No hay fotogramas.')
        end = output.pos()
        if not output.seek(start+8):
            raise OSError(output.errorString())
        write(pack('>Q',end-start))
        if not output.seek(end):
            raise OSError(output.errorString())
        write(_metadata(image.width(),image.height(),delay,sizes,offsets))
        if not output.commit():
            raise OSError(output.errorString())
    except Exception:
        output.cancelWriting()
        raise
