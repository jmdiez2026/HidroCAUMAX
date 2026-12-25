"""The 100 m model is selectable both from basin analysis and the D8 toolbar."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QButtonGroup, QCheckBox, QComboBox, QGridLayout, QWidget
from caumax_consulta.basin_dialog import BasinDialog


class ResolutionSelectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def test_choice_order_coverage_and_click(self):
        row = QWidget()
        self.addCleanup(row.deleteLater)
        row.resize(548, 90)
        options = [dict(key=key, resolution=float(key), available=True, status='4 × 4 MDT25')
                   for key in ('500', '100', '25', '5', '2', '0.5')]
        grid = QCheckBox('Ver Malla', row)
        state = SimpleNamespace(
            query=SimpleNamespace(source_kind='caumax_raster'), _resolution_grid_control=grid,
            _resolution_discovering=False, _responsive_rational=False, _po_mdt_pending=False,
            _resolution_checks_widget=row, _resolution_checks_layout=QGridLayout(row),
            _resolution_buttons=QButtonGroup(row), cell_grid_check=grid,
            _saving_project=False, _resolution_pending=False, _active_resolution_key='100',
            _resolution_controller=SimpleNamespace(options=options, busy=False),
            d8_resolution_combo=QComboBox(), _select_resolution=Mock(),
            _refresh_mdt2_choice=Mock(), _refresh_outlet_button=Mock())
        state._layout_resolution_options = lambda: BasinDialog._layout_resolution_options(state)
        state._sync_d8_resolution_options = lambda: BasinDialog._sync_d8_resolution_options(state)
        BasinDialog._resolution_options(state, options)
        self.assertEqual(list(state.resolution_checkboxes), ['500', '100', '25', '5', '2'])
        choice = state.resolution_checkboxes['100']
        self.assertTrue(choice.isChecked())
        self.assertEqual(choice.text(), '100mx100m')
        self.assertEqual(state.d8_resolution_combo.currentText(), choice.text())
        self.assertIn('MDT25', choice.toolTip())
        choice.click()
        state._select_resolution.assert_called_once_with('100')
        options[1]['available'] = False
        state._active_resolution_key = '25'
        BasinDialog._resolution_options(state, options)
        self.assertFalse(state.resolution_checkboxes['100'].isEnabled())
        self.assertFalse(state.d8_resolution_combo.model().item(1).isEnabled())
