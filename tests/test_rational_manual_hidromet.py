"""Portable HidroMET fits and independent CEDEX references in IC-5.2 manual mode."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QMessageBox
from qgis.core import QgsApplication

from caumax_consulta.hidromet_rainfall import load_package, quantiles
from caumax_consulta.rational_frequency import PERIODS
from caumax_consulta.rational_manual_dialog import ManualRationalPanel
from caumax_consulta.rational_manual_discharge import manual_comparison, manual_frequency
from caumax_consulta.rational_manual_series import manual_rainfall_curve
from caumax_consulta.rational_manual_session import manual_document, validate_manual_session
from caumax_consulta.rational_precipitation_link import HIDROMET_ESP_URL
from caumax_consulta.session_store import load_session


class ManualHidrometTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()
        cls.package = load_package(Path(__file__).parent / 'fixtures' / 'hidromet.hidromet')

    def setUp(self):
        self.owner = QDialog()
        self.panel = ManualRationalPanel(self.owner, None)
        self.warning = self.enterContext(patch.object(QMessageBox, 'warning'))

    def tearDown(self):
        self.panel.dispose()
        sip.delete(self.owner)
        self.app.processEvents()

    def choose(self, choice):
        panel = self.panel
        period, previous = panel.result.period, panel.series.hidromet_state
        state = (dict(package=deepcopy(self.package), choice=choice, period=period, manual=None)
                 if choice is not None else None)
        with patch('caumax_consulta.hidromet_controller.choose_hidromet', return_value=state) as chooser:
            panel.hidromet_button.click()
            chooser.assert_called_once_with(panel, period, previous)
        self.warning.assert_not_called()

    def test_button_opens_the_real_chooser_and_preserves_a_pending_edit_on_cancel(self):
        p = self.panel
        path = Path(__file__).parent / 'fixtures' / 'hidromet.hidromet'

        def apply_sqrt():
            dialog = self.app.activeModalWidget()
            dialog.options['sqrt_et_max'].click()
            dialog.apply.click()

        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')) as open_file:
            QTimer.singleShot(0, apply_sqrt)
            p.hidromet_button.click()
            self.assertEqual(p.result.values['pd'], quantiles(self.package, 100)['sqrt_et_max'])
            p.fields['pd'].setText('87')
            QTimer.singleShot(0, lambda: self.app.activeModalWidget().cancel.click())
            p.hidromet_button.click()
            self.assertEqual(p.result.values['pd'], 87.)
            open_file.assert_called_once()

    def test_import_anchor_and_fractional_t_reset_override_cancel_and_return_to_cedex(self):
        p = self.panel
        self.assertIn(HIDROMET_ESP_URL, p.labels['pd'].text())
        p.sampled['pd'] = 85.
        p.fields['pd'].setText('115')
        self.choose('mean')
        self.assertIn('[HidroMET]', p.labels['pd'].text())
        self.assertIn(HIDROMET_ESP_URL, p.labels['pd'].text())
        self.assertEqual(p.result.origins['pd'], 'hidromet')
        self.assertEqual(p.result.values['pd'], quantiles(self.package, 100)['mean'])
        self.assertEqual(p.series.cedex(), {100: 85.})
        self.assertFalse(p.series.edits)
        p.fields['pd'].setText('100,25')
        self.choose(None)
        self.assertEqual(p.result.values['pd'], 100.25)
        p.period_combo.setCurrentText('37,5')
        self.assertEqual(p.result.values['pd'], quantiles(self.package, 37.5)['mean'])
        p.period_combo.setCurrentText('100')
        self.assertEqual(p.result.values['pd'], 100.25)
        p.fields['pd'].clear()
        self.assertEqual(p.result.values['pd'], quantiles(self.package, 100)['mean'])
        self.choose('cedex')
        self.assertIn('[CEDEX]', p.labels['pd'].text())
        self.assertEqual(p.result.values['pd'], 85.)
        self.assertEqual(p.result.origins['pd'], 'raster')

    def test_table_and_flow_comparison_keep_both_sources_and_explicit_edits(self):
        p = self.panel
        for key, text in dict(area='3', tc='0,5', torrentiality='10', p0='8', beta='1', ft='1').items():
            p.fields[key].setText(text)
        p.series.sampled_pd.update({t: 80. + t / 10 for t in PERIODS})
        p.series.set_rainfall(10, 112.)
        self.choose('gumbel')
        ctx = p.series.context(p.result)
        curve = manual_rainfall_curve(p.result, ctx)
        self.assertEqual(set(ctx.rainfall), set(PERIODS))
        self.assertEqual(ctx.cedex, p.series.sampled_pd)
        self.assertEqual(ctx.rainfall[10], 112.)
        self.assertEqual(ctx.rainfall[25], quantiles(self.package, 25)['gumbel'])
        self.assertTrue(all(point.origin == 'manual' for point in curve.points))
        reference, external = manual_comparison(p.result, ctx, manual_frequency(p.result, ctx))
        self.assertEqual(len(reference), len(PERIODS))
        self.assertEqual(len(external), len(PERIODS))
        self.assertNotEqual(reference, external)
        p._apply_table_rainfall(100.)
        self.assertEqual(p.result.values['pd'], 100.)
        p._apply_table_rainfall(None)
        self.assertEqual(p.result.values['pd'], quantiles(self.package, 100)['gumbel'])

    def test_roundtrip_offline_uses_same_fit_after_clearing_override_and_legacy_load(self):
        p = self.panel
        legacy = manual_document(p)
        self.choose('log_pearson_iii')
        p.period_combo.setCurrentText('73,25')
        p.fields['pd'].setText('101,15')
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / 'Estación.hidrocuenca'
        self.enterContext(patch('caumax_consulta.portable_project.results_directory', return_value=folder))
        self.enterContext(patch('caumax_consulta.consultation_paths.application_directory', return_value=folder))
        self.enterContext(patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')))
        self.assertEqual(p.save_application(), path)
        self.warning.assert_not_called()
        saved = load_session(path, allow_manual=True)
        self.assertEqual(saved['hidromet']['period'], 73.25)
        self.assertEqual(saved['hidromet']['package'], self.package)
        self.assertNotIn('pd', saved['sampled'])
        self.choose('cedex')
        p.restore_application(saved)
        self.assertEqual(p.result.values['pd'], 101.15)
        p.fields['pd'].clear()
        self.assertEqual(p.result.values['pd'], quantiles(self.package, 73.25)['log_pearson_iii'])
        p.restore_application(legacy)
        self.assertIn('[CEDEX]', p.labels['pd'].text())
        self.assertIsNone(p.series.hidromet_state)
        self.assertIsNone(p.result.values['pd'])

    def test_rejects_modified_controls_and_invalid_period_before_opening_chooser(self):
        p = self.panel
        self.choose('max')
        state = manual_document(p)
        state['hidromet']['package']['references'][0]['gumbel'] = 0.
        with self.assertRaises(ValueError):
            validate_manual_session(state)
        p.period_combo.setCurrentText('501')
        with patch('caumax_consulta.hidromet_controller.choose_hidromet') as chooser:
            p.hidromet_button.click()
            chooser.assert_not_called()
        self.warning.assert_called_once()
