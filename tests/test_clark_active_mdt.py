"""Re-saving an old multi-MDT consultation through Clark keeps just the active run."""
import json
from pathlib import Path
import unittest
from zipfile import ZipFile

import test_session_store as sessions
from caumax_consulta import clark_project, project_files, session_store
from caumax_consulta.clark_context import capture_saved
from caumax_consulta.clark_episode_archive import read_episode


class ClarkActiveMdtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sessions.SessionStoreTests.setUpClass()

    def test_old_multigrid_preserves_episode_and_shared_native_inputs(self):
        fixture = sessions.SessionStoreTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        active, variants = fixture.multiresolution('25')
        session = session_store._document(active['analysis'], active['query'], active['smoothing_state'])
        session.update(version=session_store.RESOLUTION_SCHEMA_VERSION,
                       resolution_state=session_store._resolution_document(variants))
        context = capture_saved(session_store._decode(session))
        source = fixture.folder / 'older.hidrocuenca'
        output = fixture.folder / 'current.hidrocuenca'
        for path in (fixture.dem_path, fixture.directions_path, Path(context.dem_path)):
            path.with_suffix('.tfw').write_bytes(b'world file')
        key = context.fingerprint + '@25x25'
        tables = {key: {}, 'old@500x500': {'path': str(fixture.directions_path)}}
        layers = [
            dict(group=0, path=str(fixture.directions_path), properties={'hidrocaumax/dem_resolution': [500, 500]}),
            dict(group=1, path=context.dem_path, properties={'hidrocaumax/dem_resolution': [25, 25]}),
        ]
        payload = dict(session=session, panels={'variants': tables}, tab=-1,
                       map={'layers': layers, 'groups': [dict(group=None), dict(group=None)]},
                       settings=dict(layers={'native': str(fixture.dem_path)}))
        project_files.write_archive(source, payload)
        state = dict(grid_factor=1., storm_label='Borrador')
        clark_project.save_project(output, source, clark_project.file_stamp(source),
                                   None, context, None, None, state)
        with ZipFile(output) as archive:
            data = project_files._manifest(archive)
            names = {Path(name).name for name in data['files']}
            self.assertTrue({'original-dem.tif', 'original-dem.tfw', 'dem-25.tif',
                             'dem-25.tfw', 'directions-25.tif'} <= names)
            self.assertTrue({'original-directions.tif', 'original-directions.tfw'}.isdisjoint(names))
            stored = data['session']['resolution_state']
            self.assertEqual(list(stored['variants']), ['25'])
            self.assertEqual([o['key'] for o in stored['options']], ['25'])
            self.assertEqual(data['panels']['variants'], {key: {}})
            self.assertEqual([item['group'] for item in data['map']['layers']], [0])
            self.assertEqual(len(data['map']['groups']), 1)
        restored = project_files.read_archive(output, fixture.folder / 'reopened')
        self.assertEqual(session_store._decode(restored['session']).analysis.cell_width, 25.)
        self.assertEqual(read_episode(output)[3], state)
        with ZipFile(source) as archive:
            original = json.loads(archive.read(project_files.MANIFEST))
            self.assertEqual(set(original['session']['resolution_state']['variants']), {'500', '25'})
