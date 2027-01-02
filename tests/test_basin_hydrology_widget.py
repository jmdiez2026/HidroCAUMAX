"""Actual offscreen Qt checks for portable basin precipitation results.

These tests exercise the widget and its PNG renderer without opening a raster.
The raster aggregation engine has its own fixtures; a saved result must remain
usable after all original source paths have disappeared.
"""

import copy
import json
import math
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from osgeo import gdal
from qgis.PyQt.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QFont, QIcon, QImage, QPalette, QTextCursor, QTextDocument
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import (QApplication, QFileDialog, QInputDialog, QLabel, QMessageBox,
                               QStyle, QStyleOptionComboBox)
from qgis.core import QgsApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from caumax_consulta import basin_hydrology_widget as hydrology
from caumax_consulta.hidromet_dialog import HidrometDialog
from caumax_consulta.hidromet_rainfall import load_package, quantiles
from caumax_consulta.rational_precipitation_link import LOGO_PATH


PERIODS = (2, 5, 10, 25, 100, 500)
METHOD = "piecewise_linear_p_log_t"
MEANS = (0, 10, 20, 30, 40, 50)
FINGERPRINT_A = "a" * 64
FINGERPRINT_B = "b" * 64


def result(mean=12.5, *, coverage=1.0, valid=1.0, area=1000.0,
           path="/sources/no-longer-present.tif", notes=None):
    if mean is None:
        valid = 0.0
    return {
        "source_path": path,
        "mean_mm": mean,
        "basin_area_m2": area,
        "covered_area_m2": coverage * area,
        "valid_area_m2": valid * area,
        "coverage_fraction": coverage,
        "valid_fraction": valid,
        "pixel_count": 4,
        "status": ("unavailable" if mean is None else
                   "partial" if coverage < 1 or valid < 1 else "ok"),
        "notes": list(notes or []),
    }


def saved_state(means=MEANS, **changes):
    state = {
        "version": 1,
        "basin_fingerprint": FINGERPRINT_A,
        "basin_area_m2": 1000.0,
        "p0_result": result(12.5),
        "po_miteco_result": None,
        "po_source": "miteco500",
        "rainfall_results": {
            str(period): result(mean, path=f"/sources/P{period}.tif")
            for period, mean in zip(PERIODS, means)
        },
        "input_period": 5.0,
        "input_precipitation": 20.0,
        "extrapolate": False,
        "method": METHOD,
    }
    state.update(changes)
    return state


def text_number(value):
    return f"{value:.2f}".rstrip('0').rstrip('.').replace(".", ",")


class BasinHydrologyWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.identity = patch.object(
            hydrology, "_fingerprint", side_effect=lambda analysis: analysis.fingerprint
        )
        self.identity.start()
        self.addCleanup(self.identity.stop)
        self.enterContext(patch('caumax_consulta.basin_hydrology.basin_fingerprint',
                                side_effect=lambda analysis: analysis.fingerprint))
        self.analysis = SimpleNamespace(
            fingerprint=FINGERPRINT_A, basin=SimpleNamespace(area_m2=1000.0)
        )
        self.widget = hydrology.BasinHydrologyWidget()
        self.widget.set_analysis(self.analysis)

    def tearDown(self):
        self.widget.close()
        self.widget.deleteLater()
        self.app.processEvents()

    def assert_regular_query_text(self, label, highlighted=()):
        self.assertFalse(label.font().bold())
        for html in (label.text(), label.toolTip()):
            document = QTextDocument()
            document.setDefaultFont(label.font())
            document.setHtml(html)
            self.assertTrue(document.toPlainText())
            cursor = QTextCursor(document)
            while cursor.movePosition(QTextCursor.NextCharacter):
                self.assertEqual(cursor.charFormat().font().weight(), QFont.Normal, document.toPlainText())
            for value in highlighted:
                match = document.find(value)
                self.assertFalse(match.isNull(), document.toPlainText())
                self.assertEqual(match.charFormat().foreground().color(), QColor('#c00000'))

    def test_po_choices_are_exclusive_but_can_be_deselected_and_recalculated(self):
        widget=self.widget
        self.assertEqual(widget.selected_po_source(),'none')
        self.assertFalse(any(c.isChecked() for c in widget.po_source_checks.values()))
        changes=QSignalSpy(widget.po_source_changed)
        retired=QSignalSpy(widget.po_source_retired)
        adr=result(23.5)
        miteco=result(18.22)
        widget.set_result('po_sources',{'p0':adr,'po_miteco':miteco})
        self.assertNotIn('23,50 mm',widget.p0_label.text())
        self.assertNotIn('18,22 mm',widget.po_miteco_label.text())
        widget.po_source_checks['adr100'].click()
        self.assertIsNone(widget.snapshot()['p0_result'])
        self.assertEqual(widget.selected_po_source(),'adr100')
        widget.set_result('p0',adr)
        self.assertIn('23,50 mm',widget.p0_label.text())
        self.assertNotIn('18,22 mm',widget.po_miteco_label.text())
        self.assertNotIn('<b>',widget.p0_label.text())
        widget.po_source_checks['adr100'].click()
        self.assertEqual(widget.selected_po_source(),'none')
        self.assertIsNone(widget.snapshot()['p0_result'])
        self.assertEqual(list(changes),[['adr100'],['none']])
        self.assertEqual(retired[-1][0],'adr100')
        self.assertEqual(retired[-1][1]['record'],adr)
        widget.po_source_checks['miteco500'].click()
        self.assertIsNone(widget.snapshot()['po_miteco_result'])
        widget.set_result('po500',miteco)
        saved=widget.snapshot()
        widget.set_po_source('none')
        widget.restore(saved)
        self.assertEqual(widget.snapshot(),saved)
        self.assertTrue(widget.po_source_checks['miteco500'].isChecked())
        before=widget.snapshot()
        with self.assertRaises(ValueError):
            widget.set_result('po_sources',{'p0':result(30),'po_miteco':result(-1)})
        self.assertEqual(widget.snapshot(),before)
        with self.assertRaises(ValueError):
            widget.restore(saved | {'po_source':'unknown'})

    def test_new_native_500_mdt_defaults_only_to_miteco(self):
        widget=self.widget
        self.analysis.cell_width=self.analysis.cell_height=500.
        self.analysis.fingerprint=FINGERPRINT_B
        widget.enable_internal_po()
        with patch('caumax_consulta.basin_hydrology.basin_fingerprint',return_value=FINGERPRINT_B):
            widget.set_analysis(self.analysis)
        self.assertEqual(widget.selected_po_source(),'miteco500')
        self.assertEqual([s for s,c in widget.po_source_checks.items() if c.isChecked()],['miteco500'])
        self.assertTrue(all(widget.snapshot().get(key) is None for key in
            ('p0_result','po_miteco_result','po_internal_result','po_siose_result')))
        widget.po_source_checks['miteco500'].click()
        self.assertEqual(widget.selected_po_source(),'none')

    def _enable_internal(self):
        widget = self.widget
        self.analysis.cell_width = self.analysis.cell_height = 5.
        widget.enable_internal_po()
        stats = result(17.25)
        stats['statistics'] = dict(median_mm=18, min_mm=8, max_mm=21, stddev_mm=4)
        data = dict(code='21100', description='Tierras de labor en secano (cereales)',
                    slope='≥ 3 %', tillage='R', po=12., area_km2=0.07, percent=25.)
        rows = [dict(data, group='C'), dict(data, group='B'),
                dict(data, group='C', slope='< 3 %', tillage='R/N', percent=50.)]
        info = dict(rows=rows, codes=['211'], notes=['CLC2000 · secano'], overrides={}, basis='a'*64)
        widget.set_internal_po_result(stats, info)
        widget.set_po_source('internal')
        return widget

    def test_internal_po_selection_statistics_and_independent_actions(self):
        self.assertTrue(self.widget.po_source_checks['internal'].isHidden())
        self.assertNotIn('po_internal_result', self.widget.snapshot())
        widget = self._enable_internal()
        self.assertEqual(widget.selected_po_source(), 'internal')
        self.assertEqual(widget.po_source_checks['internal'].text(), 'HidroCAUMAX CLC 25x25m · MDT 5x5')
        self.assertIn('17,25 mm', widget.po_internal_label.text())
        self.assertIn('Máx: 21,00 mm', widget.po_internal_statistics_label.text())
        self.assertIn('Desv.: 4,00 mm', widget.po_internal_statistics_label.text())
        before = widget.snapshot()
        widget.set_po_source('miteco500')
        widget.set_result('po_internal', result(25))
        self.assertNotIn('25,00 mm', widget.po_internal_label.text())
        self.assertEqual(widget.snapshot()['po_internal_info'], before['po_internal_info'])
        widget.restore(before)
        self.assertEqual(widget.selected_po_source(), 'internal')
        self.assertEqual(widget.snapshot(), before)
        requests = QSignalSpy(widget.po_action_requested)
        widget.po_internal_clip_button.click()
        self.assertFalse(widget.po_internal_export_button.isEnabled())
        widget.set_clip_export_available(True, 'po_internal')
        self.assertFalse(widget.po_miteco_export_button.isEnabled())
        widget.po_internal_export_button.click()
        widget.po_internal_edit_button.click()
        self.assertTrue(widget.po_internal_ramp_button.isEnabled())
        self.assertEqual(list(requests), [['internal', op] for op in ('clip', 'export', 'edit')])
        widget.set_po_clipping(True, kind='po_internal')
        self.assertFalse(widget.po_internal_clip_button.isEnabled())
        widget.set_po_clipping(False, kind='po_internal')
        widget.set_internal_po_result(None, None)
        widget.set_internal_po_status('Se necesita cobertura CLC2000 en la cuenca.')
        self.assertTrue(widget.po_internal_interpretation.parentWidget().isHidden())
        self.assertFalse(widget.po_internal_clip_button.isEnabled())
        self.assertIn('CLC2000', widget.po_internal_status_label.text())

    def test_po_actions_keep_compact_single_row_for_all_sources(self):
        widget = self._enable_internal()
        widget.set_internal_po_buffer_metres(600)
        widget.show()
        for source, kind, prefix in (('internal', 'po_internal', 'po_internal'),
                                     ('adr100', 'po', 'po'), ('miteco500', 'po500', 'po_miteco')):
            widget.set_po_source(source)
            widget.set_clip_export_available(True, kind)
            widget.set_clip_buffer_available(kind, True, visible=True, metres=500)
            bar=widget._po_action_bars[source]
            clip=getattr(widget,prefix+'_clip_button')
            check=getattr(widget,prefix+'_buffer_check')
            distance=getattr(widget,prefix+'_buffer_metres')
            actions=[getattr(widget,prefix+'_'+k+'_button') for k in ('edit','ramp','export')]
            self.assertFalse(clip.isHidden())
            self.assertEqual(clip.text(), 'Recortar')
            self.assertEqual(check.text(),'Buffer')
            self.assertEqual(distance.text(),'600 m' if source=='internal' else '500 m')
            self.assertEqual(distance.isReadOnly(),source!='internal')
            self.assertEqual([b.text() for b in actions],['Editar','Rampa','Exportar'])
            self.assertIsNotNone(actions[1].menu())
            for width in (800, 620, 800):
                widget.resize(width,1200)
                widget.fit_width(width)
                self.app.processEvents();self.app.processEvents()
                self.assertTrue(bar.isVisible())
                controls=[clip,check,distance,*actions]
                for control in controls:
                    self.assertTrue(control.isVisible())
                    self.assertTrue(bar.rect().contains(control.geometry()),
                        (source,width,control.text(),bar.rect(),control.geometry()))
                    self.assertLessEqual(abs(control.geometry().center().y()-check.geometry().center().y()),2)
                self.assertTrue(all(a.geometry().right()<b.x() for a,b in zip(controls,controls[1:])))
            if source!='internal':
                widget.set_clip_buffer_available(kind,False)
                self.assertEqual(distance.text(),'—')

    def test_internal_buffer_changes_only_when_user_confirms_visible_distance(self):
        widget = self._enable_internal()
        distance = widget.po_internal_buffer_metres
        self.assertEqual(distance.value(), 500)
        self.assertFalse(distance.isEnabled())
        requests = QSignalSpy(widget.internal_po_buffer_metres_changed)
        check_changes = QSignalSpy(widget.po_source_buffer_changed)
        widget.set_clip_export_available(True, 'po_internal')
        widget.set_clip_buffer_available('po_internal', True, visible=False)
        widget.po_internal_buffer_check.click()
        self.assertEqual(list(check_changes), [['internal', True]])
        self.assertTrue(distance.isEnabled())
        widget.set_internal_po_buffer_metres(700)
        distance.editingFinished.emit()
        self.assertEqual(list(requests), [])
        distance.setValue(320)
        self.assertEqual(list(requests), [])
        distance.editingFinished.emit()
        distance.editingFinished.emit()
        self.assertEqual(list(requests), [[320]])
        widget.set_clip_buffer_available('po_internal', True, visible=False)
        self.assertFalse(distance.isEnabled())
        self.analysis.cell_width = self.analysis.cell_height = 500.
        widget.set_analysis(self.analysis)
        self.assertEqual(distance.value(), 1000)
        self.assertIn('MDT 500x500', widget.po_source_checks['internal'].text())
        self.assertEqual(list(requests), [[320]])

    def test_internal_table_grouping_selection_controls_and_layout(self):
        widget = self._enable_internal()
        widget.set_soil_groups_summary([('B', 0.07, 25), ('C', 0.21, 75)])
        widget.clc2000_widget.set_rows([('211', 'Secano', 0.28, 100.)])
        widget.rainfall_group.hide()
        widget.igme_hydrogeology_widget.hide()
        widget.show()
        table = widget.po_internal_table
        for width in (740, 610, 920, 580):
            widget.fit_width(width)
            widget.resize(width, 1)
            for _ in range(6):
                self.app.processEvents()
            self.assertTrue(table.isVisible())
            self.assertLessEqual(table.horizontalHeader().length(), table.viewport().width())
            self.assertLess(table.geometry().bottom(), widget._internal_panel.notes.geometry().top())
            self.assertLess(widget.p0_group.geometry().bottom(), widget.clc2000_widget.y())
            self.assertLess(widget.clc2000_widget.geometry().bottom(), widget.soil_groups_box.y())
            details = widget._internal_panel.details_button
            rules = widget.po_internal_rules_button
            self.assertEqual(rules.text(), 'Ajustar uso')
            self.assertTrue(details.isHidden())
            self.assertTrue(rules.isVisible())
            self.assertTrue(rules.parentWidget().rect().contains(rules.geometry()))
            first, second = [widget.po_source_checks[key] for key in ('miteco500', 'internal')]
            self.assertEqual(first.x(), second.x())
            self.assertLess(first.y(), second.y())
            self.assertTrue(widget._po_action_bars['internal'].isVisible())
            self.assertFalse(widget._po_action_bars['adr100'].isVisible())
            self.assertFalse(widget._po_action_bars['miteco500'].isVisible())
        self.assertFalse(widget.soil_groups_table.isVisible())
        self.assertFalse(widget.clc2000_widget.table.isVisible())
        self.assertTrue(widget.clc2000_widget.clip_button.isVisible())
        self.assertTrue(widget.soil_groups_clip_button.isVisible())
        self.assertTrue(widget.po_internal_interpretation.isVisible())
        self.assertTrue(widget.po_internal_rules_button.isEnabled())
        self.assertEqual(table.columnSpan(0, 1), 2)
        self.assertEqual(table.rowSpan(3, 0), 2)
        self.assertEqual(table.item(2, 0).text(), 'B')
        self.assertEqual(table.item(3, 0).text(), 'C')
        self.assertEqual(table.item(3, 1).text(), '21100')
        self.assertEqual(table.item(3, 3).text(), '≥ 3 %')
        self.assertEqual(table.item(3, 4).text(), 'R')
        self.assertEqual(table.item(3, 6).text(), '0,07')
        requests = QSignalSpy(table.highlight_requested)
        table.cellClicked.emit(3, 0)
        table.cellClicked.emit(3, 2)
        table.cellClicked.emit(3, 4)
        self.assertEqual(requests[0][0], ('C',))
        self.assertEqual(requests[1][0], ('C', '21100', 'Tierras de labor en secano (cereales)'))
        self.assertEqual(requests[2][0], (*requests[1][0], '≥ 3 %', 'R'))

    def test_internal_rules_dialog_changes_only_explicit_overrides(self):
        from caumax_consulta.internal_po_rules import options_for

        widget = self._enable_internal()
        changed = QSignalSpy(widget.internal_po_overrides_changed)

        def choose_second(dialog):
            combo = dialog.findChild(hydrology.QComboBox)
            self.assertEqual(combo.count(), len(options_for('211')))
            combo.setCurrentIndex(1)
            return dialog.Accepted

        with patch.object(hydrology.QDialog, 'exec_', choose_second):
            widget.po_internal_rules_button.click()
        self.assertEqual(list(changed), [[{'211': options_for('211')[1].key}]])
        with patch.object(hydrology.QDialog, 'exec_', return_value=hydrology.QDialog.Rejected):
            widget.po_internal_rules_button.click()
        self.assertEqual(len(changed), 1)

    def test_legacy_po_is_attributed_by_source_without_changing_saved_mean(self):
        paths = (
            ('C:/QGIS/profiles/default/python/plugins/caumax/data/p0.tif', 'miteco500'),
            ('/data/Po_Spain_CLC2000_500x500_30N_MITECO.tif', 'miteco500'),
            ('/data/Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif', 'adr100'),
            ('/unknown/p0.tif', None),
        )
        for path, source in paths:
            with self.subTest(path=path):
                old = saved_state(p0_result=result(18.22, path=path))
                old.pop('po_source')
                old.pop('po_miteco_result')
                before = copy.deepcopy(old)
                self.widget.restore(old)
                saved = self.widget.snapshot()
                self.assertEqual(old, before)
                self.assertEqual(saved['po_source'], source or 'miteco500')
                key = 'po_miteco_result' if source == 'miteco500' else 'p0_result'
                self.assertEqual(saved[key]['mean_mm'], 18.22)
                self.assertEqual(self.widget.po_source_checks['adr100'].isEnabled(), source is not None)
                if source is None:
                    self.assertIn('fuente sin identificar', self.widget.po_source_checks['adr100'].text())
                    self.widget.set_po_source('adr100')
                    self.assertEqual(self.widget.selected_po_source(), 'miteco500')
                    self.widget.restore(saved)
                    self.assertFalse(self.widget.po_source_checks['adr100'].isEnabled())
                else:
                    self.assertNotIn(hydrology._UNKNOWN_LEGACY_PO, saved[key]['notes'])

    def test_po_actions_keep_source_and_export_buffer_scale_states_separate(self):
        widget = self.widget
        widget.set_result('po_sources', {'p0': result(23.5), 'po_miteco': result(18.22)})
        actions = QSignalSpy(widget.po_action_requested)
        ramps = QSignalSpy(widget.po_source_ramp_requested)
        buffers = QSignalSpy(widget.po_source_buffer_changed)
        scales = QSignalSpy(widget.po_source_scale_requested)
        for source, prefix, kind in (('adr100', 'po', 'po'), ('miteco500', 'po_miteco', 'po500')):
            with self.subTest(source=source):
                clip = getattr(widget, prefix + '_clip_button')
                export = getattr(widget, prefix + '_export_button')
                edit = getattr(widget, prefix + '_edit_button')
                ramp = getattr(widget, prefix + '_ramp_button')
                check = getattr(widget, prefix + '_buffer_check')
                self.assertFalse(export.isEnabled())
                clip.click()
                self.assertEqual(list(actions)[-1], [source, 'clip'])
                widget.set_clip_export_available(True, kind=kind)
                widget.set_clip_buffer_available(kind, True, visible=False)
                export.click()
                edit.click()
                self.assertEqual(list(actions)[-2:], [[source, 'export'], [source, 'edit']])
                ramp.menu().actions()[0].trigger()
                self.assertEqual(list(ramps)[-1][0], source)
                next(action for action in ramp.menu().actions() if action.text() == 'Escala fija…').trigger()
                self.assertEqual(list(scales)[-1], [source])
                check.click()
                self.assertEqual(list(buffers)[-1], [source, True])
                self.assertTrue(widget.buffer_visible(kind))
                widget.set_po_clipping(True, kind=kind)
                self.assertFalse(clip.isEnabled())
                self.assertFalse(export.isEnabled())
                widget.set_po_clipping(False, kind=kind)
                self.assertTrue(export.isEnabled())
        widget.set_clip_export_available(False)
        self.assertFalse(widget.po_export_button.isEnabled())
        self.assertTrue(widget.po_miteco_export_button.isEnabled())

    def test_two_po_sources_share_a_responsive_selected_action_bar(self):
        widget = self.widget
        for suffix in ('clip_button', 'export_button', 'edit_button', 'ramp_button'):
            first = getattr(widget, 'po_' + suffix)
            second = getattr(widget, 'po_miteco_' + suffix)
            self.assertEqual(first.text(), second.text())
            self.assertEqual(first.iconSize(), second.iconSize())
        widget.set_po_source('miteco500')
        widget.resize(800, 1200)
        widget.show()
        for width in (800, 400, 800):
            widget.resize(width, 1200)
            widget.fit_width(width)
            self.app.processEvents()
            first, second = (widget.po_source_checks[source] for source in ('adr100', 'miteco500'))
            layout = widget._po_source_layout
            a = layout.getItemPosition(layout.indexOf(first))
            b = layout.getItemPosition(layout.indexOf(second))
            if width == 800:
                self.assertTrue(widget._po_sources_side_by_side)
                self.assertEqual(a[:2], (0, 1))
                self.assertEqual(b[:2], (0, 0))
            else:
                self.assertEqual(a[1], int(widget._po_sources_side_by_side))
            for label in (widget.p0_label, widget.po_miteco_label):
                self.assertGreater(label.height(), 0)
                self.assertNotIn('β no aplicado', label.text())
            self.assertTrue(widget._po_action_bars['miteco500'].isVisible())
            self.assertFalse(widget._po_action_bars['adr100'].isVisible())
        widget.set_po_source('adr100')
        self.assertTrue(widget._po_action_bars['adr100'].isVisible())
        self.assertFalse(widget._po_action_bars['miteco500'].isVisible())
        self.assertIs(widget.p0_group.layout().itemAt(widget.p0_group.layout().count()-1).layout(),
                      widget._soil_groups_layout)

    def test_hysogs_controls_stay_in_p0_and_keep_export_eligibility_separate(self):
        widget = self.widget
        p0_layout = widget.p0_group.layout()
        self.assertIs(p0_layout.itemAt(p0_layout.count() - 1).layout(), widget._soil_groups_layout)
        self.assertTrue(widget.p0_group.isAncestorOf(widget.soil_groups_table))
        self.assertTrue(widget.p0_group.isAncestorOf(widget.soil_groups_clip_button))
        self.assertTrue(widget.p0_group.isAncestorOf(widget.soil_groups_export_button))
        self.assertEqual(widget.soil_groups_clip_button.text(), 'Recortar')
        self.assertEqual(widget.soil_groups_export_button.text(), 'Exportar')
        heading, = [label for label in widget.p0_group.findChildren(QLabel)
                    if label.text().startswith('Grupos hidrológicos')]
        self.assertFalse(heading.openExternalLinks())
        self.assertEqual(heading.text(), 'Grupos hidrológicos (HYSOGs)')
        self.assertFalse(hasattr(widget, 'soil_group'))
        self.assertFalse(hasattr(widget, 'soil_texture_clip_button'))
        self.assertFalse(widget.soil_groups_clip_button.isEnabled())
        self.assertFalse(widget.soil_groups_export_button.isEnabled())
        groups = QSignalSpy(widget.soil_groups_clip_requested)
        exports = QSignalSpy(widget.soil_groups_export_requested)
        widget.set_soil_clip_available(True)
        self.assertFalse(widget.soil_groups_export_button.isEnabled())
        widget.soil_groups_clip_button.click()
        widget.set_soil_groups_export_available(True)
        widget.set_soil_clipping(True)
        self.assertFalse(widget.soil_groups_clip_button.isEnabled())
        self.assertTrue(widget.soil_groups_export_button.isEnabled())
        widget.soil_groups_clip_button.click()
        widget.soil_groups_export_button.click()
        self.assertEqual(list(groups), [[]])
        self.assertEqual(list(exports), [[]])
        widget.set_soil_clipping(False)
        controls = widget._soil_groups_layout
        actions = widget._soil_groups_actions
        margins = -widget._group_inner_width(widget.p0_group, 0)
        button_width = max(widget._control_width(button) for button in
                           (widget.soil_groups_clip_button, widget.soil_groups_export_button))
        narrow = margins + button_width
        wide = narrow + widget.soil_groups_table.width() + controls.horizontalSpacing() + 50
        for width, expected_cell in ((narrow, (2, 0)), (wide, (1, 1)), (narrow, (2, 0))):
            with self.subTest(width=width):
                widget.fit_width(width)
                self.assertEqual(controls.getItemPosition(controls.indexOf(actions))[:2], expected_cell)

    def test_hydrologic_groups_show_area_and_basin_fraction_until_basin_changes(self):
        table = self.widget.soil_groups_table
        self.assertTrue(table.isHidden())
        self.widget.set_soil_groups_status('Calculando grupos hidrológicos…')
        self.assertFalse(self.widget.soil_groups_status_label.isHidden())
        self.widget.set_soil_groups_summary([('B/D', 2.116723, 14.854), ('Sin datos', 12.133277, 85.146)])
        self.assertFalse(table.isHidden())
        self.assertTrue(self.widget.soil_groups_status_label.isHidden())
        self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(3)],
                         ['Grupo', 'Superficie (km²)', 'Superficie (%)'])
        # Undrained B/D belongs to D. Missing area remains in the denominator.
        self.assertEqual([[table.item(row, column).text() for column in range(3)]
                          for row in range(table.rowCount())],
                         [['A', '0', '0'], ['B', '0', '0'], ['C', '0', '0'], ['D', '2,12', '14,85']])
        button_width = self.widget._control_width(self.widget.soil_groups_clip_button)
        margins = -self.widget._group_inner_width(self.widget.p0_group, 0)
        width = max(700, table.width() + button_width + margins + 80)
        self.widget.resize(width, 500)
        self.widget.show()
        self.widget.fit_width(self.widget.width())
        QTest.qWait(20)
        p0 = self.widget.p0_group
        table_position = table.mapTo(p0, QPoint())
        clip_position = self.widget.soil_groups_clip_button.mapTo(p0, QPoint())
        export_position = self.widget.soil_groups_export_button.mapTo(p0, QPoint())
        self.assertEqual(clip_position.y(), table_position.y())
        self.assertGreaterEqual(clip_position.x(), table_position.x() + table.width())
        self.assertEqual(clip_position.x(), export_position.x())
        self.assertGreater(export_position.y(), clip_position.y())
        self.assertEqual(table.viewport().width(), table.horizontalHeader().length())
        metrics = table.horizontalHeader().fontMetrics()
        for column in range(table.columnCount()):
            expected = max(metrics.horizontalAdvance(table.horizontalHeaderItem(column).text()) + 10,
                           table.sizeHintForColumn(column))
            self.assertEqual(table.columnWidth(column), expected)
        selections = QSignalSpy(self.widget.soil_group_selected)
        QTest.mouseClick(table.viewport(), Qt.LeftButton,
                         pos=table.visualItemRect(table.item(0, 1)).center())
        self.assertEqual([index.row() for index in table.selectionModel().selectedRows()], [0])
        self.assertFalse(self.widget.select_soil_group('Sin datos'))
        self.assertTrue(self.widget.select_soil_group('D'))
        self.assertEqual([index.row() for index in table.selectionModel().selectedRows()], [3])
        self.assertEqual(list(selections), [['A'], ['D']])
        analyses = QSignalSpy(self.widget.soil_analysis_changed)
        self.widget.set_analysis(self.analysis)
        self.assertEqual(table.rowCount(), 4)
        other = SimpleNamespace(fingerprint=FINGERPRINT_B, basin=SimpleNamespace(area_m2=2_500.0))
        self.widget.set_analysis(other)
        self.assertTrue(table.isHidden())
        self.assertEqual(table.rowCount(), 0)
        self.assertEqual(list(selections), [['A'], ['D'], [None]])
        self.assertEqual(self.widget.soil_groups_status_label.text(), 'Pendiente de cálculo.')
        self.widget.set_analysis(None)
        self.assertEqual(list(analyses), [[self.analysis], [other], [None]])

    def test_initial_analysis_is_uncalculated_and_never_reads_sources(self):
        widget = hydrology.BasinHydrologyWidget()
        try:
            self.assertIsNone(widget.snapshot())
            with patch.object(gdal, "Open", side_effect=AssertionError("unexpected raster IO")):
                widget.set_analysis(self.analysis)
                state = widget.snapshot()
            self.assertEqual(state["basin_fingerprint"], FINGERPRINT_A)
            self.assertEqual(state["basin_area_m2"], 1000)
            self.assertIsNone(state["p0_result"])
            self.assertEqual(state["rainfall_results"], {})
            self.assertEqual(state["method"], METHOD)
            self.assertTrue(state["extrapolate"])
            self.assertFalse(hasattr(widget, 'extrapolate_check'))
            self.assertEqual(widget._query_layout.count(), 6)
            self.assertNotIn("= 0 mm", widget.p0_label.text())
        finally:
            widget.close()

    def test_independent_ramp_menus_keep_keys_and_do_not_change_results(self):
        self.widget.restore(saved_state())
        before = self.widget.snapshot()
        menus = []
        for button, signal in ((self.widget.po_ramp_button, self.widget.po_ramp_requested),
                               (self.widget.pd_ramp_button, self.widget.pd_ramp_requested)):
            from caumax_consulta.po_style import ramp_labels
            labels=ramp_labels('po' if button is self.widget.po_ramp_button else 'pd')
            palette_options=button.menu().actions()
            self.assertTrue(palette_options[len(labels)].isSeparator())
            actions=palette_options[:len(labels)]
            self.assertEqual([a.text() for a in actions],[label for _,label in labels])
            menus.append([action.text() for action in actions])
            spy=QSignalSpy(signal)
            actions[next(i for i,(key,_) in enumerate(labels) if key=='terrain')].trigger()
            self.assertEqual(list(spy[0]), ['terrain'])
        self.assertNotEqual(menus[0], menus[1])
        self.assertEqual(self.widget.snapshot(), before)

    def test_scale_actions_are_independent_and_preserve_hydrological_results(self):
        self.widget.restore(saved_state())
        before = self.widget.snapshot()
        fixed_requests = QSignalSpy(self.widget.clip_scale_requested)
        auto_requests = QSignalSpy(self.widget.clip_auto_scale_requested)
        po_menu, pd_menu = (button.menu() for button in
                            (self.widget.po_ramp_button, self.widget.pd_ramp_button))
        po_fixed, po_auto = po_menu.actions()[-2:]
        pd_fixed, pd_auto = pd_menu.actions()[-2:]
        self.assertEqual(po_fixed.text(), 'Escala fija…')
        self.assertEqual(pd_auto.text(), 'Escala automática')
        self.assertTrue(po_auto.isChecked())
        self.assertFalse(po_auto.isEnabled())
        po_fixed.trigger()
        pd_fixed.trigger()
        self.assertEqual([list(item) for item in fixed_requests], [['po'], ['pd']])

        self.widget.set_clip_scale('po', (10.125, 25.25))
        self.assertFalse(po_auto.isChecked())
        self.assertTrue(po_auto.isEnabled())
        self.assertTrue(pd_auto.isChecked())
        self.assertFalse(pd_auto.isEnabled())
        self.assertIn('10,125–25,25 mm', self.widget.po_ramp_button.toolTip())
        self.assertNotIn('10,125', self.widget.pd_ramp_button.toolTip())
        po_auto.trigger()
        self.assertEqual([list(item) for item in auto_requests], [['po']])
        self.assertFalse(po_auto.isChecked())
        self.widget.set_clip_scale('po', None)
        self.assertTrue(po_auto.isChecked())
        self.assertNotIn('Escala fija actual', self.widget.po_ramp_button.toolTip())
        self.assertEqual(self.widget.snapshot(), before)

    def test_fixed_scale_chooser_enforces_limits_and_preserves_decimal_precision(self):
        def simulate_input(dialog):
            low = dialog.findChild(hydrology.QLineEdit, 'HidroCAUMAXClipScaleMinimum')
            high = dialog.findChild(hydrology.QLineEdit, 'HidroCAUMAXClipScaleMaximum')
            apply = dialog.findChild(hydrology.QDialogButtonBox).button(hydrology.QDialogButtonBox.Apply)
            self.assertEqual((low.text(), high.text()), ('12,25', '16'))
            for minimum, maximum in (('-1', '16'), ('19', '16'), ('16', '16'),
                                     ('15', 'NaN'), ('15', '1e999'), ('1_00', '190')):
                with self.subTest(minimum=minimum, maximum=maximum):
                    low.setText(minimum)
                    high.setText(maximum)
                    self.assertFalse(apply.isEnabled())
            low.setText('12,123456789012345')
            high.setText('19.987654321098765')
            self.assertTrue(apply.isEnabled())
            apply.click()
            return dialog.result()

        with patch.object(hydrology.QDialog, 'exec_', simulate_input):
            chosen = hydrology.choose_fixed_clip_scale(self.widget, 'pd', (12.25, 16))
        self.assertEqual(chosen, (12.123456789012345, 19.987654321098765))
        with patch.object(hydrology.QDialog, 'exec_', return_value=hydrology.QDialog.Rejected):
            self.assertIsNone(hydrology.choose_fixed_clip_scale(self.widget, 'po', (2, 4)))

    def test_no_calculation_buttons_and_busy_preserves_automatic_means(self):
        """The presentational widget has no manual trigger and no raster I/O."""
        self.widget.restore(saved_state())
        self.assertEqual(self.widget.status_label.text(), "")
        self.assertTrue(self.widget.status_label.isHidden())
        self.assertFalse(hasattr(self.widget, 'p0_button'))
        self.assertFalse(hasattr(self.widget, 'rainfall_button'))
        self.assertEqual(self.widget.p0_group.title(),
                         'Umbral de Escorrentía (Po) medio de la cuenca')
        self.assertEqual(self.widget.rainfall_group.title(),
                         'Precipitación diaria máxima anual en la cuenca')
        cancel_spy = QSignalSpy(self.widget.cancel_requested)
        before = self.widget.snapshot()
        self.widget.set_busy(True, "Calculando cobertura…")
        self.assertFalse(self.widget.cancel_button.isHidden())
        self.assertIn("Calculando cobertura", self.widget.status_label.text())
        self.assertFalse(self.widget.status_label.isHidden())
        self.widget.cancel_button.click()
        self.assertEqual(len(cancel_spy), 1)
        self.assertEqual(self.widget.snapshot(), before)
        self.widget.set_busy(False)
        self.assertTrue(self.widget.cancel_button.isHidden())
        self.assertTrue(self.widget.status_label.isHidden())
        self.widget.set_busy(False, "No se pudo abrir la capa de precipitación.")
        self.assertFalse(self.widget.status_label.isHidden())
        self.assertIn("No se pudo abrir", self.widget.status_label.text())
        self.assertEqual(self.widget.snapshot(), before)

    def test_atomic_joint_results_reject_partial_publication(self):
        before = self.widget.snapshot()
        payload = {'p0': result(5.5), 'rainfall':
                   {str(period): result(11. + i) for i, period in enumerate(PERIODS)}}
        with self.assertRaises(ValueError):
            self.widget.set_result('both', {'p0': payload['p0']})
        self.assertEqual(self.widget.snapshot(), before)
        self.widget.set_result('both', payload)
        self.assertEqual(self.widget.snapshot()['p0_result']['mean_mm'], 5.5)
        self.assertEqual(len(self.widget.snapshot()['rainfall_results']), 6)
        self.assertIn('P₀ medio en la cuenca', self.widget.p0_label.text())

    def test_same_basin_preserves_calculated_values_without_resampling(self):
        state = saved_state()
        self.widget.restore(state)
        equivalent = SimpleNamespace(fingerprint=FINGERPRINT_A, area_m2=1000.0)
        with patch.object(gdal, "Open", side_effect=AssertionError("unexpected resampling")):
            self.widget.set_analysis(equivalent)
        self.assertEqual(self.widget.snapshot(), state)
        self.assertTrue(self.widget.coverage_label.isHidden())

    def test_different_basin_clears_every_result_and_updates_identity(self):
        self.widget.restore(saved_state())
        other = SimpleNamespace(fingerprint=FINGERPRINT_B, area_m2=2500.0)
        self.widget.set_analysis(other)
        state = self.widget.snapshot()
        self.assertEqual(state["basin_fingerprint"], FINGERPRINT_B)
        self.assertEqual(state["basin_area_m2"], 2500)
        self.assertIsNone(state["p0_result"])
        self.assertEqual(state["rainfall_results"], {})
        self.assertNotIn("12,5", self.widget.p0_label.text())

    def test_explicit_empty_state_resets_same_basin_and_none_analysis_clears_panel(self):
        self.widget.restore(saved_state())
        self.widget.set_analysis(self.analysis, state=None)
        self.assertIsNone(self.widget.snapshot()["p0_result"])
        self.assertEqual(self.widget.snapshot()["rainfall_results"], {})
        self.widget.set_analysis(None)
        self.assertIsNone(self.widget.snapshot())
        self.assertFalse(hasattr(self.widget, 'p0_button'))
        self.assertFalse(hasattr(self.widget, 'rainfall_button'))

    def test_offline_restore_emits_one_change_and_returns_deep_copies(self):
        state = saved_state()
        state["p0_result"]["notes"] = ["Cobertura revisada"]
        spy = QSignalSpy(self.widget.changed)
        with patch.object(gdal, "Open", side_effect=AssertionError("offline source read")):
            self.widget.restore(state, analysis=self.analysis)
            self.assertEqual(self.widget.snapshot(), state)
        self.assertEqual(len(spy), 1)
        state["p0_result"]["notes"].append("Changed input")
        clone = self.widget.snapshot()
        clone["p0_result"]["notes"].append("Changed output")
        clone["rainfall_results"]["2"]["mean_mm"] = 999
        self.assertEqual(self.widget.snapshot()["p0_result"]["notes"], ["Cobertura revisada"])
        self.assertEqual(self.widget.snapshot()["rainfall_results"]["2"]["mean_mm"], 0)
        json.dumps(self.widget.snapshot(), allow_nan=False)

    def test_control_changes_preserve_other_restored_input_precision(self):
        state = saved_state(input_period=12.123456789, input_precipitation=123.123456789)
        self.widget.restore(state)
        spy = QSignalSpy(self.widget.changed)
        self.widget._changed('extrapolate', True)
        self.assertEqual(self.widget.snapshot()["input_period"], state["input_period"])
        self.assertEqual(self.widget.snapshot()["input_precipitation"], state["input_precipitation"])
        self.widget.period_spin.setValue(20)
        self.assertEqual(self.widget.snapshot()["input_period"], 20)
        self.assertEqual(self.widget.snapshot()["input_precipitation"], state["input_precipitation"])
        self.widget.precipitation_spin.setValue(0)
        self.assertEqual(self.widget.snapshot()["input_precipitation"], 0)
        self.assertTrue(self.widget.snapshot()["extrapolate"])
        self.assertEqual(len(spy), 3)

    def test_invalid_restore_is_rejected_atomically(self):
        valid = saved_state()
        self.widget.restore(valid)
        invalid_states = [
            valid | {"version": 2}, valid | {"input_period": 1},
            valid | {"input_precipitation": -1}, valid | {"input_period": float("nan")},
            valid | {"extrapolate": "yes"}, valid | {"method": "piecewise_linear_q_log_t"},
            valid | {"basin_fingerprint": "basin-a"},
            valid | {"basin_fingerprint": "A" * 64},
        ]
        for key, value in (("mean_mm", -1), ("coverage_fraction", 1.1),
                           ("valid_area_m2", 1001), ("status", "unknown"),
                           ("pixel_count", -1)):
            broken = copy.deepcopy(valid)
            broken["p0_result"][key] = value
            invalid_states.append(broken)
        broken = copy.deepcopy(valid)
        broken["p0_result"]["unexpected"] = "not canonical"
        invalid_states.append(broken)
        broken = copy.deepcopy(valid)
        broken["p0_result"]["status"] = "unavailable"
        invalid_states.append(broken)
        for invalid in invalid_states:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.widget.restore(invalid)
            self.assertEqual(self.widget.snapshot(), valid)

    def test_status_and_intersected_pixel_invariants_are_rejected_atomically(self):
        valid = saved_state()
        self.widget.restore(valid)
        inconsistent = [
            result(None) | {"valid_area_m2": 500.0, "valid_fraction": 0.5},
            result(12.5, valid=0.5) | {"status": "ok"},
            result(12.5) | {"status": "partial"},
            result(12.5, valid=0.0),
            result(12.5) | {"pixel_count": 0},
            result(12.5) | {"pixel_count": True},
        ]
        spy = QSignalSpy(self.widget.changed)
        for p0 in inconsistent:
            with self.subTest(p0=p0), self.assertRaises(ValueError):
                self.widget.restore(valid | {"p0_result": p0})
            self.assertEqual(self.widget.snapshot(), valid)
        self.assertEqual(len(spy), 0)

    def test_basin_and_statistical_area_rounding_within_tolerance_is_accepted(self):
        # Persisted areas may differ slightly after a JSON/geometry round trip.
        # Both identity and statistics use rel=1e-7 / abs=1e-5 for square metres.
        state = saved_state(basin_area_m2=1000.00005)
        state["p0_result"]["basin_area_m2"] = 1000.00008
        self.widget.restore(state, analysis=self.analysis)
        self.assertEqual(self.widget.snapshot(), state)
        partial = result(12.5, valid=0.5)
        self.widget.set_result("p0", partial)
        self.assertEqual(self.widget.snapshot()["p0_result"]["status"], "partial")
        self.widget.set_result("p0", result(None))
        self.assertIsNone(self.widget.snapshot()["p0_result"]["mean_mm"])
        self.assertEqual(self.widget.snapshot()["p0_result"]["valid_area_m2"], 0)

    def test_mismatched_basin_restore_is_rejected_without_source_access(self):
        valid = saved_state()
        self.widget.restore(valid)
        mismatch = valid | {"basin_fingerprint": "c" * 64}
        with patch.object(gdal, "Open", side_effect=AssertionError("mismatch source read")):
            with self.assertRaises(ValueError):
                self.widget.restore(mismatch, analysis=self.analysis)
        self.assertEqual(self.widget.snapshot(), valid)

    def test_result_display_distinguishes_zero_missing_and_partial_coverage(self):
        p0 = result(12.5, coverage=0.5, valid=0.25, notes=["Cobertura parcial"])
        p0['statistics'] = dict(median_mm=12.5, max_mm=20, min_mm=5, stddev_mm=3)
        rainfall = {str(p): result(v) for p, v in zip(PERIODS, (0, None, 20, 30, 40, 50))}
        self.widget.set_po_source('adr100')
        self.widget.set_result("p0", p0)
        self.widget.set_result("rainfall", rainfall)
        self.assertEqual(self.widget.snapshot()["p0_result"], p0)
        self.assertEqual(self.widget.snapshot()["rainfall_results"], rainfall)
        self.assertRegex(self.widget.p0_label.text(), r"12[,.]5")
        coverage = self.widget.coverage_label.text()
        self.assertRegex(coverage, r"50(?:[,.]0+)?\s*%")
        self.assertRegex(coverage, r"25(?:[,.]0+)?\s*%")
        self.assertTrue(self.widget.coverage_label.isHidden())
        self.assertEqual(self.widget.p0_statistics_label.text(),
            'Máx: 20,00 mm · Mín: 5,00 mm · Desv.: 3,00 mm')
        table = self.widget.rainfall_table
        self.assertEqual(table.rowCount(), 6)
        self.assertEqual([table.item(row, 0).text() for row in range(6)],
                         [str(period) for period in PERIODS])
        self.assertRegex(table.item(0, 1).text(), r"^0(?:[,.]0+)?$")
        self.assertNotEqual(table.item(1, 1).text(), table.item(0, 1).text())
        self.assertRegex(table.item(1, 1).text().lower(), r"disponible|sin dato|—|–")
        self.assertFalse(table.alternatingRowColors())
        self.assertIn("coberturas parciales", self.widget.status_label.text())
        self.assertFalse(self.widget.status_label.isHidden())
        self.assertTrue("white" in table.styleSheet().lower()
                        or "#fff" in table.styleSheet().lower()
                        or table.palette().color(QPalette.Base).name() == "#ffffff")

    def test_precipitation_labels_explain_spatial_quantiles_and_p0_without_beta(self):
        state = saved_state(po_miteco_result=result(18.22))
        state["rainfall_results"]["5"]["statistics"] = dict(
            median_mm=10, min_mm=8, max_mm=12, stddev_mm=1)
        self.widget.restore(state)
        texts = [label.text() for label in self.widget.findChildren(QLabel)]
        texts += [self.widget.rainfall_table.horizontalHeaderItem(i).text()
                  for i in range(self.widget.rainfall_table.columnCount())]
        combined = " ".join(texts)
        self.assertNotRegex(combined, r"\bQ\s*\(|\bQ\s*=|m³/s|[Cc]audal")
        self.assertRegex(combined, r"Pd\(")
        description = hydrology.describe_precipitation_estimates(state)
        note = description["method_note"].lower()
        self.assertIn("espacial", note)
        self.assertIn("cuantiles", note)
        self.assertRegex(note, r"puntual|punto")
        self.assertIn("areal", note)
        # The mean P₀ is still uncorrected; its visible caption must no
        # longer repeat the explanatory beta note. Retain the tooltip.
        for label in (self.widget.p0_label, self.widget.po_miteco_label):
            self.assertNotRegex(label.text().lower(), r"β|beta")
        self.assertIn("No se aplica β", self.widget.po_miteco_statistics_label.toolTip())
        for extrapolate in (False, True):
            self.widget._changed('extrapolate', extrapolate)
            note = self.widget.method_label.text()
            self.assertIn("Promedio espacial de los cuantiles puntuales", note)
            self.assertIn("Los estadísticos de Pd(T)", note)
            for removed in ("Interpolación lineal de Pd media", "No equivale",
                            "P₀ se presenta", "Extrapolación permitida",
                            "Sin extrapolación fuera"):
                self.assertNotIn(removed, note)
            report = hydrology.describe_precipitation_estimates(self.widget.snapshot())
            self.assertIn("Interpolación lineal de Pd media", report["method_note"])
            self.assertIn("No equivale", report["method_note"])
            self.assertIn("P₀ se presenta", report["method_note"])
            self.assertIn("Extrapolación permitida" if extrapolate else
                          "Sin extrapolación fuera", report["method_note"])
        self.assertIn("Máx: 12 mm · Mín: 8 mm · Desv. típ. espacial: 1 mm", self.widget.forward_label.text())
        self.assertEqual(self.widget.forward_label.text().count('<br/>'),1)
        self.assertIn("Máximo: 12 mm · Mínimo: 8 mm", description["forward_text"])
        self.assertIn("Desviación típica espacial: 1 mm", description["forward_text"])

    def test_precipitation_note_and_charts_stay_close_to_controls_with_spare_height(self):
        panel = self.widget
        panel.restore(saved_state())
        for group in (panel.p0_group, panel.clc2000_widget, panel.igme_hydrogeology_widget):
            group.hide()
        panel.show()
        for width in (460, 655):
            with self.subTest(width=width):
                panel.resize(width, 1200)
                QTest.qWait(70)
                spacing = panel.rainfall_group.layout().spacing()
                controls_end = panel._pd_rows.geometry().bottom() + 1
                note = panel.method_label
                chart = panel.precipitation_export
                self.assertEqual(note.y() - controls_end, spacing)
                self.assertEqual(chart.y() - note.geometry().bottom() - 1, spacing)
                self.assertGreaterEqual(note.height(), note.heightForWidth(note.width()))
                self.assertGreaterEqual(panel.plots.height(), panel.plots.MIN_PLOT_HEIGHT)

    def test_automatic_precipitation_six_rows_fit_narrow_width_without_clipping(self):
        state = saved_state()
        for item in state["rainfall_results"].values():
            mean = item["mean_mm"]
            item["statistics"] = dict(median_mm=mean, min_mm=max(0, mean-2),
                                      max_mm=mean+2, stddev_mm=1)
        self.widget.restore(state)
        # A 520px dialog leaves 464px for this widget after its scroll/body margins.
        for width in (464, 594):
            with self.subTest(width=width):
                self.widget.resize(width, 1700)
                self.widget.show()
                QTest.qWait(50)
                self.assertGreaterEqual(self.widget.width(), width)
                self.assertFalse(hasattr(self.widget, 'rainfall_button'))
                self.assertFalse(hasattr(self.widget, 'p0_button'))
                table = self.widget.rainfall_table
                self.assertEqual(table.rowCount(), 6)
                self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(table.columnCount())],
                    ['T (años)', 'Pd-CEDEX (mm)', 'Pd mín [mm]', 'Pd máx [mm]', 'Pd-Externo (mm)'])
                metrics = table.fontMetrics()
                minimum = max(metrics.height(), metrics.lineSpacing())+2
                for row in range(6):
                    self.assertGreaterEqual(table.rowHeight(row), minimum)
                    for column in range(table.columnCount()):
                        bounds = metrics.boundingRect(0, 0, table.columnWidth(column)-6, 1000,
                            Qt.AlignCenter | Qt.TextWordWrap, table.item(row, column).text())
                        self.assertLessEqual(bounds.height()+2, table.rowHeight(row))
                        self.assertLessEqual(bounds.width(), table.columnWidth(column)-6)
                self.assertEqual(table.height(), table.horizontalHeader().height()
                    + sum(table.rowHeight(i) for i in range(6)) + 2*table.frameWidth())
        # Under the usual smaller QGIS font, metric-sized rows are shorter than
        # the former fixed 24px while still retaining the complete text height.
        font = QFont(self.widget.rainfall_table.font())
        font.setPointSize(9)
        self.widget.rainfall_table.setFont(font)
        self.widget._fit_rainfall_rows()
        self.assertLess(self.widget.rainfall_table.rowHeight(0), 24)

    def test_log_period_interpolation_inverse_and_explicit_extrapolation(self):
        period = math.sqrt(10 * 25)
        state = saved_state(input_period=period, input_precipitation=25)
        text = hydrology.describe_precipitation_estimates(state)
        self.assertRegex(text["forward_text"], r"=\s*25(?:[,.]0+)?\s*mm")
        self.assertIn(f'{period:.0f}', text["inverse_text"])
        state["input_period"] = 1000
        unavailable = hydrology.describe_precipitation_estimates(state)
        self.assertIn("no disponible", unavailable["forward_text"].lower())
        state["extrapolate"] = True
        extrapolated = hydrology.describe_precipitation_estimates(state)
        self.assertIn("extrapola", extrapolated["forward_text"].lower())
        self.assertNotIn("no disponible", extrapolated["forward_text"].lower())

    def test_inverse_reports_plateau_multiple_solutions_and_valid_zero(self):
        plateau = saved_state((0, 10, 20, 20, 20, 50), input_precipitation=20)
        text = hydrology.describe_precipitation_estimates(plateau)["inverse_text"].lower()
        self.assertIn("meseta", text)
        self.assertIn("no única", text)
        self.assertRegex(text, r"10\b.*100\b")
        ambiguous = saved_state((0, 20, 10, 30, 40, 50), input_precipitation=15)
        text = hydrology.describe_precipitation_estimates(ambiguous)["inverse_text"]
        self.assertIn("T posibles", text)
        self.assertIn("no única", text)
        # The three intersected pieces provide three distinct return periods.
        self.assertGreaterEqual(len(re.findall(r"años", text)), 3)
        zero = saved_state(input_period=2, input_precipitation=0)
        text = hydrology.describe_precipitation_estimates(zero)
        self.assertRegex(text["forward_text"], r"=\s*0(?:[,.]0+)?\s*mm")
        self.assertNotIn("no disponible", text["inverse_text"].lower())

    def test_pd_mean_column_uses_two_decimals_and_comma(self):
        state = saved_state((29.02, 38., 44.04, 53., 67., 84.96))
        self.widget.restore(state)
        self.assertEqual(
            [self.widget.rainfall_table.item(row, 1).text() for row in range(6)],
            ['29,02', '38,00', '44,04', '53,00', '67,00', '84,96'])
        self.assertEqual(self.widget.snapshot()['rainfall_results']['25']['mean_mm'], 53.)

    def test_free_basin_external_pd_column_is_pale_yellow_before_and_after_editing(self):
        legacy = self.widget
        panel = hydrology.BasinHydrologyWidget(free_basin=True)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        state = saved_state(rainfall_overrides={'25': 96.76})
        for widget in (legacy, panel):
            widget.set_analysis(self.analysis)
            widget.restore(state)

        table, original = panel.rainfall_table, legacy.rainfall_table
        external = table.columnCount() - 1
        self.assertEqual(table.horizontalHeaderItem(external).text(), 'Pd-Externo (mm)')
        color = QColor('#fff9e4')
        self.assertEqual(table.horizontalHeaderItem(external).background().color(), color)
        self.assertEqual(original.horizontalHeaderItem(external).background().style(), Qt.NoBrush)
        self.assertEqual(table.item(3, external).text(), '96,76')
        self.assertEqual(table.item(0, external).text(), '')
        for row in range(table.rowCount()):
            self.assertEqual(table.item(row, external).background().color(), color)
            for column in range(external):
                self.assertEqual(table.item(row, column).background().color().name(), '#ffffff')
        self.assertEqual(original.item(0, external).background().color().name(), '#ffffff')
        self.assertEqual(original.item(3, external).background().color().name(), '#dceeff')

        for group in (panel.p0_group, panel.clc2000_widget, panel.igme_hydrogeology_widget):
            group.hide()
        panel.resize(460, 1100)
        panel.show()
        QTest.qWait(70)
        header = table.horizontalHeader()
        image = header.viewport().grab().toImage()
        ratio = image.devicePixelRatio()
        self.assertEqual(image.pixelColor(round((header.sectionViewportPosition(external) + 5)*ratio),
                                         round(5*ratio)), color)
        for row in (0, 3):
            table.setCurrentCell(row, external)
            self.app.processEvents()
            rect = table.visualItemRect(table.item(row, external))
            image = table.viewport().grab(rect).toImage()
            ratio = image.devicePixelRatio()
            self.assertEqual(image.pixelColor(round((rect.width() - 6)*ratio), round(5*ratio)), color)

        QTest.keyClick(table, Qt.Key_Delete)
        self.assertFalse(panel.snapshot().get('rainfall_overrides'))
        self.assertEqual(table.item(3, external).text(), '')
        self.assertEqual(table.item(3, external).background().color(), color)

    def test_free_basin_hidromet_json_import_fills_only_empty_external_pd_cells(self):
        panel = hydrology.BasinHydrologyWidget(free_basin=True)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        self.assertIsNone(self.widget.hidromet_button)
        button = panel.hidromet_button
        self.assertEqual(button.text(), 'Abrir\nHidroMET')
        self.assertEqual(button.accessibleName(), 'Abrir HidroMET')
        self.assertFalse(button.isEnabled())
        panel.set_analysis(self.analysis)
        existing = {'2': 0., '25': 96.7654321}
        panel.restore(saved_state((32.8, None, 50.6, 61.07, 77.87, 99.67),
                                  rainfall_overrides=existing))
        self.assertTrue(button.isEnabled())
        original = panel.snapshot()
        changes = QSignalSpy(panel.changed)
        legacy = Path(__file__).parent / 'fixtures' / 'hidromet.hidromet'
        path = Path(self.enterContext(TemporaryDirectory())) / 'HidroMET.json'
        path.write_bytes(legacy.read_bytes())

        with patch.object(QFileDialog, 'getOpenFileName', return_value=('', '')) as choose_file:
            button.click()
            choose_file.assert_called_once()
        self.assertEqual(panel.snapshot(), original)
        self.assertEqual(len(changes), 0)

        def accept_sqrt_et_max():
            selector = QApplication.activeModalWidget()
            if isinstance(selector, HidrometDialog):
                selector.open_file.click()
                selector.options['sqrt_et_max'].click()
                selector.apply.click()
            elif selector:
                selector.reject()

        with patch.object(QFileDialog, 'getOpenFileName',
                          side_effect=[(str(path), ''), (str(legacy), '')]) as choose_file, \
                patch.object(QMessageBox, 'warning') as warning:
            QTimer.singleShot(0, accept_sqrt_et_max)
            button.click()
            self.assertEqual(choose_file.call_count, 2)
            for call in choose_file.call_args_list:
                self.assertIn('*.json', call.args[3].split(';;', 1)[0])
                self.assertIn('*.hidromet', call.args[3])
            warning.assert_not_called()
        updated = panel.snapshot()
        self.assertEqual(updated['rainfall_results'], original['rainfall_results'])
        package = load_package(path)
        expected = {str(period): quantiles(package, period)['sqrt_et_max'] for period in PERIODS}
        expected.update(existing)
        self.assertEqual(updated['rainfall_overrides'], expected)
        self.assertEqual(len(changes), 1)
        table = panel.rainfall_table
        self.assertEqual([table.item(row, 4).text() for row in range(table.rowCount())],
                         [f'{expected[str(period)]:.2f}'.replace('.', ',') for period in PERIODS])
        self.assertFalse(button.isEnabled())

        for group in (panel.p0_group, panel.clc2000_widget, panel.igme_hydrogeology_widget):
            group.hide()
        panel.resize(460, 1100)
        panel.show()
        for width in (328, 374, 460):
            with self.subTest(disabled_icon_at_width=width):
                panel.setFixedWidth(width)
                panel.fit_width(width)
                QTest.qWait(70)
                self.assertTrue(button.isVisible())
                self.assertFalse(button.isEnabled())
                icon = QIcon(str(LOGO_PATH))
                source_image = icon.pixmap(button.iconSize(), QIcon.Normal).toImage()
                disabled_image = button.icon().pixmap(button.iconSize(), QIcon.Disabled).toImage()
                self.assertFalse(source_image.isNull())
                self.assertEqual(disabled_image.convertToFormat(QImage.Format_ARGB32),
                                 source_image.convertToFormat(QImage.Format_ARGB32))
                pixels = (source_image.pixelColor(x, y)
                          for y in range(source_image.height()) for x in range(source_image.width()))
                source_colors = {color.name() for color in pixels if color.alpha() == 255 and color.saturation() > 100}
                painted = button.grab().toImage()
                displayed = {painted.pixelColor(x, y).name()
                             for y in range(painted.height()) for x in range(painted.width())}
                self.assertTrue(source_colors)
                self.assertTrue(source_colors <= displayed, source_colors - displayed)

    def test_free_basin_hidromet_project_uses_the_selected_tabulated_quantiles(self):
        # Report fields from HydroMet_Distribuciones_Extremos_Anual.json in Hidromet-ESP.
        quantile_rows = [
            ['2', '35,15', '34,11'], ['5', '47,11', '46,05'], ['10', '55,03', '54,84'],
            ['25', '65,03', '66,92'], ['50', '72,45', '76,58'], ['100', '79,82', '86,77'],
            ['200', '87,16', '97,51'], ['500', '96,84', '112,55'],
        ]
        names = ['Gumbel', 'SQRT-ETmáx']
        periods = [int(row[0]) for row in quantile_rows]
        document = {
            'format': 'HydroMet-series-analysis', 'schema': 1, 'resolution': 'annual',
            'metadata': {
                'variable': {'code': 'prec_max_daily', 'choice': 'prec_max_daily', 'unit': 'mm'},
            },
        }
        # Current projects save the basic query with periods in columns and difference rows.
        basic_rows = [[name, *(row[column] for row in quantile_rows)]
                      for column, name in enumerate(names, 1)]
        for label in ('|Δ máxima|', '|Δ máxima| (%)'):
            basic_rows.append([label, *(['0,00'] * len(periods))])
        reports = (
            {'names': names, 'periods': periods, 'quantileRows': quantile_rows,
             'models': [dict(id='gumbel', name=names[0]), dict(id='sqrt', name=names[1])]},
            {'queries': {'basic': {'orientation': 'periods-in-columns', 'periods': periods,
                                   'models': ['gumbel', 'sqrt'], 'rows': basic_rows}}},
        )
        path = Path(self.enterContext(TemporaryDirectory())) / 'HidroMET-anual.json'
        panel = hydrology.BasinHydrologyWidget(free_basin=True)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        panel.set_analysis(self.analysis)
        for report in reports:
            with self.subTest(format=next(iter(report))):
                document['extremesProject151'] = {'view': {'selectedModel': 'sqrt'},
                                                  'report': dict(report, unit='mm')}
                path.write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
                panel.restore(saved_state(rainfall_overrides={'2': 0., '25': 96.7654321}))
                original = panel.snapshot()
                changes = QSignalSpy(panel.changed)

                with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')), \
                        patch.object(QInputDialog, 'getItem', side_effect=[('', False), (names[1], True)]) as fits, \
                        patch.object(QMessageBox, 'warning') as warning, \
                        patch.object(QMessageBox, 'information') as info:
                    panel.hidromet_button.click()
                    self.assertEqual(panel.snapshot(), original)
                    self.assertEqual(len(changes), 0)
                    panel.hidromet_button.click()
                    self.assertEqual(fits.call_count, 2)
                    for call in fits.call_args_list:
                        self.assertEqual(list(call.args[3]), names)
                        self.assertEqual(call.args[4], 1)
                    warning.assert_not_called()
                    info.assert_not_called()

                updated = panel.snapshot()
                self.assertEqual(updated['rainfall_results'], original['rainfall_results'])
                self.assertEqual(updated['rainfall_overrides'], {
                    '2': 0., '5': 46.05, '10': 54.84, '25': 96.7654321, '100': 86.77, '500': 112.55,
                })
                self.assertEqual(len(changes), 1)
                self.assertFalse(panel.hidromet_button.isEnabled())

    def test_free_basin_queries_share_two_rows_with_hidromet_on_the_right(self):
        panel = hydrology.BasinHydrologyWidget(free_basin=True)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        panel.setFont(QFont(panel.font().family(), 9))
        panel.set_analysis(self.analysis)
        state = saved_state((41., 60., 74., 96.76, 120., 156.), input_period=25., input_precipitation=99.25)
        state['rainfall_overrides'] = {'2': 31.2, '25': 84.6, '100': 104.5, '500': 182.}
        panel.restore(state)
        for group in (panel.p0_group, panel.clc2000_widget, panel.igme_hydrogeology_widget):
            group.hide()
        panel.resize(620, 1100)
        panel.show()
        table, button = panel.rainfall_table, panel.hidromet_button
        selector = panel.pd_period_combo
        raster_controls = (panel.pd_clip_button, selector, panel.pd_ramp_button,
                           panel.pd_buffer_check, panel.pd_edit_button)
        selector.setCurrentIndex(selector.findData(500))
        self.assertIsNone(panel.pd_export_button)
        self.assertEqual(self.widget.pd_export_button.text(), 'Exportar capa Pd-T')
        self.assertEqual(panel.pd_clip_button.text(), 'Recortar')
        self.assertEqual(panel.pd_ramp_button.text(), 'Rampa')
        self.assertEqual(panel.pd_buffer_check.text(), 'Buffer')
        self.assertTrue(panel.pd_edit_button.text().startswith('Editar'))
        self.assertEqual(selector.currentData(), 500)
        self.assertIn('500', selector.currentText())
        external = table.columnCount() - 1
        self.assertEqual(table.horizontalHeaderItem(external).text(), 'Pd-Externo (mm)')
        self.assertEqual(panel._period_label.text(), 'T → Pd-T')
        self.assertEqual(panel._precipitation_label.text(), 'Pd-T → T')
        self.assertTrue(self.widget._period_label.text().startswith('Consultar '))
        self.assertTrue(self.widget._precipitation_label.text().startswith('Consultar '))

        def bounds(widget):
            return QRect(widget.mapTo(panel.rainfall_group, QPoint()), widget.size())

        def verify_layout():
            first = (panel._period_label, panel.period_spin, panel.forward_label)
            second = (panel._precipitation_label, panel.precipitation_spin, panel.inverse_label)
            bands = []
            for row, values in ((first, ('96,76', '84,60')), (second, ('29', '69'))):
                boxes = [bounds(widget) for widget in row]
                self.assertTrue(all(widget.isVisible() for widget in row))
                self.assertLessEqual(max(rect.top() for rect in boxes), min(rect.bottom() for rect in boxes))
                self.assertLess(boxes[0].right(), boxes[1].left())
                self.assertLess(boxes[1].right(), boxes[2].left())
                bands.append(QRect(boxes[0]).united(boxes[1]).united(boxes[2]))
                spin = row[1]
                editor = spin.lineEdit()
                self.assertGreaterEqual(editor.width(), editor.fontMetrics().horizontalAdvance(spin.text()) + 4)
                result = row[-1]
                self.assertGreaterEqual(result.height(), result.heightForWidth(result.width()))
                self.assertFalse(result.wordWrap())
                reading = QTextDocument()
                reading.setDefaultFont(result.font())
                reading.setDocumentMargin(0)
                reading.setHtml(result.text())
                self.assertLessEqual(reading.idealWidth(), result.contentsRect().width() + 1)
                for value in values:
                    self.assertIn(value, result.text())
                forward = result is panel.forward_label
                source_prefix = 'Pd' if forward else 'T'
                self.assertIn(f'{source_prefix}-CEDEX', result.toolTip())
                self.assertIn(f'{source_prefix}-Externo', result.toolTip())
                self.assert_regular_query_text(result, values if forward else ())
                for text in (result.text(), result.toolTip()):
                    self.assertNotIn('Pd(T', text)
                    self.assertNotIn('T =', text)
            self.assertLess(bands[0].bottom(), bands[1].top())

            button_rect = bounds(button)
            self.assertTrue(button.isVisible())
            self.assertFalse(button.icon().isNull())
            self.assertEqual(button.palette().color(QPalette.Button), QColor('#fff9e4'))
            self.assertEqual(table.horizontalHeaderItem(external).background().color(), QColor('#fff9e4'))
            self.assertGreaterEqual(button.width(), button.sizeHint().width())
            self.assertGreater(button_rect.left(), max(band.right() for band in bands))
            self.assertAlmostEqual(button_rect.top(), bands[0].top(), delta=2)
            self.assertAlmostEqual(button_rect.bottom(), bands[1].bottom(), delta=2)
            self.assertGreater(button_rect.top(), bounds(table).bottom())
            self.assertTrue(panel.rainfall_group.rect().contains(button_rect))
            spacing = panel.rainfall_group.layout().spacing()
            note = getattr(panel, 'method_label', None)
            self.assertTrue(note is None or note.isHidden())
            self.assertTrue(panel.precipitation_export.isVisible())
            self.assertEqual(panel.precipitation_export.y() - panel._pd_rows.geometry().bottom() - 1,
                             spacing)

            toolbar = [bounds(widget) for widget in raster_controls]
            self.assertTrue(all(widget.isVisible() for widget in raster_controls))
            centers = [rect.center().y() for rect in toolbar]
            self.assertLessEqual(max(centers) - min(centers), 2)
            self.assertTrue(all(left.right() < right.left() for left, right in zip(toolbar, toolbar[1:])))
            viewport = bounds(panel._pd_toolbar.viewport())
            self.assertTrue(all(viewport.contains(rect) for rect in toolbar))
            self.assertLess(toolbar[-1].right() + panel.rainfall_group.mapTo(panel, QPoint()).x(), panel.width())
            self.assertLess(max(rect.bottom() for rect in toolbar), bounds(panel.plots).top())
            for control in raster_controls:
                self.assertGreaterEqual(control.width(), control.minimumSizeHint().width())
                self.assertGreaterEqual(control.height(), control.minimumSizeHint().height())
            option = QStyleOptionComboBox()
            option.initFrom(selector)
            option.frame = selector.hasFrame()
            option.currentText = selector.currentText()
            text_field = selector.style().subControlRect(
                QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, selector)
            self.assertGreaterEqual(text_field.width(), selector.fontMetrics().horizontalAdvance(selector.currentText()))

        positions = []
        for width in (620, 460, 410, 374, 328, 620):
            with self.subTest(width=width):
                panel.fit_width(width)
                panel.setFixedWidth(width)
                QTest.qWait(70)
                panel.fit_width(width)
                QTest.qWait(70)
                positions.append(bounds(button).left())
                verify_layout()
        self.assertGreater(max(positions), min(positions))
        self.assertEqual(positions[0], positions[-1])

    def test_free_basin_pd_queries_are_compact_fit_and_keep_reference_values(self):
        legacy = self.widget
        panel = hydrology.BasinHydrologyWidget(free_basin=True)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        panel.set_analysis(self.analysis)
        state = saved_state((41., 60., 74., 96.76, 120., 156.), input_period=25.,
                            input_precipitation=99.25)
        state['rainfall_results']['25']['statistics'] = dict(
            median_mm=95., min_mm=81., max_mm=110., stddev_mm=7.)

        def result_text(label, *, tooltip=False):
            document = QTextDocument()
            document.setHtml(label.toolTip() if tooltip else label.text())
            return document.toPlainText()

        for widget in (legacy, panel):
            widget.set_rational_precipitation_style(True)
            widget.restore(state)
        self.assertIn('Pd(T25) media = 96,76 mm', result_text(legacy.forward_label))
        self.assertRegex(result_text(legacy.forward_label), r'mediana 95(?:,00)? mm')
        self.assertIn('Máx: 110 mm · Mín: 81 mm · Desv. típ. espacial: 7 mm',
                      result_text(legacy.forward_label))
        self.assertIn('T para Pd media = 99,25 mm: 29 años', result_text(legacy.inverse_label))
        self.assertEqual(result_text(panel.forward_label), '96,76 mm')
        self.assertEqual(result_text(panel.inverse_label), 'T-CEDEX = 29 años')
        self.assertEqual(result_text(panel.forward_label, tooltip=True), '96,76 mm')
        self.assertEqual(result_text(panel.inverse_label, tooltip=True), 'T-CEDEX = 29 años')
        self.assert_regular_query_text(panel.forward_label, ('96,76',))
        self.assert_regular_query_text(panel.inverse_label)
        self.assertEqual(legacy.snapshot(), panel.snapshot())
        self.assertEqual([panel.rainfall_table.item(3, col).text() for col in (2, 3)], ['81', '110'])
        _, _, direct, inverse = hydrology._precipitation_plot_inputs(panel.plots.state)
        self.assertEqual(direct['flow'], 96.76)
        self.assertAlmostEqual(inverse['solutions'][0]['period'], 29., delta=.01)
        self.assertEqual(hydrology.estimate_precipitation_input(panel.snapshot(), 25.)['mean_mm'], 96.76)

        for group in (panel.p0_group, panel.clc2000_widget, panel.igme_hydrogeology_widget):
            group.hide()
        panel.show()
        for width in (374, 460, 620, 374):
            with self.subTest(width=width):
                panel.fit_width(width)
                panel.setFixedWidth(width)
                panel.resize(width, 1200)
                QTest.qWait(70)
                for spin, original in ((panel.period_spin, legacy.period_spin),
                                       (panel.precipitation_spin, legacy.precipitation_spin)):
                    editor = spin.lineEdit()
                    self.assertLess(spin.width(), original.width())
                    self.assertGreaterEqual(editor.width(), editor.fontMetrics().horizontalAdvance(spin.text()) + 4)
                    self.assertTrue(editor.isVisible())
                for label in (panel.forward_label, panel.inverse_label):
                    self.assertTrue(label.isVisible())
                    self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
                    bounds = QRect(label.mapTo(panel.rainfall_group, QPoint()), label.size())
                    self.assertTrue(panel.rainfall_group.rect().contains(bounds))

        state['rainfall_results']['25'].pop('statistics')
        panel.restore(state)
        forward = result_text(panel.forward_label)
        self.assertEqual(forward, '96,76 mm')
        self.assertNotRegex(forward.lower(), r'mediana|extremos|desviaci[oó]n|máx\.|mín\.')

        state['rainfall_results']['25']['statistics'] = dict(
            median_mm=95., min_mm=81., max_mm=110., stddev_mm=7.)
        state['rainfall_overrides'] = {'2': 31.2, '25': 84.6, '100': 104.5, '500': 182.}
        panel.setFixedWidth(620)
        panel.fit_width(620)
        panel.restore(state)
        self.assertRegex(result_text(panel.forward_label), r'96,76.*84,60 mm')
        self.assertRegex(result_text(panel.inverse_label), r'29.*69 años')
        self.assertEqual(result_text(panel.forward_label, tooltip=True).splitlines(),
                         ['Pd-CEDEX = 96,76 mm', 'Pd-Externo = 84,60 mm'])
        self.assertEqual(result_text(panel.inverse_label, tooltip=True).splitlines(),
                         ['T-CEDEX = 29 años', 'T-Externo = 69 años'])

    def test_free_basin_pd_plot_has_one_axis_and_clickable_right_legend(self):
        panel = hydrology.BasinHydrologyWidget(free_basin=True)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        panel.set_analysis(self.analysis)
        state = saved_state((41., 60., 74., 96.76, 120., 156.), input_period=25.,
                            rainfall_overrides={'2': 31.2, '25': 84.6, '100': 104.5, '500': 182.})
        panel.restore(state)
        self.widget.restore(state)
        for group in (panel.p0_group, panel.clc2000_widget, panel.igme_hydrogeology_widget):
            group.hide()
        panel.show()
        plot = panel.plots

        for width in (374, 460, 620):
            with self.subTest(width=width):
                panel.fit_width(width)
                panel.setFixedWidth(width)
                panel.resize(width, 1200)
                QTest.qWait(70)
                layout = plot.plot_layout()
                self.assertEqual(len(layout['axes']), 1)
                scale = plot.width() / layout['width']
                graph_right = layout['axes'][0].right() * scale
                (cedex_box, cedex), (external_box, external) = plot.legend_items()
                self.assertEqual((cedex, external), ('cedex', 'external'))
                self.assertGreater(cedex_box.left(), graph_right)
                self.assertGreater(external_box.left(), graph_right)
                self.assertAlmostEqual(cedex_box.left(), external_box.left(), delta=2)
                self.assertLessEqual(cedex_box.bottom(), external_box.top())
                self.assertTrue(plot.rect().contains(cedex_box.toAlignedRect()))
                self.assertTrue(plot.rect().contains(external_box.toAlignedRect()))

        for key, name in (('cedex', 'Pd-CEDEX'), ('external', 'Pd-Externo')):
            with self.subTest(series=key):
                box = next(box for box, series in plot.legend_items() if series == key)
                point = box.center().toPoint()
                QTest.mouseMove(plot, point)
                # X11 delivers the first enter and move after the cursor warp.
                for _ in range(50):
                    if plot.hovered_legend == key:
                        break
                    QTest.qWait(20)
                self.assertEqual(plot.hovered_legend, key)
                self.assertEqual(plot.cursor().shape(), Qt.PointingHandCursor)
                self.assertEqual(plot.toolTip(), f'Ocultar {name}')
                self.assertEqual(plot.hidden_series, set())
                QTest.mouseClick(plot, Qt.LeftButton, pos=point)
                self.assertEqual(plot.hidden_series, {key})
                self.assertEqual(plot.toolTip(), f'Mostrar {name}')
                QTest.mouseClick(plot, Qt.LeftButton, pos=point)
                self.assertEqual(plot.hidden_series, set())
        QApplication.sendEvent(plot, QEvent(QEvent.Leave))
        self.assertIsNone(plot.hovered_legend)
        self.assertEqual(plot.toolTip(), '')
        self.assertEqual(panel.snapshot(), self.widget.snapshot())
        self.assertEqual(len(self.widget.plots.plot_layout()['axes']), 2)
        self.assertEqual([chart.title for chart in plot.export_dataset()[2]], ['Pd vs. T'])
        self.assertEqual([chart.title for chart in self.widget.plots.export_dataset()[2]],
                         ['Pd vs. T', 'T vs. Pd'])

        cedex_box = next(box for box, key in plot.legend_items() if key == 'cedex')
        QTest.mouseClick(plot, Qt.LeftButton, pos=cedex_box.center().toPoint())
        self.assertEqual(plot.hidden_series, {'cedex'})
        state.pop('rainfall_overrides')
        panel.restore(state)
        self.assertEqual(len(plot.plot_layout()['axes']), 1)
        self.assertEqual(plot.legend_items(), ())
        self.assertFalse(plot.hidden_series)

    def test_pd_reciprocal_plot_axes_stay_within_T2_to_T500(self):
        from caumax_consulta.quantile_graphics import geometry, plot_curve_point
        state = saved_state((29.02, 38., 44.04, 53., 67., 84.96),
                            input_period=900., input_precipitation=140.,
                            extrapolate=True)
        prepared, known, forward, inverse = hydrology._precipitation_plot_inputs(state)
        layout = geometry(prepared, known, forward, inverse, 1100, 500,
                          period_bounds=(2., 500.))
        self.assertEqual((layout['tmin'], layout['tmax']), (2., 500.))
        self.assertEqual(layout['ticks'][1][1][-1], 500)
        self.assertLess(layout['qmax'], state['input_precipitation'])
        first = plot_curve_point(layout, 2., known[0][1], 0)
        last = plot_curve_point(layout, 500., known[-1][1], 0)
        self.assertAlmostEqual(first.x(), layout['axes'][0].left())
        self.assertAlmostEqual(last.x(), layout['axes'][0].right())
        inverse_first = plot_curve_point(layout, 2., known[0][1], 1)
        inverse_last = plot_curve_point(layout, 500., known[-1][1], 1)
        self.assertAlmostEqual(inverse_first.y(), layout['axes'][1].bottom())
        self.assertAlmostEqual(inverse_last.y(), layout['axes'][1].top())
        image = QImage.fromData(hydrology.render_precipitation_plots(
            state, width=1100, height=500))
        self.assertEqual((image.width(), image.height()), (1100, 500))

    def test_pd_pair_and_controls_fit_narrow_width_and_expand_again(self):
        from caumax_consulta.quantile_graphics import geometry, plot_curve_point

        original_font = self.app.font()
        desktop_font = QFont(original_font)
        desktop_font.setPixelSize(12)
        self.app.setFont(desktop_font)
        try:
            panel = hydrology.BasinHydrologyWidget()
            panel.setFont(desktop_font)
        finally:
            self.app.setFont(original_font)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        panel.set_analysis(self.analysis)
        state = saved_state((42, 55, 61, 73, 92, 111), input_period=100.)
        for result in state['rainfall_results'].values():
            mean = result['mean_mm']
            result['statistics'] = dict(median_mm=mean, min_mm=mean-2, max_mm=mean+2, stddev_mm=1)
        panel.restore(state)
        panel.show()
        self.assertEqual(panel.pd_clip_button.text(), 'Recorte capa Pd-T')
        self.assertEqual(panel.po_ramp_button.text(), 'Rampa')
        self.assertEqual(panel.pd_ramp_button.text(), 'Rampa')
        selector = panel.pd_period_combo
        self.assertEqual([(selector.itemText(index), selector.itemData(index))
                          for index in range(selector.count())],
                         [(f'{period} años', period) for period in PERIODS])
        self.assertEqual(panel.selected_pd_period(), 100)
        selector.setCurrentIndex(selector.findData(500))
        view_buffer, edit = panel.pd_buffer_check, panel.pd_edit_button
        observed_sizes = []
        for width in (324, 374, 850, 374):
            with self.subTest(width=width):
                panel.fit_width(width)
                panel.setFixedWidth(width)
                QTest.qWait(70)
                panel.fit_width(width)
                QTest.qWait(70)
                for button in (panel.po_miteco_edit_button, panel.pd_edit_button):
                    self.assertFalse(button.icon().pixmap(button.iconSize()).isNull())
                    self.assertLessEqual(button.minimumSizeHint().width(), button.width())
                self.assertEqual(panel.selected_pd_period(), 500)
                option = QStyleOptionComboBox()
                option.initFrom(selector)
                option.frame = selector.hasFrame()
                option.currentText = selector.currentText()
                text_field = selector.style().subControlRect(
                    QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, selector)
                arrow = selector.style().subControlRect(
                    QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxArrow, selector)
                text_width = selector.fontMetrics().horizontalAdvance(selector.currentText())
                self.assertGreaterEqual(text_field.width(), text_width)
                self.assertLessEqual(text_field.width() - text_width, 4)
                self.assertGreater(arrow.width(), 0)
                self.assertLess(text_field.right(), arrow.right())
                self.assertIs(view_buffer.parentWidget(), edit.parentWidget())
                self.assertEqual(edit.x() - view_buffer.geometry().right() - 1,
                                 edit.parentWidget().layout().spacing())
                self.assertLessEqual(abs(edit.geometry().center().y()
                                         - view_buffer.geometry().center().y()), 1)
                if width < 400:
                    self.assertGreater(panel._pd_rows.count(), 1)
                plot = panel.plots
                graph_width, graph_height = plot._render_size()
                inputs = hydrology._precipitation_plot_inputs(plot.state)
                bounds = geometry(*inputs, graph_width, graph_height, plot.font().family(),
                                  fit_height=True, period_bounds=(2., 500.), responsive_pair=True)
                left, right = bounds['axes']
                self.assertFalse(bounds['stacked'])
                self.assertEqual(left.top(), right.top())
                self.assertLess(left.right(), right.left())
                self.assertLess(right.right(), graph_width)
                self.assertEqual(bounds['height'], graph_height)
                observed_sizes.append((graph_width, graph_height, bounds['font'].pixelSize()))

                table = panel.rainfall_table
                self.assertLess(table.geometry().bottom(), panel._query_layout.geometry().top())
                self.assertLess(panel._pd_rows.geometry().bottom(), panel.method_label.geometry().top())
                for button in panel._pd_buttons:
                    self.assertGreaterEqual(button.height(), button.minimumSizeHint().height())
                self.assertGreaterEqual(table.columnWidth(4),
                    table.fontMetrics().horizontalAdvance('100,00') + 6)
                self.assertGreaterEqual(table.columnWidth(0),
                    table.fontMetrics().horizontalAdvance('500') + 6)
                self.assertEqual(sum(table.columnWidth(i) for i in range(table.columnCount())),
                                 table.viewport().width())
                for graph_index in (0, 1):
                    plot.selected = None
                    QTest.mouseClick(plot, Qt.LeftButton,
                                     pos=plot_curve_point(bounds, 100, 92, graph_index).toPoint())
                    self.assertIsNotNone(plot.selected)
                    self.assertAlmostEqual(plot.selected[1], 92, delta=1)
        narrow, compact, wide, compact_again = observed_sizes
        self.assertEqual(compact, compact_again)
        for small, large in zip(narrow, wide):
            self.assertLess(small, large)

    def test_pd_axes_are_independent_of_extrapolated_queries(self):
        from caumax_consulta.quantile_graphics import geometry
        states = [
            saved_state((29.02, 38., 44.04, 53., 67., 84.96),
                        input_period=100., input_precipitation=67., extrapolate=False),
            saved_state((29.02, 38., 44.04, 53., 67., 84.96),
                        input_period=2500., input_precipitation=1000., extrapolate=True),
        ]
        layouts = []
        for state in states:
            prepared, known, forward, inverse = hydrology._precipitation_plot_inputs(state)
            layouts.append(geometry(prepared, known, forward, inverse, 1000, 500,
                                    period_bounds=(2., 500.)))
        self.assertEqual(
            [(layout['tmin'], layout['tmax'], layout['qmax']) for layout in layouts],
            [(2., 500., layouts[0]['qmax'])] * 2)

    def test_actual_pngs_render_empty_single_full_and_plateau_without_panel_fill(self):
        variants = {
            "empty": {},
            "single": {"10": result(20)},
            "full": saved_state()["rainfall_results"],
            "plateau": saved_state((0, 10, 20, 20, 20, 50))["rainfall_results"],
        }
        for label, rainfall in variants.items():
            with self.subTest(label=label):
                state = saved_state(rainfall_results=rainfall)
                with patch.object(gdal, "Open", side_effect=AssertionError("PNG source read")):
                    png = hydrology.render_precipitation_plots(state, width=1100, height=500)
                self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
                image = QImage.fromData(png)
                self.assertFalse(image.isNull())
                self.assertEqual((image.width(), image.height()), (1100, 500))
                # Each panel must contain rendered axes, labels or data; avoid
                # tying this check to the renderer's exact margin in pixels.
                for left, right in ((60, 500), (610, 1060)):
                    painted = sum(image.pixelColor(x, y).name() != "#ffffff"
                                  for x in range(left, right, 5)
                                  for y in range(65, 400, 5))
                    self.assertGreater(painted, 50)
                blue = pixels = 0
                for x in range(640, 1040, 8):
                    for y in range(85, 375, 8):
                        color = image.pixelColor(x, y)
                        pixels += 1
                        blue += color.blue() > 130 and color.red() < 60 and color.green() < 160
                self.assertLess(blue / pixels, 0.15)


if __name__ == "__main__":
    unittest.main()

