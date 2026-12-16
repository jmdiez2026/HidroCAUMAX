"""GDAL tests for local native MDT02 validation, coverage and publication."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from caumax_consulta import local_mdt2
from caumax_consulta.dem_provider import _epsg, _reference


class LocalMdt2Tests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='caumax_local_mdt02_test_')
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.reference = _epsg(25830)
        self.wkt = self.reference.ExportToWkt()
        self.bounds = (334250, 4723750, 334260, 4723756)
        self.destination = self.folder/'result.tif'

    def sheet(self, name, values, *, left=334250, top=4723756, step=2,
              epsg=25830, mask=None, nodata=None, scale=None, offset=None):
        path = self.folder/name
        values = np.asarray(values, dtype=np.float64)
        height, width = values.shape
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), width, height, 1, gdal.GDT_Float64)
        dataset.SetProjection(_epsg(epsg).ExportToWkt())
        dataset.SetGeoTransform((left, step, 0, top, 0, -step))
        band = dataset.GetRasterBand(1)
        band.WriteArray(values)
        if nodata is not None:
            band.SetNoDataValue(nodata)
        if scale is not None:
            band.SetScale(scale)
        if offset is not None:
            band.SetOffset(offset)
        if mask is not None:
            band.CreateMaskBand(gdal.GMF_PER_DATASET)
            band.GetMaskBand().WriteArray(np.asarray(mask, dtype=np.uint8))
        band = dataset = None
        return path

    def prepare(self, sources, **kwargs):
        return local_mdt2.prepare_local_mdt2(
            sources, self.bounds, self.wkt, self.destination, **kwargs)

    def test_adjacent_sources_mosaic_at_same_native_resolution_and_are_unchanged(self):
        west = self.sheet('west.tif', np.full((3, 3), 110.25))
        east = self.sheet('east.tif', np.full((3, 2), 180.5), left=334256)
        originals = (west.read_bytes(), east.read_bytes())
        self.bounds = (334250.5, 4723750.5, 334259.5, 4723755.5)
        progress = []
        with patch.object(local_mdt2, '_BLOCK', 2):
            output = self.prepare([west, east], progress=progress.append)
        self.assertEqual(output, self.destination)
        self.assertEqual((west.read_bytes(), east.read_bytes()), originals)
        self.assertEqual((progress[0], progress[-1]), (0, 100))
        self.assertEqual(progress, sorted(progress))
        dataset = gdal.Open(str(output))
        self.assertEqual(dataset.GetGeoTransform(), (334250, 2, 0, 4723756, 0, -2))
        self.assertTrue(_reference(dataset.GetProjection(), metric=True).IsSame(self.reference))
        self.assertEqual(dataset.GetMetadataItem('MDT_NATIVE_RESOLUTION_M'), '2.0')
        self.assertEqual(dataset.GetMetadataItem('MDT_PROVIDER'), 'GeoTIFF local')
        np.testing.assert_array_equal(dataset.ReadAsArray(), np.tile([110.25, 110.25, 110.25, 180.5, 180.5], (3, 1)))

    def test_native_half_metre_not_resampled(self):
        values = np.arange(240).reshape(12, 20)
        source = self.sheet('half.tif', values, step=.5)
        ds = gdal.Open(str(self.prepare([source], step=.5)))
        self.assertEqual(ds.GetGeoTransform()[1::4], (.5, -.5))
        self.assertEqual(ds.GetMetadataItem('MDT_NATIVE_RESOLUTION_M'), '0.5')
        np.testing.assert_array_equal(ds.ReadAsArray(), values)

    def test_persists_provider_attribution_from_the_caller(self):
        source = self.sheet('original.tif', np.full((3, 5), 110))
        dataset = gdal.Open(str(self.prepare([source], provider='IGN/CNIG',
                                            attribution='MDT02-cob2 2015-2021 CC-BY 4.0 scne.es')))
        self.assertEqual(dataset.GetMetadataItem('MDT_PROVIDER'), 'IGN/CNIG')
        self.assertEqual(dataset.GetMetadataItem('MDT_ATTRIBUTION'), 'MDT02-cob2 2015-2021 CC-BY 4.0 scne.es')

    @unittest.skipUnless(gdal.GetDriverByName('COG'), 'GDAL no dispone del controlador COG')
    def test_clips_native_cog_to_aligned_bounds_and_replaces_the_destination(self):
        values = np.arange(60).reshape(6, 10)
        source = self.sheet('original.tif', values, left=334246, top=4723758)
        cog = self.folder/'official-layout.tif'
        translated = gdal.Translate(str(cog), str(source), format='COG')
        self.assertIsNotNone(translated)
        translated = None
        self.destination.write_bytes(b'old terrain')
        dataset = gdal.Open(str(self.prepare([cog])))
        self.assertEqual(dataset.GetGeoTransform(), (334250, 2, 0, 4723756, 0, -2))
        np.testing.assert_array_equal(dataset.ReadAsArray(), values[1:4, 2:7])

    def test_later_mask_nodata_and_nan_do_not_erase_valid_elevation(self):
        west = self.sheet('base.tif', np.full((3, 5), 110.25))
        values = np.tile([9, -999, 9, np.nan, np.inf], (3, 1))
        mask = np.tile([0, 255, 255, 255, 255], (3, 1))
        overlap = self.sheet('overlap.tif', values, mask=mask, nodata=-999, scale=2, offset=10)
        output = self.prepare([west, overlap])
        dataset = gdal.Open(str(output))
        np.testing.assert_array_equal(dataset.ReadAsArray(), np.tile([110.25, 110.25, 28, 110.25, 110.25], (3, 1)))

    def test_valid_native_tile_in_another_utm_zone_uses_target_grid(self):
        source_reference = _epsg(25829)
        transform = osr.CoordinateTransformation(self.reference, source_reference)
        x, y = transform.TransformPoint(self.bounds[0], self.bounds[3])[:2]
        source = self.sheet('utm29.tif', np.full((50, 50), 132.25),
                            epsg=25829, left=x-30, top=y+30)
        east = self.sheet('utm30.tif', np.full((3, 2), 175.5), left=334256)
        dataset = gdal.Open(str(self.prepare([source, east])))
        self.assertEqual(dataset.GetGeoTransform(), (334250, 2, 0, 4723756, 0, -2))
        np.testing.assert_array_equal(dataset.ReadAsArray(), np.tile([132.25, 132.25, 132.25, 175.5, 175.5], (3, 1)))

    def test_rejects_missing_coverage_without_replacing_existing_output(self):
        self.destination.write_bytes(b'old terrain')
        far = self.sheet('far.tif', np.full((3, 5), 110), left=335250)
        partial = self.sheet('partial.tif', np.full((3, 4), 110))
        for source, message in [(far, 'no cubren'), (partial, 'NoData')]:
            with self.subTest(source=source):
                with self.assertRaisesRegex(local_mdt2.LocalMdt2CoverageError, message):
                    self.prepare([source])
                self.assertEqual(self.destination.read_bytes(), b'old terrain')
                self.assertEqual(list(self.folder.glob('.caumax_mdt02_*')), [])

    def test_rejects_nodata_hole_and_entirely_masked_tile(self):
        values = np.full((3, 5), 110)
        values[1, 2] = -999
        nodata = self.sheet('nodata.tif', values, nodata=-999)
        masked = self.sheet('masked.tif', np.full((3, 5), 110), mask=np.zeros((3, 5), dtype=np.uint8))
        for source in (nodata, masked):
            with self.subTest(source=source):
                with self.assertRaisesRegex(local_mdt2.LocalMdt2CoverageError, 'NoData'):
                    self.prepare([source])
                self.assertFalse(self.destination.exists())

    def test_rejects_coarser_and_geographic_even_if_another_tile_covers_everything(self):
        covering = self.sheet('covering.tif', np.full((3, 5), 110))
        coarse = self.sheet('coarse.tif', np.full((3, 5), 110), step=5)
        geographic = self.sheet('geographic.tif', np.full((3, 5), 110), epsg=4326)
        with self.assertRaisesRegex(ValueError, 'nativa de 2'):
            self.prepare([covering, coarse])
        with self.assertRaisesRegex(ValueError, 'proyectado y métrico'):
            self.prepare([covering, geographic])
        self.assertFalse(self.destination.exists())

    def test_rejects_origin_collision_directly_and_through_hardlink(self):
        source = self.sheet('original.tif', np.full((3, 5), 110))
        original = source.read_bytes()
        alias = self.folder/'alias.tif'
        alias.hardlink_to(source)
        for destination in (source, alias):
            with self.subTest(destination=destination):
                self.destination = destination
                with self.assertRaisesRegex(ValueError, 'destino no puede sustituir'):
                    self.prepare([source])
                self.assertEqual(destination.read_bytes(), original)

    def test_cancellation_during_preparation_keeps_earlier_output(self):
        source = self.sheet('original.tif', np.full((3, 5), 110))
        self.destination.write_bytes(b'old terrain')
        progress = []
        with self.assertRaisesRegex(InterruptedError, 'cancelada'):
            self.prepare([source], cancelled=lambda: any(value > 0 for value in progress),
                         progress=progress.append)
        self.assertEqual(self.destination.read_bytes(), b'old terrain')
        self.assertEqual(list(self.folder.glob('.caumax_mdt02_*')), [])

    def test_rejects_grid_beyond_existing_cell_limit_before_allocating(self):
        source = self.sheet('original.tif', np.full((3, 5), 110))
        self.bounds = (334250, 4723750, 354250, 4743750)
        with self.assertRaisesRegex(ValueError, 'tamaño de cálculo admitido'):
            self.prepare([source])
        self.assertFalse(self.destination.exists())
