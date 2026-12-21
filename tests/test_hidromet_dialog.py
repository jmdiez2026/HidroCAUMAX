"""Choose or replace a HidroMET file, showing six values without touching the parent."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QMessageBox

from caumax_consulta.hidromet_dialog import HidrometDialog
from caumax_consulta.hidromet_rainfall import quantiles, selected_pd


def example():
    return dict(schema='HidroMET-Pd', version=1, variable='annual_max_daily_precipitation',
                unit='mm', method='L-moments', station=dict(name='Estación de ensayo', id='TEST-01'),
                sample=dict(n=30, first_year=1991, last_year=2020, filled_years=[2001]),
                distributions=dict(gumbel=dict(location=54, scale=16),
                                   sqrt_et_max=dict(k=110, alpha=.72),
                                   log_pearson_iii=dict(mean=4.1, sigma=.34, skew=.67,
                                                        normal=False, log_base='e')),
                references=[dict(period=10, gumbel=90.00587723699913, sqrt_et_max=119.63881546240756,
                                 log_pearson_iii=94.89606512016225),
                            dict(period=100, gumbel=127.60238762842526, sqrt_et_max=195.1731022230354,
                                 log_pearson_iii=156.502866414393)])


class HidrometDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.package = example()
        self.dialog = HidrometDialog(self.package, 37, 'mean')
        self.addCleanup(self.dialog.deleteLater)
        self.addCleanup(self.dialog.close)
        self.dialog.show()
        self.app.processEvents()

    def test_intermediate_period_displays_all_quantiles_and_accepts_unrounded_choice(self):
        d = self.dialog
        self.assertIn('TEST-01', d.station.text())
        self.assertIn('1991–2020', d.sample.text())
        self.assertIn('30 máximos', d.sample.text())
        self.assertIn('2001', d.sample.toolTip())
        self.assertEqual(d.period_label.text(), 'T = 37 años')
        self.assertTrue(d.options['mean'].isChecked())
        expected = quantiles(self.package, 37)
        for key, value in expected.items():
            button = d.options[key]
            self.assertEqual(button.value.text(), f'{value:.2f} mm'.replace('.', ','))
            QTest.mouseClick(button, Qt.LeftButton, pos=button.value.geometry().center())
            self.assertTrue(button.isChecked())
            self.assertIn(button.text(), d.summary.text())
            self.assertIn(button.value.text(), d.summary.text())
        d.options['sqrt_et_max'].click()
        d.apply.click()
        self.assertEqual(d.result(), QDialog.Accepted)
        self.assertEqual(d.choice, 'sqrt_et_max')
        self.assertEqual(selected_pd(dict(choice=d.choice, package=d.package), 37), expected[d.choice])

    def test_choice_of_cedex_preserves_the_loaded_fits(self):
        self.dialog.options['cedex'].click()
        self.assertIn('CEDEX', self.dialog.summary.text())
        self.dialog.apply.click()
        self.assertEqual(self.dialog.choice, 'cedex')
        self.assertEqual(self.dialog.package, self.package)

    def test_replacement_is_previewed_only_until_apply(self):
        d = self.dialog
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'otra.hidromet'
            other = deepcopy(self.package)
            other['station'] = {'name': '<b>Otra</b>'}
            other['sample']['filled_years'] = []
            path.write_text(json.dumps(other), encoding='utf-8')
            with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
                d.open_file.click()
        self.assertEqual(d.station.textFormat(), Qt.PlainText)
        self.assertEqual(d.station.text(), other['station']['name'])
        self.assertFalse(d.sample.toolTip())
        d.options['min'].click()
        self.assertEqual(d.package, self.package)
        self.assertEqual(d.choice, 'mean')
        d.apply.click()
        self.assertEqual(d.package, other)
        self.assertEqual(d.choice, 'min')
        self.assertEqual(self.package, example())

    def test_invalid_file_and_cancel_keep_both_original_inputs(self):
        d = self.dialog
        previous = d.summary.text(), d.station.text()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'rota.hidromet'
            path.write_text('{}', encoding='utf-8')
            with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')), \
                    patch.object(QMessageBox, 'warning') as warning:
                d.open_file.click()
                warning.assert_called_once()
        self.assertEqual((d.summary.text(), d.station.text()), previous)
        d.options['max'].click()
        d.cancel.click()
        self.assertEqual(d.result(), QDialog.Rejected)
        self.assertEqual(d.package, self.package)
        self.assertEqual(d.choice, 'mean')
