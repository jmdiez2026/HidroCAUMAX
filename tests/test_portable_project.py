"""Round trips in isolated QGIS with the original calculation paths unavailable."""
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import QDialog, QFileDialog
from qgis.core import QgsApplication

import test_internal_po_dialog as internal
import test_project_calculation_settings as native
from caumax_consulta import project_calculation_settings as settings
from caumax_consulta.example_projects import example_path
from caumax_consulta.portable_project import PortableProject, save_basin, unpack_project
from caumax_consulta.project_files import MANIFEST, is_portable
from caumax_consulta.rational_manual_dialog import ManualRationalPanel


class PortableProjects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / 'proyecto.hidrocuenca'
        self.enterContext(patch('caumax_consulta.portable_project.results_directory', return_value=self.root))

    def make_manual(self):
        chooser = native.CalculationSettingsTests()
        chooser.setUp()
        self.addCleanup(chooser.doCleanups)
        chooser.ini.setValue('/caumax/basinsize', '12.75')
        self.originals = self.root / 'orígenes'
        self.digests = {}
        for i, role in enumerate(settings.LAYER_KEYS):
            path = self.originals / role / 'original.tif'
            path.parent.mkdir(parents=True)
            ds = gdal.GetDriverByName('GTiff').Create(str(path), 8, 8, 1, gdal.GDT_Float32)
            ds.GetRasterBand(1).Fill(10+i)
            ds = None
            self.digests[role] = hashlib.sha256(path.read_bytes()).hexdigest()
            chooser.native._layerPaths[getattr(chooser.native, role)] = str(path)
        (self.originals / 'P0' / 'original.tif.msk').write_bytes(b'auxiliary data')
        (self.originals / 'P0' / 'private.tif').write_bytes(b'unrelated')
        owner = QDialog()
        self.addCleanup(sip.delete, owner)
        panel = ManualRationalPanel(owner, None)
        self.addCleanup(panel.dispose)
        self.enterContext(patch('caumax_consulta.consultation_paths.application_directory', return_value=self.root))
        self.enterContext(patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.output), '')))
        self.warning = self.enterContext(patch('caumax_consulta.rational_manual_dialog.QMessageBox.warning'))
        for key, value in dict(area='3', tc='0,5', pd='86,81', torrentiality='10', p0='8,27',
                               beta='1', ft='1').items():
            panel.fields[key].setText(value)
        self.assertEqual(panel.save_application(), self.output, self.warning.call_args)
        return panel, chooser

    def test_move_file_and_recover_exact_native_originals_and_minimum(self):
        panel, chooser = self.make_manual()
        expected_flow = panel.result.flow
        with ZipFile(self.output) as z:
            self.assertEqual(len([s for s in z.namelist() if s.endswith('/original.tif')]), 10)
            self.assertFalse(any('private.tif' in s for s in z.namelist()))
            self.assertNotIn(str(self.originals).encode(), z.read(MANIFEST))
        moved = self.root / 'otro equipo'
        moved.mkdir()
        target = self.output.rename(moved / self.output.name)
        self.originals.rename(self.root / 'desconectados')
        settings.restore_settings(dict(minimum_basin_km2=3, layers={}))
        bundle = unpack_project(target)
        self.assertEqual(settings.capture_settings()['minimum_basin_km2'], 3.)
        bundle.apply_settings()
        panel.restore_application(bundle.saved)
        bundle.restore_view(panel)
        self.assertAlmostEqual(panel.result.flow, expected_flow)
        self.assertEqual(chooser.dialog.txtBasinSize.text(), '12.75')
        for role, digest in self.digests.items():
            key = getattr(chooser.native, role)
            source = Path(chooser.native.getLayerPath(key))
            self.assertTrue(source.is_relative_to(bundle.folder))
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)
            self.assertEqual(chooser.dialog.layerbuttons[key][1].currentText(), str(source))
        self.assertTrue(Path(bundle.settings['layers']['P0'] + '.msk').is_file())
        self.assertEqual(panel.save_application(), self.output)
        second = unpack_project(self.output)
        self.assertNotEqual(second.folder, bundle.folder)
        for role, raw in second.settings['layers'].items():
            self.assertEqual(hashlib.sha256(Path(raw).read_bytes()).hexdigest(), self.digests[role])

    def test_included_example_is_never_the_destination_for_live_changes(self):
        episode = self.root / 'episodio'
        episode.mkdir()
        (episode / 'estado.json').write_text('{}', encoding='utf-8')
        path = str(example_path('basturs'))
        bundle = PortableProject(None, self.root, {}, {}, {}, -1, source_path=path)
        dialog = SimpleNamespace()
        with (patch('caumax_consulta.portable_project.restore_map'),
              patch('caumax_consulta.portable_project.restore_panels')):
            bundle.restore_view(dialog)
            self.assertIsNone(dialog._portable_project_path)
            self.assertIsNone(dialog._clark_project_path)
            self.assertEqual(dialog._clark_episode_dir, episode)

            bundle.source_path = str(self.output)
            bundle.restore_view(dialog)
            self.assertEqual(dialog._portable_project_path, str(self.output))
            self.assertEqual(dialog._clark_project_path, str(self.output))

    def test_failed_save_keeps_existing_project_and_never_uses_an_external_path(self):
        panel, _ = self.make_manual()
        previous = self.output.read_bytes()
        (self.originals / 'FLOWDIRS' / 'original.tif').rename(self.root / 'retirado.tif')
        self.assertIsNone(panel.save_application())
        self.warning.assert_called_once()
        self.assertEqual(previous, self.output.read_bytes())
        self.assertFalse(list(self.root.glob('*.tmp')))

    def test_changed_bytes_unsafe_member_or_unpacked_override_rejected_before_preferences(self):
        self.make_manual()
        before = settings.capture_settings()
        for case in ('tamper', 'unsafe', 'external'):
            with self.subTest(case=case):
                bad = self.root / 'bad.hidrocuenca'
                with ZipFile(self.output) as source, ZipFile(bad, 'w') as dst:
                    for member in source.namelist():
                        content = source.read(member)
                        if case == 'tamper' and member.endswith('.tif'):
                            content = content[:-1] + bytes([content[-1] ^ 1])
                        if case == 'external' and member == MANIFEST:
                            doc = json.loads(content)
                            doc['settings']['layers']['MDT'] = before['layers']['MDT']
                            content = json.dumps(doc).encode()
                        dst.writestr(member, content)
                    if case == 'unsafe':
                        dst.writestr('datos/0000/../escape.tif', b'bad')
                with self.assertRaises(ValueError):
                    unpack_project(bad)
                self.assertEqual(before, settings.capture_settings())
                self.assertFalse(list(self.root.glob('hc-*')))

    def _basin(self, snczi):
        case = internal.InternalPoDialogTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        fx = case.fx
        if snczi:
            fx.open_snczi_clip_dialog()
        case.select_and_crop()
        fx.finish_edit(fx.begin_edit('po_internal', 36))
        d = fx.dialog
        before = d.rational_p0_input()
        self.assertGreater(before[2], 8)
        d.analysis_tabs.setCurrentIndex(d.analysis_tab_ids.index(3))
        with patch.object(settings, 'capture_settings', return_value={}):
            save_basin(d, self.output, d.analysis, d.query, d.get_smoothing_state())
        self.assertTrue(is_portable(self.output))
        bundle = unpack_project(self.output)
        self.assertEqual(bundle.tab, 3)
        reopened = fx.case.make_dialog(bundle.saved, query=bundle.saved.query)
        bundle.restore_view(reopened)
        self.assertEqual(reopened.rational_p0_input(), before)
        self.assertEqual(reopened.analysis_tabs.currentIndex(), reopened.analysis_tab_ids.index(3))
        clip = Path(reopened._po_internal_clip_path)
        self.assertTrue(clip.is_relative_to(bundle.folder))
        self.assertTrue(clip.is_file())
        state = reopened.basin_hydrology_widget.snapshot()
        source = Path(state['po_internal_result']['source_path'])
        self.assertTrue(source.with_suffix('.classes.tif').is_file())
        self.assertTrue(source.is_relative_to(bundle.folder))
        self.assertEqual(gdal.Open(str(clip)).GetMetadataItem('HIDROCAUMAX_SOURCE'), str(source))
        self.assertEqual(state['po_internal_result']['edited_clip_sha256'],
                         hashlib.sha256(clip.read_bytes()).hexdigest())
        self.assertTrue(reopened.basin_hydrology_widget.po_internal_edit_button.isEnabled())
        self.assertTrue(Path(bundle.saved.query.dem_path).is_relative_to(bundle.folder))
        fx.assert_originals()

    def test_legacy_po_identified_before_original_folder_is_replaced(self):
        from caumax_consulta.portable_project import _identify_legacy_po
        states = [{'p0_result': dict(source_path=path, mean_mm=20.45)} for path in (
            'C:/QGIS/python/plugins/caumax/data/p0.tif', 'D:/caumax/data/p0.tif',
            'D:/other/p0.tif', 'D:/other/internal.tif')]
        states[3]['po_source'] = 'internal'
        def study(data):
            return {'smoothing_state': {'basin_hydrology': data}}
        session = study(states[0])
        session['resolution_state'] = {'variants': dict(zip(('500','25','5'), map(study, states[1:])))}
        _identify_legacy_po(session)
        for state in states[:2]:
            self.assertEqual(state['po_source'], 'miteco500')
            self.assertIsNone(state['p0_result'])
            self.assertEqual(state['po_miteco_result']['mean_mm'], 20.45)
        self.assertNotIn('po_source', states[2])
        self.assertEqual(states[3]['po_source'], 'internal')

    def test_rational_edited_internal_po(self):
        self._basin(False)

    def test_snczi_edited_internal_po(self):
        self._basin(True)

    def test_clc_edit_preserves_live_changes_and_previous_project_until_po_is_updated(self):
        from caumax_consulta.project_panels import capture_panels, remember_panels, restore_cached_panels

        case = internal.InternalPoDialogTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        fx = case.fx
        self.enterContext(patch('caumax_consulta.clc2000_controller.results_directory', return_value=fx.folder))
        self.enterContext(patch.object(settings, 'capture_settings', return_value={}))
        for mode in ('rational', 'snczi'):
            with self.subTest(mode=mode):
                if mode == 'snczi':
                    fx.open_snczi_clip_dialog()
                case.complete(case.supply('311', inferred_code='31150'))
                dialog = fx.dialog
                clc = dialog._clc2000_controller

                def save():
                    save_basin(dialog, self.output, dialog.analysis, dialog.query, dialog.get_smoothing_state())

                save()
                previous = self.output.read_bytes()
                clc.show_clip()
                layer = clc._basin_layer()
                self.assertTrue(layer.startEditing())
                parcel = next(layer.getFeatures())
                column = layer.fields().indexFromName('CODIGO_CLC')
                self.assertTrue(layer.changeAttributeValue(parcel.id(), column, '112'))
                with self.assertRaisesRegex(ValueError, 'Guardar edición'):
                    save()
                self.assertTrue(layer.isEditable() and layer.isModified())
                self.assertEqual(layer.getFeature(parcel.id())[column], '112')
                self.assertEqual(self.output.read_bytes(), previous)
                self.assertTrue(layer.commitChanges())
                with self.assertRaisesRegex(ValueError, 'Po interno'):
                    save()
                if mode == 'snczi':
                    # Leaving a resolution before the queued recalculation must
                    # not freeze its old Po when that resolution is restored.
                    remember_panels(dialog)
                    with patch.object(dialog, 'analysis', None), patch.object(dialog, '_internal_po_controller', None):
                        with self.assertRaisesRegex(ValueError, 'resolución'):
                            capture_panels(dialog)
                    dialog._internal_po_controller.timer.stop()
                    self.assertTrue(restore_cached_panels(dialog))
                task = case.pending()
                with self.assertRaisesRegex(ValueError, 'Po interno'):
                    save()
                self.assertEqual(self.output.read_bytes(), previous)
                case.complete(task)
                save()
                bundle = unpack_project(self.output)
                hydro = bundle.saved.smoothing_state['basin_hydrology']
                self.assertEqual(hydro['po_internal_result']['mean_mm'], 8.)
                self.assertEqual(hydro['po_internal_info']['codes'], ['112'])
                self.assertEqual(hydro['po_internal_info']['land_cover']['codes'], {'clc3': ['11200']})
                record = next(iter(bundle.panels['variants'].values()))['clc']['result']
                self.assertEqual(record['features'][0]['code'], '112')
                self.assertFalse(record['features'][0]['inferred_code'])
