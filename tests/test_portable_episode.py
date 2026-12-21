"""Clark data and the native consultation must share one verified inventory."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import test_session_store as sessions
from caumax_consulta import portable_project as projects, project_files as files
from caumax_consulta.clark_context import capture_saved
from caumax_consulta.clark_episode_archive import read_episode, write_episode


class PortableEpisodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sessions.SessionStoreTests.setUpClass()

    def setUp(self):
        fixture = sessions.SessionStoreTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.root = fixture.folder
        self.fixture = fixture
        self.project = self.root / 'consulta.hidrocuenca'
        change = patch.object(projects, 'results_directory', return_value=self.root)
        change.start()
        self.addCleanup(change.stop)

    def test_promote_multigrid_json_keeps_only_active_grid_without_live_project(self):
        self.fixture.save_multiresolution('25')
        saved = sessions.session_store.load_session(self.fixture.path)
        with patch.object(projects, 'capture_map', side_effect=AssertionError):
            projects.save_saved_basin(saved, self.project)
        bundle = projects.unpack_project(self.project)
        self.assertEqual(bundle.saved.resolution_state['active_key'], '25')
        self.assertEqual(set(bundle.saved.resolution_state['variants']), {'25'})
        self.assertEqual(set(saved.resolution_state['variants']), {'500', '25'})
        self.assertEqual(bundle.settings, {})
        self.assertEqual(bundle.panels, {})
        self.assertEqual(bundle.map_data['layers'], [])
        self.assertTrue(Path(bundle.saved.query.dem_path).is_file())
        self.assertNotEqual(saved.query.dem_path, bundle.saved.query.dem_path)
        dialog = SimpleNamespace(_clark_episode_dir='old', _clark_project_path='old')
        bundle.restore_view(dialog)
        self.assertIsNone(dialog._clark_episode_dir)
        self.assertIsNone(dialog._clark_project_path)

    def _combined(self):
        hydro = self.fixture.basin_hydrology_fixture()
        hydro.update(po_source='miteco500', po_miteco_result=dict(hydro['p0_result'], mean_mm=24.6))
        initial = self.fixture.save(state=dict(self.fixture.state, basin_hydrology=hydro))
        saved = sessions.session_store.load_session(initial)
        context = capture_saved(saved)
        state = {'grid_factor': 1., 'storm_label': 'Ejemplo de borrador'}
        draft = self.root / 'draft.zip'
        with ZipFile(draft, 'w') as archive:
            write_episode(archive, context, None, None, state)
        episode_dir = self.root / 'episodio'
        episode_dir.mkdir()
        with ZipFile(draft) as archive:
            for name in ('cuenca.wkb', 'estado.json'):
                (episode_dir / name).write_bytes(archive.read('episodio/' + name))
        payload = dict(settings={}, panels={}, tab=-1, session=json.loads(initial.read_text(encoding='utf8')),
                       map=dict(version=1, crs='', rotation=0., extent=None, layers=[], groups=[]))
        files.write_archive(self.project, payload, episode_dir=episode_dir)
        return payload, state

    def test_restore_and_resave_analysis_retains_episode_with_original_fingerprint(self):
        payload, state = self._combined()
        bundle = projects.unpack_project(self.project)
        dialog = SimpleNamespace(analysis=bundle.saved.analysis, query=bundle.saved.query)
        bundle.restore_view(dialog)
        self.assertEqual(dialog._clark_project_path, str(self.project))
        self.assertEqual(dialog._clark_episode_dir, bundle.folder / 'episodio')
        with patch.object(projects, 'capture_panels', return_value={}), \
                patch.object(projects, 'capture_map', return_value=payload['map']), \
                patch.object(projects.settings_api, 'capture_settings', return_value={}):
            projects.save_basin(dialog, self.project, dialog.analysis, dialog.query,
                                bundle.saved.smoothing_state)
        context, _, _, restored = read_episode(self.project)
        self.assertEqual(restored, state)
        self.assertEqual(context.fingerprint, capture_saved(bundle.saved).fingerprint)
        hydro = payload['session']['smoothing_state']['basin_hydrology']
        hydro['po_miteco_result']['mean_mm'] = 35.
        self.assertIsNone(projects._retained_episode(dialog, payload['session']))
        hydro['po_miteco_result']['mean_mm'] = 24.6
        self.fixture.save_multiresolution('25')
        dialog.analysis = sessions.session_store.load_session(self.fixture.path).analysis
        self.assertIsNone(projects._retained_episode(dialog, payload['session']))

    def test_reject_unknown_members_missing_wkb_and_gis_aliases(self):
        self._combined()
        with ZipFile(self.project) as archive:
            members = {n: archive.read(n) for n in archive.namelist()}
        for invalid in ('episodio/payload.py', 'episodio/../x.bin', 'episodio/clark/new.bin',
                        'episodio/estado.json.exe', 'episodio/po.tif'):
            with self.assertRaises(ValueError):
                files._check_name(invalid)
        for case in ('missing', 'alias', 'corrupt'):
            with self.subTest(case=case):
                changed = dict(members)
                manifest = json.loads(changed[files.MANIFEST])
                if case == 'missing':
                    del manifest['files']['episodio/cuenca.wkb']
                    del changed['episodio/cuenca.wkb']
                elif case == 'alias':
                    manifest['session']['query']['dem_path'] = 'hc-file:episodio/estado.json'
                else:
                    changed['episodio/cuenca.wkb'] = bytes(len(changed['episodio/cuenca.wkb']))
                changed[files.MANIFEST] = json.dumps(manifest)
                with ZipFile(self.project, 'w') as archive:
                    for name, value in changed.items():
                        archive.writestr(name, value)
                with self.assertRaises(ValueError):
                    projects.unpack_project(self.project)
