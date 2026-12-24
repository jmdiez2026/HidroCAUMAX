"""The free-basin prompt offers only enabled, finer grids after delineation."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QCheckBox, QPushButton, QWidget

from caumax_consulta.basin_dialog import BasinDialog


class FreeBasinPrompt(QWidget):
    _finer_mdt_keys = BasinDialog._finer_mdt_keys
    _refresh_finer_mdt = BasinDialog._refresh_finer_mdt
    _finer_mdt_busy = BasinDialog._finer_mdt_busy
    _offer_finer_mdt = BasinDialog._offer_finer_mdt

    def __init__(self):
        super().__init__()
        self.analysis = SimpleNamespace(cell_width=25, cell_height=25)
        self.query = SimpleNamespace(source_kind='free_basin')
        self._delineation_cleared = False
        self._disposed = self._resolution_pending = self._resolution_discovering = self._saving_project = False
        self._select_resolution = Mock()
        self._refine_mdt_button = QPushButton('Afinar MDT…', self)
        self.resolution_checkboxes = {key: QCheckBox(self) for key in ('25', '5', '2', '1', '0.5')}
        self._resolution_controller = SimpleNamespace(busy=False, options=[
            {'key': key, 'available': True} for key in self.resolution_checkboxes])


class FreeBasinRefinementPromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.dialog = FreeBasinPrompt()
        self.addCleanup(self.dialog.close)

    def test_prompts_for_advertised_finer_mdt_after_delineation(self):
        d = self.dialog
        d.analysis = None
        d._refresh_finer_mdt()
        self.assertTrue(d._refine_mdt_button.isHidden())
        d.analysis = SimpleNamespace(cell_width=25, cell_height=25)
        self.assertEqual(d._finer_mdt_keys(), ['5', '2', '1', '0.5'])
        d.analysis = SimpleNamespace(cell_width=5, cell_height=5)
        d.resolution_checkboxes['1'].setEnabled(False)
        options = d._resolution_controller.options
        next(option for option in options if option['key'] == '0.5')['available'] = False
        self.assertEqual(d._finer_mdt_keys(), ['2'])
        d.analysis = SimpleNamespace(cell_width=.5, cell_height=.5)
        d._refresh_finer_mdt()
        self.assertTrue(d._refine_mdt_button.isHidden())

    @patch('caumax_consulta.basin_dialog.QInputDialog.getItem')
    def test_starts_existing_resolution_action_only_after_confirmation(self, choose):
        d = self.dialog
        choose.return_value = ('5 × 5 m', False)
        d._offer_finer_mdt()
        d._select_resolution.assert_not_called()
        self.assertIn('cobertura', choose.call_args.args[2])
        self.assertEqual(choose.call_args.args[3], ['5 × 5 m', '2 × 2 m', '1 × 1 m', '0,5 × 0,5 m'])
        choose.return_value = ('5 × 5 m', True)
        d._offer_finer_mdt()
        d._select_resolution.assert_called_once_with('5')
        d._resolution_pending = True
        d._refresh_finer_mdt()
        self.assertFalse(d._refine_mdt_button.isEnabled())
        choose.reset_mock()
        d._offer_finer_mdt()
        choose.assert_not_called()


if __name__ == '__main__':
    unittest.main()
