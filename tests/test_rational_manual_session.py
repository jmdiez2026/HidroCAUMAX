"""Manual applications saved in either window must reopen without querying a basin."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QMessageBox
from qgis.core import QgsApplication, QgsPointXY

from caumax_consulta.portable_project import unpack_project
from caumax_consulta.rational_manual_dialog import ManualRationalPanel
from caumax_consulta.rational_manual_session import FORMAT, manual_document
from caumax_consulta.session_store import load_session


class ManualSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'aplicación.hidrocuenca'
        self.enterContext(patch('caumax_consulta.portable_project.results_directory',
                                return_value=self.path.parent))
        self.owner = QDialog()
        self.panel = ManualRationalPanel(self.owner, None)
        self.dialog = self.mock(QFileDialog, 'getSaveFileName', return_value=(str(self.path), ''))
        self.warning = self.mock(QMessageBox, 'warning')
        directory = patch('caumax_consulta.consultation_paths.application_directory',
                          return_value=self.path.parent)
        directory.start()
        self.addCleanup(directory.stop)

    def mock(self, owner, name, **kwargs):
        item = patch.object(owner, name, **kwargs)
        self.addCleanup(item.stop)
        return item.start()

    def tearDown(self):
        self.panel.dispose()
        sip.delete(self.owner)
        self.app.processEvents()

    def test_round_trip_without_coordinates_and_overridden_area_factor(self):
        p = self.panel
        p.period_combo.setCurrentText('73,25')
        for key, text in dict(area='3', tc='0,5', pd='86,81', torrentiality='10',
                              p0='8,27', beta='1', ft='1', fra='0,9728').items():
            p.fields[key].setText(text)
        result = p.result
        self.assertIsNotNone(result.flow)
        p.open_storm()
        p._storm.analysis_tabs.setCurrentIndex(p._storm.AGRO)
        self.dialog.return_value = (str(self.path.with_suffix('')), '')
        self.assertEqual(p.save_application(), self.path)
        self.warning.assert_not_called()
        document = load_session(self.path, allow_manual=True)
        self.assertEqual(document['format'], FORMAT)
        self.assertIsNone(document['point_25830'])
        self.assertNotIn('analysis', document)
        with self.assertRaises(ValueError):
            load_session(self.path)
        project = unpack_project(self.path)
        self.assertEqual(project.panels['manual']['tab'], 4)
        p.fields['area'].setText('6')
        p.restore_application(document)
        project.restore_view(p)
        self.assertEqual(p._storm.analysis_tabs.currentIndex(), p._storm.AGRO)
        self.assertEqual(p.result, result)
        self.assertEqual(p.fields['fra'].text(), '0,9728')
        self.assertEqual(p.period_combo.currentText(), '73,25')
        p.fields['fra'].clear()
        self.assertEqual(p.result.origins['fra'], 'calculated')

    def test_analysis_button_saves_storm_and_point_without_resampling_on_restore(self):
        p = self.panel
        p.climate_combo.setCurrentIndex(2)
        def sample(*args, keys, **kwargs):
            values = dict(pd=86.81003, ccc=4.213, torrentiality=10, beta=.91, ft=1.1)
            return {k: values[k] for k in keys}, {}, {}
        with patch('caumax_consulta.rational_manual_dialog.query_zone', side_effect=sample), \
                patch('caumax_consulta.rational_manual_dialog.query_correctors', side_effect=sample):
            p.select_point(QgsPointXY(335432.852191915, 4661651.7553238))
            p.period_combo.setCurrentText('75')
            p.fields['ccc'].setText('-2,35')
            p.fields['tc'].setText('0,5')
            p.open_storm()
            storm = p._storm
            storm.series.edits['pd', 5] = 45.3
            widget = storm.storm_blocks_widget
            widget.block_count.setValue(6)
            widget.moisture_combo.setCurrentIndex(widget.moisture_combo.findData('wet'))
            storm.save_project_button.click()
        self.warning.assert_not_called()
        self.dialog.assert_called_once()
        self.assertFalse(p._refresh_timer.isActive())
        state = manual_document(p)
        result = p.result
        data = load_session(self.path, allow_manual=True)
        with patch('caumax_consulta.rational_manual_dialog.query_zone') as zone, \
                patch('caumax_consulta.rational_manual_dialog.query_correctors') as region:
            p.restore_application(data)
            p.open_storm()
            self.assertEqual(manual_document(p), state)
            self.assertEqual(p.result, result)
            self.assertEqual(p._storm.series.edits['pd', 5], 45.3)
            self.assertEqual(p._storm.storm_blocks_widget.moisture_combo.currentData(), 'wet')
            self.assertEqual(p._storm.storm_blocks_widget.block_count.value(), 6)
            self.assertIsNotNone(p.point_layer_id)
            self.assertEqual(p.climate_combo.currentText(), 'Ccc manual')
            p.fields['ccc'].clear()
            self.assertEqual(p.result.values['ccc'], 4.213)
            self.assertEqual(p.climate_combo.currentIndex(), 2)
            zone.assert_not_called()
            region.assert_not_called()

    def test_mixed_interpolation_survives_reload_without_opening_cedex(self):
        p = self.panel
        with patch.object(p, '_draw_marker'), patch.object(p, '_sample_point'):
            p.select_point(QgsPointXY(335432., 4661651.))
            p.fields['pd'].setText('108,25')
            p.period_combo.setCurrentText('50')
            p.series.sampled_pd.update({25: 62.75, 100: 91.25})
            p.sampled['pd'] = 77.
            p.recalculate()
            self.assertEqual(p.result.values['pd'], 85.5)
            self.assertEqual(p.save_application(), self.path)
            doc = load_session(self.path, allow_manual=True)
            self.assertEqual(doc['pd_cedex'], {'25': 62.75, '100': 91.25})
            p.series.sampled_pd.clear()
            p.restore_application(doc)
            self.assertEqual(p.result.values['pd'], 85.5)
            self.assertEqual(p.series.context(p.result).cedex[100], 91.25)
            self.assertEqual(p.series.context(p.result).rainfall[100], 108.25)
            p.period_combo.setCurrentText('100')
            self.assertEqual(p.result.values['pd'], 108.25)
            p.fields['pd'].clear()
            self.assertNotIn(('pd', 100), p.series.edits)
            self.assertEqual(p.result.values['pd'], 91.25)
            self.assertEqual(p.result.origins['pd'], 'raster')

    def test_incomplete_inputs_can_be_saved_but_invalid_documents_are_rejected(self):
        self.panel.fields['area'].setText('5')
        self.panel.save_application()
        data = load_session(self.path, allow_manual=True)
        self.assertEqual(data['overrides'], {'area': '5'})
        for values in (dict(version=True), dict(overrides={'tc': '-2'}),
                       dict(sampled={'pd': 15}), dict(point_25830=[1]),
                       dict(pd_cedex={'100': 55.}), dict(pd_cedex={'5': -1.}, point_25830=[0, 0]),
                       dict(period='501'), dict(storm_controls={}),
                       dict(series_edits=[['pd', 5, 1], ['pd', 5, 2]])):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.path.write_text(json.dumps({**data, **values}), encoding='utf-8')
                load_session(self.path, allow_manual=True)

    def test_cancel_and_invalid_edits_preserve_existing_file(self):
        self.path.write_text('original', encoding='utf-8')
        self.dialog.return_value = ('', '')
        self.panel.save_application()
        self.warning.assert_not_called()
        self.panel.fields['area'].setText('-1')
        self.panel.save_application()
        self.warning.assert_called_once()
        self.assertEqual(self.path.read_text(encoding='utf-8'), 'original')
