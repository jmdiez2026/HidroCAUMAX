"""Second press of the Po crop action on temporary and portable previews."""
from pathlib import Path
import unittest
from unittest.mock import patch

from qgis.PyQt.QtWidgets import QFileDialog

import test_internal_po_dialog as fixtures
from caumax_consulta.po_clip import CLIP_VIEW_FILES_PROPERTY, PO_KINDS, clip_layer_path
from caumax_consulta.portable_project import unpack_project


class PoPreviewToggleTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.InternalPoDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.fx = self.case.fx
        self.project = self.fx.project

    def prepare(self):
        self.case.select_and_crop()
        for kind in ('po', 'po500'):
            self.fx.click_new_crop(kind)

    def remove(self, dialog, kind, extra=()):
        layer = dialog._active_clip_layer(kind)
        self.assertIsNotNone(layer, kind)
        layer_id = layer.id()
        widget = dialog.basin_hydrology_widget
        previous = widget.snapshot()
        source = Path(dialog._crop_record(kind)['source_path'])
        files = {clip_layer_path(layer), *map(Path, layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])),
                 *extra}
        self.assertTrue(all(path.is_file() for path in files))
        self.fx.control(kind, 'clip_button', widget).click()
        self.assertIsNone(self.project.mapLayer(layer_id))
        self.assertIsNone(self.project.layerTreeRoot().findLayer(layer_id))
        self.assertIsNone(dialog._active_clip_layer(kind))
        self.assertIsNone(getattr(dialog, '_' + kind + '_clip_task'))
        self.assertEqual([p for p in files if p.exists()], [])
        self.assertEqual(widget.snapshot(), previous)
        self.assertTrue(source.is_file())
        self.assertFalse(self.fx.control(kind, 'buffer_check', widget).isEnabled())
        self.assertFalse(self.fx.control(kind, 'export_button', widget).isEnabled())

    def portable(self):
        from caumax_consulta import project_calculation_settings
        self.prepare()
        dialog = self.fx.dialog
        destination = self.fx.folder / 'example.hidrocuenca'
        permanent = self.fx.folder / 'exported.tif'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(permanent), '')):
            self.fx.widget.po_export_button.click()
        exported = permanent.read_bytes()
        self.enterContext(patch('caumax_consulta.portable_project.results_directory', return_value=self.fx.folder))
        with patch.object(project_calculation_settings, 'capture_settings', return_value={}), \
                patch.object(dialog, '_state_for_output', return_value=dialog.get_smoothing_state()):
            dialog.save_project(destination)
        original = destination.read_bytes()
        for kind in PO_KINDS:
            self.remove(dialog, kind)
        bundle = unpack_project(destination)
        reopened = self.fx.case.make_dialog(bundle.saved, query=bundle.saved.query)
        bundle.restore_view(reopened)
        for kind in PO_KINDS:
            def matching_layers():
                return [l for l in self.project.mapLayers().values()
                        if l.customProperty('HidroCAUMAX/hydrology_clipped') == kind]
            self.assertEqual(len(matching_layers()), 1)
            exported_view = [Path(i['path']) for i in bundle.map_data['layers']
                             if i['properties'].get('HidroCAUMAX/hydrology_clipped') == kind]
            self.assertEqual(len(exported_view), 1)
            self.remove(reopened, kind, exported_view)
            self.assertEqual(matching_layers(), [])
        self.assertFalse(any(file.exists() for _, file in bundle.po_previews))
        self.assertEqual(permanent.read_bytes(), exported)
        self.assertEqual(destination.read_bytes(), original)
        second = unpack_project(destination)
        self.assertNotEqual(second.folder, bundle.folder)
        for kind in PO_KINDS:
            self.assertTrue(Path(second.saved.smoothing_state['hydrology_clips'][kind]['path']).is_file())
        self.fx.assert_originals()

    def test_rational_portable_save_reopen_and_remove(self):
        self.portable()

    def test_snczi_portable_save_reopen_and_remove(self):
        self.fx.open_snczi_clip_dialog()
        self.portable()

    def test_second_click_after_switching_grids(self):
        d = self.fx.dialog
        self.prepare()
        old = [d._active_clip_layer(kind) for kind in PO_KINDS]
        paths = [clip_layer_path(layer) for layer in old]
        layer_ids = [layer.id() for layer in old]
        views = [Path(p) for layer in old for p in layer.customProperty(CLIP_VIEW_FILES_PROPERTY)]
        controller = self.fx.case.controller_with_fine_variant()
        for key in ('5', '25'):
            variant = controller.variants[key]
            d._resolution_result(key, variant['analysis'], variant['query'])
            d._update_smoothing()
            self.case.complete(d._surface_task)
            self.assertTrue(all(path.is_file() for path in paths))
            self.assertFalse(any(self.project.mapLayer(lid) for lid in layer_ids))
            self.assertFalse(any(v.exists() for v in views))
        for kind in PO_KINDS:
            self.remove(d, kind)
        self.fx.assert_originals()

    def test_table_preview_disappears_even_if_highlight_task_is_pending(self):
        d, w = self.fx.dialog, self.fx.widget
        self.case.complete(self.case.supply())
        highlight = d._internal_po_highlight
        for source, kind in (('adr100', 'po'), ('miteco500', 'po500'), ('internal', 'po_internal')):
            with self.subTest(source=source):
                w.set_po_source(source)
                if kind == 'po_internal':
                    panel = w._internal_panel
                    panel.details_button.setChecked(True)
                else:
                    panel = w.po_reference_panels[source]
                    panel.details_button.setChecked(True)
                    self.case.complete(panel._task)
                panel.table.cellClicked.emit(2, 1)
                selection = highlight._task
                self.case.complete(getattr(d, '_' + kind + '_clip_task'))
                self.remove(d, kind)
                self.assertIsNone(highlight._selection)
                self.assertIsNone(highlight._item)
                if kind != 'po_internal':
                    self.assertTrue(selection.isCanceled())
                    selection.finished(True)
                    self.assertIsNone(highlight._task)
                panel.details_button.setChecked(False)
        self.fx.assert_originals()
