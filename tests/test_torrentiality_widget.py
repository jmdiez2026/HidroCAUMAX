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
        self.assertTrue(widget.k_factor_label.wordWrap())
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

    def test_actions_and_buffer_emit_k_signals_and_