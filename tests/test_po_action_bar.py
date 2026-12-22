"""Umbral Po actions for the active basin and compact QGIS windows."""
import unittest
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QDialog
from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
import test_burn_po as fixture


class PoActionBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        case = fixture.BurnPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.dialog = QDialog()
        self.addCleanup(self.dialog.deleteLater)
        self.widget = w = BasinHydrologyWidget(self.dialog)
        w.enable_internal_po()
        w.set_analysis(case.f.analysis)

    def test_selected_source_controls_crop_and_editor_independently(self):
        w = self.widget
        calls = []
        w.po_action_requested.connect(lambda source, op: calls.append((source, op)))
        for source, kind, key in (('adr100', 'po', 'p0_result'),
                                  ('miteco500', 'po500', 'po_miteco_result'),
                                  ('internal', 'po_internal', 'po_internal_result')):
            with self.subTest(source=source):
                w.set_po_source(source)
                w._fit_po_toolbar(535)
                row = w._po_action_rows[source]
                clip, buffer, metres, edit, ramp, export = [row.itemAt(i).widget() for i in range(6)]
                self.assertFalse(w._po_action_bars[source].isHidden())
                self.assertFalse(clip.isHidden())
                self.assertEqual([b.text() for b in (clip, buffer, edit, ramp, export)],
                                 ['Recortar', 'Buffer', 'Editar', 'Rampa', 'Exportar'])
                self.assertFalse(clip.icon().pixmap(16, 16).isNull())
                self.assertEqual(clip.icon().pixmap(16, 16).toImage(),
                                 w.soil_groups_clip_button.icon().pixmap(16, 16).toImage())
                self.assertFalse(clip.isEnabled())
                w._state[key] = dict(mean_mm=0., status='partial')
                w.set_po_clipping(True, kind)
                self.assertFalse(clip.isEnabled())
                w.set_po_clipping(False, kind)
                self.assertTrue(clip.isEnabled())
                self.assertFalse(edit.isEnabled())
                calls.clear()
                clip.click()
                self.assertEqual(calls, [(source, 'clip')])
                w.set_clip_export_available(True, kind)
                edit.click()
                self.assertEqual(calls[-1], (source, 'edit'))
                w._state[key] = None
        self.assertEqual(w.pd_edit_button.text(), 'Editar ráster')

    def test_narrow_bar_wraps_edit_ramp_export_without_losing_buttons(self):
        w = self.widget
        for source in ('adr100', 'miteco500', 'internal', 'siose'):
            w.set_po_source(source)
            bar = w._po_action_bars[source]
            row = w._po_action_rows[source]
            w._fit_po_toolbar(1000)
            controls = [row.itemAt(i).widget() for i in range(6)]
            for _ in range(2):
                w._fit_po_toolbar(328)
                second = w._po_edit_rows[source]
                self.assertEqual([second.itemAt(i).widget() for i in range(3)],controls[3:])
                self.assertLessEqual(bar.minimumSizeHint().width(),328)
                self.assertGreaterEqual(bar.height(),bar.minimumSizeHint().height())
                w._fit_po_toolbar(1000)
                self.assertEqual([row.itemAt(i).widget() for i in range(6)],controls)
                self.assertNotIn(source,w._po_edit_rows)

    def test_compact_row_keeps_crop_at_left_and_moves_only_map_controls(self):
        w = self.widget
        for source in ('internal', 'adr100', 'miteco500', 'internal'):
            w.set_po_source(source)
            bar = w._po_action_bars[source]
            row = w._po_action_rows[source]
            for width in (1000, 535, 1000):
                w._fit_po_toolbar(width)
                self.assertEqual(row.itemAt(0).widget().text(), 'Recortar')
                self.assertEqual(row.itemAt(5).widget().text(), 'Exportar')
                self.assertEqual(row.indexOf(w.po_comparison_row), -1 if width == 535 else 6)
                self.assertIs(w.po_comparison_row.parentWidget(), bar)
                self.assertLessEqual(bar.minimumSizeHint().width(), width)
        w.set_po_source('none')
        self.assertTrue(w.po_comparison_row.isHidden())
