"""Verify the viewport exported by the native morphology controls."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from qgis.PyQt.QtGui import QColor, QImage

import test_morphology_threshold_dialog as fixture
from caumax_consulta.morphology_export import MorphologyExport


class MorphologyImageExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.MorphologyThresholdDialogTests.setUpClass()

    def setUp(self):
        self.ui = fixture.MorphologyThresholdDialogTests()
        self.addCleanup(self.ui.doCleanups)
        self.ui.setUp()
        self.dialog = self.ui.free_viewer()

    def test_lossless_view_at_triple_resolution_and_same_image_in_excel(self):
        d = self.dialog
        # Check the class colour beneath the default isoline through cell (2, 1).
        d.show_contours.setChecked(False)
        self.ui.threshold_at(d, 113.)
        d.highlight_transparency.setValue(0)
        expected = QColor(d.highlight_color)
        exporter = MorphologyExport(d)
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'mapa.png'
            for view, background in (('2d','plain'), ('3d','basin')):
                with self.subTest(view=view):
                    self.ui.viewer.show_map(d, view, background)
                    d.map.grab()
                    point = self.ui.viewer.position(d, 2, 1)
                    with patch.object(exporter, '_error') as error:
                        exporter._write(path, 'png')
                    error.assert_not_called()
                    image = QImage(str(path))
                    self.assertEqual((image.width(), image.height()),
                                     (3*d.map.width(), 3*d.map.height()))
                    self.assertEqual(image.pixelColor(point*3), expected)
                    self.assertEqual(image.pixelColor(2, 2), QColor('white'))
                    self.assertEqual(len(d.map._map_key_areas), 3 if view == '2d' else 2)
            source = Path(folder) / 'analisis.xlsx'
            exporter._write(source, 'xlsx')
            with ZipFile(source) as book:
                images = [name for name in book.namelist() if name.endswith('.png')]
                self.assertEqual(len(images), 1)
                self.assertEqual(book.read(images[0]), path.read_bytes())
                self.assertIn('xl/charts/chart1.xml', book.namelist())

    def test_optional_finer_dem_rebuilds_the_workbook_without_changing_the_view(self):
        d = self.dialog
        view = d.map
        exporter = MorphologyExport(d)
        d.view.setCurrentIndex(d.view.findData('3d'))
        view.zoom_by(1)
        view.angle, view.tilt, view.roll = -21., 45., 9.
        original = (view.zoom, view.offset, view.angle, view.tilt, view.roll,
                    d.analysis, d.display_terrain, d._active_terrain_resolution())
        fields = [replace(field, area=field.area*2, valid_m2=field.valid_m2*2)
                  for field in d.data.distributions]
        fine_basin = replace(d.analysis.basin, cell_width=5, cell_height=5)
        refined = SimpleNamespace(analysis=replace(d.analysis, basin=fine_basin),
                                  data=replace(d.data, distributions=fields),
                                  terrain=d.display_terrain)
        with TemporaryDirectory() as folder, patch(
                'caumax_consulta.morphology_export_refinement.refine_export',
                return_value=refined) as prepare, patch.object(
                exporter, '_error') as error:
            path = Path(folder) / 'analisis-fino.xlsx'
            exporter._prepare(path, 'xlsx', 5)
            self.ui.wait_for(lambda: exporter._task is None, lambda: 'El exportador todavía está ocupado.')
            error.assert_not_called()
            self.assertTrue(path.is_file())
            self.assertEqual(prepare.call_args.args[2], 5)
            with ZipFile(path) as workbook:
                sheet = ElementTree.fromstring(workbook.read('xl/worksheets/sheet1.xml'))
                cell = sheet.find('.//{*}c[@r="B2"]')
                self.assertIsNotNone(cell.get('s'))
                area = fields[0].area[0]/10000
                self.assertEqual(float(cell.find('{*}v').text), area)
                self.assertIn('MDT 5 m', workbook.read('xl/charts/chart1.xml').decode())
            self.assertEqual(original, (view.zoom, view.offset, view.angle, view.tilt, view.roll,
                                       d.analysis, d.display_terrain, d._active_terrain_resolution()))
