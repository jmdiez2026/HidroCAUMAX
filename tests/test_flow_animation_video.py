"""Verify that the offline AVI contains independent, decodable frames."""
from pathlib import Path
import struct
import tempfile
import unittest

from qgis.PyQt.QtCore import QEventLoop, QTimer
from qgis.PyQt.QtGui import QColor, QImage
from qgis.core import QgsApplication

from caumax_consulta.flow_animation_video import FlowVideoExport


class FlowVideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'Drenaje D8.avi'

    def render(self, fraction):
        image = QImage(48, 36, QImage.Format_RGB32)
        image.fill(QColor('red') if fraction < .5 else QColor('blue'))
        return image

    def wait_for_export(self, export):
        messages = []
        loop = QEventLoop()
        export.finished.connect(messages.append)
        export.finished.connect(loop.quit)
        QTimer.singleShot(5000, loop.quit)
        export.start()
        if not messages:
            loop.exec()
        self.assertTrue(messages, 'La exportación agotó el tiempo de prueba.')
        return messages[0]

    def test_video_has_expected_rate_and_indexed_frames_with_motion(self):
        export = FlowVideoExport(self.path, self.render, fps=24, frame_count=4)
        self.assertEqual(self.wait_for_export(export), '')
        movie = self.path.read_bytes()
        self.assertEqual(movie[:4], b'RIFF')
        self.assertEqual(struct.unpack_from('<I', movie, 4)[0], len(movie) - 8)
        self.assertEqual(movie[8:12], b'AVI ')
        main = struct.unpack_from('<14I', movie, movie.index(b'avih') + 8)
        self.assertEqual((main[0], main[4], main[8], main[9]), (41667, 4, 48, 36))
        movi = movie.index(b'movi')
        index = movie.rindex(b'idx1')
        self.assertEqual(struct.unpack_from('<I', movie, index + 4)[0], 4 * 16)
        colors = []
        for frame in range(4):
            tag, flags, offset, length = struct.unpack_from('<4sIII', movie, index + 8 + frame * 16)
            self.assertEqual((tag, flags), (b'00dc', 16))
            position = movi + offset
            self.assertEqual(movie[position:position + 4], tag)
            self.assertEqual(struct.unpack_from('<I', movie, position + 4)[0], length)
            image = QImage.fromData(movie[position + 8:position + 8 + length], 'JPEG')
            self.assertEqual((image.width(), image.height()), (48, 36))
            colors.append(image.pixelColor(20, 20))
        self.assertGreater(colors[0].red(), 240)
        self.assertGreater(colors[-1].blue(), 240)

    def test_cancel_keeps_existing_destination_and_removes_partial_output(self):
        self.path.write_bytes(b'Previous recording')
        export = FlowVideoExport(self.path, self.render, fps=24, frame_count=4)
        export.progress.connect(lambda number, _total: export.cancel() if number == 1 else None)
        self.assertEqual(self.wait_for_export(export), 'Exportación cancelada.')
        self.assertEqual(self.path.read_bytes(), b'Previous recording')
        self.assertEqual(list(self.path.parent.glob('.hc-video-*')), [])


if __name__ == '__main__':
    unittest.main()
