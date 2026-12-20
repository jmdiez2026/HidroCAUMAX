"""User intent takes precedence over automatic P0 map previews."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qgis.PyQt.QtCore import QObject, pyqtSignal
from qgis.PyQt.QtWidgets import QButtonGroup, QCheckBox, QDialog
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer

from caumax_consulta.po_auto_preview import AutoPoPreview
from caumax_consulta.basin_hydrology import basin_fingerprint


class Widget(QObject):
    changed = pyqtSignal()
    soil_analysis_changed = pyqtSignal()
    po_source_changed = pyqtSignal(str)

    def __init__(self, dialog):
        super().__init__(dialog)
        self.source = 'internal'
        self.po_source_checks = {source: QCheckBox(dialog) for source in
                                 ('internal', 'adr100', 'miteco500', 'siose')}
        self.source_group = QButtonGroup(self)
        self.source_group.setExclusive(True)
        for check in self.po_source_checks.values():
            self.source_group.addButton(check)
        self.po_source_checks['internal'].setChecked(True)
        self.po_internal_buffer_check = QCheckBox(dialog)
        self.po_buffer_check = QCheckBox(dialog)
        self.po_miteco_buffer_check = QCheckBox(dialog)
        self.siose_controls = SimpleNamespace(ids={}, preview_task=None,
            buffer=QCheckBox(dialog), layer=lambda kind: QgsProject.instance().mapLayer(
                self.siose_controls.ids.get(kind, '')), ensure_preview=Mock())

    def snapshot(self):
        return {'po_internal_result': {'mean_mm': 34.7}}

    def selected_po_source(self):
        return self.source

    def po_soil_choice(self):
        return dict(active='igme', checked=['igme'])

    def buffer_visible(self, kind):
        return False


class Dialog(QDialog):
    def __init__(self, source_path):
        super().__init__()
        self.basin_hydrology_widget = Widget(self)
        self.project = QgsProject.instance()
        self.analysis = SimpleNamespace(geometry_wkb=b'basin geometry',
            crs_wkt='EPSG:25830', cell_width=25, cell_height=25)
        self.query = SimpleNamespace(dem_path='dem.tif')
        self._disposed = self._saving_project = self._resolution_pending = False
        self._surface_pending = self._delineation_cleared = False
        self._surface_valid = True
        self._internal_po_controller = SimpleNamespace(busy=False, metres=500)
        self.source_path = source_path
        self.record = dict(mean_mm=34.7, status='ok', source_path=str(source_path))
        self._ids = {}
        self._prune_po_previews = Mock()
        self._start_official_crop = Mock()
        self._can_start_official_crop = Mock(return_value=True)
        self._basin_hydrology_busy = Mock(return_value=False)
        self._cancel_po_preview_task = Mock()
        for kind in ('po', 'po500', 'po_internal'):
            for suffix in ('_clip_task', '_clip_path', '_visible_path', '_clip_source',
                           '_clip_fingerprint'):
                setattr(self, '_' + kind + suffix, None)

    @staticmethod
    def _po_kind(source):
        return {'internal':'po_internal','adr100':'po','miteco500':'po500','siose':'po_siose'}[source]

    def _crop_record(self, kind):
        return self.record

    def _active_clip_layer(self, kind):
        return self.project.mapLayer(self._ids.get(kind, ''))

    def _detach_po_views(self, kinds):
        for kind in kinds:
            layer = self._active_clip_layer(kind)
            if layer is not None:
                self.project.removeMapLayer(layer.id())
            self._ids.pop(kind, None)
            setattr(self, '_' + kind + '_visible_path', None)
            setattr(self, '_' + kind + '_clip_path', None)

    def add_preview(self, kind='po_internal', path=None):
        layer = QgsVectorLayer('Point?crs=EPSG:25830', 'HidroCAUMAX Po preview', 'memory')
        self.project.addMapLayer(layer)
        self._ids[kind] = layer.id()
        setattr(self, '_' + kind + '_visible_path', path or self.source_path)
        setattr(self, '_' + kind + '_clip_source', str(self.source_path))
        setattr(self, '_' + kind + '_clip_fingerprint', basin_fingerprint(self.analysis))
        return layer


class AutoPoPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.addCleanup(self.project.clear)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source = Path(folder.name) / 'source.tif'
        source.touch()
        self.dialog = Dialog(source)
        self.auto = AutoPoPreview(self.dialog, preserve_initial=True)
        self.addCleanup(self.dialog.deleteLater)
        self.addCleanup(self.auto.dispose)
        self.auto.enter()
        self.auto.timer.stop()
        self.auto.context = self.auto.context_key()

    def test_manual_removal_vetoes_queued_and_future_automatic_previews(self):
        d, auto = self.dialog, self.auto
        layer = d.add_preview()
        request = auto.request_key()
        self.project.removeMapLayer(layer.id())
        self.assertFalse(auto.is_current(request))
        # Check cancellation before later MDT changes cancel other sources too.
        d._cancel_po_preview_task.assert_called_once_with('po_internal')
        auto.sync()
        d.basin_hydrology_widget.changed.emit()
        auto.sync()
        d.analysis.cell_width = 5
        auto.sync()
        self.assertTrue(auto.removed_by_user('internal'))
        self.assertEqual(d.record['mean_mm'], 34.7)
        self.assertTrue(d.source_path.is_file())
        self.assertIsNone(d._active_clip_layer('po_internal'))
        d._start_official_crop.assert_not_called()

        # Explicit click on the already selected source allows recreation.
        d.basin_hydrology_widget.po_source_checks['internal'].click()
        auto.sync()
        self.assertFalse(auto.removed_by_user('internal'))
        d._start_official_crop.assert_called_once()

    def test_reference_raster_sources_keep_their_own_veto(self):
        d, auto = self.dialog, self.auto
        for source in ('adr100', 'miteco500'):
            with self.subTest(source=source):
                d.basin_hydrology_widget.source = source
                kind = d._po_kind(source)
                auto.context = auto.context_key()
                layer = d.add_preview(kind)
                self.project.removeMapLayer(layer.id())
                auto.sync()
                self.assertTrue(auto.removed_by_user(source))
                self.assertFalse(auto.removed_by_user('internal'))
                d._start_official_crop.assert_not_called()

    def test_programmatic_detach_and_replacement_are_not_manual_removal(self):
        d, auto = self.dialog, self.auto
        d.add_preview()
        d._detach_po_views(('po_internal',))
        auto.sync()
        self.assertFalse(auto.removed_by_user('internal'))
        d._start_official_crop.assert_called_once()
        d._start_official_crop.reset_mock()
        layer = d.add_preview()
        replacement = d.add_preview(path=d.source_path.with_name('new.tif'))
        self.project.removeMapLayer(layer.id())
        self.assertFalse(auto.removed_by_user('internal'))
        self.assertEqual(d._active_clip_layer('po_internal').id(), replacement.id())

    def test_unrelated_layers_and_manual_visibility(self):
        d, auto = self.dialog, self.auto
        layer = d.add_preview()
        node = self.project.layerTreeRoot().findLayer(layer.id())
        node.setItemVisibilityChecked(False)
        other = QgsVectorLayer('Point', 'other', 'memory')
        self.project.addMapLayer(other)
        self.project.removeMapLayer(other.id())
        with patch('caumax_consulta.po_auto_preview.set_buffer_visible'):
            auto.sync()
        self.assertFalse(node.itemVisibilityChecked())
        self.assertFalse(auto.removed_by_user('internal'))
        d._start_official_crop.assert_not_called()

    def test_siose_removal_blocks_ensure_preview_and_cancels_pending_job(self):
        d, auto = self.dialog, self.auto
        w = d.basin_hydrology_widget
        w.source = 'siose'
        auto.context = auto.context_key()
        layer = d.add_preview('po_siose')
        w.siose_controls.ids['po'] = layer.id()
        task = Mock()
        w.siose_controls.preview_task = task
        self.project.removeMapLayer(layer.id())
        auto.sync()
        self.assertTrue(auto.removed_by_user('siose'))
        w.siose_controls.ensure_preview.assert_not_called()
        task.cancel.assert_called_once()
        auto.resume('siose')
        auto.sync()
        w.siose_controls.ensure_preview.assert_called_once()
