"""Each Po source selects its default MDT on a user's click, not during session/MDT restoration."""
import unittest
from unittest.mock import Mock, patch

import test_rational_basin_dialog as fixture
from qgis.PyQt.QtCore import QCoreApplication


class ClcMdtSelectionTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.dialog = d = self.case.dialog
        self.w = d.basin_hydrology_widget
        self.controller = self.case.controller_with_fine_variant()
        self.controller.options = [
            dict(key=key, resolution=float(key), available=True) for key in ('500','25','5')]
        d.iface.messageBar = lambda: self.bar
        self.bar = Mock()
        d._active_resolution_key = '500'
        d._resolution_options(self.controller.options)
        self.assertTrue(d.resolution_checkboxes['500'].isChecked())
        self.w.set_po_source('miteco500')
        self.assertTrue(self.w.po_source_checks['miteco500'].isChecked())

    def click_clc(self):
        self.w.po_source_checks['internal'].click()
        self.assertEqual(self.w.selected_po_source(), 'internal')

    def test_explicit_clc_click_requests_real_mdt_pipeline(self):
        d = self.dialog
        with patch.object(d, '_select_resolution') as select:
            self.click_clc()
            select.assert_called_once_with('25')
            self.assertTrue(d.resolution_checkboxes['25'].isChecked())
            self.assertFalse(d.resolution_checkboxes['500'].isChecked())
            self.assertFalse(d._po_mdt_pending)
            self.assertFalse(d._po_auto_preview.initial_pending)

    def test_cached_mdt25_is_actually_applied_and_user_can_then_choose_5(self):
        from caumax_consulta.resolution_controller import ResolutionController
        d = self.dialog
        # The fixture contains genuine 25 m and 5 m raster pairs. Use the
        # production controller, including the result callback, not a mock
        # of the resolution selector.
        base = self.controller.variants['25']
        fine = self.controller.variants['5']
        controller = ResolutionController(base['analysis'], base['query'],
            d._resolution_options, d._resolution_result, d._resolution_status,
            d._resolution_error, parent=d)
        controller.variants['5'] = fine
        controller.active_key = '5'
        for option in controller.options:
            if option['key'] == '5':
                option['available'] = True
        d._resolution_controller = controller
        d.analysis, d.query = fine['analysis'], fine['query']
        d._active_resolution_key = '5'
        d._display_analysis()
        d._resolution_options(controller.options)
        self.w.set_po_source('miteco500')
        self.assertTrue(self.w.po_source_checks['internal'].isEnabled())
        self.w.po_source_checks['internal'].click()
        self.assertEqual(d._active_resolution_key, '25')
        self.assertEqual((d.analysis.cell_width,d.analysis.cell_height),(25,25))
        self.assertTrue(d.resolution_checkboxes['25'].isChecked())
        if d._surface_pending:
            self.assertEqual(d._surface_preferences['po_source'],'internal')
            self.assertTrue(self.w.po_source_checks['internal'].isChecked())
            d._update_smoothing()
            self.case.publish(d._surface_task)
        self.assertEqual(self.w.selected_po_source(),'internal')
        # Simulate the cached fine variant whose D8 correspondence has
        # already been verified (remote acquisition is not part of this test).
        controller._automatic_references['5'] = controller._reference_signature()
        d.resolution_checkboxes['5'].click()
        self.assertEqual(d._active_resolution_key, '5')
        self.assertEqual((d.analysis.cell_width,d.analysis.cell_height),(5,5))
        self.assertTrue(d.resolution_checkboxes['5'].isChecked())
        if d._surface_pending:
            self.assertEqual(d._surface_preferences['po_source'],'internal')
            self.assertTrue(self.w.po_source_checks['internal'].isChecked())
            d._update_smoothing()
            self.case.publish(d._surface_task)
        self.assertEqual(self.w.selected_po_source(),'internal')

    def test_restore_does_not_change_fine_mdt_or_trigger_25(self):
        d = self.dialog
        d._active_resolution_key = '5'
        d._resolution_options(self.controller.options)
        with patch.object(d, '_select_resolution') as select:
            self.w.set_po_source('internal')
            self.assertTrue(d.resolution_checkboxes['5'].isChecked())
            self.w.set_po_source('miteco500')
            self.w.set_po_source('internal')
            select.assert_not_called()

    def test_waits_for_catalogue_and_checks_25_when_available(self):
        d = self.dialog
        d._resolution_discovering = True
        with patch.object(d, '_select_resolution') as select:
            self.click_clc()
            self.assertTrue(d._po_mdt_pending)
            select.assert_not_called()
            d._resolution_options(self.controller.options)
            QCoreApplication.processEvents()
            select.assert_called_once_with('25')
            self.assertFalse(d._po_mdt_pending)

    def test_latest_click_wins_during_discovery(self):
        d = self.dialog
        d._active_resolution_key = '5'
        d._resolution_options(self.controller.options)
        d._resolution_discovering = True
        with patch.object(d, '_select_resolution') as select:
            self.click_clc()
            self.w.po_source_checks['adr100'].click()
            self.assertEqual(d._po_mdt_pending, ('adr100', '25'))
            self.w.po_source_checks['miteco500'].click()
            self.assertEqual(d._po_mdt_pending, ('miteco500', '500'))
            d._resolution_options(self.controller.options)
            QCoreApplication.processEvents()
            select.assert_called_once_with('500')
            self.assertFalse(d._po_mdt_pending)

    def test_four_defaults_and_manual_restore(self):
        d = self.dialog
        for source, target in [('adr100','25'),('miteco500','500'),('siose','25'),('internal','25')]:
            with self.subTest(source=source), patch.object(d, '_select_resolution') as select:
                d._active_resolution_key = '5'
                d._resolution_options(self.controller.options)
                self.w.po_source_checks[source].click()
                select.assert_called_once_with(target)
                self.assertEqual(self.w.selected_po_source(), source)
                self.assertEqual([k for k,c in d.resolution_checkboxes.items() if c.isChecked()], [target])
                self.assertFalse(d._po_auto_preview.initial_pending)
                select.reset_mock()
                d._resolution_options(self.controller.options)
                self.w.set_po_source(source)
                self.assertTrue(d.resolution_checkboxes['5'].isChecked())
                select.assert_not_called()

    def test_switching_between_25m_sources_preserves_current_basin(self):
        d = self.dialog
        d._active_resolution_key = '25'
        d._resolution_options(self.controller.options)
        with patch.object(d, '_select_resolution') as select:
            for source in ('adr100','siose','internal'):
                self.w.po_source_checks[source].click()
                self.assertEqual(self.w.selected_po_source(), source)
                self.assertTrue(d.resolution_checkboxes['25'].isChecked())
            select.assert_not_called()

    def test_unavailable_25_keeps_current_mdt_with_warning(self):
        d = self.dialog
        self.controller.options[1]['available'] = False
        d._resolution_options(self.controller.options)
        with patch.object(d, '_select_resolution') as select:
            self.click_clc()
            self.assertFalse(d._po_mdt_pending)
            self.assertTrue(d.resolution_checkboxes['500'].isChecked())
            self.bar.pushMessage.assert_called_once()
            select.assert_not_called()

    def test_same_25_does_not_recompute_basin(self):
        d = self.dialog
        d._active_resolution_key = '25'
        d._resolution_options(self.controller.options)
        with patch.object(d, '_select_resolution') as select:
            self.click_clc()
            self.assertTrue(d.resolution_checkboxes['25'].isChecked())
            select.assert_not_called()


if __name__ == '__main__':
    unittest.main()
