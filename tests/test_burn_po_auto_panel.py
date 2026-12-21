"""Coalescing, invalidation and manual adoption of a fire review proposal."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QDialog, QMessageBox, QPushButton

from caumax_consulta import burn_po_panel as module
from caumax_consulta.satellite_burn_review import BurnReview


class AutoPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        d = self.basin = QDialog()
        self.addCleanup(d.deleteLater)
        d.analysis = SimpleNamespace(geometry_wkb=b'basin', crs_wkt='test', area_m2=400., cell_width=10., cell_height=10.)
        d.query = SimpleNamespace(dem_path=Path(__file__))
        d._disposed = d._resolution_pending = d._surface_pending = d._saving_project = False
        d._surface_valid = True
        self.choice = dict(active='igme', checked=['igme'])
        d.basin_hydrology_widget = SimpleNamespace(po_soil_choice=lambda: self.choice)
        d._internal_po_controller = SimpleNamespace(
            clc=SimpleNamespace(result=SimpleNamespace(features=[1])), _overrides={},
            project=object(), apply_burn=Mock())
        host = self.dialog = QDialog()
        self.addCleanup(host.deleteLater)
        host.review = BurnReview(np.array([[0, 3], [4, -1]]))
        host.grid = dict(width=2, height=2)
        host.dates = ['2026-07-23', '2026-09-08']
        self.jobs = []

        def make_task(name, work, on_finished):
            job = SimpleNamespace(cancel=Mock(), finish=on_finished, work=work)
            self.jobs.append(job)
            return job

        for stub in (patch.object(module, 'QgsTask', SimpleNamespace(fromFunction=make_task)),
                     patch.object(module, 'QgsApplication', Mock()),
                     patch.object(module, 'inputs', return_value={})):
            stub.start()
            self.addCleanup(stub.stop)
        self.panel = module.BurnPoPanel(host, lambda: d)
        self.addCleanup(self.panel.dispose)
        self.proposal = dict(choice=self.choice, baseline={'igme': dict(mean_mm=25.)},
                             adjusted={'igme': dict(mean_mm=18.)},
                             scenario=dict(burned_km2=1., burned_pct=20., observed_pct=90.))

    def test_confirm_without_duplicate_workers_or_automatic_adoption(self):
        p = self.panel
        self.assertIs(p.show_button.parent(), self.dialog)
        self.assertEqual(p.findChildren(QPushButton), [p.apply_button, p.generate_button])
        self.assertFalse(p.generate_button.isEnabled())
        self.assertTrue(p.timer.isActive())
        p.calculate()
        self.dialog.review.confirm(self.dialog.review.automatic >= 0)
        p.schedule()
        self.assertFalse(p.timer.isActive())
        self.assertEqual(len(self.jobs), 1)
        self.jobs[0].cancel.assert_not_called()
        self.jobs[0].finish(None, self.proposal)
        self.assertTrue(p.apply_button.isEnabled())
        self.assertTrue(p.show_button.isEnabled())
        p.schedule()
        self.assertFalse(p.timer.isActive())
        self.basin._internal_po_controller.apply_burn.assert_not_called()

    def test_reclassification_supersedes_stale_task_and_resets_buttons(self):
        p = self.panel
        p.calculate()
        self.jobs[0].finish(None, self.proposal)
        self.assertTrue(p.show_button.isEnabled())
        self.assertFalse(p.apply_button.isEnabled())
        self.dialog.review.assign(self.dialog.review.class_mask(3), 0)
        p.schedule()
        self.assertFalse(p.show_button.isEnabled())
        self.assertTrue(p.timer.isActive())
        p.calculate()
        self.dialog.review.assign(self.dialog.review.class_mask(4), 2)
        p.schedule()
        self.jobs[1].cancel.assert_called_once()
        p.calculate()
        self.jobs[1].finish(None, self.proposal)
        self.assertIsNone(p.result)
        self.assertIs(p.task, self.jobs[2])
        self.jobs[2].finish(None, self.proposal)
        self.assertIs(p.result, self.proposal)

    def test_context_recovers_and_inflight_change_schedules_another_attempt(self):
        p = self.panel
        self.basin._surface_pending = True
        p.calculate()
        self.assertTrue(p.timer.isActive())
        self.assertFalse(self.jobs)
        self.basin._surface_pending = False
        p.calculate()
        self.basin.analysis = object()
        self.jobs[0].finish(None, self.proposal)
        self.assertIsNone(p.result)
        self.assertTrue(p.timer.isActive())
        p.calculate()
        p.dispose()
        self.jobs[1].finish(None, self.proposal)
        self.assertIsNone(p.result)
        self.assertFalse(p.timer.isActive())

    def test_applied_scenario_does_not_leave_a_permanent_busy_message(self):
        p = self.panel
        self.dialog.review.confirm_pending()
        self.dialog.output_folder = self.dialog.score = self.dialog.provenance = None
        p.calculate()
        self.jobs[0].finish(None, self.proposal)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes), \
                patch('caumax_consulta.satellite_burn_io.export_review', return_value='review'):
            p.apply()
        self.basin._internal_po_controller.apply_burn.assert_called_once()
        self.assertIn('Escenario confirmado', p.status.text())
        self.assertNotIn('recalculando', p.status.text())
        self.assertNotIn('Pulse «Aplicar', p.status.text())

    def test_changed_basin_while_confirming_does_not_apply_old_scenario(self):
        p = self.panel
        self.dialog.review.confirm(self.dialog.review.automatic >= 0)
        p.calculate()
        self.jobs[0].finish(None, self.proposal)

        def switch_basin(*args):
            self.basin.analysis = object()
            return QMessageBox.Yes

        with patch.object(QMessageBox, 'question', side_effect=switch_basin), \
                patch.object(QMessageBox, 'warning') as warning:
            p.apply()
        warning.assert_called_once()
        self.assertTrue(p.timer.isActive())
        self.assertFalse(p.apply_button.isEnabled())
        self.basin._internal_po_controller.apply_burn.assert_not_called()
