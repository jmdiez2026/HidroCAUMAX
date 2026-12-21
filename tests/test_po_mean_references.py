"""The four P₀ references must be display-only and local to the current basin."""
from types import SimpleNamespace
import unittest

from osgeo import ogr, osr
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QFont, QTextDocument

from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
from caumax_consulta.po_soil_widget import NEW_SOIL_CHOICE


def basin(origin=345820, grid=25):
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(25830)
    poly = ogr.CreateGeometryFromWkt(f'POLYGON (({origin} 0,{origin+100} 0,{origin+100} 100,'
                                     f'{origin} 100,{origin} 0))')
    return SimpleNamespace(geometry_wkb=bytes(poly.ExportToWkb()), crs_wkt=crs.ExportToWkt(),
                           area_m2=10000., cell_width=grid, cell_height=grid)


def record(mean):
    return dict(mean_mm=mean, status='ok', source_path='synthetic.tif', notes=[],
                basin_area_m2=10000., covered_area_m2=10000., valid_area_m2=10000.,
                coverage_fraction=1., valid_fraction=1., pixel_count=16)


class PoMeanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.w = w = BasinHydrologyWidget()
        self.addCleanup(w.deleteLater)
        w.enable_internal_po()
        w.set_analysis(basin())

    def assert_mean(self, label, expected):
        self.assertEqual(label.textFormat(), Qt.RichText)
        doc = QTextDocument()
        doc.setHtml(label.text())
        cursor = doc.find(expected)
        self.assertFalse(cursor.isNull(), label.text())
        self.assertEqual(cursor.charFormat().foreground().color().name(), '#c00000')
        self.assertGreaterEqual(cursor.charFormat().fontWeight(), QFont.Bold)
        self.assertLess(doc.find('medio').charFormat().fontWeight(), QFont.Bold)

    def test_reference_does_not_restore_retired_results(self):
        w = self.w
        w.po_source_checks['adr100'].click()
        w.set_result('p0', record(34.018))
        self.assert_mean(w.p0_label, '34,02 mm')
        w.po_source_checks['miteco500'].click()
        w.set_result('po500', record(0.))
        w.po_source_checks['internal'].click()
        w.set_internal_po_result(record(26.77), dict(soil_method='igme'))
        w.po_source_checks['siose'].click()
        w._apply(dict(w.snapshot(), po_siose_result=record(23.432),
                      po_siose_info=dict(soil_method='igme', resolution=[25,25])))
        self.assert_mean(w.po_siose_label, '23,43 mm')
        w.po_source_checks['adr100'].click()
        w.set_result('p0', record(35.11))
        w._refresh()
        self.assert_mean(w.p0_label, '35,11 mm')
        self.assert_mean(w.po_miteco_label, '0,00 mm')
        self.assert_mean(w.po_internal_label, '26,77 mm')
        self.assert_mean(w.po_siose_label, '23,43 mm')
        self.assertIn('Referencia', w.po_siose_statistics_label.text())
        self.assertEqual(w.snapshot()['p0_result']['mean_mm'], 35.11)
        for key in ('po_miteco_result', 'po_siose_result', 'po_internal_result'):
            self.assertIsNone(w.snapshot().get(key))
        self.assertEqual([k for k, check in w.po_source_checks.items() if check.isChecked()], ['adr100'])
        w.po_source_checks['adr100'].click()
        self.assertEqual(w.selected_po_source(), 'none')
        self.assert_mean(w.p0_label, '35,11 mm')
        self.assertNotIn('34,02', w.p0_label.text())

    def test_automatic_mdt_change_and_new_basin(self):
        w = self.w
        w.set_analysis(basin(grid=500))
        w.set_po_source('miteco500', user=True)
        w.set_result('po500', record(17.))
        w.po_source_checks['internal'].click()
        references = w.po_references()
        w.set_analysis(None, pending_po_source='internal')
        w.restore_po_references(references)
        w.set_analysis(basin(grid=25))
        self.assert_mean(w.po_miteco_label, '17,00 mm')
        self.assertIn('500x500', w.po_miteco_statistics_label.text())
        w.set_analysis(basin(origin=346000))
        self.assertFalse(w.po_references())
        self.assertNotIn('17,00', w.po_miteco_label.text())
        self.assertNotIn('Referencia', w.po_miteco_statistics_label.text())

    def test_partial_coverage_and_no_value(self):
        w = self.w
        w.po_source_checks['adr100'].click()
        w.set_result('p0', dict(record(12.), valid_area_m2=8500., valid_fraction=.85, status='partial'))
        w.po_source_checks['miteco500'].click()
        self.assertIn('85', w.p0_statistics_label.text())
        w.set_result('po500', dict(record(None), valid_area_m2=0., valid_fraction=0., status='unavailable'))
        self.assertNotIn('span', w.po_miteco_label.text())
        w.po_source_checks['adr100'].click()
        self.assertNotIn('miteco500', w.po_references())
        w.set_analysis(None)
        self.assertEqual(w.po_references(), {})

    def test_apply_default_changes_only_for_a_new_study(self):
        w = self.w
        w.set_po_source('siose')
        panel = w.po_soil_widget
        panel.apply.setCurrentIndex(panel.apply.findData('hysogs'))
        saved = w.snapshot()
        self.assertEqual(saved['po_soil']['active'], 'hysogs')
        w.set_analysis(None, pending_po_source='siose')
        w.set_analysis(basin(grid=100))
        self.assertEqual(w.po_soil_choice(), saved['po_soil'])
        w.set_analysis(basin(origin=346000))
        w.set_po_source('internal')
        self.assertEqual(panel.apply.currentText(), 'IGME-Permeabilidad')
        self.assertTrue(all(c.isChecked() for c in panel.checks.values()))
        w.set_analysis(basin(), state=saved)
        self.assertEqual(panel.apply.currentText(), 'HYSOGs')
        self.assertEqual(w.po_soil_choice(), saved['po_soil'])

    def test_missing_choice_preserves_legacy_results_only(self):
        w = self.w
        w.set_po_source('internal')
        state = w.snapshot()
        del state['po_soil']
        w.restore(state)
        self.assertEqual(w.po_soil_widget.apply.currentText(), 'IGME-Permeabilidad')
        self.assertTrue(all(c.isChecked() for c in w.po_soil_widget.checks.values()))
        w.restore(dict(state, po_internal_result=record(24.5)))
        self.assertEqual(w.po_soil_choice(), dict(active='hysogs', checked=['hysogs']))
        self.assertEqual(w.snapshot()['po_internal_result']['mean_mm'], 24.5)

    def test_soil_values_and_aggregate(self):
        panel = self.w.po_soil_widget
        info = dict(soil_method='igme', soil_comparison={'hysogs': dict(mean_mm=23.44, valid_fraction=.8)})
        panel.sync(dict(NEW_SOIL_CHOICE, aggregate='mean'), info, record(34.02))
        self.assert_mean(panel.values['igme'], '34,02 mm')
        self.assert_mean(panel.values['hysogs'], '23,44 mm')
        self.assertIn('</span> · cobertura 80,0 %', panel.values['hysogs'].text())
        self.assert_mean(panel.applied_value, '28,73 mm')
        panel.sync(NEW_SOIL_CHOICE, {}, None, 'En espera')
        for label in panel.values.values():
            self.assertNotIn('span', label.text())
            self.assertFalse(label.styleSheet())
