"""Resume only unfinished reference means when a DEM change skips SurfaceTask."""
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QCoreApplication

from caumax_consulta.basin_hydrology_controller import _MeanTask
from caumax_consulta.resolution_controller import ResolutionController
import test_rational_basin_dialog as fixture
from test_rational_basin import _write


class PendingPoReferenceTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.dialog = d = self.case.dialog
        self.widget = d.basin_hydrology_widget
        self.case.sources['po_sources'] = {key: self.case.sources['p0']
                                           for key in ('adr100', 'miteco500')}
        self.controller = ResolutionController(
            d.analysis, d.query, d._resolution_options, d._resolution_result,
            d._resolution_status, d._resolution_error, parent=d)
        d._resolution_controller = self.controller
        self.controller.is_portable_variant = lambda key: key == '25'
        d._resolution_options(self.controller.options)

    def finish_reference(self, kind):
        QCoreApplication.processEvents()
        tasks = [task for task in self.case.manager.tasks if isinstance(task, _MeanTask)]
        self.assertEqual([task.kind for task in tasks], [kind])
        task = tasks[0]
        self.assertIs(task.analysis, self.dialog.analysis)
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        return task.result

    def test_return_to_portable_mdt25_with_the_same_source_pending(self):
        d = self.dialog
        self.widget.set_po_source('adr100')
        d._cache_variant_state()
        fine = self.controller.variants['5'] = self.case.fine_variant()
        d._active_resolution_key = self.controller.active_key = '5'
        d.analysis, d.query = fine['analysis'], fine['query']
        d._display_analysis()
        d._resolution_options(self.controller.options)
        self.widget.set_po_source('miteco500')

        self.widget.po_source_checks['adr100'].click()
        self.assertEqual(d._active_resolution_key, '25')
        self.assertFalse(d._surface_pending)
        result = self.finish_reference('p0')
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(d.rational_p0_input()[1:], ('adr100', result['mean_mm']))
        d._select_resolution('25')
        self.assertFalse(d._auto_hydrology_timer.isActive())

    def test_failed_mdt_change_resumes_the_reference_on_the_retained_basin(self):
        d = self.dialog
        previous = d.analysis
        self.widget.set_po_source('miteco500')
        with patch.object(self.controller, 'select', side_effect=lambda key: d._resolution_error('Sin MDT')):
            d._select_resolution('5')
        self.assertIs(d.analysis, previous)
        result = self.finish_reference('po500')
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(d.rational_p0_input()[1:], ('miteco500', result['mean_mm']))

    def test_keeping_portable_mdt_resumes_once_and_does_not_retry_nodata(self):
        f = self.case.fixture
        _write(self.case.sources['p0'], [[-9999]], (0, 225, 0, 225, 0, -225), f.reference)
        self.widget.set_po_source('adr100')
        self.dialog._select_resolution('25')
        result = self.finish_reference('p0')
        self.assertEqual(result['status'], 'unavailable')
        self.dialog._select_resolution('25')
        self.assertFalse(self.dialog._auto_hydrology_timer.isActive())
        self.assertEqual(self.dialog.rational_p0_input()[1:], ('adr100', None))
