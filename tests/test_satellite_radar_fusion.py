"""Conservation and the sequence-to-DSS handoff for combined precipitation."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsGeometry

from caumax_consulta import satellite_dss, satellite_radar_fusion as fusion, satellite_output
from caumax_consulta.satellite_sequence import SequenceDialog


class RadarFusionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def test_ten_minutes_preserve_parent_depth_and_finer_pattern(self):
        weights = np.array([[[1., 0.], [1., 0.]], [[0., 4.], [0., 4.]], [[1., 0.], [0., 1.]]])
        depths = [np.array([[20.]]), np.array([[28.]])]
        result, info = fusion.fuse_window(weights, depths, 2, fusion.Options())
        np.testing.assert_allclose(result.mean(axis=(1, 2)), [2., 8., 2.])
        self.assertAlmostEqual(result.sum() / 4, 12.)
        self.assertEqual(result[1, 0, 0], 0.)
        self.assertEqual(info['sin_patron_aemet'], 0)

    def test_fifteen_minutes_keep_each_opera_total_and_use_middle_overlap(self):
        weights = np.zeros((3, 2, 2))
        weights[0, 0, 0], weights[1, 0, 1], weights[2, 1, 0] = 2., 4., 2.
        rates = [np.array([[20.]]), np.array([[28.]])]
        result, _ = fusion.fuse_window(weights, rates, 2, fusion.Options(minutes=15))
        np.testing.assert_allclose(result.mean(axis=(1, 2)), [5., 7.])
        np.testing.assert_allclose(result[0, 0], [10., 10.])
        np.testing.assert_allclose(result[1, :, :], [[0., 14.], [14., 0.]])

    def test_missing_and_uniform_are_distinct_from_dry(self):
        weights = np.ones((3, 2, 6))
        weights[:, 0, 0] = np.nan
        totals = np.array([[6., 0., np.nan]])
        dry, info = fusion.distribute(weights, totals, 2, False)
        self.assertTrue(np.isnan(dry[:, :, :2]).all())
        self.assertTrue((dry[:, :, 2:4] == 0).all())
        self.assertTrue(np.isnan(dry[:, :, 4:]).all())
        self.assertEqual(info, dict(faltan_opera=1, sin_patron_aemet=1, reparto_uniforme=0, eco_aemet_con_opera_cero=1))
        data, info = fusion.distribute(weights, totals, 2, True)
        np.testing.assert_allclose(data[:, :, :2], 2.)
        self.assertTrue(np.isnan(data[:, :, 4:]).all())
        self.assertEqual(info['reparto_uniforme'], 1)

    def test_sequence_and_dss_use_prepared_depths(self):
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        wkt = crs.ExportToWkt()
        source = dict(wkt=wkt, width=4, height=4, gt=(700000., 500., 0., 4402000., 0., -500.))
        basin = QgsGeometry.fromWkt('POLYGON ((700000 4400000,702000 4400000,702000 4402000,700000 4402000,700000 4400000))')
        manifest = dict(grid=source, basin=bytes(basin.asWkb()).hex(), area_km2=4.)
        scenes = [dict(date=f'2024-10-29T16:{minute:02d}Z') for minute in (15, 30)]

        @contextmanager
        def native(_, scene, cancel):
            ds = gdal.GetDriverByName('MEM').Create('', 1, 1, 1, gdal.GDT_Float32)
            ds.SetProjection(wkt)
            ds.SetGeoTransform((700000., 2000., 0., 4402000., 0., -2000.))
            ds.GetRasterBand(1).Fill(20. if scene['date'].endswith('15Z') else 28.)
            yield ds

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            frames = []
            for j, t in enumerate((10, 20, 30)):
                day, name = f'2024-10-29T16:{t:02d}Z', f'ppi{j}.tif'
                data = np.full((4, 4, 4), 255, dtype=np.uint8)
                data[:3] = np.array([67, 131, 35])[:, None, None]  # 30 dBZ
                satellite_output._write(root / name, source, data, dict(PRODUCT_ID='aemet_ppi', DATE_UTC=day))
                frames.append(dict(day=day, raster=name))
            with patch.object(fusion.opera, 'search', return_value=scenes), patch.object(fusion.opera, 'open_native', native):
                file = fusion.combine(root, manifest, frames, fusion.Options(15), root, lambda: False, lambda p: None)
            fused = json.loads(file.read_text())
            self.assertEqual(len(fused['frames']), 2)
            self.assertEqual([r['mean'] for r in fused['frames']], [5., 7.])
            self.assertEqual(fused['grid']['gt'], list(source['gt']))
            view = SequenceDialog(file, None)
            view.slider.setValue(1)
            self.assertIn('Media 7 mm', view.detail.text())
            self.assertTrue(view.combine_radar.isHidden())
            view.close()
            dss = satellite_dss.prepare(file.parent, fused, fused['frames'],
                    satellite_dss.Options('CUENCA', 'EVENTO'), root, lambda: False, lambda p: None)
            self.assertEqual(dss['minutes'], 15)
            self.assertEqual(dss['rows'][0]['start'], '2024-10-29T16:00Z')
            self.assertEqual(dss['rows'][1]['mean'], 7.)
            self.assertIn('fusion', dss)
