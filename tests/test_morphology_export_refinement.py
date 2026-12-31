"""Recalculate export-only morphology on two local DEM and D8 grids."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr

from caumax_consulta import morphology_export_refinement as export
from caumax_consulta.morphology_threshold import threshold_result
from caumax_consulta.terrain import analyze_basin


class MorphologyExportRefinementTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.base = self.grid(25, 3)
        self.fine = self.grid(5, 15)

    def grid(self, step, size, offset=0, *, depression=False):
        """A square basin draining to the same point on either grid."""
        side = size + 12
        x, y = 500000 + offset, 4700000
        rows, cols = np.indices((side, side)) - side // 2
        codes = np.array([[2, 4, 8], [1, 0, 16], [128, 64, 32]], dtype=np.uint8)
        directions = codes[np.sign(rows) + 1, np.sign(cols) + 1]
        directions[np.maximum(abs(rows), abs(cols)) > size // 2] = 0
        heights = 100 + np.hypot(rows, cols) * step
        if depression:
            heights[side // 2, side // 2 + 1] = 92.5
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)

        def raster(name, values, kind, nodata):
            path = self.folder / f'{name}_{step}_{offset}.tif'
            dataset = gdal.GetDriverByName('GTiff').Create(str(path), side, side, 1, kind)
            dataset.SetProjection(crs.ExportToWkt())
            half = step * side / 2
            dataset.SetGeoTransform((x - half, step, 0, y + half, 0, -step))
            dataset.GetRasterBand(1).SetNoDataValue(nodata)
            dataset.GetRasterBand(1).WriteArray(values)
            dataset = None
            return path

        dem = raster('dem', heights, gdal.GDT_Float32, -9999)
        d8 = raster('d8', directions, gdal.GDT_Byte, 255)
        return dict(analysis=analyze_basin(d8, dem, x, y),
                    query=SimpleNamespace(dem_path=dem, directions_path=d8))

    def refine(self, mode='Altitud', *, existing=None, wide=False, cancelled=lambda: False,
               outlet_adjusted=True):
        return export.refine_export(**self.base, resolution=5, mode=mode, widths={'Altitud': 5},
                                    drainage_threshold=625., buffer_m=0, cancelled=cancelled,
                                    publish=lambda *_: None, existing=existing, wide=wide,
                                    outlet_adjusted=outlet_adjusted)

    def test_refined_export_references_the_fine_outlet_or_retains_a_lower_cell(self):
        fine = self.grid(5, 15, depression=True)
        adjusted = self.refine(existing=fine)
        raw = self.refine(existing=fine, outlet_adjusted=False)
        self.assertEqual(adjusted.data.distributions[0].minimum, 100.)
        self.assertEqual(adjusted.data.outlet_hypsometry['curve']['zmin_m'], 100.)
        self.assertEqual(raw.data.distributions[0].minimum, 92.5)
        self.assertIsNone(raw.data.outlet_hypsometry)
        self.assertEqual(threshold_result(raw.data, 'Altitud', 100.).area_m2, 224 * 25)
        np.testing.assert_array_equal(adjusted.terrain.heights, raw.terrain.heights)

    def test_existing_grid_recomputes_real_cells_and_does_not_replace_project(self):
        with patch.object(export, 'delineate', side_effect=AssertionError):
            result = self.refine(existing=self.fine)
            geom = self.refine(export.GEOMORPHONS, existing=self.fine, wide=True)
        self.assertEqual(self.base['analysis'].cell_count, 9)
        self.assertEqual(result.analysis.cell_count, 225)
        self.assertEqual(result.data.distributions[0].width, 5)
        self.assertEqual(result.data.threshold, 625.)
        self.assertEqual(threshold_result(result.data, 'Altitud', 105.).area_m2, 224 * 25)
        self.assertEqual(np.isfinite(result.terrain.heights).sum(), 225)
        self.assertGreater(np.isfinite(geom.terrain.heights).sum(), 225)
        self.assertEqual(geom.data.geomorphons.valid_m2, 225 * 25)
        self.assertTrue(self.fine['query'].dem_path.exists())

    def test_new_grid_uses_selected_point_and_releases_work_before_gui_render(self):
        saved = []

        def delineate(x, y, directory, cancelled, publish, *, reference, step):
            self.assertIs(reference, self.base['analysis'])
            self.assertIsInstance(step, float)  # Match grid coordinates when enlarging the DEM.
            self.assertEqual((x, y, step), (reference.selected_x, reference.selected_y, 5))
            saved.append(directory)
            (directory / 'cuenca.gpkg').touch()
            return SimpleNamespace(analysis=self.fine['analysis'], terrain=self.fine['query'])

        rows = (SimpleNamespace(inside_m2=5625., length_m=35.),)
        with patch.object(export, 'delineate', side_effect=delineate), \
                patch.object(export, 'classify', return_value=rows) as classify:
            result = self.refine(export.MODE)
        self.assertIs(classify.call_args.args[0], self.fine['analysis'])
        self.assertIs(result.data.official.rows, rows)
        self.assertFalse(saved[0].exists())
        self.assertEqual(result.terrain.pixels.shape[2], 4)

    def test_unrelated_basin_tiny_outlet_or_cancellation_stop_the_export(self):
        with self.assertRaisesRegex(ValueError, 'misma cuenca'):
            self.refine(existing=self.grid(5, 15, offset=1000))
        tiny = self.fine['analysis']
        with self.assertRaisesRegex(ValueError, '4 celdas'):
            self.refine(existing=dict(self.fine, analysis=replace(tiny, basin=replace(tiny.basin, cell_count=4))))
        with patch.object(export, 'delineate', side_effect=AssertionError), self.assertRaises(InterruptedError):
            self.refine(cancelled=lambda: True)
