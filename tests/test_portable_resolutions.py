"""An extracted study can switch grids offline while its evidence is unchanged."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from osgeo import gdal
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem

from caumax_consulta.caumax_bridge import NativeQuery
from caumax_consulta.project_files import read_archive, write_archive
from caumax_consulta.resolution_controller import ResolutionController, mark_portable_resolutions
from caumax_consulta.session_store import SavedSession
from test_resolution_controller import sample


class PortableResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.folder = root / 'restored'
        self.reference = base = sample()
        self.query = NativeQuery(177, 100, 230.2, 245.3, QgsCoordinateReferenceSystem('EPSG:25830'),
                                 '', '', 'q100', cell=None)
        files = {}
        for m in (500, 25, 5, 2):
            for name in ('dem', 'directions', 'accumulation'):
                path = root / f'{name}_{m}.tif'
                dst = gdal.GetDriverByName('GTiff').Create(str(path), 1, 1, 1, gdal.GDT_Float32)
                dst.SetGeoTransform((0, m, 0, m, 0, -m))
                dst.SetProjection(base.crs_wkt)
                dst.GetRasterBand(1).Fill(1)
                dst = None
                files[f'{name}_{m}_path'] = str(path)
        written = write_archive(root / 'test.hidrocuenca',
                                dict(session=files, settings={}, panels={}, map={}, tab=0))
        data = read_archive(written, self.folder)
        self.files = data['files']
        self.paths = data['session']
        self.snap = dict(method='reference_basin_d8', reference_crs_wkt=base.crs_wkt,
                         reference_geometry_wkb_hex=base.geometry_wkb.hex())
        self.results = []
        self.controller = ResolutionController(base, self.query,
             on_result=lambda key, *_: self.results.append(key))
        self.addCleanup(self.controller.dispose)

    def state(self):
        variants = {}
        options = []
        for m in (500, 25, 5, 2):
            query = replace(self.query, dem_path=self.paths[f'dem_{m}_path'],
                            directions_path=self.paths[f'directions_{m}_path'])
            diagnostics = dict(dem_hydrology={'accumulation_path': self.paths[f'accumulation_{m}_path']})
            if m != 500:
                diagnostics['outlet_snap'] = self.snap
            analysis = replace(sample(m), diagnostics=diagnostics)
            variants[str(m)] = dict(analysis=analysis, query=query,
                                    smoothing_state={'base_geometry_wkb': analysis.geometry_wkb})
            options.append(dict(key=str(m), resolution=m, available=True))
        return SavedSession(analysis, query, {}, dict(active_key='2', variants=variants, options=options))

    def restore(self):
        checked = mark_portable_resolutions(self.state(), self.folder, self.files)
        self.assertTrue(self.controller.restore(checked.resolution_state))

    def test_select_and_resave_do_not_launch_recalculation_or_discovery(self):
        self.restore()
        c = self.controller
        done = []
        with patch.object(c, '_start', side_effect=AssertionError('unexpected recalculation')):
            for m in ['500', '25', '5', '2']:
                self.assertTrue(c.is_portable_variant(m))
                self.assertFalse(c.needs_reference_check(m))
                self.assertTrue(c.select(m))
            c.ensure_all(lambda variants: done.append(set(variants)))
        self.assertEqual(self.results, ['2', '500', '25', '5', '2'])
        self.assertEqual(done, [{'500', '25', '5', '2'}])

    def test_missing_or_changed_file_invalidates_reuse(self):
        self.restore()
        c = self.controller
        Path(self.paths['dem_25_path']).unlink()
        Path(self.paths['directions_5_path']).write_bytes(b'changed')
        Path(self.paths['accumulation_2_path']).unlink()
        for key in ('25', '5', '2'):
            self.assertFalse(c.is_portable_variant(key))
            self.assertTrue(c.needs_reference_check(key))
        self.assertTrue(c.is_portable_variant('500'))

    def test_changed_reference_invalidates_finer_grids(self):
        self.restore()
        c = self.controller
        c.variants['500']['smoothing_state']['base_geometry_wkb'] = b'changed'
        self.assertFalse(c.is_portable_variant('25'))
        self.assertTrue(c.needs_reference_check('25'))
        self.restore()
        Path(self.paths['directions_500_path']).unlink()
        self.assertTrue(c.needs_reference_check('5'))

    def test_unverified_legacy_and_foreign_paths_keep_original_checks(self):
        c = self.controller
        c.restore(self.state().resolution_state)
        self.assertTrue(c.needs_reference_check('25'))
        self.paths['directions_25_path'] = str(self.folder.parent / 'directions_25.tif')
        self.restore()
        self.assertTrue(c.needs_reference_check('25'))
        self.assertFalse(c.needs_reference_check('5'))
        self.snap['reference_geometry_wkb_hex'] = '0011'
        self.restore()
        self.assertTrue(c.needs_reference_check('5'))
        self.snap.clear()
        self.restore()
        self.assertTrue(c.needs_reference_check('2'))
