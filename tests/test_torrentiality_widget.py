"""Shared IC-5.2/SNCZI K section, independent of the P₀/Pd state schema."""

import copy
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPoint, Qt
from qgis.PyQt.QtGui import QFont, QPalette
from qgis.PyQt.QtTest import QSignalSpy
from qgis.core import QgsApplication

from caumax_consulta import basin_hydrology_widget as hydrology


def result(mean=9.125):
    return dict(mean=mean, source_path='/source/I1_Id.tif', status='ok',
                basin_area_m2=1000., covered_area_m2=1000., valid_area_m2=1000.,
                coverage_fraction=1., valid_fraction=1., pixel_count=4, notes=[])


class TorrentialityWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        identity = patch.object(hydrology, '_fingerprint', side_effect=lambda a: a.fingerprint)
        identity.start()
        self.addCleanup(identity.stop)
        self.analysis = SimpleNamespace(fingerprint='a' * 64, area_m2=1000.)
        self.widget = hydrology.BasinHydrologyWidget()
        self.widget.set_analysis(self.analysis)

    def tearDown(self):
        self.widget.close()
        sip.delete(self.widget)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def test_section_is_below_the_two_rainfall_plots_with_requested_labels(self):
        widget = self.widget
        layout = widget.rainfall_group.layout()
        chart_index = layout.indexOf(widget.precipitation_export)
        self.assertGreaterEqual(chart_index, 0)
        self.assertEqual(layout.indexOf(widget.k_group), chart_index + 1)
        self.assertTrue(widget.rainfall_group.isAncestorOf(widget.k_group))
        self.assertEqual(widget.k_title_label.text(), 'Torrencialidad de la lluvia (CEDEX, 500x500m)')
        self.assertTrue(widget.k_title_label.font().bold())
        self.assertEqual(widget.k_factor_label.text(), 'Factor de Torrencialidad (K) [I1/Id] =')
        self.assertFalse(widget.k_factor_label.wordWrap())
        self.assertEqual(widget.k_clip_button.text(), 'Recortar capa K')
        self.assertEqual(widget.k_export_button.text(), 'Exportar capa K')
        self.assertEqual(widget.k_edit_button.text(), 'Editar ráster')
        self.assertEqual(widget.k_buffer_check.text(), 'Buffer')
        for button in (widget.k_clip_button, widget.k_export_button, widget.k_edit_button):
            self.assertFalse(button.icon().isNull())
        self.assertEqual(widget.k_value_label.text(), '—')

    def test_mean_is_red_bold_and_has_two_decimals_without_altering_hydrology_state(self):
        widget = self.widget
        state = copy.deepcopy(widget.snapshot())
        record = result(9.1)
        before = copy.deepcopy(record)
        widget.set_torrentiality_result(record)
        widget.k_value_label.ensurePolished()
        self.assertEqual(widget.k_value_label.text(), '9,10')
        self.assertTrue(widget.k_value_label.font().bold())
        self.assertEqual(widget.k_value_label.palette().color(QPalette.WindowText).name(), '#c00000')
        self.assertEqual(widget.k_value_label.toolTip(), '/source/I1_Id.tif')
        self.assertTrue(widget.k_status_label.isHidden())
        self.assertEqual(record, before)
        self.assertEqual(widget.snapshot(), state)
        self.assertNotIn('k_result', widget.snapshot())
        widget.set_torrentiality_result(result(9.126))
        self.assertEqual(widget.k_value_label.text(), '9,13')

    def test_empty_pending_error_or_invalid_data_never_keeps_previous_mean(self):
        widget = self.widget
        cases = ((None, ''), (None, 'Calculando torrencialidad…'),
                 (None, 'No se pudo leer la capa K.'),
                 (dict(result(), mean=float('nan')), ''),
                 (dict(result(), mean=0), ''),
                 (dict(result(), valid_area_m2=0), ''),
                 (dict(result(), status='unavailable'), ''))
        for record, status in cases:
            with self.subTest(record=record, status=status):
                widget.set_torrentiality_result(result(9.5))
                self.assertEqual(widget.k_value_label.text(), '9,50')
                widget.set_torrentiality_result(record, status=status)
                self.assertEqual(widget.k_value_label.text(), '—')
                self.assertEqual(widget.k_value_label.toolTip(), '')
                self.assertTrue(widget.k_status_label.text())
                if status:
                    self.assertEqual(widget.k_status_label.text(), status)
        widget.set_torrentiality_result(dict(result(), status='partial'))
        self.assertEqual(widget.k_value_label.text(), '9,12')
        self.assertIn('parcial', widget.k_status_label.text())

    def test_actions_and_buffer_emit_k_signals_and_obey_busy_clipping_states(self):
        widget = self.widget
        clip = QSignalSpy(widget.k_clip_requested)
        export = QSignalSpy(widget.k_export_requested)
        edit = QSignalSpy(widget.k_edit_requested)
        buffer = QSignalSpy(widget.buffer_changed)
        controls = (widget.k_clip_button, widget.k_export_button,
                    widget.k_edit_button, widget.k_buffer_check)
        self.assertTrue(all(not control.isEnabled() for control in controls))
        widget.set_k_clip_available(True)
        self.assertTrue(widget.k_clip_button.isEnabled())
        self.assertFalse(widget.k_export_button.isEnabled())
        widget.set_k_clip_export_available(True)
        self.assertTrue(widget.k_export_button.isEnabled())
        self.assertTrue(widget.k_edit_button.isEnabled())
        self.assertFalse(widget.k_buffer_check.isEnabled())
        widget.set_clip_buffer_available('k', True, visible=True)
        self.assertTrue(widget.buffer_visible('k'))
        self.assertEqual(len(buffer), 0)
        for control in controls:
            control.click()
        self.assertEqual(list(clip), [[]])
        self.assertEqual(list(export), [[]])
        self.assertEqual(list(edit), [[]])
        self.assertEqual(list(buffer), [['k', False]])
        self.assertFalse(widget.buffer_visible('k'))
        for active in (True, False):
            widget.set_k_clipping(active)
            self.assertTrue(all(control.isEnabled() != active for control in controls))
        for active in (True, False):
            widget.set_busy(active)
            self.assertTrue(all(control.isEnabled() != active for control in controls))
        widget.set_k_clip_available(False)
        self.assertFalse(widget.k_clip_button.isEnabled())
        self.assertTrue(widget.k_export_button.isEnabled())

    def test_new_basin_clears_value_and_crop_readiness_but_same_basin_keeps_them(self):
        widget = self.widget
        widget.set_torrentiality_result(result())
        widget.set_k_clip_available(True)
        widget.set_k_clip_export_available(True)
        widget.set_clip_buffer_available('k', True, visible=True)
        widget.set_analysis(self.analysis)
        self.assertEqual(widget.k_value_label.text(), '9,12')
        widget.set_analysis(SimpleNamespace(fingerprint='b' * 64, area_m2=1000.))
        self.assertEqual(widget.k_value_label.text(), '—')
        self.assertFalse(widget.k_clip_button.isEnabled())
        self.assertFalse(widget.k_export_button.isEnabled())
        self.assertFalse(widget.buffer_visible('k'))
        widget.set_torrentiality_result(result())
        widget.set_analysis(None)
        self.assertEqual(widget.k_value_label.text(), '—')

    def test_k_controls_reflow_at_narrow_width_without_truncating_labels(self):
        widget = self.widget
        widget.set_torrentiality_result(result())
        # Isolate this shared section from unrelated fixed-width legacy widgets
        # while exercising the same fit_width path used by both basin dialogs.
        for other in (widget.p0_group, widget.clc2000_widget, widget.igme_hydrogeology_widget):
            other.hide()
        for other in (widget.rainfall_table, widget.precipitation_export):
            other.hide()
        for width in (360, 800, 360):
            widget.fit_width(width)
            widget.resize(width, 1200)
            widget.show()
            for _ in range(3):
                self.app.processEvents()
            widget.fit_width(width)
            self.app.processEvents()
            row_count = widget._k_rows.count()
            self.assertGreater(row_count, 1) if width == 360 else self.assertEqual(row_count, 1)
            for button in (widget.k_clip_button, widget.k_export_button, widget.k_edit_button):
                self.assertGreaterEqual(button.width(), button.sizeHint().width())
                point = button.mapTo(widget.k_group, QPoint())
                self.assertGreaterEqual(point.x(), 0)
                self.assertLessEqual(point.x() + button.width(), width)
                self.assertTrue(button.isVisible())
            self.assertEqual(widget.k_value_label.text(), '9,12')

    def test_k_remains_visible_when_legacy_SNCZI_content_is_wider_than_the_viewport(self):
        widget = self.widget
        widget.setFont(QFont('DejaVu Sans', 12))
        widget.set_torrentiality_result(result())
        for other in (widget.p0_group, widget.clc2000_widget, widget.igme_hydrogeology_widget):
            other.hide()
        widget.resize(705, 1600)
        widget.show()
        self.app.processEvents()
        # This is the usable visible width supplied by BasinDialog, while its
        # existing SNCZI content may require a wider horizontal scroll area.
        for visible_width in (330, 600, 330):
            with self.subTest(visible_width=visible_width):
                widget.fit_width(visible_width)
                for _ in range(3):
                    self.app.processEvents()
                group = widget.k_group
                self.assertLessEqual(group.width(), visible_width)
                self.assertGreaterEqual(group.height(), group.heightForWidth(group.width()))
                for control in (widget.k_result_row, widget.k_clip_button, widget.k_export_button,
                                widget.k_buffer_check, widget.k_edit_button):
                    self.assertLessEqual(control.mapTo(group, control.rect().bottomRight()).x(),
                                         group.rect().right(), control.objectName())
                for button in (widget.k_clip_button, widget.k_export_button, widget.k_edit_button):
                    self.assertGreaterEqual(button.width(), button.sizeHint().width())
                    self.assertGreaterEqual(button.height(), button.minimumSizeHint().height())

    def test_complete_K_label_equals_and_dynamic_value_stay_on_one_line_at_670_and_400_pixels(self):
        widget = self.widget
        for other in (widget.p0_group, widget.clc2000_widget, widget.igme_hydrogeology_widget,
                      widget.rainfall_table, widget.precipitation_export):
            other.hide()
        for point_size in (9, 12):
            widget.setFont(QFont('DejaVu Sans', point_size))
            for width in (670, 400, 670):
                with self.subTest(point_size=point_size, width=width):
                    widget.set_torrentiality_result(result(10.))
                    widget.fit_width(width)
                    widget.resize(width, 1200)
                    widget.show()
                    for _ in range(5):
                        self.app.processEvents()
                    row = widget.k_result_row
                    factor, value = widget.k_factor_label, widget.k_value_label
                    self.assertFalse(factor.wordWrap())
                    self.assertFalse(value.wordWrap())
                    self.assertEqual(factor.text(), 'Factor de Torrencialidad (K) [I1/Id] =')
                    self.assertEqual(value.text(), '10,00')
                    self.assertGreaterEqual(factor.width(), factor.sizeHint().width())
                    self.assertGreaterEqual(value.width(), value.sizeHint().width())
                    self.assertLessEqual(abs(factor.geometry().center().y() - value.geometry().center().y()), 1)
                    self.assertLessEqual(factor.height(), factor.sizeHint().height())
                    self.assertGreater(value.geometry().left(), factor.geometry().right())
                    self.assertLessEqual(row.width(), width)
                    if width == 670:
                        self.assertEqual(row.horizontalScrollBar().maximum(), 0)
                    elif row.widget().minimumWidth() > row.viewport().width():
                        self.assertGreater(row.horizontalScrollBar().maximum(), 0)
                        row.horizontalScrollBar().setValue(row.horizontalScrollBar().maximum())
                        self.assertLessEqual(value.mapTo(row.viewport(), value.rect().bottomRight()).x(),
                                             row.viewport().rect().right())


if __name__ == '__main__':
    unittest.main()
