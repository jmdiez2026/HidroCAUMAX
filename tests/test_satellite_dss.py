"""Rainfall interval alignment, classes, coverage and optional real DSS writing."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry

from caumax_consulta import satellite_dss as dss, satellite_dss_job, satellite_output
from caumax_consulta.satellite_dss_dialog import DssOptionsDialog
from caumax_consulta.satellite_dss import Options


class RainDssTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        crs = QgsCoordinateReferenceSystem('EPSG:25830').toWkt()
        self.grid = dict(width=2, height=2, wkt=crs, gt=(704000., 2000., 0., 4368000., 0., -2000.))
        geom = QgsGeometry.fromWkt('POLYGON ((704000 4364000,708000 4364000,708000 4368000,704000 4368000,704000 4364000))')
        self.manifest = dict(product='OPERA', basin=bytes(geom.asWkb()).hex(), grid=self.grid)

    def frames(self, kind, day_values):
        frames = []
        for i, (day, values) in enumerate(day_values):
            path = f'{kind}-{i}.tif'
            satellite_output._write(self.root / path, self.grid, values, dict(PRODUCT_ID=kind, DATE_UTC=day, VARIABLE='ensayo'))
            frames.append(dict(day=day, raster=path))
        return frames

    def test_select_independent_depth_windows(self):
        frames = [dict(day='2024-10-29T'+value+'Z')
                  for value in ('17:00', '17:15', '17:30', '17:45', '18:00', '18:15')]
        groups, ignored = dss.plan(frames, 'opera_acrr')
        self.assertEqual(ignored, 4)
        self.assertEqual([x[1].hour for x in groups], [17, 18])
        self.assertEqual(groups[0][1], groups[1][0])
        with self.assertRaisesRegex(ValueError, 'incompleto'):
            dss.plan(frames, 'opera_acrr', multiplier=3)

    def test_opera_rate_aggregation_keep_and_zero(self):
        depth = np.array([[4, 8], [np.nan, 0]], dtype=np.float32)
        frames = self.frames('opera_rate', [('2024-10-29T23:45Z', depth), ('2024-10-30T00:00Z', depth)])
        args = (self.root, self.manifest, frames)
        with self.assertRaisesRegex(ValueError, 'sin cobertura completa'):
            dss.prepare(*args, Options('CUENCA', 'TORMENTA'), self.root, lambda: False, lambda p: None)
        opts = Options('CUENCA', 'TORMENTA', multiplier=2, missing='keep')
        data = dss.prepare(*args, opts, self.root, lambda: False, lambda p: None)
        self.assertEqual(data['rows'][0]['end_dss'], '29OCT2024:2400')
        self.assertEqual(data['rows'][0]['start_dss'], '29OCT2024:2330')
        self.assertEqual(data['rows'][0]['coverage'], 75.)
        np.testing.assert_array_equal(np.load(self.root/'0001.npy'), [[2.,4.], [np.nan,0.]])
        opts = Options('CUENCA', 'TORMENTA', multiplier=2, missing='zero', rate_after=True)
        data = dss.prepare(*args, opts, self.root, lambda: False, lambda p: None)
        self.assertEqual(data['rows'][0]['filled_cells'], 1)
        self.assertEqual(data['rows'][0]['end_dss'], '30OCT2024:0015')
        self.assertAlmostEqual(data['rows'][0]['mean'], 1.5)

    def test_aemet_categories_and_coefficients(self):
        colors = np.array([[[0,0],[0,0]],[[30,30],[100,100]],[[255,255],[255,255]],
                           [[255,0],[255,255]]], dtype=np.uint8)
        frames = self.frames('aemet_rn1', [('2024-10-29T17:00Z', colors)])
        options = Options('X', 'Y', classes='midpoint', missing='keep')
        request = dss.prepare(self.root, self.manifest, frames, options, self.root,
                              lambda: False, lambda p: None)
        self.assertEqual(request['rows'][0]['coverage'], 75.)
        np.testing.assert_array_equal(np.load(self.root/'0001.npy'), [[.75,np.nan],[1.5,1.5]])
        dlg = DssOptionsDialog(self.root, self.manifest, frames, 1, 1, None)
        self.assertTrue(dlg.save.isEnabled())
        self.assertIn('estimación aproximada', dlg.note.text())
        dlg.close()

    def test_real_dss7_written_and_read_back(self):
        dependencies = os.environ.get('HIDROCAUMAX_TEST_DSS_DEPS')
        engine = os.environ.get('HIDROCAUMAX_TEST_DSS_PYTHON')
        if not dependencies or not engine:
            self.skipTest('Motor DSS independiente de prueba no configurado')
        self.grid['gt'] = (703999.99973, 2000., 0., 4368000.00009, 0., -2000.)
        rain = np.array([[4, 8], [12, 0]], dtype=np.float32)
        frames = self.frames('opera_rate', [('2024-10-29T23:45Z', rain), ('2024-10-30T00:00Z', rain)])
        for grid in ('native', 'shg'):
            opts = Options('CUENCA', 'TORMENTA', grid=grid, missing='keep')
            folder = satellite_dss_job.export(self.root, self.manifest, frames, opts, self.root,
                                              '', lambda: False, lambda p: None,
                                              backend=([engine], Path(dependencies)))
            self.assertTrue((folder/'LluviaRadar.dss').is_file())
            contents = (folder/'LluviaRadar.grid').read_text()
            self.assertIn('/CUENCA/PRECIPITATION///TORMENTA/', contents)
            self.assertIn('29OCT2024:2400', (folder/'LEEME_HEC-HMS.txt').read_text())
