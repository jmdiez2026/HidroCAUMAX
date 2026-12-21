"""Saving a basin only packages the most recently applied terrain grid."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import test_session_store as sessions
from test_rational_basin import rational_fixture
from caumax_consulta import portable_project, project_map, project_panels, resolution_controller
from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.session_store import active_resolution_state


class ActiveMdtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sessions.SessionStoreTests.setUpClass()

    def setUp(self):
        self.fixture = sessions.SessionStoreTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.folder
        self.path = self.root / 'saved.hidrocuenca'

    def _dialog(self, selected, state):
        controller = SimpleNamespace(active_key=state['active_key'], variants=state['variants'],
                                     options=state['options'], ensure_all=Mock(side_effect=AssertionError))
        return SimpleNamespace(analysis=selected['analysis'], query=selected['query'],
                _internal_po_highlight=Mock(), _saving_project=False, _resolution_pending=False,
                _delineation_cleared=False, _resolution_discovering=False, _disposed=False,
                _resolution_controller=controller, _active_resolution_key=state['active_key'],
                _project_panel_cache={'old@10x10': {'_pending_clc_po': True}},
                _state_for_output=lambda: selected['smoothing_state'])

    def _save_and_open(self, dialog):
        with patch.object(portable_project.settings_api, 'capture_settings', return_value={}), \
                patch.object(portable_project, 'results_directory', return_value=self.root), \
                patch.object(project_panels, '_capture', return_value={}), \
                patch.object(project_panels, '_pending_clc_po', return_value=False):
            BasinDialog.save_project(dialog, self.path)
            self.assertFalse(dialog._saving_project)
            dialog._resolution_controller.ensure_all.assert_not_called()
            self.assertIn('old@10x10', dialog._project_panel_cache)
            return portable_project.unpack_project(self.path)

    def test_snczi_save_active_only_and_ignore_other_incomplete_grids(self):
        for active in ('25', '500'):
            with self.subTest(active=active):
                selected, state = self.fixture.multiresolution(active)
                state['options'].append(dict(key='5', available=True))
                dialog = self._dialog(selected, state)
                saved = self._save_and_open(dialog)
                self.assertEqual(list(saved.saved.resolution_state['variants']), [active])
                self.assertEqual([opt['key'] for opt in saved.saved.resolution_state['options']], [active])
                self.assertEqual(saved.saved.analysis.cell_width, float(active))
                self.assertEqual(saved.saved.smoothing_state['map_png'], selected['smoothing_state']['map_png'])
                self.assertEqual(list(saved.panels['variants']), [project_panels._identity(dialog.analysis)])
                self.assertEqual(set(state['variants']), {'25', '500'})
                with ZipFile(self.path) as archive:
                    names = {Path(path).name for path in archive.namelist()}
                    self.assertIn(Path(dialog.query.dem_path).name, names)
                    other = state['variants']['500' if active == '25' else '25']['query']
                    self.assertNotIn(Path(other.dem_path).name, names)
                    self.assertNotIn(Path(other.directions_path).name, names)

    def test_rational_25m_reopens_without_a_second_native_500m_run(self):
        with rational_fixture() as native:
            self.fixture.query = native.query
            selected, state = self.fixture.multiresolution('25')
            saved = self._save_and_open(self._dialog(selected, state)).saved
            self.assertEqual(list(saved.resolution_state['variants']), ['25'])
            self.assertEqual(saved.query.rational_context['area_m2'], native.query.rational_context['area_m2'])
            controller = resolution_controller.ResolutionController(saved.analysis, saved.query)
            self.addCleanup(controller.dispose)
            self.assertTrue(controller.restore(saved.resolution_state))
            self.assertEqual(controller.active_key, '25')
            self.assertEqual(list(controller.variants), ['25'])
            self.assertTrue(controller.is_portable_variant('25'))

    def test_do_not_silently_substitute_a_different_grid(self):
        selected, state = self.fixture.multiresolution('25')
        del state['variants']['25']
        with self.assertRaises(ValueError):
            active_resolution_state(state)
        dialog = self._dialog(selected, state)
        with self.assertRaises(ValueError):
            BasinDialog.save_project(dialog, self.path)
        self.assertFalse(dialog._saving_project)
        self.assertFalse(self.path.exists())

    def test_other_divides_and_cached_dem_layers_stay_out_of_map(self):
        selected, state = self.fixture.multiresolution('25')
        dialog = self._dialog(selected, state)
        dialog._boundary_layers = SimpleNamespace(key='current', _result_keys={'old', 'current'})
        matches = project_map._scope(dialog)
        self.assertFalse(matches(None, {'HidroCAUMAX/boundary_owner': 'old'}))
        self.assertFalse(matches(None, {'hidrocaumax/dem_resolution': [500, 500]}))
        self.assertTrue(matches(None, {'HidroCAUMAX/boundary_owner': 'current'}))
        self.assertTrue(matches(None, {'hidrocaumax/dem_resolution': [25, 25]}))
