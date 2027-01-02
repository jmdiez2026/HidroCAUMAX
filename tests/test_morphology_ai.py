"""Automatic morphology interpretation with a local network double."""
import json
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.core import QgsApplication
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QDialog, QVBoxLayout, QWidget

from test_ai_analysis import FakeManager, FakeReply, response
from caumax_consulta import ai_analysis, morphology_ai
from caumax_consulta.basin_morphology import _distribution
from caumax_consulta.basin_runoff_interpretation import BasinRunoffInterpretation
from caumax_consulta.hypsometry_data import build_hypsometric_curve
from caumax_consulta.hypsometry_interpretation import HypsometryInterpretation, _shape_reading
from caumax_consulta.morphology_ai import MorphologyAI, summary
from caumax_consulta.pfafstetter import METRICS, MODE, Official


class _ViewerFixture(QDialog):
    @property
    def mode_key(self):
        return self.mode.currentData()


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
        debounce = patch.object(morphology_ai, '_DEBOUNCE_MS', 20)
        debounce.start()
        self.addCleanup(debounce.stop)
        d = self.d = _ViewerFixture()
        self.addCleanup(d.deleteLater)
        d.mode = QComboBox()
        for mode in ('Altitud', 'TRI de Riley', 'Pendiente D8', 'Dimensiones', 'Hipsometría', MODE):
            d.mode.addItem(mode, mode)
        d.relative = QCheckBox()
        d.plot_metric = QComboBox()
        d.plot_metric.addItems(['% válido','Área (ha)','Anchura (m)',*METRICS])
        d.selected = 0
        d.dimension_row = -1
        d.statistics = (('Mediana', 741., 'm'), ('Percentil 90', 744., 'm'),
                        ('Percentil 25', 740., 'm'), ('SECRET', 345678., 'm'),
                        ('Media', 987654., 'SECRET'), ('Máximo', float('nan'), 'm'))
        d._active_terrain_resolution = lambda: 5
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
        results = QWidget(d)
        QVBoxLayout(d).addWidget(results)
        QVBoxLayout(results).addWidget(self.ai.panel)
        d.show()

    def wait(self, predicate):
        for _ in range(160):
            if predicate():
                return
            QTest.qWait(10)
        self.fail(self.ai.status.text())

    def test_runoff_uses_current_basin_metrics_and_discards_late_answers(self):
        panel = BasinRunoffInterpretation(self.d)
        self.addCleanup(panel.stop)
        first = SimpleNamespace(values=dict(area_km2=60.68, elongation_ratio=.61, tc_h=4.32, tc_10_85_h=3.79),
                                cell_width=100., cell_height=100., dem_path='/private/SECRET.tif')
        panel.suspend(True)
        panel.reset(first)
        QTest.qWait(30)
        self.assertEqual(self.manager.requests, [])
        panel.suspend(False)
        self.wait(lambda: len(self.manager.requests) == 1)
        payload = json.loads(self.manager.requests[0][1])
        summary = json.loads(payload['messages'][1]['content'])
        self.assertIn(dict(parameter='Área de la cuenca · A (km²)', value=60.68, unit='km²'), summary['parameters'])
        self.assertEqual(set(summary), {'parameters'})
        self.assertNotIn('SECRET', json.dumps(payload))
        self.assertTrue(panel.isFlat())
        self.assertNotIn('L de 4,32 h y L10-85 de 3,79 h', panel.answer.text())
        self.assertNotIn('\n', panel.answer.text())

        reply = self.manager.reply
        current = SimpleNamespace(values=dict(area_km2=2.8, tc_h=1.09, tc_10_85_h=.90), cell_width=25., cell_height=25.)
        panel.reset(current)
        self.assertTrue(reply.aborted)
        reply.finished.emit()
        self.assertNotIn('60,68', panel.answer.text())
        self.assertNotIn('Con un tiempo de concentración L de ', panel.answer.text())
        self.assertNotIn('Lectura local ·', panel.answer.text())
        self.manager.reply = FakeReply()
        ai_analysis._NEXT_REQUEST_AT = 0.
        self.wait(lambda: len(self.manager.requests) == 2)
        with self.assertRaises(ValueError):
            panel._request._interpret(json.dumps({'interpretacion': 'Lluvias intensas\nTexto de ejemplo.'}), False)
        self.manager.reply.buffer.extend(response(json.dumps(dict(
            interpretacion='El área es de 2.8 km² y la malla tiene 4.476 celdas.\n\n'
                           'La pendiente D8 de 42.31 % describe las laderas y el índice hipsométrico es 0.368.'))))
        self.manager.reply.finished.emit()
        self.assertEqual(panel.answer.text(), 'El área es de 2,8 km² y la malla tiene 4.476 celdas. '
                         'La pendiente D8 de 42,31 % describe las laderas y el índice hipsométrico es 0,368.')

    def test_hypsometry_reads_ordered_altitudes_and_rejects_recommended_checks(self):
        panel = HypsometryInterpretation(self.d)
        self.addCleanup(panel.stop)
        analysis = SimpleNamespace(
            values=dict(zmin_m=502., zmax_m=1802., zmean_m=980.4, zmedian_m=960., hypsometric=.368),
            diagnostics=dict(hypsometric_curve=dict(
                fraction=[0., .1, .25, .5, .75, 1.], elevation_m=[1802., 1356., 1204., 960., 737., 502.],
                area_km2=59.97, valid_count=95947), source='SECRET'), dem_path='SECRET.tif')
        panel.reset(analysis)
        local_text = panel.answer.text()
        self.assertEqual(len(local_text.splitlines()), 3)
        self.assertNotIn('\n\n', local_text)
        self.assertTrue(local_text.startswith(
            'Altitud media 980,4 m · Altitud mediana 960 m · Mínimo 502 m · Máximo 1802 m'
            ' · Percentil 90 1356 m · Percentil 25 737 m'))
        self.assertNotIn('El rango de elevaciones', local_text)
        self.assertIn('La integral hipsométrica es 0,368.', local_text)
        self.assertIn('Cuenca de transición con tendencia aluvial', local_text)
        self.assertNotIn('separa las dos mitades', local_text)
        self.assertNotIn('tercio central del desnivel', local_text)
        self.assertNotIn('El intervalo entre los percentiles', local_text)
        self.wait(lambda: len(self.manager.requests) == 1)
        payload = json.loads(self.manager.requests[0][1])
        summary = json.loads(payload['messages'][1]['content'])
        self.assertEqual(summary['altitudes_m']['p25'], 737.)
        self.assertNotIn('porcentaje_area_tercio_central', summary)
        self.assertNotIn('SECRET', json.dumps(payload))
        for text in ('La mediana divide la distribución.', 'La superficie del tercio central predomina.',
                     'El rango de elevaciones es amplio.',
                     'Las cotas inferiores al cierre se contabilizan en la cota del cierre.',
                     'La distancia entre los percentiles es amplia.'):
            with self.assertRaises(ValueError):
                panel._request._interpret(json.dumps({'interpretacion': text}), False)
        self.manager.reply.buffer.extend(response(json.dumps(dict(
            interpretacion='Comprobación recomendada: verificar la consistencia del percentil.'))))
        self.manager.reply.finished.emit()
        self.assertEqual(panel.answer.text(), local_text)

        self.manager.reply = FakeReply()
        ai_analysis._NEXT_REQUEST_AT = 0.
        panel.reset(analysis)
        self.wait(lambda: len(self.manager.requests) == 2)
        self.manager.reply.buffer.extend(response(json.dumps(dict(
            interpretacion='Las cotas medias y bajas reúnen una parte importante de la superficie.'))))
        self.manager.reply.finished.emit()
        self.assertIn('Las cotas medias y bajas', panel.answer.text())
        self.assertEqual(len(panel.answer.text().splitlines()), 4)
        self.assertNotIn('\n\n', panel.answer.text())
        self.assertTrue(panel.answer.text().startswith('Altitud media 980,4 m · Altitud mediana 960 m'))
        self.assertIn('Cuenca de transición con tendencia aluvial', panel.answer.text())

    def test_hypsometry_shapes_and_flat_or_older_analyses(self):
        fractions = (0., .25, .75, 1.)
        for heights, label in (
                ((1., .86, .37, 0.), 'Cuenca joven'),
                ((1., .53, .21, 0.), 'Cuenca madura'),
                ((1., .50, .15, 0.), 'Cuenca de transición con tendencia aluvial'),
                ((1., .75, .25, 0.), 'Cuenca de transición.')):
            with self.subTest(label=label):
                self.assertTrue(_shape_reading(fractions, heights).startswith(label))

        panel = HypsometryInterpretation(self.d)
        self.addCleanup(panel.stop)
        values = dict(zmin_m=-2.5, zmax_m=-2.5, zmean_m=-2.5, zmedian_m=None, hypsometric=None)
        flat = build_hypsometric_curve([-2.5] * 4, .0025)
        panel.reset(SimpleNamespace(values=values, diagnostics={'hypsometric_curve': flat}))
        self.assertIn('Altitud mediana -2,5 m', panel.answer.text())
        self.assertIn('Percentil 90 -2,5 m · Percentil 25 -2,5 m', panel.answer.text())
        self.assertIn('El desnivel es cero', panel.answer.text())
        panel.reset(SimpleNamespace(values=dict(values, zmax_m=8), diagnostics={}))
        self.assertIn('Percentil 90 — · Percentil 25 —', panel.answer.text())
        self.assertIn('La distribución adimensional está pendiente de cálculo.', panel.answer.text())
        self.assertFalse(panel._submit_timer.isActive())

    def test_outlet_hypsometry_reports_the_statistics_without_the_two_explanations(self):
        panel = HypsometryInterpretation(self.d)
        self.addCleanup(panel.stop)
        elevations = [502., 737., 960., 1356., 1802.]
        values = dict(zmin_m=502., zmax_m=1802., zmean_m=1071.4, zmedian_m=960., hypsometric=.438)
        analysis = SimpleNamespace(values=values, diagnostics=dict(
            main_outlet_z_m=700., hypsometric_curve=build_hypsometric_curve(elevations, .003125)))

        panel.reset(analysis)
        text = panel.answer.text()
        for expected in ('Mínimo 700 m', 'Percentil 90', 'Percentil 25',
                         'La integral hipsométrica', 'Curva adimensional'):
            self.assertIn(expected, text)
        self.assertNotIn('El rango de elevaciones', text)
        self.assertNotIn('Las cotas inferiores al cierre se contabilizan', text)
        self.assertNotIn('El intervalo entre los percentiles', text)

        panel.reset(analysis, use_outlet_minimum=False)
        self.assertIn('Mínimo 502 m', panel.answer.text())
        self.assertIn('Se incluyen las cotas originales', panel.answer.text())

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
        self.ai.schedule()
        self.assertEqual(self.manager.requests, [])
        self.wait(lambda: len(self.manager.requests) == 1)
        payload = json.loads(self.manager.requests[0][1])
        self.assertIn('Fila 2 · área interior', payload['messages'][1]['content'])
        self.assertNotIn('Selección ·', payload['messages'][1]['content'])
        for secret in ('SECRET','A123465','M874542','A678052','M148577','345678','987654'):
            self.assertNotIn(secret,json.dumps(payload))

    def test_no_pfafstetter_measurements_prevents_submission(self):
        d = self.d
        d.mode.setCurrentText(MODE)
        d.plot_metric.setCurrentText(METRICS[0])
        for missing in (None,Official(principal='SECRET')):
            d.data.official = missing
            self.ai.schedule()
            self.assertFalse(self.ai._debounce.isActive())
            self.assertFalse(self.ai.answer.toPlainText())
            self.assertIn('Esperando', self.ai.status.text())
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

    def test_panel_automatically_interprets_the_global_summary(self):
        ai = self.ai
        self.assertFalse(ai.panel.isWindow())
        self.assertIsNot(ai.parent(), self.d)
        self.assertTrue(ai.answer.isReadOnly())
        ai.schedule()
        self.d.plot_metric.setCurrentText('Área (ha)')
        ai.schedule()
        self.assertEqual(self.manager.requests, [])
        self.wait(lambda: len(self.manager.requests) == 1)
        payload = json.loads(self.manager.requests[0][1])
        text = payload['messages'][1]['content']
        self.assertEqual(text, summary(self.d, include_selection=False))
        self.assertIn('Altitud · Área (ha)', text)
        self.assertIn('MDT de cálculo 2 × 2 m', text)
        self.assertIn('MDT visual 5 m · solo dibujo', text)
        self.assertIn('Percentil 90 744 m · Percentil 25 740 m', text)
        for secret in ('SECRET', '345678', '987654', 'Selección ·'):
            self.assertNotIn(secret, text)
        self.assertTrue(payload['private'])
        self.manager.reply.buffer.extend(response(json.dumps(
            dict(interpretacion='Una franja ocupa la mayor superficie.', comprobacion='Verifica la cobertura.'))))
        self.manager.reply.finished.emit()
        self.assertIn('Verifica la cobertura.', ai.answer.toPlainText())
        self.d.selected = 1
        ai.schedule()
        self.assertFalse(ai._debounce.isActive())
        self.assertIn('Verifica la cobertura.', ai.answer.toPlainText())
        self.assertEqual(len(self.manager.requests), 1)

    def test_long_histogram_keeps_exact_selection_in_a_short_preview(self):
        x = np.arange(4096, dtype=float).reshape(64, 64) + .5
        self.d.field = _distribution('Altitud','m',x,np.isfinite(x),None,4.,1,width=1.)
        self.d.data.area = float(x.size*4)
        self.d.selected = 4002
        text = summary(self.d)
        self.assertIn('Selección · 4002 a 4003 m · 4 m²', text)
        self.assertIn('por grupos de intervalos', text)
        self.assertLess(len(text.splitlines()), 25)

    def test_a_changed_view_cancels_the_previous_request_and_ignores_late_answers(self):
        self.ai.schedule()
        self.wait(lambda: len(self.manager.requests) == 1)
        first = self.manager.reply
        self.d._active_terrain_resolution = lambda: 2
        self.ai.schedule()
        self.assertTrue(first.aborted)
        first.buffer.extend(response(json.dumps(
            dict(interpretacion='Respuesta obsoleta.', comprobacion='Respuesta obsoleta.'))))
        first.finished.emit()
        self.assertNotIn('obsoleta', self.ai.answer.toPlainText())
        self.manager.reply = FakeReply()
        ai_analysis._NEXT_REQUEST_AT = 0.
        self.wait(lambda: len(self.manager.requests) == 2)
        self.assertIn('MDT visual 2 m', json.loads(self.manager.requests[-1][1])['messages'][1]['content'])
        self.ai.stop()
        self.assertTrue(self.manager.reply.aborted)
        self.assertIsNone(self.ai.request)
        self.assertFalse(self.ai.answer.toPlainText())

    def test_pollinations_rate_limit_retries_the_latest_summary_once(self):
        ai_analysis._NEXT_REQUEST_AT = time.monotonic() + 10.
        self.ai.schedule()
        self.wait(lambda: self.ai.request is not None and self.ai.request._cooldown.isActive())
        self.assertEqual(len(self.manager.requests), 0)
        self.assertIn('La mediana', self.ai.answer.toPlainText())
        self.d._active_terrain_resolution = lambda: 2
        self.ai.schedule()
        ai_analysis._NEXT_REQUEST_AT = 0.
        self.wait(lambda: len(self.manager.requests) == 1)
        status = self.manager.reply
        self.manager.reply = FakeReply()
        status.status = 429
        status.retry_after = b'1'
        status.finished.emit()
        self.wait(lambda: self.ai.request is not None and self.ai.request._cooldown.isActive())
        self.assertEqual(len(self.manager.requests), 1)
        retry = self.ai.request
        ai_analysis._NEXT_REQUEST_AT = 0.
        retry._cooldown.stop()
        retry.start()
        self.assertEqual(len(self.manager.requests), 2)
        self.assertEqual(self.manager.requests[-1][1], self.manager.requests[0][1])
        self.manager.reply.status = 429
        self.manager.reply.finished.emit()
        self.assertIsNone(self.ai.request)
        self.assertFalse(self.ai._debounce.isActive())
        self.assertIn('Lectura local', self.ai.status.text())
        self.assertIn('La mediana', self.ai.answer.toPlainText())

    def test_bad_reply_preserves_local_results(self):
        self.ai.schedule()
        self.wait(lambda: len(self.manager.requests) == 1)
        local = self.ai.answer.toPlainText()
        self.manager.reply.buffer.extend(response('{"interpretacion":"incompleta"}'))
        self.manager.reply.finished.emit()
        self.assertIn('incompleta', self.ai.status.text())
        self.assertEqual(self.ai.answer.toPlainText(), local)
