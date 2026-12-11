"""Shared R presentation and controls without changing the P₀/Pd state."""

import copy
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QPoint
from qgis.PyQt.QtGui import QFont, QPalette
from qgis.PyQt.QtTest import QSignalSpy
from qgis.core import QgsApplication

from caumax_consulta import basin_hydrology_widget as hydrology


def result(mean=115.123456789):
    return dict(mean=mean, minimum=72.123456789, maximum=181.987654321, stddev=26.345678912,
                source_path='/source/factor_r.tif', source_units='unidades de la fuente',
                source_label='Fuente oficial R', status='ok', basin_area_m2=1000.,
                covered_area_m2=1000., valid_area_m2=1000., coverage_fraction=1.,
                valid_fraction=1., pixel_count=4, notes=[])


class ErosivityWidgetTests(unittest.TestCase):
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

    def test_section_is_below_K_in_both_presentation_modes_with_requested_controls(self):
        widget = self.widget
        for rational in (True, False):
            with self.subTest(rational=rational):
                widget.set_rational_precipitation_style(rational)
                layout = widget.rainfall_group.layout()
                self.assertEqual(layout.indexOf(widget.r_group), layout.indexOf(widget.k_group) + 1)
                self.assertEqual(widget.r_title_label.text(), 'Erosividad de la lluvia: Factor R - USLE (MITECO · INES, 25x25m)')
                self.assertTrue(widget.r_title_label.font().bold())
                self.assertEqual(widget.r_factor_label.text(), 'Factor R medio =')
                self.assertEqual(widget.r_clip_button.text(), 'Recortar capa R')
                self.assertEqual(widget.r_export_button.text(), 'Exportar capa R')
                self.assertEqual(widget.r_edit_button.text(), 'Editar Raster')
                self.assertEqual(widget.r_buffer_check.text(), 'Buffer')
                for button in (widget.r_clip_button, widget.r_export_button, widget.r_edit_button):
                    self.assertFalse(button.icon().isNull())

    def test_mean_statistics_units_and_source_keep_internal_precision_and_hydrology_unchanged(self):
        widget = self.widget
        state = copy.deepcopy(widget.snapshot())
        record = result()
        before = copy.deepcopy(record)
        widget.set_erosivity_result(record)
        widget.r_value_label.ensurePolished()
        self.assertEqual(widget.r_value_label.text(), '115,12')
        self.assertTrue(widget.r_value_label.font().bold())
        self.assertEqual(widget.r_value_label.palette().color(QPalette.WindowText).name(), '#c00000')
        self.assertEqual(widget.r_value_label.toolTip(), record['source_path'])
        self.assertEqual(widget.r_stats_label.text(), 'Máximo: 181,99 · Mínimo: 72,12 · Desv. típica: 26,35')
        self.assertEqual(widget.r_units_label.text(), 'Unidades: unidades de la fuente')
        self.assertEqual(widget.r_source_label.text(), 'Fuente: Fuente oficial R')
        self.assertTrue(widget.r_status_label.isHidden())
        self.assertEqual(widget._r_result, before)
        record['mean'] = 999.
        self.assertEqual(widget._r_result, before)
        self.assertEqual(widget.snapshot(), state)
        self.assertNotIn('r_result', widget.snapshot())

    def test_pending_errors_and_invalid_mean_clear_every_previous_R_value(self):
        widget = self.widget
        cases = ((None, ''), (None, 'Calculando R…'), (None, 'No se pudo leer la capa R.'),
                 (dict(result(), mean=float('nan')), ''), (dict(result(), mean=-1), ''),
                 (dict(result(), valid_area_m2=0), ''), (dict(result(), status='unavailable'), ''))
        for record, status in cases:
            with self.subTest(record=record, status=status):
                widget.set_erosivity_result(result())
                widget.set_erosivity_result(record, status=status)
                self.assertEqual(widget.r_value_label.text(), '—')
                self.assertEqual(widget.r_stats_label.text(), 'Máximo: — · Mínimo: — · Desv. típica: —')
                self.assertTrue(widget.r_units_label.isHidden())
                self.assertTrue(widget.r_source_lab