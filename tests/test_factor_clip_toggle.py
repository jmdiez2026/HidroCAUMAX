"""K and R previews in the IC-5.2 and SNCZI dialogs, with real QGIS providers."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.PyQt.QtWidgets import QFileDialog
from qgis.core import QgsRasterLayer

from caumax_consulta.po_clip import CLIP_VIEW_FILES_PROPERTY
from caumax_consulta.session_store import load_session, save_session
import test_erosivity_dialog
import test_torrentiality_dialog


CASES = (('k', test_torrentiality_dialog.TorrentialityDialogTests),
         ('r', test_erosivity_dialog.ErosivityDialogTests))


@contextmanager
def basin(case, mode='rational'):
    fixture = case()
    try:
        fixture.setUp()
        fixture.open_kind(mode)
        fixture.complete_mean()
        yield fixture
    finally:
        fixture.doCleanups()


def views(fixture):
    layer = fixture.project.mapLayer(fixture.controller._clip_id)
    return [Path(path) for path in layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])]


class FactorClipToggleTests(unittest.TestCase):
    def test_second_click_retires_tiff_view_and_mask_and_third_click_recreates_them(self):
        for kind, case in CASES:
            for mode in ('rational', 'snczi'):
                with self.subTest(kind=kind, mode=mode), basin(case, mode) as f:
                    c = f.controller
                    crop = f.crop()
                    layer_id, record = c._clip_id, deepcopy(c._record)
                    files = [crop, *views(f)]
                    self.assertEqual(len(files), 3)
                    self.assertTrue(all(path.is_file() for path in files))
                    getattr(f.widget, kind + '_clip_button').click()
                    f.drain()
                    self.assertIsNone(f.project.mapLayer(layer_id))
                    self.assertIsNone(c._crop_task)
                    self.assertNotIn('clip', c.snapshot())
                    self.assertEqual(c._record, record)
                    self.assertEqual([path for path in files if path.exists()], [])
                    for suffix in ('_export_button', '_edit_button', '_buffer_check'):
                        self.assertFalse(getattr(f.widget, kind + suffix).isEnabled())
                    self.assertFalse(f.widget.buffer_visible(kind))
                    self.assertNotEqual(f.crop(), crop)
                    self.assertEqual(c._record, record)
                    self.assertEqual(f.source.read_bytes(), f.original)

    def test_toggle_after_export_removes_only_the_working_copy(self):
        for kind, case in CASES:
            with self.subTest(kind=kind), basin(case) as f:
                work = f.crop()
                exported = f.folder / 'export.tif'
                with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(exported), '')):
                    getattr(f.widget, kind + '_export_button').click()
                self.assertEqual(f.controller._clip_path, exported)
                expected = exported.read_bytes()
                getattr(f.widget, kind + '_clip_button').click()
                f.drain()
                self.assertFalse(work.exists())
                self.assertEqual(exported.read_bytes(), expected)
                if kind == 'r':
                    self.assertTrue(exported.with_suffix('.qml').is_file())
                self.assertEqual(f.source.read_bytes(), f.original)

    def test_independent_qgis_layer_keeps_its_file(self):
        for kind, case in CASES:
            with self.subTest(kind=kind), basin(case) as f:
                work = f.crop()
                external = QgsRasterLayer(str(work), 'Copia independiente', 'gdal')
                self.assertTrue(external.isValid())
                f.project.addMapLayer(external)
                getattr(f.widget, kind + '_clip_button').click()
                f.drain()
                self.assertIsNone(f.controller._clip_id)
                self.assertIs(f.project.mapLayer(external.id()), external)
                self.assertTrue(work.is_file())
                self.assertEqual(f.source.read_bytes(), f.original)

    def test_pending_edits_are_blocked_and_saved_edits_survive_hiding_and_redisplay(self):
        for kind, case in CASES:
            with self.subTest(kind=kind), basin(case) as f:
                c = f.controller
                work = f.crop()
                getattr(f.widget, kind + '_edit_button').click()
                editor = c._editor
                row, col = map(int, np.argwhere(editor.model.basin_mask & editor.model.grid.valid)[0])
                self.assertTrue(editor.model.setData(editor.model.index(row, col), '15,1234'))
                c.clip()
                self.assertIn('edición', f.bar.pushMessage.call_args.args[1])
                self.assertEqual(c._clip_path, work)
                editor.accept()
                task = c._edit_task
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                f.drain()
                self.assertFalse(work.exists())
                edited, record = c._clip_path, deepcopy(c._record)
                expected, old_views = edited.read_bytes(), views(f)
                button = getattr(f.widget, kind + '_clip_button')
                button.click()
                f.drain()
                self.assertIn('editado', f.bar.pushMessage.call_args.args[1])
                self.assertEqual(c.snapshot()['result'], record)
                self.assertNotIn('clip', c.snapshot())
                self.assertEqual(edited.read_bytes(), expected)
                self.assertFalse(any(path.exists() for path in old_views))
                button.click()
                f.drain()
                self.assertIsNone(c._crop_task)
                self.assertEqual(c._clip_path, edited)
                self.assertEqual(c._record, record)
                self.assertTrue(all(path.is_file() for path in views(f)))
                self.assertNotEqual(views(f), old_views)
                self.assertEqual(f.source.read_bytes(), f.original)

    def test_saved_session_and_other_resolution_keep_their_referenced_files(self):
        for kind, case in CASES:
            with self.subTest(kind=kind), basin(case) as f:
                d = f.dialog
                button = getattr(f.widget, kind + '_clip_button')
                work = f.crop()
                file = f.folder / 'factor.caumax.json'
                save_session(file, d.analysis, d.query, d.get_smoothing_state())
                d._preserve_working_crops()
                button.click()
                self.assertTrue(work.is_file())
                name = 'torrentiality' if kind == 'k' else 'erosivity'
                saved = load_session(file).smoothing_state[name]
                self.assertEqual(saved['clip']['path'], str(work))
                f.controller.restore(saved)
                f.drain()
                new_views = views(f)
                button.click()
                self.assertTrue(work.is_file())
                self.assertFalse(any(path.exists() for path in new_views))
                other = f.crop()
                variant = dict(smoothing_state={name: f.controller.snapshot()})
                controller = SimpleNamespace(variants={'other': variant}, options=[], busy=False)
                with patch.object(d, '_resolution_controller', controller):
                    button.click()
                self.assertIsNone(f.controller._clip_id)
                self.assertTrue(other.is_file())
                self.assertEqual(f.source.read_bytes(), f.original)
