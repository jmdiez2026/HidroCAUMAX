"""Export an animated canvas as a standalone Motion JPEG AVI."""
import os
from pathlib import Path
import struct
import tempfile

from qgis.PyQt.QtCore import QBuffer, QIODevice, QObject, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QImage


MAX_VIDEO_FRAMES = 7200
_HAS_INDEX = 0x10
_KEY_FRAME = 0x10
_JPEG_FRAME = b'00dc'


def _chunk(tag, payload):
    return tag + struct.pack('<I', len(payload)) + payload + (b'\0' if len(payload) % 2 else b'')


class _AviWriter:
    """Write one indexed MJPEG stream without retaining full frames in memory."""

    def __init__(self, stream, width, height, fps, frame_count):
        self.stream = stream
        self.width, self.height = width, height
        self.fps, self.frame_count = fps, frame_count
        self.index = []
        stream.write(b'RIFF\0\0\0\0AVI ')
        self.header_offset = stream.tell()
        stream.write(self._header(0))
        stream.write(b'LIST\0\0\0\0')
        self.movie_offset = stream.tell()
        stream.write(b'movi')

    def _header(self, buffer_size):
        fps, count, width, height = self.fps, self.frame_count, self.width, self.height
        main = struct.pack('<14I', round(1_000_000 / fps), buffer_size * fps, 0,
                           _HAS_INDEX, count, 0, 1, buffer_size, width, height, 0, 0, 0, 0)
        video = struct.pack('<4s4sIHH8I4h', b'vids', b'MJPG', 0, 0, 0,
                            0, 1, fps, 0, count, buffer_size, 0xFFFFFFFF, 0, 0, 0, width, height)
        bitmap = struct.pack('<IiiHH4sIiiII', 40, width, height, 1, 24, b'MJPG',
                             width * height * 3, 0, 0, 0, 0)
        stream = _chunk(b'LIST', b'strl' + _chunk(b'strh', video) + _chunk(b'strf', bitmap))
        return _chunk(b'LIST', b'hdrl' + _chunk(b'avih', main) + stream)

    def append(self, image):
        if (image.width(), image.height()) != (self.width, self.height):
            raise ValueError('El tamaño del fotograma ha cambiado durante la exportación.')
        buffer = QBuffer()
        if not buffer.open(QIODevice.WriteOnly) or not image.save(buffer, 'JPEG', 86):
            raise ValueError('No se pudo codificar el fotograma JPEG.')
        payload = bytes(buffer.data())
        position = self.stream.tell()
        if position + len(payload) + self.frame_count * 16 + 32 >= 2 ** 31:
            raise ValueError('El vídeo supera el tamaño admitido por AVI. Prueba una velocidad más alta.')
        self.index.append((position - self.movie_offset, len(payload)))
        self.stream.write(_chunk(_JPEG_FRAME, payload))

    def finish(self):
        if len(self.index) != self.frame_count:
            raise ValueError('El vídeo no contiene todos los fotogramas.')
        stream = self.stream
        movie_size = stream.tell() - self.movie_offset
        entries = b''.join(struct.pack('<4sIII', _JPEG_FRAME, _KEY_FRAME, offset, length)
                           for offset, length in self.index)
        stream.write(_chunk(b'idx1', entries))
        riff_size = stream.tell() - 8
        stream.seek(4)
        stream.write(struct.pack('<I', riff_size))
        stream.seek(self.header_offset)
        stream.write(self._header(max(length for _, length in self.index)))
        stream.seek(self.movie_offset - 4)
        stream.write(struct.pack('<I', movie_size))


class FlowVideoExport(QObject):
    """Capture frames on the GUI thread, yielding between frames to allow cancellation."""

    progress = pyqtSignal(int, int)
    finished = pyqtSignal(str)  # Empty text means the complete video was saved.

    def __init__(self, destination, render_frame, *, fps, frame_count, parent=None):
        super().__init__(parent)
        self.destination = Path(destination)
        if not 1 <= fps <= 60 or not 2 <= frame_count <= MAX_VIDEO_FRAMES:
            raise ValueError('La duración o la frecuencia del vídeo no son válidas.')
        self.render_frame = render_frame
        self.fps, self.frame_count = fps, frame_count
        self._number = 0
        self._stream = self._temporary_path = self._writer = None
        self._finished = False
        self._timer = QTimer(self)
        self._timer.setInterval(1)
        self._timer.timeout.connect(self._step)

    def start(self):
        if self._finished or self._timer.isActive():
            return
        try:
            self._stream = tempfile.NamedTemporaryFile(
                mode='w+b', prefix='.hc-video-', suffix='.avi', dir=self.destination.parent,
                delete=False)
            self._temporary_path = Path(self._stream.name)
        except OSError as error:
            self._finish(str(error))
            return
        self._timer.start()

    def cancel(self):
        self._finish('Exportación cancelada.')

    def _step(self):
        try:
            image = self.render_frame(self._number / (self.frame_count - 1))
            if not isinstance(image, QImage) or image.isNull():
                raise ValueError('No se puede capturar la vista de la animación.')
            if self._writer is None:
                self._writer = _AviWriter(
                    self._stream, image.width(), image.height(), self.fps, self.frame_count)
            self._writer.append(image)
            self._number += 1
            self.progress.emit(self._number, self.frame_count)
            if self._finished or self._number < self.frame_count:
                return
            self._writer.finish()
            self._stream.close()
            os.replace(self._temporary_path, self.destination)
            self._finish('')
        except Exception as error:
            self._finish(str(error) or 'No se pudo guardar el vídeo.')

    def _finish(self, error):
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        if self._stream is not None:
            try:
                self._stream.close()
            except OSError as cleanup_error:
                error = error or str(cleanup_error)
        if self._temporary_path is not None:
            try:
                self._temporary_path.unlink(missing_ok=True)
            except OSError as cleanup_error:
                error = error or str(cleanup_error)
        self.finished.emit(error)
