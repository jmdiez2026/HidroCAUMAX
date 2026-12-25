"""Chronological retrieval, replay and export of numeric basin rasters."""
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QWidget

from caumax_consulta import satellite_sequence, satellite_opera
from caumax_consulta.satellite_sequence_ai import SequenceInterpretation, summary
from caumax_consulta.satellite_sequence_video import VideoTask, frame_image


class SequenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def test_collection_keeps_failed_step_and_exports_mp4(self):
        stamp = ['2024-10-29T17:30Z', '2024-10-29T17:45Z', '2024-10-29T18:00Z']
        scenes = [dict(date=t, product='opera_rate') for t in stamp]
        projection = QgsCoordinateReferenceSystem('EPSG:25830').toWkt()
        geom = QgsGeometry.fromWkt('POLYGON ((700000 4300000,704000 4300000,704000 4304000,700000 4304000,700000 4300000))')
        area = SimpleNamespace(polygon=bytes(geom.asWkb()), basin_polygon=bytes(geom.asWkb()), buffer_m=0,
                               basin_km2=16., total_km2=16., boundary='prueba')
        grid = dict(width=2, height=2, wkt=projection, gt=(700000., 2000., 0., 4304000., 0., -2000.))

        def fetch(key, scene, *unused):
            if scene['date'] == stamp[1]:
                raise ValueError('Falta el fichero')
            return np.array([[0, .1], [1, np.nan]], dtype='float32')

        with TemporaryDirectory() as folder, patch.object(satellite_opera, 'fetch', side_effect=fetch):
            chosen = satellite_opera.PRODUCTS[0]
            file = satellite_sequence.download(satellite_opera, chosen, scenes, area, grid, folder,
                                               False, lambda: False, lambda value: None)
            rows = json.loads(file.read_text())['frames']
            self.assertAlmostEqual(rows[0]['mean'], 1.1 / 3)
            self.assertEqual(rows[0]['coverage'], 75.)
            self.assertEqual(rows[0]['radar'], {'state': 'wet', 'observed_pct': 75.})
            self.assertEqual(rows[0]['unit'], 'mm/h')
            self.assertEqual(rows[1]['error'], 'Falta el fichero')
            self.assertIsNone(rows[1]['mean'])
            self.assertTrue((file.parent / 'Medias_cuenca.csv').is_file())
            window = QWidget()
            dialog = satellite_sequence.SequenceDialog(file, window)
            dialog.show()
            dialog.slider.setValue(1)
            self.assertIn('Falta el fichero', dialog.detail.text())
            self.assertIn('Sin datos concluyentes', dialog.detail.text())
            timeline = dialog.timeline
            QTest.mouseClick(timeline, Qt.LeftButton, pos=QPoint(round(timeline._x(timeline.times[0])), 35))
            self.assertEqual(dialog.slider.value(), 0)
            self.assertIn('Lluvia detectada', dialog.detail.text())
            dialog.direction.setCurrentIndex(1)
            self.assertEqual(dialog._order(), [2, 1, 0])
            self.app.processEvents()
            dialog.close()
            window.close()
            encoder = shutil.which('ffmpeg')
            if encoder:
                output = file.parent / 'prueba.mp4'
                size = (480, 270)
                options = dict(size=size, fps=10, seconds=.2, paint=dict(
                    size=size, title='Secuencia', caption=True, chart=True,
                    plot=satellite_sequence.draw_basin_plot))
                task = VideoTask(encoder, output, file.parent, rows, [2, 1, 0], options, frame_image, None)
                self.assertTrue(task.run(), task.error)
                probe = subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams',
                                                 '-of', 'json', str(output)])
                video = json.loads(probe)['streams'][0]
                self.assertEqual((video['codec_name'], video['width'], video['height']), ('h264', 480, 270))
                self.assertEqual(int(video['nb_frames']), 6)

    def test_interactive_timeline_leaves_unsampled_periods_gray(self):
        from caumax_consulta.satellite_radar_timeline import RadarTimeline
        frames = [dict(day='2024-10-29T23:45Z', mean=0, coverage=100),
                  dict(day='2024-10-30T00:30Z', mean=0, coverage=65)]
        times = [satellite_sequence.observation_time(row['day']) for row in frames]
        window = QWidget()
        timeline = RadarTimeline(frames, times, 'opera_rate', window)
        timeline.resize(630, 72)
        values = []
        timeline.selected.connect(values.append)
        self.assertEqual([state for state, _ in timeline.states], ['dry', 'unknown'])
        midpoint = (times[0] + times[1]) / 2
        QTest.mouseClick(timeline, Qt.LeftButton, pos=QPoint(round(timeline._x(midpoint)), 35))
        self.assertEqual(values, [])
        QTest.mouseClick(timeline, Qt.LeftButton, pos=QPoint(round(timeline._x(times[1])), 35))
        self.assertEqual(values, [1])

    def test_ia_uses_only_numeric_sequence_and_requires_every_stage(self):
        data = summary([dict(day='2024-01-01', image='secret.png', error='ruta', coverage=90, mean=1,
                             low=None, high=None, unit='mm')])
        self.assertNotIn('secret', str(data))
        self.assertNotIn('2024', str(data))
        request = SimpleNamespace()
        request.context = data
        result = SequenceInterpretation._interpret(request, '{"global":"Resumen","etapas":{"1":"Lectura"}}', False)
        self.assertEqual(result[1]['stages']['1'], 'Lectura')
        with self.assertRaises(ValueError):
            SequenceInterpretation._interpret(request, '{"global":"Resumen","etapas":{}}', False)
