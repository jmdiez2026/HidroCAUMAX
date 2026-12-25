"""Linked morphology preview and opt-in interpretation with a local network double."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QDialog, QPushButton

from test_ai_analysis import FakeManager, FakeReply, response
from caumax_consulta import ai_analysis
from caumax_consulta.basin_morphology import _distribution
from caumax_consulta.morphology_ai import MorphologyAI, summary
from caumax_consulta.pfafstetter import METRICS, MODE, Official


class MorphologyAITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)

    def setUp(self):
        self.manager = FakeManager(FakeReply())
        mock = patch.object(ai_analysis, 'QgsNetworkAccessManager', SimpleNamespace(instance=lambda: self.manager))
        mock.start()
        self.addCleanup(mock.stop)
        ai_analysis._CACHE.clear()
        ai_analysis._NEXT_REQUEST_AT = 0.
        self.addCleanup(ai_analysis._CACHE.clear)
        self.addCleanup(setattr, ai_analysis, '_NEXT_REQUEST_AT', 0.)
        d = self.d = QDialog()
        self.addCleanup(d.deleteLater)
        d.ai = QPushButton()
        d.mode = QComboBox()
        d.mode.addItems(['Altitud','TRI de Riley','Pendiente D8','Dimensiones','Hipsometría',MODE])
        d.relative = QCheckBox()
        d.plot_metric = QComboBox()
        d.plot_metric.addItems(['% válido','Área (ha)','Anchura (m)',*METRICS])
        d.selected = 0
        d.dimension_row = -1
        d.contours = SimpleNamespace(interval=2.5)
        d.analysis = SimpleNamespace(cell_width=2., cell_height=2., touches_boundary=True,
            diagnostics=dict(hypsometric_curve=dict(fraction=[0.,.5,1.], elevation_m=[744.,741.,740.]),
                             location='SECRET'), values=dict(hypsometric=.45, private='SECRET'))
        official = Official(principal='SECRET',notice='SECRET',rows=(
            SimpleNamespace(name='Río SECRET',river='A123465',code='M874542',area_km2=3.25,
                            inside_m2=12.,length_m=3.75,outlet=True),
            SimpleNamespace(name='SECRET',river='A678052',code='M148577',area_km2=None,
                            inside_m2=4.,length_m=0.,outlet=False)))
        d.data = SimpleNamespace(area=16., note='SECRET', official=official,
            dimensions=[('Longitud desde el cierre','m',4.,'SECRET')],
            sections=[(2.,3.,(345678,987654),(345679,987655))], outlet=(345678,987654))
        d.field = _distribution('Altitud','m',np.array([[740.,741.],[741.,744.]]),
                                np.ones((2,2),bool),None,4.,1,width=2.)
        self.ai = MorphologyAI(d)
        self.addCleanup(self.ai.stop)

    def test_summaries_exclude_coordinates_and_private_details(self):
        d = self.d
        for mode, metric, expected in (
                ('Altitud','% válido','75 % del área válida'),
                ('TRI de Riley','Área (ha)','2 intervalos · amplitud 2 m'),
                ('Pendiente D8','Área (ha)','740 a 742 %'),
                ('Dimensiones','Anchura (m)','anchura 3 m'),
                (MODE,METRICS[0],'Selección · Fila 1 · contiene el cierre'),
                ('Hipsometría','', 'Selección · 0 % de superficie acumulada por encima de 744 m')):
            with self.subTest(mode=mode):
                d.mode.setCurrentText(mode)
                d.plot_metric.setCurrentText(metric)
                d.field.name = mode
                if mode == 'Pendiente D8':
                    d.field.unit = '%'
                text = summary(d)
                self.assertIn(expected, text)
                self.assertIn(metric, text)
                self.assertIn('2,5 m', text)
                for secret in ('345678','987654','SECRET'):
                    self.assertNotIn(secret, text)
        d.mode.setCurrentText('Dimensiones')
        d.dimension_row, d.selected = 0, -1
        self.assertIn('Selección · Longitud desde el cierre', summary(d))

    def test_pfafstetter_summary_only_includes_numeric_measurements_and_row_numbers(self):
        d = self.d
        d.mode.setCurrentText(MODE)
        d.field = None
        for metric in METRICS:
            d.plot_metric.setCurrentText(metric)
            text = summary(d)
            self.assertIn(metric,text)
            self.assertIn('malla D8',text)
            self.assertIn('cobertura 100 % · longitud interior total 3,75 m',text)
            self.assertIn('área oficial 3,25 km²',text)
            self.assertIn('área interior 12 m² (0,0012 ha)',text)
            self.assertIn('75 % de la cuenca analizada',text)
            self.assertIn('cauce interior 3,75 m',text)
            self.assertIn('Fila 2 · área interior 4 m²',text)
            self.assertIn('cauce interior 0 m',text)
        d.selected = 1
        self.ai.show()
        self.assertEqual(self.manager.requests, [])
        self.ai.send.click()
        self.app.processEvents()
        payload = json.loads(self.manager.requests[0][1])
        self.assertIn('Selección · Fila 2',payload['messages'][1]['content'])
        for secret in ('SECRET','A123465','M874542','A678052','M148577','345678','987654'):
            self.assertNotIn(secret,json.dumps(payload))

    def test_no_pfafstetter_measurements_disables_submission(self):
        d = self.d
        d.mode.setCurrentText(MODE)
        d.plot_metric.setCurrentText(METRICS[0])
        self.ai.show()
        for missing in (None,Official(principal='SECRET')):
            d.data.official = missing
            self.ai.reset()
            self.assertFalse(self.ai.send.isEnabled())
            self.assertFalse(self.ai.preview.toPlainText())
            self.assertTrue(self.ai.status.text())
        self.assertEqual(self.manager.requests,[])

    def test_many_pfafstetter_rows_still_include_the_selected_small_subbasin(self):
        d = self.d
        d.mode.setCurrentText(MODE)
        d.plot_metric.setCurrentText(METRICS[0])
        one,two = d.data.official.rows
        d.data.official.rows = (one,)*100+(two,)
        d.data.area = 1204.
        d.selected = 100
        text = summary(d)
        self.assertIn('Selección · Fila 101 · área interior 4 m²',text)
        self.assertLess(len(text.splitlines()),25)

    def test_consent_exact_preview_and_invalidation(self):
        ai = self.ai
        ai.show()
        self.app.processEvents()
        self.assertEqual(self.manager.requests, [])
        ai.send.click()
        self.app.processEvents()
        payload = json.loads(self.manager.requests[0][1])
        self.assertEqual(payload['messages'][1]['content'], ai.preview.toPlainText())
        self.assertTrue(payload['private'])
        self.manager.reply.buffer.extend(response(json.dumps(
            dict(interpretacion='Una franja ocupa la mayor superficie.', comprobacion='Verifica la cobertura.'))))
        self.manager.reply.finished.emit()
        self.assertIn('Verifica la cobertura.', ai.answer.toPlainText())
        self.d.selected = 1
        ai.reset()
        self.assertIn('Selección · 742 a 744 m', ai.preview.toPlainText())
        self.assertFalse(ai.answer.toPlainText())
        self.assertEqual(len(self.manager.requests), 1)
        self.d.ai.setEnabled(False)
        ai.reset()
        self.assertFalse(ai.send.isEnabled())
        self.assertFalse(ai.preview.toPlainText())

    def test_long_histogram_keeps_exact_selection_in_a_short_preview(self):
        x = np.arange(4096, dtype=float).reshape(64, 64) + .5
        self.d.field = _distribution('Altitud','m',x,np.isfinite(x),None,4.,1,width=1.)
        self.d.data.area = float(x.size*4)
        self.d.selected = 4002
        text = summary(self.d)
        self.assertIn('Selección · 4002 a 4003 m · 4 m²', text)
        self.assertIn('por grupos de intervalos', text)
        self.assertLess(len(text.splitlines()), 25)

    def test_reselection_and_close_cancel_inflight_requests(self):
        for cancel in (self.ai.reset, self.ai.close, self.ai.stop):
            self.ai.show()
            ai_analysis._NEXT_REQUEST_AT = 0.
            reply = self.manager.reply = FakeReply()
            self.ai.send.click()
            self.app.processEvents()
            self.assertIsNotNone(self.ai.request)
            cancel()
            self.assertTrue(reply.aborted)
            self.assertIsNone(self.ai.request)
            reply.finished.emit()
            self.assertFalse(self.ai.answer.toPlainText())

    def test_bad_reply_preserves_local_results(self):
        self.ai.show()
        self.ai.send.click()
        self.app.processEvents()
        self.manager.reply.buffer.extend(response('{"interpretacion":"incompleta"}'))
        self.manager.reply.finished.emit()
        self.assertIn('incompleta', self.ai.status.text())
        self.assertFalse(self.ai.answer.toPlainText())
        self.assertEqual(self.ai.preview.toPlainText(), summary(self.d))
